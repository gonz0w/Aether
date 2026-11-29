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


if __name__ == '__main__':
    unittest.main()
