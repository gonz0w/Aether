# SPDX-License-Identifier: BSD-2-Clause
"""Recovery serial oracle controls, using the actual process settlement checker."""
import importlib
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import recovery_workload as workload
runner = importlib.import_module('run-development')


def inputs(mode):
    return workload.inputs(mode, runner.quoted_source, runner.READ_CLOCK)


def host(mode):
    return dict(status='complete', terminal='halt', stdout_eof=True, stderr_eof=True,
                host_stop_confirmed=True, group_absent=True, capture_complete=True,
                input_bytes=sum(map(len, inputs(mode))))


def uart(mode):
    out = []
    def admit(slot):
        out.append(f'NATIVE MEMORY admitted slot={slot} generation=1 used=1 remaining={639 if slot else 8191}\n'.encode())
    def retire(slot, count):
        out.append(f'NATIVE terminal slot={slot} generation=1 kind=1 detail=0\n'.encode())
        for phase in range(1, 8):
            out.append((f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase={phase} '
                        f'selected={slot if phase == 1 else 10} pages={640 if slot else 8192} '
                        f'reclaimed={count if phase == 7 else count-1}\n').encode())
    admit(0)
    admit(1)
    child = 0
    for marker in workload.markers(mode):
        if marker == b'FULL 1':
            out.append(b'pkg:50: no space left on device: /dev/pkg/install/slot9\n')
        if marker == b'LIST 0':
            numbers = {'capacity-half': range(1, 5), 'capacity-cold': range(2, 10)}.get(mode, range(1, 9))
            out.extend(b'slot%d local\n' % n for n in reversed(numbers))
        if marker in workload.children(mode):
            child += 1
            admit(child + 1)
            retire(child + 1, child)
        out.append((marker if marker != b'ABSENT' else b'ABSENT 1') + b'\n')
    retire(1, child + 1)
    retire(0, child + 2)
    out.append((f'AETHER DEVELOPMENT OWNER v=1 requests=80 descendants={child} '
                'root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
                f'NATIVE init halted ticks=100 idle=1 reclaimed={child+2}\n'
                'AETHER NATIVE BLOCK PASS\n').encode())
    return b''.join(out)


def check(raw, mode, transport=None):
    return workload.check(raw, mode, transport or host(mode), inputs(mode),
                          runner.check_serial_children)


class RecoveryWorkload(unittest.TestCase):
    def test_fixed_inputs_and_successful_process_accounting(self):
        for mode, count in zip(workload.MODES, (4, 3, 3, 4)):
            selected = inputs(mode)
            self.assertEqual(selected[0], runner.READ_CLOCK)
            self.assertEqual(selected[-1], b'exit 0\r')
            self.assertLess(sum(map(len, selected)), 1900)
            self.assertNotIn(b'\xff', b''.join(selected))
            self.assertEqual(check(uart(mode), mode)['reclaims'], count)
            self.assertEqual(check(uart(mode).replace(b'\n', b'\r\n'), mode)['reader_status'], 0)
        self.assertIn(Path(__file__).with_name('recovery-files.c').read_bytes(),
                      decode_source(inputs('recovery-seed')))
        self.assertTrue(inputs('recovery-install')[1].startswith(b'pkg import make;'))
        with self.assertRaises(ValueError):
            inputs('manual')

    def test_false_results_and_unconfirmed_or_incomplete_cleanup_are_refused(self):
        for mode in workload.MODES:
            raw = uart(mode)
            changes = (
                raw.replace(b'READ 0', b'READ 41'),
                raw.replace(b'READ 0\n', b'READ 0\nREAD 42\n'),
                raw.replace(b'READ 0\n', b''),
                raw.replace(b'READ 0\n', b'READ 0\nREAD 0\n'),
                raw.replace(b'slot=2 generation=1 phase=4', b'slot=2 generation=2 phase=4'),
                raw.replace(b'kind=1 detail=0', b'kind=1 detail=42', 1),
                raw.replace(b'slot=2 generation=1 used=1 remaining=639\n', b''),
                raw + b'NATIVE fault slot=2\n',
                raw.replace(b'AETHER NATIVE BLOCK PASS\n', b''),
            )
            for changed in changes:
                with self.subTest(mode=mode, changed=changed[-60:]), self.assertRaises(ValueError):
                    check(changed, mode)
            for key in ('stdout_eof', 'host_stop_confirmed', 'group_absent', 'capture_complete'):
                transport = host(mode)
                transport[key] = False
                with self.subTest(mode=mode, key=key), self.assertRaises(ValueError):
                    check(raw, mode, transport)
            transport = host(mode)
            transport['input_bytes'] += 1
            with self.assertRaises(ValueError):
                check(raw, mode, transport)

    def test_capacity_boundaries_and_exact_saved_membership(self):
        for mode, children in zip(workload.CAPACITY, (3, 1, 1, 1, 1)):
            selected = inputs(mode)
            self.assertTrue(all(line.endswith(b'\r') and len(line) <= 71 for line in selected))
            self.assertLess(sum(map(len, selected)), 1900)
            raw = uart(mode)
            self.assertEqual(check(raw, mode)['reclaims'], children + 2)
            self.assertEqual(runner.selection(SimpleNamespace(with_cc=True, with_terminal=True,
                with_make=False, fixture=mode == 'capacity-seed'), mode), 'development-cc-terminal')
            with self.assertRaises(ValueError):
                check(raw.replace(b'READ 0', b'READ 23'), mode)
            if mode == 'capacity-seed':
                source = Path(__file__).with_name('capacity-files.c').read_bytes()
                self.assertEqual(decode_source(selected), source)
                with self.assertRaises(ValueError):
                    check(raw.replace(b'FILL 0', b'FILL 14'), mode)
            else:
                for value in (b'slot2 pending', b'slot3 local', b'', b'slot2 local\nextra local'):
                    with self.assertRaises(ValueError):
                        check(raw.replace(b'slot2 local', value), mode)

    def test_failed_install_must_be_full_and_unpublished(self):
        raw = uart('capacity-full')
        for wrong in (raw.replace(b'FULL 1', b'FULL 0'),
                      raw.replace(b'no space left on device', b'file exists'),
                      raw.replace(b'FULL 1', b'installed slot9 local\nFULL 1'),
                      raw.replace(b'MOVE8 0', b'MOVE8 1')):
            with self.assertRaises(ValueError):
                check(wrong, 'capacity-full')

    def test_only_fixed_framed_make_install_gets_the_recovery_budget(self):
        import persistent_zsh_serial as serial
        options = dict(recovery_install=True, inputs=workload.INSTALL, framed=True)
        with patch.object(serial.subprocess, 'Popen', side_effect=OSError('no guest')) as child:
            for mode in workload.MODES:
                _, result = serial.capture([], file_limit=1, inputs=inputs(mode), framed=True,
                                           recovery_install=mode == 'recovery-install')
                expected = (450, 480) if mode == 'recovery-install' else (330, 360)
                self.assertEqual((result['session_seconds'], result['total_seconds']), expected)
                self.assertEqual(result['error'], 'no guest')
            for change in (dict(inputs=inputs('recovery-cold')), dict(framed=False),
                           dict(manual=True), dict(recovery_install=1), dict(pass_fds=(3,))):
                with self.assertRaises(ValueError):
                    serial.capture([], file_limit=1, **(options | change))
            self.assertEqual(child.call_count, 4)
        with self.assertRaisesRegex(ValueError, 'serial session deadline'):
            check(b'', 'recovery-install', {'error': 'serial session deadline'})

    def test_interruption_cannot_report_publication_or_absence_success(self):
        raw = uart('recovery-cut')
        for changed in (
                raw.replace(b'CUT 0 i', b'CUT 0 installed make 4.4.1'),
                raw.replace(b'ABSENT 1', b'ABSENT 0'),
                raw.replace(b'ABSENT 1', b'verified make 4.4.1\nABSENT 1'),
                raw.replace(b'ABSENT 1', b'installed make 4.4.1\nABSENT 1'),
                raw.replace(b'CUT 0 i\nABSENT 1', b'ABSENT 1\nCUT 0 i')):
            with self.assertRaises(ValueError):
                check(changed, 'recovery-cut')


def decode_source(selected):
    # Decode only the limited quoting forms emitted by quoted_source.
    # Host Zsh is unnecessary for this source transfer identity control.
    source = bytearray()
    for line in selected:
        if line.startswith(b"src+=$'"):
            text = line[7:-2]
            pos = 0
            while pos < len(text):
                byte = text[pos]
                if byte == 92:
                    pos += 1
                    byte = {ord('n'): 10, ord('t'): 9, 39: 39, 92: 92}[text[pos]]
                source.append(byte)
                pos += 1
    return bytes(source)


if __name__ == '__main__':
    unittest.main()
