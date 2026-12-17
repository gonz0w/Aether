# SPDX-License-Identifier: BSD-2-Clause
"""Pending-marker refusal must occur at the scoped admission guard."""
import importlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
guard = importlib.import_module('run-package-guard')


class PendingGuard(unittest.TestCase):
    def test_only_the_guard_boundary_is_accepted(self):
        host = dict(status='complete', terminal='startup-failure', group_absent=True,
                    host_stop_confirmed=True, stdout_eof=True, stderr_eof=True,
                    capture_complete=True, input_bytes=0)
        raw = (b'NATIVE MEMORY admitted slot=0 generation=1 used=8192\n'
               b'AETHER HASH FAIL v=1 c=-22 p=cold-auth t=19 n=14 b=6666\n'
               b'AETHER PANIC: native supervisor terminated\n')
        guard.verify(raw, host)
        for changed in (raw.replace(b'n=14', b'n=13'), raw.replace(b'n=14', b'n=15'),
                        raw.replace(b'-22', b'-5'), raw.replace(b'cold-auth', b'ready'),
                        raw + b'NATIVE MEMORY admitted slot=1 generation=1 used=1\n',
                        raw + b'AETHER NATIVE BLOCK PASS\n', raw + raw):
            with self.assertRaises(ValueError):
                guard.verify(changed, host)
        with self.assertRaises(ValueError):
            guard.verify(raw, dict(host, host_stop_confirmed=False))


if __name__ == '__main__':
    unittest.main()
