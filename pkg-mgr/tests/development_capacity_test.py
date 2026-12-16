# SPDX-License-Identifier: BSD-2-Clause
"""Arithmetic controls for the proposed development profile. No image or guest."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

import development_bundle_test as fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from development_capacity import Entry, Limits, measure


BASE = (
    Entry('bytecount', '0.1', b'AEDEV001', 1286, ('bytecount',)),
    Entry('wc', '0.8.14', b'AEDEVWC1', 666, ('wc',)),
    Entry('toybox-dev', '0.8.14', b'AEDEVGC1', 18652, ('grep', 'cut')),
)
MAKE = Entry('make', '4.4.1', b'TESTMAKE', 36 * 1024, ('make',))
TABLE = BASE + (MAKE,)


def row(entry, elf, metadata=4096):
    # Four nonempty metadata fields. No package or owner bytes are consumed.
    return (entry.tag, elf, entry.notice, 1, metadata - 3, 1, 1)


THREE = tuple(row(p, n * 1024) for p, n in zip(BASE, (40, 94, 170)))
FOUR = THREE + (row(MAKE, 300 * 1024),)


class Capacity(unittest.TestCase):
    def test_existing_packer_and_logical_alias(self):
        tools = 'a' * 64
        helper = fixtures.DevelopmentBundleTests()
        first = fixtures.executable()
        wc, pair = first + b'wc', first + b'pair'
        raw = fixtures.bundle.pack_development(first, wc, tools, helper.wc_fit(wc, tools),
                                               pair, helper.pair_fit(pair, tools))
        at, rows = 0, []
        while at < len(raw):
            fields = fixtures.bundle.HEADER.unpack_from(raw, at)
            rows.append(fields)
            at += 64 + sum(fields[1:])
        plan = measure(BASE, tuple(rows))
        self.assertEqual(plan.reference_bytes, len(raw))
        self.assertEqual(plan.installed_bytes, len(raw) - 192)
        self.assertEqual(plan.logical_bytes, len(raw) - 192 + len(pair))
        self.assertEqual((plan.cache_pages, plan.list_bytes), (1, 42))
        self.assertEqual(len(plan.imports), 3)

    def test_fourth_and_cold_boot_budgets(self):
        plan = measure(TABLE, FOUR)
        self.assertEqual(plan.cache_pages, 75)
        self.assertEqual(plan.list_bytes, 53)
        self.assertEqual(plan.owner_pages, 46 + 75 + (plan.reference_bytes + 4095) // 4096)
        self.assertEqual(plan.imports[-1].attempts, 87)
        self.assertEqual(plan.imports[-1].batches, 17)
        self.assertEqual(plan.imports[-1].reread_chunks, 170)
        self.assertTrue(plan.imports[-1].fits(9))
        self.assertFalse(plan.imports[-1].fits(10))
        self.assertGreater(sum(item.attempts for item in plan.imports), 96)
        for bad in (-1, True, 97, 0.0):
            with self.assertRaises(ValueError):
                plan.imports[-1].fits(bad)

    def test_count_and_order(self):
        self.assertEqual(len(measure((MAKE,), FOUR[3:]).imports), 1)
        for rows in ((), FOUR[:-1], FOUR + FOUR[:1], FOUR[::-1],
                     FOUR[:3] + (FOUR[2],), FOUR[:3] + ((b'UNKNOWN!', *FOUR[3][1:]),)):
            with self.assertRaises(ValueError):
                measure(TABLE, rows)
        with self.assertRaises(ValueError):
            measure((), ())

    def test_bad_selection(self):
        for delta in (dict(name='wc'), dict(name='wc-candidate'), dict(name='../bad'),
                      dict(tag=BASE[0].tag), dict(tag=b'short'), dict(commands=('grep',)),
                      dict(commands=('make', 'make')), dict(commands=()), dict(version='4\n'),
                      dict(notice=0), dict(notice=True)):
            entry = replace(MAKE, **delta)
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                measure(BASE + (entry,), THREE + (row(entry, 100),))
        for delta in (dict(name='candidate'), dict(commands=('a/b',))):
            entry = replace(MAKE, **delta)
            with self.assertRaises(ValueError):
                measure(BASE + (entry,), THREE + (row(entry, 100),))

    def test_lengths_and_frame(self):
        for i, value in [(1, 63), (2, 13), (3, 0), (3, -1), (3, True),
                         (4, 1 << 32), (4, (1 << 32) - 1), (5, 1.0), (6, 0)]:
            broken = list(FOUR[3])
            broken[i] = value
            with self.subTest(i=i, value=value), self.assertRaises(ValueError):
                measure(TABLE, THREE + (tuple(broken),))
        for fields in (FOUR[3][:-1], FOUR[3] + (1,)):
            with self.assertRaises(ValueError):
                measure(TABLE, THREE + (fields,))

    def test_page_rounding_and_maxima(self):
        entry = replace(MAKE, notice=1024)
        # 320 KiB executable, 352 KiB frame including its 64-byte header.
        fields = row(entry, 320 * 1024, 31 * 1024 - 64)
        plan = measure((entry,), (fields,))
        self.assertEqual((plan.cache_pages, plan.owner_pages), (80, 214))
        self.assertEqual((plan.imports[0].attempts, plan.imports[0].batches), (90, 18))
        for change in ((1, 1), (4, 1)):
            over = list(fields)
            over[change[0]] += change[1]
            with self.assertRaises(ValueError):
                measure((entry,), (tuple(over),))
        with self.assertRaisesRegex(ValueError, 'executable'):
            measure((entry,), (row(entry, 320 * 1024 + 1),))
        partial = measure((entry,), (row(entry, 4097, 3072),))
        self.assertEqual((partial.cache_pages, partial.imports[0].attempts), (2, 5))

    def test_aggregate_and_slots(self):
        table = tuple(Entry('app' + str(i), '1.0', ('TEST000' + str(i)).encode(), 1024,
                            ('x' + str(i), 'y' + str(i))) for i in range(9))
        rows = tuple(row(p, 94 * 1024, 960) for p in table)
        plan = measure(table[:8], rows[:8])
        self.assertEqual(plan.reference_bytes, 768 * 1024)
        with self.assertRaisesRegex(ValueError, 'reference'):
            measure(table[:8], rows[:7] + (row(table[7], 94 * 1024 + 1, 960),))
        with self.assertRaisesRegex(ValueError, 'count'):
            measure(table, rows)
        with self.assertRaisesRegex(ValueError, 'command'):
            measure((replace(table[0], commands=('x0', 'y0', 'z0')), *table[1:8]), rows[:8])

    def test_linked_owner_and_shared_limits(self):
        plan = measure(TABLE, FOUR, stack=16376, runtime=32768, code=135168)
        self.assertEqual((plan.reference_bytes, plan.installed_bytes, plan.logical_bytes),
                         (692604, 692348, 866428))
        self.assertEqual(plan.owner_pages, 291)
        for item, size in [('stack', 16377), ('stack', 0), ('code', 135169), ('runtime', 32769)]:
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, item):
                measure(TABLE, FOUR, **{item: size})
        for delta in (dict(attempts=0), dict(owner_pages=True), dict(copy_bytes=-5),
                      dict(list_bytes=2**32), dict(cache_base=0xb00001)):
            with self.assertRaises(ValueError):
                measure(TABLE, FOUR, Limits(**delta))

    def test_both_windows_at_capacity_and_one_page_guard(self):
        # 320 KiB executable, reference exactly 768 KiB across three records.
        sizes = (320, 200, 200)
        table = tuple(replace(entry, notice=1024) for entry in BASE)
        rows = tuple(row(p, n * 1024, 15 * 1024 - 64) for p, n in zip(table, sizes))
        plan = measure(table, rows, Limits(cache_base=0xac1000, owner_pages=318))
        self.assertEqual((plan.reference_bytes, plan.cache_pages, plan.owner_pages),
                         (786432, 80, 318))
        for limits in (Limits(cache_base=0xac0000), Limits(owner_pages=317)):
            with self.assertRaises(ValueError):
                measure(table, rows, limits)

    def test_fail_closed_accounting(self):
        for limits, reason in [(Limits(cache_base=0x9c0000), 'guard'),
                               (Limits(copy_bytes=272 * 1024), 'copy'),
                               (Limits(owner_pages=208), 'backing'),
                               (Limits(list_bytes=46), 'listing'),
                               (Limits(attempts=80), 'mutation'),
                               (Limits(owner_pages=2500), 'pool')]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                measure(TABLE, FOUR, limits)
        short = replace(MAKE, name='a', version='1', commands=('a',))
        with self.assertRaisesRegex(ValueError, 'progress'):
            measure((short,), FOUR[3:])


if __name__ == '__main__':
    unittest.main(verbosity=2)
