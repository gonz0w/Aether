# SPDX-License-Identifier: BSD-2-Clause
"""Refuse incompatible linker layouts before altering the program headers."""
from pathlib import Path
import importlib.util
import struct
import unittest

spec = importlib.util.spec_from_file_location("go_fit", Path(__file__).with_name("fit.py"))
fit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fit)


class TLSLayout(unittest.TestCase):
    def setUp(self):
        self.data = bytearray(8192)
        struct.pack_into("<QQQ", self.data, 24, 0x201000, 64, 344)
        struct.pack_into("<4H", self.data, 54, 56, 5, 64, 16)
        for i, kind in enumerate((6, 1, 1, 1, 0x6474e551)):
            fit.PH.pack_into(self.data, 64 + i * 56, kind, 6, 4096, 0x203000, 0, 280, 280, 8)
        struct.pack_into("<QQ", self.data, 4096, 0, 0x414554484552)

    def test_unmapped_or_misaligned(self):
        for address in (0x202ff8, 0x203001, 0x203110):
            with self.assertRaisesRegex(ValueError, "initialized writable"):
                fit.bind_tls(self.data, address)

    def test_bad_initializer(self):
        self.data[4096] = 1
        with self.assertRaisesRegex(ValueError, "initializer"):
            fit.bind_tls(self.data, 0x203000)

    def test_occupied_padding(self):
        self.data[1368] = 1
        with self.assertRaisesRegex(ValueError, "padding"):
            fit.bind_tls(self.data, 0x203000)

    def test_preserve_sections_and_code(self):
        self.data[344:1368] = bytes(range(256)) * 4
        result = fit.bind_tls(self.data, 0x203000)
        self.assertEqual(result[400:1424], self.data[344:1368])
        self.assertEqual(result[1424:], self.data[1424:])
