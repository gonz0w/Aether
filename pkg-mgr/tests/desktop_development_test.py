# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the real manifest/state tools with compact synthetic payloads."""
import importlib.util
import copy
import json
import runpy
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'tools/desktop-development.py'
spec = importlib.util.spec_from_file_location('desktop_development', SOURCE)
consumer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consumer)


class Development(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.bundle = self.directory / 'bundle'
        self.bundle.mkdir()
        (self.bundle / 'base').write_bytes(b'base bytes')
        (self.bundle / 'client').write_bytes(b'client bytes')
        self.manifest = self.directory / 'origins.json'
        self.receipt = self.directory / 'receipt.json'
        self.root = self.directory / 'root'
        self.data = dict(schema='aether-desktop-development-v1', inputs=[], remaining=['native install'], packages=[
            dict(name='client', version='1.0', depends=['base'], files=[dict(input='client', path='usr/bin/client', mode='0755')]),
            dict(name='base', version='1.0', depends=[], files=[dict(input='base', path='usr/lib/base.a', mode='0644')])])
        self.pin()

    def pin(self):
        self.manifest.write_text(json.dumps(self.data))
        self.manifest_sha = consumer.digest(self.manifest.read_bytes())
        self.payload = dict(schema='aether-desktop-payloads-v1', manifest_sha256=self.manifest_sha,
                            files={name: consumer.digest((self.bundle / name).read_bytes()) for name in ('base', 'client')})
        self.pin_receipt()

    def pin_receipt(self):
        self.receipt.write_text(json.dumps(self.payload))
        self.receipt_sha = consumer.digest(self.receipt.read_bytes())

    def stage(self):
        return consumer.stage(self.manifest, self.manifest_sha, self.receipt, self.receipt_sha, self.bundle, self.root)

    def test_separate_stock_capture(self):
        spec = importlib.util.spec_from_file_location('snapshot', SOURCE.with_name('desktop-snapshot.py'))
        snapshot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(snapshot)
        self.data['launch_abi'] = 'aether-installed-af-unix-v1'
        items = self.data['packages'][0]['files']
        programs = {}
        for role, path in snapshot.STOCK_PATHS.items():
            items.append(dict(input=role, path=path, mode='0755'))
            programs[role] = (b'\x7fELF\x02\x01\x01' + bytes(9) + b'\x02\0\x3e\0' +
                              bytes(44) + role.encode())
            (self.bundle / role).write_bytes(programs[role])
        self.pin()
        self.payload['files'].update({key: consumer.digest(data) for key, data in programs.items()})
        self.pin_receipt()
        self.stage()
        pins = self.manifest_sha, self.receipt_sha
        with self.assertRaisesRegex(ValueError, 'incomplete desktop'):
            snapshot.capture(self.root, *pins)
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            snapshot.capture_stock(self.root)
        with self.assertRaisesRegex(ValueError, 'stock stage pins'):
            snapshot._capture(self.root, *pins, staged=True, stock=True)
        # Only this isolated module sees the synthetic fixture pins.
        snapshot.STOCK_PINS = pins
        with self.assertRaisesRegex(ValueError, 'stock stage pins'):
            snapshot._capture(self.root, *pins, staged=False, stock=True)
        tree, actual = snapshot.capture_stock(self.root)
        self.assertEqual(actual, programs)
        self.assertEqual(tree['usr/local/libexec/fvwm3/1.1.6/FvwmDesktop'], (0o755, programs['panel']))
        self.assertEqual(tree['usr/local/libexec/fvwm3/1.1.6/fvwm-desktop-worker'], (0o755, programs['worker']))
        worker = self.root / 'stage/client' / snapshot.STOCK_PATHS['worker']
        worker.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'payload mode'):
            snapshot.capture_stock(self.root)
        worker.chmod(0o755)
        worker.write_bytes(programs['panel'])
        with self.assertRaisesRegex(ValueError, 'payload mismatch'):
            snapshot.capture_stock(self.root)

    def test_four_programs_are_bound_to_package_state_and_pins(self):
        self.data['launch_abi'] = 'aether-installed-af-unix-v1'
        items = self.data['packages'][0]['files']
        for role, path in consumer.PROGRAMS.items():
            items.append(dict(input=role, path=path, mode='0755'))
            (self.bundle / role).write_bytes(b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\0' + role.encode())
        self.pin()
        self.payload['files'].update({r: consumer.digest((self.bundle / r).read_bytes())
                                      for r in consumer.PROGRAMS})
        self.pin_receipt()
        self.stage()
        pins = (self.manifest_sha, self.receipt_sha)
        files = consumer.installed_programs(self.root, *pins)
        self.assertEqual(list(files), list(consumer.PROGRAMS))
        with self.assertRaises(ValueError):
            consumer.installed_programs(self.root, self.manifest_sha, '0' * 64)
        (self.root / 'stage/client' / consumer.PROGRAMS['xserver']).write_bytes(files['goclient'])
        with self.assertRaises(ValueError):
            consumer.installed_programs(self.root, *pins)

    def visible_selection(self, slate=False):
        paths = dict(consumer.PROGRAMS, goclient='usr/local/bin/FvwmCommand')
        paths.update(consumer.VISIBLE_PROGRAMS)
        owners = dict.fromkeys(paths.values(), 'client')
        self.assertEqual(consumer.program_paths(owners), paths)
        with self.assertRaisesRegex(ValueError, 'obsolete command probe'):
            consumer.program_paths(owners | {consumer.PROGRAMS['goclient']: 'old'})
        self.data['launch_abi'] = 'aether-installed-af-unix-v1'
        items = self.data['packages'][0]['files']
        for role, path in paths.items():
            items.append(dict(input=role, path=path, mode='0755'))
            (self.bundle / role).write_bytes(b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\0' + role.encode())
        argv = ('installed/aether-slate-manager.argv' if slate else
                'installed/aether-visible-manager.argv')
        items.append(dict(input=argv, path='usr/local/share/fvwm3/aether-visible-manager.argv', mode='0644'))
        (self.bundle / 'installed').mkdir()
        (self.bundle / argv).write_bytes(consumer.VISIBLE_ARGV_V2 if slate else
                                       consumer.VISIBLE_ARGV_V1)
        if slate:
            items.append(dict(input='installed/aether-decorations.fvwm',
                              path=consumer.DECORATIONS, mode='0644'))
        self.pin()
        self.payload['files'].update({name: consumer.digest((self.bundle / name).read_bytes())
                                      for name in [*paths, argv]})
        if slate:
            self.payload['files'].update(consumer.SLATE_PINS)
        self.pin_receipt()
        return paths

    def test_visible_selection_uses_installed_fvwmcommand(self):
        paths = self.visible_selection()
        self.stage()
        files = consumer.installed_programs(self.root, self.manifest_sha, self.receipt_sha)
        self.assertEqual(list(files), list(paths))
        capture = runpy.run_path(str(SOURCE.with_name('desktop-snapshot.py')))['capture']
        tree, captured = capture(self.root, self.manifest_sha, self.receipt_sha)
        self.assertEqual(tree['usr/local/bin/FvwmCommand'], (0o755, files['goclient']))
        self.assertEqual(captured, files)
        self.assertEqual(consumer.visible_manager_arguments(tree),
                         consumer.VISIBLE_ARGV_V1)

    def test_slate_selection_requires_paired_manager_owned_pinned_inputs(self):
        self.visible_selection(slate=True)
        packages, _, owners = consumer.plan(self.data, self.payload)
        self.assertEqual(consumer.manager_launch_inputs(packages, owners, self.payload), {
            'installed/aether-slate-manager.argv': consumer.MANAGER_ARGV,
            'installed/aether-decorations.fvwm': consumer.DECORATIONS})
        original = copy.deepcopy(self.data)
        for change in ('missing', 'owner', 'mode', 'path', 'input', 'old-argv'):
            with self.subTest(change=change):
                self.data = copy.deepcopy(original)
                items = self.data['packages'][0]['files']
                decoration = next(f for f in items if f['path'] == consumer.DECORATIONS)
                if change == 'missing':
                    items.remove(decoration)
                elif change == 'owner':
                    items.remove(decoration)
                    self.data['packages'][1]['files'].append(decoration)
                elif change == 'mode':
                    decoration['mode'] = '0755'
                elif change == 'path':
                    decoration['path'] += '.other'
                elif change == 'input':
                    decoration['input'] = 'base'
                else:
                    next(f for f in items if f['path'] == consumer.MANAGER_ARGV)['input'] = (
                        'installed/aether-visible-manager.argv')
                with self.assertRaises(ValueError):
                    consumer.plan(self.data, self.payload)
        self.data = original
        for name in consumer.SLATE_PINS:
            with self.subTest(pin=name):
                payload = copy.deepcopy(self.payload)
                payload['files'][name] = '0' * 64
                with self.assertRaisesRegex(ValueError, 'input pin mismatch'):
                    consumer.plan(self.data, payload)

    def test_visible_argument_bytes_reject_extra_commands_and_unpaired_slate(self):
        old = {consumer.MANAGER_ARGV: (0o644, consumer.VISIBLE_ARGV_V1)}
        self.assertEqual(consumer.visible_manager_arguments(old), consumer.VISIBLE_ARGV_V1)
        for value in (consumer.VISIBLE_ARGV_V1 + b'-c\nExec anything\n',
                      consumer.VISIBLE_ARGV_V2, b'/usr/local/bin/fvwm3\n'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                consumer.visible_manager_arguments({consumer.MANAGER_ARGV: (0o644, value)})
        with self.assertRaisesRegex(ValueError, 'manager decorations'):
            consumer.visible_manager_arguments({
                consumer.MANAGER_ARGV: (0o644, consumer.VISIBLE_ARGV_V2),
                consumer.DECORATIONS: (0o644, b'substituted decorations')})

    def test_fvwmcommand_build_receipt_matches_actual_image(self):
        verify = runpy.run_path(str(SOURCE.parents[1] / 'fixtures/desktop-development/bundle.py'))['command_receipt']
        image = self.directory / 'FvwmCommand'
        image.write_bytes(b'actual bounded Go image')
        record = dict(profile='aether-installed-fvwmcommand-v1', bytes=image.stat().st_size,
                      sha256=consumer.digest(image.read_bytes()))
        image.with_suffix('.json').write_text(json.dumps(record))
        verify(image)
        for changed in (dict(record, profile='aether-installed-af-unix-v1'),
                        dict(record, bytes=record['bytes'] + 1),
                        dict(record, sha256='0' * 64)):
            image.with_suffix('.json').write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, 'build receipt mismatch'):
                verify(image)

    def test_installed_snapshot_requires_canonical_records(self):
        capture = runpy.run_path(str(SOURCE.with_name('desktop-snapshot.py')))['capture']
        self.data['launch_abi'] = 'aether-installed-af-unix-v1'
        for role, path in consumer.PROGRAMS.items():
            self.data['packages'][0]['files'].append(dict(input=role, path=path, mode='0755'))
            (self.bundle / role).write_bytes(b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\0' + role.encode())
        self.pin()
        self.payload['files'].update({r: consumer.digest((self.bundle / r).read_bytes())
                                      for r in consumer.PROGRAMS})
        self.pin_receipt()
        self.stage()
        pins = (self.manifest_sha, self.receipt_sha)
        files, programs = capture(self.root, *pins)
        self.assertEqual(files['var/db/pkg-mgr/state/world'], (0o600, b''))
        self.assertEqual(files['usr/lib/base.a'], (0o644, b'base bytes'))
        for role, name in consumer.PROGRAMS.items():
            self.assertEqual(files[name], (0o755, programs[role]))
        for relative in ('state/world', 'state/packages/client.tsv',
                         'desktop-evidence/client/dependencies'):
            path = self.root / relative
            saved = path.read_bytes()
            path.write_bytes(saved + b'base\n')
            with self.assertRaisesRegex(ValueError, 'changed package file'):
                capture(self.root, *pins)
            path.write_bytes(saved)

    def test_real_registration_owners_dependencies_and_tampering(self):
        result = self.stage()
        self.assertEqual(result['packages'], ['base', 'client'])
        self.assertEqual(result['files'], 2)
        self.assertEqual((self.root / 'stage/client/usr/bin/client').stat().st_mode & 0o777, 0o755)
        self.assertEqual(consumer.run('sh', consumer.PKG / 'mk/state.sh', 'owners', self.root).splitlines(),
                         ['usr/bin/client\tclient', 'usr/lib/base.a\tbase'])
        (self.root / 'stage/base/usr/lib/base.a').write_bytes(b'altered')
        with self.assertRaises(ValueError):
            consumer.run('sh', consumer.PKG / 'mk/state.sh', 'verify', self.root)

    def test_wrong_trusted_pins_and_mutated_payload(self):
        original = self.manifest_sha
        self.manifest_sha = '0' * 64
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.stage()
        self.manifest_sha = original
        original = self.receipt_sha
        self.receipt_sha = '0' * 64
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.stage()
        self.receipt_sha = original
        (self.bundle / 'base').write_bytes(b'changed bytes')
        with self.assertRaisesRegex(ValueError, 'payload mismatch'):
            self.stage()
        self.assertFalse(self.root.exists())

    def test_omission_and_ownership_conflicts(self):
        del self.payload['files']['base']
        self.pin_receipt()
        with self.assertRaisesRegex(ValueError, 'omissions'):
            self.stage()
        self.data['packages'][0]['files'][0]['path'] = 'usr/lib/base.a'
        self.pin()
        with self.assertRaisesRegex(ValueError, 'ownership'):
            self.stage()
        self.assertFalse(self.root.exists())

    def test_missing_dependency_and_directory_conflict(self):
        self.data['packages'][0]['depends'] = ['missing']
        self.pin()
        with self.assertRaisesRegex(ValueError, 'missing dependency'):
            self.stage()
        self.data['packages'][0]['depends'] = ['base']
        self.data['packages'][0]['files'][0]['path'] = 'usr/lib/base.a/child'
        self.pin()
        with self.assertRaisesRegex(ValueError, 'file-directory'):
            self.stage()

    def test_existing_root_and_symlink_payload_refused(self):
        self.root.mkdir()
        (self.root / 'keep').write_bytes(b'keep')
        with self.assertRaisesRegex(ValueError, 'fresh'):
            self.stage()
        self.assertEqual((self.root / 'keep').read_bytes(), b'keep')
        (self.bundle / 'base').unlink()
        (self.bundle / 'base').symlink_to(self.bundle / 'client')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.stage()

    def test_receipt_binding_modes_and_parent_paths(self):
        self.payload['manifest_sha256'] = '0' * 64
        self.pin_receipt()
        with self.assertRaisesRegex(ValueError, 'different manifest'):
            self.stage()
        self.data['packages'][0]['files'][0]['mode'] = '04755'
        self.pin()
        with self.assertRaisesRegex(ValueError, 'unsupported mode'):
            self.stage()
        self.data['packages'][0]['files'][0]['mode'] = '0755'
        self.data['packages'][0]['files'][0]['path'] = '../escape'
        self.pin()
        with self.assertRaisesRegex(ValueError, 'relative path'):
            self.stage()

    def test_real_state_refuses_second_owner(self):
        self.stage()
        target = self.root / 'stage/intruder/usr/lib/base.a'
        target.parent.mkdir(parents=True)
        target.write_bytes(b'base bytes')
        evidence = self.root / 'desktop-evidence/intruder'
        evidence.mkdir()
        manifest = evidence / 'manifest.tsv'
        consumer.run('sh', consumer.PKG / 'mk/verify-metadata.sh', 'manifest', self.root / 'stage/intruder', manifest)
        build = evidence / 'build.kv'
        prior = (self.root / 'desktop-evidence/base/build.kv').read_text()
        build.write_text(prior.replace('package_name=base', 'package_name=intruder'))
        dependencies = evidence / 'dependencies'
        dependencies.write_text('')
        with self.assertRaisesRegex(ValueError, 'multiple owners'):
            consumer.run('sh', consumer.PKG / 'mk/state.sh', 'register', self.root, manifest, build, dependencies)
        self.assertFalse((self.root / 'state/packages/intruder.tsv').exists())
