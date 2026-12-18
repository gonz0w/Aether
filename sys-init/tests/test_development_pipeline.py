# SPDX-License-Identifier: BSD-2-Clause
"""Two-stage pipeline qualification and once-only foreground input."""
import importlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
serial = importlib.import_module('persistent_zsh_serial')
development = importlib.import_module('run-development')


def pipeline_uart(reader_exits_first=False):
    rows = [b'AETHER TTY SESSION v=1\n']
    reclaimed = 0
    def admit(slot, generation):
        rows.append(f'NATIVE MEMORY admitted slot={slot} generation={generation} used=1 remaining=1\n'.encode())
    def retire(slot, generation, kind=1, detail=0):
        nonlocal reclaimed
        reclaimed += 1
        rows.append((f'NATIVE terminal slot={slot} generation={generation} kind={kind} detail={detail}\n'
                     f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase=7 selected=6 pages=8192 reclaimed={reclaimed}\n').encode())
        if kind == 4:
            rows.append(b'AETHER TTY SIGINT v=1\n')
    admit(0, 1)
    admit(1, 1)
    rows.append(serial.PROMPT + b'\nPIMPORT 0\nPSEED 0\n')
    admit(2, 1)
    admit(3, 1)
    rows.append(serial.PIPELINE_READY)
    retire(2, 1)
    retire(3, 1)
    rows.append(b'PIPE 0\n1\nPREAD 0\n')
    admit(2, 2)
    retire(2, 2)
    rows.append(b'SUB 11 0\n')
    admit(2, 3)
    if reader_exits_first:
        retire(3, 3, detail=127)
        rows.append(b'bytecount: I/O f')
        retire(2, 3, detail=1)
    else:
        retire(2, 3)
        retire(3, 3, detail=127)
    rows.append(b'BAD 127\n1\nPKEEP 0\n' + serial.PROMPT)
    admit(2, 4)
    admit(3, 4)
    rows.append(serial.PIPELINE_READY)
    retire(2, 4, 4, 2)
    retire(3, 4, 4, 2)
    rows.append(b'PINT 130\nAFTER 11\n' + serial.PROMPT)
    admit(2, 5)
    rows.append(b'11\n')
    retire(2, 5)
    rows.append(b'PFOLLOW 0\nPERR\n')
    retire(1, 1)
    retire(0, 1)
    rows.append(f'AETHER DEVELOPMENT OWNER v=1 requests=90 descendants={reclaimed - 2} root_status=0 pipe_cleanup=0 mode_cleanup=0\n'.encode())
    rows.append(f'NATIVE init halted ticks=30 idle=2 reclaimed={reclaimed}\nAETHER NATIVE BLOCK PASS\n'.encode())
    return b''.join(rows)


class DevelopmentPipeline(unittest.TestCase):
    def test_pipeline_requires_fresh_terminal_image(self):
        args = SimpleNamespace(with_terminal=True, with_make=False, fixture=Path('fixture'))
        self.assertEqual(development.selection(args, 'pipeline'), 'development-terminal')
        for changed in ({'fixture': None}, {'with_terminal': False}, {'with_make': True}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                development.selection(SimpleNamespace(**(vars(args) | changed)), 'pipeline')

    def test_combined_pipeline_retains_lifecycle_and_refusal_checks(self):
        args = SimpleNamespace(with_terminal=True, with_cc=True, with_make=False, fixture=None)
        self.assertEqual(development.selection(args, 'pipeline'), 'development-cc-terminal')
        host = dict(status='complete', host_stop_confirmed=True, group_absent=True,
                    capture_complete=True, terminal='halt')
        self.assertEqual(development.check_combined(pipeline_uart(), 'pipeline', host)['export'], 'confirmed')
        with self.assertRaises(ValueError):
            development.check_combined(pipeline_uart().replace(b'BAD 127', b'BAD 0'), 'pipeline', host)

    def test_capture_rejects_unreviewed_pipeline_input_before_launch(self):
        with patch.object(serial.subprocess, 'Popen') as launch:
            for options in ({'framed': False, 'inputs': serial.PIPELINE_INPUTS},
                            {'framed': True, 'inputs': (b'exit 0\r',)}):
                with self.assertRaises(ValueError):
                    serial.capture([], file_limit=1, terminal_check='pipeline', **options)
            launch.assert_not_called()
        self.assertTrue(all(len(part) <= 71 for part in serial.PIPELINE_INPUTS))

    def test_interrupt_waits_for_the_current_two_member_pipeline(self):
        chunks = [serial.PROMPT]
        for index in range(len(serial.PIPELINE_INPUTS)):
            # Earlier file and failed pipelines must never trigger this Ctrl-C.
            chunk = b'earlier output\n'
            if index in (2, 5):
                chunk += serial.PIPELINE_READY
            if index == 7:
                chunk += serial.TTY_FOREGROUND + serial.PIPELINE_READY
            elif index == 11:
                chunk += b'\nNATIVE init halted ticks=30 idle=2 reclaimed=11\nAETHER NATIVE BLOCK PASS\n'
            else:
                chunk += serial.PROMPT
            chunks.append(chunk)
        chunks = iter(chunks)
        child = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: 10),
                                stderr=SimpleNamespace(fileno=lambda: 11),
                                stdin=SimpleNamespace(fileno=lambda: 12))
        transfer = serial.Transfer(child, dict(input_bytes=0, input_stages=[]), False, framed=True)
        accepted = []
        def pump(*_, **__):
            if transfer.pending:
                accepted.append(transfer.pending)
                transfer.pending = b''
            transfer.uart.extend(next(chunks))
        transfer.pump = pump
        with patch.object(serial, 'exited', return_value=False):
            self.assertEqual(serial.run_session(transfer, serial.time.monotonic(), serial.time.monotonic() + 20,
                                               False, False, serial.PIPELINE_INPUTS, [], terminal_check='pipeline'), 'halt')
        self.assertEqual(accepted, list(serial.PIPELINE_INPUTS))
        self.assertEqual(accepted[8], b'\x03')

    def test_pipeline_requires_native_signals_persistence_and_followup(self):
        host = dict(status='complete', host_stop_confirmed=True, group_absent=True,
                    capture_complete=True, terminal='halt')
        raw = pipeline_uart()
        result = development.check(raw, 'pipeline', host)
        self.assertEqual((result['interrupted'], result['reclaims'], result['export']), (2, 10, 'confirmed'))
        for old, new in [(b'kind=4 detail=2', b'kind=1 detail=130'),
                         (b'BAD 127', b'BAD 0'), (b'1\nPKEEP', b'2\nPKEEP'),
                         (b'SUB 11 0', b'SUB 0 0'), (b'PINT 130', b'PINT 0'),
                         (b'AFTER 11', b'AFTER 0'), (b'phase=7', b'phase=6'),
                         (b'descendants=8', b'descendants=7'), (b'PFOLLOW 0', b'PFOLLOW 1')]:
            with self.subTest(mutation=old), self.assertRaises(ValueError):
                development.check(raw.replace(old, new), 'pipeline', host)
        early = pipeline_uart(reader_exits_first=True)
        self.assertEqual(development.check(early, 'pipeline', host), result)
        for bad in (early.replace(b'bytecount: I/O f', b''),
                    early.replace(b'kind=1 detail=1\n', b'kind=1 detail=2\n')):
            with self.assertRaises(ValueError):
                development.check(bad, 'pipeline', host)
        denied_admission = b'NATIVE MEMORY admitted slot=3 generation=3 used=1 remaining=1\n'
        denied_terminal = b'NATIVE terminal slot=3 generation=3 kind=1 detail=127\n'
        for bad in (
                raw.replace(b'NATIVE MEMORY admitted slot=2 generation=1 used=1 remaining=1\n', b''),
                raw.replace(denied_terminal, denied_admission + denied_terminal),
                raw.replace(denied_terminal, denied_terminal.replace(b'detail=127', b'detail=126')),
                raw.replace(b'kind=1 detail=0', b'kind=1 detail=1', 1),
                denied_terminal + raw.replace(denied_terminal, b''),
                raw.replace(serial.PIPELINE_READY, b''),
        ):
            with self.subTest(bad=bad[:80]), self.assertRaises(ValueError):
                development.check(bad, 'pipeline', host)
        for extra in (b'AETHER TTY SIGINT v=1\n', b'AETHER DEVELOPMENT OWNER v=1\n'):
            with self.assertRaises(ValueError):
                development.check(raw + extra, 'pipeline', host)


if __name__ == '__main__':
    unittest.main()
