# SPDX-License-Identifier: BSD-2-Clause
"""Reject partial success in the multi-generation hash cohort oracle."""
from pathlib import Path
import runpy
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
TRIAL = runpy.run_path(str(SCRIPTS / 'run-hash-leaf.py'))
HOST = dict(status='complete', terminal='halt', host_stop_confirmed=True,
            group_absent=True, stdout_eof=True, stderr_eof=True,
            capture_complete=True, input_bytes=0)
IMAGE = {'hash_leaf': {'seed_mutations': 62, 'reference_sha256': 'a' * 64}}


def trace(events):
    data = bytes(value for event in events for value in event).hex()
    return f'AETHER HASH TRACE v=1 events={len(events)} data={data}\n'.encode()


EVENTS = [(3, 9, 1), (1, 9, 10), (3, 10, 17), (1, 10, 11),
          (2, 11, 2), (4, 10, 11), (4, 9, 10), (3, 9, 2),
          (1, 9, 17), (2, 17, 3), (4, 9, 17)]


def terminal(slot, generation):
    return (f'NATIVE terminal slot={slot} generation={generation} kind=1 detail=0\n'
            f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase=7 '
            'selected=6 pages=640 reclaimed=1\n').encode()


SEED = (terminal(0, 1) + trace([]) +
        b'AETHER HASH OWNER v=1 role=seed requests=140 mutations=62 '
        b'root_status=unused descendants=0 digest_verified=0 mode_cleanup=0\n'
        b'NATIVE init halted ticks=20 idle=5 reclaimed=1\nAETHER NATIVE BLOCK PASS\n')
COLD = (TRIAL['DIGEST'] + b'\n' + terminal(3, 1) + terminal(2, 1) +
        terminal(2, 2) + terminal(1, 1) + terminal(0, 1) +
        trace(EVENTS) +
        b'AETHER HASH OWNER v=1 role=cold requests=180 mutations=0 '
        b'root_status=0 descendants=3 digest_verified=1 mode_cleanup=0\n'
        b'NATIVE init halted ticks=20 idle=5 reclaimed=5\nAETHER NATIVE BLOCK PASS\n')


class HashRun(unittest.TestCase):
    def observe(self, raw, role, host=HOST):
        return TRIAL['observe'](raw, host, role, image_record=IMAGE)

    def test_native_kernel_halt_then_block_pass_order(self):
        raw = (terminal(0, 1) + trace([]) +
               b'AETHER HASH OWNER v=1 role=seed requests=70 mutations=58 '
               b'root_status=unused descendants=0 digest_verified=0 mode_cleanup=0\n'
               b'NATIVE init halted ticks=11359 idle=0 reclaimed=1\n'
               b'AETHER NATIVE BLOCK PASS\n')
        image = {'hash_leaf': dict(IMAGE['hash_leaf'], seed_mutations=58)}
        self.assertEqual(TRIAL['observe'](raw, HOST, 'seed', image_record=image)
                         ['namespace_requests'], 70)

    def test_seed_has_no_invented_shell_and_exact_frozen_mutations(self):
        self.assertEqual(self.observe(SEED, 'seed')['reclaims'], 1)
        for old, new in ((b'root_status=unused', b'root_status=0'),
                         (b'mutations=62', b'mutations=61')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.observe(SEED.replace(old, new), 'seed')

    def test_cold_counts_all_generations_instead_of_peak_slots(self):
        result = self.observe(COLD, 'cold')
        self.assertEqual((result['descendants'], result['reclaims']), (3, 5))
        self.assertEqual(result['pipe_creations'], [2, 1])
        self.assertEqual(result['pipe_reuses'], [1, 0])
        self.assertEqual(result['process_sequence'], [list(e) for e in EVENTS])
        for old, new in ((b'descendants=3', b'descendants=2'),
                         (b'mutations=0', b'mutations=1'),
                         (b'requests=180', b'requests=257'),
                         (b'digest_verified=1', b'digest_verified=0'),
                         (b'slot=3', b'slot=5'),
                         (b'reclaimed=5', b'reclaimed=4'),
                         (TRIAL['DIGEST'], TRIAL['DIGEST'][:-1])):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.observe(COLD.replace(old, new), 'cold')

    def test_native_trace_rejects_wrong_parent_tools_missing_reap_and_fake_reuse(self):
        bad = [EVENTS[:3] + [(1, 11, 10)] + EVENTS[4:],
               EVENTS[:5] + [(3, 11, 2)] + EVENTS[5:],
               EVENTS[:-1],
               EVENTS[:7] + [(3, 9, 3)] + EVENTS[8:],
               EVENTS[:9] + [(2, 17, 4)] + EVENTS[10:],
               EVENTS[:8] + [(1, 9, 18)] + EVENTS[9:]]
        for events in bad:
            with self.subTest(events=events), self.assertRaises(ValueError):
                self.observe(COLD.replace(trace(EVENTS), trace(events)), 'cold')
        for replacement in (b'', trace(EVENTS) * 2,
                            trace(EVENTS).replace(b'events=11', b'events=10')):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.observe(COLD.replace(trace(EVENTS), replacement), 'cold')
        with self.assertRaises(ValueError):
            self.observe(SEED.replace(trace([]), trace([(3, 9, 1)])), 'seed')

    def test_known_stop_and_export_are_required(self):
        for field in ('host_stop_confirmed', 'group_absent', 'stdout_eof', 'stderr_eof'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.observe(COLD, 'cold', dict(HOST, **{field: False}))
        block = b'AETHER NATIVE BLOCK PASS\n'
        halt = b'NATIVE init halted ticks=20 idle=5 reclaimed=5\n'
        reclaim = terminal(3, 1).splitlines(keepends=True)[1]
        for raw in (COLD.replace(block, b''), COLD + block,
                    COLD.replace(halt + block, block + halt),
                    COLD.replace(reclaim, b'') + reclaim):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.observe(raw, 'cold')


if __name__ == '__main__':
    unittest.main()
