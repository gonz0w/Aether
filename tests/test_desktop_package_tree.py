# SPDX-License-Identifier: BSD-2-Clause
"""Installed OpenZFS desktop tree and cold evidence, without running a guest."""
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from compression import zstd
from unittest.mock import Mock, patch

from desktop_vm import installed, package_tree


class PersonalSlate(unittest.TestCase):
    def test_diagnostic_changes_only_the_terminal(self):
        fixtures = Path(__file__).resolve().parents[1] / 'pkg-mgr/fixtures/desktop-development'
        stock = json.loads((fixtures / 'installed-visible-personal-r1.json').read_bytes())
        key = 'installed/aether-terminal'
        original = stock['files'].pop(key)
        for suffix in ('diagnostic', 'geometry'):
            path = fixtures / f'installed-visible-xcb-{suffix}.json'
            probe = json.loads(path.read_bytes())
            self.assertNotEqual(original, probe['files'].pop(key))
            self.assertEqual(stock, probe)

    def test_activation_uses_the_defaults_pair_and_diagnostic_terminal(self):
        fixtures = Path(__file__).resolve().parents[1] / 'pkg-mgr/fixtures/desktop-development'
        stock = json.loads((fixtures / 'installed-visible-personal-r1.json').read_bytes())
        probe = json.loads((fixtures / 'installed-visible-xcb-activation.json').read_bytes())
        for key in ('installed/fvwm3', 'installed/FvwmMFL', 'installed/aether-terminal'):
            self.assertNotEqual(stock['files'].pop(key), probe['files'].pop(key))
        self.assertEqual(stock, probe)

    def test_desktop_requests_use_only_the_separate_offline_pair(self):
        root = Path(__file__).resolve().parents[1]
        fixtures = root / 'pkg-mgr/fixtures/desktop-development'
        for profile in ('desktops', 'workareas', 'fullscreen', 'lifecycle'):
            with self.subTest(profile=profile):
                self.check_request_pair(root, fixtures, profile)

    def check_request_pair(self, root, fixtures, profile):
        data = (fixtures / f'installed-visible-xcb-{profile}.json').read_bytes()
        probe = json.loads(data)
        stock = json.loads((fixtures / 'installed-visible-personal-r1.json').read_bytes())
        owner = runpy.run_path(str(root / 'sys-init/scripts/check-desktop-owner.py'))
        pins = (probe['manifest_sha256'], hashlib.sha256(data).hexdigest())
        self.assertIn(pins, owner['PERSONAL_SLATE_PINS'])
        self.assertNotIn(pins, owner['RESTART_SELECTIONS'])
        for name in ('installed/aether-terminal', 'installed/fvwm3', 'installed/FvwmMFL'):
            self.assertNotEqual(probe['files'].pop(name), stock['files'].pop(name))
        self.assertEqual(probe, stock)

    def test_restart_is_separate_and_changes_only_the_manager_pair(self):
        root = Path(__file__).resolve().parents[1]
        fixtures = root / 'pkg-mgr/fixtures/desktop-development'
        owner = runpy.run_path(str(root / 'sys-init/scripts/check-desktop-owner.py'))
        data = (fixtures / 'installed-visible-pinned-restart.json').read_bytes()
        restart = json.loads(data)
        pins = (restart['manifest_sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(pins, owner['RESTART_PINS'])
        self.assertNotIn(pins, owner['PERSONAL_SLATE_PINS'])
        previous = json.loads((fixtures / 'installed-visible-xcb-activation.json').read_bytes())
        for name in ('installed/fvwm3', 'installed/FvwmMFL'):
            self.assertNotEqual(restart['files'].pop(name), previous['files'].pop(name))
        self.assertEqual(restart, previous)

    def test_restart_order_only_replaces_manager_pair_and_terminal(self):
        root = Path(__file__).resolve().parents[1]
        fixtures = root / 'pkg-mgr/fixtures/desktop-development'
        owner = runpy.run_path(str(root / 'sys-init/scripts/check-desktop-owner.py'))
        data = (fixtures / 'installed-visible-restart-order.json').read_bytes()
        probe = json.loads(data)
        pins = (probe['manifest_sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(owner['RESTART_SELECTIONS'], {owner['RESTART_PINS'], pins})
        self.assertNotIn(pins, owner['PERSONAL_SLATE_PINS'])
        old = json.loads((fixtures / 'installed-visible-pinned-restart.json').read_bytes())
        for key in ('installed/aether-terminal', 'installed/fvwm3', 'installed/FvwmMFL'):
            self.assertNotEqual(probe['files'].pop(key), old['files'].pop(key))
        self.assertEqual(probe, old)

    def test_only_reviewed_offline_pairs_select_personal_rules(self):
        root = Path(__file__).resolve().parents[1]
        owner = runpy.run_path(str(root / 'sys-init/scripts/check-desktop-owner.py'))
        fixtures = root / 'pkg-mgr/fixtures/desktop-development'
        pairs = set()
        for suffix in ('personal', 'personal-r1', 'xcb-diagnostic', 'xcb-geometry',
                       'xcb-activation', 'xcb-desktops', 'xcb-workareas', 'xcb-fullscreen', 'xcb-lifecycle'):
            data = (fixtures / f'installed-visible-{suffix}.json').read_bytes()
            pairs.add((json.loads(data)['manifest_sha256'], hashlib.sha256(data).hexdigest()))
        self.assertEqual(len(pairs), 9)
        self.assertEqual(owner['PERSONAL_SLATE_PINS'], pairs)


class PackageTree(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.files = {path: (0o755, role.encode() * 30)
                      for role, path in package_tree.PROGRAMS.items()}
        self.files.update({'var/db/pkg-mgr/state/world': (0o600, b''),
                           'var/db/pkg-mgr/state/packages/go.tsv': (0o600, b'package\tgo\t1\n'),
                           'var/db/pkg-mgr/desktop-evidence/result.json': (0o600, b'{}'),
                           'usr/share/licenses/go/LICENSE': (0o644, b'notice')})
        self.snapshot = runpy.run_path(str(package_tree.SNAPSHOT))

    def test_installed_paths_state_and_modes(self):
        for name, (mode, data) in self.files.items():
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            for parent in Path(name).parents:
                (self.work / parent).chmod(0o700)
            path.write_bytes(data)
            path.chmod(mode)
        verify = self.snapshot['verify_installed']
        self.assertEqual(verify(self.work, self.files), self.snapshot['identity'](self.files))
        for name, (mode, data) in self.files.items():
            path = self.work / name
            path.write_bytes(data + b'!')
            with self.assertRaisesRegex(ValueError, 'content'):
                verify(self.work, self.files)
            path.write_bytes(data)
            path.chmod(0o777)
            with self.assertRaisesRegex(ValueError, 'mode'):
                verify(self.work, self.files)
            path.chmod(mode)
        shadow = self.work / 'fvwm3'
        shadow.touch()
        with self.assertRaisesRegex(ValueError, 'shadow'):
            verify(self.work, self.files)
        shadow.unlink()
        (self.work / 'var/db/pkg-mgr/state/packages/stale.tsv').touch()
        with self.assertRaisesRegex(ValueError, 'membership'):
            verify(self.work, self.files)

    def test_visible_launch_indices_require_both_programs(self):
        extra = package_tree.PACKAGE['VISIBLE_PROGRAMS']
        self.files[extra['terminal']] = (0o755, b'terminal')
        with self.assertRaisesRegex(ValueError, 'incomplete visible desktop'):
            package_tree.encode(self.work, self.files, True)
        self.files[extra['display']] = (0o755, b'display')
        with self.assertRaisesRegex(ValueError, 'obsolete command probe'):
            package_tree.encode(self.work, self.files, True)
        del self.files[package_tree.PROGRAMS['goclient']]
        self.files['usr/local/bin/FvwmCommand'] = (0o755, b'command')
        package_tree.encode(self.work, self.files, True)
        header = (self.work / 'desktop_tree.h').read_text()
        indices = header.split('launch_indices[] = {')[1].split('}')[0]
        self.assertEqual(len(set(indices.split(','))), 6)
        (self.work / 'aether-terminal').touch()
        with self.assertRaisesRegex(ValueError, 'shadow'):
            self.snapshot['verify_installed'](self.work, self.files)

    def test_stock_tables_have_separate_launch_indices(self):
        del self.files[package_tree.PROGRAMS['module']]
        del self.files[package_tree.PROGRAMS['goclient']]
        for role, path in self.snapshot['STOCK_PATHS'].items():
            self.files[path] = (0o755, role.encode())
        with self.assertRaisesRegex(ValueError, 'incomplete package launch'):
            package_tree.encode(self.work, self.files, True)
        with self.assertRaisesRegex(ValueError, 'wrong stock package tree'):
            package_tree.encode_stock(self.work, self.files, True)
        identity = self.snapshot['identity'](self.files)
        with patch.object(package_tree, 'STOCK_IDENTITY', identity):
            for cold in (False, True):
                work = self.work / ('cold' if cold else 'seed')
                work.mkdir()
                package_tree.encode_stock(work, self.files, cold)
                header = (work / 'desktop_tree.h').read_text()
                rows = [line.split('"')[1] for line in header.splitlines() if line.startswith('{"')]
                indices = header.split('launch_indices[] = {')[1].split('}')[0]
                self.assertEqual([rows[int(i) - 1] for i in indices.split(',')],
                                 ['fvwm3', 'FvwmDesktop', 'Xvfb', 'fvwm-desktop-worker'])
                self.assertEqual((work / 'images.s').exists(), not cold)
                self.assertEqual('chunks_' in header, not cold)
            self.files['usr/share/licenses/go/LICENSE'] = (0o644, b'changed')
            with self.assertRaisesRegex(ValueError, 'wrong stock package tree'):
                package_tree.encode_stock(self.work, self.files, False)
            self.assertFalse((self.work / 'desktop_tree.h').exists())

    def test_stock_link_uses_one_capture_and_rejects_payload_in_reader(self):
        programs = {'worker': b'worker-image'}
        capture = Mock(return_value=(self.files, programs))
        with patch.dict(package_tree._snapshot, capture_stock=capture), \
                patch.object(package_tree, 'encode_stock') as encode, \
                patch.object(package_tree, '_link') as link:
            link.side_effect = [b'writer', b'reader']
            target = self.work / 'pair'
            pair = package_tree.link_stock_pair(target, self.work / 'stage', None, None, {})
            self.assertEqual(pair, (b'writer', b'reader'))
            capture.assert_called_once_with(self.work / 'stage')
            self.assertEqual([c.args for c in encode.call_args_list],
                             [(target / 'writer', self.files, False), (target / 'reader', self.files, True)])
            self.assertEqual([c.args[-3:] for c in link.call_args_list],
                             [(False, True, False), (True, False, False)])
            with self.assertRaises(FileExistsError):
                package_tree.link_stock_pair(target, self.work / 'stage', None, None, {})
            for index, bad in enumerate((b'writer', b'prefix-worker-image-tail')):
                link.side_effect = [b'writer', bad]
                with self.assertRaisesRegex(ValueError, 'invalid stock cold engine'):
                    package_tree.link_stock_pair(self.work / str(index), self.work / 'stage', None, None, {})

    def test_cold_selection_has_only_hashes(self):
        self.files['usr/share/licenses/go/LICENSE'] = (0o644, b'z' * (package_tree.CHUNK + 1))
        package_tree.encode(self.work, self.files, True)
        cold = (self.work / 'desktop_tree.h').read_text()
        self.assertNotIn('.incbin', cold)
        self.assertNotIn('chunks_', cold)
        self.assertFalse((self.work / 'images.s').exists())
        for _, data in self.files.values():
            self.assertIn(','.join(map(str, hashlib.sha256(data).digest())), cold)
        package_tree.encode(self.work, self.files, False)
        chunks = [zstd.decompress(p.read_bytes()) for p in self.work.glob('desktop_*_[0-9]*')]
        self.assertCountEqual(chunks, [data[i:i + package_tree.CHUNK]
                              for _, data in self.files.values()
                              for i in range(0, len(data), package_tree.CHUNK)])
        self.assertNotIn('DESKTOP_COLD', (self.work / 'desktop_tree.h').read_text())

    def test_no_prebuilt_writer_for_package_tree(self):
        with self.assertRaisesRegex(ValueError, 'matched seed'):
            installed.build(self.work, None, None, Path('unchecked'), 'a' * 64,
                            None, None, joint=True, package_pins=['b' * 64, 'c' * 64])

    def test_visible_writer_preserves_assertion_and_lines(self):
        legacy = self.work / 'legacy'
        legacy.mkdir()
        package_tree.provider(legacy, False)
        original = (legacy / 'zpl-mutate.c').read_bytes()
        self.assertIn(b'VERIFY0(import_acl_prepare(mode, acl));', original)
        package_tree.provider(self.work, False, visible_writer=True)
        visible = (self.work / 'zpl-mutate.c').read_bytes()
        self.assertTrue(visible.startswith(b'#line 1 "/build/aether/desktop-seed/zpl-mutate.c"\n'))
        self.assertNotIn(b'desktop_create_data', original)
        self.assertIn(b'VERIFY0(import_acl_prepare(mode, acl));', visible)
        body = visible.split(b'static int desktop_create_data(', 1)[1].split(b'done:', 1)[0]
        steps = [b'bytes > DESKTOP_INITIAL_MAX', b'dmu_tx_hold_write(tx, DMU_NEW_OBJECT',
                 b'mutation_begin(tx', b'mutation_bind(tx', b'size = bytes, links = 1',
                 b'zap_add(', b'mutation_parent(', b'if (!error && bytes)', b'dmu_write(',
                 b'out->bytes_staged = bytes', b'mutation_finish(']
        offsets = [body.index(step) for step in steps]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual(body.count(b'mutation_finish('), 1)
        self.assertIn(b'permissions, NULL, 0);', visible)
        with self.assertRaisesRegex(ValueError, 'contract changed'):
            package_tree.visible_create(original.decode().replace('size = 0, links = 1', 'size = 1, links = 1'))

    def test_cold_refuses_writer_diagnostic(self):
        with self.assertRaisesRegex(ValueError, 'cold reader'):
            package_tree.link(self.work, None, None, None, None, cold=True, package_seed=True)

    def test_installed_runtime_admission(self):
        import subprocess
        from desktop_vm.seed_engine import ENGINE_ADMISSION

        # Exercise the exact generated decision with synthetic query results.
        _, _, decision = ENGINE_ADMISSION
        source = self.work / 'admission.c'
        program = self.work / 'admission'
        source.write_text("""
#include <errno.h>
static unsigned capacity;
static int admit(unsigned long op, unsigned long r8) {
""" + decision + """
    return 0;
}
int main(void) {
    const unsigned long sizes[] = {128, 8192, 16384, 32768, 65536, 131072};
    for (unsigned i = 0; i < 6; ++i) {
        unsigned long n = sizes[i];
        if (admit(0, n) || capacity != (i ? 82u : 2u)) return 1;
        capacity = 0;
        if (admit(-1UL, n) != ENOTSUP || admit(1, n-1) != ENOTSUP ||
            admit(1, n+1) != ENOTSUP || capacity) return 2;
    }
    return admit(1, 0) != ENOTSUP || admit(1, 8192UL + (1UL << 32)) != ENOTSUP;
}
""")
        subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', str(source), '-o', str(program)],
                       check=True, timeout=30)
        subprocess.run([str(program)], check=True, timeout=5)

    def test_writer_entropy_draw(self):
        import subprocess
        from test_openzfs_entropy import OWNED, PREFIX, PROVIDER
        from openzfs_failure import instrument
        from desktop_vm.seed_engine import DRAW_FAILURE

        # Use the selected native guard sequence and real fill loop. Replace
        # only the host trap, auxv and observation sink.
        kernel = (OWNED / 'kernel-functions.c').read_text()
        entropy = (OWNED / 'entropy-functions.c').read_text()
        source, _ = instrument(kernel + entropy, 'kernel')
        original, replacement = DRAW_FAILURE
        self.assertEqual(source.count(original), 1)
        source = source.replace(original, replacement)
        grant = source.index('static uintptr_t aether_random_grant;')
        call = source.index('static long aether_random_call(', grant)
        init = source.index('void random_init(', call)
        sink = r'''
#include <unistd.h>
static void aether_pool_failure_site(unsigned site) {
    unsigned char byte = site;
    if (write(1, &byte, 1) != 1) _Exit(126);
}
'''
        main = r'''
int main(int argc, char **argv) {
    uint8_t data[4096];
    random_init();
    if (argc == 1) {
        random_get_bytes(data, 4088);
        if (remaining || calls != 17) return 90;
        random_get_pseudo_bytes(data, 1);
        return 91;
    }
    fault_at = 3;
    fault = strtol(argv[1], NULL, 10);
    random_get_bytes(data, 512);
    return calls == 3 && counts[2] == 256 ? 0 : 92;
}
'''
        path = self.work / 'draw.c'
        path.write_text(PREFIX + sink + source[grant:call] + PROVIDER + source[init:] + main)
        binary = self.work / 'draw'
        subprocess.run(['clang', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(path), '-o', str(binary)], check=True, timeout=30)
        for result, cause in [(256, None), (None, 28), (-9, 9), (-13, 13), (-14, 14),
                              (-22, 22), (-28, 28), (-12345, 255), (0, 0), (255, 1), (257, 2)]:
            with self.subTest(result=result):
                args = [] if result is None else [str(result)]
                run = subprocess.run([binary, *args], capture_output=True, timeout=5)
                self.assertEqual(run.stderr, b'')
                self.assertEqual(run.returncode, 0 if cause is None else 125)
                expected = b'' if cause is None else bytes([29, cause, 0 if result is None else 255])
                self.assertEqual(run.stdout, expected)
