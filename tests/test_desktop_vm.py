# SPDX-License-Identifier: BSD-2-Clause
"""Serial checks only. These tests do not launch a guest."""
import unittest

from check_desktop_vm import observe


TRACE = b"""NATIVE VM fault slot=1 page=7fff000
NATIVE VM fault slot=1 page=7810000
NATIVE observation slot=1 generation=1 offset=0 byte=101
NATIVE observation slot=1 generation=1 offset=8 byte=102
NATIVE observation slot=1 generation=1 offset=16 byte=103
NATIVE observation slot=1 generation=1 offset=24 byte=104
NATIVE VM denied slot=1 address=780ffff
NATIVE fault vector=14 rip=20132d error=4
NATIVE VM release slot=1 free=8064
NATIVE observation slot=6 generation=0 offset=0 byte=201
AETHER DESKTOP VM PASS
"""


class DesktopVm(unittest.TestCase):
    def test_completion_requires_every_stage(self):
        self.assertTrue(observe(TRACE, complete=True))
        lines = TRACE.splitlines(keepends=True)
        for index, line in enumerate(lines):
            with self.subTest(line=line):
                self.assertFalse(observe(b''.join(lines[:index])))
                with self.assertRaises(RuntimeError):
                    observe(TRACE.replace(line, b''), complete=True)
                with self.assertRaises(RuntimeError):
                    observe(TRACE.replace(line, line * 2), complete=True)

    def test_wrong_fault_reclaim_and_failure_markers(self):
        for before, after in [(b'page=7810000', b'page=780f000'),
                              (b'byte=103', b'byte=229'),
                              (b'error=4', b'error=5'),
                              (b'free=8064', b'free=8063'),
                              (b'slot=6', b'slot=1'),
                              (b'PASS', b'PASS\nPANIC')]:
            with self.subTest(after=after), self.assertRaises(RuntimeError):
                observe(TRACE.replace(before, after), complete=True)
