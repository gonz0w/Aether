# SPDX-License-Identifier: BSD-2-Clause
"""Refuse unpinned or incorrectly selected installed descriptor inputs."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('installed_server', HERE / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class Installed(unittest.TestCase):
    def test_installed_archive_and_abi_are_mandatory(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            archive = root / 'descriptor.a'
            archive.write_bytes(b'bounded fixture')
            manifest = {'launch_abi': 'aether-installed-af-unix-v1', 'root': str(root),
                        'descriptor': archive.name,
                        'files': {archive.name: hashlib.sha256(archive.read_bytes()).hexdigest()}}
            path = root / 'inputs.json'

            def check():
                path.write_text(json.dumps(manifest))
                pin = hashlib.sha256(path.read_bytes()).hexdigest()
                return server.installed_inputs(path, pin)

            self.assertEqual(check()[0], root)
            manifest['launch_abi'] = 'diskless'
            with self.assertRaisesRegex(ValueError, 'installed descriptor ABI'):
                check()
            manifest['launch_abi'] = 'aether-installed-af-unix-v1'
            archive.write_bytes(b'substituted')
            with self.assertRaises(ValueError):
                check()
            manifest['files'] = {'../descriptor.a': '0' * 64}
            manifest['descriptor'] = '../descriptor.a'
            with self.assertRaisesRegex(ValueError, 'unsafe installed path'):
                check()

    def test_installed_cannot_select_diskless_or_devices(self):
        with self.assertRaisesRegex(ValueError, 'separate runtime'):
            server.build(Path('/unused'), Path('/unused'), runtime_manifest=Path('/diskless'),
                         installed_manifest=Path('/installed'))


if __name__ == '__main__':
    unittest.main()
