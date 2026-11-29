#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Run the two package-state writers and direct cold queries on stopped media."""
import argparse
import hashlib
import importlib.util
from pathlib import Path
import re
import subprocess

import package_query_payload as payload

SPEC = importlib.util.spec_from_file_location('query_trial', Path(__file__).with_name('run-bytecount.py'))
trial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trial)
require = trial.require
ROLES = ('seed-first', 'seed-second', 'list', 'files')
ROW = (rb'^AETHER QUERY OWNER v=1 role=(seed|cold) requests=(\d+) mutations=(\d+) '
       rb'root_status=(unused|0) descendants=(\d+) view_verified=([01]) pipe_cleanup=0 mode_cleanup=0\r?$')
TRACE = rb'^AETHER QUERY TRACE v=1 events=(\d+) data=([0-9a-f]*)\r?$'
OUTPUTS = {
    'list': b'bytecount\t0.1\tdependency\n',
    'files': (b'usr/local/bin/bytecount\t9be898e042f8770aaf58fd93ce6e1d04acf9b4721e8acf31651634017f6870f7\t42904\t0755\n'
              b'usr/local/share/licenses/bytecount/LICENSE\t904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c\t1286\t0644\n'),
}


def validate_image(record, role):
    require(isinstance(record, dict) and record.get('status') == 'prepared'
            and record.get('role') == 'query-' + role, 'wrong package-query image role')
    meta = record.get('package_query')
    require(isinstance(meta, dict) and type(meta.get('phase')) is int
            and meta['phase'] == ROLES.index(role) + 1,
            'missing exact query image phase')
    sizes = meta.get('tool_bytes')
    require(isinstance(sizes, list) and len(sizes) == 2
            and all(type(size) is int and 0 < size <= payload.TOOL_CAP for size in sizes),
            'invalid query tool sizing')
    effects = (12 + (sizes[0] + 4095) // 4096 if role == 'seed-first' else
               24 + (sizes[1] + 4095) // 4096 if role == 'seed-second' else 0)
    require(type(meta.get('seed_mutations')) is int and meta['seed_mutations'] == effects <= 80,
            'query mutation ledger differs')
    for key in ('reference_sha256', 'input_set_sha256'):
        require(isinstance(meta.get(key), str)
                and re.fullmatch('[0-9a-f]{64}', meta[key]) is not None,
                'missing query input identity')
    return meta


def trace_evidence(raw, role, terminals, descendants):
    rows = list(re.finditer(TRACE, raw, re.M))
    owner = re.search(ROW, raw, re.M)
    require(len(rows) == 1 and owner is not None and rows[0].start() < owner.start(),
            'missing unique ordered query trace')
    count, encoded = rows[0].groups()
    count = int(count)
    require(count <= 240 and len(encoded) == count * 6, 'query trace exceeds its finite bound')
    data = bytes.fromhex(encoded.decode())
    events = [list(data[i:i + 3]) for i in range(0, len(data), 3)]
    pipes = [0, 0, 0, 0]
    executions = {6: 0, 7: 0, 8: 0}
    if role.startswith('seed-'):
        require(not events, 'query seed admitted a process or pipe')
    else:
        expected = {generation * 7 + slot + 1 for slot, generation in terminals if slot >= 2}
        live = {9: (None, 'shell')}
        copied, reaped = set(), set()
        for kind, pid, value in events:
            require(pid in live, 'query trace actor is not live')
            parent, actor_role = live[pid]
            if kind == 1:
                require(actor_role == 'shell' and value in expected and value not in copied
                        and len(live) < 5, 'invalid query child admission')
                live[value] = (pid, 'shell')
                copied.add(value)
            elif kind == 2:
                require(pid != 9 and actor_role == 'shell' and value in executions
                        and not any(p == pid for p, _ in live.values()),
                        'invalid query executable commit')
                live[pid] = (parent, 'shell' if value == 6 else 'tool')
                executions[value] += 1
            elif kind == 3:
                object_id, generation = divmod(value, 16)
                require(actor_role == 'shell' and object_id < 4 and 1 <= generation <= 15
                        and generation == pipes[object_id] + 1, 'invalid query pipe creation')
                pipes[object_id] = generation
            elif kind == 4:
                require(value != 9 and value in live and live[value][0] == pid
                        and not any(p == value for p, _ in live.values()),
                        'query wait did not collect its settled direct child')
                del live[value]
                reaped.add(value)
            else:
                raise ValueError('unknown query trace event')
        require(copied == reaped == expected and len(copied) == descendants
                and live == {9: (None, 'shell')}
                and executions == {6: 3, 7: 13, 8: 13} and sum(pipes) > 0,
                'incomplete query process, executable or pipe trace')
    return dict(trace_events=count, process_sequence=events, pipe_creations=pipes,
                exec_counts=dict(shell=executions[6], awk=executions[7], toybox=executions[8]))


def observe(raw, transport, role, *, image_record):
    meta = validate_image(image_record, role)
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'halt'
            and all(transport.get(key) for key in ('host_stop_confirmed', 'group_absent',
                       'stdout_eof', 'stderr_eof', 'capture_complete'))
            and transport.get('input_bytes') == 0 and b'AETHER PANIC:' not in raw,
            'incomplete query capture or host cleanup')
    rows = list(re.finditer(ROW, raw, re.M))
    require(len(rows) == 1, 'missing unique query Owner result')
    found_role, requests, mutations, root, descendants, verified = rows[0].groups()
    descendants = int(descendants)
    seed = role.startswith('seed-')
    require(found_role == (b'seed' if seed else b'cold') and 0 < int(requests) <= 256,
            'query role or request budget mismatch')
    terms = re.findall(trial.recipe.TERMINAL, raw, re.M)
    terminals = [(int(slot), int(generation)) for slot, generation, _, _ in terms]
    require(all(kind == b'1' and detail == b'0' for _, _, kind, detail in terms)
            and len(set(terminals)) == len(terminals), 'abnormal or duplicate query terminal')
    reclaims = [(int(slot), int(generation)) for slot, generation
                in re.findall(trial.recipe.RECLAIM, raw, re.M)]
    require(sorted(terminals) == sorted(reclaims), 'unreclaimed query generation')
    if seed:
        require(root == b'unused' and descendants == 0 and verified == b'0'
                and int(mutations) == meta['seed_mutations'] and terminals == [(0, 1)],
                'query seed did not export its exact staged mutations')
    else:
        require(root == b'0' and verified == b'1' and int(mutations) == 0
                and terminals.count((0, 1)) == terminals.count((1, 1)) == 1
                and all(0 <= slot <= 5 and 1 <= generation <= 15 for slot, generation in terminals)
                and all(slot >= 2 or generation == 1 for slot, generation in terminals)
                and sum(slot >= 2 for slot, _ in terminals) == descendants > 0,
                'query root, descendant or zero-mutation result differs')
        output = rb'^' + rb'\r?\n'.join(re.escape(line) for line in OUTPUTS[role].splitlines()) + rb'\r?\n'
        require(len(re.findall(output, raw, re.M)) == 1, 'missing exact query stdout')
    count = len(terminals)
    require(re.findall(rb'^NATIVE init halted ticks=\d+ idle=\d+ reclaimed=(\d+)\r?$', raw, re.M)
            == [str(count).encode()] and raw.count(b'AETHER NATIVE BLOCK PASS') == 1,
            'missing complete query halt/export')
    halt_at = raw.index(b'NATIVE init halted')
    require(raw.index(b'AETHER NATIVE BLOCK PASS') > halt_at and rows[0].end() < halt_at
            and all(match.start() < halt_at for match in re.finditer(trial.recipe.RECLAIM, raw, re.M)),
            'invalid query result, reclaim or export ordering')
    sequence = trace_evidence(raw, role, terminals, descendants)
    return dict(schema='aether-package-query-result-v1', role=role,
                reference_sha256=meta['reference_sha256'], input_set_sha256=meta['input_set_sha256'],
                namespace_requests=int(requests), mutations=int(mutations), descendants=descendants,
                output_hex=OUTPUTS[role].hex() if not seed else '', reclaims=count,
                export='confirmed', pipe_cleanup='confirmed', **sequence)


def copy_stopped_disk(source, target, expected):
    before = trial.recipe.identity(source)
    whole_bytes = trial.recipe.FIXTURE_BYTES + 8192
    require(source.stat().st_size == whole_bytes, 'stopped source has wrong whole media size')
    digest = hashlib.sha256()
    total = 0
    with source.open('rb') as input_stream, target.open('xb') as output:
        while block := input_stream.read(1024 * 1024):
            total += len(block)
            require(total <= whole_bytes, 'source disk exceeds whole media size')
            digest.update(block)
            if block.strip(b'\x00'):
                output.write(block)
            else:
                output.seek(len(block), 1)
        output.truncate(total)
    require(total == whole_bytes and digest.hexdigest() == expected
            and trial.recipe.identity(source) == before, 'stopped source changed during cold copy')
    return trial.recipe.written_native_media_snapshot(target, expected_sha256=expected)


def prepare_media(args, session, stage, record):
    meta = validate_image(record, args.role)
    disk = session / 'native-namespace.raw'
    if args.role == 'seed-first':
        require(args.fixture is not None, 'first query seed needs the exact fixture')
        return disk, trial.recipe.prepare_native_fixture(session, archive=trial.recipe.regular(args.fixture))
    previous_role = 'seed-first' if args.role == 'seed-second' else 'seed-second'
    previous = trial.recipe.read_json(session / previous_role / 'result.json')
    require(previous.get('status') == 'passed' and previous.get('role') == previous_role
            and previous.get('observed', {}).get('role') == previous_role
            and previous.get('observed', {}).get('input_set_sha256') == meta['input_set_sha256']
            and previous.get('observed', {}).get('export') == 'confirmed'
            and previous.get('transport', {}).get('status') == 'complete'
            and previous.get('transport', {}).get('terminal') == 'halt'
            and all(previous.get('transport', {}).get(key) for key in
                    ('host_stop_confirmed', 'group_absent', 'stdout_eof', 'stderr_eof', 'capture_complete'))
            and previous['disk_identity'] == trial.recipe.identity(disk),
            'query continuation requires the matching successful stopped writer')
    expected = previous['disk_after']['sha256']
    lineage = dict(parent_result_sha256=trial.recipe.digest(session / previous_role / 'result.json'),
                   source_disk_identity=previous['disk_identity'], source_disk_sha256=expected)
    if args.role == 'seed-second':
        before = trial.recipe.written_native_media_snapshot(disk, expected_sha256=expected)
        return disk, dict(before, **lineage)
    target = stage / 'native-namespace.raw'
    return target, dict(copy_stopped_disk(disk, target, expected), **lineage)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=ROLES)
    parser.add_argument('session', type=Path)
    for name in ('image', 'qemu', 'firmware'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--image-report-sha256', required=True)
    parser.add_argument('--fixture', type=Path)
    args = parser.parse_args()
    if args.role != 'seed-first' and args.fixture is not None:
        parser.error('only the first query seed accepts a fixture')
    try:
        trial.run(args, observer=observe, profile_prefix='query-', label='package query',
                  ready_marker=f'NATIVE MEMORY admitted slot={0 if args.role.startswith("seed-") else 1} generation=1 '.encode(),
                  prepare_media=prepare_media, create_session=args.role == 'seed-first')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] package query: ' + ascii(str(error)) + '\n')


if __name__ == '__main__':
    main()
