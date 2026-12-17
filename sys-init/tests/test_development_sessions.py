# SPDX-License-Identifier: BSD-2-Clause
"""Compiler interactive deadlines and automated session isolation."""
from contextlib import nullcontext
import json
import tempfile
from types import SimpleNamespace
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
serial = importlib.import_module('persistent_zsh_serial')
development = importlib.import_module('run-development')
from test_persistent_zsh_run import ENGINE, FAILURE, HOST


class DevelopmentSessions(unittest.TestCase):
    def test_loss_and_blank_startup_require_ordered_confirmed_cleanup(self):
        host = dict(HOST, terminal='startup-failure', capture_complete=True)
        blank = FAILURE.replace(b'AETHER PANIC:', b'FS RECLAIMED\nAETHER PANIC:')
        loss = blank.replace(b'NATIVE terminal', b'AETHER FS STOP\nNATIVE terminal').replace(
            b'kind=1 detail=5', b'kind=3 detail=143').replace(
            b'FS RECLAIMED', b'AETHER HASH FAIL v=1 c=-5 p=root t=1 n=0 b=99\nFS RECLAIMED')
        for mode, raw in [('failure', blank), ('engine-loss', loss)]:
            result = development.check(raw, mode, host)
            self.assertTrue(result['engine_reclaimed'])
            self.assertFalse(result['clean_halt'])
            self.assertEqual(result['export'], 'unverified')
            for changed in (raw.replace(b'FS RECLAIMED\n', b''), raw + b'FS RECLAIMED\n',
                            raw.replace(b'FS RECLAIMED', b'FS UNKNOWN'), raw + b'FS UNCERTAIN\n',
                            b'FS RECLAIMED\n' + raw.replace(b'FS RECLAIMED\n', b''),
                            raw.replace(b'phase=7', b'phase=6'), raw + ENGINE,
                            raw + b'AETHER-ZSH> ', raw.replace(b'kind=3 detail=143', b'kind=1 detail=0')
                            if mode == 'engine-loss' else raw.replace(b'detail=5', b'detail=0')):
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    development.check(changed, mode, host)
            with self.assertRaises(ValueError):
                development.check(raw, mode, dict(host, input_bytes=1))
        for changed in (loss.replace(b'p=root', b'p=ready'), loss.replace(b'c=-5', b'c=-22'), loss.replace(b'n=0', b'n=3'),
                        loss + b'AETHER FS STOP\n', loss.replace(b'AETHER FS STOP\n', b'')):
            with self.assertRaises(ValueError):
                development.check(changed, 'engine-loss', host)

    def test_engine_loss_is_an_explicit_fresh_base_selection(self):
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'))
        self.assertEqual(development.selection(args, 'engine-loss'), 'development-engine-loss')
        for changed in (dict(fixture=None), dict(with_make=True), dict(with_cc=True),
                        dict(with_package_disk=True), dict(with_make_choices=True),
                        dict(package_disk=Path('package')), dict(make_choice='lean')):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                development.selection(SimpleNamespace(**(vars(args) | changed)), 'engine-loss')

    def test_failed_negative_observation_keeps_stopped_disk_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp).resolve()
            disk = stage / 'disk'
            disk.write_bytes(b'changed')
            identity = development.boot.identity(disk)
            host = dict(HOST, terminal='startup-failure', capture_complete=True)
            result = dict(before='a' * 64)
            with self.assertRaises(ValueError):
                development.record_negative(stage, FAILURE, host, 'engine-loss', result, disk, identity)
            saved = json.loads((stage / 'result.json').read_text())
            self.assertEqual(saved['status'], 'failed')
            self.assertEqual(saved['after'], development.boot.digest(disk))
            self.assertTrue(saved['disk_changed'])
            self.assertEqual(saved['observed']['export'], 'unverified')
            self.assertIsNone(saved['observed']['engine_reclaimed'])
            self.assertFalse((stage / 'export.json').exists())
            accepted = stage / 'accepted'
            accepted.mkdir()
            blank = FAILURE.replace(b'AETHER PANIC:', b'FS RECLAIMED\nAETHER PANIC:')
            valid = dict(before=development.boot.digest(disk))
            development.record_negative(accepted, blank, host, 'failure', valid, disk, identity)
            self.assertEqual(json.loads((accepted / 'result.json').read_text())['status'], 'passed')
            self.assertFalse((accepted / 'export.json').exists())
            other = stage / 'unknown'
            other.mkdir()
            with patch.object(development.boot, 'digest') as digest, self.assertRaises(ValueError):
                development.record_negative(other, FAILURE, dict(host, group_absent=False),
                                            'failure', {}, disk, identity)
            digest.assert_not_called()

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
