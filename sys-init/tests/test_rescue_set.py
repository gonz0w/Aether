# SPDX-License-Identifier: BSD-2-Clause
"""The Owner sees only a digest descriptor for the kernel-held rescue set."""
import hashlib
import importlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rescue_set as suite

image = importlib.import_module('build-persistent-zsh')


class RescueSet(unittest.TestCase):
    def test_recovery_engine_requires_the_exact_recovery_lock(self):
        self.assertTrue(suite.check_move_engine(suite.MOVE_MODE, suite.POWER_ENGINE, suite.POWER_LOCK))
        self.assertFalse(suite.check_move_engine(suite.MOVE_MODE, suite.MOVE_ENGINE, '0' * 64))
        self.assertFalse(suite.check_move_engine(None, '0' * 64, None))
        for mode, engine, lock in (
                (suite.MOVE_MODE, suite.POWER_ENGINE, '0' * 64),
                (suite.MOVE_MODE, suite.MOVE_ENGINE, suite.POWER_LOCK),
                (suite.MOVE_MODE, '0' * 64, suite.POWER_LOCK),
                (suite.MOVE_MODE, '0' * 64, '0' * 64),
                (suite.SELECT_MODE, suite.POWER_ENGINE, suite.POWER_LOCK),
                (None, suite.POWER_ENGINE, None),
                (None, suite.MOVE_ENGINE, None)):
            with self.subTest(mode=mode, engine=engine, lock=lock), self.assertRaises(ValueError):
                suite.check_move_engine(mode, engine, lock)

    def test_rm_and_sort_effective_access_probes_use_owner(self):
        source = (Path(__file__).resolve().parents[2] /
                  'userland/experiments/filesystem-service/fd-query-native.inc').read_text()
        body = source[source.index('int aefd_query_accessat('):source.index('int faccessat(')]
        program = r"""
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>
#ifndef AT_EACCESS
#define AT_EACCESS 512
#endif
static int calls, reply, expected = W_OK;
static int result(int rc, int saved) { (void)saved; return rc; }
static int query_path_operation(unsigned op, int dir, const char *path, unsigned mode) {
    assert(op == 22 && dir == -100 && !strcmp(path, "/home/moved") && mode == expected);
    ++calls;
    return reply;
}
""" + body + r"""
int main(void) {
    const char *name = "/home/moved";
    assert(aefd_query_accessat(-100, name, W_OK, AT_EACCESS | 1) == -EOPNOTSUPP);
    assert(aefd_query_accessat(-100, name, R_OK, AT_EACCESS | 1) == -EOPNOTSUPP);
    assert(aefd_query_accessat(-100, name, R_OK | W_OK, AT_EACCESS) == -EOPNOTSUPP);
    assert(aefd_query_accessat(-100, name, X_OK, AT_EACCESS) == -EOPNOTSUPP);
#ifdef AEFD_RESCUE_TRANSFORM
    expected = R_OK;
    reply = -EACCES;
    assert(aefd_query_accessat(-100, name, R_OK, AT_EACCESS) == -EACCES);
    reply = 0;
    assert(aefd_query_accessat(-100, name, R_OK, AT_EACCESS) == 0);
    assert(calls == 2);
    calls = 0;
    expected = W_OK;
#else
    assert(aefd_query_accessat(-100, name, R_OK, AT_EACCESS) == -EOPNOTSUPP);
#endif
    assert(!calls);
#ifdef AEFD_RESCUE_PATHS
    reply = -EACCES;
    assert(aefd_query_accessat(-100, name, W_OK, AT_EACCESS) == -EACCES);
    reply = 0;
    assert(aefd_query_accessat(-100, name, W_OK, AT_EACCESS) == 0);
    assert(calls == 2);
#else
    assert(aefd_query_accessat(-100, name, W_OK, AT_EACCESS) == -EOPNOTSUPP);
    assert(!calls);
#endif
}
"""
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'probe'
            for flags in ([], ['-DAEFD_RESCUE_PATHS'], ['-DAEFD_RESCUE_PATHS', '-DAEFD_RESCUE_TRANSFORM']):
                subprocess.run(['cc', '-std=c17', '-Werror', '-DAEFD_ZSH_HELPER_ENTRY',
                                *flags, '-x', 'c', '-', '-o', binary], input=program.encode(), check=True)
                subprocess.run([binary], check=True)

    def test_directory_helper_vectors_and_modes(self):
        directory = Path(__file__).resolve().parents[2] / 'userland/experiments/filesystem-service'
        program = r'''
#include <assert.h>
#include "fd-client.c"
#include "rescue-set.h"
int main(void) {
    char *mkdir[] = {"mkdir", "/home/D-2", NULL, NULL};
    char *rmdir[] = {"rmdir", "/home/D-2", NULL, NULL};
    char *move[] = {"mv", "/home/a/live", "/home/b/live", NULL};
#ifdef AEFD_RESCUE_MOVE
    assert(aefd_rescue_set_arguments("/bin/mv", move));
    move[2] = move[1];
#endif
    assert(!aefd_rescue_set_arguments("/bin/mv", move));
    char *list[] = {"ls", "-1", "/home/safe", NULL};
#ifdef AEFD_RESCUE_SELECT
    assert(aefd_rescue_set_arguments("/bin/ls", list));
    list[2] = "/home/safe/file";
#endif
    assert(!aefd_rescue_set_arguments("/bin/ls", list));
    char *cat[] = {"cat", "/home/d/12345678901234", NULL};
    char *cp[] = {"cp", "/home/a", cat[1], NULL};
#ifdef AEFD_RESCUE_BACKUP
    assert(aefd_rescue_set_arguments("/bin/cat", cat));
    assert(aefd_rescue_set_arguments("/bin/cp", cp));
    cp[1] = "/home/b/c";
    cat[1] = "/home/d/123456789012345";
#endif
    assert(!aefd_rescue_set_arguments("/bin/cat", cat));
    assert(!aefd_rescue_set_arguments("/bin/cp", cp));
    uint64_t mode[] = {16, 9, 0700, 0};
#ifdef AEFD_RESCUE_DIRS
    assert(aefd_rescue_set_arguments("/bin/mkdir", mkdir));
    assert(aefd_rescue_set_arguments("/bin/rmdir", rmdir));
    assert(shape(25, mode, 9));
    mode[2] = 0644;
    assert(!shape(25, mode, 9));
    mkdir[1] = "/home/../D";
    rmdir[2] = "/home/other";
#else
    assert(!shape(25, mode, 9));
#endif
    assert(!aefd_rescue_set_arguments("/bin/mkdir", mkdir));
    assert(!aefd_rescue_set_arguments("/bin/rmdir", rmdir));
    mode[2] = 0755;
    assert(shape(25, mode, 9));
    mode[2] = 0777;
    assert(!shape(25, mode, 9));
}
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'directories'
            for flags in ([], ['-DAEFD_RESCUE_DIRS'], ['-DAEFD_RESCUE_DIRS', '-DAEFD_RESCUE_BACKUP'],
                          ['-DAEFD_RESCUE_DIRS', '-DAEFD_RESCUE_BACKUP', '-DAEFD_RESCUE_SELECT'],
                          ['-DAEFD_RESCUE_DIRS', '-DAEFD_RESCUE_BACKUP', '-DAEFD_RESCUE_SELECT', '-DAEFD_RESCUE_MOVE']):
                subprocess.run(['cc', '-std=c17', '-Werror', '-I', directory,
                                '-DAEFD_RESCUE_SHELL_TOOLS', '-DAEFD_RESCUE_PATHS',
                                '-DAEFD_PACKAGE_IMPORT', '-DAEFD_PACKAGE_HASH', '-DAEFD_PACKAGE_QUERY',
                                '-DAEFD_RESCUE_NAMES', '-DAEFD_ZSH_HELPER_ENTRY',
                                *flags, '-x', 'c', '-', '-o', binary], input=program.encode(), check=True)
                subprocess.run([binary], check=True)

    def test_transform_shell_vectors(self):
        directory = Path(__file__).resolve().parents[2] / 'userland/experiments/filesystem-service'
        program = r'''
#include <assert.h>
#include "rescue-set.h"
int main(void) {
    char *head[] = {"head", "-n", "2", "/home/a", NULL, NULL};
    char *wc[] = {"wc", "-l", "/home/a", NULL, NULL};
    char *tr[] = {"tr", "-d", "[:space:]", NULL, NULL};
    assert(aefd_rescue_set_arguments("/bin/tr", tr));
    tr[3] = "/home/a";
    assert(!aefd_rescue_set_arguments("/bin/tr", tr));
#ifdef AEFD_RESCUE_TRANSFORM
    assert(aefd_rescue_set_arguments("/bin/head", head));
    assert(aefd_rescue_set_arguments("/bin/wc", wc));
    head[2] = "3";
    wc[1] = "-c";
    assert(!aefd_rescue_set_arguments("/bin/head", head));
    assert(!aefd_rescue_set_arguments("/bin/wc", wc));
    head[2] = "2";
    head[4] = "/home/b";
    wc[1] = "-l";
    wc[2] = "/home/a/b";
#endif
    assert(!aefd_rescue_set_arguments("/bin/head", head));
    assert(!aefd_rescue_set_arguments("/bin/wc", wc));
}
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'vectors'
            for flags in ([], ['-DAEFD_RESCUE_TRANSFORM']):
                subprocess.run(['cc', '-std=c17', '-Werror', '-I', directory,
                                '-DAEFD_RESCUE_SHELL_TOOLS', '-DAEFD_RESCUE_PATHS',
                                '-DAEFD_RESCUE_NAMES', '-DAEFD_RESCUE_INSPECT',
                                *flags, '-x', 'c', '-', '-o', binary], input=program.encode(), check=True)
                subprocess.run([binary], check=True)

    def test_pack_order_and_archive_pin(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            expected = bytearray()
            for name in suite.NAMES:
                data = b'\x7fELF' + name.encode() + bytes(64)
                (root / (name + '.stripped.elf')).write_bytes(data)
                expected.extend(len(data).to_bytes(4, 'little') + data)
            tr = root / 'tr.stripped.elf'
            toybox = root / 'toybox.elf'
            shared = b'\x7fELFtoybox'
            toybox.write_bytes(shared)
            expected.extend(len(shared).to_bytes(4, 'little') + shared)
            digest = hashlib.sha256(expected).hexdigest()
            with patch.object(suite, 'ARCHIVE_SHA256', digest):
                self.assertEqual(suite.pack(root, tr, toybox), expected)
                self.assertEqual(suite.reference(), b'AERSET01' + bytes.fromhex(digest) + bytes(984))
                for bad in (expected[:-1], expected + b'x', bytes(len(expected))):
                    with self.assertRaises(ValueError):
                        suite.validate(bad)
                with self.assertRaises(ValueError):
                    suite.pack(root, root / 'awk.stripped.elf', toybox)
                with self.assertRaises(ValueError):
                    suite.pack(root, tr, tr)
                tr.unlink()
                tr.symlink_to(root / 'ls.stripped.elf')
                with self.assertRaises(ValueError):
                    suite.pack(root, tr, toybox)

    def test_closed_profile(self):
        shell = b'fixed'
        with patch.object(suite, 'SHELL_SHA256', hashlib.sha256(shell).hexdigest()), \
             patch.object(suite, 'ARCHIVE_SHA256', '12' * 32):
            ref = suite.reference()
            members = {'owner.bin': suite.BANNER + hashlib.sha256(ref).digest(),
                       'boot-data.bin': ref, 'zsh.elf': shell, 'helper.elf': shell}
            raw = image.compose_envelope('development', b'engine', members, rescue_set=True)
            self.assertTrue(raw.endswith(ref))
            for key in members:
                with self.assertRaises(ValueError):
                    image.compose_envelope('development', b'engine', {**members, key: b'other'}, rescue_set=True)
            for role, flags in [('development', {}), ('development-cc', {'rescue_set': True}),
                                ('development', {'rescue_tr': True, 'rescue_set': True})]:
                with self.assertRaises(ValueError):
                    image.compose_envelope(role, b'engine', members, **flags)


if __name__ == '__main__':
    unittest.main()
