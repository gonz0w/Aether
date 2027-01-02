# SPDX-License-Identifier: BSD-2-Clause
"""Standalone host fixtures. No media, guest launcher or installed configuration."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FD = ROOT / 'userland/experiments/filesystem-service'
CLANG = ['clang', '-std=gnu11', '-Wall', '-Wextra', '-Werror']
RUST = ['rustc', '+1.98.0', '--edition=2024']


class LiveFaults(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / 'zig-out'
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix='live-faults-', dir=scratch)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.deadline = time.monotonic() + 120

    def invoke(self, *args):
        remaining = self.deadline - time.monotonic()
        self.assertGreater(remaining, 0)
        output = subprocess.check_output(args, cwd=ROOT, text=True, timeout=min(remaining, 60))
        size = sum(p.stat().st_size for p in self.work.rglob('*') if p.is_file())
        self.assertLess(size, 80 * 1024 * 1024)
        return output

    def test_adapters(self):
        peer = self.work / 'peer'
        controller = self.work / 'controller'
        self.invoke(*CLANG, '-I', FD, '-DAEFD_DESKTOP', '-DAEFD_EXEC_BINDINGS',
                    '-DAEFD_FORK_BINDINGS', FD / 'fd-desktop-socket.c',
                    'tests/desktop_streams.c', 'tests/live_adapter.c',
                    'tests/live_adapter_host.c', '-o', peer)
        self.invoke(*RUST, '--cfg', 'native_desktop_visible', '-Dwarnings',
                    'tests/live_adapter.rs', '-o', controller)
        self.assertEqual(self.invoke(controller, peer),
                         'PASS four adapters, two interrupted waits, two reconnects, zero endpoints\n'
                         'PASS server loss, accepted and pending hangups, command continuity, fresh X stream\n')

    def test_display(self):
        src = ROOT / 'user/display'
        for name in ('scanout.rs', 'escape.rs'):
            shutil.copyfile(src / name, self.work / name)
        driver = self.work / 'desktop.rs'
        driver.write_text((src / 'desktop.rs').read_text() +
                          '\n#[cfg(test)] #[path = "live_seat.rs"] mod live_seat;\n')
        shutil.copyfile(ROOT / 'tests/live_seat.rs', self.work / 'live_seat.rs')
        obj = self.work / 'seat.o'
        binary = self.work / 'seat'
        self.invoke(*CLANG, '-I', 'userland/experiments/x11', '-c', 'tests/live_seat.c', '-o', obj)
        self.invoke(*RUST, '-Dwarnings', '--test', '--cfg', 'native_interactive', '-C', 'link-arg=' + str(obj),
                    driver, '-o', binary)
        out = self.invoke(binary, '--test-threads=1', 'live_seat::')
        self.assertIn('test result: ok. 5 passed; 0 failed; 0 ignored;', out)

    def test_mapping(self):
        (self.work / 'kernel').symlink_to(ROOT / 'kernel', target_is_directory=True)
        driver = self.work / 'live_mapping.zig'
        shutil.copyfile(ROOT / 'tests/live_mapping.zig', driver)
        self.invoke('zig', 'test', driver, '--test-filter', 'live mapping denial',
                    '--cache-dir', self.work / 'cache', '--global-cache-dir', self.work / 'global',
                    '--test-no-exec', '-femit-bin=' + str(self.work / 'mapping'))
        result = subprocess.run([self.work / 'mapping'], capture_output=True, text=True,
                                timeout=15, check=True)
        self.assertIn('All 1 tests passed.', result.stderr)

    def test_dispatcher(self):
        import live_stream_check
        self.assertIn('test result: ok. 1 passed; 0 failed; 0 ignored;',
                      live_stream_check.run(self.work))
