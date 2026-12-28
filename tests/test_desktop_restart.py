# SPDX-License-Identifier: BSD-2-Clause
"""Controls for the single installed, same-session manager replacement."""
import unittest

from desktop_vm.restart import check_lifecycle, check_strip


class RestartEvidence(unittest.TestCase):
    def setUp(self):
        self.admissions = [(i, 1) for i in (0, 1, 1, 8, 3, 2, 4, 5, 7, 2, 3)] + [(2, 2)]
        self.exits = [(4, 1, 1, 0), (2, 1, 1, 0), (1, 1, 1, 0)]
        self.exits += [(i, g, 3, 143) for i, g in
                       ((5, 1), (7, 1), (2, 2), (8, 1), (3, 1), (2, 1), (3, 1))]
        self.exits += [(1, 1, 1, 0), (0, 1, 1, 0)]
        self.clean = [(i, g, 6, n) for n, (i, g) in enumerate(
            [(2, 1), (4, 1), (5, 1), (7, 1), (1, 1), (2, 2), (8, 1), (3, 1)], 1)]
        self.clean += [(i, 1, 10, n) for n, i in enumerate((2, 3, 1, 0), 1)]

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
