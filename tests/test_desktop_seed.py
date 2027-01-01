# SPDX-License-Identifier: BSD-2-Clause
"""Run the real seed supervisor against a checked native-trap transcript."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Seed(unittest.TestCase):
    def test_commit_and_cleanup(self):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            data = bytes(i % 251 for i in range(5003))
            values = ','.join(map(str, data))
            (work / 'seed-bytes.h').write_text(values)
            (work / 'program.h').write_text(
                'static const unsigned char program[] = {' + values + '};\n')
            executable = work / 'seed'
            subprocess.run([os.environ.get('CC', 'clang'), '-std=c11', '-Wall',
                            '-Wextra', '-Werror', '-I', str(work),
                            str(ROOT / 'tests/desktop_vm/seed_host.c'),
                            '-o', str(executable)], check=True, timeout=60)
            for mode in range(6):
                with self.subTest(mode=mode):
                    subprocess.run([str(executable), str(mode)], check=True,
                                   timeout=5)

    def test_installed_supervisor_checks_both_lookups(self):
        self.check_installed([])

    def test_installed_supervisor_checks_all_four_lookups(self):
        self.check_installed(['-DXSERVER_BYTES=1324936', '-DGOCLIENT_BYTES=18806'])

    def test_visible_supervisor_checks_all_six_lookups(self):
        self.check_installed(['-DXSERVER_BYTES=1361552', '-DGOCLIENT_BYTES=28410',
                              '-DDISPLAY_BYTES=5824', '-DTERMINAL_BYTES=155664'])

    def test_package_cold_checks_all_four_lookups(self):
        self.check_installed(['-DDESKTOP_PACKAGE_COLD', '-DXSERVER_BYTES=1358576',
                              '-DGOCLIENT_BYTES=28410'])

    def test_stock_seed_rejects_unverified_tree(self):
        import check_desktop_vm
        from desktop_vm import package_tree
        with tempfile.TemporaryDirectory() as name:
            target = Path(name) / 'seed'
            with self.assertRaisesRegex(ValueError, 'wrong stock package tree'):
                package_tree.stock_seed_supervisor(target, {}, check_desktop_vm.run_build, {})
            self.assertFalse(target.exists())

    def test_stock_seed_checks_panel_and_worker(self):
        # Distinct sizes expose swapped roles even when the real Go ELFs match in size.
        flags = ['-DDESKTOP_STOCK_SEED', '-DXSERVER_BYTES=1358576',
                 '-DPANEL_BYTES=27837', '-DWORKER_BYTES=27839']
        self.check_installed(flags, stock=True)
        for extra in ('-DMODULE_BYTES=1', '-DGOCLIENT_BYTES=1', '-DDESKTOP_PACKAGE_COLD',
                      '-DDISPLAY_BYTES=1'):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as name:
                (Path(name) / 'program.h').touch()
                result = subprocess.run([os.environ.get('CC', 'clang'), '-E', '-DSEED_HOST_TEST',
                                         '-DDESKTOP_INSTALLED', '-DMANAGER_BYTES=3762264',
                                         *flags, extra, '-I', name, str(ROOT / 'tests/desktop_vm/seed.c')],
                                        capture_output=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'stock seed requires only the four development programs', result.stderr)

    def check_installed(self, services, *, stock=False):
        if not stock:
            services = [*services, '-DMODULE_BYTES=324728']
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            (work / 'program.h').write_text('')
            (work / 'seed-bytes.h').write_text('0')
            executable = work / 'seed'
            subprocess.run([os.environ.get('CC', 'clang'), '-std=c11', '-Wall',
                            '-Wextra', '-Werror', '-DDESKTOP_INSTALLED',
                            *services, '-DMANAGER_BYTES=3742048',
                            '-I', str(work), str(ROOT / 'tests/desktop_vm/seed_host.c'),
                            '-o', str(executable)], check=True, timeout=60)
            for mode in range(6):
                with self.subTest(mode=mode):
                    subprocess.run([str(executable), str(mode)], check=True, timeout=5)

    def test_bulk_readback_uses_the_live_writable_spa(self):
        from desktop_vm import installed
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            source = installed.provider(work).read_text()
            body = source[source.index('static int write_desktop_file('):]
            # The pool stays writable through retirement and readback. The
            # read-only factory explicitly returns EROFS for that SPA.
            self.assertNotIn('aether_zpl_open(', body)
            self.assertEqual(body.count('aether_zpl_open_write('), 3)
            stages = ['aether_zpl_create(', 'retire_desktop(', 'uncompress(',
                      'aether_zpl_write(', 'retire_desktop(',
                      'aether_zpl_open_write(', 'aether_zpl_read(', 'memcmp(', 'arc_flush(']
            for stage in stages:
                self.assertIn(stage, body)
                body = body.split(stage, 1)[1]


if __name__ == '__main__':
    unittest.main()
