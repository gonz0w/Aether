# SPDX-License-Identifier: BSD-2-Clause
"""Derive the private network selection from the pinned two-terminal package."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import tempfile

from desktop_selection import NETWORK_SLATE, NETWORK_SLATE_R1

ROOT = Path(__file__).resolve().parents[1]
PKG = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-development.py'))
ORIGINS = 'd4a2835b2d0eae06dbe3dbb9d98ba472b7bf7102400db21203a26c5bea9c6778'
PAYLOADS = '277af1a1eae3b1e091db4187fc6672118d63e89fa677525a30851e27a66c03e1'
SLATE_ORIGINS = '04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98'
# Each reviewed offline receipt has exactly one interactive network derivative.
SLATE_PAYLOADS = {
    'bacfdaa79c35907633a5b4a2ac19e01b0f5c77ca51cd4cf91f5c2e2d506ffd50': NETWORK_SLATE,
    '08e96a6ab83833f34984f666015b3754d58133201e5628f920d41c6ffddc19d2': NETWORK_SLATE_R1,
}
NAMES = ('netdrv', 'netstack', 'netcheck')


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + '\n').encode()


def stage(base, roles, output, expected, *, personal=False):
    """Keep the original selection immutable. Pin each additional ELF before staging."""
    selection = SLATE_ORIGINS if personal else ORIGINS
    manifest, _ = PKG['load'](base / 'manifest.json', selection)
    payloads = base / 'payloads.json'
    source_pin = PAYLOADS
    if personal:
        source_pin = PKG['digest'](PKG['regular'](payloads))
        PKG['require'](source_pin in SLATE_PAYLOADS, 'unreviewed offline Slate selection')
    receipt, _ = PKG['load'](payloads, source_pin)
    PKG['require'](receipt['manifest_sha256'] == selection, 'different offline selection')
    PKG['plan'](manifest, receipt)
    package = dict(name='aether-private-network', version='1', depends=[], files=[])
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        bundle = Path(scratch)
        for name, digest in receipt['files'].items():
            target = bundle / str(PKG['relative'](name))
            raw = PKG['regular'](base / 'visible-bundle' / name)
            PKG['require'](PKG['digest'](raw) == digest, 'changed offline input')
            # The offline Slate seat predates viewer Ctrl+] recovery. Use the
            # reviewed interactive seat without changing the offline bundle.
            if personal and name == 'installed/aether-display':
                raw = PKG['regular'](base / 'interactive-display')
                receipt['files'][name] = PKG['digest'](raw)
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
        pins = (receipt['manifest_sha256'], PKG['digest'](payloads.read_bytes()))
        if personal:
            PKG['require'](pins == SLATE_PAYLOADS[source_pin], 'unreviewed personal network selection')
        return PKG['stage'](origins, pins[0], payloads, pins[1], bundle, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('roles', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--sha256', required=True, nargs=3, metavar=NAMES)
    parser.add_argument('--network-slate', action='store_true', help='use the pinned personal Slate manager')
    args = parser.parse_args()
    print(json.dumps(stage(args.base, args.roles, args.output, args.sha256, personal=args.network_slate)))
