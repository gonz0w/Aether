# SPDX-License-Identifier: BSD-2-Clause
"""Bounded host controls for the development base inspection."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import development_bundle_test as fixtures

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import offline_base as base


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class OfflineBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.inputs = self.root / 'inputs'
        self.inputs.mkdir()
        term = b'fixture terminal bytes'
        self.save('assets/vt100', term)
        pins = patch.dict(base.owner.INPUTS, terminfo=(len(term), digest(term)))
        pins.start()
        self.addCleanup(pins.stop)
        elf = bytearray(fixtures.executable())
        struct.pack_into('<QQ', elf, 24, 0x200000, 64)
        struct.pack_into('<HHH', elf, 52, 64, 56, 1)
        elf.extend(struct.pack('<II6Q', 1, 5, 0, 0x200000, 0, 120, 120, 4096))
        elf = bytes(elf)
        first, wc, pair = (elf + name for name in (b'bytecount', b'wc', b'pair'))
        tools = 'a' * 64
        helper = fixtures.DevelopmentBundleTests()
        other = helper.pair_fit(pair, tools)
        fit = dict(helper.wc_fit(wc, tools), sdk_receipt_sha256='d' * 64,
                   sdk_stage_sha256='e' * 64,
                   status='linked; development bundle and guest checks required')
        self.save('wc-fit/receipt.json', json.dumps(fit).encode())
        self.save('pair-fit/receipt.json', json.dumps(other).encode())
        package = fixtures.bundle.pack_development(first, wc, tools, fit, pair, other)
        self.members = {'filesystem.elf': elf + b'fs', 'zsh.elf': elf + b'shell',
                        'helper.elf': elf + b'shell', 'boot-data.bin': package,
                        'owner.bin': term + hashlib.sha256(package).digest()}
        self.required = sum(len(raw) for name, raw in self.members.items() if name != 'helper.elf')
        self.extra = len(package) - 3 * 64 + len(pair)  # cut and grep have distinct file entries.
        self.seal()

    def save(self, path, raw):
        target = self.root / path
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(raw)

    def seal(self):
        for name, data in self.members.items():
            self.save('inputs/' + name, data)
        raw = base.image.pack_envelope('development', self.members['filesystem.elf'], self.members, None)
        lock = dict(schema='aether-r1-source-zsh-v1', roles=dict(development=dict(
            members={k: digest(v) for k, v in self.members.items()}, envelope=digest(raw))))
        self.lock = json.dumps(lock, sort_keys=True).encode()
        self.save('inputs/artifacts.json', self.lock)
        self.pin = digest(self.lock)

    def check(self, extras=(), budget=10000000):
        return base.inspect_base(self.root, self.pin, budget, extras)

    def test_selection_and_exact_fit(self):
        result = self.check(budget=self.required)
        self.assertEqual(result['required_bytes'], self.required)
        self.assertEqual(result['extras'], [])
        self.assertFalse(result['install_authorized'])
        self.assertEqual(result['authenticity'], 'not-proven')
        names = ['bytecount', 'wc', 'toybox-dev']
        result = self.check(names[::-1], self.required + self.extra)
        self.assertEqual(result['extras'], names)
        self.assertEqual(result['extra_bytes'], self.extra)
        self.assertEqual(result['required_bytes'], self.required + self.extra)
        self.assertEqual(result['packages'], ['openzfs', 'local-bundle', 'sys-init', 'zsh'] + names)
        self.assertEqual(result['dependencies']['zsh'], ['sys-init'])
        with self.assertRaisesRegex(base.Blocked, 'SPACE'):
            self.check(names, self.required + self.extra - 1)
        for bad in (['wc', 'wc'], ['zsh'], ['../wc'], ['grep']):
            with self.assertRaisesRegex(base.Blocked, 'SELECTION'):
                self.check(bad)

    def test_source_pin_and_member_fail_closed(self):
        with self.assertRaisesRegex(base.Blocked, 'PIN'):
            base.inspect_base(self.root, '0' * 64, self.required, [])
        path = self.inputs / 'zsh.elf'
        path.write_bytes(path.read_bytes() + b'!')
        with self.assertRaisesRegex(base.Blocked, 'MEMBER'):
            self.check()
        path.unlink()
        with self.assertRaisesRegex(base.Blocked, 'MEMBER'):
            self.check()
        path.symlink_to(self.inputs / 'helper.elf')
        with self.assertRaisesRegex(base.Blocked, 'MEMBER'):
            self.check()

    def test_resealed_wrong_target_and_owner(self):
        original = self.members.copy()
        for key, data, reason in (
            ('filesystem.elf', b'!' + original['filesystem.elf'][1:], 'TARGET'),
            ('filesystem.elf', original['zsh.elf'], 'TARGET'),
            ('owner.bin', b'wrong owner', 'OWNER'),
            ('owner.bin', original['owner.bin'][:-1], 'OWNER'),
        ):
            self.members = dict(original, **{key: data})
            self.seal()
            with self.assertRaisesRegex(base.Blocked, reason):
                self.check()

    def test_resealed_corruption_of_unselected_package(self):
        old = self.members['boot-data.bin']
        new = old.replace(b'usr/bin/grep', b'usr/bin/grog')
        self.assertNotEqual(old, new)
        self.members['boot-data.bin'] = new
        self.members['owner.bin'] = self.members['owner.bin'][:-32] + hashlib.sha256(new).digest()
        self.seal()
        with self.assertRaisesRegex(base.Blocked, 'BUNDLE'):
            self.check()

    def test_incomplete_closure(self):
        fit = self.root / 'wc-fit/receipt.json'
        other_sdk = json.loads(fit.read_bytes())
        other_sdk['sdk_stage_sha256'] = '0' * 64
        fit.write_text(json.dumps(other_sdk))
        with self.assertRaisesRegex(base.Blocked, 'BUNDLE'):
            self.check()
        self.save('assets/vt100', b'other terminal data')
        with self.assertRaisesRegex(base.Blocked, 'OWNER'):
            self.check()

    def test_wrong_envelope_and_duplicate_json(self):
        lock = json.loads(self.lock)
        lock['roles']['development']['envelope'] = 'a' * 64
        for raw in (json.dumps(lock).encode(), b'{"roles":{},' + self.lock[1:]):
            self.save('inputs/artifacts.json', raw)
            self.pin = digest(raw)
            with self.assertRaisesRegex(base.Blocked, 'LOCK'):
                self.check()

    def test_command_refusals(self):
        cmd = [sys.executable, '-B', ROOT / 'offline_base.py', self.root,
               '--lock-sha256', '0' * 64, '--payload-budget', str(self.required)]
        for args, status in [([], 2), (['--payload-budget', '1'], 64)]:
            result = subprocess.run(cmd + args, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, status)
            self.assertEqual(result.stdout, b'')
            self.assertNotIn(b'Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
