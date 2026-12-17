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


def restart_uart():
    def admit(slot, generation):
        return f'NATIVE MEMORY admitted slot={slot} generation={generation} used=1 remaining=1\n'.encode()
    def retire(slot, generation, reclaimed):
        return (f'NATIVE terminal slot={slot} generation={generation} kind=1 detail=0\n'
                f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase=7 selected=6 pages=8192 reclaimed={reclaimed}\n').encode()
    return (admit(0, 1) + admit(1, 1) + b'AETHER-ZSH> print FS-SESSION; exit 0\nFS-SESSION\n'
            + retire(1, 1, 1) + b'AETHER FS RESTART v=1\n' + retire(0, 1, 2)
            + b'FS DENY used=0 cleanup=unknown started=0\n' + admit(0, 2)
            + b'FS START used=1 cleanup=ok generation=2\n' + retire(0, 2, 3) + admit(0, 3)
            + b'FS START used=2 cleanup=ok generation=3\nFS DENY used=2 cleanup=live started=0\n'
            + retire(0, 3, 4)
            + b'AETHER DEVELOPMENT OWNER v=1 requests=30 descendants=0 root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
            + b'NATIVE init halted ticks=30 idle=2 reclaimed=4\nAETHER NATIVE BLOCK PASS\n')


class DevelopmentSessions(unittest.TestCase):
    def test_restart_requires_the_complete_session_and_retirement_sequence(self):
        raw = restart_uart()
        host = dict(HOST, capture_complete=True, terminal='halt', input_bytes=len(development.RESTART_INPUT))
        result = development.check(raw, 'engine-restart', host)
        self.assertEqual((result['retries_used'], result['engine_generations'], result['reclaims']), (2, 3, 4))
        self.assertEqual(result['export'], 'confirmed')
        self.assertEqual(development.check(raw.replace(b'\n', b'\r\n'), 'engine-restart', host), result)
        for before, after in ((b'descendants=0', b'descendants=1'), (b'root_status=0', b'root_status=1'),
                              (b'kind=1 detail=0', b'kind=3 detail=143'),
                              (b'cleanup=unknown started=0', b'cleanup=ok started=1'),
                              (b'used=2 cleanup=live', b'used=1 cleanup=live'),
                              (b'phase=7', b'phase=6'), (b'FS-SESSION\nNATIVE terminal', b'NATIVE terminal'),
                              (b'reclaimed=4\nAETHER', b'reclaimed=3\nAETHER'),
                              (b'slot=0 generation=3', b'slot=0 generation=4'),
                              (b'FS START used=1 cleanup=ok generation=2\n', b'')):
            with self.subTest(before=before), self.assertRaises(ValueError):
                development.check(raw.replace(before, after), 'engine-restart', host)
        for extra in (b'AETHER-ZSH> ', b'AETHER PANIC: fail\n', b'NATIVE fault slot=0\n',
                      b'AETHER FS RESTART v=1\n', b'FS DENY used=2 cleanup=live started=0\n',
                      b'AETHER NATIVE BLOCK PASS\n'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                development.check(raw + extra, 'engine-restart', host)
        marker = b'FS DENY used=0 cleanup=unknown started=0\n'
        with self.assertRaises(ValueError):
            development.check(marker + raw.replace(marker, b''), 'engine-restart', host)
        for key in ('host_stop_confirmed', 'group_absent', 'capture_complete', 'stdout_eof', 'stderr_eof'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                development.check(raw, 'engine-restart', dict(host, **{key: False}))
        for changed in (dict(terminal='startup-failure'), dict(input_bytes=0)):
            with self.assertRaises(ValueError):
                development.check(raw, 'engine-restart', host | changed)

    def test_restart_requires_a_fresh_base_fixture_and_has_one_scripted_command(self):
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'))
        self.assertEqual(development.selection(args, 'engine-restart'), 'development-engine-restart')
        self.assertEqual(development.RESTART_INPUT, b'print FS-SESSION; exit 0\r')
        for changed in (dict(fixture=None), dict(with_make=True), dict(with_cc=True),
                        dict(with_package_disk=True), dict(with_make_choices=True),
                        dict(package_disk=Path('package')), dict(make_choice='lean')):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                development.selection(SimpleNamespace(**(vars(args) | changed)), 'engine-restart')

    def test_restart_receipt_never_publishes_an_ordinary_export(self):
        raw = restart_uart()
        host = dict(HOST, capture_complete=True, terminal='halt', input_bytes=len(development.RESTART_INPUT))
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp).resolve()
            disk = stage / 'disk'
            disk.write_bytes(b'disk')
            identity = development.boot.identity(disk)
            with patch.object(development.boot, 'written_native_media_snapshot', return_value={'sha256': 'b' * 64}):
                development.record_restart(stage, raw, host, {'mode': 'engine-restart'}, disk, identity)
            result = json.loads((stage / 'result.json').read_text())
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(result['after'], 'b' * 64)
            self.assertEqual(result['observed']['engine_generations'], 3)
            self.assertFalse((stage / 'export.json').exists())
            failed = stage / 'unknown'
            failed.mkdir()
            with patch.object(development.boot, 'written_native_media_snapshot') as snapshot, self.assertRaises(ValueError):
                development.record_restart(failed, raw, host | {'group_absent': False}, {}, disk, identity)
            snapshot.assert_not_called()
            self.assertEqual(json.loads((failed / 'result.json').read_text())['status'], 'failed')
            self.assertFalse((failed / 'export.json').exists())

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
