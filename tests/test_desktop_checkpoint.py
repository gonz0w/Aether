# SPDX-License-Identifier: BSD-2-Clause
"""Negative controls for the host-only native input freeze."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import desktop_checkpoint as checkpoint


class Checkpoint(unittest.TestCase):
    def test_file_bounds_and_identity(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / 'peer'
            p.write_bytes(b'peer')
            pin = checkpoint.digest(b'peer')
            self.assertEqual(checkpoint.read(p, 4, pin), b'peer')
            with self.assertRaisesRegex(ValueError, 'size'):
                checkpoint.read(p, 3, pin)
            with self.assertRaisesRegex(ValueError, 'identity'):
                checkpoint.read(p, 4, checkpoint.digest(b'else'))
            alias = p.with_name('alias')
            alias.symlink_to(p)
            with self.assertRaisesRegex(ValueError, 'regular'):
                checkpoint.read(alias, 4, pin)

    def test_installed_server_cannot_replace_the_diskless_image(self):
        with tempfile.TemporaryDirectory() as root:
            server = Path(root) / 'Xvfb.elf'
            server.write_bytes(b'other profile')
            with self.assertRaisesRegex(ValueError, 'identity drift Xvfb'):
                checkpoint.drawing(server, Path(root))

    def test_reject_incomplete_or_occupied_checkpoint(self):
        with tempfile.TemporaryDirectory() as root, patch.object(checkpoint, 'ROOT', Path(root)):
            p = Path(root)
            out = p / 'zig-out/checkpoint-test'
            with self.assertRaisesRegex(ValueError, 'regular file receipt'):
                checkpoint.prepare(p, p, p, p, p, out)
            self.assertFalse((out / 'receipt.json').exists())
            with self.assertRaises(FileExistsError):
                checkpoint.prepare(p, p, p, p, p, out)

    def test_same_pass_marker_does_not_make_serial_evidence_interchangeable(self):
        smoke = checkpoint.desktop_smoke
        draw = b'\n'.join((smoke.CLIENT, smoke.SERVER, smoke.RESULT, smoke.MARKER))
        files = [f'NATIVE terminal slot={s} generation={g} kind=1 detail={v}'
                 for g in (1, 2) for s, v in ((2, 29), (0, 29), (1, 17))]
        files += ['NATIVE supervisor result=100 reclaimed=6', smoke.MARKER.decode()]
        checkpoint.fileio_batch.check_serial(files)
        smoke.verify_serial(draw)
        with self.assertRaises(ValueError):
            checkpoint.fileio_batch.check_serial(draw.decode().splitlines())
        with self.assertRaises(ValueError):
            smoke.verify_serial('\n'.join(files).encode())
