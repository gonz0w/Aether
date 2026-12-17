#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Run one sealed removal checkpoint on the successful stopped import disk."""
import argparse
from functools import partial
from hashlib import sha256
import importlib.util
from pathlib import Path
import re
import subprocess

import removal_request

SPEC = importlib.util.spec_from_file_location('removal_import_trial', Path(__file__).with_name('run-package-import.py'))
imports = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(imports)
trial = imports.trial
require = trial.require
STAGES = tuple(f'remove-{step:02}' for step in range(1, 14)) + ('verify-receipt',)
LIMIT = 64 * 1024
ROW = (rb'^AETHER REMOVAL v=1 request=([0-9a-f]{64}) pin=([0-9a-f]{64}) '
       rb'checkpoint=(\d+) requests=(\d+)\r?$')


def transition(stage):
    index = STAGES.index(stage)
    return (index, index + 1) if index < 13 else (13, 13)


def validate_image(record, request, stage):
    removal_request.validate(request)
    require(record.get('status') == 'prepared' and record.get('role') == 'removal'
            and record.get('mode') == 'native-package-removal-v1'
            and record.get('removal_request_sha256') == sha256(request).hexdigest()
            and type(record.get('removal_from')) is int and type(record.get('removal_to')) is int
            and (record['removal_from'], record['removal_to']) == tuple(request[-2:]) == transition(stage),
            'wrong sealed removal image or checkpoint')
    # Reuse the original import envelope checks, including its input set and caps.
    return imports.validate_image(dict(record, role='import'), 'import')


def stopped(record):
    host = record.get('transport', {})
    return (record.get('status') == 'passed' and host.get('status') == 'complete'
            and host.get('terminal') == 'halt' and host.get('input_bytes') == 0
            and all(host.get(key) for key in ('host_stop_confirmed', 'group_absent',
                    'stdout_eof', 'stderr_eof', 'capture_complete'))
            and record.get('observed', {}).get('export') == 'confirmed')


def observe(raw, transport, role, *, image_record, request, stage):
    meta = validate_image(image_record, request, stage)
    require(role == 'removal' and stopped(dict(status='passed', transport=transport,
            observed=dict(export='confirmed'))) and b'AETHER PANIC:' not in raw,
            'incomplete removal capture or host cleanup')
    require(transport.get('stdout_limit_bytes') == LIMIT and len(raw) <= LIMIT,
            'wrong removal capture limit')
    rows = list(re.finditer(ROW, raw, re.M))
    require(len(rows) == 1 and raw.count(b'AETHER REMOVAL') == 1,
            'missing unique removal result')
    row = rows[0]
    request_pin, intent, checkpoint, requests = row.groups()
    require(request_pin.decode() == sha256(request).hexdigest()
            and intent != b'0' * 64 and int(checkpoint) == request[-1]
            and (request[-2] == 0 or intent.decode() == request[72:104].hex())
            and 0 < int(requests) <= meta['request_limit'], 'wrong removal request or intent result')
    terms = list(re.finditer(trial.recipe.TERMINAL, raw, re.M))
    reclaims = list(re.finditer(trial.recipe.RECLAIM, raw, re.M))
    require([term.groups() for term in terms] == [(b'0', b'1', b'1', b'0')]
            and [reclaim.groups() for reclaim in reclaims] == [(b'0', b'1')],
            'unexpected removal process or incomplete reclaim')
    halt = list(re.finditer(rb'^NATIVE init halted ticks=\d+ idle=\d+ reclaimed=1\r?$', raw, re.M))
    require(len(halt) == 1 and raw.count(b'AETHER NATIVE BLOCK PASS') == 1
            and terms[0].end() < reclaims[0].start() < row.start()
            and row.end() < halt[0].start() < raw.index(b'AETHER NATIVE BLOCK PASS')
            and b'AETHER IMPORT OWNER' not in raw and b'AETHER IMPORT TRACE' not in raw,
            'missing ordered removal cleanup, export and halt')
    return dict(schema='aether-package-removal-result-v1', role=role, stage=stage,
                request_sha256=request_pin.decode(), operation=request[40:72].hex(),
                intent_sha256=intent.decode(), record_sha256=request[8:40].hex(),
                checkpoint=int(checkpoint), start=request[-2], namespace_requests=int(requests),
                input_set_sha256=meta['input_set_sha256'], reference_sha256=meta['reference_sha256'],
                reclaims=1, export='confirmed')


def prepare_media(args, session, stage, record):
    request = removal_request.read(args.request, args.request_sha256)
    meta = validate_image(record, request, args.stage)
    disk = session / 'native-namespace.raw'
    disk_id = trial.recipe.identity(disk)
    index = STAGES.index(args.stage)
    require(not any((session / name).exists() for name in STAGES[index + 1:]),
            'later removal attempt already exists')
    previous_path = session / 'reboot-import-run/result.json'
    previous = trial.recipe.read_json(previous_path)
    require(stopped(previous) and previous.get('role') == 'import-run'
            and previous.get('observed', {}).get('role') == 'import-run'
            and previous.get('observed', {}).get('input_set_sha256') == meta['input_set_sha256']
            and previous.get('disk_identity') == disk_id,
            'removal requires the matching successful stopped import disk')
    for name in STAGES[:index]:
        path = session / name / 'result.json'
        current = trial.recipe.read_json(path)
        observed = current.get('observed', {})
        start, end = transition(name)
        require(stopped(current) and current.get('role') == 'removal'
                and observed.get('schema') == 'aether-package-removal-result-v1'
                and observed.get('role') == 'removal' and observed.get('stage') == name
                and observed.get('start') == start and observed.get('checkpoint') == end
                and observed.get('record_sha256') == request[8:40].hex()
                and observed.get('operation') == request[40:72].hex()
                and observed.get('intent_sha256') == request[72:104].hex()
                and observed.get('input_set_sha256') == meta['input_set_sha256']
                and current.get('disk_identity') == disk_id
                and current.get('disk_before', {}).get('parent_result_sha256') == trial.recipe.digest(previous_path)
                and current.get('disk_before', {}).get('sha256') == previous.get('disk_after', {}).get('sha256'),
                'removal continuation requires the original successful checkpoint chain')
        # Each checkpoint keeps its exact request independently of build outputs.
        prior_request = removal_request.read(session / name / 'request.bin', observed.get('request_sha256'))
        require(tuple(prior_request[-2:]) == (start, end)
                and prior_request[8:72] == request[8:72]
                and (start == 0 or prior_request[72:104] == request[72:104]),
                'removal request chain changed')
        previous_path, previous = path, current
    before = trial.recipe.written_native_media_snapshot(disk, expected_sha256=previous['disk_after']['sha256'])
    # Exclusive persistence consumes this stage even if later setup or launch fails.
    with (stage / 'request.bin').open('xb') as stream:
        stream.write(request)
    return disk, dict(before, parent_result_sha256=trial.recipe.digest(previous_path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=STAGES)
    parser.add_argument('session', type=Path)
    for name in ('image', 'qemu', 'firmware', 'request'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--image-report-sha256', required=True)
    parser.add_argument('--request-sha256', required=True)
    args = parser.parse_args()
    args.role = 'removal'
    try:
        request = removal_request.read(args.request, args.request_sha256)
        trial.run(args, observer=partial(observe, request=request, stage=args.stage), profile_prefix='',
                  label='package removal', ready_marker=b'NATIVE MEMORY admitted slot=0 generation=1 ',
                  prepare_media=prepare_media, create_session=False, stage_name=args.stage, stdout_limit=LIMIT)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] package removal: ' + ascii(str(error)) + '\n'
                    '    If a guest ran without a confirmed result, publication and cleanup\n'
                    '    are unknown. Preserve the disk for inspection. Do not retry.\n')


if __name__ == '__main__':
    main()
