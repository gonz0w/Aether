# SPDX-License-Identifier: BSD-2-Clause
"""Check installed service selection without a toolchain, device or guest."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ('scripts', 'pkg-mgr/tests', 'pkg-mgr')]
import r1_openzfs_engine as engine
import first_boot
import installed_session
import base_install
import offline_base_test as fixture


class InstalledEngine(unittest.TestCase):
    def test_closed_profile_before_build(self):
        source = fixture.OfflineBase()
        self.addCleanup(source.doCleanups)
        source.setUp()
        config = source.root / 'settings.json'
        config.write_text(json.dumps(first_boot.capabilities()['defaults']))
        args = dict(role='installed', install_base=source.root, install_lock_sha256=source.pin,
                    first_boot_settings=config, install_record_sha256='a' * 64,
                    pool_guid=42, leaf_guid=43, work=source.root / 'work',
                    runtime=ROOT, support=ROOT, sdk=ROOT, toolchain=ROOT)
        for change in (dict(install_base=None), dict(install_lock_sha256=None),
                       dict(first_boot_settings=None), dict(install_record_sha256=None),
                       dict(install_record_sha256='!'), dict(pool_guid=0), dict(leaf_guid=42),
                       dict(leaf_guid=1 << 64), dict(role='root-read'), dict(role='development'),
                       dict(fixture='missing'), dict(fixture='corrupt', role='root-create'),
                       dict(fixture='unavailable'), dict(fixture='unavailable', role='root-read')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                engine.build(SimpleNamespace(**{**args, **change}))
        self.assertFalse(args['work'].exists())

    def test_early_pair_rejects_changed_members_and_live_profiles(self):
        digest = base_install.digest
        files = {'filesystem.elf': b'live engine', 'owner.bin': b'live owner',
                 'boot-data.bin': b'bundle', 'zsh.elf': b'shell', 'helper.elf': b'shell'}
        settings = first_boot.encode(first_boot.capabilities()['defaults'])
        result = dict(role='installed', engine_sha256=digest(b'engine'),
                      installed=dict(first_boot_sha256=digest(settings)))
        owner = dict(role='installed', owner_sha256=digest(b'owner'),
                     first_boot_sha256=digest(settings), reference_sha256=digest(b'bundle'))
        pair = dict(engine=b'engine', supervisor=b'owner', files=files, settings=settings,
                    result=result, fit=owner)
        expected = {**files, 'filesystem.elf': b'engine', 'owner.bin': b'owner'}
        self.assertEqual(installed_session.checked_members(**pair), expected)
        for change in (dict(engine=b'other'), dict(supervisor=b'other'), dict(settings=bytes(80)),
                       dict(files={**files, 'boot-data.bin': b'other'}),
                       dict(result=dict(result, role='development')),
                       dict(fit=dict(owner, role='development')),
                       dict(fit=dict(owner, first_boot_sha256='0' * 64)),
                       dict(engine=b'live engine', result=dict(result, engine_sha256=digest(b'live engine'))),
                       dict(supervisor=b'live owner', fit=dict(owner, owner_sha256=digest(b'live owner')))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                installed_session.checked_members(**{**pair, **change})

    def test_hash_only_index_requires_matching_settings_and_record(self):
        source = fixture.OfflineBase()
        self.addCleanup(source.doCleanups)
        source.setUp()
        settings = first_boot.capabilities()['defaults']
        raw = first_boot.encode(settings)
        identity, items = base_install.installation(source.root, source.pin, settings=raw)
        pin = identity['record_sha256']
        work = source.root / 'engine'
        work.mkdir()
        for data, reviewed in ((None, pin), (raw, 'f' * 64),
                               (first_boot.encode(dict(settings, hostname='other')), pin)):
            with self.assertRaisesRegex(ValueError, 'reviewed v2'):
                engine.installed_index(base_install, source.root, source.pin, data, reviewed, work)
        self.assertEqual(list(work.iterdir()), [])
        result = engine.installed_index(base_install, source.root, source.pin, raw, pin, work)
        self.assertEqual(result, identity)
        index = work / 'base-index.inc'
        self.assertEqual(list(work.iterdir()), [index])
        rows = index.read_text().splitlines()[1:-1]
        self.assertEqual(len(rows), 6)
        for row, content in zip(rows, items, strict=True):
            size, first, digest = row.strip(' {},').split(', ', 2)
            self.assertEqual((int(size), int(first)), (len(content), 0))
            self.assertEqual(bytes(map(int, digest.strip('{}').split(','))),
                             hashlib.sha256(content).digest())
