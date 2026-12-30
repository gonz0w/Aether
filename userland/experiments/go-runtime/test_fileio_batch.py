# SPDX-License-Identifier: BSD-2-Clause
"""Host-only controls for the Go file witness."""
import hashlib
import struct
import tempfile
from pathlib import Path
import unittest

from fileio_batch import check_serial, envelope
import fileio_build


class FileBatch(unittest.TestCase):
    def test_slot_order_identity_and_bounds(self):
        slots = dict(parent=b'go', backend=b'worker', child=b'child', broker=b'owner')
        pins = {key: hashlib.sha256(value).hexdigest() for key, value in slots.items()}
        data = envelope(**slots, reviewed=pins)
        self.assertEqual(struct.unpack('<8s6I', data[:32]), (b'AENMX001', 2, 6, 5, 5, 0, 0))
        self.assertEqual(data[80:], b'goworkerchildowner')
        for key, value in [('parent', b''), ('backend', b'x' * 1048577),
                           ('child', slots['parent']), ('broker', b'x' * 8193)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                envelope(**{**slots, key: value}, reviewed=pins)

    def test_both_generations_and_final_reclamation(self):
        lines = [f'NATIVE terminal slot={s} generation={g} kind=1 detail={v}'
                 for g in [1, 2] for s, v in [(2, 29), (0, 29), (1, 17)]]
        lines.extend(['NATIVE supervisor result=100 reclaimed=6', 'AETHER NATIVE CONNECTIONS PASS'])
        check_serial(['boot', *lines])
        for bad in [lines[3:], lines[:-1], lines + lines, lines + ['kernel panic'],
                    [lines[1], lines[0], *lines[2:]], [line.replace('=6', '=5') for line in lines],
                    [line.replace('detail=29', 'detail=90') for line in lines]]:
            with self.assertRaises(ValueError):
                check_serial(bad)

    def test_unpinned_archive_and_reused_output(self):
        with tempfile.TemporaryDirectory() as work:
            archive = Path(work) / 'bad'
            archive.write_bytes(b'not the SDK')
            output = Path(work) / 'out'
            with self.assertRaisesRegex(ValueError, 'wrong SDK archive'):
                fileio_build.main(archive, output)
            self.assertFalse((output / 'parent.elf').exists())
            with self.assertRaises(FileExistsError):
                fileio_build.main(archive, output)
