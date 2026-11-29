# SPDX-License-Identifier: BSD-2-Clause
"""Package query result, trace and stopped-media continuation controls."""
import hashlib
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
TRIAL = runpy.run_path(str(SCRIPTS / 'run-package-query.py'))
import openzfs_namespace as namespace
HOST = dict(status='complete', terminal='halt', host_stop_confirmed=True, group_absent=True,
            stdout_eof=True, stderr_eof=True, capture_complete=True, input_bytes=0)


def image(role):
    phase = TRIAL['ROLES'].index(role) + 1
    return dict(status='prepared', role='query-' + role, package_query=dict(
        phase=phase, seed_mutations={1: 78, 2: 75, 3: 0, 4: 0}[phase],
        tool_bytes=[270264, 208088], reference_sha256='a' * 64, input_set_sha256='b' * 64))


def terminal(slot, generation):
    return (f'NATIVE terminal slot={slot} generation={generation} kind=1 detail=0\n'
            f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase=7 '
            'selected=6 pages=640 reclaimed=1\n').encode()


def trace(events):
    encoded = bytes(value for event in events for value in event).hex()
    return f'AETHER QUERY TRACE v=1 events={len(events)} data={encoded}\n'.encode()


def result(role):
    seed = role.startswith('seed-')
    terms = []
    events = [] if seed else [(3, 9, 1)]
    if not seed:
        for index, executable in enumerate([6] * 3 + [7] * 13 + [8] * 13):
            slot, generation = 2 + index % 4, 1 + index // 4
            pid = generation * 7 + slot + 1
            terms.append((slot, generation))
            events.extend([(1, 9, pid), (2, pid, executable), (4, 9, pid)])
        terms.append((1, 1))
    terms.append((0, 1))
    meta = image(role)['package_query']
    raw = b'' if seed else TRIAL['OUTPUTS'][role]
    raw += b''.join(terminal(*term) for term in terms) + trace(events)
    raw += (f'AETHER QUERY OWNER v=1 role={"seed" if seed else "cold"} requests=200 '
            f'mutations={meta["seed_mutations"]} root_status={"unused" if seed else "0"} '
            f'descendants={0 if seed else 29} view_verified={0 if seed else 1} '
            'pipe_cleanup=0 mode_cleanup=0\n').encode()
    raw += f'NATIVE init halted ticks=20 idle=5 reclaimed={len(terms)}\nAETHER NATIVE BLOCK PASS\n'.encode()
    return raw, events


class QueryRun(unittest.TestCase):
    def observe(self, raw, role, host=HOST):
        return TRIAL['observe'](raw, host, role, image_record=image(role))

    def test_exact_two_writers_and_two_views(self):
        for role in TRIAL['ROLES']:
            with self.subTest(role=role):
                raw, _ = result(role)
                observed = self.observe(raw, role)
                self.assertEqual(observed['mutations'], image(role)['package_query']['seed_mutations'])
                self.assertEqual(observed['exec_counts'], dict(shell=0, awk=0, toybox=0) if role.startswith('seed-')
                                 else dict(shell=3, awk=13, toybox=13))
                if not role.startswith('seed-'):
                    self.assertEqual(observed['output_hex'], TRIAL['OUTPUTS'][role].hex())
                    self.observe(raw.replace(b'\n', b'\r\n'), role)

    def test_rejects_broken_output_cleanup_budget_and_capture(self):
        raw, events = result('files')
        for changed in (raw.replace(b'0755', b'0644'), raw.replace(b'pipe_cleanup=0', b'pipe_cleanup=1'),
                        raw.replace(b'kind=1 detail=0', b'kind=1 detail=1', 1),
                        raw.replace(b'reclaimed=31', b'reclaimed=30'),
                        raw.replace(b'requests=200', b'requests=257'),
                        raw.replace(b'view_verified=1', b'view_verified=0'),
                        raw.replace(b'mutations=0', b'mutations=1'),
                        raw + b'AETHER NATIVE BLOCK PASS\n',
                        raw.replace(b'NATIVE CLEANUP v=1 slot=2 generation=1', b'NO CLEANUP', 1),
                        raw.replace(trace(events), trace(events[:-1])),
                        raw.replace(trace(events), trace([(3, 9, 2)] + events[1:]))):
            with self.subTest(changed=hashlib.sha256(changed).hexdigest()), self.assertRaises(ValueError):
                self.observe(changed, 'files')
        for field in ('host_stop_confirmed', 'group_absent', 'stdout_eof', 'stderr_eof', 'capture_complete'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.observe(raw, 'files', dict(HOST, **{field: False}))

    def test_tool_cannot_create_a_child_or_regain_shell(self):
        raw, events = result('list')
        # First awk is the fourth executable. It has already changed role.
        index = next(i for i, event in enumerate(events) if event[0] == 2 and event[2] == 7)
        for forged in ((1, events[index][1], 100), (2, events[index][1], 6), (3, events[index][1], 2)):
            changed = events[:index + 1] + [forged] + events[index + 1:]
            with self.subTest(forged=forged), self.assertRaises(ValueError):
                self.observe(raw.replace(trace(events), trace(changed)), 'list')

    def test_media_continuation_and_independent_sparse_copies(self):
        recipe = TRIAL['trial'].recipe
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory).resolve()
            disk = session / 'native-namespace.raw'
            inner = b'header' + bytes(4096) + b'tail'
            guard = bytes([165]) * 4096
            data = guard + inner + guard
            disk.write_bytes(data)
            expected = hashlib.sha256(data).hexdigest()
            previous = dict(status='passed', role='seed-second', observed=dict(
                role='seed-second', input_set_sha256='b' * 64, export='confirmed'),
                transport=HOST, disk_identity=recipe.identity(disk), disk_after=dict(sha256=expected))
            stage2 = session / 'seed-second'
            stage2.mkdir()
            (stage2 / 'result.json').write_text(json.dumps(previous))
            with patch.object(recipe, 'FIXTURE_BYTES', len(inner)), patch.object(namespace, 'FIXTURE_BYTES', len(inner)):
                targets = []
                for role in ('list', 'files'):
                    stage = session / role
                    stage.mkdir()
                    target, before = TRIAL['prepare_media'](SimpleNamespace(role=role), session, stage, image(role))
                    self.assertEqual(before['sha256'], expected)
                    self.assertEqual(before['bytes'], len(inner) + 8192)
                    self.assertTrue(before['outside_region_canaries_match'])
                    self.assertTrue(before['sealed_identity_match'])
                    self.assertEqual(target.read_bytes(), data)
                    targets.append(target)
                targets[0].write_bytes(b'changed cold media')
                self.assertEqual(disk.read_bytes(), data)
                self.assertEqual(targets[1].read_bytes(), data)
                previous['transport'] = dict(HOST, host_stop_confirmed=False)
                (stage2 / 'result.json').write_text(json.dumps(previous))
                with self.assertRaisesRegex(ValueError, 'successful stopped writer'):
                    TRIAL['prepare_media'](SimpleNamespace(role='files'), session, session / 'extra', image('files'))

    def test_whole_media_copy_rejects_size_guard_and_digest_changes(self):
        recipe = TRIAL['trial'].recipe
        inner = b'written bytes' + bytes(4096)
        guard = bytes([165]) * 4096
        valid = guard + inner + guard
        cases = {
            'short': valid[:-1],
            'oversize': valid + b'x',
            'leading-guard': b'x' + valid[1:],
            'trailing-guard': valid[:-1] + b'x',
            'digest': valid,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with patch.object(recipe, 'FIXTURE_BYTES', len(inner)), patch.object(namespace, 'FIXTURE_BYTES', len(inner)):
                for name, data in cases.items():
                    with self.subTest(name=name):
                        source = root / (name + '-source')
                        target = root / (name + '-copy')
                        source.write_bytes(data)
                        expected = 'f' * 64 if name == 'digest' else hashlib.sha256(data).hexdigest()
                        with self.assertRaises(ValueError):
                            TRIAL['copy_stopped_disk'](source, target, expected)
                        self.assertEqual(source.read_bytes(), data)
                        if name in ('short', 'oversize'):
                            self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main()
