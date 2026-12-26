# SPDX-License-Identifier: BSD-2-Clause
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import desktop_smoke as smoke


class DesktopTest(unittest.TestCase):
    def test_roles(self):
        data = smoke.bundle(b"server", b"client", b"owner")
        self.assertEqual(data[0:8], b"AENDSK01")
        self.assertEqual(data[56:], b"serverclientowner")
        for slot, limit in enumerate([1536 * 1024, 1024 * 1024, 16384]):
            for invalid in (b"", bytes(limit + 1)):
                images = [b"s", b"c", b"o"]
                images[slot] = invalid
                with self.assertRaises(ValueError):
                    smoke.bundle(*images)

    def test_exit_order_and_reclamation(self):
        lines = [smoke.CLIENT, smoke.SERVER, smoke.RESULT, smoke.MARKER]
        smoke.verify_serial(b"\r\n".join(lines))
        for bad in [lines[::-1], lines * 2, lines + [b"AETHER PANIC: late"],
                    [smoke.CLIENT[:-1] + b"120", *lines[1:]],
                    *[lines[:i] + lines[i + 1:] for i in range(len(lines))]]:
            with self.assertRaises(ValueError):
                smoke.verify_serial(b"\n".join(bad))

    def test_review_and_single_attempt(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                smoke, "OUT", Path(directory)), patch.object(
                smoke, "candidate", return_value="pinned"), patch.object(
                smoke.native_smoke, "run", side_effect=TimeoutError) as run:
            with self.assertRaises(ValueError):
                smoke.boot("different")
            run.assert_not_called()
            with self.assertRaises(TimeoutError):
                smoke.boot("pinned")
            with self.assertRaises(FileExistsError):
                smoke.boot("pinned")
            run.assert_called_once_with(Path(directory) / "aether.iso", marker=smoke.MARKER)


if __name__ == "__main__":
    unittest.main()
