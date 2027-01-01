# SPDX-License-Identifier: BSD-2-Clause
"""Notice collection identity and rejection controls without upstream inputs."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import r1_notices as notices
import r1_openzfs_notices as overlays


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / 'root'
        for name, raw in {
            'scripts/r1-openzfs-compile.json': b'{"actions": []}',
            'scripts/r1_openzfs_support.py': b'ZSTD = ()\nCRYPTO = ()\nSPL = {}\nBASELINE = {}\n',
            'user/storage/openzfs-volume/r1-source-overlays/inputs.json': b'{}',
            'LICENSE': b'Aether notice', 'userland/LICENSE': b'Userland notice',
            'sys-init/LICENSE': b'Init notice', 'pkg-mgr/LICENSE': b'Package notice',
            'boot/LICENSE-Limine-Protocol.txt': b'Protocol notice',
            '.deps/limine/LICENSE': b'Boot notice',
            'pkg-mgr/recipes/bytecount/LICENSE': b'Bytecount notice',
            'pkg-mgr/recipes/wc/LICENSE': b'Wc notice',
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        self.tools = {n: self.base / n / 'bin' / n for n in ('zig', 'rustc')}
        for name, path in self.tools.items():
            file = path.parent.parent / ('LICENSE' if name == 'zig' else 'share/doc/rust/COPYRIGHT-library.html')
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes((name + ' notice').encode())
        self.archives = {}
        for i, (name, prefix) in enumerate(notices.ARCHIVES.items()):
            path = self.base / ('archive-' + str(i))
            self.archive(path, [(prefix + ('debian/copyright' if name.startswith('musl_') else 'LICENSE'), b'Upstream notice')])
            self.archives[name] = path

    def archive(self, path, rows):
        with tarfile.open(path, 'w') as tar:
            for name, data in rows:
                member = tarfile.TarInfo(name)
                if data is None:
                    member.type, member.linkname = tarfile.SYMTYPE, 'target'
                    tar.addfile(member)
                else:
                    member.size = len(data)
                    tar.addfile(member, io.BytesIO(data))

    def collect(self, label):
        dest = self.base / label
        return notices.collect(self.root, self.archives, self.tools, dest), dest

    def overlay_fixture(self, rows, collect=overlays.supplement):
        path = self.base / 'overlays.tar'
        self.archive(path, rows)
        with patch.object(overlays, 'ARCHIVE_SHA256', notices.digest(path.read_bytes())):
            return collect(path)

    def test_overlay_supplement_preserves_source_and_text(self):
        prefix = notices.ARCHIVES[overlays.ARCHIVE]
        text = b'/* Copyright example */'
        raw = text + b'\nint value;'
        pins = dict.fromkeys(overlays.NOTICES, notices.digest(text))
        rows = [(prefix + name, raw) for name in pins]
        with patch.object(overlays, 'NOTICES', pins):
            data = self.overlay_fixture(rows)
            self.assertEqual(data, self.overlay_fixture(rows))
        files = json.loads(data)['files']
        self.assertEqual(len(files), 8)
        for name in pins:
            self.assertEqual(files[name], dict(source=prefix + name, source_sha256=notices.digest(raw),
                                               extraction='license-comments', sha256=notices.digest(text),
                                               text=text.decode()))

    def test_support_headers_are_separate_and_both_required(self):
        prefix = notices.ARCHIVES[overlays.ARCHIVE]
        paths = ('lib/libspl/include/os/linux/sys/vfs.h', 'module/zstd/include/zstd_compat_wrapper.h')
        self.assertEqual(set(overlays.SUPPORT_HEADERS), set(paths))
        self.assertTrue(set(paths).isdisjoint(overlays.NOTICES))
        rows = [(prefix + next(iter(overlays.NOTICES)), b'/* Copyright unrelated */')]
        expected = {}
        for name in paths:
            text = ('/* Copyright ' + name + ' */').encode()
            rows.append((prefix + name, text))
            expected[name] = notices.digest(text)
        with patch.object(overlays, 'SUPPORT_HEADERS', expected):
            files = json.loads(self.overlay_fixture(rows, overlays.support_headers))['files']
            self.assertEqual({k: v['sha256'] for k, v in files.items()}, expected)
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                self.overlay_fixture(rows[:-1], overlays.support_headers)
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.overlay_fixture(rows[:-1] + [(rows[-1][0], rows[1][1])], overlays.support_headers)

    def test_tunables_headers_require_exact_independent_notices(self):
        paths = ('lib/libspl/include/string.h', 'lib/libspl/include/stdlib.h',
                 'lib/libspl/include/sys/tunables.h')
        self.check_header_selection(paths, 'TUNABLES_HEADERS', overlays.tunables_headers)

    def test_architecture_headers_require_exact_independent_notices(self):
        paths = ('lib/libspl/include/os/linux/sys/ia32/asm_linkage.h',
                 'lib/libspl/include/sys/isa_defs.h')
        self.assertTrue(set(paths).isdisjoint(overlays.TUNABLES_HEADERS))
        self.check_header_selection(paths, 'ARCHITECTURE_HEADERS', overlays.architecture_headers)

    def check_header_selection(self, paths, selection, collect):
        prefix = notices.ARCHIVES[overlays.ARCHIVE]
        self.assertEqual(set(getattr(overlays, selection)), set(paths))
        self.assertTrue(set(paths).isdisjoint(overlays.NOTICES | overlays.SUPPORT_HEADERS))
        bodies = {name: f'/* Copyright {name} */'.encode() for name in paths}
        pins = {name: notices.digest(body) for name, body in bodies.items()}
        rows = [(prefix + name, body + b'\nint example;') for name, body in bodies.items()]
        unrelated = (prefix + next(iter(overlays.SUPPORT_HEADERS)), b'/* Copyright other */')
        with patch.object(overlays, selection, pins):
            data = self.overlay_fixture([unrelated, *rows], collect)
            self.assertEqual(data, self.overlay_fixture([unrelated, *rows], collect))
            record = json.loads(data)
            reordered = json.loads(self.overlay_fixture(rows[::-1], collect))
            self.assertNotEqual(record['archive_sha256'], reordered['archive_sha256'])
            files = record['files']
            self.assertEqual(files, reordered['files'])
            self.assertEqual(set(files), set(paths))
            for name, (source, raw) in zip(paths, rows):
                self.assertEqual(files[name], dict(source=source, source_sha256=notices.digest(raw),
                                                   extraction='license-comments', sha256=pins[name],
                                                   text=bodies[name].decode()))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                self.overlay_fixture(rows[:-1] + [unrelated], collect)
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.overlay_fixture(rows[:-1] + [(rows[-1][0], rows[0][1])], collect)

    def test_overlay_supplement_refuses_archive_before_parsing(self):
        with patch.object(tarfile, 'open') as parser, self.assertRaisesRegex(ValueError, 'archive'):
            overlays.supplement(self.archives[overlays.ARCHIVE])
        parser.assert_not_called()

    def test_overlay_supplement_refuses_bad_members_and_notices(self):
        name = next(iter(overlays.NOTICES))
        path = notices.ARCHIVES[overlays.ARCHIVE] + name
        text = b'/* Copyright example */'
        with patch.object(overlays, 'NOTICES', {name: notices.digest(text)}):
            for rows, error in [
                ([(path + '.other', text)], 'incomplete'),
                ([(path, None)], 'invalid'),
                ([(path, text), (path, text)], 'invalid'),
                ([(path, b'/* Copyright changed */')], 'changed'),
            ]:
                with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, error):
                    self.overlay_fixture(rows)
            with patch.object(overlays, 'MAX_MEMBER', len(text) - 1), self.assertRaisesRegex(ValueError, 'invalid'):
                self.overlay_fixture([(path, text)])

    def test_deterministic_complete_notice_identity(self):
        first, a = self.collect('first')
        second, b = self.collect('second')
        self.assertEqual(first, second)
        self.assertEqual((a / 'index.json').read_bytes(), (b / 'index.json').read_bytes())
        for entry in first['files']:
            raw = (a / entry['output']).read_bytes()
            self.assertEqual(notices.digest(raw), entry['sha256'])
            self.assertEqual(raw, (b / entry['output']).read_bytes())
        self.assertEqual(set(first['archives']), set(notices.ARCHIVES))
        self.assertEqual({e['source'] for e in first['files'] if e['origin'] == 'installed-runtime-notices'},
                         {'zig/LICENSE', 'rust/COPYRIGHT-library.html'})

    def test_requires_fresh_output_and_complete_input_set(self):
        _, folder = self.collect('first')
        with self.assertRaises(FileExistsError):
            notices.collect(self.root, self.archives, self.tools, folder)
        with self.assertRaises(ValueError):
            notices.collect(self.root, {}, self.tools, self.base / 'absent')
        self.assertFalse((self.base / 'absent').exists())

    def test_rejects_duplicate_unsafe_and_linked_archive_members(self):
        key = 'musl-1.2.6.tar.gz'
        name = notices.ARCHIVES[key] + 'COPYRIGHT'
        for i, rows in enumerate(([(name, b'a'), (name, b'b')],
                                  [(name, b'a'), ('./' + name, b'b')],
                                  [('../escape', b'x')], [(name, None)])):
            self.archive(self.archives[key], rows)
            with self.assertRaises(ValueError):
                self.collect('bad-' + str(i))
            self.assertFalse((self.base / ('bad-' + str(i)) / 'index.json').exists())

    def test_runtime_and_local_links_are_refused(self):
        path = self.root / 'LICENSE'
        target = path.with_name('other')
        path.rename(target)
        path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.collect('linked')

    def test_output_budget_leaves_no_success_index(self):
        with patch.object(notices, 'MAX_OUTPUT', 1), self.assertRaises(ValueError):
            self.collect('large')
        self.assertFalse((self.base / 'large' / 'index.json').exists())

    def test_preserves_inline_exceptions_and_excludes_unselected_files(self):
        raw = b'/* Copyright holder */\nint value;\n/* Permission granted. */\n'
        text, kind = notices.notice_bytes('src/xdr.c', raw)
        self.assertEqual(text, b'/* Copyright holder */\n\n/* Permission granted. */')
        self.assertEqual(kind, 'license-comments')
        self.assertFalse(notices.selected('toybox_0.8.15+dfsg.orig.tar.xz', 'toys/posix/grep.c', set()))
        self.assertFalse(notices.selected('openzfs-71a9f.tar.gz', 'module/os/linux/spl/THIRDPARTYLICENSE.gplv2', set()))
        self.assertFalse(notices.selected('musl_1.2.6-2.debian.tar.xz', 'debian/patches/static-pie.patch', set()))
        self.assertTrue(notices.selected('openzfs-71a9f.tar.gz', 'module/zstd/zstd-in.c', set()))


if __name__ == '__main__':
    unittest.main()
