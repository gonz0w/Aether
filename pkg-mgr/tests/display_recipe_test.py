# SPDX-License-Identifier: BSD-2-Clause
"""Test the actual local display recipe with the retained Rust toolchain."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

PKG = Path(__file__).resolve().parents[1]
RECIPE = PKG / 'recipes/aether-display/build.py'


class Display(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def invoke(self, *args, status=0):
        result = subprocess.run([sys.executable, '-B', RECIPE, *args], cwd=self.root,
                                env=dict(os.environ, USE='+nvdriver'), timeout=90,
                                capture_output=True)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr)
        return result.stdout

    def test_framebuffer_identity(self):
        manifest = PKG / 'fixtures/desktop-development/installed-visible.json'
        expected = json.loads(manifest.read_text())
        for name, flags in [('default', []), ('explicit', ['--use=-nvdriver'])]:
            self.invoke(name, *flags)
            directory = self.root / name
            self.assertEqual(sorted(p.name for p in directory.iterdir()), ['LICENSE', 'aether-display'])
            data = (directory / 'aether-display').read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),
                             expected['files']['installed/aether-display'])

    def test_library_only(self):
        self.invoke('port', '--use=+nvdriver')
        out = self.root / 'port'
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ['LICENSE', 'LICENSE.nvdriver', 'libnvdriver_modes.rlib'])
        self.assertEqual((out / 'LICENSE.nvdriver').read_bytes(),
                         (PKG.parent / 'user/display/nvdriver/LICENSE').read_bytes())
        self.assertTrue((out / 'libnvdriver_modes.rlib').read_bytes().startswith(b'!<arch>'))
        self.invoke('port', status=2)
        self.assertFalse((out / 'aether-display').exists())

    def test_selection(self):
        self.assertIn(b'--use=+nvdriver', self.invoke('--help'))
        self.assertIn(b'aether-display', self.invoke('--version'))
        for args in [('--use=+other',), ('--use=+nvdriver,-nvdriver',),
                     ('--use=+nvdriver', '--use=-nvdriver'), ('--use=+nvdriver',)*2]:
            self.invoke('bad', *args, status=64)
        self.assertFalse((self.root / 'bad').exists())

    def test_changed_input(self):
        recipe = runpy.run_path(str(RECIPE))
        path = self.root / 'modified'
        path.write_bytes(b'unreviewed')
        for pin in recipe['NVDRIVER'].values():
            with self.assertRaises(ValueError):
                recipe['checked'](path, pin)


if __name__ == '__main__':
    unittest.main()
