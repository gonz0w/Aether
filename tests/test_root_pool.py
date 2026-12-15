# SPDX-License-Identifier: BSD-2-Clause
"""Actual pool operation over API doubles, with stop-on-error injection."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VOLUME = ROOT / 'user/storage/openzfs-volume'


class RootPool(unittest.TestCase):
    def test_create_and_readonly(self):
        source = ''.join(line for line in (VOLUME / 'root-pool.c').read_text().splitlines(True)
                         if not line.startswith('#include'))
        clang = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True, timeout=5).strip()
        with tempfile.TemporaryDirectory(prefix='aether-root-pool-') as temp:
            work = Path(temp)
            (work / 'root-pool.inc').write_text(source)
            for role in ('create', 'cold', 'installed', 'unavailable'):
                with self.subTest(role=role):
                    args = ['-DAETHER_ROOT_GUID=42ULL', '-DAETHER_ROOT_LEAF=43ULL'] if role != 'create' else []
                    if role == 'unavailable':
                        args.append('-DAETHER_ROOT_IMPORT_FIXTURE=1')
                    if role in ('installed', 'unavailable'):
                        args += ['-DAETHER_INSTALLED_SERVICE=1', '-DAETHER_ROOT_POOL=1',
                                 '-DAETHER_ROOT_INSTALL=1', '-DAETHER_ROOT_SETTINGS=1',
                                 '-DAETHER_FS_DEVELOPMENT=1', '-DAETHER_FS_PACKAGE_HASH=1',
                                 '-DAETHER_FS_PACKAGE_QUERY=1', '-DAETHER_FS_PACKAGE_IMPORT=1',
                                 '-DAETHER_PACKAGE_IMPORT_PHASE=4',
                                 '-DAETHER_PACKAGE_HASH_SEED_MUTATIONS=80']
                    binary = work / role
                    subprocess.run([clang, '-isysroot', sdk, '-std=gnu11', '-O2', '-Wall',
                                    '-Wextra', '-Werror', '-Wno-unused-function', *args,
                                    '-I', str(work), '-I', str(VOLUME),
                                    '-I', str(ROOT / 'userland/experiments/filesystem-service'),
                                    '-I', str(ROOT / 'user/storage/service-runtime'),
                                    str(ROOT / 'tests/fixtures/root_pool.c'), '-o', str(binary)],
                                   check=True, timeout=30)
                    subprocess.run([str(binary)], check=True, timeout=5)

    def test_root_label_copies(self):
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        from openzfs_elapsed import function
        source = (VOLUME / 'pool-label.c').read_text()
        bodies = '\n'.join(function(source, name) for name in
                           ('aether_label_validate', 'aether_pool_label_config'))
        prefix = (ROOT / 'tests/fixtures/openzfs_pool_config.c').read_text().split('int main(')[0]
        prefix = prefix.replace('aether_pool_probe', 'rpool').replace('67108864', '266338304')
        prefix = prefix.replace('66060288', '265289728')
        clang = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True, timeout=5).strip()
        with tempfile.TemporaryDirectory(prefix='aether-root-labels-') as temp:
            work = Path(temp)
            (work / 'root-label-base.inc').write_text(prefix)
            (work / 'pool-config-bodies.inc').write_text(
                '#define AETHER_POOL_LABEL_STATE POOL_STATE_EXPORTED\n' + bodies)
            # The shared mock names nvlist keys with enums instead of strings.
            copies = function(source, 'root_label_copies').replace(
                'const char *fields[]', 'int fields[]').replace(
                'const char *geometry[]', 'int geometry[]')
            (work / 'root-label-copies.inc').write_text(copies)
            binary = work / 'labels'
            subprocess.run([clang, '-isysroot', sdk, '-std=gnu11', '-O2', '-Wall',
                            '-Wextra', '-Werror', '-Wno-unused-function',
                            '-DAETHER_ROOT_POOL=1', '-DAETHER_ROOT_GUID=77ULL',
                            '-DAETHER_ROOT_LEAF=11ULL', '-I', str(work),
                            str(ROOT / 'tests/fixtures/root_labels.c'), '-o', str(binary)],
                           check=True, timeout=30)
            subprocess.run([str(binary)], check=True, timeout=5)
