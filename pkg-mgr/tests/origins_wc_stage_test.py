# SPDX-License-Identifier: BSD-2-Clause
"""Exercise private state with synthetic bytes, never a target program."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import origins_wc_stage as stage
from development_bundle_test import executable


class Stage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.base.chmod(0o700)
        self.root = self.base / 'fixture'
        self.trial = self.base / 'trial'
        self.binary = self.trial / 'link/wc.stripped.elf'
        self.binary.parent.mkdir(parents=True)
        self.trial.chmod(0o700)
        self.binary.write_bytes(executable())
        self.meta = dict(schema='pkg-mgr-wc-link-v1', status='link-only', profile='development-wc',
                         source_authority='not-enrolled', archive=stage.wc.ARCHIVE,
                         headers='a' * 64, tools=stage.link.sdk_check.TOOLS, sdk=stage.link.h.SDK,
                         musl=stage.link.sdk_check.MUSL_TREE, builder=stage.link.identity(stage.BUILDER),
                         provider=stage.link.identity(stage.link.sdk_check.PROVIDERS),
                         stripped=stage.link.identity(self.binary))
        self.save()

    def save(self):
        raw = stage.wc.encode(self.meta)
        (self.trial / 'link.json').write_bytes(raw)
        self.pin = stage.sha(raw)

    def register(self):
        return stage.register(self.trial, self.pin, self.root)

    def test_registration(self):
        result = self.register()
        record = (self.root / 'state/packages/wc.tsv').read_bytes()
        self.assertEqual(result['record_sha256'], stage.sha(record))
        self.assertIn(b'recipe_path\tpkg-mgr/tests/origins_wc_link.py\n', record)
        self.assertIn(self.pin.encode(), record)
        self.assertEqual(stage.state(self.root, 'owners'),
                         b'usr/local/bin/wc\twc\nusr/local/share/licenses/wc/LICENSE\twc\n')
        self.assertEqual(stage.state(self.root, 'deps', 'wc'), b'')
        with self.assertRaises(FileExistsError):
            self.register()
        self.assertEqual((self.root / 'state/packages/wc.tsv').read_bytes(), record)

    def other(self, name):
        other = self.root / 'stage/other' / name
        other.parent.mkdir(parents=True)
        other.write_bytes(b'other')
        manifest = self.base / 'other.tsv'
        manifest.write_text(f'{stage.sha(b"other")}\t5\t{name}\n')
        build = self.base / 'other.kv'
        fields = dict(row.split('=', 1) for row in (self.root / 'build.kv').read_text().splitlines())
        fields.update(package_name='other', manifest_hash='sha256:' + stage.sha(manifest.read_bytes()))
        build.write_text(''.join(f'{key}={value}\n' for key, value in fields.items()))
        stage.state(self.root, 'register', manifest, build, self.root / 'deps')

    def test_duplicate(self):
        self.register()
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            self.other(stage.COMMAND)
        self.assertIn(b'multiple owners for usr/local/bin/wc', failure.exception.stderr)
        self.assertFalse((self.root / 'state/packages/other.tsv').exists())

    def test_second_wc_path(self):
        self.register()
        record = (self.root / 'state/packages/wc.tsv').read_bytes()
        self.other('usr/bin/wc')
        with self.assertRaisesRegex(ValueError, 'unexpected owners'):
            stage.verify(self.root, record)

    def test_alias_and_mode(self):
        self.register()
        binary = self.root / 'stage/wc' / stage.COMMAND
        alias = binary.with_name('count')
        alias.write_bytes(binary.read_bytes())
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            stage.state(self.root, 'verify')
        self.assertIn(b'unowned', failure.exception.stdout)
        alias.unlink()
        binary.chmod(0o644)
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            stage.state(self.root, 'verify')
        self.assertIn(b'mode-mismatch', failure.exception.stdout)

    def test_drift(self):
        self.pin = '0' * 64
        with self.assertRaises(ValueError):
            self.register()
        for key in ('builder', 'provider', 'stripped'):
            original = self.meta[key]
            self.meta[key] = dict(original, sha256='0' * 64)
            self.save()
            with self.assertRaises(ValueError):
                self.register()
            self.meta[key] = original
        self.save()
        self.binary.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.register()
        self.assertFalse(self.root.exists())

    def test_oversize(self):
        self.binary.write_bytes(executable().ljust(102400, b'x'))
        self.meta['stripped'] = stage.link.identity(self.binary)
        self.save()
        with self.assertRaisesRegex(ValueError, 'frame'):
            self.register()
        self.assertFalse(self.root.exists())


if __name__ == '__main__':
    unittest.main()
