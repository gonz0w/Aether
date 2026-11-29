#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""One guarded native package-state seed/cold cohort on stopped media."""
import argparse
import importlib.util
from pathlib import Path
import re
import subprocess

import mawk_leaf_payload

SPEC = importlib.util.spec_from_file_location('hash_trial', Path(__file__).with_name('run-hash-leaf.py'))
hash_trial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hash_trial)
trial = hash_trial.trial
require = trial.require
ROW = hash_trial.ROW.replace(b'HASH', b'MAWK').replace(b'digest_verified', b'view_verified')
OUTPUT = rb'^bytecount\t0\.1\tdependency\r?$'


def validate_image(record, role):
    require(isinstance(record, dict) and record.get('status') == 'prepared'
            and record.get('role') == 'mawk-' + role,
            'wrong mawk image status or raw role')
    meta = record.get('mawk_leaf')
    require(isinstance(meta, dict)
            and all(type(meta.get(name)) is int for name in ('tool_bytes', 'seed_mutations')),
            'missing typed mawk image inputs')
    require(mawk_leaf_payload.seed_mutations(meta['tool_bytes']) == meta['seed_mutations']
            and isinstance(meta.get('reference_sha256'), str)
            and re.fullmatch('[0-9a-f]{64}', meta['reference_sha256']) is not None,
            'mawk image input ledger is inconsistent')
    return meta


def observe(raw, transport, role, *, image_record):
    meta = validate_image(image_record, role)
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'halt'
            and all(transport.get(key) for key in ('host_stop_confirmed', 'group_absent',
                       'stdout_eof', 'stderr_eof', 'capture_complete'))
            and transport.get('input_bytes') == 0 and b'AETHER PANIC:' not in raw,
            'incomplete mawk-leaf capture or host cleanup')
    rows = re.findall(ROW, raw, re.M)
    require(len(rows) == 1, 'missing unique mawk Owner result')
    found_role, requests, mutations, root, descendants, verified = rows[0]
    descendants = int(descendants)
    require(found_role.decode() == role and 0 < int(requests) <= 256,
            'mawk result role or request budget mismatch')
    terms = re.findall(trial.recipe.TERMINAL, raw, re.M)
    terminals = [(int(slot), int(generation)) for slot, generation, kind, detail in terms]
    require(all(kind == b'1' and detail == b'0' for _, _, kind, detail in terms)
            and len(set(terminals)) == len(terminals), 'abnormal or duplicate terminal generation')
    reclaims = [(int(slot), int(generation)) for slot, generation
                in re.findall(trial.recipe.RECLAIM, raw, re.M)]
    require(sorted(terminals) == sorted(reclaims), 'unreclaimed mawk generation')
    if role == 'seed':
        require(root == b'unused' and descendants == 0 and verified == b'0'
                and int(mutations) == meta['seed_mutations'] and terminals == [(0, 1)]
                and not re.search(OUTPUT, raw, re.M),
                'seed must provision and export without admitting a shell')
    else:
        require(root == b'0' and verified == b'1' and int(mutations) == 0
                and terminals.count((0, 1)) == terminals.count((1, 1)) == 1
                and all(slot in (0, 1, 2, 3, 4) and 1 <= generation <= 15
                        for slot, generation in terminals)
                and all(slot >= 2 or generation == 1 for slot, generation in terminals)
                and sum(slot in (2, 3, 4) for slot, _ in terminals) == descendants
                and descendants == 2, 'cold root, descendants or zero-mutation result mismatch')
        require(len(re.findall(OUTPUT, raw, re.M)) == 1, 'missing exact root package view stdout')
    count = len(terminals)
    halt = re.findall(rb'^NATIVE init halted ticks=\d+ idle=\d+ reclaimed=(\d+)\r?$', raw, re.M)
    require(halt == [str(count).encode()] and raw.count(b'AETHER NATIVE BLOCK PASS') == 1,
            'missing final mawk export or complete reclamation')
    halt_at = raw.index(b'NATIVE init halted')
    require(raw.index(b'AETHER NATIVE BLOCK PASS') > halt_at
            and re.search(ROW, raw, re.M).end() < halt_at
            and all(match.start() < halt_at for match in re.finditer(trial.recipe.RECLAIM, raw, re.M)),
            'invalid final halt/pass or reclamation ordering')
    sequence = hash_trial.trace_evidence(raw, role, terminals, descendants, profile='mawk')
    return dict(schema='aether-mawk-leaf-result-v1', role=role,
                reference_sha256=meta['reference_sha256'], tool_bytes=meta['tool_bytes'],
                namespace_requests=int(requests), mutations=int(mutations),
                descendants=descendants, reclaims=count, export='confirmed',
                view_verified=verified == b'1', **sequence)


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.exit(64, '[FAILED] mawk leaf: ' + ascii(message) + '\n')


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
        validate_image(record, args.role)
        marker_slot = 0 if args.role == 'seed' else 1
        trial.run(args, observer=observe, profile_prefix='mawk-', label='mawk leaf',
                  ready_marker=f'NATIVE MEMORY admitted slot={marker_slot} generation=1 '.encode())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] mawk leaf: ' + ascii(str(error)) + '\n')


if __name__ == '__main__':
    main()
