# SPDX-License-Identifier: BSD-2-Clause
"""Host refusal controls for installed desktop serial capacity checks."""
import importlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import desktop_capacity as capacity


def inventory(label, names):
    return [label + b' BEGIN', b'AETHER-ZSH> pkg list; print "' + label + b' $?"',
            *names, label + b' 0']


def transcript(stage):
    lines = [b'CAPACITY ' + stage.encode()]
    if stage == 'seed':
        lines += inventory(b'BASE', []) + [b'installed bytecount 0.1', b'IMPORT 0', b'SAVED 0']
    lines += [b'verified bytecount 0.1', b'CATALOG 0']
    for marker in capacity.outcomes(stage):
        if marker == b'LIST 0':
            names = {'half': range(1, 5), 'cold': range(2, 10)}.get(stage, range(1, 9))
            lines += [capacity.CATALOG, *[b'slot%d local' % n for n in names]]
        if marker == b'FULL 1':
            lines.append(b'pkg:50: no space left on device: /dev/pkg/install/slot9')
        lines.append(b'ABSENT 1' if marker == b'ABSENT' else marker)
    names = {'seed': range(1, 2), 'half': range(1, 5), 'full': range(1, 9),
             'free': range(2, 10), 'cold': range(2, 10)}[stage]
    lines += inventory(b'FINAL', [capacity.CATALOG, *[b'slot%d local' % n for n in names]])
    lines += [b'keep my notes', b'NOTE 0', b'verified bytecount 0.1', b'PRESERVED 0', b'workdir', b'PREF 0']
    return b'\r\n'.join(lines) + b'\r\n'


class DesktopCapacity(unittest.TestCase):
    def test_five_stage_expectations(self):
        for stage, count in zip(capacity.STAGES, (1, 4, 8, 8, 8)):
            with self.subTest(stage=stage):
                self.assertEqual(capacity.check(transcript(stage), stage)['local_count'], count)

    def test_real_probe_and_input_limits(self):
        sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
        driver = importlib.import_module('run-development')
        for stage in capacity.STAGES:
            commands = capacity.commands(stage, driver.quoted_source, b'print CLOCK\r')
            self.assertTrue(all(command.endswith(b'\r') and len(command) <= 70 for command in commands))
            self.assertNotIn(b'exit 0\r', commands)
            self.assertFalse(any(b'--read' in line or b'--create' in line for line in commands))
            self.assertIn(b'pkg run slot', b''.join(commands))
            self.assertLess(sum(map(len, commands)), 2300)
        seed = capacity.commands('seed', driver.quoted_source, b'print CLOCK\r')
        self.assertLess(seed.index(b'pkg list; print "BASE $?"\r'),
                        seed.index(b'pkg import; print "IMPORT $?"\r'))
        self.assertIn(b'pkg run slot1 < notes > limit; print "FILL $?"\r', seed)

    def test_cold_boot_cannot_rewrite_home(self):
        for stage in capacity.STAGES[1:]:
            lines = capacity.commands(stage, lambda _: self.fail('unexpected source rewrite'), b'print CLOCK\r')
            self.assertFalse(any(token in line for line in lines
                                 for token in (b'pkg import', b'> notes', b'> check.c', b'> limit', b'> desktop-prompt')))

    def test_nonempty_initial_local_inventory(self):
        raw = transcript('seed').replace(b'BASE 0', b'stale local\r\nBASE 0')
        with self.assertRaisesRegex(ValueError, 'BASE package membership'):
            capacity.check(raw, 'seed')

    def test_failed_import(self):
        with self.assertRaisesRegex(ValueError, 'IMPORT'):
            capacity.check(transcript('seed').replace(b'IMPORT 0', b'IMPORT 1'), 'seed')

    def test_catalog_loss(self):
        head, tail = transcript('half').split(b'FINAL BEGIN', 1)
        raw = head + b'FINAL BEGIN' + tail.replace(b'bytecount 0.1\r\n', b'', 1)
        with self.assertRaisesRegex(ValueError, 'FINAL package membership'):
            capacity.check(raw, 'half')

    def test_unrecognized_inventory_row(self):
        raw = transcript('half').replace(b'FINAL 0', b'other unknown\r\nFINAL 0')
        with self.assertRaisesRegex(ValueError, 'FINAL package membership'):
            capacity.check(raw, 'half')

    def test_pending_local_does_not_replace_installed(self):
        raw = transcript('full').replace(b'slot8 local', b'slot8 pending')
        with self.assertRaises(ValueError):
            capacity.check(raw, 'full')

    def test_failed_refusal(self):
        for raw in (transcript('full').replace(b'FULL 1', b'FULL 0'),
                    transcript('full').replace(b'no space left on device', b'input/output error'),
                    transcript('full') + b'installed slot9 local\r\n'):
            with self.subTest(raw=raw[-40:]), self.assertRaises(ValueError):
                capacity.check(raw, 'full')

    def test_extra_read_or_wrong_order(self):
        raw = transcript('cold')
        for changed in (raw + b'READ 0\r\n', raw.replace(b'READ 0', b'READ 1'),
                        raw.replace(b'READ 0', b'READ 0\r\nABSENT 1')):
            with self.assertRaises(ValueError):
                capacity.check(changed, 'cold')

    def test_missing_slot_reuse(self):
        raw = transcript('free').replace(b'installed slot9 local', b'no new package')
        with self.assertRaises(ValueError):
            capacity.check(raw, 'free')

    def test_fixed_rtc_on_each_open(self):
        sample = b"UTC 1791290050\r\n"
        for elapsed in (10, 12):
            self.assertEqual(capacity.boot_time(sample, elapsed), 1791290050)
        for raw, elapsed in ((b'', 11), (sample * 2, 11), (sample, 5),
                             (b'UTC 1798613179\n', 11), (b'UTC 1791290030\n', 11),
                             (sample, 180), (sample, -1)):
            with self.subTest(raw=raw, elapsed=elapsed), self.assertRaises(ValueError):
                capacity.boot_time(raw, elapsed)

    def test_installed_session(self):
        def close(slot, reclaimed):
            rows = [f'NATIVE terminal slot={slot} generation=1 kind=1 detail=0']
            for phase in range(1, 8):
                rows.append(f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase={phase} '
                            f'selected={slot if phase == 1 else 10} pages={640 if slot else 16384} '
                            f'reclaimed={reclaimed + (phase == 7)}')
            return ('\n'.join(rows) + '\n').encode()

        admission = (b'NATIVE MEMORY admitted slot=0 generation=1 used=1344 remaining=15040\n'
                     b'AETHER TTY SESSION v=1\n'
                     b'NATIVE MEMORY admitted slot=1 generation=1 used=326 remaining=314\n')
        child = b'NATIVE MEMORY admitted slot=2 generation=1 used=76 remaining=564\n'
        raw = (admission + transcript('cold').replace(b'READ 0', child + close(2, 0) + b'READ 0')
               + close(1, 1) + close(0, 2)
               + b'AETHER DEVELOPMENT OWNER v=1 requests=1 descendants=1 root_status=0 '
                 b'pipe_cleanup=0 mode_cleanup=0\n'
                 b'NATIVE init halted ticks=4000 idle=2000 reclaimed=3\nAETHER NATIVE BLOCK PASS\n')
        self.assertEqual(capacity.session(raw, 'cold')['reclaims'], 3)
        for marker in (b'workdir', b'phase=6', b'pages=16384', b'kind=1', b'reclaimed=3',
                       b'AETHER NATIVE BLOCK PASS', b'remaining=15040'):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                capacity.session(raw.replace(marker, b'broken', 1), 'cold')

    def test_wrong_stage(self):
        with self.assertRaisesRegex(ValueError, 'CAPACITY'):
            capacity.check(transcript('half'), 'full')
        with self.assertRaisesRegex(ValueError, 'unknown'):
            capacity.commands('missing', lambda _: (), b'CLOCK\r')


if __name__ == '__main__':
    unittest.main()
