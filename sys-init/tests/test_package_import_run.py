# SPDX-License-Identifier: BSD-2-Clause
"""Focused host checks for the import result and stopped-disk admission."""
import json
from pathlib import Path
import runpy
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_package_import_image import digest, members, payload

RUN = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/run-package-import.py'))
import openzfs_namespace as namespace
from persistent_zsh_serial import Transfer, capture
import persistent_zsh_serial as serial
HOST = dict(status='complete', terminal='halt', host_stop_confirmed=True, group_absent=True,
            stdout_eof=True, stderr_eof=True, capture_complete=True, input_bytes=0,
            stdout_limit_bytes=64 * 1024)


def image(role):
    inputs = members()
    data, _ = payload.pack(role, inputs, pins=(digest(inputs[11]), digest(inputs[13])))
    return dict(status='prepared', role=role, package_import=payload.describe(data))


def installed_run(mutations):
    events = ((1, 13, 14), (2, 14, 10), (4, 13, 14))
    encoded = b''.join(struct.pack('<BHH', *event) for event in events).hex()
    raw = ''.join(f'NATIVE terminal slot={slot} generation=1 kind=1 detail=0\n'
                  f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase=7 reclaimed=1\n'
                  for slot in (2, 1, 0))
    raw += f'AETHER IMPORT TRACE v=1 total=3 offset=0 events=3 data={encoded}\n'
    raw += (f'AETHER IMPORT OWNER v=1 phase=8 requests=60 mutations={mutations} root_status=0 '
            'descendants=1 view_verified=1 pipe_cleanup=0 mode_cleanup=0\n'
            'NATIVE init halted ticks=42 idle=2 reclaimed=3\nAETHER NATIVE BLOCK PASS\n')
    return raw.encode('ascii')


class ImportRun(unittest.TestCase):
    def observe(self, raw, *, repeated=False, host=HOST):
        return RUN['observe'](raw, host, 'import-run', image_record=image('import-run'), repeated=repeated)

    def test_first_and_reboot_runs_require_different_mutation_receipts(self):
        for repeated, mutations in ((False, 2), (True, 1)):
            with self.subTest(repeated=repeated):
                result = self.observe(installed_run(mutations), repeated=repeated)
                self.assertEqual((result['mutations'], result['output_hex'], result['exec_counts'][10]),
                                 (mutations, '360a', 1))
                with self.assertRaisesRegex(ValueError, 'mutation ledger'):
                    self.observe(installed_run(mutations), repeated=not repeated)

    def test_rejects_mixed_phase_incomplete_trace_and_unclean_host_stop(self):
        raw = installed_run(2)
        for changed in (raw.replace(b'phase=8 requests', b'phase=4 requests'),
                        raw.replace(b'offset=0', b'offset=1'),
                        raw.replace(b'reclaimed=3', b'reclaimed=2'),
                        raw.replace(b'requests=60', b'requests=257')):
            with self.assertRaises(ValueError):
                self.observe(changed)
        with self.assertRaisesRegex(ValueError, 'host cleanup'):
            self.observe(raw, host=dict(HOST, group_absent=False))

    def test_capture_caps_are_role_bound_and_overflow_remains_a_failure(self):
        for role, good in (('import', 512 * 1024), ('import-verify', 128 * 1024),
                           ('import-list', 64 * 1024), ('import-run', 64 * 1024)):
            with self.subTest(role=role):
                record = image(role)
                self.assertEqual(RUN['validate_image'](record, role)['stdout_limit_bytes'], good)
                record['package_import']['stdout_limit_bytes'] = 256 * 1024
                with self.assertRaisesRegex(ValueError, 'serial limit'):
                    RUN['validate_image'](record, role)
        with self.assertRaisesRegex(ValueError, 'invalid serial stdout limit'):
            capture([], file_limit=1, stdout_limit=256 * 1024)
        with self.assertRaisesRegex(ValueError, 'fixed noninteractive command'):
            capture([], file_limit=1, stdout_limit=512 * 1024, inputs=(b'x\r',))
        child = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: 3),
                                stderr=SimpleNamespace(fileno=lambda: 4), stdin=None)
        plain = Transfer(child, {}, False)
        expanded = Transfer(child, {}, False, 128 * 1024)
        with patch('persistent_zsh_serial.os.read', return_value=bytes(4096)):
            for transfer in (plain, expanded):
                for _ in range(17):
                    transfer.read(3)
        self.assertEqual(plain.overflow, {'stdout'})
        self.assertEqual(expanded.overflow, set())
        self.assertEqual((len(plain.uart), len(expanded.uart)), (65536, 17 * 4096))

    def test_reboot_continues_the_original_stopped_disk_and_checks_its_hash(self):
        recipe = RUN['trial'].recipe
        next_image = image('import-list')
        with tempfile.TemporaryDirectory() as temp:
            session = Path(temp).resolve()
            disk = session / 'native-namespace.raw'
            region = b'imported package state'
            guard = bytes([165]) * 4096
            sealed = guard + region + guard
            disk.write_bytes(sealed)
            previous = session / 'import-run'
            previous.mkdir()
            receipt = dict(status='passed', role='import-run', transport=HOST,
                           disk_identity=recipe.identity(disk), disk_after=dict(sha256=digest(sealed)),
                           observed=dict(role='import-run', export='confirmed',
                                         input_set_sha256=next_image['package_import']['input_set_sha256']))
            result = previous / 'result.json'
            result.write_text(json.dumps(receipt))
            stage = session / 'reboot-import-list'
            stage.mkdir()
            args = SimpleNamespace(role='import-list', stage=stage.name)
            with patch.object(namespace, 'FIXTURE_BYTES', len(region)):
                target, before = RUN['prepare_media'](args, session, stage, next_image)
                self.assertEqual(target, disk)
                self.assertEqual(before['parent_result_sha256'], digest(result.read_bytes()))
                disk.write_bytes(guard + b'x' + region[1:] + guard)
                with self.assertRaises(ValueError):
                    RUN['prepare_media'](args, session, stage, next_image)

    def test_only_import_entry_requests_host_uart_timing(self):
        for stage in RUN['STAGES']:
            argv = ['run-package-import.py', stage, '/unused/session', '--image', '/unused/image',
                    '--qemu', '/unused/qemu', '--firmware', '/unused/firmware',
                    '--image-report-sha256', 'a' * 64]
            if stage == RUN['STAGES'][0]:
                argv += ['--fixture', '/unused/fixture']
            with self.subTest(stage=stage), patch('sys.argv', argv), patch.object(RUN['trial'], 'run') as run:
                RUN['main']()
                self.assertIs(run.call_args.kwargs['import_timing'], stage == 'import')


class ImportHostTiming(unittest.TestCase):
    ADMIT = b'NATIVE MEMORY admitted slot=8 generation=2 used=30 remaining=98\r\n'
    TERM = b'NATIVE terminal slot=8 generation=2 kind=1 detail=0\n'
    CLEAN = b'NATIVE CLEANUP v=1 slot=8 generation=2 phase=7 selected=8 pages=128 reclaimed=1\n'

    def transfer(self, *, enabled=True, limit=65536):
        child = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: 3),
                                stderr=SimpleNamespace(fileno=lambda: 4), stdin=None,
                                pid=1234, wait=lambda timeout: 0)
        record = {}
        return Transfer(child, record, False, limit, timing_started=100.0 if enabled else None)

    def read(self, transfer, block, elapsed, fd=3):
        with patch.object(serial.os, 'read', return_value=block), \
             patch.object(serial.time, 'monotonic', return_value=100.0 + elapsed):
            transfer.read(fd)

    def test_split_lines_use_receipt_of_lf_and_preserve_exact_uart(self):
        transfer = self.transfer()
        chunks = (b'boot\n' + self.ADMIT[:-1], self.ADMIT[-1:] + self.TERM + self.CLEAN[:17], self.CLEAN[17:])
        for index, block in enumerate(chunks, 1):
            self.read(transfer, block, index / 4)
        timing = transfer.record['uart_host_timing']
        self.assertEqual(bytes(transfer.uart), b''.join(chunks))
        self.assertEqual(timing['fields'], ['line_start', 'line_end', 'elapsed_us'])
        self.assertEqual(timing['units'], ['bytes', 'bytes', 'microseconds'])
        self.assertEqual([row[2] for row in timing['events']], [500000, 500000, 750000])
        self.assertEqual([bytes(transfer.uart[row[0]:row[1]])
                          for row in timing['events']], [self.ADMIT, self.TERM, self.CLEAN])
        self.assertEqual(timing['last_complete_line_offset'], len(transfer.uart))

    def test_drain_reads_and_eof_keep_late_complete_markers(self):
        transfer = self.transfer()
        self.read(transfer, self.TERM, 2)
        blocks = iter(((3, self.CLEAN), (3, b''), (4, b'')))

        def drain(*args, **kwargs):
            fd, block = next(blocks)
            self.read(transfer, block, 3, fd=fd)

        with patch.object(serial, 'exited', return_value=True), \
             patch.object(serial, 'group_absent', return_value=True), \
             patch.object(serial.os, 'killpg') as signal, \
             patch.object(serial.time, 'monotonic', return_value=103.0), \
             patch.object(transfer, 'pump', side_effect=drain):
            serial.stop(transfer.child, transfer, transfer.record, True, 109.0)
            signal.assert_called_once_with(1234, serial.signal.SIGTERM)
        self.assertEqual([row[2] for row in transfer.record['uart_host_timing']['events']], [2000000, 3000000])
        self.assertTrue(transfer.record['stdout_eof'])
        self.assertTrue(transfer.record['stderr_eof'])
        self.assertTrue(transfer.record['host_stop_confirmed'])
        self.assertEqual(bytes(transfer.uart), self.TERM + self.CLEAN)

    def test_truncation_never_times_unretained_or_unterminated_lines(self):
        transfer = self.transfer(limit=len(self.ADMIT) + len(self.TERM) - 1)
        self.read(transfer, self.ADMIT + self.TERM, 1)
        self.read(transfer, b'\n' + self.CLEAN, 2)
        timing = transfer.record['uart_host_timing']
        self.assertEqual(transfer.overflow, {'stdout'})
        self.assertTrue(timing['stdout_truncated'])
        self.assertEqual(len(timing['events']), 1)
        self.assertEqual(bytes(transfer.uart), (self.ADMIT + self.TERM)[:-1])
        self.assertEqual(timing['last_complete_line_offset'], len(self.ADMIT))

    def test_stderr_partial_marker_and_old_roles_have_no_timing_events(self):
        transfer = self.transfer()
        self.read(transfer, self.TERM, 1, fd=4)
        self.read(transfer, b'not ' + self.ADMIT + self.TERM[:-1], 2)
        self.assertEqual(transfer.record['uart_host_timing']['events'], [])
        plain = self.transfer(enabled=False)
        with patch.object(serial.os, 'read', return_value=self.TERM), \
             patch.object(serial.time, 'monotonic', side_effect=AssertionError('disabled timing read clock')):
            plain.read(3)
        self.assertNotIn('uart_host_timing', plain.record)
        self.assertEqual(bytes(plain.uart), self.TERM)

    def test_timing_refuses_interactive_and_failure_modes_before_spawn(self):
        for changed in (dict(manual=True), dict(failure=True), dict(inputs=(b'x\r',))):
            with self.subTest(changed=changed), patch.object(serial.subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(ValueError, 'import timing'):
                    capture([], file_limit=1, import_timing=True, **changed)
                spawn.assert_not_called()

    def test_timing_does_not_change_the_import_acceptance_oracle(self):
        raw = installed_run(2)
        with_timing = dict(HOST, uart_host_timing={'diagnostic-only': True})
        self.assertEqual(RUN['observe'](raw, HOST, 'import-run', image_record=image('import-run'), repeated=False),
                         RUN['observe'](raw, with_timing, 'import-run', image_record=image('import-run'), repeated=False))
        with self.assertRaises(ValueError):
            RUN['observe'](raw.replace(b'root_status=0', b'root_status=1'), with_timing,
                           'import-run', image_record=image('import-run'), repeated=False)

    def test_timing_count_is_bounded_by_retained_uart_even_for_repeated_prefixes(self):
        limit = payload.serial_stdout_limit('import')
        transfer = self.transfer(limit=limit)
        line = min(serial.IMPORT_TIMING_PREFIXES, key=len) + b'\n'
        raw = (line * (limit // len(line) + 1))[:limit]
        for at in range(0, len(raw), 4096):
            self.read(transfer, raw[at:at + 4096], 359.999999)
        timing = transfer.record['uart_host_timing']
        self.assertEqual(len(timing['events']), limit // len(line))
        self.assertEqual(bytes(transfer.uart), raw)
        self.assertTrue(all(len(row) == 3 and all(type(value) is int for value in row)
                            for row in timing['events']))
        receipt = json.dumps(transfer.record, indent=2) + '\n'
        self.assertEqual(json.loads(receipt), transfer.record)
        print(f'HOST_TIMING_WORST_CASE events={len(timing["events"])} receipt_bytes={len(receipt.encode())}')


if __name__ == '__main__':
    unittest.main()
