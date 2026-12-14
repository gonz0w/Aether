# SPDX-License-Identifier: BSD-2-Clause
"""Fresh ZPL roots through the existing provider, without mounting a disk."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VOLUME = ROOT / 'user/storage/openzfs-volume'
sys.path.insert(0, str(ROOT / 'scripts'))
from r1_openzfs_support import SDK_TREE_SHA256, digest, prepare_openzfs, regular_tree


def fragment(name, end=None):
    text = (VOLUME / name).read_text()
    if end:
        text = text[:text.index(end)]
    return ''.join(line for line in text.splitlines(True) if not line.startswith('#include'))


class FreshRoots(unittest.TestCase):
    def test_create_and_reopen(self):
        # Use the same functions as the engine, replacing only OpenZFS APIs.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / 'provider.inc').write_text(
                '#define AETHER_ZPL_WRITE_PROVIDER 1\n'
                + fragment('zpl-read.c', 'int aether_zpl_lookup(')
                + fragment('zpl-write.c', 'int aether_zpl_write('))
            (work / 'roots.inc').write_text(fragment('zpl-roots.c'))
            binary = work / 'roots'
            clang = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
            sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True, timeout=5).strip()
            subprocess.run([clang, '-isysroot', sdk, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O2',
                            '-I', work, '-I', VOLUME, ROOT / 'tests/fixtures/openzfs_zpl_roots.c',
                            '-o', binary], check=True, timeout=30)
            subprocess.run([binary], check=True, timeout=5)

    # Select explicitly with the offline SDK inputs. Ordinary discovery runs the host fixture.
    def check_target_provider(self):
        # Use the R1 provider flags and the authenticated upstream headers.
        sdk = Path(os.environ['AETHER_SDK']).resolve()
        tools = json.loads(Path(os.environ['AETHER_TOOLS']).read_text())['tools']
        archive = Path(os.environ['AETHER_OPENZFS'])
        self.assertEqual(regular_tree(sdk), SDK_TREE_SHA256)
        for name in ('clang', 'lld', 'nm'):
            self.assertEqual(digest(Path(tools[name]['path'])), tools[name]['sha256'])
        clang = tools['clang']['path']
        resource = subprocess.check_output([clang, '--no-default-config', '-print-resource-dir'],
                                           text=True, timeout=5).strip()
        recipe = json.loads((ROOT / 'scripts/r1-openzfs-compile.json').read_text())
        group, = [row[0] for row in recipe['actions'] if str(row[1]).endswith('/zpl-context.c')]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / 'empty-root').mkdir()
            zfs, _ = prepare_openzfs(archive, work)
            paths = dict(root=ROOT, work=work, support=work, zfs=zfs, sdk=sdk,
                         clang_resource=resource)
            flags = [re.sub(r'@([a-z_]+)', lambda m: str(paths[m[1]]), arg)
                     for arg in recipe['flags'][group]]
            objects = []
            for unit in ('zpl-roots', 'zpl-context'):
                obj = work / (unit + '.o')
                subprocess.run([clang, *flags, f'-ffile-prefix-map={work}=/build',
                                f'-ffile-prefix-map={ROOT}=/src', '-c', VOLUME / (unit + '.c'),
                                '-o', obj], check=True, timeout=30)
                objects.append(obj)
            combined = work / 'provider.o'
            subprocess.run([tools['lld']['path'], '-r', *objects, '-o', combined],
                           check=True, timeout=15)
            symbols = subprocess.check_output([tools['nm']['path'], str(combined)],
                                              text=True, timeout=5)
            for symbol in ('initialize_roots', 'open_write', 'root', 'close'):
                self.assertRegex(symbols, rf'(?m) T aether_zpl_{symbol}$')
            print('Target initializer SHA-256', digest(objects[0]))
            print((work / 'zpl-roots.su').read_text().strip())
