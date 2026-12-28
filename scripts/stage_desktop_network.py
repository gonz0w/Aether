# SPDX-License-Identifier: BSD-2-Clause
"""Derive the private network selection from the pinned two-terminal package."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import tempfile

from desktop_selection import (NETWORK_SLATE, NETWORK_SLATE_R1, OFFLINE_SLATE_DEFAULTS,
                               PLANNED_NETWORK, PLANNED_OFFLINE)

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


PLAN_SHA = '3272293638d17f688339cf0bf6f02862c7d739ab6554b2b6d7cb11dc37b8f79b'


def personal_plan():
    path = ROOT / 'pkg-mgr/fixtures/desktop-development/personal-slate-plan.json'
    plan, _ = PKG['load'](path, PLAN_SHA)
    PKG['require'](plan['schema'] == 'aether-personal-slate-v1' and
                   plan['argv'] == PKG['VISIBLE_ARGV_V2'].decode().splitlines(),
                   'personal Slate startup mismatch')
    return plan


def bind_plan(manifest, receipt):
    plan = personal_plan()
    installed = {
        '/' + item['path']: dict(owner=package['name'], mode=item['mode'],
                                 sha256=receipt['files'][item['input']])
        for package in manifest['packages'] for item in package['files']
        if item['input'].startswith('installed/')
    }
    PKG['require'](installed == plan['files'], 'personal Slate inventory mismatch')
    manifest['desktop'] = dict(commit=plan['commit'], plan_sha256=PLAN_SHA)


def verify_delta(offline, network, roles):
    expected = {'usr/libexec/aether/' + name for name in NAMES}
    PKG['require'](len(offline) == 131 and set(roles) == expected and
                   expected.isdisjoint(offline) and network == offline | roles,
                   'unexpected personal Slate network delta')


def staged_payloads(root, pins):
    snapshot = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-snapshot.py'))
    files, _ = snapshot['capture'](root, *pins)
    return {path: entry for path, entry in files.items() if path.startswith('usr/')}


def stage_selection(manifest, receipt, bundle, output, pins):
    origins, payloads = bundle / 'selection.json', bundle / 'receipt.json'
    origins.write_bytes(encode(manifest))
    receipt['manifest_sha256'] = PKG['digest'](origins.read_bytes())
    payloads.write_bytes(encode(receipt))
    actual = (receipt['manifest_sha256'], PKG['digest'](payloads.read_bytes()))
    if pins is not None:
        PKG['require'](actual == pins, 'unreviewed personal selection')
    return PKG['stage'](origins, actual[0], payloads, actual[1], bundle, output)


def stage(base, roles, output, expected, *, personal=False, offline_root=None):
    """Keep the original selection immutable. Pin each additional ELF before staging."""
    paired = offline_root is not None
    PKG['require'](not paired or personal, 'paired staging requires personal Slate')
    selection = SLATE_ORIGINS if personal else ORIGINS
    manifest, _ = PKG['load'](base / 'manifest.json', selection)
    payloads = base / 'payloads.json'
    source_pin = PAYLOADS
    if paired:
        source_pin = OFFLINE_SLATE_DEFAULTS[1]
        network_pins = PLANNED_NETWORK
    elif personal:
        source_pin = PKG['digest'](PKG['regular'](payloads))
        PKG['require'](source_pin in SLATE_PAYLOADS, 'unreviewed offline Slate selection')
        network_pins = SLATE_PAYLOADS[source_pin]
    else:
        network_pins = None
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
            if personal and not paired and name == 'installed/aether-display':
                raw = PKG['regular'](base / 'interactive-display')
                receipt['files'][name] = PKG['digest'](raw)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        if paired:
            bind_plan(manifest, receipt)
            stage_selection(manifest, receipt, bundle, offline_root, PLANNED_OFFLINE)
        additions = {}
        for name, pin in zip(NAMES, expected, strict=True):
            raw = PKG['regular'](roles / name)
            PKG['require'](0 < len(raw) <= 5 * 1024 * 1024 and raw.startswith(b'\x7fELF')
                           and hashlib.sha256(raw).hexdigest() == pin, 'changed network role')
            key = 'network/' + name
            receipt['files'][key] = pin
            package['files'].append(dict(input=key, path='usr/libexec/aether/' + name, mode='0755'))
            (bundle / 'network').mkdir(exist_ok=True)
            (bundle / key).write_bytes(raw)
            additions['usr/libexec/aether/' + name] = (0o755, raw)
        manifest['packages'].append(package)
        result = stage_selection(manifest, receipt, bundle, output, network_pins)
        if paired:
            verify_delta(staged_payloads(offline_root, PLANNED_OFFLINE),
                         staged_payloads(output, PLANNED_NETWORK), additions)
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('roles', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--sha256', required=True, nargs=3, metavar=NAMES)
    parser.add_argument('--network-slate', action='store_true', help='use the pinned personal Slate manager')
    parser.add_argument('--offline-root', type=Path, help='also stage and compare the fixed personal profile')
    args = parser.parse_args()
    print(json.dumps(stage(args.base, args.roles, args.output, args.sha256,
                           personal=args.network_slate, offline_root=args.offline_root)))
