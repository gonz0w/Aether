# SPDX-License-Identifier: BSD-2-Clause
"""Closed disk profile controls. No image build, guest or device execution."""
from argparse import Namespace
from contextlib import ExitStack
import hashlib
import importlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'sys-init/scripts'), str(ROOT / 'pkg-mgr')]
from development_bundle import HEADER
image = importlib.import_module('build-persistent-zsh')
owner = importlib.import_module('build-r1-zsh-owner')
runner = importlib.import_module('run-development')


def frame(tag, size):
    return HEADER.pack(tag, 64, size, 1, 1, 1, 1) + bytes(64 + size + 4)


class DevelopmentDisk(unittest.TestCase):
    def test_installed_identity_is_explicit_and_owner_only(self):
        for role in ('development', 'development-cc'):
            ordinary = list(owner.owner_rows(role))
            selected = list(owner.owner_rows(role, installed_identity=True))
            expected = [(*row[:3], row[3] + ['fs_installed_identity'], row[4])
                        if row[0] == 'filesystem_readonly' else row for row in ordinary]
            self.assertEqual(selected, expected)
            self.assertFalse(any('fs_installed_identity' in row[3] for row in ordinary))
        for role in set(owner.CODE_LIMITS) - {'development', 'development-cc'}:
            with self.assertRaisesRegex(ValueError, 'identity'):
                list(owner.owner_rows(role, installed_identity=True))
        with self.assertRaisesRegex(ValueError, 'identity'):
            list(owner.owner_rows('development', installed=True, installed_identity=True))

    def test_identity_selection_excludes_other_profiles(self):
        builder = importlib.import_module('build-development')
        for module, argv in (
            (builder, ['work', '--tools-lock', 'lock', '--base', 'base', '--sources', 'src', '--with-cc']),
            (builder, ['work', '--tools-lock', 'lock', '--base', 'base', '--sources', 'src', '--rescue']),
            (owner, ['development', '--work', 'work', '--rustc', 'rustc', '--rescue']),
            (owner, ['development-cc', '--work', 'work', '--rustc', 'rustc']),
            (owner, ['development', '--work', 'work', '--rustc', 'rustc', '--engine-loss']),
        ):
            with patch.object(sys, 'argv', ['builder', '--installed-identity', *argv]), \
                    patch('sys.stderr') as err, self.assertRaises(SystemExit) as result:
                module.main()
            self.assertEqual(result.exception.code, 2)
            self.assertIn('requires the base', str(err.write.call_args))

    def test_base_builder_forwards_identity_only_to_owner(self):
        import json
        builder = importlib.import_module('build-development')
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            lock = base / 'tools.json'
            names = ('rustc', 'lld', 'objcopy', 'tic', 'zig', 'objdump')
            lock.write_text(json.dumps({'tools': {n: {'path': str(base / n), 'sha256': 'x'}
                                                   for n in names}}))
            for enabled in (False, True):
                flag = '--installed-identity'
                argv = ['builder', str(base / str(enabled)), '--tools-lock', str(lock),
                        '--sources', str(base), '--base', str(base)]
                with patch.object(sys, 'argv', argv + ([flag] if enabled else [])), \
                        patch.object(builder.image, 'identity', return_value='x'), \
                        patch.object(builder.subprocess, 'run') as calls, patch.object(builder, 'assemble'):
                    builder.main()
                selected = [call.args[0][2].name for call in calls.call_args_list if flag in call.args[0]]
                self.assertEqual(selected, ['build-r1-zsh-owner.py'] if enabled else [])

    def test_pinned_identity_reader(self):
        first, second = frame(b'AEDEV001', 1286), frame(b'AEDEVWC1', 666)
        data = first + second + frame(b'AEDEVGC1', 18652)
        code = b'owner' + hashlib.sha256(data).digest()
        members = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': code, 'boot-data.bin': data}
        raw = image.pack_envelope('development', b'e', members, None)
        pins = [hashlib.sha256(value).hexdigest() for value in (b'iso', raw, code, data)]
        report = dict(iso_sha256=pins[0], envelope_sha256=pins[1])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / 'envelope.bin'
            path.write_bytes(raw)
            lines = runner.identity_lines(root, report, pins)
            for key, row in ((b'VERIFY', first), (b'WCVERIFY', second)):
                body = row[64:]
                suffix = f' bytes={len(body)} sha256={hashlib.sha256(body).hexdigest()}'
                self.assertTrue(lines[key].endswith(suffix.encode()))
            for i in range(4):
                with self.assertRaises(ValueError):
                    runner.identity_lines(root, report, pins[:i] + ['0' * 64] + pins[i + 1:])
            path.write_bytes(raw[:-1])
            with self.assertRaises(ValueError):
                runner.identity_lines(root, report, pins)

    def test_three_rows_in_separate_envelope(self):
        three = frame(b'AEDEV001', 1286) + frame(b'AEDEVWC1', 666) + frame(b'AEDEVGC1', 18652)
        four = three + frame(b'AEDEVMA1', 35151)
        members = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o', 'boot-data.bin': three}
        raw = image.pack_envelope('development-disk', b'e', members, None)
        self.assertEqual(raw[:8], b'AENFS016')
        self.assertTrue(raw.endswith(three))
        self.assertNotIn(b'AEDEVMA1', raw)
        for bad in [four, three[:-1], three + bytes(512)]:
            members['boot-data.bin'] = bad
            with self.assertRaises(ValueError):
                image.pack_envelope('development-disk', b'e', members, None)
        self.assertEqual(image.PROFILES['development']['magic'], b'AENFS014')
        self.assertEqual(image.PROFILES['development-make']['magic'], b'AENFS017')

    def test_owner_flags_are_explicit(self):
        rows = {row[0]: row[3] for row in owner.owner_rows('development-disk')}
        for name in ('filesystem_readonly', 'native_app_runtime', 'owner_control', None):
            self.assertIn('fs_development_make', rows[name])
            self.assertIn('fs_development_disk', rows[name])
        for role in ('development', 'development-make'):
            self.assertTrue(all('fs_development_disk' not in row[3] for row in owner.owner_rows(role)))

    def test_installed_selection_cannot_acquire_make_or_package_media(self):
        rows = {row[0]: row[3] for row in owner.owner_rows('development', installed=True)}
        self.assertIn('native_installed', rows['native_app_runtime'])
        self.assertTrue(all('fs_development_make' not in cfg and 'fs_development_disk' not in cfg
                            for cfg in rows.values()))
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            for role in ('development-make', 'development-disk'):
                with self.subTest(role=role):
                    with self.assertRaisesRegex(ValueError, 'Installed Owner'):
                        list(owner.owner_rows(role, installed=True))
                    with self.assertRaisesRegex(ValueError, 'installed build'):
                        owner.build(Namespace(role=role, work=work), installed=(b'', b''))
                    with self.assertRaisesRegex(ValueError, 'installed geometry'):
                        image.check_source_geometry(role, work, 'zig', {}, installed=True)
            self.assertFalse(list(work.iterdir()))

    def test_selection_requires_media_only_for_import(self):
        args = Namespace(with_make=False, with_package_disk=True, package_disk=None)
        self.assertEqual(runner.selection(args, 'make-cold'), 'development-disk')
        with self.assertRaisesRegex(ValueError, 'requires its read-only disk'):
            runner.selection(args, 'make-install')
        args.package_disk = Path('/offline/package.raw')
        self.assertEqual(runner.selection(args, 'make-install'), 'development-disk')
        for mode in ('make-cold', 'first', 'install', 'failure'):
            with self.assertRaises(ValueError):
                runner.selection(args, mode)
        args.with_make = True
        with self.assertRaises(ValueError):
            runner.selection(args, 'manual')
        args.with_make, args.with_package_disk = False, False
        with self.assertRaises(ValueError):
            runner.selection(args, 'manual')

    def test_media_roles_geometry_permissions_and_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            package, pool, iso = (root / s for s in ('package', 'pool', 'iso'))
            raw = bytes(runner.PACKAGE_BYTES)
            package.write_bytes(raw)
            package.chmod(0o400)
            pool.write_bytes(b'pool')
            iso.write_bytes(b'iso')
            with patch.object(runner.package_disk_format, 'DISK_SHA256', hashlib.sha256(raw).hexdigest()):
                result = runner.package_identity(package, pool, iso)
                self.assertEqual(result['identity'], runner.boot.identity(package))
                self.assertEqual(result['mode'], 0o400)
                for other in (pool, iso):
                    with self.assertRaisesRegex(ValueError, 'aliases'):
                        runner.package_identity(package, other, package)
                package.chmod(0o600)
                with self.assertRaises(ValueError):
                    runner.package_identity(package, pool, iso)
                package.chmod(0o400)
                link = root / 'link'
                link.symlink_to(package)
                with self.assertRaises(ValueError):
                    runner.package_identity(link, pool, iso)
                link.unlink()
                link.hardlink_to(package)
                with self.assertRaises(ValueError):
                    runner.package_identity(package, pool, iso)
                link.unlink()
                package.chmod(0o600)
                package.write_bytes(raw[:-1])
                package.chmod(0o400)
                with self.assertRaises(ValueError):
                    runner.package_identity(package, pool, iso)
                package.chmod(0o600)
                package.write_bytes(b'x' + raw[1:])
                package.chmod(0o400)
                with self.assertRaises(ValueError):
                    runner.package_identity(package, pool, iso)

    def test_held_package_allows_qemu_consistent_read(self):
        # Exercise the actual QEMU block backend without launching a guest.
        with tempfile.TemporaryDirectory() as temp, ExitStack() as handles:
            root = Path(temp).resolve()
            package, pool, iso = (root / name for name in ('package', 'pool', 'iso'))
            data = bytes(runner.PACKAGE_BYTES)
            package.write_bytes(data)
            package.chmod(0o400)
            with patch.object(runner.package_disk_format, 'DISK_SHA256', hashlib.sha256(data).hexdigest()):
                before = runner.hold_package(handles, package, pool, iso)
                subprocess.run(['qemu-io', '-r', '-f', 'raw', '-c', f'read 0 {len(data)}', str(package)],
                               check=True, stdout=subprocess.PIPE, timeout=10)
                self.assertEqual(before, runner.package_identity(package, pool, iso))
                changed = root / 'changed'
                changed.write_bytes(data)
                changed.chmod(0o400)
                changed.replace(package)
                self.assertNotEqual(before, runner.package_identity(package, pool, iso))

    def test_command_has_two_explicit_roles_and_no_network(self):
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp).resolve() / 'make.raw'
            package.write_bytes(b'')
            with patch.object(runner.subprocess, 'run', side_effect=AssertionError('execution')):
                old = runner.boot.command('qemu', 'iso', 'code', 'vars', 'pool')
                cold = runner.command('qemu', 'iso', 'code', 'vars', 'pool')
                ingest = runner.command('qemu', 'iso', 'code', 'vars', 'pool', package)
            self.assertIn('virtio-blk-pci,drive=work,disable-modern=on', old)
            self.assertIn('virtio-blk-pci,drive=work,disable-modern=on,addr=0x5', cold)
            self.assertFalse(any('packages' in s for s in cold))
            self.assertIn('virtio-blk-pci,drive=packages,disable-modern=on,addr=0x6', ingest)
            self.assertIn('if=none,id=packages,format=raw,readonly=on,file=' + str(package), ingest)
            self.assertEqual(ingest[ingest.index('-nic') + 1], 'none')

    def test_build_omits_make_payload_and_selects_disk_engine(self):
        builder = importlib.import_module('build-development')
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            lock = base / 'tools.json'
            names = ('rustc', 'lld', 'objcopy', 'tic', 'zig', 'objdump')
            import json
            lock.write_text(json.dumps({'tools': {n: {'path': str(base / n), 'sha256': 'x'}
                                                   for n in names}}))
            argv = ['build-development.py', str(base / 'out'), '--tools-lock', str(lock),
                    '--sources', str(base), '--base', str(base), '--with-package-disk']
            with patch.object(sys, 'argv', argv), patch.object(builder.image, 'identity', return_value='x'), \
                    patch.object(builder.subprocess, 'run') as calls, patch.object(builder, 'assemble') as assembled:
                builder.main()
            commands = [list(map(str, call.args[0])) for call in calls.call_args_list]
            self.assertFalse(any('build-development-make.py' in ' '.join(cmd) for cmd in commands))
            self.assertFalse(any('--make-fit' in cmd for cmd in commands))
            self.assertTrue(any('development-disk' in cmd and 'r1_openzfs_engine.py' in ' '.join(cmd)
                                for cmd in commands))
            self.assertEqual(assembled.call_args.args[-1], 'development-disk')
            self.assertFalse((base / 'out/make-fit').exists())

    def test_geometry_accounts_for_external_snapshot_and_full_exec_window(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            with patch.object(image, 'run_tool', return_value=b'host synthetic'):
                image.check_source_geometry('development-disk', work, 'zig', {})
            source = (work / 'check-source-image.zig').read_text()
            self.assertIn('kernel.session.parseDiskApplication(raw)', source)
            self.assertIn('kernel.package.parseDiskDevelopment(bundle.boot_reference)', source)
            self.assertIn('var cached_pages: usize = 80;', source)
            self.assertIn('reference.pages() + 82 + cached_pages', source)
            self.assertIn('kernel.import_roles.make_owner_pages', source)



if __name__ == '__main__':
    unittest.main()
