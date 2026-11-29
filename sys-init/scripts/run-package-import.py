#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Run one ordered native package phase on the same stopped disk."""
import argparse
from functools import partial
import importlib.util
from pathlib import Path
import re
import struct
import subprocess

import package_import_payload as payload

SPEC = importlib.util.spec_from_file_location('import_trial', Path(__file__).with_name('run-bytecount.py'))
trial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trial)
require = trial.require
REPEATED = ('import-list', 'import-files', 'import-verify', 'import-run')
STAGES = payload.ROLES + tuple('reboot-' + role for role in REPEATED)
ROW = (rb'^AETHER IMPORT OWNER v=1 phase=(\d+) requests=(\d+) mutations=(\d+) '
       rb'root_status=(unused|0) descendants=(\d+) view_verified=([01]) pipe_cleanup=0 mode_cleanup=0\r?$')
TRACE = rb'^AETHER IMPORT TRACE v=1 total=(\d+) offset=(\d+) events=(\d+) data=([0-9a-f]*)\r?$'


def validate_image(record, role):
    require(isinstance(record, dict) and record.get('status') == 'prepared' and record.get('role') == role,
            'wrong package import image role')
    meta = record.get('package_import', {})
    phase = payload.ROLES.index(role) + 1
    require(isinstance(meta, dict) and type(meta.get('phase')) is int and meta['phase'] == phase
            and meta.get('request_limit') == payload.REQUEST_LIMITS[phase - 1],
            'wrong import image phase or request limit')
    require(meta.get('stdout_limit_bytes') == payload.serial_stdout_limit(role),
            'wrong import image serial limit')
    for field in ('reference_sha256', 'input_set_sha256'):
        require(isinstance(meta.get(field), str) and re.fullmatch('[0-9a-f]{64}', meta[field]),
                'missing import image identity')
    seed = meta.get('seed_mutations')
    require(type(seed) is int and (1 <= seed <= 80 if phase <= 3 else seed == 0),
            'wrong import seed ledger')
    length = meta.get('bytecount_bytes')
    require(type(length) is int and 0 < length <= 48 * 1024, 'wrong installed executable size')
    output = meta.get('expected_stdout_hex')
    require(isinstance(output, str) and re.fullmatch('(?:[0-9a-f]{2}){0,512}', output)
            and bool(output) == (4 <= phase <= 7), 'invalid expected import output')
    return meta


def trace_evidence(raw, owner, phase, terminal_pids):
    chunks = list(re.finditer(TRACE, raw, re.M))
    require(chunks and chunks[-1].end() < owner.start(), 'missing ordered import trace')
    encoded = bytearray()
    total = int(chunks[0][1])
    require(0 <= total <= 1024 and len(chunks) == (max(1, total) + 255) // 256,
            'wrong import trace extent')
    for index, row in enumerate(chunks):
        offset = index * 256
        count = min(total - offset, 256)
        require((int(row[1]), int(row[2]), int(row[3])) == (total, offset, count)
                and len(row[4]) == count * 10, 'invalid import trace chunk')
        encoded.extend(bytes.fromhex(row[4].decode('ascii')))
    if phase <= 3:
        require(total == 0, 'import seed admitted applications')
        return dict(trace_events=0, exec_counts={}, pipe_creations=[])

    live = {13: (None, 'shell')}
    admitted, collected = set(), set()
    pipes = [0] * 7
    executions = {code: 0 for code in (6, 7, 8, 9, 10)}
    callbacks = 0
    for kind, pid, value in struct.iter_unpack('<BHH', encoded):
        require(pid in live, 'import trace actor is not live')
        parent, role = live[pid]
        if kind == 1:
            require(role in ('shell', 'find') and value in terminal_pids and value not in admitted
                    and len(live) < 9, 'invalid import descendant admission')
            live[value] = (pid, 'callback' if role == 'find' else 'shell')
            admitted.add(value)
        elif kind == 2:
            require(pid != 13 and not any(p == pid for p, _ in live.values())
                    and ((role == 'callback' and value == 6)
                         or (role == 'shell' and value in executions)), 'invalid import exec commit')
            if value != 6:
                require((phase == 8) == (value == 10), 'wrong installed exec phase')
            callbacks += role == 'callback'
            live[pid] = (parent, 'shell' if value == 6 else 'find' if value == 9 else 'tool')
            executions[value] += 1
        elif kind == 3:
            pipe, generation = divmod(value, 256)
            require(role == 'shell' and pipe < len(pipes) and 1 <= generation <= 64
                    and generation == pipes[pipe] + 1, 'invalid import pipe creation')
            pipes[pipe] = generation
        elif kind == 4:
            require(value in live and live[value][0] == pid
                    and not any(p == value for p, _ in live.values()), 'invalid import wait collection')
            del live[value]
            collected.add(value)
        else:
            raise ValueError('unknown import trace event')
    require(admitted == collected == terminal_pids and live == {13: (None, 'shell')},
            'incomplete import descendant cleanup')
    require(phase != 4 or (executions[9] >= 2 and callbacks >= 2), 'missing import scan callbacks')
    require(phase != 8 or executions[10] == 1, 'missing exact installed exec')
    return dict(trace_events=total, exec_counts=executions, pipe_creations=pipes, callbacks=callbacks)


def observe(raw, transport, role, *, image_record, repeated):
    meta = validate_image(image_record, role)
    phase = meta['phase']
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'halt'
            and all(transport.get(key) for key in ('host_stop_confirmed', 'group_absent',
                    'stdout_eof', 'stderr_eof', 'capture_complete'))
            and transport.get('input_bytes') == 0 and b'AETHER PANIC:' not in raw,
            'incomplete import capture or host cleanup')
    require(transport.get('stdout_limit_bytes') == meta['stdout_limit_bytes']
            and len(raw) <= meta['stdout_limit_bytes'], 'wrong import serial capture limit')
    rows = list(re.finditer(ROW, raw, re.M))
    require(len(rows) == 1, 'missing unique import Owner result')
    owner = rows[0]
    actual_phase, requests, mutations, root, descendants, verified = owner.groups()
    requests, mutations, descendants = map(int, (requests, mutations, descendants))
    seed = phase <= 3
    require(int(actual_phase) == phase and 0 < requests <= meta['request_limit']
            and (root, verified) == ((b'unused', b'0') if seed else (b'0', b'1')),
            'wrong import role, status or request ledger')
    if seed:
        expected = (meta['seed_mutations'],)
    elif phase == 4:
        expected = range(1, 81)
    elif phase == 8:
        expected = (1,) if repeated else (2,)
    else:
        expected = (0,)
    require(mutations in expected, 'wrong import mutation ledger')

    terms = [tuple(map(int, row)) for row in re.findall(trial.recipe.TERMINAL, raw, re.M)]
    terminals = {(slot, epoch) for slot, epoch, _, _ in terms}
    require(len(terminals) == len(terms) and all(
        kind == 1 and 0 <= detail <= 255 and 0 <= slot <= 9 and 1 <= epoch <= 48
        and (slot >= 2 or epoch == 1 and detail == 0) for slot, epoch, kind, detail in terms),
        'invalid or duplicate import terminal')
    reclaims = [tuple(map(int, row)) for row in re.findall(trial.recipe.RECLAIM, raw, re.M)]
    require(sorted(terminals) == sorted(reclaims), 'unreclaimed import generation')
    if seed:
        require(terminals == {(0, 1)} and descendants == 0, 'unexpected import seed process')
    else:
        require({(0, 1), (1, 1)} <= terminals and len(terminals) == descendants + 2
                and descendants > 0, 'incomplete import terminal set')
    expected_output = bytes.fromhex(meta['expected_stdout_hex'])
    if expected_output:
        matcher = rb'^' + rb'\r?\n'.join(map(re.escape, expected_output.splitlines())) + rb'\r?\n'
        require(len(re.findall(matcher, raw, re.M)) == 1, 'missing exact import stdout')
    halt = list(re.finditer(rb'^NATIVE init halted ticks=\d+ idle=\d+ reclaimed=(\d+)\r?$', raw, re.M))
    require(len(halt) == 1 and int(halt[0][1]) == len(terminals)
            and raw.count(b'AETHER NATIVE BLOCK PASS') == 1
            and owner.end() < halt[0].start() < raw.index(b'AETHER NATIVE BLOCK PASS')
            and all(row.end() < halt[0].start() for row in re.finditer(trial.recipe.RECLAIM, raw, re.M)),
            'missing ordered import export and halt')
    pids = {epoch * 11 + slot + 1 for slot, epoch in terminals if slot >= 2}
    trace = trace_evidence(raw, owner, phase, pids)
    return dict(schema='aether-package-import-result-v1', role=role, phase=phase,
                reference_sha256=meta['reference_sha256'], input_set_sha256=meta['input_set_sha256'],
                namespace_requests=requests, mutations=mutations, descendants=descendants,
                output_hex='360a' if phase == 8 else meta['expected_stdout_hex'],
                reclaims=len(terminals), export='confirmed', **trace)


def prepare_media(args, session, stage, record):
    meta = validate_image(record, args.role)
    disk = session / 'native-namespace.raw'
    index = STAGES.index(args.stage)
    if index == 0:
        return disk, trial.recipe.prepare_native_fixture(session, archive=trial.recipe.regular(args.fixture))
    previous_name = STAGES[index - 1]
    previous_path = session / previous_name / 'result.json'
    previous = trial.recipe.read_json(previous_path)
    observed = previous.get('observed', {})
    transport = previous.get('transport', {})
    previous_role = previous_name.removeprefix('reboot-')
    require(previous.get('status') == 'passed' and previous.get('role') == previous_role
            and observed.get('role') == previous_role and observed.get('export') == 'confirmed'
            and observed.get('input_set_sha256') == meta['input_set_sha256']
            and transport.get('status') == 'complete' and transport.get('terminal') == 'halt'
            and all(transport.get(key) for key in ('host_stop_confirmed', 'group_absent',
                    'stdout_eof', 'stderr_eof', 'capture_complete'))
            and previous.get('disk_identity') == trial.recipe.identity(disk),
            'import continuation requires the matching successful stopped disk')
    before = trial.recipe.written_native_media_snapshot(disk, expected_sha256=previous['disk_after']['sha256'])
    return disk, dict(before, parent_result_sha256=trial.recipe.digest(previous_path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=STAGES)
    parser.add_argument('session', type=Path)
    for name in ('image', 'qemu', 'firmware'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--image-report-sha256', required=True)
    parser.add_argument('--fixture', type=Path)
    args = parser.parse_args()
    first = args.stage == STAGES[0]
    if first != (args.fixture is not None):
        parser.error('require the pinned fixture only for the first import seed')
    args.role = args.stage.removeprefix('reboot-')
    repeated = args.stage.startswith('reboot-')
    marker_slot = 0 if args.role.startswith('import-seed-') else 1
    try:
        trial.run(args, observer=partial(observe, repeated=repeated), profile_prefix='', label='package import',
                  ready_marker=f'NATIVE MEMORY admitted slot={marker_slot} generation=1 '.encode(),
                  prepare_media=prepare_media, create_session=first, stage_name=args.stage,
                  stdout_limit=payload.serial_stdout_limit(args.role), import_timing=args.role == 'import')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] package import: ' + ascii(str(error)) + '\n')


if __name__ == '__main__':
    main()
