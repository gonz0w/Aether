# SPDX-License-Identifier: BSD-2-Clause
"""Offline controls for the wc extraction boundary."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import origins_wc as wc


class Extraction(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()

    def test_fresh_only(self):
        out = self.root / 'out'
        wc.fresh(out)
        (out / 'partial').write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            wc.fresh(out)
        self.assertEqual((out / 'partial').read_bytes(), b'keep')
        alias = self.root / 'alias'
        alias.symlink_to(out)
        with self.assertRaises(ValueError):
            wc.fresh(alias / 'child')
        self.assertFalse((out / 'child').exists())
        out.chmod(0o755)
        with self.assertRaises(ValueError):
            wc.fresh(out / 'child')

    def test_inputs(self):
        item = self.root / 'item'
        item.write_bytes(b'abc')
        pin = hashlib.sha256(b'abc').hexdigest()
        self.assertEqual(wc.pinned(item, 3, pin), b'abc')
        for limit, digest in [(2, pin), (3, '0' * 64)]:
            with self.assertRaises(ValueError):
                wc.pinned(item, limit, digest)
        alias = self.root / 'alias'
        alias.symlink_to(item)
        with self.assertRaises(ValueError):
            wc.pinned(alias, 3, pin)
        alias.unlink()
        os.link(item, alias)
        with self.assertRaises(ValueError):
            wc.pinned(item, 3, pin)

    def test_tree_readback(self):
        source = self.root / 'source'
        source.mkdir(mode=0o700)
        target = source / 'file'
        target.write_bytes(b'abc')
        target.chmod(0o600)
        link = source / 'link'
        link.symlink_to('file')
        rows = [dict(path='file', directory=False, size=3, mode='0o600',
                     sha256=hashlib.sha256(b'abc').hexdigest()), dict(path='link', link='file')]
        with patch.object(wc, 'TREE', hashlib.sha256(wc.encode(rows)).hexdigest()):
            wc.check_tree(source, rows)
            for bad in [rows[:-1], rows + rows, [rows[0], dict(path='../link', link='file')]]:
                with self.assertRaises(ValueError):
                    wc.check_tree(source, bad)
            link.unlink()
            link.symlink_to('../outside')
            with self.assertRaises(ValueError):
                wc.check_tree(source, rows)
            link.unlink()
            link.symlink_to('file')
            target.chmod(0o700)
            with self.assertRaises(ValueError):
                wc.check_tree(source, rows)
            target.chmod(0o600)
            target.write_bytes(b'bad')
            with self.assertRaises(ValueError):
                wc.check_tree(source, rows)
            target.write_bytes(b'abc')
            (source / 'extra').touch()
            with self.assertRaises(ValueError):
                wc.check_tree(source, rows)

    def test_receipt_and_commit(self):
        out = self.root / 'run'
        work = out / 'toybox-intake-0123456789abcdef'
        rows = []

        def intake(*_):
            raw = wc.encode(dict(schema='origins-toybox-research-intake-v1', directory=str(work),
                                 status='research-only', source_authority='not-enrolled', sdk='unbound',
                                 archive_sha256=wc.ARCHIVE, archive_size=3618474, members=rows))

            work.mkdir(mode=0o700)
            (work / 'source').mkdir(mode=0o700)
            (work / 'receipt.json').write_bytes(raw)
            return raw

        with patch.object(wc, 'prepare', side_effect=intake), patch.object(
                wc, 'TREE', hashlib.sha256(wc.encode(rows)).hexdigest()):
            with patch.object(Path, 'rename', side_effect=OSError('interrupted commit')):
                with self.assertRaises(OSError):
                    wc.extract(self.root, self.root / 'archive', out)
            self.assertTrue((out / 'wc.pending').is_file())
            self.assertFalse((out / 'wc.json').exists())
            with self.assertRaises(FileExistsError):
                wc.extract(self.root, self.root / 'archive', out)
            out = self.root / 'next'
            work = out / work.name
            result = wc.extract(self.root, self.root / 'archive', out)
            self.assertEqual((out / 'wc.json').read_bytes(), result)
            self.assertFalse((out / 'wc.pending').exists())

    def test_mismatched_receipt(self):
        out = self.root / 'run'

        def intake(*_):
            work = out / 'toybox-intake-0123456789abcdef'
            work.mkdir(mode=0o700)
            (work / 'receipt.json').write_bytes(b'{}')
            return wc.encode(dict(schema='origins-toybox-research-intake-v1', directory=str(work),
                                  status='research-only', source_authority='not-enrolled', sdk='unbound',
                                  archive_sha256=wc.ARCHIVE, archive_size=3618474, members=[]))

        with patch.object(wc, 'prepare', side_effect=intake):
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                wc.extract(self.root, self.root / 'archive', out)
        self.assertFalse((out / 'wc.json').exists())

    def test_interrupted_verification(self):
        out = self.root / 'run'
        with patch.object(wc, 'prepare', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                wc.extract(self.root, self.root / 'archive', out)
        self.assertTrue(out.is_dir())
        self.assertFalse((out / 'wc.json').exists())
        with self.assertRaises(FileExistsError):
            wc.extract(self.root, self.root / 'archive', out)


if __name__ == '__main__':
    unittest.main()
