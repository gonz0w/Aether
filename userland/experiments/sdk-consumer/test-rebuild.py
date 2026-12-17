#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Read-only SDK plan consumer controls and optional pinned real-root cases."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('sdk_rebuild', HERE / 'check-rebuild.py')
consumer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(consumer)
PINS = ('a' * 64, 'b' * 64, 'c' * 64)


def report(changed=True):
    lines = ['format\tsdk-rebuild-plan-v1', 'sdk-installed\t' + PINS[0],
             'sdk-candidate\t' + (PINS[1] if changed else PINS[0]),
             'candidate-profile\t' + PINS[2], 'world\t' + 'd' * 64,
             'record\taether-musl-sdk\t' + PINS[0],
             'record\tapp\t' + 'e' * 64, 'record\tleaf\t' + 'f' * 64,
             'record\tunrelated\t' + '0' * 64]
    if changed:
        lines.extend(['requalify\tapp\ttransitive\t' + 'e' * 64,
                      'requalify\tleaf\tdirect\t' + 'f' * 64])
    return ('\n'.join(lines) + '\n').encode()


class PlanConsumer(unittest.TestCase):
    def test_complete_selection_and_unchanged(self):
        plan = consumer.parse_plan(report(), PINS)
        self.assertEqual([(r['name'], r['action']) for r in plan['consumers']],
                         [('app', 'transitive'), ('leaf', 'direct'), ('unrelated', 'unchanged')])
        same = consumer.parse_plan(report(False), (PINS[0], PINS[0], PINS[2]))
        self.assertTrue(all(r['action'] == 'unchanged' for r in same['consumers']))

    def test_invalid_or_incomplete_reports(self):
        data = report()
        cases = [data[:-1], data + b'\n', data.replace(b'world', b'world\r'),
                 data.replace(b'sdk-rebuild-plan-v1', b'sdk-rebuild-plan-v2'),
                 data.replace(PINS[1].encode(), b'9' * 64),
                 data.replace(b'leaf\tdirect', b'leaf\tunknown'),
                 data.replace(b'leaf\tdirect\t' + b'f' * 64, b'leaf\tdirect\t' + b'e' * 64),
                 data.replace(b'requalify\tapp', b'requalify\tabsent'),
                 data + data.splitlines(keepends=True)[-1],
                 data.replace(b'record\tapp', b'record\t../app'),
                 data.replace(b'record\tapp\t' + b'e' * 64 + b'\n', b''),
                 data.replace(b'record\taether-musl-sdk\t' + b'a' * 64 + b'\n', b'')]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    consumer.parse_plan(payload, PINS)
        with self.assertRaises(ValueError):
            consumer.parse_plan(report(False) + b'requalify\tleaf\tdirect\t' + b'f' * 64 + b'\n',
                                (PINS[0], PINS[0], PINS[2]))

    def run_fake(self, status=0, output=None, error=b'', exception=None):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name).resolve()
        installed, candidate = root / 'installed', root / 'candidate'
        installed.mkdir()
        candidate.mkdir()
        evidence = root / 'evidence'

        def run(command, stdout, stderr):
            stdout.write(report() if output is None else output)
            stderr.write(error)
            if exception:
                raise exception
            return status

        with patch.object(consumer, 'run_planner', side_effect=run):
            result = consumer.check(installed, candidate, PINS, evidence)
        return result, json.loads((evidence / 'summary.json').read_bytes()), evidence

    def test_success_receipt(self):
        status, receipt, evidence = self.run_fake()
        self.assertEqual(status, 0)
        self.assertEqual(receipt['status'], 'complete')
        self.assertEqual(receipt['stdout_sha256'], hashlib.sha256(report()).hexdigest())
        self.assertEqual(receipt['plan']['consumers'][1]['action'], 'direct')
        self.assertEqual((evidence / 'planner.tsv').read_bytes(), report())

    def test_failed_process_discards_plausible_output(self):
        for status in (1, 64):
            result, receipt, _ = self.run_fake(status=status, error=b'sdk-plan-error: stale SDK binding\n')
            self.assertEqual(result, 1)
            self.assertEqual(receipt['status'], 'incomplete')
            self.assertNotIn('plan', receipt)
            self.assertIn('stale SDK binding', receipt['diagnostic'])
        _, receipt, _ = self.run_fake(output=b'incomplete\n')
        self.assertNotIn('plan', receipt)
        _, receipt, _ = self.run_fake(error=b'unexpected error\n')
        self.assertNotIn('plan', receipt)
        _, receipt, _ = self.run_fake(exception=subprocess.TimeoutExpired(['sh'], 180))
        self.assertNotIn('plan', receipt)

    def test_evidence_is_new_and_outside_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            installed, candidate = root / 'installed', root / 'candidate'
            installed.mkdir()
            candidate.mkdir()
            for evidence in (installed / 'new', candidate / 'new', root):
                with patch.object(consumer, 'run_planner') as run:
                    with self.assertRaises(ValueError):
                        consumer.check(installed, candidate, PINS, evidence)
                    run.assert_not_called()

    def test_timeout_cleans_the_known_group(self):
        child = unittest.mock.Mock(pid=43210)
        child.wait.side_effect = [subprocess.TimeoutExpired(['/bin/sh'], 180), 0]
        with patch.object(consumer.subprocess, 'Popen', return_value=child), \
                patch.object(consumer.os, 'killpg', side_effect=[
                    None, None, ProcessLookupError, ProcessLookupError]) as signal_group:
            with self.assertRaises(subprocess.TimeoutExpired):
                consumer.run_planner(['/bin/sh'], None, None)
        self.assertEqual(signal_group.call_args_list[1].args,
                         (43210, consumer.signal.SIGKILL))
        self.assertEqual(child.wait.call_args_list[-1].kwargs, dict(timeout=5))

    def test_actual_process_group_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with (root / 'stdout').open('wb') as output, (root / 'stderr').open('wb') as error:
                status = consumer.run_planner(['/bin/sh', '-c', 'printf done'], output, error)
            self.assertEqual(status, 0)
            self.assertEqual((root / 'stdout').read_bytes(), b'done')


@unittest.skipUnless(os.environ.get('AETHER_SDK_REBUILD_CASES'), 'requires pinned real SDK roots')
class ActualSdk(unittest.TestCase):
    def test_pinned_roots(self):
        cases = json.loads(Path(os.environ['AETHER_SDK_REBUILD_CASES']).read_bytes())
        def snapshot(root):
            result = {}
            for path in sorted([root, *root.rglob('*')]):
                info = path.lstat()
                value = (consumer.digest(path) if stat.S_ISREG(info.st_mode) else
                         os.readlink(path) if stat.S_ISLNK(info.st_mode) else None)
                result[str(path.relative_to(root))] = (stat.S_IFMT(info.st_mode),
                                                       stat.S_IMODE(info.st_mode), value)
            return result

        roots = {Path(case[key]) for case in cases for key in ('installed', 'candidate')}
        before = {str(root): snapshot(root) for root in roots}
        for case in cases:
            with self.subTest(case=case['name']):
                args = [sys.executable, '-B', str(HERE / 'check-rebuild.py'), case['installed'],
                        case['candidate'], *case['pins'], case['evidence']]
                result = subprocess.run(args, capture_output=True, timeout=180)
                self.assertEqual(result.returncode, case['status'], result.stderr)
                receipt = json.loads((Path(case['evidence']) / 'summary.json').read_bytes())
                if case['status'] == 0:
                    self.assertEqual(result.stdout, (Path(case['evidence']) / 'planner.tsv').read_bytes())
                    self.assertEqual({r['name']: r['action'] for r in receipt['plan']['consumers']},
                                     case['consumers'])
                else:
                    self.assertEqual(result.stdout, b'')
                    self.assertNotIn('plan', receipt)
                    self.assertIn(case['diagnostic'], receipt['diagnostic'])
        self.assertEqual({str(root): snapshot(root) for root in roots}, before)


if __name__ == '__main__':
    unittest.main()
