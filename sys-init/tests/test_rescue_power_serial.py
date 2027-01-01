# SPDX-License-Identifier: BSD-2-Clause
"""Host-only controls for the one fixed rescue virtual-write power cut."""
from contextlib import nullcontext
import copy
import importlib
from pathlib import Path
import signal
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
serial = importlib.import_module('persistent_zsh_serial')
TRACE = b'virtio_blk_handle_write vdev 0xABC123 req 0Xdef456 sector 1024 nsectors 8\n'
ARGV = ['qemu', '-nodefaults', *serial.POWER_TRACE_ARGS]


def child():
    return SimpleNamespace(pid=123, stdin=SimpleNamespace(fileno=lambda: 12, close=lambda: None),
        stdout=SimpleNamespace(fileno=lambda: 10, close=lambda: None),
        stderr=SimpleNamespace(fileno=lambda: 11, close=lambda: None))


def emit(transfer, fd, data):
    with patch.object(serial.os, 'read', return_value=data): transfer.read(fd)


def transcript():
    first = serial.RESCUE_PROMPT
    response = b'echo ARMED\r\nARMED\r\n' + serial.POWER_DECORATION
    final_prompt = len(first + response)
    raw = first + response + serial.RESCUE_PROMPT + serial.POWER_ECHO
    offset = final_prompt + len(serial.RESCUE_PROMPT)
    record = dict(status='complete', terminal='power-cut', power_cut=True, power_command=ARGV,
        power_inputs_hex=[x.hex() for x in serial.POWER_INPUTS], power_ready_hex=serial.RESCUE_PROMPT.hex(),
        pid=123, pgid=123, sid=123, power_group_owned=True, power_kill_sent=True,
        power_signal=9, returncode=-9, host_stop_confirmed=True, group_absent=True,
        capture_complete=True, stdout_eof=True, stderr_eof=True, stop_signal_sent=True,
        session_seconds=330, total_seconds=360, elapsed_seconds=1.0, stdout_limit_bytes=65536,
        input_bytes=sum(map(len, serial.POWER_INPUTS)), first_prompt_offset=0, first_prompt_seconds=0.1,
        input_stages=[dict(prompt_offset=0, uart_offset=len(first), stderr_offset=0,
                           input_bytes=len(serial.POWER_INPUTS[0]), accepted_bytes=len(serial.POWER_INPUTS[0])),
                      dict(prompt_offset=final_prompt, uart_offset=offset, stderr_offset=0,
                           input_bytes=len(serial.POWER_INPUTS[1]), accepted_bytes=len(serial.POWER_INPUTS[1]))],
        power_command_uart_offset=offset, power_echo_uart_end=len(raw), power_trace_uart_offset=len(raw),
        power_trace_at_command=0, power_trace_at_echo=0, power_trace_match=[0, len(TRACE)],
        power_trace_hex=TRACE.hex(), stderr_hex=TRACE.hex(), stderr_bytes=len(TRACE), capture_overflow=[])
    return raw, record


class RescuePowerSerial(unittest.TestCase):
    def transfer(self):
        record = dict(pid=123, pgid=123, sid=123, power_group_owned=True,
                      input_bytes=0, input_stages=[], stdout_eof=False, stderr_eof=False)
        transfer = serial.Transfer(child(), record, False)
        transfer.power_cut = True
        return transfer

    def run_transfer(self, trace_order='after', completed=False):
        transfer = self.transfer()
        events = iter(range(4))
        def pump(*_, **__):
            event = next(events)
            if transfer.pending:
                with patch.object(serial.os, 'write', side_effect=lambda _fd, data: len(data)):
                    transfer.write(12)
            if event == 0:
                emit(transfer, 10, serial.RESCUE_PROMPT)
            elif event == 1:
                emit(transfer, 10, b'echo ARMED\r\nARMED\r\n' + serial.POWER_DECORATION + serial.RESCUE_PROMPT)
            elif event == 2:
                if trace_order == 'before': emit(transfer, 11, TRACE)
                emit(transfer, 10, serial.POWER_ECHO + (b'DONE\r\n' if completed else b''))
                if trace_order == 'after': emit(transfer, 11, TRACE)
            else:
                raise TimeoutError('no fresh trace')
        transfer.pump = pump
        now = serial.time.monotonic()
        with patch.object(serial, 'exited', return_value=False):
            terminal = serial.run_session(transfer, now, now + 30, False, False, serial.POWER_INPUTS, [],
                                          ready_marker=serial.RESCUE_PROMPT, power_cut=True)
        return transfer, terminal

    def test_same_pump_echo_then_trace_kills_exact_owned_group(self):
        with patch.object(serial.os, 'killpg') as kill:
            transfer, terminal = self.run_transfer()
        self.assertEqual(terminal, 'power-cut')
        kill.assert_called_once_with(123, signal.SIGKILL)
        record = transfer.record
        self.assertEqual(record['input_bytes'], sum(map(len, serial.POWER_INPUTS)))
        self.assertEqual(record['power_trace_match'], [0, len(TRACE)])
        self.assertEqual(record['power_trace_at_echo'], 0)
        self.assertEqual(record['power_trace_uart_offset'], len(transfer.uart))

    def test_early_trace_no_trace_or_completion_never_triggers_power_kill(self):
        for order, completed in [('before', False), ('none', False), ('after', True)]:
            with self.subTest(order=order, completed=completed), patch.object(serial.os, 'killpg') as kill:
                with self.assertRaises((TimeoutError, ValueError)):
                    self.run_transfer(order, completed)
                kill.assert_not_called()

    def test_partial_early_line_cannot_become_fresh_but_next_complete_write_can(self):
        transfer = self.transfer()
        transfer.record['power_command_uart_offset'] = 0
        transfer.record['power_trace_at_command'] = 0
        with patch.object(serial.os, 'killpg') as kill, patch.object(serial, 'exited', return_value=False):
            emit(transfer, 11, TRACE[:25])
            emit(transfer, 10, serial.POWER_ECHO)
            emit(transfer, 11, TRACE[25:])
            kill.assert_not_called()
            emit(transfer, 11, TRACE)
            kill.assert_called_once_with(123, signal.SIGKILL)
        self.assertEqual(transfer.record['power_trace_match'], [len(TRACE), 2 * len(TRACE)])

    def test_live_dedicated_group_is_required_at_the_cut(self):
        for key, value in [('power_group_owned', False), ('pgid', 456), ('sid', 456), ('pid', 456)]:
            transfer = self.transfer()
            transfer.record.update(power_command_uart_offset=0, power_trace_at_command=0)
            transfer.record[key] = value
            with patch.object(serial.os, 'killpg') as kill, patch.object(serial, 'exited', return_value=False):
                emit(transfer, 10, serial.POWER_ECHO)
                with self.assertRaises(RuntimeError): emit(transfer, 11, TRACE)
                kill.assert_not_called()

    def test_invalid_trace_or_capture_overflow_never_triggers_power_kill(self):
        for trace, overflow in [(TRACE.replace(b'sector 1024', b'sector 18446744073709551616'), False),
                                (TRACE, True)]:
            transfer = self.transfer()
            transfer.record.update(power_command_uart_offset=0, power_trace_at_command=0)
            with patch.object(serial.os, 'killpg') as kill, patch.object(serial, 'exited', return_value=False):
                emit(transfer, 10, serial.POWER_ECHO)
                if overflow: transfer.overflow.add('stderr')
                with self.assertRaises(ValueError): emit(transfer, 11, trace)
                kill.assert_not_called()

    def test_stderr_error_before_fresh_trace_cannot_trigger_intentional_kill(self):
        transfer = self.transfer()
        transfer.record.update(power_command_uart_offset=0, power_trace_at_command=0)
        emit(transfer, 11, b'qemu: unexpected error\n')
        emit(transfer, 10, serial.POWER_ECHO)
        with patch.object(serial.os, 'killpg') as kill, patch.object(serial, 'exited', return_value=False):
            with self.assertRaises(ValueError): emit(transfer, 11, TRACE)
            kill.assert_not_called()

    def test_capture_requires_only_the_exact_opt_in(self):
        accepted = dict(file_limit=100, power_cut=True, inputs=serial.POWER_INPUTS, ready_marker=serial.RESCUE_PROMPT)
        for changes in [dict(power_cut=1), dict(manual=True), dict(failure=True), dict(framed=True),
                        dict(import_timing=True), dict(pass_fds=(1,)), dict(compiler_manual=True),
                        dict(terminal_check='terminal'), dict(recovery_install=True), dict(inputs=serial.POWER_INPUTS[:-1]),
                        dict(inputs=(serial.POWER_INPUTS[0], b'echo different\r')), dict(ready_marker=serial.PROMPT),
                        dict(stdout_limit=128 * 1024)]:
            with self.subTest(changes=changes), patch.object(serial.subprocess, 'Popen') as launch:
                with self.assertRaises(ValueError): serial.capture(ARGV, **(accepted | changes))
                launch.assert_not_called()
        for argv in [ARGV[:-1], ARGV + ['extra'], ['qemu', '-trace', 'other', *serial.POWER_TRACE_ARGS]]:
            with self.assertRaises(ValueError): serial.capture(argv, **accepted)

    def test_replay_accepts_exact_trace_bytes_offsets_and_pointer_spellings(self):
        raw, record = transcript()
        self.assertTrue(serial.check_power_cut(raw, record)['power_cut'])
        for line in [TRACE, TRACE.replace(b'0xABC123', b'ABC123').replace(b'0Xdef456', b'0xDEF456')]:
            changed = record | dict(power_trace_hex=line.hex(), stderr_hex=line.hex(), stderr_bytes=len(line),
                                   power_trace_match=[0, len(line)])
            self.assertEqual(serial.check_power_cut(raw, changed)['write_trace'], line.decode())
        prefix = TRACE + TRACE
        changed = copy.deepcopy(record)
        changed.update(power_trace_hex=(prefix+TRACE).hex(), stderr_hex=(prefix+TRACE).hex(), stderr_bytes=3*len(TRACE),
                       power_trace_at_command=len(TRACE), power_trace_at_echo=2*len(TRACE),
                       power_trace_match=[2*len(TRACE), 3*len(TRACE)])
        changed['input_stages'][1]['stderr_offset'] = len(TRACE)
        self.assertTrue(serial.check_power_cut(raw, changed)['power_cut'])

    def test_replay_rejects_forged_early_trace_completion_and_incomplete_teardown(self):
        raw, record = transcript()
        for changed in [dict(returncode=0), dict(returncode=-15), dict(power_signal=15), dict(terminal='halt'),
                        dict(status='failed'), dict(group_absent=False), dict(host_stop_confirmed=False),
                        dict(capture_complete=False), dict(stdout_eof=False), dict(stderr_eof=False),
                        dict(power_group_owned=False), dict(power_kill_sent=False), dict(error='failed'),
                        dict(power_command=['qemu']), dict(power_inputs_hex=[]), dict(power_trace_at_echo=len(TRACE)),
                        dict(power_trace_at_command=-1), dict(power_trace_match=[1, len(TRACE)]),
                        dict(power_command_uart_offset=1), dict(power_trace_uart_offset=1), dict(pid=0),
                        dict(stderr_hex='00'), dict(power_trace_hex='00'), dict(stderr_bytes=0),
                        dict(elapsed_seconds=360), dict(first_prompt_seconds=60), dict(session_seconds=450), dict(capture_overflow=['stderr']),
                        dict(input_stages=[None, None]), dict(power_trace_hex=None)]:
            with self.subTest(changed=changed), self.assertRaises(ValueError): serial.check_power_cut(raw, record | changed)
        for suffix in [b'DONE\r\n', serial.RESCUE_PROMPT, b'AETHER NATIVE BLOCK PASS\n']:
            with self.assertRaises(ValueError): serial.check_power_cut(raw + suffix, record)
        altered = copy.deepcopy(record); altered['input_stages'][1]['accepted_bytes'] -= 1
        with self.assertRaises(ValueError): serial.check_power_cut(raw, altered)

    def test_failed_session_drains_late_write_without_triggering_cut(self):
        transfer = self.transfer()
        record = transfer.record
        record.update(error='session deadline', power_command_uart_offset=0)
        emit(transfer, 10, serial.POWER_ECHO)
        def drain(*args, **kwargs):
            emit(transfer, 11, TRACE)
            emit(transfer, 10, b'')
            emit(transfer, 11, b'')
        transfer.pump = drain
        transfer.child.wait = lambda timeout: -15
        with patch.object(serial.os, 'killpg') as kill, patch.object(serial, 'exited', return_value=True), \
             patch.object(serial, 'group_absent', return_value=True):
            serial.stop(transfer.child, transfer, record, True, serial.time.monotonic() + 9)
        kill.assert_called_once_with(123, signal.SIGTERM)
        self.assertNotIn('power_kill_sent', record)
        self.assertTrue(record['host_stop_confirmed'])
        self.assertEqual(transfer.data['stderr'], TRACE)
        self.assertEqual(record['error'], 'session deadline')

    def test_stop_after_power_kill_does_not_send_sigterm(self):
        victim = child(); victim.wait = lambda **_: -9
        record = dict(power_kill_sent=True, stop_signal_sent=True)
        with patch.object(serial.os, 'killpg') as kill, patch.object(serial, 'exited', return_value=True), \
             patch.object(serial, 'group_absent', return_value=True):
            serial.stop(victim, None, record, True, serial.time.monotonic() + 1)
        kill.assert_not_called(); self.assertEqual(record['returncode'], -9)
        self.assertTrue(record['host_stop_confirmed'])

    def test_capture_validates_the_retained_cut_and_normal_mode_stays_unchanged(self):
        victim = child()
        original = serial.Transfer
        def make_transfer(_child, record, manual, limit, **kwargs):
            transfer = original(victim, record, manual, limit, **kwargs)
            _, modeled = transcript()
            def session(*args, **kwargs):
                record.update(modeled)
                transfer.uart.extend(transcript()[0]); transfer.data['stderr'].extend(TRACE)
                return 'power-cut'
            transfer.session = session
            return transfer
        holder = []
        def factory(*args, **kwargs):
            transfer = make_transfer(*args, **kwargs); holder.append(transfer); return transfer
        def run(*args, **kwargs): return holder[-1].session(*args, **kwargs)
        def stopped(_child, _transfer, record, owned, _deadline):
            self.assertTrue(owned); record.update(returncode=-9, group_absent=True, host_stop_confirmed=True,
                stdout_eof=True, stderr_eof=True, stop_signal_sent=True)
        with patch.object(serial.subprocess, 'Popen', return_value=victim), patch.object(serial, 'Transfer', side_effect=factory), \
             patch.object(serial, 'run_session', side_effect=run), patch.object(serial, 'stop', side_effect=stopped), \
             patch.object(serial, 'interrupts', return_value=nullcontext([])), patch.object(serial, 'terminal', return_value=nullcontext(None)), \
             patch.object(serial.os, 'getpgid', return_value=123), patch.object(serial.os, 'getsid', return_value=123), \
             patch.object(serial.os, 'getpgrp', return_value=1), patch.object(serial.os, 'set_blocking'):
            raw, record = serial.capture(ARGV, file_limit=100, power_cut=True, inputs=serial.POWER_INPUTS,
                                         ready_marker=serial.RESCUE_PROMPT)
        self.assertEqual(record['status'], 'complete'); self.assertTrue(serial.check_power_cut(raw, record)['power_cut'])
        self.assertFalse(original(victim, {}, False).power_cut)


class PowerRecoveryResponses(unittest.TestCase):
    def response(self, mode, number):
        d = importlib.import_module('run-development')
        steps = d.name_steps(mode, list(d.POWER_NAMES))
        command, expected, status = steps[number]
        prefix = command[:-1] + b'\r\n'
        if status is None:
            return prefix + expected + b'\r\n' + serial.POWER_DECORATION
        generation = sum(step[2] is not None for step in steps[:number + 1])
        output, _, label = expected.rpartition(b'\n')
        cleanup = b''.join(b'NATIVE CLEANUP v=1 slot=2 generation=%d phase=%d selected=%d pages=640 reclaimed=%d\n' %
                           (generation, phase, 2 if phase == 1 else 10, generation - 1 + (phase == 7))
                           for phase in range(1, 8))
        used = d.BACKUP_PAGES[command[5:].split()[0]]
        native = (b'NATIVE MEMORY admitted slot=2 generation=%d used=%d remaining=%d\n'
                  b'AETHER RESCUE EXEC v=1\n' % (generation, used, 640 - used))
        terminal = b'NATIVE terminal slot=2 generation=%d kind=1 detail=%d\n' % (generation, status)
        return (prefix + native + (output + b'\n' if output else b'') + terminal + cleanup
                + label + b'\n' + serial.POWER_DECORATION)

    def test_each_mismatched_response_stops_before_the_next_input(self):
        d = importlib.import_module('run-development')
        for index, mutation in [(0, lambda data: data.replace(b'sh|', b'zsh|')),
                                (1, lambda data: data.replace(b'copy\n', b'other\n')),
                                (1, lambda data: data.replace(b'used=86', b'used=65')),
                                (2, lambda data: data.replace(b'AETHER RESCUE EXEC v=1\n', b'')),
                                (2, lambda data: data.replace(b'generation=2 used=', b'generation=3 used=')),
                                (2, lambda data: data.replace(b'2b92ea', b'ffffff')),
                                (3, lambda data: data.replace(b'detail=0', b'detail=1')),
                                (4, lambda data: data.replace(b'phase=7', b'phase=6'))]:
            with self.subTest(index=index):
                record = dict(input_bytes=0, input_stages=[], stdout_eof=False, stderr_eof=False)
                transfer = serial.Transfer(child(), record, False)
                sent = []
                def pump(*args, **kwargs):
                    if not transfer.uart:
                        transfer.uart.extend(serial.RESCUE_PROMPT)
                        return
                    self.assertTrue(transfer.pending)
                    sent.append(transfer.pending)
                    with patch.object(serial.os, 'write', side_effect=lambda fd, data: len(data)):
                        transfer.write(12)
                    response = self.response(d.POWER_RECOVER, len(sent) - 1)
                    if len(sent) - 1 == index: response = mutation(response)
                    transfer.uart.extend(response + serial.RESCUE_PROMPT)
                transfer.pump = pump
                now = serial.time.monotonic()
                with patch.object(serial, 'exited', return_value=False), self.assertRaises(ValueError):
                    serial.run_session(transfer, now, now + 30, False, False,
                                       d.step_inputs(d.name_steps(d.POWER_RECOVER, list(d.POWER_NAMES))), [],
                                       ready_marker=serial.RESCUE_PROMPT, power_recovery=d.POWER_RECOVER)
                self.assertEqual(len(sent), index + 1)
                self.assertFalse(transfer.pending)
                self.assertFalse(any(b'echo damaged' in line for line in sent))

    def test_valid_response_advances_and_unselected_mode_keeps_existing_behavior(self):
        d = importlib.import_module('run-development')
        command = d.name_steps(d.POWER_RECOVER, list(d.POWER_NAMES))[0][0]
        raw = serial.RESCUE_PROMPT + self.response(d.POWER_RECOVER, 0) + serial.RESCUE_PROMPT
        stages = [dict(prompt_offset=0, uart_offset=len(serial.RESCUE_PROMPT),
                       input_bytes=len(command), accepted_bytes=len(command))]
        d.check_power_response(raw, stages, d.POWER_RECOVER, len(raw) - len(serial.RESCUE_PROMPT))
        with self.assertRaises(ValueError):
            d.check_power_response(raw, stages, d.POWER_SEED, len(raw) - len(serial.RESCUE_PROMPT))

    def test_capture_rejects_foreign_mode_workload_and_mixed_options(self):
        d = importlib.import_module('run-development')
        inputs = d.step_inputs(d.name_steps(d.POWER_RECOVER, list(d.POWER_NAMES)))
        for extra in [dict(power_recovery='other'), dict(inputs=(b'echo unsafe\r',)),
                      dict(ready_marker=serial.PROMPT), dict(power_cut=True), dict(manual=True),
                      dict(framed=True), dict(recovery_install=True)]:
            kwargs = dict(power_recovery=d.POWER_RECOVER, inputs=inputs, ready_marker=serial.RESCUE_PROMPT)
            kwargs.update(extra)
            with self.subTest(extra=extra), patch.object(serial.subprocess, 'Popen') as popen, self.assertRaises(ValueError):
                serial.capture(ARGV, file_limit=100, **kwargs)
            popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
