# SPDX-License-Identifier: BSD-2-Clause
"""Post-readiness stop and replacement require distinct private images."""
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
image = importlib.import_module('build-persistent-zsh')
owner = importlib.import_module('build-r1-zsh-owner')


class CombinedImage(unittest.TestCase):
    def test_builder_refuses_mixed_terminal_selections_before_io(self):
        builder = importlib.import_module('build-development')
        for extra in [('--with-make',), ('--services', 'plan'), ('--engine-restart',),
                      ('--engine-loss',), ('--with-package-disk',), ('--with-make-choices', 'pins'),
                      ('--with-cc', '--with-puff'), ('--with-cc', '--with-zpipe')]:
            args = ['build-development', 'out', '--with-terminal', '--base', 'base',
                    '--tools-lock', 'tools', '--sources', 'sources', *extra]
            with self.subTest(extra=extra), patch.object(sys, 'argv', args), \
                    contextlib.redirect_stderr(io.StringIO()) as diagnostic:
                with self.assertRaises(SystemExit) as caught:
                    builder.main()
                self.assertEqual(caught.exception.code, 2)
                self.assertIn('--with-terminal requires', diagnostic.getvalue())

    def test_terminal_compiler_lock_matches_owner_and_plain_reference(self):
        sys.path.insert(0, str(image.ROOT / 'pkg-mgr'))
        import development_bundle
        reference = bytes(development_bundle.HEADER.size + 1)
        marker = b'AETHER TTY SESSION v=1\n'
        mode = 'development-cc-terminal'
        role = 'development-cc'
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(image, 'pack_envelope', return_value=b'envelope'), \
                patch.object(development_bundle, 'development_rows', return_value=[(b'frame', 1)]):
            root = Path(folder).resolve()

            def prepare(tag=mode, prefix=marker, data=reference, pin=None):
                owner_bytes = prefix + (pin or bytes.fromhex(image.digest(data)))
                files = {'owner.bin': owner_bytes, 'zsh.elf': b'zsh', 'helper.elf': b'zsh',
                         'filesystem.elf': b'fs', 'boot-data.bin': data}
                for name, value in files.items():
                    (root / name).write_bytes(value)
                entry = dict(mode=tag, envelope='a' * 64, members={k: image.digest(v) for k, v in files.items()})
                lock = json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={role: entry})).encode()
                (root / 'artifacts.json').write_bytes(lock)
                report = dict(role=role)
                image.source_envelope(role, root, lock_sha256=image.digest(lock), report=report)
                return report['role']

            self.assertEqual(prepare(), mode)
            for change in [dict(tag='development-terminal'), dict(tag=None),
                           dict(prefix=b''), dict(pin=bytes(32)), dict(data=reference + b'suffix')]:
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'terminal'):
                    prepare(**change)


class EngineLossImage(unittest.TestCase):
    def test_only_the_base_owner_uses_the_admission_check(self):
        for role, installed in [('development', True), ('development', False),
                                ('development-make', False), ('development-cc', False),
                                ('development-choices', False), ('development-disk', False)]:
            rows = list(owner.owner_rows(role, installed=installed))
            selected = [name for name, _, _, cfg, _ in rows if 'native_base_development' in cfg]
            self.assertEqual(selected, ['native_app_runtime'] if role == 'development' and not installed else [])
            self.assertFalse(any({'native_engine_loss', 'native_engine_restart'} & set(row[3])
                                 for row in rows))

    def prepare(self, root, marker, tag, role='development', *, restart=False):
        flag = b'AETHER FS RESTART v=1\n' if restart else b'AETHER FS STOP\n'
        payloads = {'zsh.elf': b'zsh', 'helper.elf': b'zsh', 'boot-data.bin': b'data',
                    'owner.bin': flag if marker else b'ordinary', 'filesystem.elf': b'fs'}
        for name, data in payloads.items():
            (root / name).write_bytes(data)
        entry = dict(envelope='a' * 64, members={k: image.digest(v) for k, v in payloads.items()})
        if tag:
            entry['mode'] = ('development-engine-restart' if restart else 'development-engine-loss') if tag is True else tag
        lock = json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={role: entry})).encode()
        (root / 'artifacts.json').write_bytes(lock)
        report = dict(role=role)
        with patch.object(image, 'pack_envelope', return_value=b'envelope'):
            image.source_envelope(role, root, lock_sha256=image.digest(lock), report=report)
        return report['role']

    def test_restart_requires_matching_boot_role_and_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            self.assertEqual(self.prepare(root, True, True, restart=True), 'development-engine-restart')
            for marker, tag, role in [(True, False, 'development'), (False, True, 'development'),
                                      (True, 'development-engine-loss', 'development'),
                                      (True, True, 'development-cc')]:
                with self.assertRaisesRegex(ValueError, 'engine restart Owner'):
                    self.prepare(root, marker, tag, role, restart=True)
            with self.assertRaisesRegex(ValueError, 'engine restart Owner'):
                self.prepare(root, True, 'development-engine-restart')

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
