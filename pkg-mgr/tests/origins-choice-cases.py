#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic input and subprocess oracles for the read-only choice consumer."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).with_name('origins_choices.py')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.preview = self.root / 'preview.json'
        self.series = self.root / 'series.json'
        self.package = self.root / 'base/make/4.4.1'
        self.package.mkdir(parents=True)
        self.source = dict(record_type='source', source_uri='https://example.invalid/example',
                           source_kind='release-archive', source_hash_alg='sha256',
                           source_hash=sha(b'synthetic'), source_size='9', verification_result='defer',
                           result_label='source-authenticity-not-proven')
        inputs = {'source.kv': ''.join(f'{k}={v}\n' for k, v in self.source.items()).encode(),
                  'package.mk.in': b'$(shell touch executed)\n', 'phases.sh.in': b'touch executed\n'}
        for name, raw in inputs.items():
            (self.package / name).write_bytes(raw)
        self.base = dict(package='base/make', version='4.4.1', fixed=['--disable-nls'],
                         inputs={k: sha(v) for k, v in inputs.items()})
        self.base_pin = sha(encode(self.base))

    def make(self, profile='default', explicit=None, correction=False, overlay=False):
        docs = explicit or ('no' if profile == 'lean' else 'yes')
        reason = 'explicit' if explicit else ('profile' if profile == 'lean' else 'default')
        options = {'docs': docs, 'grep-status': 'yes' if correction else 'no'}
        decisions = {'docs': {'default': 'yes', 'value': docs, 'from': reason},
                     'grep-status': {'default': 'no', 'value': options['grep-status'],
                                     'from': 'explicit' if correction else 'default'}}
        selected = dict(copy.deepcopy(self.base), options=options, environment={'ORIGINS_DOCS': docs},
                        patches=[])
        if correction or overlay:
            for name in (['files/grep-status.patch'] if correction else ['two.patch', 'one.patch']):
                file = (self.package if correction else self.root) / name
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(b'synthetic patch ' + name.encode())
                selected['patches'].append(dict(file=name, sha256=sha(file.read_bytes()),
                                                license='BSD-2-Clause'))
        if overlay:
            series = dict(schema='origins-overlay-v1', name='test', owner='local',
                          package='base/make', version='4.4.1', base_sha256=self.base_pin,
                          patches=selected['patches'])
            self.series.write_bytes(json.dumps(series).encode())
            selected['overlay'] = dict(name='test', owner='local', sha256=sha(self.series.read_bytes()))
        return dict(schema='origins-choices-v1', status='preview-only', profile=profile,
                    decisions=decisions, base_sha256=self.base_pin, selection=selected,
                    modification='patches-selected' if selected['patches'] else 'vanilla',
                    source=self.source, selection_sha256=sha(encode(selected)))

    def check(self, plan, error=None, *, series=False, pin=None, base=None, selection=None,
              package='base/make', raw=None, code=2):
        data = raw if raw is not None else (json.dumps(plan, sort_keys=True, indent=2)+'\n').encode()
        self.preview.write_bytes(data)
        cmd = [sys.executable, '-B', TOOL, package, self.root, self.preview, pin or sha(data),
               base or self.base_pin, selection or plan['selection_sha256']]
        if series:
            cmd.append(self.series)
        def snapshot():
            return {p: sha(p.read_bytes()) for p in self.root.rglob('*')
                    if p.is_file() and not p.is_symlink()}
        before = snapshot()
        run = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=5,
                             env={'PATH': os.defpath, 'USE': '-docs', 'ORIGINS_DOCS': 'no'})
        self.assertEqual(before, snapshot())
        self.assertFalse((self.root / 'executed').exists())
        if error:
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertIn(error.encode(), run.stderr)
            self.assertEqual(run.stdout, b'')
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, b'')
        out = json.loads(run.stdout)
        self.assertEqual(run.stdout, encode(out))
        self.assertEqual(out['status'], 'inspection-only')
        self.assertEqual(out['eligibility'], 'not-evaluated')
        self.assertEqual(out['closure'], 'unresolved')
        self.assertEqual(out['selection_sha256'], plan['selection_sha256'])
        self.assertEqual(out['options'], [{'name': k, 'value': v}
                         for k, v in sorted(plan['selection']['options'].items())])
        self.assertEqual(out['patches'], plan['selection']['patches'])
        self.assertEqual(out['environment'], plan['selection']['environment'])
        return out

    def test_x11_source_only(self):
        for name, version, setting in [('desktop/xorg-server', '21.1.26', 'Xvfb'),
                                       ('desktop/xtrans', '1.6.0', 'UNIXCONN')]:
            directory = self.root / name / version
            directory.mkdir(parents=True)
            raw = (self.package / 'source.kv').read_bytes()
            (directory / 'source.kv').write_bytes(raw)
            base = dict(package=name, version=version, inputs={'source.kv': sha(raw)}, fixed=[setting])
            pin = sha(encode(base))
            selected = dict(base, options={}, environment={}, patches=[])
            plan = dict(schema='origins-choices-v1', status='preview-only', profile='default',
                        decisions={}, base_sha256=pin, selection=selected, modification='vanilla',
                        source=self.source, selection_sha256=sha(encode(selected)))
            self.check(plan, package=name, base=pin)
            selected['options']['nvdriver'] = 'yes'
            plan['selection_sha256'] = sha(encode(selected))
            self.check(plan, 'CHOICE-MISMATCH', package=name, base=pin)

    def test_manuals_and_ordered_series(self):
        for args in ({}, dict(profile='lean'), dict(profile='lean', explicit='yes'),
                     dict(explicit='no'), dict(correction=True), dict(overlay=True)):
            with self.subTest(args=args):
                plan = self.make(**args)
                out = self.check(plan, series='overlay' in args)
                self.assertEqual(out['modification'], plan['modification'])
                self.assertEqual(out.get('overlay'), plan['selection'].get('overlay'))

    def test_local_intent_and_format(self):
        plan = self.make()
        for key in ('pin', 'base', 'selection'):
            self.check(plan, 'IDENTITY-MISMATCH', **{key: '0'*64})
        self.check(plan, 'PACKAGE-MISMATCH', package='base/dash')
        self.check(plan, 'PIN-INVALID', base='bad')
        self.check(plan, 'PIN-INVALID', selection='A'*64)
        self.check(plan, 'PIN-INVALID', pin='bad')
        self.check(plan, 'DUPLICATE-KEY', raw=b'{"status":"preview-only",'+encode(plan)[1:])
        self.check(plan, 'LIMIT-EXCEEDED', raw=b'[' * 9 + b']' * 9)
        self.check(plan, 'LIMIT-EXCEEDED', raw=b'x'*1048577)
        self.check(plan, 'FORMAT-INVALID', raw=b'{"value":null}')
        self.check(dict(plan, extra=True), 'FORMAT-INVALID')
        self.check(dict(plan, status='trusted'), 'UNSUPPORTED')
        self.check(dict(plan, modification='patches-selected'), 'PATCH-MISMATCH')
        self.check(dict(plan, source=dict(self.source, verification_result='ok')), 'SOURCE-MISMATCH')

    def test_reject_inconsistent_decisions_even_with_new_pins(self):
        for field, value in [('from', 'profile'), ('default', 'no'), ('value', 'no')]:
            plan = self.make()
            plan['decisions']['docs'][field] = value
            self.check(plan, 'CHOICE-MISMATCH')
        for key, value in [('options', {'docs':'yes', 'unknown':'yes'}),
                           ('environment', {'ORIGINS_DOCS':'no'}), ('environment', {'PATH':'/'}),
                           ('patches', [dict(file='absent.patch')])]:
            plan = self.make()
            plan['selection'][key] = value
            plan['selection_sha256'] = sha(encode(plan['selection']))
            self.check(plan, 'PATCH-MISMATCH' if key == 'patches' else 'CHOICE-MISMATCH')
        plan = self.make(correction=True)
        plan['decisions']['grep-status']['from'] = 'default'
        self.check(plan, 'CHOICE-MISMATCH')

    def test_overlay_is_explicit_and_bound(self):
        self.check(self.make(), 'PATCH-MISMATCH', series=True)
        plan = self.make(overlay=True)
        self.check(plan, 'PATCH-MISMATCH')
        for key, value in [('base_sha256', '0'*64), ('owner', 'base'), ('package', 'base/wc'),
                           ('patches', list(reversed(plan['selection']['patches'])))]:
            revised = self.make(overlay=True)
            record = json.loads(self.series.read_bytes())
            record[key] = value
            self.series.write_bytes(encode(record))
            revised['selection']['overlay']['sha256'] = sha(self.series.read_bytes())
            revised['selection_sha256'] = sha(encode(revised['selection']))
            self.check(revised, 'OVERLAY-MISMATCH', series=True)
        plan = self.make(overlay=True)
        self.series.write_bytes(self.series.read_bytes()+b'\n')
        self.check(plan, 'IDENTITY-MISMATCH', series=True)
        for key in ('sha256', 'file'):
            plan = self.make(overlay=True)
            patches = plan['selection']['patches']
            patches[1][key] = patches[0][key]
            record = json.loads(self.series.read_bytes())
            record['patches'] = patches
            self.series.write_bytes(encode(record))
            plan['selection']['overlay']['sha256'] = sha(self.series.read_bytes())
            plan['selection_sha256'] = sha(encode(plan['selection']))
            self.check(plan, 'PATCH-MISMATCH', series=True)

    def test_drift_and_file_boundaries(self):
        plan = self.make(overlay=True)
        for file in [self.package / 'source.kv', self.package / 'phases.sh.in',
                     self.package / 'package.mk.in', self.root / 'two.patch']:
            original = file.read_bytes()
            file.write_bytes(original+b'!')
            self.check(plan, 'IDENTITY-MISMATCH', series=True)
            file.write_bytes(original)
        patch = self.root / 'one.patch'
        other = patch.rename(self.root / 'other')
        self.check(plan, 'IO-ERROR', code=1, series=True)
        patch.symlink_to(other)
        self.check(plan, 'IO-ERROR', code=1, series=True)
        patch.unlink()
        os.link(other, patch)
        self.check(plan, 'FILE-TYPE-INVALID', series=True)
        patch.unlink()
        os.mkfifo(patch)
        self.check(plan, 'FILE-TYPE-INVALID', series=True)
        patch.unlink()
        other.rename(patch)
        self.check(plan, series=True)
        other_dir = self.package.rename(self.package.with_name('elsewhere'))
        self.package.symlink_to(other_dir)
        self.check(plan, 'PATH-INVALID', series=True)

    def test_fixed_and_development_packages(self):
        for package, version, fixed in [
                ('base/dash', '0.5.13.5', ['--without-libedit']),
                ('base/toybox', '0.8.14', ['cat', 'wc']),
                ('base/toybox-dev', '0.8.14', ['grep', 'cut']),
                ('base/wc', '0.8.14', ['wc'])]:
            directory = self.root / package / version
            directory.mkdir(parents=True, exist_ok=True)
            plan = self.make()
            selected = plan['selection']
            selected.update(package=package, version=version, fixed=fixed)
            for name in selected['inputs']:
                (directory / name).write_bytes((self.package / name).read_bytes())
            files = ['files/gpl-2.0.txt']
            if package == 'base/wc':
                files = ['base/toybox/0.8.14/files/gpl-2.0.txt']
            if package != 'base/dash':
                files.append('miniconfig')
            for name in files:
                path = (self.root if name.startswith('base/') else directory) / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text('fixture')
                selected['inputs'][name] = sha(path.read_bytes())
            selected['options'].pop('grep-status')
            plan['decisions'].pop('grep-status')
            if package != 'base/dash':
                selected.update(options={}, environment={})
                plan['decisions'] = {}
            if package == 'base/toybox-dev':
                selected['options']['line-read'] = 'no'
                plan['decisions']['line-read'] = {'default':'no', 'value':'no', 'from':'default'}
            base = {key:selected[key] for key in ('package', 'version', 'fixed', 'inputs')}
            pin = plan['base_sha256'] = sha(encode(base))
            plan['selection_sha256'] = sha(encode(selected))
            self.check(plan, package=package, base=pin)
            if package == 'base/toybox-dev':
                file = directory / 'files/line-read.patch'
                file.write_bytes(b'example correction')
                plan['modification'] = 'patches-selected'
                plan['decisions']['line-read'].update({'value':'yes', 'from':'explicit'})
                selected['options']['line-read'] = 'yes'
                selected['patches'] = [dict(file='files/line-read.patch', license='BSD-2-Clause',
                                            sha256=sha(file.read_bytes()))]
                plan['selection_sha256'] = sha(encode(selected))
                self.check(plan, package=package, base=pin)
            (directory / files[-1]).write_bytes(b'changed')
            self.check(plan, 'IDENTITY-MISMATCH', package=package, base=pin)

    def test_patch_selection_and_paths(self):
        plan = self.make(overlay=True)
        plan['selection']['options']['grep-status'] = 'yes'
        plan['decisions']['grep-status'].update({'value':'yes', 'from':'explicit'})
        plan['selection_sha256'] = sha(encode(plan['selection']))
        self.check(plan, 'PATCH-MISMATCH', series=True)
        for name in ('../escape.patch', '/bad.patch', 'files/other.patch'):
            plan = self.make(correction=True)
            plan['selection']['patches'][0]['file'] = name
            plan['selection_sha256'] = sha(encode(plan['selection']))
            self.check(plan, 'PATCH-MISMATCH')
        plan = self.make(overlay=True)
        record = json.loads(self.series.read_bytes())
        record['patches'][0]['file'] = '../two.patch'
        self.series.write_bytes(encode(record))
        plan['selection']['patches'] = record['patches']
        plan['selection']['overlay']['sha256'] = sha(self.series.read_bytes())
        plan['selection_sha256'] = sha(encode(plan['selection']))
        self.check(plan, 'FORMAT-INVALID', series=True)
        plan = self.make(overlay=True)
        self.series.write_bytes(b' '*8193)
        plan['selection']['overlay']['sha256'] = sha(self.series.read_bytes())
        plan['selection_sha256'] = sha(encode(plan['selection']))
        self.check(plan, 'LIMIT-EXCEEDED', series=True)

    def test_delivery_and_input_limits(self):
        plan = self.make()
        raw = encode(plan)
        self.preview.write_bytes(raw)
        cmd = [sys.executable, '-B', TOOL, 'base/make', self.root, self.preview,
               sha(raw), self.base_pin, plan['selection_sha256']]
        reader, writer = os.pipe()
        os.close(reader)
        try:
            result = subprocess.run(cmd, stdout=writer, stderr=subprocess.PIPE, timeout=5)
        finally:
            os.close(writer)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'IO-ERROR', result.stderr)
        cmd[4] = self.root / ('a/' * 64) / 'preview'
        result = subprocess.run(cmd, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b'')
        self.assertIn(b'PATH-INVALID', result.stderr)

    def test_cli(self):
        for args, code in [([], 64), (['--help'], 0), (['--version'], 0)]:
            result = subprocess.run([sys.executable, '-B', TOOL, *args], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, code)
            self.assertTrue(result.stderr if code else result.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
