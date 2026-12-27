# SPDX-License-Identifier: BSD-2-Clause
"""Derive the private network selection from the pinned two-terminal package."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PKG = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-development.py'))
ORIGINS = 'd4a2835b2d0eae06dbe3dbb9d98ba472b7bf7102400db21203a26c5bea9c6778'
PAYLOADS = '277af1a1eae3b1e091db4187fc6672118d63e89fa677525a30851e27a66c03e1'
NAMES = ('netdrv', 'netstack', 'netcheck')


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + '\n').encode()


def stage(base, roles, output, expected):
    """Keep the original selection immutable. Pin each additional ELF before staging."""
    manifest, _ = PKG['load'](base / 'manifest.json', ORIGINS)
    receipt, _ = PKG['load'](base / 'payloads.json', PAYLOADS)
    PKG['require'](receipt['manifest_sha256'] == ORIGINS, 'different offline selection')
    PKG['plan'](manifest, receipt)
    package = dict(name='aether-private-network', version='1', depends=[], files=[])
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        bundle = Path(scratch)
        for name, digest in receipt['files'].items():
            target = bundle / str(PKG['relative'](name))
            raw = PKG['regular'](base / 'visible-bundle' / name)
            PKG['require'](PKG['digest'](raw) == digest, 'changed offline input')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        for name, pin in zip(NAMES, expected, strict=True):
            raw = PKG['regular'](roles / name)
            PKG['require'](0 < len(raw) <= 5 * 1024 * 1024 and raw.startswith(b'\x7fELF')
                           and hashlib.sha256(raw).hexdigest() == pin, 'changed network role')
            key = 'network/' + name
            receipt['files'][key] = pin
            package['files'].append(dict(input=key, path='usr/libexec/aether/' + name, mode='0755'))
            (bundle / 'network').mkdir(exist_ok=True)
            (bundle / key).write_bytes(raw)
        manifest['packages'].append(package)
        origins, payloads = bundle / 'selection.json', bundle / 'receipt.json'
        origins.write_bytes(encode(manifest))
        receipt['manifest_sha256'] = PKG['digest'](origins.read_bytes())
        payloads.write_bytes(encode(receipt))
        return PKG['stage'](origins, receipt['manifest_sha256'], payloads,
                            PKG['digest'](payloads.read_bytes()), bundle, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('roles', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--sha256', required=True, nargs=3, metavar=NAMES)
    args = parser.parse_args()
    print(json.dumps(stage(args.base, args.roles, args.output, args.sha256)))
