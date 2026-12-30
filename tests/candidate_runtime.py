# SPDX-License-Identifier: BSD-2-Clause
"""Build isolated freestanding diagnostic exports for the private ABI 17 client."""
from pathlib import Path
import hashlib
import json
import os
import re
import runpy
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT / 'sys-init/prototypes/native-filesystem-session'


def build(work, host=False):
    work = Path(work).resolve()
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    started = time.monotonic()
    env = dict(os.environ, RUSTUP_TOOLCHAIN='1.98.0')
    config = runpy.run_path(str(ROOT / 'sys-init/scripts/check-desktop-owner.py'))
    flags = ['--edition=2024', '-Dwarnings', '-Copt-level=s']
    target_flags = [] if host else ['--target=x86_64-unknown-none', '-Cpanic=abort']
    for name in (*config['PROFILE'], 'native_desktop_file', 'native_desktop_services',
                 'native_desktop_visible', 'native_desktop_installed', 'native_interactive'):
        flags.extend(['--cfg', name])

    def command(args):
        remaining = 120 - (time.monotonic() - started)
        if remaining <= 0:
            raise RuntimeError('candidate runtime build exceeded 120 seconds')
        result = subprocess.run([str(arg) for arg in args], cwd=ROOT, env=env,
                                capture_output=True, timeout=min(60, remaining))
        if max(len(result.stdout), len(result.stderr)) > 4 * 1024 * 1024:
            raise RuntimeError('candidate runtime output exceeds 4 MiB')
        if result.returncode:
            raise RuntimeError(result.stdout.decode(errors='replace') +
                               result.stderr.decode(errors='replace'))
        size = sum(p.stat().st_size for p in work.rglob('*')
                   if p.is_file() and not p.is_symlink())
        if size > 80 * 1024 * 1024:
            raise RuntimeError('candidate runtime output exceeds 80 MiB')
        return result.stdout.decode()

    # Structural metadata enables the real dispatcher compilation. The
    # preflight never admits these placeholder records as process images.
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
    stage = work / 'stage'
    stage.mkdir()
    for source in OWNER.glob('*.rs'):
        if source.name != 'visible_owner.rs':
            (stage / source.name).symlink_to(source)
    for name in ('live_streams.rs', 'candidate_runtime.rs'):
        (stage / name).symlink_to(ROOT / 'tests' / name)
    source = stage / 'visible_owner.rs'
    source.write_text((OWNER / 'visible_owner.rs').read_text().replace(
                      '#![no_std]', '#![cfg_attr(not(test), no_std)]') +
                      '\nmod live_streams;\nmod candidate_runtime;\n#[allow(dead_code)] mod seat;\n' +
                      '#[cfg(not(test))]\n#[panic_handler]\nfn diagnostic_panic(_: &core::panic::PanicInfo) -> ! {\n'
                      '    unsafe { core::arch::asm!("ud2", options(noreturn)); }\n}\n')
    seat = ROOT / 'user/display'
    prefix = (seat / 'desktop.rs').read_text().split('#[cfg(not(test))]')[0]
    prefix = '\n'.join(line for line in prefix.splitlines()
                       if not line.startswith(('#!', '//!')))
    (stage / 'seat.rs').write_text(prefix + '\nmod candidate_seat;\n')
    seat_modules = stage / 'seat'
    seat_modules.mkdir()
    for name, origin in [('scanout.rs', seat / 'scanout.rs'),
                         ('escape.rs', seat / 'escape.rs'),
                         ('candidate_seat.rs', ROOT / 'tests/candidate_seat.rs')]:
        (seat_modules / name).symlink_to(origin)
    native = work / 'deps'
    native.mkdir()
    deps = ['-Ldependency=' + str(native)]
    for name, dependency in config['crates'](ROOT, program=True):
        if name == 'owner_runtime':
            continue
        target = native / ('lib' + name + '.rlib')
        command(['rustc', *flags, *deps, *target_flags,
                 '--crate-type=lib', '--crate-name=' + name, dependency, '-o', target])
        deps.extend(['--extern', name + '=' + str(target)])
    if host:
        helper = work / 'live_seat.o'
        command(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                 '-I', ROOT / 'userland/experiments/x11', '-c',
                 ROOT / 'tests/live_seat.c', '-o', helper])
        digest = work / 'digest.o'
        command(['zig', 'build-obj', OWNER / 'query_digest.zig', '-O', 'ReleaseSmall',
                 '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
                 '-femit-bin=' + str(digest)])
        binary = work / 'candidate-runtime-test'
        command(['rustc', *flags, *deps, '--test', '--crate-name=candidate_runtime',
                 '-Clink-arg=' + str(helper), '-Clink-arg=' + str(digest), source, '-o', binary])
        output = command([binary, 'candidate_runtime::', '--test-threads=1'])
        if '1 passed; 0 failed;' not in output:
            raise RuntimeError('candidate runtime entrypoint test missing')
        (work / 'host-check.txt').write_text(output)
        return binary

    library = work / 'libcandidate_runtime.a'
    command(['rustc', *flags, *deps, *target_flags,
             '--crate-type=staticlib', '--crate-name=candidate_runtime',
             '-Clto=fat', '-Ccodegen-units=1',
             '--emit=link=' + str(library) + ',asm=' + str(library.with_suffix('.s')), source])
    assembly = library.with_suffix('.s')
    if not assembly.is_file():
        assembly = work / 'libcandidate_runtime.s'
    text = assembly.read_text()
    if re.search(r'^\s*(?:syscall|sysenter)\b', text, re.MULTILINE):
        raise RuntimeError('candidate runtime contains a syscall instruction')
    for name in ('candidate_streams', 'candidate_seat'):
        if not re.search(r'^' + name + ':', text, re.MULTILINE):
            raise RuntimeError('candidate export missing ' + name)
    if re.search(r'\bsubq\s+%[^,\n]+,\s*%rsp', text):
        raise RuntimeError('candidate runtime has a dynamic stack adjustment')
    frames = []
    for _, body in re.findall(r'^([\w.$]+):\n(.*?\.cfi_endproc)', text, re.MULTILINE | re.DOTALL):
        values = [int(value) for value in re.findall(r'\.cfi_def_cfa_offset\s+(\d+)', body)]
        frames.append(max(values, default=8))
    if not frames or max(frames) > 16384 or sum(frames) > 24576:
        raise RuntimeError('candidate runtime Rust stack frames exceed reservation')
    # CFI frames include the return address and saved registers. The sum is
    # conservative for these nonrecursive probes. The final client admission
    # still accounts for C helpers and its enclosing XCB entry stack.
    report = dict(schema='candidate-runtime-v1', target='x86_64-unknown-none',
                  sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
                  bytes=library.stat().st_size, largest_rust_frame=max(frames),
                  sum_rust_frames=sum(frames),
                  native='not-run', inputs='unexecuted structural manifest')
    (work / 'runtime.json').write_text(json.dumps(report, indent=2) + '\n')
    return library
