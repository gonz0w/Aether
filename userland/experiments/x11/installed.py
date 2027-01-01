# SPDX-License-Identifier: BSD-2-Clause
"""Pin a reviewed installed descriptor archive for the native X.Org build."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def selected_files(descriptor):
    service = ROOT / 'userland/experiments/filesystem-service'
    names = [descriptor, service / 'desktop-service.py', service / 'aether_desktop_socket.h',
             service / 'native-trap-vendor.h', service / 'startup-identity-vendor.h']
    names += list((ROOT / 'userland/experiments/filesystem-service').glob('fd-*.c'))
    names += list((ROOT / 'userland/experiments/filesystem-service').glob('fd-*.h'))
    names += list((ROOT / 'userland/experiments/native-service-runtime').glob('*.c'))
    names += list((ROOT / 'userland/experiments/native-service-runtime').glob('*.h'))
    names += [ROOT / 'userland/experiments/native-service-runtime/build.py',
              *[Path(__file__).with_name(name) for name in (
                  'installed.py', 'server.py', 'build.py', 'dependencies.py',
                  'keymap.py', 'installed.c', 'precompiled-keymap.c',
                  'devices.c', 'devices-input.h', 'display-producer.h')]]
    return names


def prepare(descriptor, expected, output):
    if descriptor.is_symlink():
        raise ValueError('descriptor symlink refused')
    descriptor = descriptor.resolve(strict=True)
    if not descriptor.is_relative_to(ROOT) or descriptor.is_symlink():
        raise ValueError('descriptor must be a local regular input')
    if hashlib.sha256(descriptor.read_bytes()).hexdigest() != expected:
        raise ValueError('descriptor archive differs from reviewed pin')
    names = selected_files(descriptor)
    files = {}
    for path in names:
        if path.is_symlink() or not path.is_file():
            raise ValueError('regular source inputs required')
        files[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    if files[str(descriptor.relative_to(ROOT))] != expected:
        raise ValueError('descriptor changed during preparation')
    manifest = {'launch_abi': 'aether-installed-af-unix-v1', 'root': str(ROOT),
                'descriptor': str(descriptor.relative_to(ROOT)), 'files': files}
    with output.open('x') as stream:
        stream.write(json.dumps(manifest, indent=2) + '\n')
    return hashlib.sha256(output.read_bytes()).hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--descriptor', type=Path, required=True)
    parser.add_argument('--descriptor-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(prepare(args.descriptor, args.descriptor_sha256, args.output))
