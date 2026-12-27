# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic controls only. Never compile package inputs here."""
import struct
import tempfile
import unittest
from pathlib import Path

import origins_wc_link as link


class Link(unittest.TestCase):
    def test_strip(self):
        elf = bytearray(160)
        struct.pack_into('<Q', elf, 32, 64)
        struct.pack_into('<HH', elf, 54, 56, 1)
        struct.pack_into('<IIQQQQQQ', elf, 64, 1, 4, 0, 0, 0, len(elf), len(elf), 1)
        stripped = elf.copy()
        stripped[42] = 1
        link.check_strip(elf, stripped)
        for pos in (24, 32, 54, 56, 64, 80, 159):
            changed = stripped.copy()
            changed[pos] ^= 1
            with self.assertRaises(ValueError):
                link.check_strip(elf, changed)
        with self.assertRaises(ValueError):
            link.check_strip(elf, stripped[:-1])

    def test_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior = Path(tmp).resolve()
            (prior / 'headers.json').write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'digest'):
                link.retained(prior, '0' * 64)
        with self.assertRaises(ValueError):
            link.h.dispatch(b'APPLET(wc) APPLET(ls)')

    def test_symbols(self):
        good = [b'', b'wc_main T 12\n_start T 10\n__wrap_main T 11', b'  ab: ret', b'There are no relocations in this file.']
        link.check_symbols(*good)
        for index, bad in enumerate((b'U open', b'_start T 1', b'  ab: syscall', b'R_X86_64_64')):
            args = good.copy()
            args[index] = bad
            with self.assertRaises(ValueError):
                link.check_symbols(*args)

    def test_size(self):
        self.assertEqual(link.frame([bytes(102400 - 64)]), 102400)
        with self.assertRaises(ValueError):
            link.frame([bytes(102400 - 63)])


if __name__ == '__main__':
    unittest.main()
