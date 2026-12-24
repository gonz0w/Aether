# SPDX-License-Identifier: BSD-2-Clause
"""Refuse unpinned or incorrectly selected installed descriptor inputs."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('installed_server', HERE / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class Installed(unittest.TestCase):
    def test_xcb_display_connect(self):
        recipe = server.recipe
        source = HERE.parents[2] / '.deps/x11' / (recipe.XCB + '.tar.xz')
        if not source.exists():
            self.skipTest('requires pinned libxcb')
        recipe.verify(source, recipe.PINS[recipe.XCB])
        with tarfile.open(source, 'r:xz') as archive:
            text = archive.extractfile(recipe.XCB + '/src/xcb_util.c').read().decode()
        text = recipe.unix_client(text)
        with self.assertRaises(ValueError):
            recipe.unix_client(text)
        # Compile the actual pathname opener with nonzero automatic storage.
        start = text.index('static int _xcb_open_unix(char *protocol, const char *file)\n{')
        opener = text[start:text.index('\n}', start) + 2]
        fd = HERE.parent / 'filesystem-service'
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            (work / 'xcb-open.h').write_text(opener)
            subprocess.run(['cc', '-std=gnu11', '-ftrivial-auto-var-init=pattern',
                            '-DAEFD_DESKTOP', '-DAEFD_EXEC_BINDINGS', '-DAEFD_FORK_BINDINGS',
                            '-DXCB_CONNECT_TEST', '-I', work, fd / 'fd-desktop-socket-tests.c',
                            fd / 'fd-desktop-socket.c', '-o', work / 'test'],
                           check=True, timeout=30)
            subprocess.run([work / 'test'], check=True, timeout=10)

    def test_threaded_listener(self):
        inputs = HERE.parents[2] / '.deps/x11'
        fd = HERE.parent / 'filesystem-service'
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            for package in ('xtrans-1.6.0', server.recipe.PROTO):
                path = inputs / (package + '.tar.xz')
                if not path.exists():
                    self.skipTest('requires pinned Xtrans and xorgproto')
                server.recipe.verify(path, server.PINS[package])
                with tarfile.open(path, 'r:xz') as archive:
                    archive.extractall(work, filter='data')
            trans = work / 'xtrans-1.6.0'
            (trans / 'os.h').write_text('#define ErrorF(...) ((void)0)\n'
                                        '#define VErrorF(...) ((void)0)\n')
            source = trans / 'Xtranssock.c'
            # Match the installed recipe. Never create a host socket directory.
            text = source.read_text()
            self.assertEqual(text.count('trans_mkdir(UNIX_DIR, mode)'), 2)
            source.write_text(text.replace('trans_mkdir(UNIX_DIR, mode)', '0'))
            objects = []
            for unit in (HERE / 'listener-test.c', fd / 'fd-native.c',
                         fd / 'fd-desktop-socket.c', fd / 'fd-client.c'):
                obj = work / (unit.name + '.o')
                subprocess.run(['cc', '-std=gnu11', '-DAEFD_DESKTOP', '-DAEFD_EXEC_BINDINGS',
                                '-DAEFD_FORK_BINDINGS', '-DAEFD_XVFB', '-I', fd, '-I', trans,
                                '-I', work / server.recipe.PROTO / 'include', '-c', unit, '-o', obj],
                               check=True, timeout=30)
                objects.append('-Clink-arg=' + str(obj))
            subprocess.run(['rustc', '--edition=2021', '--cfg', 'native_desktop_services',
                            HERE / 'listener-test.rs', *objects, '-o', work / 'test'],
                           check=True, timeout=30)
            for args in ([], ['stall']):
                subprocess.run([work / 'test', *args], check=True, timeout=10)

    def test_abort_preserves_cleanup_and_distinguishes_failures(self):
        # Exercise the actual installed entry hooks against a minimal log.c.
        source = """
#include <assert.h>
#include <stdlib.h>
static int cleaned, result;
static void finish(int status) { assert(cleaned); result = status; }
#define exit finish
void
AbortServer(void)
{
    cleaned = 1;
    exit(1);
}
void
FatalError(const char *f, ...)
{
    AbortServer();
}
"""
        with self.assertRaises(ValueError):
            server.installed_log(source.replace('exit(1)', 'exit(2)'))
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            (work / 'embedded-keymap.h').write_text('static unsigned char aether_keymap[1];')
            code = work / 'check.c'
            code.write_text('#define main server_entry\n#include "installed.c"\n#undef main\n' +
                            server.installed_log(source) + """
long __real_sysconf(int name) { assert(name == _SC_PAGESIZE); return 4096; }
int aether_runtime_init(void) { return 0; }
static unsigned marks;
void aether_ipc_mark(unsigned char m) { assert(m == 221 + marks++); }
int dix_main(int argc, char **argv, char **env) { return 0; }
int main(void) {
    aether_accept();
    aether_accept();
    aether_setup(72);
    aether_written(8);
    aether_written(16);
    assert(marks == 3);
    aether_written(16);
    aether_written(16);
    assert(marks == 4);
    aether_written(16);
    aether_input();
    aether_input();
    aether_request(98, 5);
    aether_written(16);
    assert(marks == 8);
    aether_written(16);
    assert(marks == 9);
    for (unsigned i = 0; i < 2048; ++i) aether_request(55, 4);
    assert(marks == 19);
    assert(__wrap_sysconf(_SC_OPEN_MAX) == 32);
    assert(__wrap_sysconf(_SC_PAGESIZE) == 4096);
    AbortServer();
    assert(result == 1);
    cleaned = 0;
    FatalError("Failed to establish all listening sockets");
    assert(result == 151);
    FatalError("Cannot establish any listening sockets - Make sure an X server isn't already running");
    assert(result == 152);
    FatalError("Couldn't add screen %d", 0);
    assert(result == 153);
    FatalError("unknown %s", "private");
    assert(result == 1);
}
""")
            subprocess.run(['cc', '-std=c11', '-I', HERE, '-I', work, code, '-o', work / 'test'],
                           check=True, timeout=30)
            subprocess.run([work / 'test'], check=True, timeout=10)

    def test_installed_archive_and_abi_are_mandatory(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            archive = root / 'descriptor.a'
            archive.write_bytes(b'bounded fixture')
            manifest = {'launch_abi': 'aether-installed-af-unix-v1', 'root': str(root),
                        'descriptor': archive.name,
                        'files': {archive.name: hashlib.sha256(archive.read_bytes()).hexdigest()}}
            path = root / 'inputs.json'

            def check():
                path.write_text(json.dumps(manifest))
                pin = hashlib.sha256(path.read_bytes()).hexdigest()
                return server.installed_inputs(path, pin)

            self.assertEqual(check()[0], root)
            manifest['launch_abi'] = 'diskless'
            with self.assertRaisesRegex(ValueError, 'installed descriptor ABI'):
                check()
            manifest['launch_abi'] = 'aether-installed-af-unix-v1'
            archive.write_bytes(b'substituted')
            with self.assertRaises(ValueError):
                check()
            manifest['files'] = {'../descriptor.a': '0' * 64}
            manifest['descriptor'] = '../descriptor.a'
            with self.assertRaisesRegex(ValueError, 'unsafe installed path'):
                check()

    def test_installed_cannot_select_diskless_or_devices(self):
        with self.assertRaisesRegex(ValueError, 'separate runtime'):
            server.build(Path('/unused'), Path('/unused'), runtime_manifest=Path('/diskless'),
                         installed_manifest=Path('/installed'))


if __name__ == '__main__':
    unittest.main()
