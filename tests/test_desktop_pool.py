# SPDX-License-Identifier: BSD-2-Clause
"""Persistent desktop admission and lifecycle controls. No guest runs."""
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import check_desktop_vm as vm
from desktop_vm import persistent as pool


def trace(role):
    def row(slot, offset, value):
        return f'NATIVE observation slot={slot} generation={int(slot != 6)} offset={offset} byte={value}'

    engine = 'NATIVE terminal slot=0 generation=1 kind=1 detail=0'
    lines = ([row(6, 0, 216), row(6, 8, 217), engine, row(6, 16, 218)]
             if role == 'seed' else [row(1, 0, 151), engine.replace('slot=0', 'slot=1'), engine])
    lines += ['NATIVE init halted ticks=54 idle=3 reclaimed=' + ('1' if role == 'seed' else '2'),
              'AETHER NATIVE BLOCK PASS']
    return [line.encode() + b'\n' for line in lines]


class Persistent(TestCase):
    def test_order_and_completion(self):
        for role in pool.ROLES:
            lines = trace(role)
            good = b''.join(lines)
            self.assertTrue(pool.observe(role, good, complete=True))
            for i, line in enumerate(lines):
                self.assertFalse(pool.observe(role, b''.join(lines[:i])))
                for changed in (lines[:i] + lines[i+1:], lines[:i] + [line] + lines[i:]):
                    with self.assertRaises(RuntimeError):
                        pool.observe(role, b''.join(changed), complete=True)
            for changed in (good.replace(b'detail=0', b'detail=1'),
                            good + b'PANIC', b''.join(reversed(lines))):
                with self.assertRaises(RuntimeError):
                    pool.observe(role, changed, complete=True)
            with self.assertRaises(RuntimeError):
                pool.observe('cold' if role == 'seed' else 'seed', good)

    def test_media_guard_and_stopped_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            disk = root / 'native-namespace.raw'
            disk.write_bytes(b'untrusted')
            with self.assertRaises(ValueError):
                pool.media(root, None, pristine=True)
            with patch.object(pool, 'written_native_media_snapshot', return_value={'sha256': 'b'}):
                with self.assertRaisesRegex(ValueError, 'identity changed'):
                    pool.media(root, 'a', pristine=False)
                (root / 'alias').hardlink_to(disk)
                with self.assertRaisesRegex(ValueError, 'private'):
                    pool.media(root, 'b', pristine=False)

    def test_no_cold_boot_after_failed_seed_or_changed_pool(self):
        for seed_failure in (True, False):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                for role in pool.ROLES:
                    (root / role).mkdir()
                    (root / role / 'result.json').write_bytes(b'{}')
                pair = root / 'pair.json'
                pair.write_bytes(vm.packed(dict(engine=pool.ENGINE, seed='a', cold='b', pristine='c')))
                with patch.object(vm, 'validate'), patch.object(vm, 'boot') as boot, \
                     patch.object(pool, 'media', side_effect=['c', 'd', ValueError('changed')]):
                    if seed_failure:
                        boot.side_effect = RuntimeError('failed')
                    with self.assertRaises((ValueError, RuntimeError)):
                        vm.boot_pool(root, vm.digest(pair))
                    with self.assertRaises(FileExistsError):
                        vm.boot_pool(root, vm.digest(pair))
                    self.assertEqual(boot.call_count, 1)
                    self.assertEqual(boot.call_args.kwargs['role'], 'seed')
