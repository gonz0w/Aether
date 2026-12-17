#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check ordinary command refusal on a disposable overlay after checkpoint 1."""
import argparse
import fcntl
import importlib
import os
from pathlib import Path
import re
import shutil
import subprocess

removal = importlib.import_module('run-package-removal')
recipe = removal.trial.recipe
require = recipe.require


def verify(raw, transport):
    # Greeting supplies root and home. Five directory lookups, one replacement
    # lookup and seven metadata requests precede the directory guard (RPC 14).
    expected = rb'^AETHER HASH FAIL v=1 c=-22 p=cold-auth t=\d+ n=14 b=\d+\n'
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'startup-failure'
            and all(transport.get(field) for field in ('group_absent', 'host_stop_confirmed',
                    'stdout_eof', 'stderr_eof', 'capture_complete'))
            and transport.get('input_bytes') == 0 and len(raw) <= 65536
            and re.findall(rb'^NATIVE MEMORY admitted slot=(\d+) generation=(\d+) ', raw, re.M)
            == [(b'0', b'1')] and raw.count(b'AETHER HASH FAIL') == 1
            and re.search(expected, raw, re.M) and raw.count(b'AETHER PANIC:') == 1
            and raw.index(b'AETHER HASH FAIL') < raw.index(b'AETHER PANIC:')
            and b'AETHER PANIC: native supervisor terminated\n' in raw
            and b'AETHER IMPORT OWNER' not in raw and b'AETHER NATIVE BLOCK PASS' not in raw,
            'expected pending-package refusal before any shell launch')


def run(args):
    session = args.session.absolute()
    require(not session.is_symlink() and session.stat().st_uid == os.getuid()
            and session.stat().st_mode & 0o077 == 0, 'expected private owned session')
    with recipe.regular(session / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        observed = recipe.read_json(recipe.checked(session / 'read-tools-remove-01/result.json',
                                                   args.readback_sha256))
        first = recipe.read_json(recipe.checked(session / 'remove-01/result.json',
                                                observed['parent_sha256']))
        disk = session / 'native-namespace.raw'
        identity = recipe.identity(disk)
        require(observed['status'] == 'passed' and observed['checkpoint'] == 1
                and removal.stopped(first) and first['observed']['checkpoint'] == 1
                and identity == first['disk_identity'] == observed['disk_identity']
                and first['disk_after']['sha256'] == observed['disk_after']['sha256']
                and not (session / 'remove-02').exists(), 'wrong pending transaction or disk')
        clean = recipe.read_json(recipe.regular(session / 'reboot-import-list/result.json'))
        require(removal.stopped(clean) and identity == clean['disk_identity']
                and clean['observed']['input_set_sha256'] == first['observed']['input_set_sha256'],
                'missing successful clean list')
        meta = recipe.read_json(recipe.checked(args.image / 'image.json', clean['image_report_sha256']))
        removal.imports.validate_image(meta, 'import-list')
        image = recipe.checked(args.image / 'image/aether.iso', meta['iso_sha256'])
        boot = recipe.read_json(recipe.ROOT / 'boot/dependencies.json')['firmware']
        code = recipe.checked(args.firmware / 'code.fd', boot['code']['unpacked_sha256'])
        variables = recipe.checked(args.firmware / 'vars.fd', boot['vars']['unpacked_sha256'])
        qemu = recipe.checked(args.qemu, clean['qemu_sha256'])
        before = recipe.written_native_media_snapshot(disk, expected_sha256=first['disk_after']['sha256'])
        stage = session / 'pending-guard'
        stage.mkdir(mode=0o700)
        shutil.copyfile(variables, stage / 'vars.fd')
        argv = recipe.command(qemu, image, code, stage / 'vars.fd', disk)
        # This deliberate failed startup cannot attest a clean export. Allow
        # QEMU to discard all effects. The stopped parent must remain identical.
        index = argv.index('if=none,id=work,format=raw,cache=writeback,file=' + str(disk))
        argv[index] += ',snapshot=on'
        row = dict(status='failed', command=argv, disk_identity=identity, disk_before=before,
                   readback_sha256=args.readback_sha256, image_report_sha256=clean['image_report_sha256'])
        recipe.write_json(stage / 'attempt.json', row)
        raw, transport = removal.trial.capture(argv, file_limit=recipe.FIXTURE_BYTES + 8192,
                                               failure=True)
        (stage / 'uart.bin').write_bytes(raw)
        row.update(transport=transport, uart_sha256=recipe.digest(stage / 'uart.bin'))
        try:
            verify(raw, transport)
            require(recipe.identity(disk) == identity, 'changed disk')
            row['disk_after'] = recipe.written_native_media_snapshot(disk, expected_sha256=before['sha256'])
            row.update(status='passed', export='unverified', shell_admitted=False)
        finally:
            recipe.write_json(stage / 'result.json', row)
        print('pending guard refused list before shell admission')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session', type=Path)
    for name in ('image', 'qemu', 'firmware'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--readback-sha256', required=True)
    try:
        run(parser.parse_args())
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, '[FAILED] pending guard: ' + ascii(str(error)) + '\n')


if __name__ == '__main__':
    main()
