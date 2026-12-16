# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for pinned Make choice media and clean cold continuity."""
from argparse import Namespace
from contextlib import ExitStack
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'sys-init/scripts'), str(ROOT / 'pkg-mgr')]
runner = importlib.import_module('run-development')
NAMES = ('vanilla', 'lean', 'docs', 'corrected')
PINS = {name: hashlib.sha256(name.encode()).hexdigest() for name in NAMES}


class MakeChoices(unittest.TestCase):
    def args(self, **values):
        result = dict(with_make=False, with_package_disk=False, with_cc=False,
                      with_make_choices=True, package_disk=None, make_choice=None)
        return Namespace(**(result | values))

    def test_owner_and_source_lock_bind_the_same_four_pins(self):
        from test_development_disk import frame, image, owner
        for role in owner.DEVELOPMENT:
            for name, _, _, flags, _ in owner.owner_rows(role):
                if name in ('filesystem_readonly', 'filesystem_client', 'native_app_runtime'):
                    self.assertEqual('fs_development_choices' in flags, role == 'development-choices')
        role = 'development-choices'
        three = frame(b'AEDEV001', 1286) + frame(b'AEDEVWC1', 666) + frame(b'AEDEVGC1', 18652)
        table = bytes(range(256))
        files = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o' + table,
                 'boot-data.bin': three, 'filesystem.elf': b'e', 'make-choices.bin': table}
        expected = image.pack_envelope(role, b'e', files, None)
        self.assertEqual(expected[:8], b'AENFS019')
        self.assertTrue(expected.endswith(three))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            for name, raw in files.items():
                (root / name).write_bytes(raw)
            for pins in (table, table[::-1], bytes(256), table[:-1]):
                files['make-choices.bin'] = pins
                (root / 'make-choices.bin').write_bytes(pins)
                row = dict(envelope=image.digest(expected), members={k: image.digest(v) for k, v in files.items()})
                lock = json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={role: row})).encode()
                (root / 'artifacts.json').write_bytes(lock)
                report = {}
                if pins != table:
                    with self.assertRaises(ValueError):
                        image.source_envelope(role, root, lock_sha256=image.digest(lock), report=report)
                    self.assertFalse(report)
                    continue
                raw, _ = image.source_envelope(role, root, lock_sha256=image.digest(lock), report=report)
                self.assertEqual(raw, expected)
                self.assertEqual(report['make_choices'], {n: table[i*64:i*64+32].hex() for i, n in enumerate(NAMES)})
                with self.assertRaises(ValueError):
                    image.source_envelope(role, root, lock_sha256='0'*64)

    def test_builder_uses_disk_engine_without_embedded_make(self):
        builder = importlib.import_module('build-development')
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            table = bytes(range(256))
            pins = base / 'pins.bin'
            pins.write_bytes(table)
            names = ('rustc', 'lld', 'objcopy', 'tic', 'zig', 'objdump')
            lock = base / 'tools.json'
            lock.write_text(json.dumps({'tools': {n: {'path': str(base / n), 'sha256': 'x'}
                                                   for n in names}}))
            digest = hashlib.sha256(table).hexdigest()
            argv = ['build-development.py', str(base / 'out'), '--tools-lock', str(lock),
                    '--sources', str(base), '--base', str(base), '--with-make-choices', str(pins),
                    '--make-choices-sha256', digest]
            with patch.object(sys, 'argv', argv), patch.object(builder.image, 'identity', return_value='x'), \
                    patch.object(builder.subprocess, 'run') as calls, patch.object(builder, 'assemble') as assembled:
                builder.main()
                commands = [list(map(str, call.args[0])) for call in calls.call_args_list]
                self.assertFalse(any('build-development-make.py' in ' '.join(cmd) for cmd in commands))
                self.assertTrue(any(cmd[2].endswith('r1_openzfs_engine.py') and cmd[3] == 'development-disk'
                                    for cmd in commands))
                owner, = [cmd for cmd in commands if cmd[2].endswith('build-r1-zsh-owner.py')]
                self.assertEqual(owner[3], 'development-choices')
                self.assertNotIn('--make-fit', owner)
                self.assertEqual(owner[owner.index('--make-choices') + 1], str(pins))
                self.assertEqual(owner[owner.index('--make-choices-sha256') + 1], digest)
                self.assertEqual(assembled.call_args.kwargs['choices'], table)
                calls.reset_mock()
                argv[-1] = '0' * 64
                with self.assertRaisesRegex(ValueError, 'invalid Make selection pins'):
                    builder.main()
                calls.assert_not_called()

    def test_selection_requires_one_profile_and_explicit_import_choice(self):
        args = self.args()
        for mode in ('first', 'install', 'make-cold'):
            self.assertEqual(runner.selection(args, mode), 'development-choices')
        for mode in ('manual', 'cold', 'failure', 'make-install'):
            with self.assertRaises(ValueError):
                runner.selection(args, mode)
        for name in NAMES:
            args = self.args(package_disk=Path('/media/make.raw'), make_choice=name)
            self.assertEqual(runner.selection(args, 'make-install'), 'development-choices')
            for mode in ('first', 'install', 'make-cold', 'manual'):
                with self.assertRaises(ValueError):
                    runner.selection(args, mode)
        for values in [dict(with_make=True), dict(with_package_disk=True), dict(with_cc=True),
                       dict(make_choice='unknown'), dict(with_make_choices=False, make_choice='lean')]:
            with self.assertRaises(ValueError):
                runner.selection(self.args(**values), 'first')

    def test_writer_archive_is_rejected_by_all_make_choice_stages(self):
        for mode in ('first', 'install', 'make-install', 'make-cold'):
            args = self.args(zlib_archive=Path('/media/writer.tar.gz'))
            if mode == 'make-install':
                args.package_disk = Path('/media/vanilla.raw')
                args.make_choice = 'vanilla'
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'zlib-archive'):
                runner.selection(args, mode)

    def test_image_requires_closed_unique_pins_and_new_envelope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            envelope = root / 'envelope.bin'
            envelope.write_bytes(b'AENFS019')
            report = dict(envelope_sha256=runner.boot.digest(envelope), make_choices=dict(PINS))
            self.assertEqual(runner.choice_pins(root, report), PINS)
            for pins in [{}, list(PINS), dict(PINS, extra='a'*64), dict(PINS, lean=PINS['vanilla']),
                         dict(PINS, lean='0'*64), dict(PINS, lean='A'*64), dict(PINS, lean=7)]:
                with self.subTest(pins=pins), self.assertRaises(ValueError):
                    runner.choice_pins(root, dict(report, make_choices=pins))
            for tag in (b'AENFS016', b'AENFS017', b'AENFS018'):
                envelope.write_bytes(tag)
                with self.assertRaises(ValueError):
                    runner.choice_pins(root, dict(report, envelope_sha256=runner.boot.digest(envelope)))
            envelope.write_bytes(b'AENFS019x')
            with self.assertRaises(ValueError):
                runner.choice_pins(root, report)

    def test_media_identity_is_pinned_to_choice_and_geometry(self):
        with tempfile.TemporaryDirectory() as temp, ExitStack() as handles:
            root = Path(temp).resolve()
            package, pool, iso = (root / name for name in ('make.raw', 'pool', 'iso'))
            raw = bytes(688 * 512)
            pin = hashlib.sha256(raw).hexdigest()
            package.write_bytes(raw)
            package.chmod(0o400)
            before = runner.hold_package(handles, package, pool, iso, choice_pin=pin)
            self.assertEqual(before['sha256'], pin)
            self.assertEqual(before['bytes'], 688 * 512)
            self.assertEqual(before, runner.package_identity(package, pool, iso, choice_pin=pin))
            with self.assertRaises(ValueError):
                runner.package_identity(package, pool, iso)
            with self.assertRaises(ValueError):
                runner.package_identity(package, pool, iso, choice_pin='1'*64)
            for bad in (raw[:-1], raw + b'\0', b'x' + raw[1:]):
                package.chmod(0o600)
                package.write_bytes(bad)
                package.chmod(0o400)
                with self.assertRaises(ValueError):
                    runner.package_identity(package, pool, iso, choice_pin=pin)
            package.chmod(0o600)
            package.write_bytes(raw)
            with self.assertRaises(ValueError):
                runner.package_identity(package, pool, iso, choice_pin=pin)
            package.chmod(0o400)
            link = root / 'link'
            link.symlink_to(package)
            with self.assertRaises(ValueError):
                runner.package_identity(link, pool, iso, choice_pin=pin)
            link.unlink()
            link.hardlink_to(package)
            with self.assertRaises(ValueError):
                runner.package_identity(package, pool, iso, choice_pin=pin)

    def test_cold_inherits_the_selected_media_identity(self):
        previous = dict(role='development-choices', make_choice='lean', package_disk={'sha256': PINS['lean']})
        self.assertEqual(runner.choice_continuity(PINS, 'make-cold', previous, None), 'lean')
        for change in [dict(role='development-disk'), dict(make_choice='unknown'),
                       dict(package_disk=None), dict(package_disk={'sha256': PINS['vanilla']})]:
            with self.assertRaises(ValueError):
                runner.choice_continuity(PINS, 'make-cold', previous | change, None)
        self.assertEqual(runner.choice_continuity(PINS, 'make-install',
                                                 dict(role='development-choices'), 'docs'), 'docs')
        with self.assertRaises(ValueError):
            runner.choice_continuity(PINS, 'make-install', dict(role='development-disk'), 'docs')

    def test_observation_requires_exact_variant_and_cold_preservation(self):
        base = (b'\nbytecount 0.1\nwc 0.8.14\ntoybox-dev 0.8.14\nmake 4.4.1\nLIST 0\n'
                b'verified make 4.4.1 CHOICE\nMVERIFY 0\nMFLAG 1\n' + runner.MAKE_VERSION +
                b'NATIVE CLEANUP example\nMVERSION 0\n')
        install = b'\nMABSENT 1\ninstalled make 4.4.1\nMADD 0\nMDUP 1\n'
        cold = (b'\nabcdef SAVED 0\nverified bytecount 0.1\nVERIFY 0\n'
                b'verified wc 0.8.14\nWCVERIFY 0\nverified toybox-dev 0.8.14\nTV 0\n6\nRUN 0\n')
        for name in NAMES:
            for mode, prefix in [('make-install', install), ('make-cold', cold)]:
                good = prefix + base.replace(b'CHOICE', name.encode())
                runner.check_make(good, mode, name)
                for bad in [good.replace(name.encode() + b'\nMVERIFY', b'other\nMVERIFY'),
                            good.replace(b'MFLAG 1', b'MFLAG 0'),
                            good.replace(b'MVERSION 0', b'MVERSION 1'),
                            good + runner.MAKE_VERSION, good.replace(b'MVERIFY 0', b'MVERIFY 1'),
                            good + b'\nverified make 4.4.1 other\n']:
                    with self.assertRaises(ValueError):
                        runner.check_make(bad, mode, name)

    def test_clean_export_carries_choice_into_media_free_cold_boot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            image, session = root / 'image', root / 'session'
            image.mkdir()
            (image / 'image').mkdir()
            session.mkdir(mode=0o700)
            iso = image / 'image/aether.iso'
            iso.write_bytes(b'iso')
            envelope = image / 'envelope.bin'
            envelope.write_bytes(b'AENFS019')
            pool = session / 'native-namespace.raw'
            pool.write_bytes(b'pool')
            package = root / 'make.raw'
            package.write_bytes(bytes(688*512))
            package.chmod(0o400)
            pins = dict(PINS, lean=runner.boot.digest(package))
            report = dict(role='development-choices', status='prepared',
                          iso_sha256=runner.boot.digest(iso), envelope_sha256=runner.boot.digest(envelope),
                          make_choices=pins)
            runner.boot.write_json(image / 'image.json', report)
            runner.boot.write_json(session / 'export.json',
                                   dict(mode='install', role='development-choices',
                                        iso=report['iso_sha256'], disk=runner.boot.identity(pool), after='pool-pin'))
            qemu, code, variables = (root / name for name in ('qemu', 'code.fd', 'vars.fd'))
            for p in (qemu, code, variables):
                p.write_bytes(p.name.encode())
            read_json, checked = runner.boot.read_json, runner.boot.checked

            def json_input(path):
                if path == runner.ROOT / 'boot/dependencies.json':
                    return dict(firmware={'code': {'unpacked_sha256': 'code-pin'},
                                          'vars': {'unpacked_sha256': 'vars-pin'}}, qemu='test')
                return read_json(path)

            def checked_input(path, pin):
                return {'code.fd': code, 'vars.fd': variables}.get(path.name) or checked(path, pin)

            args = self.args(image=image, session=session, qemu=qemu, fixture=None,
                             check='make-install', package_disk=package, make_choice='lean')
            with patch.object(runner.boot, 'read_json', side_effect=json_input), \
                    patch.object(runner.boot, 'checked', side_effect=checked_input), \
                    patch.object(runner.boot, 'written_native_media_snapshot', return_value={'sha256': 'pool-pin'}), \
                    patch.object(runner.subprocess, 'check_output', return_value=b'QEMU emulator version test'), \
                    patch.object(runner, 'capture', return_value=(b'', {})) as capture, \
                    patch.object(runner, 'check') as observed:
                runner.run(args)
                first = read_json(session / 'export.json')
                self.assertEqual(first['make_choice'], 'lean')
                self.assertEqual(first['package_disk']['sha256'], pins['lean'])
                self.assertIn('virtio-blk-pci,drive=packages,disable-modern=on,addr=0x6',
                              first['command'])
                self.assertEqual(observed.call_args.args[-1], 'lean')
                args.check, args.package_disk, args.make_choice = 'make-cold', None, None
                runner.run(args)
                cold = read_json(session / 'export.json')
                self.assertEqual(cold['make_choice'], 'lean')
                self.assertIsNone(cold['package_disk'])
                self.assertFalse(any('packages' in word for word in cold['command']))
                self.assertEqual(observed.call_args.args[-1], 'lean')
                self.assertEqual(capture.call_count, 2)
                with self.assertRaises(ValueError):
                    runner.run(args)
                self.assertEqual(capture.call_count, 2)


if __name__ == '__main__':
    unittest.main()
