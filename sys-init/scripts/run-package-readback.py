#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Observe one confirmed bytecount export with the independent READ-only engine."""
import argparse
import fcntl
import hashlib
import importlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess

removal = importlib.import_module('run-package-removal')
recipe = removal.trial.recipe
require = recipe.require
# The standalone ABI14 reader terminates through the supervisor, not sys-init.
# Keep this fixed terminal pattern private to this reader.
spec = importlib.util.spec_from_file_location('observer_serial', Path(__file__).with_name('persistent_zsh_serial.py'))
serial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serial)
serial.HALT = re.compile(rb'^NATIVE supervisor result=100 reclaimed=3\nAETHER NATIVE BLOCK PASS\n', re.M)
ROW = rb'^NATIVE observation slot=0 generation=(\d+) offset=(\d+) byte=(\d+)$'
DEVELOPMENT_STAGES = ('local-cold', 'local-withdraw', 'local-absent')
STAGES = ('reboot-import-run', *removal.STAGES)


def observe(raw, transport):
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'halt'
            and all(transport.get(key) for key in ('group_absent', 'host_stop_confirmed',
                    'capture_complete', 'stdout_eof', 'stderr_eof'))
            and transport.get('input_bytes') == 0 and len(raw) <= 65536
            and b'AETHER PANIC:' not in raw and b'NATIVE fault ' not in raw
            and raw.count(b'NATIVE supervisor result=') == raw.count(b'AETHER NATIVE BLOCK PASS') == 1
            and serial.HALT.search(raw), 'incomplete reader shutdown')
    terms = [tuple(map(int, row)) for row in re.findall(recipe.TERMINAL, raw, re.M)]
    reclaims = [tuple(map(int, row)) for row in re.findall(recipe.RECLAIM, raw, re.M)]
    require(terms == [(0, n, 1, 0) for n in (1, 2, 3)]
            and reclaims == [(0, n) for n in (1, 2, 3)], 'reader terminal or reclaim mismatch')
    rows = [tuple(map(int, row)) for row in re.findall(ROW, raw, re.M)]
    require(len(rows) == raw.count(b'NATIVE observation ') == 38
            and [(n, off) for n, off, _ in rows[:32]] == [(1, 8*i) for i in range(32)]
            and rows[32:] == [(n, 8*i, tag) for n in (2, 3) for i, tag in enumerate(b'BNR')],
            'reader digest or retired grant observations differ')
    preserved = bytes(v for _, _, v in rows[:32])
    require(any(preserved), 'empty preserved digest')
    return preserved.hex()


def development_parent(result, mode, disk):
    host = result.get('transport', {})
    require(result.get('mode') == mode and result.get('status') == 'passed'
            and result.get('disk') == disk
            and result.get('observed', {}).get('export') == 'confirmed'
            and host.get('status') == 'complete' and host.get('terminal') == 'halt'
            and all(host.get(k) for k in ('host_stop_confirmed', 'group_absent',
                    'stdout_eof', 'stderr_eof', 'capture_complete')),
            'unconfirmed development parent export')


def development_run(args):
    session = args.session.absolute()
    require(not session.is_symlink() and session.is_dir() and session.stat().st_uid == os.getuid()
            and session.stat().st_mode & 0o077 == 0, 'expected private owned session')
    with recipe.regular(session / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        disk = session / 'native-namespace.raw'
        identity = recipe.identity(disk)
        result = recipe.read_json(recipe.checked(session / 'export.json', args.parent_sha256))
        development_parent(result, args.after, identity)
        checkpoint = DEVELOPMENT_STAGES.index(args.after)
        image = recipe.read_json(recipe.checked(args.image / 'observer.json', args.image_report_sha256))
        require(image.get('development') is True and image['readonly'] is True
                and image['status'] == 'prepared' and image['checkpoint'] == checkpoint
                and image['section'] == args.section, 'wrong development reader')
        reference = None
        if args.after != 'local-cold' and not (args.section == 'tools' and checkpoint == 2):
            baseline = recipe.read_json(recipe.regular(session / ('read-' + args.section + '-local-cold') / 'result.json'))
            require(baseline['status'] == 'passed' and baseline['development'] is True
                    and baseline['disk_identity'] == identity and baseline['operation'] == image['operation']
                    and baseline['section'] == args.section, 'missing matching development baseline')
            reference = baseline['preserved_sha256']
        iso = recipe.checked(args.image / 'aether.iso', image['iso_sha256'])
        firmware = recipe.read_json(recipe.ROOT / 'boot/dependencies.json')['firmware']
        code = recipe.checked(args.firmware / 'code.fd', firmware['code']['unpacked_sha256'])
        variables = recipe.checked(args.firmware / 'vars.fd', firmware['vars']['unpacked_sha256'])
        qemu = recipe.checked(args.qemu, result['qemu'])
        before = recipe.written_native_media_snapshot(disk, expected_sha256=result['after'])
        stage = session / ('read-' + args.section + '-' + args.after)
        stage.mkdir(mode=0o700)
        shutil.copyfile(variables, stage / 'vars.fd')
        argv = recipe.command(qemu, iso, code, stage / 'vars.fd', disk)
        row = dict(command=argv, disk_before=before, disk_identity=identity, status='failed',
                   section=args.section, development=True, checkpoint=checkpoint,
                   operation=image['operation'], image_report_sha256=args.image_report_sha256,
                   parent_sha256=args.parent_sha256)
        recipe.write_json(stage / 'attempt.json', row)
        raw, transport = serial.capture(argv, file_limit=recipe.FIXTURE_BYTES + 8192,
                                       ready_marker=b'NATIVE MEMORY admitted slot=0 generation=1 ')
        (stage / 'uart.bin').write_bytes(raw)
        row.update(transport=transport, uart_sha256=hashlib.sha256(raw).hexdigest())
        try:
            preserved = observe(raw, transport)
            require(recipe.identity(disk) == identity, 'disk replaced')
            row['disk_after'] = recipe.written_native_media_snapshot(disk, expected_sha256=before['sha256'])
            require(reference is None or reference == preserved, 'development preservation digest changed')
            row.update(preserved_sha256=preserved, status='passed')
        finally:
            recipe.write_json(stage / 'result.json', row)
        print(args.after, 'development readback passed', preserved)


def run(args):
    if args.development:
        require(args.after in DEVELOPMENT_STAGES, 'wrong development export')
        return development_run(args)
    require(args.after in STAGES, 'wrong scripted export')
    session = args.session.absolute()
    require(not session.is_symlink() and session.is_dir() and session.stat().st_uid == os.getuid()
            and session.stat().st_mode & 0o077 == 0, 'expected private owned session')
    with recipe.regular(session / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        checkpoint = min(STAGES.index(args.after), 13)
        prefix = 'read-' + args.section + '-'
        stage = session / (prefix + args.after)
        parent = recipe.checked(session / args.after / 'result.json', args.parent_sha256)
        result = recipe.read_json(parent)
        obs = result['observed']
        expected = 'removal' if checkpoint else 'import-run'
        require(removal.stopped(result) and result['role'] == obs['role'] == expected
                and obs.get('checkpoint', 0) == checkpoint, 'unconfirmed or wrong parent export')
        disk = session / 'native-namespace.raw'
        identity = recipe.identity(disk)
        require(identity == result['disk_identity'], 'changed disk identity')
        image = recipe.read_json(recipe.checked(args.image / 'observer.json', args.image_report_sha256))
        require(image['status'] == 'prepared' and image['readonly'] is True and image['section'] == args.section
                and image['checkpoint'] == checkpoint and image['intent_sha256'] == obs.get('intent_sha256')
                and (not checkpoint or image['operation'] == obs['operation']),
                'wrong observer or checkpoint')
        if args.section == 'tools':
            other = recipe.read_json(recipe.regular(session / ('read-original-' + args.after) / 'result.json'))
            require(other['status'] == 'passed' and other['section'] == 'original'
                    and other['parent_sha256'] == args.parent_sha256 and other['operation'] == image['operation']
                    and other['disk_identity'] == identity
                    and other['disk_after']['sha256'] == result['disk_after']['sha256'],
                    'missing original-file observation of this same export')
        reference = None
        if checkpoint:
            baseline = recipe.read_json(recipe.regular(session / (prefix + 'reboot-import-run') / 'result.json'))
            require(baseline['status'] == 'passed' and baseline['disk_identity'] == identity
                    and baseline['operation'] == image['operation'], 'missing matching baseline')
            reference = baseline['preserved_sha256']
        iso = recipe.checked(args.image / 'aether.iso', image['iso_sha256'])
        boot = recipe.read_json(recipe.ROOT / 'boot/dependencies.json')['firmware']
        code = recipe.checked(args.firmware / 'code.fd', boot['code']['unpacked_sha256'])
        variables = recipe.checked(args.firmware / 'vars.fd', boot['vars']['unpacked_sha256'])
        qemu = recipe.checked(args.qemu, result['qemu_sha256'])
        before = recipe.written_native_media_snapshot(disk, expected_sha256=result['disk_after']['sha256'])
        stage.mkdir(mode=0o700)
        shutil.copyfile(variables, stage / 'vars.fd')
        # The ABI14 virtio driver rejects a hardware read-only feature bit.
        # The controller grants only READ1. Verify the whole stopped image too.
        argv = recipe.command(qemu, iso, code, stage / 'vars.fd', disk)
        row = dict(command=argv, disk_before=before, disk_identity=identity, status='failed', section=args.section,
                   image_report_sha256=args.image_report_sha256, parent_sha256=args.parent_sha256,
                   checkpoint=checkpoint, operation=image['operation'])
        recipe.write_json(stage / 'attempt.json', row)
        raw, transport = serial.capture(argv, file_limit=recipe.FIXTURE_BYTES + 8192,
                                        ready_marker=b'NATIVE MEMORY admitted slot=0 generation=1 ')
        (stage / 'uart.bin').write_bytes(raw)
        row.update(transport=transport, uart_sha256=hashlib.sha256(raw).hexdigest())
        try:
            preserved = observe(raw, transport)
            require(recipe.identity(disk) == identity, 'disk replaced')
            row['disk_after'] = recipe.written_native_media_snapshot(disk, expected_sha256=before['sha256'])
            require(reference is None or preserved == reference, 'unrelated data changed')
            row.update(preserved_sha256=preserved, status='passed')
        finally:
            recipe.write_json(stage / 'result.json', row)
        print(args.after, 'readback passed', preserved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('after', choices=(*STAGES, *DEVELOPMENT_STAGES))
    parser.add_argument('--development', action='store_true', help='observe a confirmed compiler image export')
    parser.add_argument('session', type=Path)
    for name in ('image', 'qemu', 'firmware'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--image-report-sha256', required=True)
    parser.add_argument('--parent-sha256', required=True)
    parser.add_argument('--section', choices=('original', 'tools'), required=True)
    try:
        run(parser.parse_args())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] package readback: ' + ascii(str(error)) + '\n')


if __name__ == '__main__':
    main()
