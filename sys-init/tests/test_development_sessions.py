# SPDX-License-Identifier: BSD-2-Clause
"""Compiler interactive deadlines and automated session isolation."""
from contextlib import nullcontext
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
serial = importlib.import_module('persistent_zsh_serial')


class DevelopmentSessions(unittest.TestCase):
    def test_only_manual_compiler_capture_has_extended_deadlines(self):
        for manual, compiler, expected in ((False, False, (330, 360)),
                                           (True, False, (330, 360)),
                                           (True, True, (900, 930))):
            with patch.object(serial, 'terminal', return_value=nullcontext()), \
                 patch.object(serial.subprocess, 'Popen', side_effect=OSError('no guest')):
                _, record = serial.capture([], file_limit=1, manual=manual, compiler_manual=compiler)
            self.assertEqual((record['session_seconds'], record['total_seconds']), expected)
            self.assertEqual(record['error'], 'no guest')
        for options in ({'compiler_manual': True}, {'manual': True, 'compiler_manual': 1}):
            with self.assertRaises(ValueError):
                serial.capture([], file_limit=1, **options)

    def test_long_session_still_has_a_workload_deadline_and_unchanged_capture_bound(self):
        class Transfer:
            def __init__(self):
                self.record = {'input_stages': [], 'first_prompt_offset': 0}
                self.overflow = False
                self.uart = bytearray(b'NATIVE init halted ticks=1 idle=1 reclaimed=3\n'
                                      b'AETHER NATIVE BLOCK PASS\n')
                self.pending = b''
        for seconds, now, passes in ((330, 400, False), (900, 400, True), (900, 900, False)):
            with patch.object(serial.time, 'monotonic', return_value=now):
                args = (Transfer(), 0, seconds + 30, True, False, (), [])
                if passes:
                    self.assertEqual(serial.run_session(*args, session_seconds=seconds), 'halt')
                else:
                    with self.assertRaises(TimeoutError):
                        serial.run_session(*args, session_seconds=seconds)
        self.assertEqual(serial.LIMITS['stdout'], 65536)
        self.assertEqual(serial.FIRST_PROMPT_SECONDS, 60)
        self.assertEqual(serial.STOP_SECONDS, 9)


if __name__ == '__main__':
    unittest.main()
