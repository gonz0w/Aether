# SPDX-License-Identifier: BSD-2-Clause
"""Disposable pkg-mgr installs from synthetic choice stages, without an SDK."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import origins_make_build_test as fixture
import origins_make_install as installer
import development_choices as media
from origins_make_install import build, intake, sha


class MakeInstall(unittest.TestCase):
    def setUp(self):
        factory = self.factory = fixture.MakeBuild()
        self.addCleanup(factory.doCleanups)
        factory.setUp()
        self.base = factory.root
        self.root = self.base / 'private'
        self.init(self.root)
        (self.base / 'COPYING').write_bytes(b'notice')
        (self.base / 'doc').mkdir()
        (self.base / 'doc/make.1').write_bytes(b'manual')
        factory.patched(patch.object(build.bundle, 'MAKE_LICENSE', sha(b'notice')))
        factory.patched(patch.object(build, 'MANUAL', sha(b'manual')))

    def init(self, root):
        root.mkdir(mode=0o700)
        subprocess.run(['make', '-s', '-f', 'mk/pkg.mk', 'ROOT=' + str(root), 'init-root'],
                       cwd=intake.PKG, check=True, timeout=10)
        intake.command(intake.STATE, 'init', root)

    def selection(self, label='out', **options):
        args = self.factory.args(**options)
        if options.get('correction'):
            preview = json.loads(args.preview.read_bytes())
            preview['selection']['patches'][0]['license'] = 'GPL-3.0-or-later'
            args.selection_sha256 = preview['selection_sha256'] = sha(
                build.choices.source.canonical(preview['selection']))
            args.preview.write_bytes(build.choices.source.canonical(preview))
            args.preview_sha256 = sha(args.preview.read_bytes())
        plan = build.selection(args)
        generated = {'build.sh': build.CORRECTED if plan['patches'] else build.SCRIPT,
                     'build.cfg': '1'*64, 'config.status': '2'*64, 'src/config.h': '3'*64}
        fit = dict(configure=['/bin/dash', './configure', '--prefix=/usr', '--build=aarch64-apple-darwin',
                              '--host=x86_64-linux-musl', *build.FIXED],
                   generated=generated, driver_sha256='4'*64, libgnu_sha256='5'*64,
                   record_sha256=args.record_sha256, provider_profile='development-make-recipes')
        work = self.base / label
        work.mkdir()
        (work / 'make.stripped.elf').write_bytes(fixture.executable())
        build.stage(work, self.base, plan, fit)
        args.root, args.stage = self.root, work / 'stage'
        args.receipt_sha256 = sha((args.stage / 'receipt.json').read_bytes())
        return args

    def view(self, *args):
        return subprocess.check_output(['sh', intake.PKG / 'bin/pkg-mgr', '--root', self.root,
                                        '--format', 'tsv', *args], timeout=15)

    def snapshot(self):
        return [(p.relative_to(self.root), p.lstat().st_mode, p.read_bytes() if p.is_file() else None)
                for p in sorted(self.root.rglob('*'))]

    def reject(self, args, error=ValueError):
        before = self.snapshot()
        with self.assertRaises(error):
            installer.install(args)
        self.assertEqual(self.snapshot(), before)

    def test_register_selected_stages(self):
        records = set()
        for i, flags in enumerate([{}, dict(profile='lean'), dict(correction=True),
                                   dict(profile='lean', explicit='yes')]):
            with self.subTest(flags=flags):
                if i:
                    self.root = self.base / f'private{i}'
                    self.init(self.root)
                args = self.selection(f'out{i}', **flags)
                with patch.dict(os.environ, USE='+grep-status', ORIGINS_DOCS='no'):
                    result = installer.install(args)
                record = (self.root / 'state/packages/make.tsv').read_bytes()
                self.assertEqual(sha(record), result)
                self.assertIn(args.receipt_sha256.encode(), record)
                self.assertIn(args.selection_sha256.encode(), record)
                records.add(result)
                names = [b'usr/bin/make', b'usr/share/licenses/make/copying.txt']
                if i != 1:
                    names.append(b'usr/share/man/man1/make.1')
                self.assertEqual(self.view('list'), b'make\t4.4.1\tdependency\n')
                self.assertEqual(self.view('owners'), b''.join(n + b'\tmake\n' for n in names))
                self.assertEqual(self.view('verify'), b'verified\tstaged-regular-files\n')
                self.assertEqual((self.root / 'state/world').read_bytes(), b'')
                self.reject(args)
        self.assertEqual(len(records), 4)

    def test_choice_media_require_exact_registered_variant(self):
        binary = fixture.executable().ljust(302960, b'\0')
        with patch.object(fixture, 'executable', return_value=binary), patch.object(media, 'ELF', sha(binary)):
            for name, flags in [('vanilla', {}), ('lean', dict(profile='lean')),
                                ('docs', dict(profile='lean', explicit='yes')),
                                ('corrected', dict(correction=True))]:
                with self.subTest(name=name):
                    self.root = self.base / ('registered-' + name)
                    self.init(self.root)
                    args = self.selection('stage-' + name, **flags)
                    args.record_sha256 = installer.install(args)
                    raw = media.pack(name, args)
                    self.assertEqual(len(raw), 688 * 512)
                    tag, *sizes = media.HEADER.unpack(raw[:64])
                    self.assertEqual(tag, b'AEDEVMC1')
                    self.assertEqual(sizes[:3], [302960, 6, 0 if name == 'lean' else 6])
                    self.assertEqual(raw[64:64+len(binary)], binary)
                    self.assertFalse(any(raw[64+sum(sizes):]))
                    self.assertIn((self.root / 'state/packages/make.tsv').read_bytes(), raw)
                    with self.assertRaises(ValueError):
                        media.pack('lean' if name != 'lean' else 'vanilla', args)
                    with patch.object(args, 'record_sha256', '0'*64), self.assertRaises(ValueError):
                        media.pack(name, args)
                    (self.root / 'stage/make/usr/bin/make').chmod(0o644)
                    with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                        media.pack(name, args)

    def test_implicit_and_explicit_defaults_stay_distinct(self):
        args = self.selection(explicit='yes')
        args.record_sha256 = installer.install(args)
        with self.assertRaisesRegex(ValueError, 'option source'):
            media.pack('vanilla', args)

    def test_pin_table_requires_exact_independent_input(self):
        path = self.base / 'pins'
        raw = bytes(range(256))
        media.write(path, raw)
        self.assertEqual(media.pins(path, sha(raw)), raw)
        with self.assertRaises(ValueError):
            media.pins(path, '0'*64)
        with self.assertRaises(FileExistsError):
            media.write(path, raw)
        for bad in (raw[:-1], raw + b'x', raw[:32] + raw[:224], bytes(32) + raw[32:]):
            with self.assertRaises(ValueError):
                media.validate_pins(bad, sha(bad))

    def test_wrong_pins_and_changed_receipt(self):
        args = self.selection()
        for field in ('base_sha256', 'preview_sha256', 'selection_sha256', 'receipt_sha256'):
            with patch.object(args, field, '0'*64):
                self.reject(args)
        path = args.stage / 'receipt.json'
        raw = path.read_bytes()
        path.write_bytes(raw + b' ')
        self.reject(args)
        original = json.loads(raw)
        for change in [dict(target='host'), dict(extra=1), dict(configure=[]), dict(inspection={}),
                       dict(recipe_sha256='0'*64), dict(record_sha256='0'*64), dict(files=[]),
                       dict(generated={**original['generated'], 'build.sh': build.CORRECTED})]:
            path.write_bytes(build.choices.source.canonical(dict(original, **change)))
            args.receipt_sha256 = sha(path.read_bytes())
            self.reject(args)

    def test_payload_boundaries(self):
        args = self.selection()
        stage = args.stage
        extra = stage / 'other'
        extra.mkdir()
        self.reject(args)
        extra.rmdir()
        extra.symlink_to(self.base / 'missing')
        self.reject(args)
        extra.unlink()
        for name in ['usr/bin/make', 'usr/share/licenses/make/copying.txt', 'usr/share/man/man1/make.1']:
            path = stage / name
            old, mode = path.read_bytes(), path.stat().st_mode & 0o777
            path.chmod(0o777)
            self.reject(args)
            path.chmod(mode)
            path.write_bytes(old + b'x')
            self.reject(args)
            path.write_bytes(old)
            extra = self.base / 'outside'
            path.rename(extra)
            self.reject(args, OSError)
            path.symlink_to(extra)
            self.reject(args)
            path.unlink()
            path.hardlink_to(extra)
            self.reject(args)
            extra.unlink()

    def test_refuse_cross_selection_and_replacement(self):
        vanilla = self.selection()
        original = vanilla.preview.read_bytes()
        selected = self.selection('corrected', correction=True)
        with patch.object(selected, 'stage', vanilla.stage), \
                patch.object(selected, 'receipt_sha256', vanilla.receipt_sha256):
            self.reject(selected)
        installer.install(selected)
        vanilla.preview.write_bytes(original)
        self.reject(vanilla)
        command = self.root / 'stage/make/usr/bin/make'
        command.chmod(0o644)
        with self.assertRaises(subprocess.CalledProcessError):
            self.view('verify')

    def test_pending_and_unsafe_roots(self):
        args = self.selection()
        linked = self.base / 'alias'
        linked.symlink_to(self.root)
        with patch.object(args, 'root', linked):
            self.reject(args)
        (self.root / '.replacement').mkdir()
        self.reject(args, subprocess.CalledProcessError)
        (self.root / '.replacement').rmdir()
        (self.root / 'state/world').write_text('unknown\n')
        self.reject(args, subprocess.CalledProcessError)
        (self.root / 'state/world').write_bytes(b'')
        (self.root / 'stage').mkdir()
        (self.root / 'stage/make').symlink_to(self.base / 'missing')
        self.reject(args)

    def register_other(self, args, name):
        other = self.root / 'stage/other' / name
        other.parent.mkdir(parents=True)
        other.write_bytes(b'previous')
        manifest = self.base / 'manifest'
        manifest.write_text(sha(b'previous') + f'\t8\t{name}\n')
        with patch.object(intake, 'publish') as publish:
            installer.install(args)
        fields = dict(row.split(b'\t')[1:] for row in publish.call_args.args[2].splitlines()
                      if row.startswith(b'evidence\t'))
        fields[b'package_name'] = b'other'
        fields[b'manifest_hash'] = b'sha256:' + sha(manifest.read_bytes()).encode()
        record = self.base / 'other.kv'
        record.write_bytes(b''.join(k + b'=' + v + b'\n' for k, v in fields.items()))
        deps = self.base / 'deps'
        deps.touch()
        intake.command(intake.STATE, 'register', self.root, manifest, record, deps)
        (self.root / 'state/world').write_bytes(b'other\n')

    def test_preserve_existing_package(self):
        args = self.selection()
        self.register_other(args, 'usr/bin/other')
        before = self.snapshot()
        installer.install(args)
        after = self.snapshot()
        for item in before:
            self.assertIn(item, after)
        self.assertEqual(self.view('list'), b'make\t4.4.1\tdependency\nother\t4.4.1\texplicit\n')
        self.assertEqual(self.view('verify'), b'verified\tstaged-regular-files\n')

    def test_conflicting_owner(self):
        args = self.selection()
        self.register_other(args, 'usr/bin/make')
        self.reject(args, subprocess.CalledProcessError)
        self.assertEqual(self.view('owners'), b'usr/bin/make\tother\n')

    def test_record_publish_interruption(self):
        args = self.selection()
        rename = Path.rename

        def interrupt(path, dest):
            if dest == self.root / 'state/packages/make.tsv':
                raise KeyboardInterrupt
            return rename(path, dest)

        with patch.object(Path, 'rename', interrupt):
            self.reject(args, KeyboardInterrupt)
        installer.install(args)


if __name__ == '__main__':
    unittest.main()
