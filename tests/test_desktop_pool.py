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

    def test_joint_order_and_completion(self):
        def mark(slot, offset, value):
            return (f'NATIVE observation slot={slot} generation=1 '
                    f'offset={offset} byte={value}\n').encode()

        parent, engine, halt, done = trace('cold')[1:]
        child = parent.replace(b'slot=1', b'slot=2')
        for parent_at in range(4):
            for mask in range(8):
                start = [mark(2, 0, 172), mark(2, 8, 163), mark(2, 16, 169)]
                start.insert(parent_at, mark(1, 8, 162))
                pairs = [[mark(2, 24, 164), mark(1, 32, 173)],
                         [mark(1, 40, 165), mark(2, 32, 166)],
                         [child, mark(1, 48, 167)]]
                for bit, pair in enumerate(pairs):
                    if mask & (1 << bit):
                        pair.reverse()
                lines = [mark(1, 0, 161), *start,
                         mark(1, 16, 170), mark(1, 24, 171),
                         *pairs[0], *pairs[1], *pairs[2],
                         mark(1, 56, 168), mark(1, 64, 174), parent, engine,
                         halt.replace(b'reclaimed=2', b'reclaimed=3'), done]
                good = b''.join(lines)
                self.assertTrue(pool.observe('joint', good, complete=True))
                for i, line in enumerate(lines):
                    self.assertFalse(pool.observe('joint', b''.join(lines[:i])))
                    for change in ([], [line, line]):
                        with self.assertRaises(RuntimeError):
                            pool.observe('joint', b''.join(lines[:i] + change + lines[i+1:]), True)
                for bad in (good[:-1], good.replace(b'detail=0', b'detail=1', 1),
                            good.replace(b'offset=16', b'offset=24', 1),
                            good.replace(b'generation=1', b'generation=2', 1),
                            good.replace(b'reclaimed=3', b'reclaimed=2'),
                            good.replace(lines[4]+lines[5], lines[5]+lines[4]),
                            good.replace(lines[5]+lines[6], lines[6]+lines[5]),
                            good.replace(lines[8]+lines[9], lines[9]+lines[8]),
                            good.replace(lines[13]+lines[14], lines[14]+lines[13]),
                            good + b'NATIVE fault '):
                    with self.assertRaises(RuntimeError):
                        pool.observe('joint', bad, True)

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

    def test_installed_budget_is_profile_bound(self):
        for role in (None, *pool.ROLES):
            self.assertEqual(vm.guest_seconds(role, False), 60)
        for role in pool.INSTALLED + pool.JOINT:
            self.assertEqual(vm.guest_seconds(role, True), 180)
        for role in (None, 'cold', 'other'):
            with self.assertRaises(ValueError):
                vm.guest_seconds(role, True)

    def test_installed_role_exit_and_complete_settlement(self):
        manager = trace('cold')[1:]
        module = [manager[0].replace(b'detail=0', b'detail=1'), *manager[1:]]
        for role, lines in [('manager', manager), ('module', module)]:
            self.assertTrue(pool.observe(role, b''.join(lines), complete=True))
            for bad in (lines[1:], lines[:-1], list(reversed(lines)),
                        lines[:1] + lines, [lines[0], lines[1].replace(b'detail=0',
                            b'detail=1'), *lines[2:]]):
                with self.assertRaises(RuntimeError):
                    pool.observe(role, b''.join(bad), complete=True)
        with self.assertRaises(RuntimeError):
            pool.observe('manager', b''.join(module))
        with self.assertRaises(RuntimeError):
            pool.observe('module', b''.join(manager))

    def test_writer_binds_every_chunk_and_both_files(self):
        from desktop_vm import installed
        import hashlib
        import zlib
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            for role, path in installed.PATHS.items():
                image = work / path
                image.parent.mkdir(parents=True)
                image.write_bytes(b'\x7fELF\x02\x01\x01' + role.encode() * 80000)
            files = installed.programs(work)
            installed.encode(work, files)
            parts = sorted(work.glob('desktop_*_[0-9]*'))
            self.assertEqual(len(parts), 3)
            engine = b''.join(p.read_bytes() for p in parts)
            installed.validate_writer(engine, hashlib.sha256(engine).hexdigest(), files)
            for role in files:
                self.assertEqual(files[role], b''.join(zlib.decompress(p.read_bytes())
                    for p in parts if p.name.startswith('desktop_' + role + '_')))
            with self.assertRaises(ValueError):
                installed.validate_writer(engine, 'a' * 64, files)
            truncated = engine[:-1]
            with self.assertRaises(ValueError):
                installed.validate_writer(truncated, hashlib.sha256(truncated).hexdigest(), files)
            (work / installed.PATHS['module']).write_bytes(files['manager'])
            with self.assertRaises(ValueError):
                installed.programs(work)
