# SPDX-License-Identifier: BSD-2-Clause
"""Controls for the lifecycle strip, independent of a running VM."""
import unittest

from desktop_vm.lifecycle import read_strip


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.pixels = {}
        self.paint(8, 162, 8, '9546ef')
        self.paint(188, 162, 8, '57acd4')
        for i in range(17):
            self.paint(18 + i * 10, 162, 8, '36ce71' if i < 8 or i == 16 else 'e03576')
        for y, row in ((174, [1, 0, 1, 1, 1, 1]),
                       (182, [1, 0, 1, 1, 1, 1])):
            for i, value in enumerate(row):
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

    def test_peer_returns_to_normal(self):
        result = self.read()
        self.assertEqual(result['initial'], [1, 0, 1, 1, 1, 1])
        self.assertEqual(result['final'], [1, 0, 1, 1, 1, 1])
        self.paint(20, 182, 4, '000000')
        self.assertEqual(self.read()['outcome'], 'diagnostic mismatch')

    def test_incomplete_paint(self):
        for pos in ((8, 162), (25, 169), (195, 169), (31, 185)):
            old = self.pixels.pop(pos)
            self.assertIsNone(self.read())
            self.pixels[pos] = old

    def test_restored_focus_and_state_rows(self):
        for i in range(6):
            self.setUp()
            self.paint(8 + i * 4, 182, 4, '111111')
            self.assertNotEqual(self.read()['outcome'], 'pass')
            self.paint(8 + i * 4, 174, 4, '111111')
            self.assertNotEqual(self.read()['outcome'], 'pass')

    def test_recovery_preserves_failure(self):
        for i in (8, 10, 12, 14):
            self.paint(18 + i * 10, 162, 8, '36ce71')
        result = self.read()
        self.assertTrue(result['restored'])
        self.assertEqual(result['stage'], 'unmapped')
        self.assertEqual(result['reason'], 'timeout')
        self.assertNotEqual(result['outcome'], 'pass')

    def test_foreign_strip_and_invalid_color(self):
        for x, y, size, color in ((188, 162, 8, '69b59e'),
                                  (18, 162, 8, '999999'),
                                  (8, 174, 4, '010002')):
            self.setUp()
            self.paint(x, y, size, color)
            self.assertIsNone(self.read())

    def test_event_limit(self):
        for i in (12, 13, 14):
            self.paint(18 + i * 10, 162, 8, '36ce71')
        self.assertEqual(self.read()['reason'], 'event limit')
        self.assertEqual(self.read()['outcome'], 'diagnostic mismatch')

    def test_unknown_stage_and_reason_remain_failures(self):
        for i in range(8, 16):
            self.paint(18 + i * 10, 162, 8, '36ce71')
        result = self.read()
        self.assertEqual(result['stage'], 'unknown')
        self.assertEqual(result['reason'], 'unknown')
        self.assertEqual(result['outcome'], 'diagnostic mismatch')
