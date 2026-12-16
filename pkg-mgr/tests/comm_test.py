# SPDX-License-Identifier: BSD-2-Clause
"""Check the native comm port against the pinned Toybox source and text fixtures."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import development_bundle as bundle

RECIPE = ROOT / 'recipes/comm'


class Comm(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('AETHER_TOYBOX_ARCHIVE'), 'requires pinned Toybox')
    def test_provenance(self):
        with Path(os.environ['AETHER_TOYBOX_ARCHIVE']).open('rb') as source:
            archive = source.read(3618475)
        self.assertEqual(bundle._digest(archive), bundle.WC_SOURCE)
        with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as tree:
            with tree.extractfile('toybox-0.8.14/LICENSE') as notice:
                self.assertEqual(notice.read(), (RECIPE / 'LICENSE').read_bytes())
            with tree.extractfile('toybox-0.8.14/toys/posix/comm.c') as member:
                original = member.read()
        self.assertEqual(bundle._digest(original),
                         '9eee7c0964bfe5f73276bf33be0af53622756c466bc74fa894192770b9b191d5')
        port = (RECIPE / 'comm.c').read_bytes()
        self.assertTrue(port.startswith(original[:original.index(b'// <#')].rstrip()))
        self.assertIn(original[original.index(b'  while (line[0]'):original.index(b'  if (CFG_')].rstrip(), port)

    def test_outputs_and_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            binary = work / 'comm'
            subprocess.run(['cc', '-std=c17', '-D_POSIX_C_SOURCE=200809L', '-Wall', '-Wextra',
                            '-Werror', RECIPE / 'comm.c', '-o', binary], check=True, timeout=30)

            def run(*args, status=0, data=b''):
                result = subprocess.run([binary, *args], input=data, capture_output=True,
                                        cwd=work, timeout=5)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(bool(result.stderr), bool(status))
                return result.stdout

            a, b = work / 'a', work / 'b'
            a.write_bytes(b'ant\nbee\nbee\nfox\nyak')
            b.write_bytes(b'bee\ncat\nfox\nhen\n')
            self.assertEqual(run('a', 'b'), b'ant\n\t\tbee\nbee\n\tcat\n\t\tfox\n\then\nyak\n')
            self.assertEqual(run('-12', 'a', 'b'), b'bee\nfox\n')
            self.assertEqual(run('a', 'b', 'x', 'y', 'z'), b'')
            run('b', 'a', 'x', 'm', 'n', status=1)
            self.assertFalse((work / 'm').exists() or (work / 'n').exists())
            self.assertEqual([(work / name).read_bytes() for name in 'xyz'],
                             [b'ant\nbee\nyak\n', b'cat\nhen\n', b'bee\nfox\n'])
            run('a', 'missing', 'm', 'n', 'o', status=1)
            self.assertFalse((work / 'm').exists())
            run('-4', 'a', 'b', status=2)
            b.write_bytes(b'')
            self.assertEqual(run('-', 'b', data=b'\n' + b'a' * 4097), b'\n' + b'a' * 4097 + b'\n')
            run('-', 'b', data=b'a\0b\n', status=1)


if __name__ == '__main__':
    unittest.main()
