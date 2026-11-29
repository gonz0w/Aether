#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""One guarded hash-leaf seed/cold cohort; reuse the stopped-media runner."""
import argparse
import importlib.util
from pathlib import Path
import re
import subprocess
import hash_leaf_payload

SOURCE = Path(__file__).with_name('run-bytecount.py')
SPEC = importlib.util.spec_from_file_location('file_trial', SOURCE)
trial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trial)
require = trial.require
DIGEST = b'bef57ec7f53a6d40beb640a780a639c83bc29ac8a9816f1fc6c5c6dcd93c4721'
ROW = (rb'^AETHER HASH OWNER v=1 role=(seed|cold) requests=(\d+) mutations=(\d+) '
       rb'root_status=(unused|0) descendants=(\d+) digest_verified=([01]) mode_cleanup=0\r?$')
TRACE = rb'^AETHER HASH TRACE v=1 events=(\d+) data=([0-9a-f]*)\r?$'


def trace_evidence(raw, role, terminals, descendants, *, profile='hash'):
    require(profile in ('hash', 'mawk'), 'unknown package trace profile')
    mawk = profile == 'mawk'
    marker = TRACE.replace(b'HASH', b'MAWK') if mawk else TRACE
    owner = ROW.replace(b'HASH', b'MAWK').replace(b'digest_verified', b'view_verified') if mawk else ROW
    rows = list(re.finditer(marker, raw, re.M))
    require(len(rows) == 1 and rows[0].start() < re.search(owner, raw, re.M).start(),
            'missing unique ordered hash trace')
    count, encoded = rows[0].groups()
    count = int(count)
    require(count <= 153 and len(encoded) == count * 6, 'invalid bounded hash trace')
    data = bytes.fromhex(encoded.decode())
    events = [list(data[i:i + 3]) for i in range(0, len(data), 3)]
    pipes = [0, 0]
    executions = [0, 0]
    commits = []
    if role == 'seed':
        require(not events, 'seed admitted application or pipe activity')
    else:
        # PIDs are the kernel's generation*7+slot+1, never capabilities.
        expected = {generation * 7 + slot + 1 for slot, generation in terminals if slot >= 2}
        live = {9: (None, 'shell')}
        copied, reaped = set(), set()
        for kind, pid, value in events:
            require(pid in live, 'trace actor is not a live admitted process')
            parent, actor_role = live[pid]
            if kind == 1:
                require(actor_role == 'shell' and value in expected and value not in copied
                        and len(live) < 4, 'invalid trace fork or descendant admission')
                live[value] = (pid, 'shell')
                copied.add(value)
            elif kind == 2:
                tool_base = 4 if mawk else 2
                require(pid != 9 and actor_role == 'shell' and value in (tool_base, tool_base + 1)
                        and not any(p == pid for p, _ in live.values()),
                        'invalid trace tool commit')
                live[pid] = (parent, 'tool')
                executions[value - tool_base] += 1
                commits.append(value)
            elif kind == 3:
                object_id, generation = divmod(value, 16)
                require(actor_role == 'shell' and object_id < 2
                        and 1 <= generation <= 9 and generation == pipes[object_id] + 1,
                        'invalid trace pipe authority or creation generation')
                pipes[object_id] = generation
            elif kind == 4:
                require(value != 9 and value in live and live[value][0] == pid
                        and not any(p == value for p, _ in live.values()),
                        'trace wait did not reap its settled direct child')
                del live[value]
                reaped.add(value)
            else:
                raise ValueError('unknown hash trace event')
        require(copied == reaped == expected and len(copied) == descendants
                and live == {9: (None, 'shell')} and all(executions)
                and (commits == [4, 5] if mawk else sum(pipes) > 0),
                'incomplete native descendant, tool or pipe trace')
    return dict(trace_events=count, process_sequence=events,
                pipe_creations=pipes, pipe_reuses=[max(0, n - 1) for n in pipes],
                exec_counts=(dict(schema=executions[0], view=executions[1]) if mawk else
                             dict(dirname=executions[0], sha256sum=executions[1])))


def observe(raw, transport, role, *, image_record):
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'halt'
            and all(transport.get(key) for key in ('host_stop_confirmed', 'group_absent',
                       'stdout_eof', 'stderr_eof', 'capture_complete'))
            and transport.get('input_bytes') == 0 and b'AETHER PANIC:' not in raw,
            'incomplete hash-leaf capture or host cleanup')
    rows = re.findall(ROW, raw, re.M)
    require(len(rows) == 1, 'missing unique hash Owner result')
    found_role, requests, mutations, root, descendants, verified = rows[0]
    descendants = int(descendants)
    require(found_role.decode() == role and 0 < int(requests) <= 256,
            'hash result role or request budget mismatch')
    terms = re.findall(trial.recipe.TERMINAL, raw, re.M)
    terminals = [(int(slot), int(generation)) for slot, generation, kind, detail in terms]
    require(all(kind == b'1' and detail == b'0' for _, _, kind, detail in terms)
            and len(set(terminals)) == len(terminals), 'abnormal or duplicate terminal generation')
    reclaims = [(int(slot), int(generation)) for slot, generation
                in re.findall(trial.recipe.RECLAIM, raw, re.M)]
    require(sorted(terminals) == sorted(reclaims), 'unreclaimed hash generation')
    if role == 'seed':
        expected_mutations = image_record['hash_leaf']['seed_mutations']
        require(root == b'unused' and descendants == 0 and verified == b'0'
                and int(mutations) == expected_mutations and 21 <= expected_mutations <= 67
                and terminals == [(0, 1)],
                'seed must provision and export without admitting a shell')
    else:
        require(root == b'0' and verified == b'1' and int(mutations) == 0
                and terminals.count((0, 1)) == terminals.count((1, 1)) == 1
                and all(slot in (0, 1, 2, 3, 4) and 1 <= generation <= 15
                        for slot, generation in terminals)
                and all(slot >= 2 or generation == 1 for slot, generation in terminals)
                and sum(slot in (2, 3, 4) for slot, _ in terminals) == descendants
                and descendants > 0, 'cold root, descendants or zero-mutation result mismatch')
        require(len(re.findall(rb'^' + DIGEST + rb'\r?$', raw, re.M)) == 1,
                'missing exact root stdout digest')
    count = len(terminals)
    halt = re.findall(rb'^NATIVE init halted ticks=\d+ idle=\d+ reclaimed=(\d+)\r?$', raw, re.M)
    require(halt == [str(count).encode()] and raw.count(b'AETHER NATIVE BLOCK PASS') == 1,
            'missing final hash export or complete reclamation')
    halt_at = raw.index(b'NATIVE init halted')
    # sustainedOperation prints HALT, then the combined-profile PASS, after
    # verifying every worker/channel and console/block close obligation.
    require(raw.index(b'AETHER NATIVE BLOCK PASS') > halt_at
            and re.search(ROW, raw, re.M).end() < halt_at
            and all(match.start() < halt_at for match in re.finditer(trial.recipe.RECLAIM, raw, re.M)),
            'invalid final halt/pass or reclamation ordering')
    sequence = trace_evidence(raw, role, terminals, descendants)
    return dict(schema='aether-hash-leaf-result-v1', role=role,
                reference_sha256=image_record['hash_leaf']['reference_sha256'],
                namespace_requests=int(requests), mutations=int(mutations),
                descendants=descendants, reclaims=count, export='confirmed',
                digest_verified=verified == b'1', **sequence)


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.exit(64, '[FAILED] hash leaf: ' + ascii(message) + '\n')


def main():
    parser = Usage(description=__doc__)
    parser.add_argument('role', choices=('seed', 'cold'))
    parser.add_argument('session', type=Path)
    for name in ('image', 'qemu', 'firmware'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--image-report-sha256', required=True)
    parser.add_argument('--fixture', type=Path)
    args = parser.parse_args()
    if args.role == 'cold' and args.fixture is not None:
        parser.error('cold has no fixture input')
    try:
        record = trial.recipe.read_json(trial.recipe.checked(
            args.image / 'image.json', args.image_report_sha256))
        require(isinstance(record, dict) and isinstance(record.get('hash_leaf'), dict),
                'missing hash image metadata')
        meta = record.get('hash_leaf', {})
        require(all(type(meta.get(name)) is int for name in
                    ('dirname_bytes', 'sha256sum_bytes', 'seed_mutations')),
                'missing typed hash image inputs')
        require(hash_leaf_payload.seed_mutations(meta['dirname_bytes'], meta['sha256sum_bytes'])
                == meta['seed_mutations'] and isinstance(meta.get('reference_sha256'), str)
                and re.fullmatch('[0-9a-f]{64}',
                    meta.get('reference_sha256', '')) is not None,
                'hash image input ledger is inconsistent')
        marker_slot = 0 if args.role == 'seed' else 1
        trial.run(args, observer=observe, profile_prefix='hash-', label='hash leaf',
                  ready_marker=f'NATIVE MEMORY admitted slot={marker_slot} generation=1 '.encode())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] hash leaf: ' + ascii(str(error)) + '\n')


if __name__ == '__main__':
    main()
