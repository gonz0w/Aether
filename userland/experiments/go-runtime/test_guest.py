# SPDX-License-Identifier: BSD-2-Clause
"""Check the one-attempt guard and serial verdict without starting QEMU."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import guest

RESULT = b"NATIVE supervisor result=100 reclaimed=2\n"
PASS = b"AETHER NATIVE IO PASS\n"


class GuestChecks(unittest.TestCase):
    def test_verdict(self):
        guest.verify_serial(RESULT + PASS)
        for raw in (RESULT, PASS, PASS + RESULT, RESULT + PASS * 2, RESULT * 2 + PASS,
                    RESULT + PASS + b"AETHER PANIC: fault\n",
                    RESULT.replace(b"reclaimed=2", b"reclaimed=1") + PASS):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                guest.verify_serial(raw)

    def test_refusals_before_launch(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(guest, "OUT", Path(directory)), \
                patch.object(guest.deps, "verify"), \
                patch.object(guest, "candidate", return_value="reviewed"), \
                patch.object(guest.io_smoke, "run", side_effect=TimeoutError) as run:
            with self.assertRaises(ValueError):
                guest.boot("changed")
            run.assert_not_called()
            with self.assertRaises(TimeoutError):
                guest.boot("reviewed")
            with self.assertRaises(FileExistsError):
                guest.boot("reviewed")
            run.assert_called_once()
