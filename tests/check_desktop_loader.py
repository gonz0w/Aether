#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Exercise desktop loader bodies on real inputs. Never run the input ELFs."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

from test_native_cleanup import block

ROOT = Path(__file__).resolve().parents[1]


def harness():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    functions = '''
        addPage byte desktopPageFault memoryOperation memoryError arenaEnd readUserBytes copy word load imagePreflight copyPreflight
        processSlot threadedSlot handle lookup ownedChannel desktopConsoleStat desktopOperationAllowed
        launchOperation copyOperation execOperation launchStack imageOperation
        importEnabled queryEnabled hashLastSlot
    '''.split()
    source = (ROOT / 'tests/desktop_loader.zig').read_text()
    methods = ('reservePage', 'cancelPage', 'copyDesktop', 'releaseImage',
               'dropPage', 'ensurePrivate', 'userLeaf', 'publishLeaf',
               'anonOperation', 'launchDestination', 'desktopDestination', 'pid', 'desktopDomain',
               'runtimeImage')
    source = source.replace('// DESKTOP_METHODS', '\n'.join(
        block(native, 'fn ' + name + '(') for name in methods))
    source += '\n'.join(block(native, 'fn ' + name + '(') for name in functions)
    return source.replace('@import("../../native_channel.zig")',
                          '@import("kernel/native_channel.zig")')


def envelope(wm, mfl, owner):
    # Exercise the exact framing and both admission layers on host storage.
    # Module bytes stand in for the engine and third cache. Entropy is
    # inert. Never pass the host fixture to a guest.
    def image(path):
        with path.open('rb') as stream:
            data = stream.read(5 * 1024 * 1024 + 1)
        if not 0 < len(data) <= 5 * 1024 * 1024:
            raise ValueError('desktop image outside its file budget')
        return data

    manager, module = image(wm), image(mfl)
    inner = struct.pack('<8sIIII88x', b'AENMX013', len(manager),
                        len(module), len(module), len(owner))
    inner += manager + module + module + owner
    return struct.pack('<8sII32x', b'AENFS020', len(module), len(inner)) + module + inner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manager', type=Path)
    parser.add_argument('module', type=Path)
    args = parser.parse_args()
    deadline = time.monotonic() + 300
    with tempfile.TemporaryDirectory(prefix='aether-desktop-') as directory:
        work = Path(directory)
        subprocess.run([sys.executable, ROOT / 'tests/check_desktop_traffic.py',
                        '--record-dir', work], check=True, cwd=ROOT, timeout=180)
        owner = work / 'owner.bin'
        subprocess.run([sys.executable, ROOT / 'sys-init/scripts/measure-desktop-owner.py',
                        '--output', owner], check=True, cwd=ROOT,
                       timeout=min(180, deadline - time.monotonic()))
        (work / 'test-envelope').write_bytes(
            envelope(args.manager, args.module, owner.read_bytes()))
        (work / 'kernel').symlink_to(ROOT / 'kernel', target_is_directory=True)
        (work / 'host.zig').write_text(harness())
        enabled = ['desktop', 'process_exec', 'memory', 'process_copy', 'threads']
        disabled = ['memory_no_grant', 'entropy', 'service_channel', 'exec_copy',
                    'exec_early', 'exec_token', 'signal_actions', 'copy_signals',
                    'copy_lose_anonymous', 'copy_share', 'copy_skip_zero',
                    'copy_fail_stage', 'socket_link', 'threads_skip_pin',
                    'wait_skip_pin', 'memory_deny_protect_once', 'memory_skip_protect',
                    'memory_skip_zero']
        (work / 'options.zig').write_text(''.join(
            f'pub const native_{name} = {str(name in enabled).lower()};\n'
            for name in enabled + disabled))
        env = dict(os.environ)
        env.setdefault('ZIG_LOCAL_CACHE_DIR', str(work / 'cache'))
        env.setdefault('ZIG_GLOBAL_CACHE_DIR', str(work / 'global'))
        subprocess.run(['zig', 'build-exe', '-OReleaseSafe', '-femit-bin=loader',
                        '--dep', 'build_options',
                        '-Mroot=host.zig', '-Mbuild_options=options.zig'],
                       cwd=work, env=env, check=True,
                       timeout=min(180, deadline - time.monotonic()))

        for args in ([], ['--staged']):
            subprocess.run([work / 'loader', *args], cwd=work, check=True,
                           timeout=min(180, deadline - time.monotonic()))


if __name__ == '__main__':
    main()
