# SPDX-License-Identifier: BSD-2-Clause
"""Closed package-state evidence, not a substitute for the native trial."""
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
TRIAL = runpy.run_path(str(SCRIPTS / 'run-mawk-leaf.py'))
HOST = dict(status='complete', terminal='halt', host_stop_confirmed=True,
            group_absent=True, stdout_eof=True, stderr_eof=True,
            capture_complete=True, input_bytes=0)
META = dict(tool_bytes=270264, seed_mutations=78, reference_sha256='a' * 64)
IMAGE = dict(status='prepared', role='mawk-cold', mawk_leaf=META)


def trace(events):
    data = bytes(value for event in events for value in event).hex()
    return f'AETHER MAWK TRACE v=1 events={len(events)} data={data}\n'.encode()


def terminal(slot, generation):
    return (f'NATIVE terminal slot={slot} generation={generation} kind=1 detail=0\n'
            f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase=7 '
            'selected=6 pages=640 reclaimed=1\n').encode()


EVENTS = [(1, 9, 10), (2, 10, 4), (4, 9, 10),
          (1, 9, 17), (2, 17, 5), (4, 9, 17)]
SEED = (terminal(0, 1) + trace([]) +
        b'AETHER MAWK OWNER v=1 role=seed requests=160 mutations=78 '
        b'root_status=unused descendants=0 view_verified=0 mode_cleanup=0\n'
        b'NATIVE init halted ticks=20 idle=5 reclaimed=1\nAETHER NATIVE BLOCK PASS\n')
COLD = (b'bytecount\t0.1\tdependency\n' + terminal(2, 1) + terminal(2, 2) +
        terminal(1, 1) + terminal(0, 1) + trace(EVENTS) +
        b'AETHER MAWK OWNER v=1 role=cold requests=180 mutations=0 '
        b'root_status=0 descendants=2 view_verified=1 mode_cleanup=0\n'
        b'NATIVE init halted ticks=20 idle=5 reclaimed=4\nAETHER NATIVE BLOCK PASS\n')


class MawkRun(unittest.TestCase):
    def observe(self, raw, role, host=HOST):
        image = dict(IMAGE, role='mawk-' + role)
        return TRIAL['observe'](raw, host, role, image_record=image)

    def test_metadata_is_typed_complete_and_matches_raw_role(self):
        self.assertEqual(TRIAL['validate_image'](IMAGE, 'cold'), META)
        for change in (dict(status='failed'), dict(role='hash-cold'),
                       dict(mawk_leaf=dict(META, seed_mutations=77)),
                       dict(mawk_leaf=dict(META, tool_bytes=True)),
                       dict(mawk_leaf=dict(META, tool_bytes=272 * 1024 + 1)),
                       dict(mawk_leaf=dict(META, reference_sha256='A' * 64))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                TRIAL['validate_image'](dict(IMAGE, **change), 'cold')

    def test_exact_seed_and_two_sequential_tools_need_no_internal_pipe(self):
        self.assertEqual(self.observe(SEED, 'seed')['mutations'], 78)
        result = self.observe(COLD, 'cold')
        self.assertEqual(result['exec_counts'], dict(schema=1, view=1))
        self.assertEqual(result['reclaims'], 4)
        self.assertEqual(result['pipe_creations'], [0, 0])

    def test_optional_shell_pipe_preserves_authority_and_generation_checks(self):
        events = [(3, 9, 1)] + EVENTS
        self.assertEqual(self.observe(COLD.replace(trace(EVENTS), trace(events)),
                                      'cold')['pipe_creations'], [1, 0])
        for events in ([(3, 9, 2)] + EVENTS,
                       EVENTS[:2] + [(3, 10, 1)] + EVENTS[2:]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                self.observe(COLD.replace(trace(EVENTS), trace(events)), 'cold')

    def test_wrong_missing_reordered_or_duplicate_native_commits_fail(self):
        for events in (EVENTS[:1] + [(2, 10, 2)] + EVENTS[2:],
                       EVENTS[:1] + [(2, 10, 5)] + EVENTS[2:4] + [(2, 17, 4)] + EVENTS[5:],
                       EVENTS[:4] + [(2, 17, 4)] + EVENTS[5:], EVENTS[:-1],
                       EVENTS[:2] + [(4, 17, 10)] + EVENTS[3:]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                self.observe(COLD.replace(trace(EVENTS), trace(events)), 'cold')

    def test_complete_output_cleanup_budget_and_exports_are_required(self):
        for old, new in ((b'dependency\n', b'dependency-extra\n'),
                         (b'view_verified=1', b'view_verified=0'),
                         (b'mutations=0', b'mutations=1'),
                         (b'requests=180', b'requests=257'),
                         (b'kind=1 detail=0', b'kind=1 detail=1'),
                         (b'reclaimed=4', b'reclaimed=3'),
                         (b'AETHER NATIVE BLOCK PASS\n', b'')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.observe(COLD.replace(old, new), 'cold')
        with self.assertRaises(ValueError):
            self.observe(COLD + b'bytecount\t0.1\tdependency\n', 'cold')
        for field in ('host_stop_confirmed', 'group_absent', 'stdout_eof', 'stderr_eof',
                      'capture_complete'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.observe(COLD, 'cold', dict(HOST, **{field: False}))
        for old, new in ((b'mutations=78', b'mutations=77'),
                         (b'root_status=unused', b'root_status=0')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.observe(SEED.replace(old, new), 'seed')

    def test_shared_cold_runner_checks_stopped_seed_reference_before_media_or_guest(self):
        shared = TRIAL['trial']
        for reference in ('a' * 64, 'b' * 64, None):
            with self.subTest(reference=reference), tempfile.TemporaryDirectory() as temporary:
                session = Path(temporary).resolve()
                session.chmod(0o700)
                args = SimpleNamespace(session=session, role='cold', image=session / 'image',
                                       image_report_sha256='c' * 64, firmware=session / 'firmware',
                                       qemu=session / 'qemu', fixture=None)
                previous = dict(status='passed', disk_identity='disk', observed={
                    'reference_sha256': reference}, disk_after={'sha256': 'd' * 64})
                boot = dict(firmware={'code': {'unpacked_sha256': 'e' * 64},
                                      'vars': {'unpacked_sha256': 'f' * 64}}, qemu='10.1.0')

                def read_json(path):
                    if path.name == 'image.json':
                        return dict(IMAGE, iso_sha256='0' * 64)
                    return previous if path.name == 'result.json' else boot

                with patch.object(shared.recipe, 'checked', side_effect=lambda path, _: path), \
                        patch.object(shared.recipe, 'read_json', side_effect=read_json), \
                        patch.object(shared.recipe, 'regular', side_effect=lambda path: path), \
                        patch.object(shared.recipe, 'identity', return_value='disk'), \
                        patch.object(shared.recipe, 'run_recorded', return_value=b'QEMU emulator version 10.1.0\n'), \
                        patch.object(shared.shutil, 'copyfile'), \
                        patch.object(shared.recipe, 'written_native_media_snapshot',
                                     side_effect=RuntimeError('snapshot boundary')) as snapshot, \
                        patch.object(shared, 'capture') as capture:
                    if reference == 'a' * 64:
                        with self.assertRaisesRegex(RuntimeError, 'snapshot boundary'):
                            shared.run(args, profile_prefix='mawk-', label='mawk leaf')
                        snapshot.assert_called_once_with(session / 'native-namespace.raw',
                                                         expected_sha256='d' * 64)
                    else:
                        with self.assertRaisesRegex(ValueError, 'reference differs'):
                            shared.run(args, profile_prefix='mawk-', label='mawk leaf')
                        snapshot.assert_not_called()
                    capture.assert_not_called()


if __name__ == '__main__':
    unittest.main()
