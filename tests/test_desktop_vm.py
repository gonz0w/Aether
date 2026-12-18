# SPDX-License-Identifier: BSD-2-Clause
"""Serial and sealed candidate controls. These tests never launch a guest."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_desktop_vm as vm


TRACE = b"""NATIVE VM pool pages=12288
NATIVE VM fault slot=1 page=7fff000
NATIVE VM fault slot=1 page=7810000
NATIVE observation slot=1 generation=1 offset=0 byte=101
NATIVE VM fault slot=1 page=10000000
NATIVE VM fault slot=1 page=107ff000
NATIVE observation slot=1 generation=1 offset=8 byte=102
NATIVE observation slot=1 generation=1 offset=16 byte=103
NATIVE VM fault slot=1 page=10000000
NATIVE observation slot=1 generation=1 offset=24 byte=104
NATIVE VM copied reserved=2047 resident=21
NATIVE VM fault slot=1 page=10001000
NATIVE observation slot=1 generation=1 offset=32 byte=105
NATIVE VM fault slot=2 page=10001000
NATIVE observation slot=2 generation=1 offset=0 byte=115
NATIVE observation slot=6 generation=0 offset=0 byte=202
NATIVE observation slot=1 generation=1 offset=40 byte=106
NATIVE VM denied slot=1 address=780ffff
NATIVE fault vector=14 rip=20132d error=4
NATIVE observation slot=2 generation=1 offset=8 byte=116
NATIVE VM denied slot=2 address=10002000
NATIVE fault vector=14 rip=201456 error=4
NATIVE VM release slot=1 free=12266
NATIVE VM release slot=2 free=12288
NATIVE observation slot=6 generation=0 offset=8 byte=201
AETHER DESKTOP VM PASS
"""


def trace(pages):
    return TRACE.replace(b'12288', str(pages).encode()).replace(b'12266', str(pages - 22).encode())


def candidate(root, ram_mib, pages):
    root.mkdir()
    files = {}
    for name in vm.ARTIFACTS:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(name.encode())
        files[name] = vm.digest(path)
    record = {'version': 2, 'ram_mib': ram_mib, 'files': files,
              'sources': {'source': 'same'}, 'tools': {'zig': 'same'}}
    raw = vm.packed(record)
    (root / 'candidate.json').write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    (root / 'attempt.json').write_text(json.dumps({'sha256': sha}))
    serial = root / 'serial.log'
    serial.write_bytes(trace(pages))
    (root / 'result.json').write_text(json.dumps({'outcome': 'pass', 'ram_mib': ram_mib,
        'sha256': sha, 'serial_sha256': vm.digest(serial)}))


class DesktopVm(unittest.TestCase):
    def test_completion_requires_every_stage(self):
        self.assertTrue(vm.observe(TRACE, complete=True))
        lines = TRACE.splitlines(keepends=True)
        for index, line in enumerate(lines):
            with self.subTest(line=line):
                self.assertFalse(vm.observe(b''.join(lines[:index])))
                with self.assertRaises(RuntimeError):
                    vm.observe(b''.join(lines[:index] + lines[index + 1:]), complete=True)
                with self.assertRaises(RuntimeError):
                    vm.observe(b''.join(lines[:index] + [line] + lines[index:]), complete=True)

    def test_live_workers_may_interleave(self):
        lines = TRACE.splitlines(keepends=True)
        # Run the child first in both the private-write and the post-thaw phase.
        lines[11:15] = lines[13:15] + lines[11:13]
        lines[16:22] = lines[19:22] + lines[16:19]
        lines[22] = b'NATIVE VM release slot=2 free=12266\n'
        lines[23] = b'NATIVE VM release slot=1 free=12288\n'
        self.assertTrue(vm.observe(b''.join(lines), complete=True))

    def test_parent_can_be_collected_before_child_fault(self):
        lines = TRACE.splitlines(keepends=True)
        lines.insert(19, lines.pop(22))
        self.assertTrue(vm.observe(b''.join(lines), complete=True))
        lines.insert(18, lines.pop(19))
        with self.assertRaises(RuntimeError):
            vm.observe(b''.join(lines), complete=True)

    def test_wrong_fault_copy_reclaim_and_failure_markers(self):
        for before, after in [(b'page=7810000', b'page=780f000'),
                              (b'byte=103', b'byte=229'),
                              (b'error=4', b'error=5'),
                              (b'free=12288', b'free=12287'),
                              (b'free=12266', b'free=12267'),
                              (b'reserved=2047', b'reserved=2048'),
                              (b'resident=21', b'resident=22'),
                              (b'pool pages=12288', b'pool pages=40961'),
                              (b'slot=6 generation=0', b'slot=6 generation=1'),
                              (b'PASS', b'PASS\nPANIC')]:
            with self.subTest(after=after), self.assertRaises(RuntimeError):
                vm.observe(TRACE.replace(before, after), complete=True)

    def test_compare_requires_capacity_growth_and_matching_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            small, large = Path(directory) / 'small', Path(directory) / 'large'
            candidate(small, 256, 12288)
            candidate(large, 512, 40960)
            vm.compare(small, large)
            # A valid sealed run with no capacity increase still fails comparison.
            same = Path(directory) / 'same'
            candidate(same, 512, 12288)
            with self.assertRaisesRegex(ValueError, 'more application pages'):
                vm.compare(small, same)
            (large / 'native-c.bin').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'artifact changed'):
                vm.compare(small, large)

    def test_compare_rejects_tampered_or_unconsumed_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'candidate'
            candidate(root, 256, 12288)
            vm.read_result(root, 256)
            with self.assertRaises(ValueError):
                vm.read_result(root, 512)
            (root / 'serial.log').write_bytes(TRACE + b'extra')
            with self.assertRaisesRegex(ValueError, 'serial evidence changed'):
                vm.read_result(root, 256)
            (root / 'attempt.json').write_text('{"sha256":"different"}')
            with self.assertRaisesRegex(ValueError, 'successful sealed'):
                vm.read_result(root, 256)

    def test_cli_requires_ram_only_during_preparation(self):
        for args in (['--prepare', 'out'], ['--boot', 'out', '--sha256', '0' * 64, '--ram-mib', '256'],
                     ['--compare', 'small', 'large', '--ram-mib', '512']):
            with self.subTest(args=args), patch('sys.argv', ['vm'] + args), \
                 patch('sys.stderr'), self.assertRaises(SystemExit):
                vm.main()
        with patch('sys.argv', ['vm', '--prepare', 'out', '--ram-mib', '512']), \
             patch.object(vm, 'prepare') as prepare:
            vm.main()
            prepare.assert_called_once_with(Path('out'), 512)
