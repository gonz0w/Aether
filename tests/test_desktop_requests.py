# SPDX-License-Identifier: BSD-2-Clause
"""Controls for the desktop request strip, independent of a running VM."""
import unittest

from desktop_vm.desktops import read_strip


class DesktopRequests(unittest.TestCase):
    def setUp(self):
        self.pixels = {}
        self.paint(8, 162, 8, '9546ef')
        self.paint(188, 162, 8, '63b7bb')
        for i in range(17):
            self.paint(18 + i * 10, 162, 8, '36ce71' if i < 8 or i == 16 else 'e03576')
        for y in (174, 182):
            for i, value in enumerate([3, 1, 1, 1, 6, 12]):
                self.paint(8 + i * 4, y, 4, f'{value:02x}' * 3)

    def paint(self, x, y, size, color):
        for u in range(x, x + size):
            for v in range(y, y + size):
                self.pixels[u, v] = bytes.fromhex(color)

    def read(self):
        return read_strip(lambda x, y: self.pixels.get((x, y)))

    def test_success_and_every_bit_required(self):
        self.assertEqual(self.read()['outcome'], 'pass')
        for i in range(17):
            color = '36ce71' if i < 8 or i == 16 else 'e03576'
            self.paint(18 + 10 * i, 162, 8, 'e03576' if color == '36ce71' else '36ce71')
            self.assertEqual(self.read()['outcome'], 'diagnostic mismatch')
            self.paint(18 + 10 * i, 162, 8, color)

    def test_incomplete_paint(self):
        for pos in ((8, 162), (25, 169), (195, 169), (31, 185)):
            old = self.pixels.pop(pos)
            self.assertIsNone(self.read())
            self.pixels[pos] = old

    def test_restored_row_and_baseline_shape(self):
        for i in range(6):
            self.setUp()
            self.paint(8 + i * 4, 182, 4, '111111')
            self.assertNotEqual(self.read()['outcome'], 'pass')
            self.paint(8 + i * 4, 174, 4, '111111')
            self.assertNotEqual(self.read()['outcome'], 'pass')

    def test_recovery_preserves_failure(self):
        for i in (9, 10, 12, 14):
            self.paint(18 + i * 10, 162, 8, '36ce71')
        result = self.read()
        self.assertTrue(result['restored'])
        self.assertEqual(result['stage'], 'occupied shrink and return')
        self.assertEqual(result['reason'], 'timeout')
        self.assertNotEqual(result['outcome'], 'pass')
