# SPDX-License-Identifier: BSD-2-Clause
"""Immutable single-tool reference and source identity controls."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rescue_tr as tr


class RescueTr(unittest.TestCase):
    def test_closed_reference(self):
        binary = b'\x7fELF' + bytes(100)
        with patch.object(tr, 'ELF_SHA256', hashlib.sha256(binary).hexdigest()):
            raw = tr.pack(binary)
            self.assertEqual(raw, b'AERTR001' + len(binary).to_bytes(4, 'little') + bytes(52) + binary)
            tr.validate(raw)
            for i in (0, 8, 12, 63, 64, len(raw) - 1):
                with self.assertRaises(ValueError):
                    tr.validate(raw[:i] + bytes([raw[i] ^ 1]) + raw[i+1:])
            for other in (b'', raw[:64], raw[:-1], raw + b'\0'):
                with self.assertRaises(ValueError):
                    tr.validate(other)

    def test_selection(self):
        shell = b'sh'
        raw = b'module'
        owner = tr.BANNER + hashlib.sha256(raw).digest()
        members = {'owner.bin': owner, 'boot-data.bin': raw, 'zsh.elf': shell, 'helper.elf': shell}
        with patch.object(tr, 'SHELL_SHA256', hashlib.sha256(shell).hexdigest()):
            tr.check_selection(members, True)
            with self.assertRaises(ValueError):
                tr.check_selection(members, False)
            for key in members:
                with self.assertRaises(ValueError):
                    tr.check_selection({**members, key: b'other'}, True)


if __name__ == '__main__':
    unittest.main()
