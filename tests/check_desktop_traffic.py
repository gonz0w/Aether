#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Host-only actual C request -> Rust Owner -> actual C reply replay.

Run from the repository with --cc pointing to the selected Clang. Temporary
outputs stay under .desktop-scratch/traffic and are removed after completion.
This does not execute the manager/module images or qualify Aether execution.
"""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'userland/experiments/filesystem-service'
UNITS = ('fd-client', 'fd-facade', 'fd-routing', 'fd-table', 'fd-write',
         'fd-pipe', 'fd-replace', 'fd-session', 'fd-redirect', 'fd-native',
         'fd-context', 'fd-startup', 'fd-fork-frame', 'fd-fork-stage',
         'fd-libc', 'fd-exec', 'fd-desktop')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default='/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang')
    parser.add_argument('--record-dir', type=Path,
                        help='write packed arguments to a fresh loader directory')
    args = parser.parse_args()
    if not Path(args.cc).is_file():
        raise SystemExit('selected Clang unavailable: ' + args.cc)
    deadline = time.monotonic() + 300
    scratch = ROOT / '.desktop-scratch/traffic'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='joined-', dir=scratch) as temporary:
        work = Path(temporary)
        env = dict(os.environ, TMPDIR=str(work))

        def run(command):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('300-second focused desktop traffic deadline')
            subprocess.run([str(item) for item in command], cwd=ROOT, env=env,
                           check=True, timeout=min(180, remaining))
            if sum(path.stat().st_size for path in work.rglob('*')
                   if path.is_file()) > 80 * 1024 * 1024:
                raise ValueError('desktop traffic scratch exceeds 80 MiB')

        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], cwd=ROOT,
                                      env=env, timeout=30, text=True).strip()
        run([args.cc, '--version'])
        common = [args.cc, '-std=c11', '-Wall', '-Wextra', '-Werror',
                  '-isysroot', sdk, '-I', SOURCE]
        connections = ROOT / 'user/native-connections'
        run([*common, '-DAEFD_DESKTOP_HOST_TEST', connections / 'desktop-rebind.c',
             connections / 'desktop-rebind-tests.c', '-o', work / 'rebind'])
        run([work / 'rebind'])
        cases = [
            ('stock-arguments', ['-DAEFD_DESKTOP_STOCK'], ['desktop', 'desktop-tests']),
            ('stock-exec', ['-DAEFD_DESKTOP', '-DAEFD_DESKTOP_HOST_TEST', '-DAEFD_DESKTOP_STOCK'],
             ['desktop', 'exec-native', 'desktop-exec-tests']),
            ('arguments', [], ['desktop', 'desktop-tests']),
            ('exec', ['-DAEFD_DESKTOP', '-DAEFD_DESKTOP_HOST_TEST'],
             ['desktop', 'exec-native', 'desktop-exec-tests']),
            ('entry', ['-Dfcntl=aefd_desktop_test_fcntl'],
             ['desktop', 'desktop-native', 'desktop-entry-tests']),
            ('terminal-entry', ['-Dfcntl=aefd_desktop_test_fcntl', '-DAEFD_XCB_TERMINAL'],
             ['desktop', 'desktop-native', 'desktop-entry-tests']),
            ('socket', ['-DAEFD_DESKTOP', '-DAEFD_FORK_BINDINGS', '-DAEFD_EXEC_BINDINGS'],
             ['desktop-socket', 'desktop-socket-tests']),
            ('io', ['-DAEFD_DESKTOP'], ['desktop-io', 'desktop-io-tests']),
        ]
        for name, flags, units in cases:
            run([*common, *flags, *[SOURCE / f'fd-{u}.c' for u in units],
                 '-o', work / name])
            run([work / name])
        binary = work / 'desktop-traffic'
        run([args.cc, '-std=c17', '-D_POSIX_C_SOURCE=200809L',
             '-DAEFD_DESKTOP', '-DAEFD_FORK_BINDINGS', '-DAEFD_EXEC_BINDINGS',
             '-Wall', '-Wextra', '-Werror', '-isysroot', sdk, '-I', SOURCE,
             ROOT / 'tests/desktop_traffic.c',
             *[SOURCE / (unit + '.c') for unit in UNITS], '-o', binary])
        run([binary, 'generate', work])
        requests = {name: hashlib.sha256((work / name).read_bytes()).hexdigest()
                    for name in ('manager-requests.bin', 'child-requests.bin',
                                 'module-requests.bin', 'steps.txt')}
        # Finish with the ordinary profile so the loader receives its
        # original argument records. Replay both sets of real replies.
        for selection in (['--joint'], []):
            run([sys.executable, '-B', ROOT / 'sys-init/scripts/check-desktop-owner.py',
                 '--traffic-dir', work, *selection])
            for name, digest in requests.items():
                if hashlib.sha256((work / name).read_bytes()).hexdigest() != digest:
                    raise ValueError('Owner changed C-generated traffic: ' + name)
            run([binary, 'replay', work])
            if selection:
                for role in ('manager', 'exec'):
                    raw = (work / (role + '-arguments.bin')).read_bytes()
                    if len(raw) != 512 or struct.unpack_from('<H', raw, 2)[0] != 4:
                        raise ValueError('missing joint environment')
                    start = 128 + struct.unpack_from('<H', raw, 62)[0]
                    if raw[start:].split(b'\0', 1)[0] != b'AETHER_IPC_CHECK=1':
                        raise ValueError('wrong joint selection')
        # Pass the exact records captured at launch and replacement to the
        # kernel loader harness. No separately encoded argument fixture.
        for source, name, count in [('manager', 'manager', 7), ('exec', 'module', 6)]:
            raw = (work / f'{source}-arguments.bin').read_bytes()
            if len(raw) != 512 or struct.unpack_from('<HH', raw) != (count, 3):
                raise ValueError('Owner returned a malformed argument record')
            if name == 'module':
                offsets = struct.unpack_from('<6H', raw, 16)
                argv = [raw[128+i:].split(b'\0', 1)[0] for i in offsets]
                if argv != [b'/usr/local/libexec/fvwm3/1.1.6/FvwmMFL',
                            b'6', b'3', b'none', b'0', b'8']:
                    raise ValueError('Owner changed the module invocation')
            if args.record_dir:
                with (args.record_dir / f'{name}-arguments.bin').open('xb') as out:
                    out.write(raw)
        print('PASS host traffic through C helpers and Rust Owner')


if __name__ == '__main__':
    main()
