# SPDX-License-Identifier: BSD-2-Clause
"""Freeze host-verified inputs for review. No VM or installation operation."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'userland/experiments/go-runtime')]
import audit_desktop
import desktop_smoke
import desktop_checkpoint_files as peers
import fileio_batch
import fileio_build

FILES = {
    'parent': '65a032be0deac2153cc3a8cb9c32819c97367ca92f2bdeab3470d46fd458d939',
    'backend': '8b7a50cf40b44e354bd00876a7ced78a85c44e34cdc5f41721d2e44671d6396e',
    'child': '4834717428d2c7b7364eed47b70a9a6e4c65c75fdf7518b3148c435d91c1141a',
    'broker': '1c98115f8e0e967121048461a2000b72d25de0148922c9b93ccfebab98a8a594',
}
# #448 used the diskless libxcb build. The installed server is not a substitute.
DRAWING = {
    'Xvfb.elf': 'd6c400551a35a71e94fe165fefcdac1103795e4472a12005039f9692b52c3921',
    'draw-client.elf': 'e571fe7d7b471dde18b24adc97385e402e917e5bbfdf34b02c3ceb5252820362',
    'desktop-owner.raw': 'ab1e6964f3f3bc18229e42982cca933c337b2ce1ad07e50cb53db58a1e0b6dd4',
}
BASELINE = {
    'kit.json': 'eaf9db499a17d3d5a8f79df372dc2fa6152c03add85c41ccbccf245e1de2490c',
    'seed/install/aether.iso': '862cc5ecd928a604c732ff914759adf9b692ea71b41c6a84b374e58fbad0e248',
    'cold/install/aether.iso': '9114c58d7bdc627f07bc73f3d914ec12e685e67680128c2b5429d9ce16a51937',
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, limit, pin=None):
    peers.require(path.is_file() and not path.is_symlink(), 'expected regular file ' + path.name)
    with path.open('rb') as source:
        data = source.read(limit + 1)
    peers.require(0 < len(data) <= limit, 'size outside bound ' + path.name)
    if pin is not None:
        peers.require(digest(data) == pin, 'identity drift ' + path.name)
    return data


def files(parent, workers):
    go = json.loads(read(parent / 'receipt.json', 1024 * 1024))
    other = json.loads(read(workers / 'receipt.json', 1024 * 1024))
    peers.require(go['profile'] == 'abi9-file-parent' and go['guest'] == 'not-run'
                  and go['sha256'] == FILES['parent'] and go['sources'] == fileio_build.inventory()
                  and go['compiler_archive'] == fileio_build.fit.PIN and not go.get('failure'),
                  'wrong Go build')
    peers.require(other['schema'] == 'aether-desktop-file-peers-v1' and other['status'] == 'pass'
                  and other['sources'] == peers.inventory() and other['native'] == 'not-run'
                  and {k: v['sha256'] for k, v in other['artifacts'].items()} ==
                  {k: v for k, v in FILES.items() if k != 'parent'}, 'wrong file peers')
    return fileio_batch.envelope(read(parent / 'parent.elf', 1048576),
                                 read(workers / 'backend.elf', 1048576),
                                 read(workers / 'child.elf', 1048576),
                                 read(workers / 'broker.raw', 8192), FILES)


def drawing(server, draw):
    return desktop_smoke.bundle(
        read(server, 1536 * 1024, DRAWING['Xvfb.elf']),
        read(draw / 'draw-client.elf', 1024 * 1024, DRAWING['draw-client.elf']),
        read(draw / 'desktop-owner.raw', 16384, DRAWING['desktop-owner.raw']))


def admission(payloads):
    with tempfile.TemporaryDirectory(dir=ROOT / 'zig-out', prefix='admit-') as tmp:
        work = Path(tmp)
        for name, data in payloads.items():
            (work / name).write_bytes(data)
        (work / 'kernel').symlink_to(ROOT / 'kernel', target_is_directory=True)
        (work / 'check.zig').write_bytes((ROOT / 'tests/desktop_checkpoint.zig').read_bytes())
        result = subprocess.run(['zig', 'test', 'check.zig', '--test-filter', 'checkpoint keeps',
                                 '--cache-dir', 'cache', '--global-cache-dir', 'global'],
                                cwd=work, timeout=180, capture_output=True, text=True)
        peers.require(result.returncode == 0 and 'All 1 tests passed.' in result.stderr,
                      'loader verification failed: ' + result.stderr[:2048])


def prepare(parent, workers, server, draw, installed, output):
    scratch = ROOT / 'zig-out'
    scratch.mkdir(exist_ok=True)
    peers.require(output.parent.resolve() == scratch.resolve() and output.name.startswith('checkpoint-'),
                  'use a new zig-out/checkpoint-* directory')
    output.mkdir(mode=0o700, exist_ok=False)
    payloads = {'files.bin': files(parent, workers), 'drawing.bin': drawing(server, draw)}
    admission(payloads)
    for name, pin in BASELINE.items():
        read(installed / 'serial-kit' / name, 32 * 1024 * 1024, pin)
    providers = audit_desktop.order_providers(installed / 'visible-pkg')
    report = dict(schema='desktop-native-inputs-v1', host_only=True, guest='not-run',
                  qualified=False, installed_attempt='spent', baseline=BASELINE,
                  providers=providers, files=FILES, drawing=DRAWING,
                  selections=dict(offline=audit_desktop.PLANNED_OFFLINE,
                                  network=audit_desktop.PLANNED_NETWORK,
                                  order=audit_desktop.OFFLINE_SLATE_ORDER),
                  envelopes={name: digest(data) for name, data in payloads.items()})
    for name, data in payloads.items():
        (output / name).write_bytes(data)
        read(output / name, len(data), report['envelopes'][name])
    # Write the receipt last. A partial directory cannot represent a freeze.
    raw = (json.dumps(report, sort_keys=True, indent=2) + '\n').encode()
    (output / 'receipt.json').write_bytes(raw)
    print('Host inputs only', digest(raw))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('parent', 'workers', 'server', 'draw', 'installed', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    prepare(**vars(parser.parse_args()))
