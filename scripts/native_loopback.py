# SPDX-License-Identifier: BSD-2-Clause
"""Build a single-use loopback image, or boot one reviewed digest offline."""
import hashlib
import os
import struct
import subprocess
import sys

from deps import ROOT, verify
from native_smoke import run

OUT = ROOT / 'userland/build/net200'
IMAGE = OUT / 'image'
ISO = IMAGE / 'aether.iso'
TARGET = 'x86_64-unknown-none'
PASS = b'AETHER NATIVE INIT PASS'


def command(args, cwd=ROOT, env=None):
    subprocess.run(args, cwd=cwd, check=True, timeout=180, env=env)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_protocol(out, *features):
    """Compile the pinned service for the standalone network workers."""
    if any(k.startswith('SMOLTCP_') for k in os.environ):
        raise ValueError('Use the pinned default smoltcp configuration')
    cargo = out / 'cargo'
    libs = cargo / TARGET / 'release'
    command(['cargo', '+1.98.0', 'build', '--frozen', '--release', '--target', TARGET, *features],
            cwd=ROOT / 'userland/experiments/network',
            env={**os.environ, 'RUSTFLAGS': '-Cembed-bitcode=yes -Crelocation-model=static',
                 'CARGO_HOME': str(ROOT / '.deps/net-cargo'),
                 'CARGO_TARGET_DIR': str(cargo)})
    return ['--extern', f'aether_network={libs}/libaether_network.rlib', '-L', f'dependency={libs}/deps']


def prepare():
    verify()
    IMAGE.mkdir(mode=0o700, parents=True)
    build_network_image(IMAGE, '-Dnative-loopback=true', build_protocol(OUT))


def build_network_image(image, profile, worker_args):
    """The isolated profiles use the same supervisor, layout and loader checks."""
    cache = ['--cache-dir', image.parent / 'zig', '--global-cache-dir', image.parent / 'global']
    rust = ['rustc', '+1.98.0', '--edition=2024', '--target', TARGET,
            '-Cpanic=abort', '-Crelocation-model=static', '-Copt-level=s',
            '-Clto=fat', '-Ccodegen-units=1', '-Cstrip=symbols']
    restart = profile == '-Dnative-firewall-restart=true'
    firewall = restart or profile == '-Dnative-firewall=true'
    demo = firewall or profile == '-Dnative-network-demo=true'
    tcp = demo or profile == '-Dnative-tcp=true'
    sockets = tcp or profile == '-Dnative-udp=true'
    shared = ['--cfg', 'socket_link'] if sockets else []
    if demo:
        shared += ['--cfg', 'network_demo']
    if restart:
        shared += ['--cfg', 'firewall_restart']
    if firewall:
        shared += ['--cfg', 'firewall_control']
    command([*rust, *shared, *(['--cfg', 'tcp_link'] if tcp else []),
             '-Clink-arg=-Tuser/native-launch/linker.ld', '-Clink-arg=--oformat=binary',
             'user/native-network/supervisor.rs', '-o', image / 'supervisor.raw'])
    workers = {'service': ['--cfg', 'service'], 'client': []}
    if sockets:
        workers['tcp-client' if tcp else 'udp-client'] = ['--cfg', 'socket_client']
    for name, role in workers.items():
        command([*rust, '-Clink-arg=-Tuser/native-network/worker.ld', *shared, *worker_args, *role,
                 'user/native-network/worker.rs', '-o', image / f'{name}.elf'])
    files = [image / f'{name}.elf' for name in workers] + [image / 'supervisor.raw']
    parts = [path.read_bytes() for path in files]
    bundle = image / 'init.bin'
    if firewall:
        header = struct.pack('<8sIIIIQ', b'AENFW002' if restart else b'AENFW001', *map(len, parts), 0)
    elif sockets:
        header = struct.pack('<8sIIIIQ', b'AENPG001', *map(len, parts), 0)
    else:
        header = struct.pack('<8sIIII', b'AENIN001', *map(len, parts), 0)
    bundle.write_bytes(header + os.urandom(16 * (10 if restart else 5 if firewall else len(workers))) + b''.join(parts))
    command(['zig', 'test', '--test-filter', 'native loopback admission', '--dep', 'bundle',
             '-Mroot=kernel/native_loopback_fit.zig', f'-Mbundle={bundle}', *cache])
    command(['zig', 'build', '-Dsmp=false', profile,
             f'-Dnative-c-image={bundle}', '-p', image, *cache])
    for path in [*files, bundle, image / 'aether.iso']:
        print(digest(path), path.name, path.stat().st_size)


def check_serial(data):
    lines = data.splitlines()
    terminals = [line for line in lines if line.startswith(b'NATIVE terminal slot=')]
    pair = [b'NATIVE terminal slot=0 generation=1 kind=1 detail=17',
            b'NATIVE terminal slot=1 generation=1 kind=1 detail=29']
    probe = b'NATIVE terminal slot=1 generation=2 kind=1 detail=33'
    cleanup = b'NATIVE supervisor result=100 reclaimed=3'
    if (sorted(terminals[:2]) != pair or terminals[2:] != [probe]
            or lines.count(cleanup) != 1 or lines.count(PASS) != 1
            or not lines.index(probe) < lines.index(cleanup) < lines.index(PASS)
            or b'AETHER PANIC:' in data or b'NATIVE fault' in data):
        raise RuntimeError('Unexpected native loopback terminal or cleanup record')


def boot(expected):
    if digest(ISO) != expected:
        raise ValueError('Image differs from the reviewed SHA-256')
    # One attempt, including a failed start. A new trial needs a fresh seed.
    (IMAGE / 'attempted').touch(exist_ok=False)
    run(ISO, marker=PASS)
    check_serial((IMAGE / 'native-serial.log').read_bytes())


if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        prepare()
    elif len(sys.argv) == 3 and sys.argv[1] == 'boot':
        boot(sys.argv[2])
    else:
        sys.exit('Usage: python3 -B scripts/native_loopback.py prepare | boot SHA256')
