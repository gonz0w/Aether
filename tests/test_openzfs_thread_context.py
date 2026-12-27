# SPDX-License-Identifier: BSD-2-Clause
"""Check the source runtime and the sealed v3 detach guard form.

From the repository root, run
python3 -B -m unittest discover -s tests -p test_openzfs_thread_context.py
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from openzfs_failure import instrument_backend

BACKEND = (ROOT / 'userland/experiments/native-service-runtime/backend.c').read_text()
DECLARATION = 'enum { reserved_workers = 1, allow_detach = 1 };\n'
GUARD = 'given->_a_detach > allow_detach)'


class ThreadContext(unittest.TestCase):
    def test_stage_six_preserves_both_detach_guards(self):
        for limit in ('allow_detach', '1'):
            with self.subTest(limit=limit):
                source = BACKEND
                if limit == '1':
                    source = source.replace(DECLARATION, '').replace('allow_detach', '1')
                    source = source.replace('mapping_cap()', 'memory_cap')
                cap = 'memory_cap' if limit == '1' else 'mapping_cap()'
                marked, rows = instrument_backend(source)
                self.assertIn(f'given->_a_detach > {limit})\n'
                              '            return thread_denial(6, ENOTSUP, 0);', marked)
                self.assertEqual(marked.count('thread_denial(6,'), 1)
                for stage in range(15, 18):
                    self.assertIn(f'thread_result({stage}, memtrap(0x2200{stage - 14}, {cap},', marked)
                self.assertEqual([row['site'] for row in rows], [*range(96, 105), 120])

    def test_reject_changed_missing_and_ambiguous_limits(self):
        for old, new in ((DECLARATION, ''), (DECLARATION, DECLARATION * 2),
                         ('allow_detach = 1', 'allow_detach = 2'),
                         (GUARD, 'given->_a_detach > 1)'), (GUARD, 'given->_a_detach > 2)'),
                         ('mapping_cap()', 'memory_cap'),
                         (GUARD, 'given->_a_detach > 1) || ' + GUARD)):
            with self.subTest(new=new), self.assertRaises(ValueError):
                instrument_backend(BACKEND.replace(old, new))
