# SPDX-License-Identifier: BSD-2-Clause
"""Compiler interactive deadlines and automated session isolation."""
from contextlib import nullcontext
import json
import io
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
        lines = [f'NATIVE terminal slot={slot} generation={generation} kind=1 detail=0\n']
        for phase in range(1, 8):
            lines.append(f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase={phase} '
                         f'selected={slot if phase == 1 else 10} pages={640 if slot else 8192} '
                         f'reclaimed={reclaimed if phase == 7 else reclaimed - 1}\n')
        return ''.join(lines).encode()
    return (admit(0, 1) + admit(1, 1) + b'AETHER-ZSH> print FS-SESSION; exit 0\nFS-SESSION\n'
            + retire(1, 1, 1) + b'AETHER FS RESTART v=1\n' + retire(0, 1, 2)
            + b'FS DENY used=0 cleanup=unknown started=0\n' + admit(0, 2)
            + b'FS START used=1 cleanup=ok generation=2\n' + retire(0, 2, 3) + admit(0, 3)
            + b'FS START used=2 cleanup=ok generation=3\nFS DENY used=2 cleanup=live started=0\n'
            + retire(0, 3, 4)
            + b'AETHER DEVELOPMENT OWNER v=1 requests=30 descendants=0 root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
            + b'NATIVE init halted ticks=30 idle=2 reclaimed=4\nAETHER NATIVE BLOCK PASS\n')


class DevelopmentSessions(unittest.TestCase):
    def test_configured_role_and_check_are_validated_before_media(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            image = root / 'image'
            image.mkdir()
            args = SimpleNamespace(image=image, session=root / 'new-session', fixture=None,
                                   with_make=False, check='failure')
            report = dict(role='development-engine-restart', status='prepared')
            (image / 'image.json').write_text(json.dumps(report))
            verifier = SimpleNamespace(verify_image=lambda _image, _report: 2)
            with patch.dict(sys.modules, serial_boot=verifier):
                self.assertEqual(development.verified_selection(args, 'failure')[3], report['role'])
                args.fixture = root / 'fixture'
                with self.assertRaisesRegex(ValueError, 'blank media'):
                    development.verified_selection(args, 'failure')
                self.assertEqual(development.verified_selection(args, 'engine-restart')[2], 2)
                args.fixture = None
                for mode in ('manual', 'first', 'cold', 'engine-loss'):
                    with self.subTest(mode=mode), self.assertRaises(ValueError):
                        development.verified_selection(args, mode)
                args.with_make = True
                with self.assertRaises(ValueError):
                    development.verified_selection(args, 'failure')
                args.with_make = False
            for configured in (None, 0, True, 1):
                with patch.dict(sys.modules, serial_boot=SimpleNamespace(verify_image=lambda *_, c=configured: c)), \
                        self.assertRaises(ValueError):
                    development.verified_selection(args, 'failure')
            report['role'] = 'development'
            (image / 'image.json').write_text(json.dumps(report))
            with patch.dict(sys.modules, serial_boot=SimpleNamespace(verify_image=lambda *_: 0)):
                self.assertEqual(development.verified_selection(args, 'failure')[2:], (0, 'development'))
            with patch.dict(sys.modules, serial_boot=SimpleNamespace(verify_image=lambda *_: 2)), \
                    self.assertRaises(ValueError):
                development.verified_selection(args, 'failure')
            def reject(*_):
                raise ValueError('plan identity mismatch')
            with patch.dict(sys.modules, serial_boot=SimpleNamespace(verify_image=reject)), \
                    patch.object(development, 'run_selected') as run_selected, \
                    patch.object(development.boot, 'prepare_native_fixture') as prepare, \
                    patch.object(development.boot, 'failure_disk') as blank, \
                    self.assertRaisesRegex(ValueError, 'plan identity mismatch'):
                development.run(args)
            self.assertFalse(args.session.exists())
            run_selected.assert_not_called()
            prepare.assert_not_called()
            blank.assert_not_called()

    def test_configured_summary_uses_verified_completion_and_stderr_only(self):
        args = SimpleNamespace(check='engine-restart')
        complete = dict(observed=dict(retries_used=2))
        for mode, expected in [('engine-restart', '2 retries. Shutdown confirmed'),
                               ('failure', 'Filesystem startup failed. Zsh withheld.'), ('manual', '')]:
            args.check = mode
            with patch.object(development, 'verified_selection', return_value=(None, {}, 2, 'development-engine-restart')), \
                    patch.object(development, 'run_selected', return_value=complete), \
                    patch('sys.stdout', new_callable=io.StringIO) as stdout, \
                    patch('sys.stderr', new_callable=io.StringIO) as stderr:
                development.run(args)
            self.assertEqual(stdout.getvalue(), '')
            if expected:
                self.assertIn(expected, stderr.getvalue())
                if mode == 'failure':
                    self.assertIn('Export unknown.', stderr.getvalue())
            else:
                self.assertEqual(stderr.getvalue(), '')
        with patch.object(development, 'verified_selection', return_value=(None, {}, 2, 'development-engine-restart')), \
                patch.object(development, 'run_selected', side_effect=ValueError('incomplete capture')), \
                patch('sys.stderr', new_callable=io.StringIO) as stderr, self.assertRaises(ValueError):
            development.run(args)
        self.assertIn('[WARN]', stderr.getvalue())
        self.assertNotIn('Shutdown confirmed', stderr.getvalue())
        self.assertNotIn('cleanup confirmed', stderr.getvalue())
        with patch.object(development, 'verified_selection', return_value=(None, {}, None, 'development')), \
                patch.object(development, 'run_selected', return_value=complete), \
                patch('sys.stderr', new_callable=io.StringIO) as stderr:
            development.run(args)
        self.assertEqual(stderr.getvalue(), '')

    def test_early_rescue_halt_keeps_failed_transport_without_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            host = dict(HOST, status='failed', error='early halt')
            with self.assertRaises(ValueError):
                development.record_terminal(stage, b'', 'rescue', {'transport': host}, None, None)
            result = json.loads((stage / 'result.json').read_bytes())
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['transport'], host)
            self.assertNotIn('after', result)

    def test_rescue_files_exact_reads_and_cold_chain(self):
        d = development
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'))
        with tempfile.TemporaryDirectory() as temp:
            session = Path(temp).resolve()
            disk = session / 'native-namespace.raw'
            disk.write_bytes(b'fixture')
            for index, mode in enumerate(d.FILE_STEPS, 1):
                self.assertEqual(d.selection(args, mode), 'development-rescue')
                with patch.object(args, 'fixture', None if args.fixture else disk), self.assertRaises(ValueError):
                    d.selection(args, mode)
                if index > 1:
                    with patch.object(d.boot, 'written_native_media_snapshot', return_value={}) as snapshot:
                        d.file_continuity(session, mode, disk, 'qemu')
                        snapshot.assert_called_once_with(disk, 'a' * 64)
                        for key, value in [('qemu', 'other'), ('disk', [1, 2]), ('status', 'failed'),
                                           ('iso', 'bad'), ('after', None), ('mode', mode), ('observed', {})]:
                            with self.subTest(key=key), self.assertRaises(ValueError):
                                receipt.write_text(json.dumps(previous | {key: value}))
                                d.file_continuity(session, mode, disk, 'qemu')
                        receipt.write_text(json.dumps(previous))
                        (stage / 'uart.bin').write_bytes(b'bad')
                        with self.assertRaises(ValueError):
                            d.file_continuity(session, mode, disk, 'qemu')
                args.fixture = None
                base = restart_uart()
                raw = base[:base.index(d.PROMPT)]
                stages = []
                for line, expected in d.FILE_STEPS[mode]:
                    self.assertLessEqual(len(line), 64)
                    stages.append(dict(prompt_offset=len(raw), uart_offset=len(raw) + len(d.RESCUE_PROMPT),
                                       input_bytes=len(line), accepted_bytes=len(line)))
                    raw += d.RESCUE_PROMPT + line[:-1] + b'\n' + expected
                raw += (base[base.index(b'NATIVE terminal'):base.index(b'AETHER FS RESTART')]
                        + base[base.index(b'NATIVE terminal slot=0'):base.index(b'FS DENY')]
                        + base[base.index(b'AETHER DEVELOPMENT OWNER'):].replace(b'reclaimed=4', b'reclaimed=2'))
                host = dict(HOST, capture_complete=True, terminal='halt', input_stages=stages,
                            input_bytes=sum(row['accepted_bytes'] for row in stages))
                observed = d.check(raw, mode, host)
                self.assertEqual(observed['backup'], 'mode=safe')
                self.assertEqual(observed['active'], 'bad' if index == 1 else 'mode=safe')
                for old, new in [(b'[mode=safe]', b'[mode=safeX]'), (b'BACKUP 1', b'BACKUP 0'),
                                 (b'phase=7', b'phase=5'), (b'exit 0', b'exit 1')]:
                    self.assertIn(old, raw)
                    with self.assertRaises(ValueError):
                        d.check(raw.replace(old, new, 1), mode, host)
                with self.assertRaises(ValueError):
                    d.check(raw, mode, dict(host, group_absent=False))
                stage = session / f'boot-{index}'
                stage.mkdir()
                (stage / 'uart.bin').write_bytes(raw)
                receipt = stage / 'result.json'
                previous = dict(mode=mode, status='passed', iso=d.FILE_ISO, role='development-rescue',
                                qemu='qemu', disk=d.boot.identity(disk), after='a' * 64,
                                observed=observed, transport=host)
                receipt.write_text(json.dumps(previous))

    def test_rescue_commands_fit_canonical_tty(self):
        for line in development.RESCUE_INPUTS:
            self.assertTrue(line.endswith(b'\r'))
            self.assertLessEqual(len(line), 64)

    def test_rescue_requires_fresh_media_and_checked_sh_before_cleanup(self):
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'))
        self.assertEqual(development.selection(args, 'rescue'), 'development-rescue')
        for changed in (dict(fixture=None), dict(with_make=True), dict(with_terminal=True),
                        dict(with_cc=True), dict(with_package_disk=True)):
            with self.assertRaises(ValueError):
                development.selection(SimpleNamespace(**(vars(args) | changed)), 'rescue')
        raw = restart_uart()
        script = b''.join(development.RESCUE_PROMPT + command[:-1] + b'\n' + response + b'\n'
                          for command, response in development.RESCUE_STEPS)
        script += development.RESCUE_PROMPT + b'exit 0\n'
        raw = (raw[:raw.index(development.PROMPT)] + script
               + raw[raw.index(b'NATIVE terminal'):raw.index(b'AETHER FS RESTART')]
               + raw[raw.index(b'NATIVE terminal slot=0'):raw.index(b'FS DENY')]
               + raw[raw.index(b'AETHER DEVELOPMENT OWNER'):].replace(b'reclaimed=4', b'reclaimed=2'))
        host = dict(HOST, capture_complete=True, terminal='halt',
                    input_bytes=sum(map(len, development.RESCUE_INPUTS)))
        self.assertEqual(development.check(raw, 'rescue', host)['shell'], 'sh')
        padded = raw.replace(development.RESCUE_PROMPT, b'%' + b' ' * 78 + b'\r \r' + development.RESCUE_PROMPT)
        self.assertEqual(development.check(padded, 'rescue', host)['shell'], 'sh')
        for original, wrong in [(b'sh|', b'zsh|'), (b'is|', b'ims|'), (b'clean\n', b'dirty\n'),
                                (b'/nonexistent', b'/pkg'), (b'2|a|b', b'1|a b|'),
                                (b'phase=7', b'phase=6'), (b'root_status=0', b'root_status=1'),
                                (development.RESCUE_PROMPT, development.PROMPT)]:
            with self.subTest(original=original), self.assertRaises(ValueError):
                development.check(raw.replace(original, wrong), 'rescue', host)
        with self.assertRaises(ValueError):
            development.check(raw, 'rescue', dict(host, group_absent=False))

    def test_rescue_lifecycle_requires_interrupt_state_eof_and_restore(self):
        mode = 'rescue-lifecycle'
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'))
        self.assertEqual(development.selection(args, mode), 'development-rescue')
        with self.assertRaises(ValueError):
            development.selection(SimpleNamespace(with_make=False, fixture=None), mode)
        inputs = serial.RESCUE_LIFECYCLE
        self.assertEqual(inputs[2::2], (b'\x03', b'\x04'))
        self.assertTrue(all(len(line) <= 64 for line in inputs))
        prompt = development.RESCUE_PROMPT
        script = (prompt + inputs[0] + b'\nSTART sh is 9 fresh\n'
                  + prompt + inputs[1] + b'\nWAIT\n\x03\n'
                  + prompt + inputs[3] + b'\nAFTER 130 9 kept\n' + prompt)
        source = restart_uart()
        raw = (source[:source.index(development.PROMPT)] + script
               + source[source.index(b'NATIVE terminal'):source.index(b'AETHER FS RESTART')]
               + source[source.index(b'NATIVE terminal slot=0'):source.index(b'FS DENY')]
               + source[source.index(b'AETHER DEVELOPMENT OWNER'):].replace(b'reclaimed=4', b'reclaimed=2'))
        host = dict(HOST, capture_complete=True, terminal='halt', input_bytes=sum(map(len, inputs)),
                    input_stages=[dict(input_bytes=len(x), accepted_bytes=len(x)) for x in inputs])
        self.assertTrue(development.check(raw, mode, host)['mode_restored'])
        for before, after in [(b'130', b'0'), (b'9 kept', b'8 kept'), (b'fresh', b'kept'),
                              (b'WAIT\n', b'WAIT\nBAD\n'), (b'mode_cleanup=0', b'mode_cleanup=1'),
                              (b'phase=7', b'phase=6'), (b'\x03', b''), (b'kept\n', b'kept\nexit 0\n')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                development.check(raw.replace(before, after), mode, host)
        host['input_stages'][-1]['accepted_bytes'] = 0
        with self.assertRaises(ValueError):
            development.check(raw, mode, host)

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

    def test_restart_rejects_incomplete_or_foreign_cleanup(self):
        raw = restart_uart()
        host = dict(HOST, capture_complete=True, terminal='halt', input_bytes=len(development.RESTART_INPUT))
        row = next(line for line in raw.splitlines(keepends=True) if b'generation=2 phase=4 ' in line)
        for changed in (raw.replace(row, b''), raw.replace(row, row * 2),
                        raw.replace(row, row.replace(b'generation=2', b'generation=65538')),
                        raw.replace(row, row.replace(b'slot=0', b'slot=1')),
                        raw.replace(row, row.replace(b'reclaimed=2', b'reclaimed=3')),
                        raw.replace(b'pages=8192 reclaimed=3', b'pages=8192 reclaimed=0'),
                        raw.replace(b'phase=7 selected=10', b'phase=7 malformed')):
            with self.subTest(change=changed.find(row)), self.assertRaises(ValueError):
                development.check(changed, 'engine-restart', host)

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

    def test_cleanup_clock_is_opt_in_on_failed_capture(self):
        for enabled in (True, False):
            child = SimpleNamespace(pid=123, stdin=None, stdout=io.BytesIO(), stderr=io.BytesIO())
            with (patch.object(serial, 'terminal', return_value=nullcontext()),
                  patch.object(serial.subprocess, 'Popen', return_value=child),
                  patch.object(serial, 'Transfer', side_effect=OSError('capture setup failed')),
                  patch.object(serial.time, 'monotonic', side_effect=[10, 13, 14]),
                  patch.object(serial, 'stop') as stop):
                _, record = serial.capture([], file_limit=1, record_stop=enabled)
            self.assertEqual(record['status'], 'failed')
            self.assertEqual(record['elapsed_seconds'], 4)
            self.assertEqual(record.get('stop_started_seconds'), 3 if enabled else None)
            self.assertEqual(stop.call_args.args[-1], 13 + serial.STOP_SECONDS)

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


class BytecountTimingTests(unittest.TestCase):
    def test_scripted_prompt_intervals(self):
        class Transfer:
            record = dict(input_stages=[])
            overflow = framed = False
            sources = [1]
            pending = b''
            child = object()
            uart = bytearray(serial.PROMPT)

            def pump(self, until, operator_input):
                self.record['input_stages'][-1]['accepted_bytes'] = len(self.pending)
                if self.pending == development.RUN:
                    self.uart.extend(b'echo\r\n6\r\nNATIVE terminal slot=2\nRUN 0\r\n' + serial.PROMPT)
                elif self.pending == b'exit 0\r':
                    self.uart.extend(b'\nNATIVE init halted ticks=1 idle=1 reclaimed=4\nAETHER NATIVE BLOCK PASS\n')
                else:
                    self.uart.extend(b'\n' + serial.PROMPT)
                self.pending = b''

        transfer = Transfer()
        times = []
        inputs = (development.RUN, b'other\r', development.RUN, b'exit 0\r')
        with patch.object(serial, 'exited', return_value=False), \
                patch.object(serial.time, 'monotonic', side_effect=[11, 12, 15, 17, 20]):
            self.assertEqual(serial.run_session(transfer, 10, 120, False, False, inputs, [],
                                                prompt_times=times), 'halt')
        self.assertEqual(times, [1, 2, 5, 7])
        stages = transfer.record['input_stages']
        measure = development.bytecount_seconds
        self.assertEqual(measure(transfer.uart, inputs, stages, times), [1, 2])
        for malformed in (times[:-1], [1, 2, 5, 4]):
            with self.assertRaises(ValueError):
                measure(transfer.uart, inputs, stages, malformed)
        for old, new in [(b'6', b'7'), (b'RUN 0', b'RUN 1')]:
            with self.assertRaises(ValueError):
                measure(transfer.uart.replace(old, new, 1), inputs, stages, times)
        with self.assertRaises(ValueError):
            measure(transfer.uart, inputs, [dict(stages[0], uart_offset=stages[1]['prompt_offset']),
                                            *stages[1:]], times)


class PackageTimingTests(unittest.TestCase):
    def session(self, inputs, identities=None, *, paired=False, leak=False):
        outputs = {
            b'IMPORT': b'installed bytecount 0.1', b'WCIMPORT': b'installed wc 0.8.14',
            b'VERIFY': b'verified bytecount 0.1', b'WCVERIFY': b'verified wc 0.8.14',
            b'SOURCES': b'2', b'LINES': b'2', b'EMPTY': b'0', b'RUN': b'6',
        }
        outputs[b'LIST'] = b'bytecount 0.1\nwc 0.8.14'
        if identities:
            outputs.update(identities)
            outputs[b'PREVERIFY'] = identities[b'VERIFY']
        if inputs != development.FIRST and b'PREVERIFY' not in b''.join(inputs):
            outputs[b'LIST'] += b'\ntoybox-dev 0.8.14'
        raw, stages, times = bytearray(), [], []
        for i, command in enumerate(inputs):
            times.append(i * i + 1)
            start = len(raw)
            raw.extend(serial.PROMPT)
            stages.append(dict(prompt_offset=start, uart_offset=len(raw),
                               input_bytes=len(command), accepted_bytes=len(command)))
            raw.extend(command + b'\n')
            if paired and command in development.paired_counts.CASES:
                label = command.split(b'"')[-2].split()[0]
                raw.extend(self.paired_output(command, label, raw.count(b'NATIVE terminal '), leak))
                continue
            for label, value in outputs.items():
                if command.endswith(b'print "' + label + b' $?"\r'):
                    raw.extend(value + b'\r\n')
                    if label in (b'SOURCES', b'LINES', b'EMPTY', b'RUN'):
                        raw.extend(b'NATIVE terminal slot=2\nNATIVE CLEANUP v=1\n')
                    raw.extend(label + b' 0\r\n')
        return raw, inputs, stages, times, times[-1] + 0.75

    def test_package_windows(self):
        for inputs in (development.FIRST, development.INSTALL, development.COLD):
            with self.subTest(first=inputs[0]):
                timing = development.package_timing(*self.session(inputs))
                expected = {'LIST', 'VERIFY', 'WCVERIFY', 'LINES', 'EMPTY', 'SOURCES'}
                if inputs == development.FIRST:
                    expected.update(('IMPORT', 'WCIMPORT'))
                self.assertEqual(set(timing), expected | {'exit_to_stop'})
                for label in expected:
                    index, = [i for i, cmd in enumerate(inputs)
                              if cmd.endswith(b'print "' + label.encode() + b' $?"\r')]
                    self.assertEqual(timing[label], 2 * index + 1)
                self.assertEqual(timing['exit_to_stop'], 0.75)

    def test_identity_selection_before_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args = SimpleNamespace(session=root / 'session', installed_identity=['0' * 64] * 4)
            for mode, configured, role in (('manual', None, 'development'), ('first', 0, 'development'),
                                           ('cold', None, 'development-make'), ('failure', None, 'development')):
                args.check = mode
                with self.assertRaisesRegex(ValueError, 'unconfigured base'):
                    development.run_selected(args, root, {}, configured, role)
            self.assertFalse(args.session.exists())

    def test_identity_export_chain(self):
        for paired in (False, True):
            with self.subTest(paired=paired):
                self.export_chain(paired)

    def export_chain(self, paired):
        identities = {b'VERIFY': b'verified bytecount 0.1 bytes=11 sha256=' + b'a' * 64,
                      b'WCVERIFY': b'verified wc 0.8.14 bytes=12 sha256=' + b'b' * 64}

        def simulate(argv, *, inputs, prompt_times, **options):
            raw, _, stages, times, elapsed = self.session(inputs, identities, paired=paired and inputs != development.INSTALL)
            prompt_times.extend(times)
            self.assertEqual(options['record_stop'], paired)
            return raw, dict(input_stages=stages, elapsed_seconds=elapsed,
                             terminal='halt', stop_started_seconds=elapsed - 0.5)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fake = root / 'file'
            fake.write_bytes(b'fixture')
            args = SimpleNamespace(session=root / 'session', installed_identity=['1' * 64] * 4,
                                   fixture=fake, check='first', qemu=fake, paired_counts=paired)
            boot = development.boot
            version = boot.read_json(development.ROOT / 'boot/dependencies.json')['qemu']
            def prepare(session, archive):
                (session / 'native-namespace.raw').write_bytes(b'disk')
                return dict(sha256='before')
            with (patch.object(development, 'identity_lines', return_value=identities),
                  patch.object(boot, 'checked', return_value=fake),
                  patch.object(boot, 'prepare_native_fixture', side_effect=prepare),
                  patch.object(boot, 'written_native_media_snapshot', return_value=dict(sha256='after')),
                  patch.object(development.subprocess, 'check_output',
                               return_value=('QEMU emulator version ' + version).encode()),
                  patch.object(development, 'capture', side_effect=simulate) as capture,
                  patch.object(development, 'check') as check):
                for mode in ('first', 'install', 'cold'):
                    args.check = mode
                    result = development.run_selected(args, root, dict(iso_sha256='1' * 64), None, 'development')
                    self.assertEqual(result['installed_identity'], args.installed_identity)
                    self.assertEqual('paired_timing' in result, paired)
                    if paired:
                        self.assertEqual(result['paired_timing']['cleanup_seconds'], 0.5)
                    self.assertEqual(result.get('paired_counts', False), paired)
                    self.assertEqual('BLF' in result['package_prompt_seconds'], paired and mode != 'install')
                    self.assertEqual('PREVERIFY' in result['package_prompt_seconds'], mode == 'first')
                    self.assertEqual(check.call_args.kwargs['identities'], identities)
                    args.fixture = None
                    if mode == 'first':
                        args.check = 'install'
                        with patch.object(args, 'paired_counts', not paired), self.assertRaisesRegex(
                                ValueError, 'paired counts selection changed'):
                            development.run_selected(args, root, dict(iso_sha256='1' * 64), None, 'development')
                        for changed in (None, ['2' * 64] * 4):
                            with patch.object(args, 'installed_identity', changed), self.assertRaisesRegex(
                                    ValueError, 'identity selection changed|require installed identities'):
                                development.run_selected(args, root, dict(iso_sha256='1' * 64), None, 'development')
                self.assertEqual(capture.call_count, 3)
                if paired:
                    def timeout(argv, *, inputs, prompt_times, **options):
                        prompt_times.append(2)
                        partial = dict(accepted_bytes=1, input_bytes=len(inputs[0]))
                        return b'partial', dict(status='failed', terminal=None, input_stages=[partial],
                                                elapsed_seconds=10, stop_started_seconds=9)
                    capture.side_effect = timeout
                    args.session, args.fixture, args.check = root / 'timeout', fake, 'first'
                    with self.assertRaisesRegex(ValueError, 'incomplete paired timing'):
                        development.run_selected(args, root, dict(iso_sha256='1' * 64), None, 'development')
                    record = boot.read_json(args.session / 'boot-1/result.json')
                    self.assertEqual(record['paired_timing']['command_seconds'], [7])
                    self.assertEqual(record['paired_timing']['last_boundary'], 'interrupted')
                    self.assertEqual(record['transport']['status'], 'failed')
                    self.assertFalse((args.session / 'export.json').exists())

    def test_identity_windows(self):
        identities = {b'VERIFY': b'verified bytecount 0.1 bytes=11 sha256=' + b'a' * 64,
                      b'WCVERIFY': b'verified wc 0.8.14 bytes=12 sha256=' + b'b' * 64}
        first = development.IDENTITY_FIRST
        pre = first.index(b'pkg verify; print "PREVERIFY $?"\r')
        self.assertEqual(first[pre - 1], b'pkg import; print "IMPORT $?"\r')
        self.assertEqual(first[:pre] + first[pre + 1:], development.FIRST)
        for inputs in (first, development.INSTALL, development.COLD):
            raw, *args = self.session(inputs, identities)
            timing = development.package_timing(raw, *args, identities=identities)
            self.assertEqual('PREVERIFY' in timing, inputs == first)
            with self.assertRaises(ValueError):
                development.package_timing(raw, *args)
            for bad in (raw.replace(b'bytes=11', b'bytes=12', 1),
                        raw.replace(b'b' * 64, b'a' * 64), raw.replace(b'VERIFY 0', b'VERIFY 1', 1),
                        raw + b'\nWCVERIFY 1\n', raw + b'\nPREVERIFY 0\n', raw + b'\n' + identities[b'VERIFY'] + b'\n'):
                with self.assertRaises(ValueError):
                    development.package_timing(bad, *args, identities=identities)
        with self.assertRaises(ValueError):
            development.package_timing(*self.session(development.FIRST), identities=identities)

    def test_partial_transport_timing(self):
        inputs = development.INSTALL
        _, _, stages, times, elapsed = self.session(inputs)
        measure = development.paired_counts.intervals
        transport = dict(terminal='halt', input_stages=stages, stop_started_seconds=elapsed - 0.5,
                         elapsed_seconds=elapsed)
        summary = measure(inputs, times, transport)
        self.assertEqual(summary['startup_seconds'], 1)
        self.assertEqual(summary['cleanup_seconds'], 0.5)
        self.assertEqual(summary['command_seconds'], [2 * i + 1 for i in range(len(inputs) - 1)] + [0.25])
        self.assertEqual(summary['last_boundary'], 'halt')
        self.assertEqual(sum(summary['command_seconds']) + 1.5, elapsed)
        partial = dict(transport, terminal=None, input_stages=stages[:3], stop_started_seconds=9,
                       elapsed_seconds=11)
        partial['input_stages'][-1] = dict(stages[2], accepted_bytes=1)
        self.assertEqual(measure(inputs, times[:3], partial),
                         dict(startup_seconds=1, command_seconds=[1, 3, 4], cleanup_seconds=2,
                              last_boundary='interrupted'))
        self.assertEqual(measure(inputs, [], dict(partial, input_stages=[])),
                         dict(startup_seconds=9, command_seconds=[], cleanup_seconds=2,
                              last_boundary='interrupted'))
        for stamps, changes in ((times[:2], {}), ([1, 4, 3], {}), ([1, 2, float('nan')], {}),
                                (times[:3], dict(stop_started_seconds=4)),
                                (times[:3], dict(elapsed_seconds=8)),
                                (times[:3], dict(terminal='halt'))):
            with self.assertRaises(ValueError):
                measure(inputs, stamps, partial | changes)
        for accepted in (-1, len(inputs[2]) + 1):
            with self.assertRaises(ValueError):
                measure(inputs, times[:3], dict(partial, input_stages=[*stages[:2],
                        dict(stages[2], accepted_bytes=accepted)]))

    def test_paired_windows(self):
        identities = {b'VERIFY': b'verified bytecount 0.1 bytes=11 sha256=' + b'a' * 64,
                      b'WCVERIFY': b'verified wc 0.8.14 bytes=12 sha256=' + b'b' * 64}
        for first in (True, False):
            inputs = development.PAIRED_FIRST if first else development.PAIRED_COLD
            self.assertLess(sum(map(len, inputs)), 1900)
            self.assertLessEqual(max(map(len, inputs)), 71)
            self.assertEqual(inputs[-1], b'exit 0\r')
            self.assertEqual(b'pkg import' in b''.join(inputs), first)
            self.assertEqual(b'> lf' in b''.join(inputs), first)
            self.assertEqual(b'> tail' in b''.join(inputs), first)
            raw, *args = self.session(inputs, identities, paired=True)
            measure = development.package_timing
            times = measure(raw, *args, identities=identities, paired=True)
            for label in ('LINES', 'EMPTY', 'BEMPTY', 'BLINES', 'BTAIL', 'WTAIL', 'BLF', 'WLF',
                          'NOFLAG', 'WORDS', 'OPERANDWC', 'HOMEWC', 'DOTWC'):
                self.assertGreater(times[label], 0)
            with self.assertRaises(ValueError):
                measure(raw, *args, identities=identities)
            for old, new in ((b'4096\nNATIVE', b'4095\nNATIVE'), (b'BTAIL 0', b'BTAIL 1'),
                             (b'WORDS 127', b'WORDS 126'), (b'phase=7', b'phase=6'),
                             (b'NOFLAG 127', b'NOFLAG 000'), (b'zsh: ', b'bad: '),
                             (b'BLINES 0', b'BEMPTY 0')):
                self.assertIn(old, raw)
                with self.subTest(old=old), self.assertRaises(ValueError):
                    measure(raw.replace(old, new, 1), *args, identities=identities, paired=True)
            with self.assertRaises(ValueError):
                measure(*self.session(inputs, identities, paired=True, leak=True),
                        identities=identities, paired=True)

    def paired_output(self, command, label, prior, leak):
        counts = {b'LINES': 2, b'EMPTY': 0, b'BEMPTY': 0, b'BLINES': 12, b'BTAIL': 4,
                  b'WTAIL': 0, b'BLF': 4096, b'WLF': 4096}
        if label in (b'TAILFILE', b'LFFILE'):
            return label + b' 0\n'
        slot = 2 + prior % 8
        who = f'slot={slot} generation={1 + prior // 8}'
        lines = []
        status = 0 if label in counts else 127
        if not status or leak:
            lines.append(f'NATIVE MEMORY admitted {who} used=22 remaining=618')
        if status:
            lines.append('zsh: argument list too long: ' + command.split()[0].decode())
        else:
            lines.append(str(counts[label]))
        lines.append(f'NATIVE terminal {who} kind=1 detail={status}')
        for phase in range(1, 8):
            lines.append(f'NATIVE CLEANUP v=1 {who} phase={phase} selected={slot if phase == 1 else 10} '
                         f'pages=640 reclaimed={prior + (phase == 7)}')
        lines.append(f'{label.decode()} {status}')
        return ('\n'.join(lines) + '\n').encode()

    def test_bad_package_windows(self):
        raw, inputs, stages, times, end = self.session(development.FIRST)
        measure = development.package_timing
        for bad in (times[:-1], [1, 0, *times[2:]], [float('nan'), *times[1:]]):
            with self.assertRaises(ValueError):
                measure(raw, inputs, stages, bad, end)
        for stop in (times[-1] - 1, float('inf')):
            with self.assertRaises(ValueError):
                measure(raw, inputs, stages, times, stop)
        for old, new in ((b'WCIMPORT 0', b'WCIMPORT 1'), (b'verified wc', b'verified xx'),
                         (b'LIST 0', b'LIST 1'),
                         (b'LINES 0', b'EMPTY 0'), (b'0\r\nNATIVE terminal', b'9\r\nNATIVE terminal')):
            with self.subTest(marker=old), self.assertRaises(ValueError):
                measure(raw.replace(old, new), inputs, stages, times, end)
        moved = raw.replace(b'WCVERIFY 0', b'          ')
        with self.assertRaises(ValueError):
            measure(moved + b'\nWCVERIFY 0\n', inputs, stages, times, end)
        for change in (dict(accepted_bytes=0), dict(uart_offset=len(raw)), dict(prompt_offset=1)):
            with self.assertRaises(ValueError):
                measure(raw, inputs, [dict(stages[0], **change), *stages[1:]], times, end)


if __name__ == '__main__':
    unittest.main()
