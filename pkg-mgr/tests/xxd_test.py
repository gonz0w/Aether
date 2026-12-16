# SPDX-License-Identifier: BSD-2-Clause
"""Check the pinned xxd port, addressed reconstruction and exclusive creation."""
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

RECIPE = ROOT / 'recipes/xxd'


class Xxd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.binary = Path(cls.temp.name) / 'xxd'
        subprocess.run(['cc', '-std=c17', '-Wall', '-Wextra', '-Werror',
                        RECIPE / 'xxd.c', '-o', cls.binary], check=True, timeout=30)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def run_xxd(self, *args, status=0):
        result = subprocess.run([self.binary, *args], cwd=self.work,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(bool(result.stderr), bool(status))
        return result.stdout

    @unittest.skipUnless(os.environ.get('AETHER_TOYBOX_ARCHIVE'), 'requires pinned Toybox')
    def test_provenance(self):
        with Path(os.environ['AETHER_TOYBOX_ARCHIVE']).open('rb') as source:
            archive = source.read(3618475)
        self.assertEqual(bundle._digest(archive), bundle.WC_SOURCE)
        with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as tree:
            with tree.extractfile('toybox-0.8.14/LICENSE') as notice:
                self.assertEqual(notice.read(), (RECIPE / 'LICENSE').read_bytes())
            with tree.extractfile('toybox-0.8.14/toys/other/xxd.c') as member:
                original = member.read()
        self.assertEqual(bundle._digest(original),
                         '915bf96a1aeb7ab078bcb8603eb81e7913fedb9d68007ce5f3998877de871b5e')
        port = (RECIPE / 'xxd.c').read_bytes()
        self.assertTrue(port.startswith(original[:original.index(b'\nUSE_XXD')]))
        self.assertIn(original[original.index(b'static int dehex'):
                               original.index(b'static void do_xxd_reverse')], port)
        self.assertLessEqual(len(port), 5900)
        self.assertTrue(all(c == 10 or 32 <= c < 127 for c in port))

    def test_exact_dump_seek_and_exclusive_output(self):
        source = self.work / 'data'
        source.write_bytes(b'0123456789abcdefABC\0\xff')
        full = (b'00000000: 3031 3233 3435 3637 3839 6162 6364 6566  0123456789abcdef\n'
                b'00000010: 4142 4300 ff                             ABC..\n')
        self.assertEqual(self.run_xxd('data'), full)
        self.assertEqual(self.run_xxd('-s', '16', 'data'), full.splitlines(keepends=True)[1])
        self.assertEqual(self.run_xxd('data', 'dump'), b'')
        self.assertEqual((self.work / 'dump').read_bytes(), full)
        self.run_xxd('data', 'dump', status=1)
        self.assertEqual((self.work / 'dump').read_bytes(), full)
        self.assertEqual(self.run_xxd('-s', '21', 'data'), b'')
        self.assertEqual(self.run_xxd('-s', '65536', 'data'), b'')
        source.write_bytes(b'')
        self.assertEqual(self.run_xxd('data'), b'')

    def test_binary_roundtrip_across_stream_buffers(self):
        data = bytes(range(256)) * 17 + b'last\0'
        (self.work / 'data').write_bytes(data)
        self.run_xxd('data', 'dump')
        self.run_xxd('-r', 'dump', 'binary')
        self.assertEqual((self.work / 'binary').read_bytes(), data)

    def test_forward_gaps_backward_patches_and_end(self):
        rows = (b'00000000: 4142\n00000401: 4344\n00000001: 5a\n'
                b'00000402: 45\n00000404: 46')
        (self.work / 'rows').write_bytes(rows)
        self.run_xxd('-r', 'rows', 'binary')
        expected = bytearray(1029)
        expected[:2] = b'AZ'
        expected[1025:] = b'CE\0F'
        self.assertEqual((self.work / 'binary').read_bytes(), expected)
        (self.work / 'last').write_bytes(b'0000ffff: ff\n')
        self.run_xxd('-r', 'last', 'edge')
        self.assertEqual((self.work / 'edge').read_bytes(), b'\0' * 65535 + b'\xff')

    def test_bad_data_and_partial_output(self):
        bad = (b'garbage\n', b'00000000 4142\n', b'00000000: 4\n',
               b'00000000: 4z\n', b'00000000: \n', b'00000000: 41\0\n',
               b'00000000: 41\r\n', b'00010000: 41\n', b'ffffffff: 41\n',
               b'0000ffff: 4142\n', b'00000000: ' + b'41' * 17 + b'\n',
               b'00000000: ' + b'41' * 64 + b'\n')
        for index, row in enumerate(bad):
            with self.subTest(row=row):
                (self.work / 'rows').write_bytes(row)
                self.run_xxd('-r', 'rows', f'bad{index}', status=1)
                self.assertEqual((self.work / f'bad{index}').read_bytes(), b'')
        (self.work / 'rows').write_bytes(b'00000000: 4142\nbad\n')
        self.run_xxd('-r', 'rows', 'partial', status=1)
        self.assertEqual((self.work / 'partial').read_bytes(), b'AB')

    def test_usage_missing_input_and_existing_target(self):
        for args in ((), ('-r', 'data'), ('-s',), ('-s', '', 'data'),
                     ('-s', '-1', 'data'), ('-s', '1x', 'data'),
                     ('-s', '65537', 'data'), ('-s', '9' * 100, 'data'),
                     ('-r', '-s', 'data'), ('-p', 'data'),
                     ('data', 'out', 'extra')):
            with self.subTest(args=args):
                self.run_xxd(*args, status=2)
        self.run_xxd('missing', 'out', status=1)
        self.assertFalse((self.work / 'out').exists())
        (self.work / 'rows').write_bytes(b'00000000: 4142\n')
        (self.work / 'target').write_bytes(b'keep')
        self.run_xxd('-r', 'rows', 'target', status=1)
        self.assertEqual((self.work / 'target').read_bytes(), b'keep')
        self.run_xxd('-r', 'rows', 'rows', status=1)
        self.assertEqual((self.work / 'rows').read_bytes(), b'00000000: 4142\n')


if __name__ == '__main__':
    unittest.main()
