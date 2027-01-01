# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic choice-to-stage checks. No upstream code, guest or SDK needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import origins_toybox_build as build
import development_bundle_test as fixtures


class ToyboxBuild(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.package = self.root / 'base/toybox-dev/0.8.14'
        (self.package / 'files').mkdir(parents=True)
        self.work = self.root / 'userland/build/out'
        self.work.parent.mkdir(mode=0o700, parents=True)
        self.archive = self.root / 'archive'
        self.archive.write_bytes(b'synthetic')
        self.source = dict(record_type='source', source_uri='https://example.invalid/toybox',
                           source_kind='release-archive', source_hash_alg='sha256',
                           source_hash=build.sha(b'synthetic'), source_size='9',
                           verification_result='defer', result_label='source-authenticity-not-proven')
        files = {'source.kv': ''.join(f'{k}={v}\n' for k, v in self.source.items()).encode(),
                 'package.mk.in': b'$(error do not evaluate)', 'phases.sh.in': b'exit 99',
                 'miniconfig': build.BUILDER.with_name('miniconfig-grep-cut').read_bytes(),
                 'files/gpl-2.0.txt': (build.PKG / 'recipes/toybox-dev/gpl-2.0.txt').read_bytes()}
        for name, data in files.items():
            (self.package / name).write_bytes(data)
        self.base = dict(package='base/toybox-dev', version='0.8.14', fixed=['grep', 'cut'],
                         inputs={name: build.sha(raw) for name, raw in files.items()})
        self.correction = self.package / 'files/line-read.patch'
        self.correction.write_bytes(build.BUILDER.with_name('line-read.patch').read_bytes())
        self.binary = fixtures.executable()
        self.replace(build, 'ROOT', self.root)
        self.replace(build.bundle, 'WC_SOURCE', self.source['source_hash'])

    def replace(self, module, name, value):
        change = patch.object(module, name, value)
        self.addCleanup(change.stop)
        return change.start()

    def args(self, option=None, change=None):
        value = option or 'no'
        patches = [] if value == 'no' else [dict(file='files/line-read.patch', license='BSD-2-Clause',
                                                  sha256=build.sha(self.correction.read_bytes()))]
        selected = dict(self.base, environment={}, options={'line-read': value}, patches=patches)
        decision = {'default': 'no', 'value': value, 'from': 'explicit' if option else 'default'}
        if change:
            change(selected, decision)
        encode = build.choices.source.canonical
        preview = dict(schema='origins-choices-v1', status='preview-only', profile='default',
                       modification='patches-selected' if patches else 'vanilla',
                       decisions={'line-read': decision}, source=self.source, selection=selected,
                       base_sha256=build.sha(encode(self.base)), selection_sha256=build.sha(encode(selected)))
        path = self.root / 'preview.json'
        path.write_bytes(encode(preview))
        return SimpleNamespace(packages=self.root, preview=path, preview_sha256=build.sha(path.read_bytes()),
                               base_sha256=preview['base_sha256'], selection_sha256=preview['selection_sha256'],
                               record_sha256=self.base['inputs']['source.kv'], work=self.work,
                               archive=self.archive, sdk=self.root, tools_lock=self.root / 'lock')

    def fit(self, corrected):
        fit = fixtures.DevelopmentBundleTests().pair_fit(self.binary, build.TOOLS)
        fit.update(build.SDK)
        fit['source']['sha256'] = build.bundle.WC_SOURCE
        if not corrected:
            fit['source']['patches'] = []
            del fit['line_read_patch']
        return fit

    def test_selection_and_stage(self):
        for option in (None, 'no', 'yes'):
            with self.subTest(option=option):
                args = self.args(option)
                args.work = self.work.parent / str(option)
                args.work.mkdir()
                plan = build.selection(args)
                fit = self.fit(option == 'yes')
                build.stage(args.work, plan, self.binary, fit)
                root = args.work / 'stage'
                receipt = json.loads((root / 'receipt.json').read_bytes())
                self.assertEqual(receipt['inspection'], plan)
                self.assertEqual(bool(plan['patches']), option == 'yes')
                self.assertEqual(receipt['status'], 'private-stage-only')
                self.assertEqual([f['path'] for f in receipt['files']], [
                    'usr/bin/cut', 'usr/bin/grep', 'usr/share/licenses/toybox-dev/gpl-2.0.txt',
                    'usr/share/licenses/toybox-dev/license.txt'])
                for row in receipt['files']:
                    path = root / row['path']
                    self.assertEqual(path.stat().st_nlink, 1)
                    self.assertEqual(path.stat().st_mode & 0o7777, int(row['mode'], 8))
                    self.assertEqual(build.sha(path.read_bytes()), row['sha256'])
                for tool in ('cut', 'grep'):
                    path = root / 'usr/bin' / tool
                    self.assertEqual(path.read_bytes(), self.binary)
                    self.assertEqual(path.stat().st_mode & 0o7777, 0o555)
                if option != 'yes':
                    with self.assertRaises(ValueError):
                        build.bundle.pair_fit_members(self.binary, build.TOOLS, fit)

    def test_selection_rejects_drift(self):
        for name in ('base_sha256', 'preview_sha256', 'selection_sha256', 'record_sha256'):
            args = self.args()
            setattr(args, name, '0' * 64)
            with self.subTest(name=name), self.assertRaises(ValueError):
                build.selection(args)
        for edit in (lambda s, d: d.update({'from': 'default'}),
                     lambda s, d: s['patches'].clear(),
                     lambda s, d: s.update(overlay={}),
                     lambda s, d: s.update(package='base/wc'),
                     lambda s, d: s['patches'][0].update(license='0BSD')):
            with self.assertRaises(ValueError):
                build.selection(self.args('yes', edit))
        self.base['fixed'].append('cat')
        with self.assertRaises(ValueError):
            build.selection(self.args())

    def test_wrong_patch_even_with_matching_preview(self):
        self.correction.write_bytes(b'other')
        with self.assertRaises(ValueError):
            build.selection(self.args('yes'))
        self.correction.unlink()
        self.assertFalse(build.selection(self.args())['patches'])

    def test_wrong_fit_or_missing_notice(self):
        self.work.mkdir()
        plan = build.selection(self.args())
        bad = self.fit(False)
        bad['selection']['effective_table'] += '\nAPPLET(cat)'
        for fit in (bad, self.fit(True), dict(self.fit(False), sdk_stage_sha256='0' * 64)):
            with self.assertRaises(ValueError):
                build.stage(self.work, plan, self.binary, fit)
        with self.assertRaises(ValueError):
            build.stage(self.work, build.selection(self.args('yes')), self.binary, self.fit(False))
        missing = build.PKG.parent / 'no-package-notices'
        self.replace(build.bundle, 'ROOT', missing)
        with self.assertRaises(FileNotFoundError) as error:
            build.stage(self.work, plan, self.binary, self.fit(False))
        self.assertEqual(Path(error.exception.filename), missing / 'recipes/wc/LICENSE')
        self.assertFalse((self.work / 'stage').exists())

    def test_reject_changed_config_and_gpl_with_new_pins(self):
        for name in ('miniconfig', 'files/gpl-2.0.txt'):
            path = self.package / name
            original = path.read_bytes()
            path.write_bytes(b'other')
            self.base['inputs'][name] = build.sha(b'other')
            with self.subTest(name=name), self.assertRaises(ValueError):
                build.selection(self.args())
            path.write_bytes(original)
            self.base['inputs'][name] = build.sha(original)

    def test_failed_stage_readback(self):
        self.work.mkdir()
        plan = build.selection(self.args())
        with patch.object(build, 'read', side_effect=OSError('readback failed')):
            with self.assertRaisesRegex(OSError, 'readback failed'):
                build.stage(self.work, plan, self.binary, self.fit(False))
        self.assertTrue((self.work / 'pending/usr/bin/cut').is_file())
        self.assertFalse((self.work / 'stage').exists())

    def test_reject_existing_output_and_archive_drift(self):
        args = self.args()
        self.archive.write_bytes(b'drift')
        with self.assertRaises(ValueError):
            build.build(args)
        self.assertFalse(self.work.exists())
        self.archive.write_bytes(b'synthetic')
        args.tools_lock.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'unexpected tool lock'):
            build.build(args)
        self.assertFalse(self.work.exists())
        self.work.mkdir()
        with self.assertRaisesRegex(ValueError, 'fresh work'):
            build.build(args)
        (self.work / 'stage').mkdir()
        with self.assertRaises(ValueError):
            build.stage(self.work, build.selection(args), self.binary, self.fit(False))
        self.assertEqual(list((self.work / 'stage').iterdir()), [])

    def test_builder_failure_and_patch_forwarding(self):
        for option in (None, 'no', 'yes'):
            args = self.args(option)
            args.work = self.work.parent / str(option)
            with patch.object(build, 'toolchain', return_value={}), \
                    patch.object(build, 'run_tool', side_effect=subprocess.CalledProcessError(1, 'builder')) as run, \
                    patch.dict(os.environ, {'AETHER_DEVELOPMENT_CC': '1', 'ORIGINS_LINE_READ': 'yes'}):
                with self.assertRaises(subprocess.CalledProcessError):
                    build.build(args)
            cmd, env = run.call_args.args[:2]
            self.assertNotIn('AETHER_DEVELOPMENT_CC', env)
            self.assertNotIn('ORIGINS_LINE_READ', env)
            self.assertEqual('--line-read-patch' in cmd, option == 'yes')
            self.assertFalse((args.work / 'stage').exists())


if __name__ == '__main__':
    unittest.main()
