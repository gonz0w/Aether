# SPDX-License-Identifier: BSD-2-Clause
"""Offline accounting for the fixed base development first-boot workload."""
import importlib
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
dev = importlib.import_module('run-development')
require = dev.require
ADMIT = re.compile(rb'(?m)^NATIVE MEMORY admitted slot=(\d+) generation=1 used=(\d+) remaining=(\d+)\n')
# The first three forked children exit without a successful exec admission.
CHILDREN = ((b'BADFLAG', 127), (b'NOSTDIN', 126), (b'NOFILE', 1),
            (b'SOURCES', 0), (b'RUN', 0), (b'LINES', 0), (b'EMPTY', 0), (b'RUN', 0))


def resources(raw, receipt):
    """Consume trusted paired local artifacts off-line. Never return trace content."""
    t = receipt['transport']
    require(re.fullmatch(r'[0-9a-f]{64}', receipt.get('after', '')), 'missing stopped disk digest')
    require(receipt['mode'] == 'first' and t['terminal'] == 'halt'
            and t['stdout_eof'] and t['stderr_eof'] and not t['capture_overflow']
            and t['input_bytes'] == sum(map(len, dev.FIRST)), 'incomplete first boot')
    require(b'AETHER PANIC:' not in raw, 'unexpected panic')
    dev.check(raw, 'first', t)
    stages = t['input_stages']
    prompts = [m.start() for m in re.finditer(re.escape(dev.PROMPT), raw)]
    require(len(prompts) == len(stages) == len(dev.FIRST)
            and prompts == [s['prompt_offset'] for s in stages], 'prompt sequence differs')
    for offset, stage, command in zip(prompts, stages, dev.FIRST):
        require(stage['uart_offset'] == offset + len(dev.PROMPT)
                and stage['accepted_bytes'] == stage['input_bytes'] == len(command),
                'incomplete input')
    return account(raw.replace(b'\r', b''))


def account(raw):
    prompts = [m.start() for m in re.finditer(re.escape(dev.PROMPT), raw)]
    require(len(prompts) == len(dev.FIRST), 'ambiguous prompts')
    roots = list(ADMIT.finditer(raw[:prompts[0]]))
    require([m[1] for m in roots] == [b'0', b'1'], 'missing initial admissions')
    results = list(range(len(CHILDREN)))
    refusals = results[:3]
    positions = {}
    counts = []
    previous = -1
    for child, (label, status) in enumerate(CHILDREN):
        index = next(i for i, cmd in enumerate(dev.FIRST) if i > previous and
                     b'print "' + label + b' $?"' in cmd)
        previous = index
        begin, end = prompts[index], prompts[index + 1]
        part = raw[begin:end]
        marker = b'\n' + label + b' %d\n' % status
        terminal = b'NATIVE terminal slot=%d generation=1 kind=1 detail=%d\n' % (child + 2, status)
        require(part.count(marker) == 1 and part.count(terminal) == 1
                and part.count(b'NATIVE CLEANUP') == 7 and part.count(b'NATIVE terminal') == 1
                and part.index(terminal) < part.index(marker), 'child result mismatch')
        command = dev.FIRST[index][:-1]
        require(command in part and part.index(command) < part.index(terminal), 'wrong command')
        admissions = list(ADMIT.finditer(part))
        require(len(admissions) == int(child not in refusals), 'unexpected admission')
        if admissions:
            admit = admissions[0]
            require(int(admit[1]) == child + 2 and part.index(command) < admit.start(),
                    'command admission mismatch')
            if label == b'RUN':
                require(part.count(b'\n6\n') == 1 and admit.end() <= part.index(b'\n6\n') + 1
                        and part.index(b'\n6\n') < part.index(terminal), 'bytecount result mismatch')
                counts.append(int(admit[2]))
        positions[child] = begin + part.index(marker) + 1

    dev.check_serial_children(raw, results, refusals, [s for _, s in CHILDREN],
                              positions, prompts[-1])
    return dict(engine_admission_records=int(roots[0][2]), shell_admission_records=int(roots[1][2]),
                bytecount_admission_records=counts, refused_without_exec=len(refusals),
                child_reclaims=len(results), final_reclaims=len(results) + len(roots))


def example():
    rows = []

    def admit(slot, used):
        remaining = (8192 if slot == 0 else 640) - used
        rows.append(f'NATIVE MEMORY admitted slot={slot} generation=1 used={used} remaining={remaining}\n'.encode())

    def retire(slot, status, prior):
        rows.append(f'NATIVE terminal slot={slot} generation=1 kind=1 detail={status}\n'.encode())
        for phase in range(1, 8):
            rows.append((f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase={phase} '
                         f'selected={slot if phase == 1 else 10} pages={640 if slot else 8192} '
                         f'reclaimed={prior + (phase == 7)}\n').encode())

    admit(0, 100)
    admit(1, 20)
    child = 0
    for command in dev.FIRST:
        rows.extend((dev.PROMPT, command[:-1], b'\n'))
        if child == len(CHILDREN):
            continue
        label, status = CHILDREN[child]
        if b'print "' + label + b' $?"' not in command:
            continue
        if not status:
            admit(child + 2, child + 1)
        if command == dev.RUN:
            rows.append(b'6\n')
        retire(child + 2, status, child)
        rows.append(label + b' %d\n' % status)
        child += 1
    retire(1, 0, 8)
    retire(0, 0, 9)
    rows.append(b'AETHER DEVELOPMENT OWNER v=1 requests=1 descendants=8 root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
                b'NATIVE init halted ticks=30 idle=2 reclaimed=10\nAETHER NATIVE BLOCK PASS\n')
    return b''.join(rows)


class ResourceTests(unittest.TestCase):
    def test_attempt_without_export_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'stopped disk'):
            resources(example(), dict(transport={}))

    def test_repeated_commands_are_independent(self):
        self.assertEqual(account(example()), dict(engine_admission_records=100, shell_admission_records=20,
                                                 bytecount_admission_records=[5, 8], refused_without_exec=3,
                                                 child_reclaims=8, final_reclaims=10))

    def test_bad_accounting_is_rejected(self):
        raw = example()
        for old, new in [(b'used=5 ', b'used=7 '), (b'phase=5', b'phase=6'),
                         (b'slot=6 generation=1', b'slot=6 generation=2'),
                         (b'RUN 0', b'RUN 1'), (b'\n6\n', b'\n7\n'),
                         (b'reclaimed=10\nAETHER NATIVE', b'reclaimed=9\nAETHER NATIVE'),
                         (b'BADFLAG 127', b'BADFLAG 1'), (dev.PROMPT, b'')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                account(raw.replace(old, new, 1))
