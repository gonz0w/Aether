# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the real packer with the development preflight's synthetic build."""
import hashlib
import json
from pathlib import Path
import re
import sys
import unittest
import zlib

import offline_base_test as fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import base_install


class BaseInstall(unittest.TestCase):
    def setUp(self):
        self.source = fixture.OfflineBase()
        self.addCleanup(self.source.doCleanups)
        self.source.setUp()

    def test_record_and_sealed_chunks(self):
        source = self.source
        source.members['filesystem.elf'] += b'x' * (128 * 1024)
        source.seal()
        result = base_install.seal(source.root, source.pin, source.root)
        installed = (source.root / 'installed.json').read_bytes()
        record = json.loads(installed)
        self.assertEqual(result['record_sha256'], hashlib.sha256(installed).hexdigest())
        self.assertEqual(record['manifest_sha256'], source.pin)
        self.assertEqual(record['root'], 'rpool/ROOT/default')
        self.assertEqual(record['extras'], [])
        self.assertEqual(record['owner_abi'], 32)
        self.assertEqual(record['runtime'], 'static')
        self.assertEqual([r['name'] for r in record['files']],
                         ['filesystem.elf', 'owner.bin', 'zsh.elf', 'boot-data.bin'])
        self.assertEqual([r['mode'] for r in record['files']], ['0700'] * 3 + ['0600'])
        chunks = []
        for row in record['files']:
            raw = source.members[row['name']]
            self.assertEqual((row['uid'], row['gid'], row['type']), (0, 0, 'regular'))
            self.assertEqual(row['sha256'], hashlib.sha256(raw).hexdigest())
            self.assertEqual(row['bytes'], len(raw))
            chunks.extend(raw[i:i + 131072] for i in range(0, len(raw), 131072))
        chunks.append(installed)
        self.assertEqual(result['payload_bytes'], sum(map(len, chunks)))
        packed = (source.root / 'base.z').read_bytes()
        table = (source.root / 'base-index.inc').read_text()
        offsets = list(map(int, re.search(r'base_offsets\[\] = \{([0-9,]+)\}', table)[1].split(',')))
        self.assertEqual((offsets[0], offsets[-1]), (0, len(packed)))
        self.assertEqual([zlib.decompress(packed[i:j]) for i, j in zip(offsets, offsets[1:])], chunks)

    def test_settings_are_private_and_covered_by_the_last_record(self):
        source = self.source
        settings = b'AEBT0001' + bytes([1] * 4 + [0] * 4) + b'node-1'.ljust(64, bytes(1))
        v1, original = base_install.installation(source.root, source.pin)
        v2, items = base_install.installation(source.root, source.pin, settings=settings)
        self.assertEqual(items[:4], original[:4])
        self.assertEqual(items[4], settings)
        self.assertEqual(len(items), 6)
        record = json.loads(items[-1])
        self.assertEqual(record['schema'], 'aether-installed-base-v2')
        self.assertEqual(record['files'][4], dict(name='first-boot.bin', type='regular',
                         mode='0600', uid=0, gid=0, bytes=80, sha256=hashlib.sha256(settings).hexdigest()))
        self.assertEqual(v2['first_boot_sha256'], record['files'][4]['sha256'])
        self.assertEqual(v2['payload_bytes'], sum(map(len, items)))
        self.assertNotEqual(v1['record_sha256'], v2['record_sha256'])
        with self.assertRaises(ValueError):
            base_install.installation(source.root, source.pin, settings=settings[:-1])

    def test_mismatched_input_never_emits_a_record(self):
        source = self.source
        (source.inputs / 'boot-data.bin').write_bytes(b'not the reviewed bundle')
        with self.assertRaisesRegex(base_install.offline_base.Blocked, 'PKG-MEMBER'):
            base_install.seal(source.root, source.pin, source.root)
        for name in ('base.z', 'base-index.inc', 'installed.json'):
            self.assertFalse((source.root / name).exists())


if __name__ == '__main__':
    unittest.main()
