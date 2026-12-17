# SPDX-License-Identifier: BSD-2-Clause
"""The controlled filesystem stop belongs only to the private loss trial."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
image = importlib.import_module('build-persistent-zsh')
owner = importlib.import_module('build-r1-zsh-owner')


class EngineLossImage(unittest.TestCase):
    def test_only_the_base_owner_uses_the_admission_check(self):
        for role, installed in [('development', True), ('development', False),
                                ('development-make', False), ('development-cc', False),
                                ('development-choices', False), ('development-disk', False)]:
            rows = list(owner.owner_rows(role, installed=installed))
            selected = [name for name, _, _, cfg, _ in rows if 'native_base_development' in cfg]
            self.assertEqual(selected, ['native_app_runtime'] if role == 'development' and not installed else [])
            self.assertFalse(any('native_engine_loss' in row[3] for row in rows))

    def prepare(self, root, marker, tag, role='development'):
        payloads = {'zsh.elf': b'zsh', 'helper.elf': b'zsh', 'boot-data.bin': b'data',
                    'owner.bin': b'AETHER FS STOP\n' if marker else b'ordinary', 'filesystem.elf': b'fs'}
        for name, data in payloads.items():
            (root / name).write_bytes(data)
        entry = dict(envelope='a' * 64, members={k: image.digest(v) for k, v in payloads.items()})
        if tag:
            entry['mode'] = 'development-engine-loss'
        lock = json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={role: entry})).encode()
        (root / 'artifacts.json').write_bytes(lock)
        report = dict(role=role)
        with patch.object(image, 'pack_envelope', return_value=b'envelope'):
            image.source_envelope(role, root, lock_sha256=image.digest(lock), report=report)
        return report['role']

    def test_linked_owner_and_reviewed_lock_must_agree(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            self.assertEqual(self.prepare(root, False, False), 'development')
            self.assertEqual(self.prepare(root, True, True), 'development-engine-loss')
            for marker, tag, role in [(True, False, 'development'), (False, True, 'development'),
                                      (True, True, 'development-make')]:
                with self.assertRaisesRegex(ValueError, 'engine loss Owner'):
                    self.prepare(root, marker, tag, role)


if __name__ == '__main__':
    unittest.main()
