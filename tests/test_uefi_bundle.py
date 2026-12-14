# SPDX-License-Identifier: BSD-2-Clause
"""Focused tests of the offline ESP adapter and native sector comparison."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import uefi_bundle as esp
from fixtures.uefi_reader import check

GUIDS = 'f4a7b428e7de59478d5927710243c3ee12b272e3897d5243b588d45f1cf746b8e956f6dcda1aeb45906b3be7e440e86c'
INSTALL = dict(manifest_sha256='a' * 64, first_boot_sha256='b' * 64,
               record_sha256='c' * 64, payload_bytes=4096)


def preview():
    payload = [bytes([n + 1]) * (513 + n) for n in range(10)]
    return esp.selection(GUIDS, 21, 22, INSTALL, 'd' * 64, payload)


class UefiBundle(unittest.TestCase):
    def test_selection_requires_exact_target_installation_and_order(self):
        original = preview()
        pin = esp.digest(original[-1])
        esp.authorize(original, pin, INSTALL['record_sha256'])
        with self.assertRaises(ValueError):
            esp.authorize(original, pin, 'e' * 64)
        for ids in [(GUIDS, 0, 22), (GUIDS, 1 << 64, 22), (GUIDS, 21, 21),
                    ('00' * 48, 21, 22), (GUIDS[:32] * 3, 21, 22)]:
            with self.assertRaises(ValueError):
                esp.selection(*ids, INSTALL, 'd' * 64, original[:-1])
        swapped = original[:-1].copy()
        swapped[3], swapped[4] = swapped[4], swapped[3]
        with self.assertRaises(ValueError):
            esp.authorize([*swapped, original[-1]], pin, INSTALL['record_sha256'])
        with self.assertRaises(ValueError):
            esp.selection(GUIDS, 21, 22, INSTALL, 'd' * 64, swapped[:-1])
        for changed in (esp.selection(GUIDS, 21, 23, INSTALL, 'd' * 64, original[:-1]),
                        esp.selection(GUIDS, 21, 22, INSTALL, 'd' * 64, swapped),
                        esp.selection(GUIDS, 21, 22, dict(INSTALL, first_boot_sha256='e' * 64),
                                      'd' * 64, original[:-1])):
            with self.assertRaises(ValueError):
                esp.authorize(changed, pin, INSTALL['record_sha256'])

    def test_full_readback_and_refusals(self):
        files = preview()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tool = esp.compile_tool(root)
            bundle = root / 'esp.fat'
            esp.prepare(tool, files, bundle)
            check(bundle, dict(zip(esp.NAMES, files, strict=True)))
            with self.assertRaises(FileExistsError):
                esp.prepare(tool, files, bundle)
            link = root / 'linked.fat'
            link.symlink_to(bundle)
            with self.assertRaises((ValueError, OSError)):
                esp.verify(tool, files, link)
            with bundle.open('r+b') as stream:
                for offset in (510, 32 * 512 + 8, esp.SIZE - 1):
                    stream.seek(offset)
                    old = stream.read(1)
                    stream.seek(offset)
                    stream.write(bytes([old[0] ^ 1]))
                    stream.flush()
                    with self.assertRaises(ValueError):
                        esp.verify(tool, files, bundle)
                    stream.seek(offset)
                    stream.write(old)
                stream.truncate(esp.SIZE - 1)
            with self.assertRaises(ValueError):
                esp.verify(tool, files, bundle)


if __name__ == '__main__':
    unittest.main()
