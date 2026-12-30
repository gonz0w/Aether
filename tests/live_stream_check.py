# SPDX-License-Identifier: BSD-2-Clause
"""Compile the isolated visible-owner dispatcher diagnostic on the host."""
from pathlib import Path
import os
import runpy
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT / 'sys-init/prototypes/native-filesystem-session'


def run(work):
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    env = dict(os.environ, RUSTUP_TOOLCHAIN='1.98.0')
    config = runpy.run_path(str(ROOT / 'sys-init/scripts/check-desktop-owner.py'))
    flags = ['--edition=2024', '-Dwarnings']
    for name in (*config['PROFILE'], 'native_desktop_file', 'native_desktop_services',
                 'native_desktop_visible', 'native_desktop_installed'):
        flags.extend(['--cfg', name])

    def command(args):
        remaining = 120 - (time.monotonic() - started)
        if remaining <= 0:
            raise RuntimeError('live stream diagnostic exceeded 120 seconds')
        result = subprocess.run([str(arg) for arg in args], cwd=ROOT, env=env,
                                capture_output=True, timeout=min(60, remaining))
        if len(result.stdout) > 4 * 1024 * 1024 or len(result.stderr) > 4 * 1024 * 1024:
            raise RuntimeError('live stream diagnostic output exceeds 4 MiB')
        if result.returncode:
            raise RuntimeError(result.stdout.decode(errors='replace') +
                               result.stderr.decode(errors='replace'))
        if sum(p.stat().st_size for p in work.rglob('*') if p.is_file()
               and not p.is_symlink()) > 80 * 1024 * 1024:
            raise RuntimeError('live stream diagnostic exceeds 80 MiB')
        return result.stdout.decode()

    # These compile inputs are never used for a launch or image admission.
    pin = work / 'unexecuted-program-manifest'
    tags = ('manager', 'module', 'xserver', 'goclient', 'display', 'terminal')
    pin.write_bytes(b'AEDSK003' + bytes(8) + b''.join(
        tag.encode().ljust(8, b'\0') + (1).to_bytes(8, 'little') + bytes(40)
        for tag in tags))
    argv = work / 'unexecuted-manager-argv'
    argv.write_bytes(b'/usr/local/bin/fvwm3\n-d\n:0\n-c\nModulePath '
                     b'/usr/local/libexec/fvwm3/1.1.6\n-c\nStyle * '
                     b'TileCascadePlacement, ClickToFocus\n')
    env.update(AETHER_DESKTOP_MANIFEST=str(pin), AETHER_VISIBLE_ARGV=str(argv))

    def dependencies(directory, target_flags):
        deps = ['-Ldependency=' + str(directory)]
        for name, dependency in config['crates'](ROOT, program=True):
            if name == 'owner_runtime':
                continue
            target = directory / ('lib' + name + '.rlib')
            command(['rustc', *flags, *deps, *target_flags, '--crate-type=lib',
                     '--crate-name=' + name, dependency, '-o', target])
            deps.extend(['--extern', name + '=' + str(target)])
        return deps

    deps = dependencies(work, [])
    stage = work / 'owner'
    stage.mkdir()
    for source in OWNER.glob('*.rs'):
        if source.name != 'visible_owner.rs':
            (stage / source.name).symlink_to(source)
    source = stage / 'visible_owner.rs'
    (stage / 'live_streams.rs').symlink_to(ROOT / 'tests/live_streams.rs')
    source.write_text((OWNER / 'visible_owner.rs').read_text() + '\npub mod live_streams;\n')
    digest = work / 'digest.o'
    command(['zig', 'build-obj', OWNER / 'query_digest.zig', '-O', 'ReleaseSmall',
             '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
             '-femit-bin=' + str(digest)])
    binary = work / 'live-streams'
    command(['rustc', *flags, *deps, '--test', '--crate-name=owner_runtime', source,
             '-Clink-arg=' + str(digest), '-o', binary])
    output = command([binary, 'live_streams::', '--test-threads=1'])
    if '1 passed; 0 failed;' not in output:
        raise RuntimeError('missing live stream diagnostic case')
    native = work / 'freestanding'
    native.mkdir()
    native_deps = dependencies(native, ['--target=x86_64-unknown-none'])
    command(['rustc', *flags, *native_deps, '--target=x86_64-unknown-none',
             '--crate-type=lib', '--crate-name=owner_runtime', source,
             '-o', native / 'libowner_runtime.rlib'])
    return output
