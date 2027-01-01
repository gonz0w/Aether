# SPDX-License-Identifier: BSD-2-Clause
"""Persistent desktop admission and lifecycle controls. No guest runs."""
import hashlib
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import check_desktop_vm as vm
from desktop_vm import persistent as pool, stock


def trace(role):
    def row(slot, offset, value):
        return f'NATIVE observation slot={slot} generation={int(slot != 6)} offset={offset} byte={value}'

    engine = 'NATIVE terminal slot=0 generation=1 kind=1 detail=0'
    lines = ([row(6, 0, 216), row(6, 8, 217), engine, row(6, 16, 218)]
             if role in ('seed', 'package-seed') else [row(1, 0, 151), engine.replace('slot=0', 'slot=1'), engine])
    if role == 'package-cold':
        lines = [row(6, 0, 219), row(6, 8, 220), engine, row(6, 16, 221)]
    lines += ['NATIVE init halted ticks=54 idle=3 reclaimed=' + ('1' if role in ('seed', *pool.PACKAGE_CHECK) else '2'),
              'AETHER NATIVE BLOCK PASS']
    return [line.encode() + b'\n' for line in lines]


class Persistent(TestCase):
    def test_order_and_completion(self):
        for role in (*pool.ROLES, *pool.PACKAGE_CHECK):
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
                pool.observe('cold' if role in ('seed', 'package-seed') else 'seed', good)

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

    def test_services_require_successful_live_exchange(self):
        done = b'NATIVE terminal slot=4 generation=1 kind=1 detail=0\n'
        ticks = b'NATIVE desktop exit slot=4 ticks=123\n'
        setup = b''.join(f'NATIVE observation slot=3 generation=1 offset={8*i} byte={221+i}\n'.encode()
                         for i in range(9))
        more = b'NATIVE observation slot=3 generation=1 offset=72 byte=230\n'
        self.assertFalse(pool.observe('services', setup))
        for bad in (b'', setup.rsplit(b'NATIVE', 1)[0], setup.replace(b'byte=227', b'byte=250'),
                    setup.replace(b'slot=3', b'slot=1'), setup + setup, setup + more + more):
            with self.assertRaises(RuntimeError):
                pool.observe('services', bad + done + ticks, True)
        def stop(slot):
            return f'NATIVE terminal slot={slot} generation=1 kind=3 detail=143\n'.encode()

        def reclaim(slot, count):
            return (f'NATIVE CLEANUP v=1 slot={slot} generation=1 phase=7 selected=6 '
                    f'pages=40448 reclaimed={count}\n').encode()

        lines = [done, ticks, stop(1), stop(2), reclaim(2, 1), stop(3), reclaim(3, 2),
                 reclaim(4, 3), reclaim(1, 4), done.replace(b'slot=4', b'slot=0'),
                 ticks.replace(b'slot=4', b'slot=0'), reclaim(0, 5),
                 b'NATIVE init halted ticks=150 idle=1 reclaimed=5\n', b'AETHER NATIVE BLOCK PASS\n']
        complete = setup + b''.join(lines)
        self.assertTrue(pool.observe('services', complete, True))
        self.assertTrue(pool.observe('services', setup + more + b''.join(lines), True))
        for i, line in enumerate(lines):
            prefix = setup + b''.join(lines[:i])
            self.assertFalse(pool.observe('services', prefix))
            for suffix in (b'', b''.join(lines[i+1:]), line + b''.join(lines[i:])):
                with self.assertRaises(RuntimeError):
                    pool.observe('services', prefix + suffix, True)
        for data in (complete.replace(b'detail=0', b'detail=74', 1),
                     complete.replace(lines[9], lines[9].replace(b'detail=0', b'detail=1')),
                     complete.replace(stop(1), stop(2)), complete.replace(b'detail=143', b'detail=0'),
                     complete.replace(reclaim(3, 2), reclaim(2, 2)), complete + b'PANIC'):
            with self.assertRaises(RuntimeError):
                pool.observe('services', data, True)

        panel = (done + ticks).replace(b'slot=4', b'slot=2')
        worker = done + ticks
        manager = stop(1)
        collect = reclaim(2, 1)
        tail = b''.join(lines[5:])
        for start in (panel + collect + worker + manager, panel + worker + collect + manager,
                      panel + worker + manager + collect, worker + panel + manager + collect,
                      worker + manager + panel + collect):
            session = setup + start + tail
            self.assertTrue(pool.observe('stock-services', session, True))
            with self.assertRaises(RuntimeError):
                pool.observe('services', session, True)
        for bad in (complete, session.replace(worker, b''), session.replace(panel, b''),
                    session.replace(panel, panel + panel), session.replace(setup, b''),
                    session.replace(b'detail=0', b'detail=74', 1),
                    session.replace(panel, panel.replace(b'detail=0', b'detail=74')),
                    session.replace(collect, b''), session[:-1]):
            with self.assertRaises(RuntimeError):
                pool.observe('stock-services', bad, True)

    def test_stock_early_xvfb_exit(self):
        terminal = b'NATIVE terminal slot=3 generation=1 kind=1 detail=1\n'
        accepted = b'NATIVE observation slot=3 generation=1 offset=0 byte=221\n'
        self.assertFalse(pool.observe('stock-services', terminal[:-1]))
        for complete in (False, True):
            with self.assertRaisesRegex(RuntimeError, 'Xvfb exited with status 1 .*X11 markers: 0/9'):
                pool.observe('stock-services', terminal, complete)
            with self.assertRaisesRegex(RuntimeError, 'Xvfb exited with status 152 .*X11 markers: 1/9'):
                pool.observe('stock-services', accepted + terminal.replace(b'detail=1', b'detail=152'), complete)
        for wrong in (b'slot=1 generation=1 kind=1 detail=1', b'slot=3 generation=2 kind=1 detail=1',
                      b'slot=3 generation=1 kind=3 detail=143', b'slot=3 generation=1 kind=1 detail=256',
                      b'slot=3 generation=1 kind=1 detail=1 extra'):
            with self.assertRaisesRegex(RuntimeError, 'missing X11 setup'):
                pool.observe('stock-services', b'NATIVE terminal ' + wrong + b'\n')
        with self.assertRaisesRegex(RuntimeError, 'missing X11 setup'):
            pool.observe('services', terminal)

    def test_stock_selection_is_exclusive(self):
        for option in (dict(prefix=Path('root')), dict(joint=True), dict(package_check=True),
                       dict(writer=Path('writer')), dict(package_pins=['a', 'b'])):
            with self.assertRaisesRegex(ValueError, 'excludes other'):
                vm.prepare_pool(None, None, stock_pair=Path('inputs'), **option)
        self.assertEqual(vm.guest_seconds('stock-services', True), 180)
        with self.assertRaises(ValueError):
            vm.guest_seconds('stock-services', False)

    def test_stock_pair_handoff(self):
        def pin(data):
            return hashlib.sha256(data).hexdigest()

        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            inputs = root / 'inputs'
            inputs.mkdir()
            pins = {}
            for role, key in zip(stock.ROLES, ('writer', 'reader')):
                for suffix in ('engine', 'owner'):
                    (inputs / f'{key}-{suffix}.bin').write_bytes((key + suffix).encode())
                pins[role] = pin(pool.payload((key + 'engine').encode(), (key + 'owner').encode()))
            with self.assertRaisesRegex(ValueError, 'reviewed pair'), patch.object(pool, 'prepare_native_fixture') as fixture:
                stock.prepare(root, root, inputs)
            fixture.assert_not_called()
            with patch.dict(stock.PINS, pins), patch.object(vm, 'verify'), patch.object(vm, 'versions'), \
                    patch.object(vm, 'source_hashes'), patch.object(vm, 'validate'), patch.object(vm, 'boot') as boot, \
                    patch.object(pool, 'prepare_native_fixture', return_value={'sha256': pin(b'blank')}), \
                    patch.object(vm, 'compile_guest', side_effect=[pin(b'seed'), pin(b'cold')]) as compile_guest, \
                    patch.object(pool, 'media', side_effect=['blank', 'stopped', 'stopped', 'final']) as media:
                directory = root / 'pair'
                vm.prepare_pool(directory, root, stock_pair=inputs)
                self.assertEqual([c.args[-1] for c in compile_guest.call_args_list], list(stock.ROLES))
                self.assertTrue(all(c.kwargs['installed'] for c in compile_guest.call_args_list))
                manifest = directory / 'pair.json'
                pair = json.loads(manifest.read_bytes())
                for role in stock.ROLES:
                    (directory / role / 'result.json').write_bytes(b'{}')
                with self.assertRaisesRegex(ValueError, 'explicit stock'):
                    vm.boot_pool(directory, vm.digest(manifest))
                for change in (dict(services=pin(b'other')), dict(installed={}), dict(payloads={}),
                               {'stock-services': pair['package-seed']}):
                    with self.assertRaises(ValueError):
                        stock.validate(directory, pair | change)
                for role in stock.ROLES:
                    path = directory / role / 'native-c.bin'
                    raw = path.read_bytes()
                    path.write_bytes(raw + b'!')
                    with self.assertRaisesRegex(ValueError, 'reviewed pair'):
                        vm.boot_pool(directory, vm.digest(manifest), stock_pair=True)
                    path.write_bytes(raw)
                boot.assert_not_called()
                self.assertFalse((directory / 'claimed.json').exists())
                vm.boot_pool(directory, vm.digest(manifest), stock_pair=True)
                self.assertEqual([c.kwargs['role'] for c in boot.call_args_list], list(stock.ROLES))
                self.assertEqual(media.call_args_list[2].args, (directory, 'stopped'))
                with self.assertRaises(FileExistsError):
                    vm.boot_pool(directory, vm.digest(manifest), stock_pair=True)

    def test_package_only_handoff(self):
        self.check_handoff(pool.PACKAGE_CHECK)

    def test_service_handoff(self):
        self.check_handoff(pool.SERVICES)

    def check_handoff(self, roles):
        def pin(value):
            return hashlib.sha256(value).hexdigest()

        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            manifest = root / 'pair.json'
            pair = dict(engine=pin(b'reader'), writer=pin(b'writer'), pristine=pin(b'blank'),
                        package_state=dict(files=145, sha256=pin(b'tree'), origins=pin(b'origins'),
                                           receipt=pin(b'receipt')), supervisors={},
                        installed={k: dict(bytes=100, sha256=pin(k.encode()))
                                   for k in ('manager', 'module', 'xserver', 'goclient')})
            for role, engine in zip(roles, (b'writer', b'reader')):
                (root / role).mkdir()
                owner = role.encode()
                pair['supervisors'][role] = pin(owner)
                pair[role] = pin(owner + b'candidate')
                (root / role / 'native-c.bin').write_bytes(pool.payload(engine, owner))
                (root / role / 'result.json').write_bytes(b'{}')
                with self.assertRaises(RuntimeError):
                    pool.observe(role, b''.join(trace('package-cold' if role == 'package-seed' else 'seed')), True)

            def attempt(selection):
                manifest.write_bytes(vm.packed(selection))
                vm.boot_pool(root, vm.digest(manifest))

            with patch.object(vm, 'validate'), patch.object(vm, 'boot') as boot, \
                    patch.object(pool, 'media', side_effect=['blank', 'stopped', 'stopped', 'final']) as media:
                for change in (dict(joint=pin(b'joint')), dict(engine=pair['writer']),
                               dict(engine=pair['writer'], writer=pair['engine']),
                               dict(installed={}), dict(supervisors={}), dict(package_state={})):
                    with self.assertRaises(ValueError):
                        attempt(pair | change)
                cold = root / roles[1] / 'native-c.bin'
                original = cold.read_bytes()
                for raw in (original[:-1], pool.payload(b'reader', b'seed'),
                            original[:16] + b'!' + original[17:]):
                    cold.write_bytes(raw)
                    with self.assertRaises(ValueError):
                        attempt(pair)
                cold.write_bytes(original)
                boot.assert_not_called()
                attempt(pair)
                self.assertEqual([c.kwargs['role'] for c in boot.call_args_list], list(roles))
                self.assertEqual([c.kwargs['pristine'] for c in media.call_args_list],
                                 [True, False, False, False])
                receipt = json.loads((cold.parent / 'export.json').read_bytes())
                self.assertEqual(receipt, dict(before='stopped', stopped='final', pair=vm.digest(manifest),
                                               result=pin(b'{}')))
                self.assertEqual(media.call_args_list[2].args, (root, 'stopped'))
                with self.assertRaises(FileExistsError):
                    attempt(pair)

    def test_package_check_requires_a_fresh_pinned_pair(self):
        for options in (dict(joint=True), dict(package_pins=None), dict(writer=Path('writer')),
                        dict(prefix=None)):
            with self.assertRaises(ValueError):
                vm.prepare_pool(None, None, **(dict(prefix=Path('pkg'), package_check=True,
                                                     package_pins=['a'*64, 'b'*64]) | options))

    def test_package_progress_cannot_complete_the_seed(self):
        progress = b''.join(f'NATIVE observation slot=0 generation=1 offset={8*i} byte={value}\n'.encode()
                            for i, value in enumerate([1, 2, 3, 4, 5, 6, 255]))
        self.assertFalse(pool.observe('package-seed', progress))
        with self.assertRaises(RuntimeError):
            pool.observe('package-seed', progress, True)
        self.assertTrue(pool.observe('package-seed', progress + b''.join(trace('package-seed')), True))

    def test_extended_kernel_is_package_seed_only(self):
        for role in ('seed', 'package-seed', 'package-cold', 'joint', 'manager', 'module'):
            with patch.object(vm, 'run_build', side_effect=InterruptedError) as build:
                with self.assertRaises(InterruptedError):
                    vm.compile_guest(Path('unused'), 512, {}, {}, {}, False, role, installed=True)
                self.assertEqual('-Dnative-desktop-package-seed=true' in build.call_args.args[0],
                                 role == 'package-seed')

    def test_package_success_cannot_outrun_deadline(self):
        second = 10**9
        for wall, steady, final in [(1500, 1, 1500), (1, 1500, 1), (1499, 1, 1500), (1499, 1499, 1499)]:
            with self.subTest(wall=wall, steady=steady, final=final), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'vars-seed.fd').write_bytes(b'fixture')
                (root / 'serial.log.fixture').write_bytes(b''.join(trace('package-seed')))

                def launch(*args, **kwargs):
                    (root / 'serial.log.fixture').rename(root / 'serial.log')

                with patch.object(vm, 'validate', return_value={'ram_mib': 512}), \
                     patch.object(vm.subprocess, 'Popen', side_effect=launch), \
                     patch.object(vm, 'stop') as stop, \
                     patch.object(vm.time, 'time_ns', side_effect=[0, wall * second, final * second]), \
                     patch.object(vm.time, 'monotonic_ns', side_effect=[0, steady * second, steady * second]):
                    if max(final, steady) >= 1500:
                        with self.assertRaises(TimeoutError):
                            vm.boot(root, 'fixture', role='package-seed', installed=True)
                    else:
                        vm.boot(root, 'fixture', role='package-seed', installed=True)
                    stop.assert_called_once()
                result = json.loads((root / 'result.json').read_bytes())
                self.assertEqual(result['outcome'], 'pass' if max(final, steady) < 1500 else 'failed')
                self.assertEqual(result['elapsed_monotonic_ns'], steady * second)
                self.assertEqual(result['elapsed_wall_ns'], final * second)

    def test_installed_budget_is_profile_bound(self):
        for role in (None, *pool.ROLES):
            self.assertEqual(vm.guest_seconds(role, False), 60)
        self.assertEqual(vm.guest_seconds('package-seed', True), 1500)
        with self.assertRaises(ValueError):
            vm.guest_seconds('package-seed', False)
        for role in (*pool.INSTALLED, *pool.JOINT, 'package-cold'):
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

    def test_only_complete_seed_failure_reports_draw_cause(self):
        def failure(values):
            rows = [f'NATIVE observation slot=0 generation=1 offset={8*i} byte={value}\n'
                    for i, value in enumerate(values)]
            return (''.join(rows) + 'NATIVE terminal slot=0 generation=1 kind=1 detail=125\n').encode()

        full = failure([1, 2, 29, 28, 255])
        with self.assertRaisesRegex(RuntimeError, 'site 29, quota exhausted, requested 256 bytes'):
            pool.observe('package-seed', full)
        with self.assertRaisesRegex(RuntimeError, 'invalid destination, requested 8 bytes'):
            pool.observe('package-seed', failure([29, 14, 7]))
        for data in (failure([1, 2, 29]), failure([29, 28]), failure([29, 27, 1]),
                     failure([29, 28, 256]), failure([2, 29, 28, 1]), failure([29, 28, 1, 1]),
                     full.replace(b'offset=16', b'offset=8'), full.replace(b'detail=125', b'detail=5')):
            with self.assertRaisesRegex(RuntimeError, 'unclean'):
                pool.observe('package-seed', data)
        for role in ('seed', 'package-cold'):
            with self.assertRaisesRegex(RuntimeError, 'unclean'):
                pool.observe(role, full)
