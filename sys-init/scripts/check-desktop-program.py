#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Test verified Owner staging with the actual AF07 client and SHA-256 object."""
from pathlib import Path
import hashlib
import os
import runpy
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
OWNER = ROOT / 'sys-init/prototypes/native-filesystem-session'


def main():
    config = runpy.run_path(str(Path(__file__).with_name('check-desktop-owner.py')))
    scratch = ROOT / '.desktop-scratch/program'
    scratch.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 300
    env = dict(os.environ, RUSTUP_TOOLCHAIN='1.98.0')
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        work = Path(directory)
        pin = work / 'program.pin'
        pin.write_bytes((4).to_bytes(8, 'little') + hashlib.sha256(b'abcd').digest())
        env['AETHER_DESKTOP_PROGRAM_PIN'] = str(pin)
        flags = ['--edition=2024', '-Dwarnings']
        for name in (*config['PROFILE'], 'native_desktop_file'):
            flags += ['--cfg', name]
        deps = ['-Ldependency=' + str(work)]

        def run(command):
            left = deadline - time.monotonic()
            if left <= 0:
                raise SystemExit('desktop program check exceeded 300s')
            subprocess.run(list(map(str, command)), env=env, check=True, timeout=min(180,left))
            if sum(p.stat().st_size for p in work.rglob('*') if p.is_file()) > 180 * 1024**2:
                raise SystemExit('desktop program scratch exceeded 180 MiB')

        digest = work / 'digest.o'
        run([shutil.which('zig'), 'build-obj', OWNER / 'query_digest.zig', '-O', 'ReleaseSmall',
             '-fno-strip', '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
             '-femit-bin=' + str(digest)])
        for name, source in config['crates'](ROOT, program=True):
            if name == 'owner_runtime':
                continue
            output = work / ('lib' + name + '.rlib')
            run(['rustc', *flags, *deps, '--crate-type=lib', '--crate-name=' + name,
                 source, '-o', output])
            deps += ['--extern', name + '=' + str(output)]
        controls = work / 'controls'
        run(['rustc', *flags, *deps, '--cfg', 'owner_control_host_trap', '--test',
             '--crate-name=owner_control', OWNER / 'owner_control.rs', '-o', controls])
        run([controls])
        binary = work / 'tests'
        run(['rustc', *flags, *deps, '--test', '--crate-name=desktop_program',
             OWNER / 'desktop_program.rs', '-Clink-arg=' + str(digest), '-o', binary])
        run([binary])


if __name__ == '__main__':
    main()
