# SPDX-License-Identifier: BSD-2-Clause
"""Installed OpenZFS desktop tree and cold evidence, without running a guest."""
import hashlib
from pathlib import Path
import runpy
import tempfile
import unittest
from compression import zstd

from desktop_vm import installed, package_tree


class PackageTree(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.files = {path: (0o755, role.encode() * 30)
                      for role, path in package_tree.PROGRAMS.items()}
        self.files.update({'var/db/pkg-mgr/state/world': (0o600, b''),
                           'var/db/pkg-mgr/state/packages/go.tsv': (0o600, b'package\tgo\t1\n'),
                           'var/db/pkg-mgr/desktop-evidence/result.json': (0o600, b'{}'),
                           'usr/share/licenses/go/LICENSE': (0o644, b'notice')})
        self.snapshot = runpy.run_path(str(package_tree.SNAPSHOT))

    def test_installed_paths_state_and_modes(self):
        for name, (mode, data) in self.files.items():
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            for parent in Path(name).parents:
                (self.work / parent).chmod(0o700)
            path.write_bytes(data)
            path.chmod(mode)
        verify = self.snapshot['verify_installed']
        self.assertEqual(verify(self.work, self.files), self.snapshot['identity'](self.files))
        for name, (mode, data) in self.files.items():
            path = self.work / name
            path.write_bytes(data + b'!')
            with self.assertRaisesRegex(ValueError, 'content'):
                verify(self.work, self.files)
            path.write_bytes(data)
            path.chmod(0o777)
            with self.assertRaisesRegex(ValueError, 'mode'):
                verify(self.work, self.files)
            path.chmod(mode)
        shadow = self.work / 'fvwm3'
        shadow.touch()
        with self.assertRaisesRegex(ValueError, 'shadow'):
            verify(self.work, self.files)
        shadow.unlink()
        (self.work / 'var/db/pkg-mgr/state/packages/stale.tsv').touch()
        with self.assertRaisesRegex(ValueError, 'membership'):
            verify(self.work, self.files)

    def test_cold_selection_has_only_hashes(self):
        self.files['usr/share/licenses/go/LICENSE'] = (0o644, b'z' * (package_tree.CHUNK + 1))
        package_tree.encode(self.work, self.files, True)
        cold = (self.work / 'desktop_tree.h').read_text()
        self.assertNotIn('.incbin', cold)
        self.assertNotIn('chunks_', cold)
        self.assertFalse((self.work / 'images.s').exists())
        for _, data in self.files.values():
            self.assertIn(','.join(map(str, hashlib.sha256(data).digest())), cold)
        package_tree.encode(self.work, self.files, False)
        chunks = [zstd.decompress(p.read_bytes()) for p in self.work.glob('desktop_*_[0-9]*')]
        self.assertCountEqual(chunks, [data[i:i + package_tree.CHUNK]
                              for _, data in self.files.values()
                              for i in range(0, len(data), package_tree.CHUNK)])
        self.assertNotIn('DESKTOP_COLD', (self.work / 'desktop_tree.h').read_text())

    def test_no_prebuilt_writer_for_package_tree(self):
        with self.assertRaisesRegex(ValueError, 'matched seed'):
            installed.build(self.work, None, None, Path('unchecked'), 'a' * 64,
                            None, None, joint=True, package_pins=['b' * 64, 'c' * 64])
