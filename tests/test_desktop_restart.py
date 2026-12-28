# SPDX-License-Identifier: BSD-2-Clause
"""Controls for the single installed, same-session manager replacement."""
import unittest

from desktop_vm.restart import check_admissions, check_lifecycle, check_spending, check_strip, check_xids, focus_ready, read_xids, xid_row_ready


class RestartEvidence(unittest.TestCase):
    def setUp(self):
        self.admissions = [(i, 1) for i in (0, 1, 1, 8, 3, 2, 4, 5, 7, 2, 3, 1)] + [(2, 2)]
        self.exits = [(4, 1, 1, 0), (2, 1, 1, 0), (1, 1, 1, 0)]
        self.exits += [(i, g, 3, 143) for i, g in
                       ((5, 1), (7, 1), (2, 2), (8, 1), (3, 1), (2, 1), (3, 1))]
        self.exits += [(1, 1, 1, 0), (0, 1, 1, 0)]
        self.clean = [(i, g, 6, n) for n, (i, g) in enumerate(
            [(2, 1), (4, 1), (5, 1), (7, 1), (1, 1), (2, 2), (8, 1), (3, 1)], 1)]
        self.clean += [(i, 1, 10, n) for n, i in enumerate((2, 3, 1, 0), 1)]

    def test_server_focus_and_f8_destination(self):
        cells = {}

        def paint(x, y, color):
            for dx in range(4):
                for dy in range(4):
                    cells[x + dx, y + dy] = bytes.fromhex(color)

        def pixel(x, y):
            return cells.get((x, y))

        paint(204, 162, '36ce71')
        paint(224, 202, 'e03576')
        self.assertTrue(focus_ready(pixel, False))
        self.assertFalse(focus_ready(pixel, True))
        paint(204, 162, '63b7bb')
        self.assertTrue(focus_ready(pixel, True))
        self.assertFalse(focus_ready(pixel, False))
        cells.pop((207, 165))
        self.assertFalse(focus_ready(pixel, True))
        paint(204, 162, '63b7bb')
        paint(224, 202, '36ce71')
        self.assertFalse(focus_ready(pixel, True))
        paint(224, 202, 'e03576')
        paint(28, 202, '9546ef')
        with self.assertRaisesRegex(ValueError, 'lower terminal'):
            focus_ready(pixel, True)

    def test_spending_is_partitioned_without_renewal(self):
        rows = [b'NATIVE spend stage=%d slot=1 kind=0 cost=100000 left=%d tick=50\n'
                % (i, 900000 - i * 100000) for i in range(4)]
        data = b''.join(rows)
        self.assertEqual(check_spending(data)[1][1, 0], 100000)
        for bad in (data + rows[3], data.replace(b'slot=1', b'slot=0'),
                    data.replace(b'800000', b'900000'), data.replace(b'cost=1', b'cost=2'),
                    data.replace(rows[1], b''), data.replace(b'kind=0', b'kind=8')):
            with self.assertRaises(ValueError):
                check_spending(bad)

    def test_preserve_client_ids(self):
        a, b = 0xfedcba98, 0x800001
        cells = []
        for xid in (a, b, a, b, b, a):
            raw = xid.to_bytes(4, 'big')
            cells.extend((raw[:3], raw[3:] * 3))
        cells.append(bytes([2, 2, 2]))

        def sample(x, y):
            self.assertIn(y, range(182, 186))
            return cells[(x - 8) // 4]

        row = read_xids(sample, True)
        self.assertEqual(row['mapped'], [a, b])
        check_xids(row, row)
        for bad in (dict(counts=[2, 1, 2]), dict(published=[b, a]),
                    dict(stack=[a, b]), dict(mapped=[a, a])):
            with self.assertRaises(ValueError):
                check_xids(dict(row, **bad))
        with self.assertRaises(ValueError):
            check_xids(row, dict(row, mapped=[a, 7]))
        cells[1] = bytes([1, 2, 1])
        with self.assertRaises(ValueError):
            read_xids(sample, True)

    def test_strip_can_precede_xid_paint(self):
        check_strip([True] * 8 + [False] * 8, False)
        # Retained F8 frame b91f7b01. The first ten cells are complete.
        cells = ['018000', '000000', '010000', '000000'] * 2
        cells += ['010000', '000000'] + ['211e19'] * 3

        def pixel(x, y):
            return bytes.fromhex(cells[(x - 8) // 4])

        self.assertFalse(xid_row_ready(pixel, False))
        cells[-3:] = ['018000', '000000', '020202']
        self.assertTrue(xid_row_ready(pixel, False))
        check_xids(read_xids(pixel, False))
        self.assertFalse(xid_row_ready(lambda x, y: bytes(3), True))
        self.assertFalse(xid_row_ready(lambda x, y: None, True))
        self.assertFalse(xid_row_ready(
            lambda x, y: bytes(3) if (x, y) == (59, 185) else pixel(x, y), True))
        cells[-1] = '020102'
        self.assertTrue(xid_row_ready(pixel, True))
        with self.assertRaises(ValueError):
            check_xids(read_xids(pixel, True))

    def test_manager_exec_is_a_load_without_an_extra_exit(self):
        def load(slot, generation, pages=1003):
            return (b'NATIVE MEMORY admitted slot=%d generation=%d used=%d remaining=30000\n'
                    % (slot, generation, pages))
        start = b''.join(load(*row) for row in self.admissions[:-2])
        old = b'NATIVE CLEANUP v=1 slot=2 generation=1 phase=7 selected=6 pages=38107 reclaimed=1\n'
        published = b'NATIVE handoff published tick=3175 deadline=6056 phase=4 slot=0 code=0\n'
        manager, module = load(1, 1), load(2, 2, 94)
        raw = start + old + manager + published + module
        self.assertEqual(check_admissions(raw), self.admissions)
        for wrong in (b'', manager * 2, load(1, 2), load(5, 1), load(1, 1, 323),
                      manager.replace(b'used=', b'bad=')):
            with self.assertRaises(ValueError):
                check_admissions(start + old + wrong + published + module)
        for wrong in (manager + old + published + module,
                      old + published + manager + module,
                      old + module + published + manager):
            with self.assertRaises(ValueError):
                check_admissions(start + wrong)

    def test_module_renewal_and_quit(self):
        check_lifecycle(self.admissions, self.exits, self.clean)
        self.exits[5] = (2, 2, 1, 0)
        check_lifecycle(self.admissions, self.exits, self.clean)

    def test_reject_relaunch_or_incomplete_cleanup(self):
        for rows in (self.admissions, self.exits, self.clean):
            for index, row in enumerate(rows):
                with self.subTest(row=row), self.assertRaises(ValueError):
                    rows[index] = (row[0], row[1] + 1, *row[2:])
                    try:
                        check_lifecycle(self.admissions, self.exits, self.clean)
                    finally:
                        rows[index] = row
        self.exits[1], self.exits[2] = self.exits[2], self.exits[1]
        with self.assertRaises(ValueError):
            check_lifecycle(self.admissions, self.exits, self.clean)

    def test_reject_stale_or_partial_strip(self):
        for after in (False, True):
            bits = [True] * 8 + [after] * 8
            check_strip(bits, after)
            for i in range(len(bits)):
                wrong = bits.copy()
                wrong[i] = not wrong[i]
                with self.assertRaises(ValueError):
                    check_strip(wrong, after)
