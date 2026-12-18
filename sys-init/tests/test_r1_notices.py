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
