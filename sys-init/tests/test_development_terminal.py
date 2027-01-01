# SPDX-License-Identifier: BSD-2-Clause
"""Framed serial lifetime and development terminal qualification boundaries."""
import importlib
import io
import errno
import json
import signal
from pathlib import Path
from contextlib import contextmanager, nullcontext
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
serial = importlib.import_module('persistent_zsh_serial')
development = importlib.import_module('run-development')
image = importlib.import_module('build-persistent-zsh')


def uart(hangup=False):
    def admit(slot):
        return f'NATIVE MEMORY admitted slot={slot} generation=1 used=1 remaining=1\n'.encode()
    def retire(slot, number, kind=1, detail=0):
        return (f'NATIVE terminal slot={slot} generation=1 kind={kind} detail={detail}\n'
                f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase=7 selected=6 pages=8192 reclaimed={number}\n').encode()
    start = b'AETHER TTY SESSION v=1\n' + admit(0) + admit(1) + serial.PROMPT
    if hangup:
        return (start + retire(1, 1, 3, 143) + retire(0, 2)
                + b'AETHER TTY HANGUP v=1 mode_cleanup=0 export=confirmed\n'
                + b'NATIVE init halted ticks=30 idle=2 reclaimed=2\nAETHER NATIVE BLOCK PASS\n')
    return (start + b'\nIMPORT 0\n' + admit(2) + serial.TTY_FOREGROUND + b'4\n'
            + retire(2, 1) + b'TTYCOUNT 0\n' + serial.PROMPT + admit(3) + serial.TTY_FOREGROUND
            + retire(3, 2, 4, 2) + b'AETHER TTY SIGINT v=1\n' + b'TTYINT 130\n' + serial.PROMPT
            + b'\nTTYERR\nTTYAFTER\n' + retire(1, 3) + retire(0, 4)
            + b'AETHER DEVELOPMENT OWNER v=1 requests=30 descendants=2 root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
            + b'NATIVE init halted ticks=30 idle=2 reclaimed=4\nAETHER NATIVE BLOCK PASS\n')


def failure_uart():
    cleanup = b''.join(
        (f'NATIVE CLEANUP v=1 slot=0 generation=1 phase={phase} '
         f'selected={0 if phase == 1 else 10} pages=8192 reclaimed={int(phase == 7)}\n').encode()
        for phase in range(1, 8))
    return (b'NATIVE MEMORY admitted slot=0 generation=1 used=1339 remaining=6853\n'
            b'NATIVE terminal slot=0 generation=1 kind=1 detail=5\n' + cleanup
            + b'AETHER HASH FAIL v=1 c=-5 p=ready t=62 n=0 b=3999614\n'
            b'AETHER PANIC: native supervisor terminated\n')


def failure_host():
    return dict(status='complete', terminal='startup-failure', host_stop_confirmed=True,
                group_absent=True, capture_complete=True, stdout_eof=True, stderr_eof=True,
                input_bytes=0)


class DevelopmentTerminal(unittest.TestCase):
    def transfer(self, manual=True, framed=True):
        child = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: 10),
                                stderr=SimpleNamespace(fileno=lambda: 11),
                                stdin=SimpleNamespace(fileno=lambda: 12))
        return serial.Transfer(child, dict(input_bytes=0, input_stages=[dict(accepted_bytes=0)]),
                               manual, framed=framed)

    def test_literal_reserved_bytes_and_eof_have_distinct_wire_meanings(self):
        transfer = self.transfer()
        with patch.object(serial.os, 'read', return_value=b'\x00\xff\xffx'):
            transfer.read(0)
        self.assertEqual(transfer.pending, b'\x00\xff\xff\xff\xffx')
        with patch.object(serial.os, 'read', return_value=b''):
            transfer.read(0)
        self.assertEqual(transfer.pending, b'\x00\xff\xff\xff\xffx\xff\x00')
        transfer.hangup()
        self.assertEqual(transfer.pending.count(b'\xff\x00'), 1)
        self.assertTrue(transfer.input_ended)
        with patch.object(serial.os, 'write', return_value=1):
            transfer.write(12)
        self.assertFalse(transfer.record['hangup_sent'])
        with patch.object(serial.os, 'write', return_value=len(transfer.pending)):
            transfer.write(12)
        self.assertTrue(transfer.record['hangup_sent'])
        legacy = self.transfer(framed=False)
        with patch.object(serial.os, 'read', return_value=b''), self.assertRaises(OSError):
            legacy.read(0)

    def test_hangup_does_not_wait_for_another_operator_read(self):
        transfer = self.transfer()
        transfer.hangup()
        with patch.object(serial.select, 'select', return_value=([], [], [])) as select:
            transfer.pump(serial.time.monotonic() + 1, operator_input=True)
        self.assertNotIn(0, select.call_args.args[0])
        self.assertIn(12, select.call_args.args[1])

    def test_rescue_controls_require_exact_unframed_script_and_wait_output(self):
        inputs = serial.RESCUE_LIFECYCLE
        prompt = serial.RESCUE_PROMPT
        for marker, framed, script in [(serial.PROMPT, False, inputs), (prompt, True, inputs),
                                       (prompt, False, inputs[:-1]), (prompt, False, (b'\x04',))]:
            with self.assertRaises(ValueError):
                serial.capture([], file_limit=1, inputs=script, framed=framed, ready_marker=marker)
        transfer = self.transfer(manual=False, framed=False)
        chunks = iter([prompt, prompt, inputs[1] + b'\nWA', b'IT\r\n', prompt, prompt,
                       b'\nNATIVE init halted ticks=30 idle=2 reclaimed=2\nAETHER NATIVE BLOCK PASS\n'])
        sent = []
        def pump(*_, **__):
            if transfer.pending:
                if transfer.pending == b'\x03':
                    self.assertTrue(transfer.uart.endswith(b'\r\nWAIT\r\n'))
                sent.append(transfer.pending)
                transfer.pending = b''
            transfer.uart.extend(next(chunks))
        transfer.pump = pump
        now = serial.time.monotonic()
        with patch.object(serial, 'exited', return_value=False):
            self.assertEqual(serial.run_session(transfer, now, now + 30, False, False, inputs, [],
                                                ready_marker=prompt), 'halt')
        self.assertEqual(sent, list(inputs))

    def test_set_records_wait_for_each_exec(self):
        self.check_set_records(serial.RESCUE_SET, 16)
        self.check_set_records(serial.RESCUE_COMPLETE, 32)

    def check_set_records(self, inputs, reclaims):
        prompt = serial.RESCUE_PROMPT
        for script, framed in [(inputs, True), (inputs[1:], False)]:
            with self.assertRaises(ValueError):
                serial.capture([], file_limit=1, inputs=script, framed=framed, ready_marker=prompt)
        t = self.transfer(manual=False, framed=False)
        chunks = [prompt]
        for item in inputs[1:]:
            if item.endswith(b'\x04'):
                chunks.extend([b'AETHER RESCUE EX', b'EC v=1\n'])
            else:
                chunks.append(prompt)
        chunks.append(b'\nNATIVE init halted ticks=30 idle=2 reclaimed=%d\nAETHER NATIVE BLOCK PASS\n' % reclaims)
        sent = []
        def pump(*_, **__):
            if t.pending:
                marker = serial.TR_EXEC if t.pending.endswith(b'\x04') else prompt
                self.assertTrue(t.uart.endswith(marker))
                sent.append(t.pending)
                t.pending = b''
            t.uart.extend(chunks.pop(0))
        t.pump = pump
        now = serial.time.monotonic()
        with patch.object(serial, 'exited', return_value=False):
            self.assertEqual(serial.run_session(t, now, now + 30, False, False, inputs, [],
                                                ready_marker=prompt), 'halt')
        self.assertEqual(sent, list(inputs))

    def test_tr_input_waits_for_exec_and_eof_waits_for_echo(self):
        inputs = serial.RESCUE_TR
        prompt = serial.RESCUE_PROMPT
        for script, framed in [(inputs, True), (inputs[1:], False), ((b'\x04',), False)]:
            with self.assertRaises(ValueError):
                serial.capture([], file_limit=1, inputs=script, framed=framed, ready_marker=prompt)
        t = self.transfer(manual=False, framed=False)
        chunks = iter([prompt, prompt, b'AETHER RESCUE EX', b'EC v=1\n',
                       b'A b\tC\r\n 7 z\r', b'\n', b'AbC7zNATIVE terminal slot=2\n' + prompt,
                       b'\nNATIVE init halted ticks=30 idle=2 reclaimed=2\nAETHER NATIVE BLOCK PASS\n'])
        sent = []
        def pump(*_, **__):
            if t.pending:
                if t.pending == inputs[2]:
                    self.assertTrue(t.uart.endswith(b'AETHER RESCUE EXEC v=1\n'))
                if t.pending == b'\x04':
                    self.assertTrue(t.uart.endswith(b'A b\tC\r\n 7 z\r\n'))
                sent.append(t.pending)
                t.pending = b''
            t.uart.extend(next(chunks))
        t.pump = pump
        now = serial.time.monotonic()
        with patch.object(serial, 'exited', return_value=False):
            self.assertEqual(serial.run_session(t, now, now + 30, False, False, inputs, [],
                                                ready_marker=prompt), 'halt')
        self.assertEqual(sent, list(inputs))

    def test_staged_input_waits_for_the_foreground_marker(self):
        transfer = self.transfer(manual=False)
        chunks = iter([
            serial.PROMPT,
            b'\nIMPORT 0\n' + serial.PROMPT,
            serial.TTY_FOREGROUND,
            b'4\nTTYCOUNT 0\n' + serial.PROMPT,
            serial.TTY_FOREGROUND,
            b'TTYINT 130\n' + serial.PROMPT,
            b'\nNATIVE init halted ticks=30 idle=2 reclaimed=4\nAETHER NATIVE BLOCK PASS\n',
        ])
        accepted = []
        def pump(*_, **__):
            if transfer.pending:
                accepted.append(transfer.pending)
                transfer.pending = b''
            transfer.uart.extend(next(chunks))
        transfer.pump = pump
        with patch.object(serial, 'exited', return_value=False):
            result = serial.run_session(transfer, serial.time.monotonic(), serial.time.monotonic() + 10,
                                        False, False, serial.TERMINAL_INPUTS, [], terminal_check='terminal')
        self.assertEqual(result, 'halt')
        self.assertEqual(accepted, list(serial.TERMINAL_INPUTS))

    def test_sighup_queues_one_guest_hangup_and_waits_for_halt(self):
        transfer = self.transfer(manual=True)
        accepted = []
        def pump(*_, **__):
            accepted.append(transfer.pending)
            transfer.pending = b''
            transfer.uart.extend(b'NATIVE init halted ticks=30 idle=2 reclaimed=2\nAETHER NATIVE BLOCK PASS\n')
        transfer.pump = pump
        signal_queue = [signal.SIGHUP]
        with patch.object(serial, 'exited', return_value=False):
            result = serial.run_session(transfer, serial.time.monotonic(), serial.time.monotonic() + 10,
                                        True, False, (), signal_queue)
        self.assertEqual((result, accepted, signal_queue), ('halt', [serial.TTY_HANGUP], []))
        transfer = self.transfer(framed=False)
        with self.assertRaisesRegex(RuntimeError, 'host signal'):
            serial.run_session(transfer, 0, 10, True, False, (), [signal.SIGHUP])

    def test_lost_display_keeps_guest_capture_and_hangup_running(self):
        transfer = self.transfer()
        transfer.uart.extend(b'guest output')
        with patch.object(serial.os, 'write', side_effect=OSError(errno.EIO, 'PTY closed')):
            transfer.write(1)
        self.assertTrue(transfer.display_disabled)
        self.assertEqual(transfer.pending, serial.TTY_HANGUP)
        with patch.object(serial.os, 'write') as write:
            transfer.write(1)
            write.assert_not_called()
        with patch.object(serial.select, 'select', return_value=([], [], [])) as select:
            transfer.pump(serial.time.monotonic() + 1, operator_input=True)
        self.assertNotIn(0, select.call_args.args[0])
        self.assertNotIn(1, select.call_args.args[1])
        self.assertIn(10, select.call_args.args[0])
        with patch.object(serial.os, 'read', return_value=b'cleanup observed'):
            transfer.read(10)
        self.assertTrue(transfer.uart.endswith(b'cleanup observed'))
        legacy = self.transfer(framed=False)
        with patch.object(serial.os, 'write', side_effect=OSError(errno.EIO, 'PTY closed')), self.assertRaises(OSError):
            legacy.write(1)

    def test_pty_input_eio_and_sighup_disable_display(self):
        transfer = self.transfer()
        with patch.object(serial.os, 'read', side_effect=OSError(errno.EIO, 'PTY closed')):
            transfer.read(0)
        self.assertTrue(transfer.input_ended and transfer.display_disabled)
        self.assertEqual(transfer.pending, serial.TTY_HANGUP)
        with patch.object(serial.os, 'read', side_effect=OSError(errno.EBADF, 'bad descriptor')), self.assertRaises(OSError):
            self.transfer().read(0)

    def test_terminal_restore_attempts_all_steps_and_reports_failure(self):
        with patch.object(serial.os, 'isatty', return_value=True), \
                patch.object(serial.os, 'ttyname', return_value='/dev/tty'), \
                patch.object(serial.os, 'tcgetpgrp', return_value=1), \
                patch.object(serial.os, 'getpgrp', return_value=1), \
                patch.object(serial.os, 'get_blocking', return_value=True), \
                patch.object(serial.os, 'set_blocking'), \
                patch.object(serial.tty, 'setraw'), \
                patch.object(serial.termios, 'tcgetattr', return_value=[]), \
                patch.object(serial.termios, 'tcsetattr', side_effect=serial.termios.error(errno.EIO, 'closed')), \
                patch.object(serial.termios, 'tcflush') as flush:
            with self.assertRaisesRegex(OSError, 'restoration unconfirmed'):
                with serial.terminal(True) as state:
                    self.assertFalse(state['restored'])
            self.assertFalse(state['restored'])
            self.assertIn('terminal modes', state['errors'][0])
            flush.assert_called_once()

    def test_capture_keeps_guest_result_when_host_restoration_fails(self):
        for fail_restore in (False, True):
            transfer = self.transfer()
            transfer.hangup()
            transfer.pending = b''
            transfer.record['hangup_sent'] = True
            transfer.uart.extend(uart(True))
            child = transfer.child
            child.pid = 123
            child.stdout.close = child.stderr.close = lambda: None
            @contextmanager
            def host_terminal(_manual):
                state = {'restored': False}
                yield state
                state['restored'] = not fail_restore
                if fail_restore:
                    raise serial.termios.error(errno.EIO, 'host terminal lost')
            def stop(_child, _transfer, record, _owned, _deadline):
                record.update(host_stop_confirmed=True, group_absent=True, stdout_eof=True,
                              stderr_eof=True, stop_signal_sent=True, hangup_sent=True,
                              display_abandoned=True)
            with patch.object(serial, 'terminal', host_terminal), \
                    patch.object(serial, 'interrupts', return_value=nullcontext([])), \
                    patch.object(serial.subprocess, 'Popen', return_value=child), \
                    patch.object(serial, 'Transfer', return_value=transfer), \
                    patch.object(serial.os, 'getpgid', return_value=123), \
                    patch.object(serial.os, 'getsid', return_value=123), \
                    patch.object(serial.os, 'getpgrp', return_value=1), \
                    patch.object(serial.os, 'set_blocking'), \
                    patch.object(serial, 'run_session', return_value='halt'), \
                    patch.object(serial, 'stop', side_effect=stop):
                raw, record = serial.capture([], file_limit=1, manual=True, framed=True)
            self.assertEqual(raw, uart(True))
            self.assertTrue(record['host_stop_confirmed'] and record['capture_complete'])
            self.assertFalse(record['display_complete'])
            self.assertEqual(record['status'], 'failed' if fail_restore else 'complete')
            self.assertEqual(record['host_terminal']['restored'], not fail_restore)
            self.assertEqual('terminal_error' in record, fail_restore)

    def test_terminal_publishes_one_exclusive_result_after_verification(self):
        for mode, hangup in [('terminal', False), ('hangup', True), ('manual', True), ('manual', False)]:
            with self.subTest(mode=mode, hangup=hangup), tempfile.TemporaryDirectory() as directory:
                stage = Path(directory).resolve(strict=True)
                disk = stage / 'media'
                disk.touch()
                result = dict(transport=dict(status='complete', host_stop_confirmed=True, terminal='halt',
                                             group_absent=True, capture_complete=True, hangup_sent=hangup))
                identity = development.boot.identity(disk)
                with patch.object(development.boot, 'written_native_media_snapshot', return_value={'sha256': 'actual'}):
                    development.record_terminal(stage, uart(hangup), mode, result, disk, identity)
                    receipt = stage / 'result.json'
                    self.assertEqual(json.loads(receipt.read_bytes()), result)
                    self.assertEqual((result['status'], result['after']), ('passed', 'actual'))
                    with self.assertRaises(FileExistsError):
                        development.record_terminal(stage, uart(hangup), mode, result, disk, identity)
                self.assertFalse((stage / 'export.json').exists())

    def test_failed_terminal_capture_keeps_error_without_touching_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            with self.assertRaisesRegex(ValueError, 'cleanup incomplete'):
                development.record_terminal(stage, b'', 'terminal', {'transport': {'status': 'failed'}},
                                            stage / 'absent', None)
            failed = json.loads((stage / 'result.json').read_bytes())
            self.assertEqual(failed['status'], 'failed')
            self.assertIn('cleanup incomplete', failed['error'])
            self.assertNotIn('after', failed)

    def test_check_selection_rejects_existing_images_and_resume(self):
        args = SimpleNamespace(with_terminal=True, with_make=False, fixture=Path('fresh'))
        self.assertEqual(development.selection(args, 'terminal'), 'development-terminal')
        for key, value in [('fixture', None), ('with_make', True), ('package_disk', Path('disk'))]:
            with patch.object(args, key, value, create=True), self.assertRaises(ValueError):
                development.selection(args, 'terminal')
        args.with_terminal = False
        with self.assertRaises(ValueError):
            development.selection(args, 'hangup')

    def test_combined_selection_supports_cold_workflows_and_blank_refusal(self):
        args = SimpleNamespace(with_terminal=True, with_cc=True, with_make=False, fixture=None)
        for mode in ('terminal', 'pipeline', 'hangup', 'manual', 'failure',
                     *(m for m in development.CC_INPUTS
                       if m not in (*development.ZPIPE_STAGES, *development.PUFF_STAGES, *development.WRITER_STAGES))):
            with self.subTest(mode=mode):
                self.assertEqual(development.selection(args, mode), 'development-cc-terminal')
        for mode in ('first', 'engine-loss', 'engine-restart', 'truncate', 'recipe-seed',
                     *development.ZPIPE_STAGES, *development.PUFF_STAGES, *development.WRITER_STAGES):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                development.selection(args, mode)
        with patch.object(args, 'fixture', Path('fixture')), self.assertRaises(ValueError):
            development.selection(args, 'failure')
        for key, value in [('with_make', True), ('with_package_disk', True),
                           ('with_make_choices', True), ('package_disk', Path('disk')),
                           ('make_choice', 'lean'), ('zlib_archive', Path('source'))]:
            with patch.object(args, key, value, create=True), self.assertRaises(ValueError):
                development.selection(args, 'manual')
            with patch.object(args, key, value, create=True), self.assertRaises(ValueError):
                development.selection(args, 'failure')
        args.with_terminal = args.with_cc = False
        self.assertEqual(development.selection(args, 'failure'), 'development')
        args.with_terminal = True
        with self.assertRaises(ValueError):
            development.selection(args, 'failure')

    def test_combined_blank_storage_requires_ordered_engine_reclaim(self):
        raw, host = failure_uart(), failure_host()
        observed = development.check(raw, 'failure', host, role='development-cc-terminal')
        self.assertEqual(observed, dict(engine_exit=5, engine_reclaimed=True,
                                       shell_admitted=False, export='unverified', clean_halt=False))
        malformed = [raw + serial.PROMPT, raw + b'AETHER TTY SESSION v=1\n',
                     raw + b'NATIVE MEMORY admitted slot=1 generation=1 used=1 remaining=639\n',
                     raw.replace(b'kind=1 detail=5', b'kind=1 detail=0'),
                     raw.replace(b'used=1339 remaining=6853', b'used=1339 remaining=6852'),
                     raw.replace(b'p=ready', b'p=root'),
                     raw.replace(b'selected=0', b'selected=10'),
                     raw.replace(b'pages=8192', b'pages=8191'),
                     raw.replace(b'reclaimed=1', b'reclaimed=0'),
                     raw.replace(b'n=0', b'n=1'),
                     raw.replace(b'AETHER HASH FAIL', b'OTHER FAIL'),
                     raw + b'AETHER HASH FAIL v=1 c=-5 p=ready t=62 n=0 b=3999614\n',
                     raw.replace(b'AETHER PANIC: native supervisor terminated\n', b'')]
        lines = raw.splitlines(keepends=True)
        lines[2], lines[3] = lines[3], lines[2]
        malformed.append(b''.join(lines))
        for line in raw.splitlines(keepends=True):
            if line.startswith(b'NATIVE CLEANUP '):
                malformed.extend([raw.replace(line, b''), raw.replace(line, line * 2),
                                  raw.replace(line, line.replace(b'generation=1', b'generation=2'))])
        for changed in malformed:
            with self.subTest(raw=changed), self.assertRaises(ValueError):
                development.check(changed, 'failure', host, role='development-cc-terminal')
        for key, value in [('terminal', 'halt'), ('input_bytes', 1), ('hangup_sent', True),
                           ('stdout_eof', False), ('stderr_eof', False), ('group_absent', False),
                           ('host_stop_confirmed', False), ('capture_complete', False)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                development.check(raw, 'failure', host | {key: value}, role='development-cc-terminal')

    def test_combined_blank_storage_run_never_publishes_an_export(self):
        for changed in (False, True):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                selected = root / 'image'
                selected.mkdir()
                (selected / 'envelope.bin').write_bytes(b'AENFS018')
                report = dict(role='development-cc-terminal', status='prepared',
                              iso_sha256='a'*64, envelope_sha256='b'*64)
                (selected / 'image.json').write_text(json.dumps(report))
                qemu, template = root / 'qemu', root / 'vars.fd'
                qemu.write_bytes(b'tool')
                template.write_bytes(b'firmware')
                args = SimpleNamespace(image=selected, session=root / 'session', check='failure',
                                       fixture=None, qemu=qemu, with_cc=True, with_terminal=True,
                                       with_make=False)
                version = development.boot.read_json(development.ROOT / 'boot/dependencies.json')['qemu']
                disk = args.session / 'native-namespace.raw'
                def capture(*_, **__):
                    if changed:
                        disk.write_bytes(b'changed')
                    return failure_uart(), failure_host()
                with patch.dict(sys.modules, serial_boot=SimpleNamespace(verify_image=lambda *_: None)), \
                        patch.object(development.boot, 'checked',
                                     side_effect=lambda path, pin: template if path.name == 'vars.fd' else path), \
                        patch.object(development.boot, 'failure_disk',
                                     side_effect=lambda path: path.write_bytes(b'blank')), \
                        patch.object(development.boot, 'command', return_value=['qemu', '-rtc', 'base=utc']), \
                        patch.object(development.subprocess, 'check_output',
                                     return_value=('QEMU emulator version ' + version).encode()), \
                        patch.object(development, 'capture', side_effect=capture) as captured, \
                        patch('sys.stdout', new_callable=io.StringIO) as stdout, \
                        patch('sys.stderr', new_callable=io.StringIO) as stderr:
                    with self.assertRaisesRegex(ValueError, 'changed media') if changed else nullcontext():
                        development.run(args)
                self.assertFalse((args.session / 'export.json').exists())
                self.assertEqual(stdout.getvalue(), '')
                result = json.loads((args.session / 'boot-1/result.json').read_bytes())
                self.assertEqual(result['status'], 'failed' if changed else 'passed')
                self.assertEqual(result['disk_changed'], changed)
                self.assertEqual(result['observed']['export'], 'unverified')
                self.assertEqual(captured.call_args.kwargs['inputs'], ())
                self.assertTrue(captured.call_args.kwargs['failure'])
                self.assertTrue(captured.call_args.kwargs['framed'])
                if changed:
                    self.assertIn('changed media', result['error'])
                    self.assertIn('[WARN]', stderr.getvalue())
                    self.assertNotIn('Cleanup confirmed.', stderr.getvalue())
                else:
                    self.assertEqual(stderr.getvalue(), 'Filesystem startup failed. Zsh withheld. '
                                     'Cleanup confirmed. Export unknown.\n')

    def test_combined_export_requires_full_settlement_and_no_hangup(self):
        host = dict(status='complete', host_stop_confirmed=True, group_absent=True,
                    capture_complete=True, terminal='halt')
        observed = development.check_combined(uart(), 'manual', host)
        self.assertEqual(observed['export'], 'confirmed')
        for old, new in [(b'phase=7', b'phase=6'), (b'mode_cleanup=0', b'mode_cleanup=1'),
                         (b'reclaimed=4\nAETHER', b'reclaimed=3\nAETHER'),
                         (b'descendants=2', b'descendants=1'),
                         (b'AETHER TTY SESSION v=1\n', b''),
                         (b'slot=3 generation=1 kind=4', b'slot=3 generation=2 kind=4')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                development.check_combined(uart().replace(old, new), 'manual', host)
        with self.assertRaisesRegex(ValueError, 'hangup'):
            development.check_combined(uart(), 'manual', host | dict(hangup_sent=True))

    def test_combined_continuity_requires_confirmed_clean_export(self):
        with tempfile.TemporaryDirectory() as directory:
            disk = Path(directory).resolve() / 'disk'
            disk.write_bytes(b'disk')
            prior = dict(role='development-cc-terminal', iso='iso', disk=development.boot.identity(disk),
                         status='passed', after='digest', observed=dict(export='confirmed', clean_halt=True),
                         transport=dict(status='complete', host_stop_confirmed=True, group_absent=True,
                                        capture_complete=True, terminal='halt'))
            stage = disk.parent / 'boot-1'
            stage.mkdir()
            development.boot.write_json(stage / 'result.json', prior)
            with patch.object(development.boot, 'written_native_media_snapshot', return_value='snapshot') as snap:
                self.assertEqual(development.combined_continuity(prior, dict(iso_sha256='iso'), disk), 'snapshot')
                snap.assert_called_once_with(disk, 'digest')
                for key, value in [('role', 'development-cc'), ('status', 'failed'), ('iso', 'other'),
                                   ('disk', [0, 0]), ('observed', dict(export='unknown'))]:
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        changed = prior | {key: value}
                        (stage / 'result.json').write_text(json.dumps(changed))
                        development.combined_continuity(changed, dict(iso_sha256='iso'), disk)
                for key, value in [('host_stop_confirmed', False), ('group_absent', False),
                                   ('capture_complete', False), ('terminal', 'timeout'), ('hangup_sent', True)]:
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        changed = prior | dict(transport=prior['transport'] | {key: value})
                        (stage / 'result.json').write_text(json.dumps(changed))
                        development.combined_continuity(changed, dict(iso_sha256='iso'), disk)
                snap.assert_called_once()

    def test_combined_stale_export_cannot_resume_after_a_new_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            disk = Path(directory).resolve() / 'disk'
            disk.touch()
            old = dict(status='passed')
            first = disk.parent / 'boot-1'
            first.mkdir()
            development.boot.write_json(first / 'result.json', old)
            latest = disk.parent / 'boot-2'
            latest.mkdir()
            with self.assertRaisesRegex(ValueError, 'expected regular file'):
                development.combined_continuity(old, {}, disk)
            development.boot.write_json(latest / 'result.json', dict(status='failed'))
            with self.assertRaisesRegex(ValueError, 'older'):
                development.combined_continuity(old, {}, disk)

    def test_marker_lock_and_owner_must_agree(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            data = {'owner.bin': b'AETHER TTY SESSION v=1\n', 'zsh.elf': b'zsh',
                    'helper.elf': b'zsh', 'filesystem.elf': b'fs', 'boot-data.bin': b'data'}
            for key, value in data.items():
                (root / key).write_bytes(value)
            for mode, expected in [('development-terminal', True), ('development', False)]:
                entry = dict(envelope='a' * 64, members={k: image.digest(v) for k, v in data.items()}, mode=mode)
                lock = json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={'development': entry})).encode()
                (root / 'artifacts.json').write_bytes(lock)
                report = dict(role='development')
                with patch.object(image, 'pack_envelope', return_value=b'envelope'):
                    if expected:
                        image.source_envelope('development', root, lock_sha256=image.digest(lock), report=report)
                        self.assertEqual(report['role'], mode)
                    else:
                        with self.assertRaisesRegex(ValueError, 'terminal Owner'):
                            image.source_envelope('development', root, lock_sha256=image.digest(lock), report=report)

    def test_qualification_requires_cleanup_and_actual_output(self):
        host = dict(status='complete', host_stop_confirmed=True, group_absent=True,
                    capture_complete=True, terminal='halt', hangup_sent=True)
        for mode in ('terminal', 'hangup'):
            raw = uart(mode == 'hangup')
            result = development.check(raw, mode, host)
            self.assertEqual(result['export'], 'confirmed')
            for a, b in [(b'phase=7', b'phase=6'), (b'mode_cleanup=0', b'mode_cleanup=1'),
                         (b'AETHER NATIVE BLOCK PASS', b''), (b'TTYINT 130', b'TTYINT 0'),
                         (b'kind=4 detail=2', b'kind=1 detail=0'),
                         (b'kind=3 detail=143', b'kind=1 detail=0')]:
                if a not in raw:
                    continue
                with self.subTest(mode=mode, mutation=a), self.assertRaises(ValueError):
                    development.check(raw.replace(a, b), mode, host)
            with self.assertRaises(ValueError):
                development.check(raw, mode, dict(host, host_stop_confirmed=False))
        raw = uart().replace(b'\nTTYERR\n', b'\nprint -u2 TTYERR\n')
        with self.assertRaisesRegex(ValueError, 'missing terminal output'):
            development.check(raw, 'terminal', host)


if __name__ == '__main__':
    unittest.main()
