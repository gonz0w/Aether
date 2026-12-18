# SPDX-License-Identifier: BSD-2-Clause
"""Public home runner results, exact child lifecycle and stopped disk continuity."""
import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
runner = importlib.import_module('run-development')


def host(mode):
    return dict(status='complete', terminal='halt', stdout_eof=True, stderr_eof=True,
                host_stop_confirmed=True, group_absent=True, capture_complete=True,
                input_bytes=sum(map(len, runner.CC_INPUTS[mode])))


def uart(mode):
    out = []
    def admit(slot):
        out.append(f'NATIVE MEMORY admitted slot={slot} generation=1 used=1 remaining={639 if slot else 8191}\n'.encode())
    def retire(slot, status, count):
        out.append(f'NATIVE terminal slot={slot} generation=1 kind=1 detail={status}\n'.encode())
        for phase in range(1, 8):
            out.append((f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase={phase} '
                        f'selected={slot if phase == 1 else 10} pages={640 if slot else 8192} '
                        f'reclaimed={count if phase == 7 else count-1}\n').encode())
    admit(0)
    admit(1)
    statuses = []
    for marker in runner.runner_markers(mode):
        if marker.split()[0] in (b'RBUILD', b'RRUN', b'RMISSING', b'RBAD', b'RREBUILD',
                                 b'RREPLACED', b'RFOLLOW', b'RSAVED'):
            statuses.append(int(marker.split()[1]))
            i = len(statuses) + 1
            if marker not in (b'RMISSING 2', b'RBAD 2'):
                admit(i)
            retire(i, statuses[-1], i - 1)
        out.append(marker + b'\n')
    retire(1, 0, len(statuses)+1)
    retire(0, 0, len(statuses)+2)
    out.append((f'AETHER DEVELOPMENT OWNER v=1 requests=80 descendants={len(statuses)} '
                'root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
                f'NATIVE init halted ticks=100 idle=1 reclaimed={len(statuses)+2}\n'
                'AETHER NATIVE BLOCK PASS\n').encode())
    return b''.join(out)


class DevelopmentRunner(unittest.TestCase):
    def test_exact_output_status_and_lifetimes(self):
        for mode, children in [('runner-seed', 7), ('runner-cold', 2)]:
            result = runner.check(uart(mode), mode, host(mode))
            self.assertEqual(result['descendants'], children)
            self.assertEqual(result['reclaims'], children + 2)
            self.assertEqual(runner.check(uart(mode).replace(b'\n', b'\r\n'), mode, host(mode)), result)

    def test_damage_cannot_satisfy_public_results_or_cleanup(self):
        raw = uart('runner-seed')
        for changed in (
                raw.replace(b'RRUN 23', b'RRUN 0'),
                raw.replace(b'NATIVE terminal slot=4', b'NATIVE MEMORY admitted slot=4 generation=1 used=1 remaining=639\nNATIVE terminal slot=4'),
                raw.replace(b'NATIVE MEMORY admitted slot=3 generation=1 used=1 remaining=639\n', b''),
                raw.replace(b'RRUN 23\n', b'').replace(b'NATIVE terminal slot=3', b'RRUN 23\nNATIVE terminal slot=3'),
                raw.replace(b'RBAD 2', b'RBAD 126'),
                raw.replace(b'RUSAGE 64', b'RUSAGE 0'),
                raw.replace(b'RHELP 0 0\n', b''),
                raw.replace(b'RMISSING 2\n', b'RMISSING 2\nRMISSING 2\n'),
                raw.replace(b'RREPLACED 126', b'RREPLACED 23'),
                raw.replace(b'phase=4 selected=10', b'phase=4 selected=6'),
                raw.replace(b'slot=2 generation=1 phase=3', b'slot=2 generation=2 phase=3'),
                raw.replace(b'phase=7 selected=10 pages=640 reclaimed=1',
                            b'phase=7 selected=10 pages=640 reclaimed=0'),
                raw.replace(b'kind=1 detail=23', b'kind=4 detail=23'),
                raw.replace(b'descendants=7', b'descendants=6'),
                raw + b'NATIVE fault slot=2\n',
                raw + b'NATIVE CLEANUP malformed\n',
                raw + b'NATIVE terminal malformed\n',
                raw.replace(b'NATIVE CLEANUP v=1 slot=2 generation=1 phase=4 selected=10 pages=640 reclaimed=0\n', b'')):
            with self.subTest(changed=changed[:80]), self.assertRaises(ValueError):
                runner.check(changed, 'runner-seed', host('runner-seed'))

    def test_every_cleanup_step_is_ordered_and_bound_to_the_slot(self):
        for mode, count in [('runner-seed', 9), ('runner-cold', 4)]:
            lines = uart(mode).splitlines(keepends=True)
            rows = [i for i, line in enumerate(lines) if line.startswith(b'NATIVE CLEANUP ')]
            self.assertEqual(len(rows), 7 * count)
            for i in rows:
                row = lines[i]
                for case, replacement in [
                        ('missing', b''), ('duplicate', row * 2),
                        ('stale', row.replace(b'generation=1', b'generation=2'))]:
                    with self.subTest(mode=mode, line=i, case=case), self.assertRaises(ValueError):
                        runner.check(b''.join(lines[:i] + [replacement] + lines[i+1:]), mode, host(mode))
                swapped = lines.copy()
                swapped[i-1], swapped[i] = swapped[i], swapped[i-1]
                with self.subTest(mode=mode, line=i, case='early'), self.assertRaises(ValueError):
                    runner.check(b''.join(swapped), mode, host(mode))

    def test_consistent_but_impossible_lifetime_cannot_pass(self):
        for mode in runner.RUNNER_STAGES:
            raw = uart(mode)
            for old, new in [
                    (b'slot=2 generation=1', b'slot=2 generation=2'),
                    (b'slot=4 generation=1', b'slot=4 generation=2'),
                    (b'used=1 remaining=639', b'used=1 remaining=638'),
                    (b'used=1 remaining=8191', b'used=0 remaining=8192'),
                    (b'pages=640', b'pages=639'),
                    (b'pages=8192', b'pages=640'),
                    (b'NATIVE init halted', b'other line'),
                    (b'NATIVE init halted', b'NATIVE init halted ticks=1 idle=0 reclaimed=0\nNATIVE init halted')]:
                if old not in raw:
                    self.assertEqual((mode, old), ('runner-cold', b'slot=4 generation=1'))
                    continue
                with self.subTest(mode=mode, old=old, new=new), self.assertRaises(ValueError):
                    runner.check(raw.replace(old, new), mode, host(mode))

    def test_host_completion_and_exact_input_are_required(self):
        for key in ['group_absent', 'capture_complete', 'host_stop_confirmed', 'stdout_eof', 'stderr_eof']:
            with self.subTest(key=key), self.assertRaises(ValueError):
                runner.check(uart('runner-cold'), 'runner-cold', host('runner-cold') | {key: False})
        with self.assertRaises(ValueError):
            runner.check(uart('runner-cold'), 'runner-cold', host('runner-cold') | dict(input_bytes=0))

    def test_fixed_serial_commands_fit_transport(self):
        for mode in runner.RUNNER_STAGES:
            inputs = runner.CC_INPUTS[mode]
            self.assertLess(sum(map(len, inputs)), 1900)
            for line in inputs:
                with self.subTest(mode=mode, line=line):
                    self.assertTrue(line.endswith(b'\r') and len(line) <= 71)

    def test_only_compiler_profile_and_seed_fixture(self):
        args = SimpleNamespace(with_make=False, with_cc=True, fixture=Path('fixture'))
        self.assertEqual(runner.selection(args, 'runner-seed'), 'development-cc')
        self.assertEqual(runner.selection(args, 'runner-cold'), 'development-cc')
        for changed in [dict(with_cc=False), dict(with_make=True)]:
            with self.assertRaises(ValueError):
                runner.selection(SimpleNamespace(**(vars(args) | changed)), 'runner-seed')
        self.assertEqual(runner.selection(SimpleNamespace(**(vars(args) | dict(with_terminal=True))),
                                          'runner-seed'), 'development-cc-terminal')
        self.assertIn('runner-seed', runner.CC_SEEDS)
        self.assertNotIn('runner-cold', runner.CC_SEEDS)
        self.assertFalse(any(b'pkg import' in s for s in runner.CC_INPUTS['runner-seed']))

    def test_combined_cold_dispatch_requires_the_checked_runner_seed(self):
        class SnapshotReached(Exception):
            pass

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            session = root / 'session'
            session.mkdir(mode=0o700)
            latest = session / 'boot-1'
            latest.mkdir()
            disk = session / 'native-namespace.raw'
            disk.write_bytes(b'disk')
            image = root / 'image'
            image.mkdir()
            (image / 'envelope.bin').write_bytes(b'AENFS018')
            qemu = root / 'qemu'
            qemu.write_bytes(b'tool')
            report = dict(iso_sha256='a'*64, envelope_sha256='c'*64)
            args = SimpleNamespace(session=session, check='runner-cold', fixture=None,
                                   qemu=qemu)
            raw = b'AETHER TTY SESSION v=1\n' + uart('runner-seed')
            observed = runner.check_combined(raw, 'runner-seed', host('runner-seed'))
            prior = dict(mode='runner-seed', role='development-cc-terminal', status='passed',
                         iso='a'*64, disk=runner.boot.identity(disk), after='b'*64,
                         observed=observed, transport=host('runner-seed'))
            version = runner.boot.read_json(runner.ROOT / 'boot/dependencies.json')['qemu']
            cases = [('matching', prior)]
            for key, value in [('mode', 'local-cold'), ('status', 'failed'),
                               ('iso', 'd'*64), ('disk', [0, 0])]:
                cases.append((key, prior | {key: value}))
            for key, value in [('reclaims', 8), ('descendants', 6), ('last_status', 23),
                               ('output', 'wrong'), ('mode_cleanup', 1), ('clean_halt', False)]:
                cases.append((key, prior | dict(observed=prior['observed'] | {key: value})))
            cases.append(('missing detail', prior | dict(observed={k: v for k, v in observed.items()
                                                                   if k != 'mode_cleanup'})))
            cases.append(('stale latest', prior))
            for key in ('group_absent', 'capture_complete', 'host_stop_confirmed', 'stdout_eof', 'stderr_eof'):
                cases.append((key, prior | dict(transport=prior['transport'] | {key: False})))
            for name, previous in cases:
                with self.subTest(name=name):
                    encoded = json.dumps(previous).encode()
                    (session / 'export.json').write_bytes(encoded)
                    (latest / 'result.json').write_bytes(b'{}' if name == 'stale latest' else encoded)
                    with patch.object(runner.boot, 'checked', side_effect=lambda path, pin: path), \
                            patch.object(runner.subprocess, 'check_output',
                                         return_value=('QEMU emulator version ' + version).encode()), \
                            patch.object(runner.boot, 'written_native_media_snapshot',
                                         side_effect=SnapshotReached) as snap, \
                            patch.object(runner, 'capture') as capture:
                        with self.assertRaises(SnapshotReached if name == 'matching' else ValueError):
                            runner.run_selected(args, image, report, None, 'development-cc-terminal')
                        if name == 'matching':
                            snap.assert_called_once_with(disk, 'b'*64)
                        else:
                            snap.assert_not_called()
                        capture.assert_not_called()
                    self.assertEqual((session / 'export.json').read_bytes(), encoded)
                    self.assertEqual(disk.read_bytes(), b'disk')
                    self.assertFalse((session / 'boot-2').exists())

    def test_cold_requires_passed_matching_writer_and_known_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = Path(folder).resolve() / 'disk'
            disk.write_bytes(b'disk')
            report = dict(iso_sha256='a'*64)
            prior = dict(mode='runner-seed', status='passed', iso='a'*64,
                         disk=runner.boot.identity(disk), after='b'*64,
                         observed=runner.check(uart('runner-seed'), 'runner-seed', host('runner-seed')),
                         transport=host('runner-seed'))
            with patch.object(runner.boot, 'written_native_media_snapshot', return_value={'sha256':'b'*64}) as snap:
                runner.runner_continuity(prior, report, disk)
                snap.assert_called_once_with(disk, 'b'*64)
                for name, value in [('mode','runner-cold'), ('status','failed'), ('iso','c'*64), ('disk',[0,0])]:
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        runner.runner_continuity(prior | {name:value}, report, disk)
                bad = copy.deepcopy(prior)
                bad['transport']['group_absent'] = False
                with self.assertRaises(ValueError):
                    runner.runner_continuity(bad, report, disk)


if __name__ == '__main__':
    unittest.main()
