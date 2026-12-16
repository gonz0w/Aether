# SPDX-License-Identifier: BSD-2-Clause
"""Host-only Make build controls. No upstream execution or external checkout."""
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import origins_make_build as build
from development_bundle_test import executable

fixtures = importlib.import_module('origins-choice-cases')


class MakeBuild(unittest.TestCase):
    def patched(self, change):
        self.addCleanup(change.stop)
        return change.start()

    def setUp(self):
        case = self.case = fixtures.ChoiceTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.base['fixed'] = build.FIXED
        case.base_pin = build.sha(fixtures.encode(case.base))
        self.root = case.root
        self.patched(patch.object(build.bundle, 'MAKE_SOURCE', build.sha(b'synthetic')))
        self.patched(patch.object(build, 'ROOT', self.root))
        self.work = self.root / 'userland/build/out'
        self.work.parent.mkdir(mode=0o700, parents=True)

    def args(self, **options):
        preview = self.case.make(**options)
        raw = fixtures.encode(preview)
        self.case.preview.write_bytes(raw)
        return SimpleNamespace(packages=self.root, preview=self.case.preview, work=self.work,
                               sdk=self.root, tools_lock=self.root / 'lock', archive=self.root / 'archive',
                               record_sha256=self.case.base['inputs']['source.kv'],
                               preview_sha256=build.sha(raw), base_sha256=self.case.base_pin,
                               selection_sha256=preview['selection_sha256'])

    def test_stage_choices(self):
        notice, manual = b'notice', b'manual'
        self.patched(patch.object(build.bundle, 'MAKE_LICENSE', build.sha(notice)))
        self.patched(patch.object(build, 'MANUAL', build.sha(manual)))
        (self.root / 'COPYING').write_bytes(notice)
        (self.root / 'doc').mkdir()
        for i, (flags, docs) in enumerate([({}, True), (dict(profile='lean'), False),
                (dict(explicit='no'), False), (dict(profile='lean', explicit='yes'), True)]):
            work = self.root / str(i)
            work.mkdir()
            (work / 'make.stripped.elf').write_bytes(executable())
            plan = build.selection(self.args(**flags))
            self.assertEqual(plan['patches'], [])
            (self.root / 'doc/make.1').write_bytes(manual if docs else b'unused')
            build.stage(work, self.root, plan, {})
            stage = work / 'stage'
            receipt = json.loads((stage / 'receipt.json').read_bytes())
            self.assertEqual(receipt['inspection'], plan)
            paths = {'usr/bin/make': 0o755, 'usr/share/licenses/make/copying.txt': 0o644}
            if docs:
                paths['usr/share/man/man1/make.1'] = 0o644
            self.assertEqual({str(p.relative_to(stage)) for p in (stage / 'usr').rglob('*')
                              if p.is_file()}, set(paths))
            self.assertEqual(receipt['files'], [
                dict(path=n, mode=oct(m), sha256=build.sha((stage / n).read_bytes()),
                     size=(stage / n).stat().st_size) for n, m in paths.items()])
            for n, m in paths.items():
                self.assertEqual((stage / n).stat().st_mode & 0o7777, m)
        self.assertFalse((self.root / 'executed').exists())

    def test_preflight(self):
        for field in ('preview_sha256', 'selection_sha256', 'base_sha256'):
            args = self.args()
            setattr(args, field, '0'*64)
            with self.assertRaises(ValueError):
                build.selection(args)
        with self.assertRaises(ValueError):
            build.selection(self.args(overlay=True))
        args = self.args()
        (self.case.package / 'source.kv').write_bytes(b'drift')
        with self.assertRaises(ValueError):
            build.selection(args)
        self.work.symlink_to(self.root / 'absent')
        with self.assertRaisesRegex(ValueError, 'fresh work'):
            build.build(args)
        self.work.unlink()
        self.work.mkdir()
        with self.assertRaisesRegex(ValueError, 'fresh work'):
            build.build(args)

    def test_pinned_single_hunk(self):
        src = self.root / 'build.sh'
        original = b'line\n' * 90 + b'old\n'
        src.write_bytes(original)
        self.patched(patch.object(build, 'SCRIPT', build.sha(original)))
        changed = b'line\n' * 90 + b'new\n' * 9
        self.patched(patch.object(build, 'CORRECTED', build.sha(changed)))
        self.assertEqual(build.bootstrap_script(self.root, self.root, []), build.SCRIPT)
        self.assertEqual(src.read_bytes(), original)
        path = self.root / 'files/grep-status.patch'
        path.parent.mkdir()
        raw = b'--- a/build.sh\n+++ b/build.sh\n@@ -91 +91,9 @@\n-old\n' + b'+new\n' * 9
        item = dict(file='files/grep-status.patch', license='GPL-3.0-or-later', sha256=build.sha(raw))
        for bad in (raw.replace(b'91', b'90'), raw.replace(b'new', b'bad'), raw + b'x', raw * 100):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                build.bootstrap_script(self.root, self.root, [dict(item, sha256=build.sha(bad))])
            self.assertEqual(src.read_bytes(), original)
        path.write_bytes(raw)
        for bad in (dict(item, sha256='0'*64), dict(item, file='other'), dict(item, license='other')):
            with self.assertRaises(ValueError):
                build.bootstrap_script(self.root, self.root, [bad])
        build.bootstrap_script(self.root, self.root, [item])
        self.assertEqual(src.read_bytes(), changed)
        with self.assertRaisesRegex(ValueError, 'preimage'):
            build.bootstrap_script(self.root, self.root, [item])

    def test_failed_build_never_stages(self):
        args = self.args()
        args.archive.write_bytes(b'synthetic')
        provider = self.root / 'provider.py'
        provider.write_text("def extract(archive, destination):\n    pass\n")
        self.patched(patch.object(build, 'PROVIDERS', provider))
        self.patched(patch.object(build, 'toolchain', return_value=dict(clang=self.root, lld=self.root)))
        self.patched(patch.object(build, 'bootstrap_script', return_value=build.SCRIPT))
        self.patched(patch.object(build, 'compile_make', side_effect=ValueError('compile stopped')))
        with self.assertRaisesRegex(ValueError, 'compile stopped'):
            build.build(args)
        self.assertFalse((self.work / 'stage').exists())
        self.assertFalse((self.work / 'pending').exists())

    def test_payload_drift_and_collision(self):
        plan = build.selection(self.args())
        self.work.mkdir()
        binary = self.work / 'make.stripped.elf'
        binary.write_bytes(b'invalid')
        with self.assertRaisesRegex(ValueError, 'ELF'):
            build.stage(self.work, self.root, plan, {})
        binary.write_bytes(executable())
        (self.root / 'COPYING').write_bytes(b'notice')
        with self.assertRaisesRegex(ValueError, 'notice'):
            build.stage(self.work, self.root, plan, {})
        self.patched(patch.object(build.bundle, 'MAKE_LICENSE', build.sha(b'notice')))
        (self.root / 'doc').mkdir()
        (self.root / 'doc/make.1').write_bytes(b'manual')
        with self.assertRaisesRegex(ValueError, 'manual'):
            build.stage(self.work, self.root, plan, {})
        self.assertFalse((self.work / 'stage').exists())
        self.patched(patch.object(build, 'MANUAL', build.sha(b'manual')))
        (self.work / 'stage').symlink_to(self.root / 'absent')
        with self.assertRaisesRegex(ValueError, 'occupied'):
            build.stage(self.work, self.root, plan, {})
        self.assertTrue((self.work / 'stage').is_symlink())

    def test_process_configuration(self):
        src = self.root
        (src / 'src').mkdir()
        (src / 'build.cfg').write_text("CC='cc'\nAR='ar'\nprefix='/usr'\n")
        (src / 'config.status').write_bytes(b'generated')
        (src / 'build.sh').write_bytes(b'script')
        header = src / 'src/config.h'
        header.write_text('#define vfork fork\n#define HAVE_WORKING_FORK 1\n'
                          '/* #undef ENABLE_NLS */\n/* #undef HAVE_GUILE */\n/* #undef MAKE_LOAD */\n')
        env = dict(CC='cc', AR='ar')
        build.configuration(src, env, build.sha(b'script'))
        header.write_bytes(header.read_bytes() + b'#define USE_POSIX_SPAWN 1\n')
        with self.assertRaisesRegex(ValueError, 'process'):
            build.configuration(src, env, build.sha(b'script'))


if __name__ == '__main__':
    unittest.main()
