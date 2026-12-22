# SPDX-License-Identifier: BSD-2-Clause
"""XKM boundary controls and refusal before host compilation."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("keymap", Path(__file__).with_name("keymap.py"))
keymap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keymap)


class Keymap(unittest.TestCase):
    def test_bad_sources_before_extraction(self):
        original = keymap.PINS
        try:
            for name, pin in original.items():
                keymap.PINS = {name: pin}
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    for data in (None, b"changed"):
                        if data is not None:
                            (root / (name + ".tar.xz")).write_bytes(data)
                        with self.assertRaisesRegex(ValueError, "missing or changed"):
                            keymap.sources(root, root / "work")
                        self.assertFalse((root / "work").exists())
        finally:
            keymap.PINS = original

    def test_structural_refusals(self):
        import struct
        data = bytearray(b"\x0fmkx" + struct.pack("<4B2H", 22, 8, 255, 7, 127, 0))
        for i in range(7):
            data += struct.pack("<4H", i, 1, 8, 68 + 8 * i)
        data += data[12:68]
        self.assertEqual(keymap.check_xkm(data), list(range(7)))
        self.assertEqual(keymap.refusal_checks(data), 8)
        for index, value in ((6, 0), (8, 126), (18, 67), (26, 68), (20, 0)):
            bad = bytearray(data)
            bad[index] = value
            with self.assertRaises(ValueError):
                keymap.check_xkm(bad)
