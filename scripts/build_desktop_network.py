#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Link the three installed network workers and check desktop ELF admission."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TARGET = 'x86_64-unknown-none'
RUST = ('rustc', '+1.98.0', '--edition=2024', '-Dwarnings')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def worker_commands(library):
    flags = [*RUST, '--target', TARGET, '-Cpanic=abort', '-Crelocation-model=static', '-Copt-level=s',
             '-Clto=fat', '-Ccodegen-units=1', '-Cstrip=symbols', '-Clink-arg=-Tuser/native-network/worker.ld',
             '--extern', f'aether_network={library}/libaether_network.rlib', '-L', f'dependency={library}/deps']
    for cfg in ('virtio_net', 'ipv4_link', 'tcp_link', 'socket_link', 'network_demo', 'desktop_network'):
        flags += ['--cfg', cfg]
    for name, role in [('netdrv', ['--cfg', 'service']), ('netstack', []), ('netcheck', ['--cfg', 'socket_client'])]:
        yield name, [*flags, *role, 'user/native-network/worker.rs']


def build(work):
    work = work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build'):
        raise ValueError('use a work directory under userland/build')
    if any(name.startswith('SMOLTCP_') for name in os.environ):
        raise ValueError('use the pinned default smoltcp configuration')
    work.mkdir(parents=True, exist_ok=True)
    roles = work / 'roles'
    roles.mkdir(mode=0o700)
    deadline = time.monotonic() + 300
    commands = []
    inputs = {str(p.relative_to(ROOT)): sha(p) for p in sorted((ROOT / 'user/native-network').glob('*')) if p.is_file()}
    inputs.update({str(p.relative_to(ROOT)): sha(p) for p in
        (ROOT / 'userland/experiments/network/Cargo.toml', ROOT / 'userland/experiments/network/Cargo.lock',
         Path(__file__).resolve(), ROOT / 'kernel/native_elf.zig', ROOT / 'kernel/native_launch.zig')})
    env = dict(os.environ,
               CARGO_TARGET_DIR=str(work / 'cargo'),
               RUSTFLAGS='-Cembed-bitcode=yes -Crelocation-model=static')

    def run(argv, cwd=ROOT):
        left = deadline - time.monotonic()
        if left <= 0:
            raise ValueError('desktop network build exceeded 300 seconds')
        argv = list(map(str, argv))
        result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=min(180, left))
        log = work / f'{len(commands):02d}.log'
        log.write_bytes((result.stdout + result.stderr)[-1024 * 1024:])
        commands.append(dict(argv=argv, cwd=str(cwd), returncode=result.returncode,
                             output_sha256=hashlib.sha256(result.stdout + result.stderr).hexdigest()))
        (work / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise ValueError(f'build failed, see {log}')
        return result.stdout

    run(['cargo', '+1.98.0', 'build', '--frozen', '--release', '--target', TARGET, '--features', 'demo-link'],
        ROOT / 'userland/experiments/network')
    library = work / 'cargo' / TARGET / 'release'
    tests = work / 'startup-tests'
    run([*RUST, '--test', 'user/native-network/desktop_startup.rs', '-o', tests])
    run([tests])
    for name, command in worker_commands(library):
        run([*command, '-o', roles / name])
        (roles / name).chmod(0o755)
    admission = '''const std = @import("std");
const elf = @import("native_elf.zig");
const launch = @import("native_launch.zig");
test "installed network workers fit the desktop loader" {
    inline for (.{ "netdrv", "netstack", "netcheck" }) |name| {
        const image = try elf.parseDesktop(@embedFile(name));
        try launch.layout(&image);
        std.debug.print("{s} admitted\\n", .{name});
    }
}
'''
    with tempfile.NamedTemporaryFile(mode='w', dir=ROOT / 'kernel', prefix='.desktop-network-', suffix='.zig') as source:
        source.write(admission)
        source.flush()
        args = ['zig', 'test', '--cache-dir', work / 'zig-cache', '--global-cache-dir', work / 'global-cache']
        for name in ('netdrv', 'netstack', 'netcheck'):
            args += ['--dep', name]
        args += ['-Mroot=' + source.name]
        for name in ('netdrv', 'netstack', 'netcheck'):
            args += [f'-M{name}={roles / name}']
        run(args)
    if any(sha(ROOT / name) != digest for name, digest in inputs.items()):
        raise ValueError('network source changed during build')
    receipt = dict(scope='host link and loader admission only', inputs=inputs, roles={
        name: dict(sha256=sha(roles / name), bytes=(roles / name).stat().st_size, mode='0755')
        for name in ('netdrv', 'netstack', 'netcheck')})
    (work / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True, type=Path)
    build(parser.parse_args().work)
