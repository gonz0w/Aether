# SPDX-License-Identifier: BSD-2-Clause
"""Host-only transport check. Neither installed image nor a VM is used."""
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FD = ROOT / 'userland/experiments/filesystem-service'


class VisibleStreams(unittest.TestCase):
    def test_connected_adapters(self):
        scratch = ROOT / 'zig-out'
        scratch.mkdir(exist_ok=True)
        deadline = time.monotonic() + 120
        with tempfile.TemporaryDirectory(dir=scratch, prefix='visible-streams-') as tmp:
            work = Path(tmp)

            def run(*args):
                remaining = deadline - time.monotonic()
                self.assertGreater(remaining, 0)
                result = subprocess.run(args, cwd=ROOT, check=True, stdout=subprocess.PIPE,
                                        text=True, timeout=min(60, remaining))
                self.assertLess(sum(p.stat().st_size for p in work.rglob('*') if p.is_file()),
                                80 * 1024 * 1024)
                return result.stdout

            objects = []
            for source in (FD / 'fd-desktop-socket.c', ROOT / 'tests/desktop_streams.c'):
                obj = work / (source.stem + '.o')
                run('clang', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I', FD,
                    '-DAEFD_DESKTOP', '-DAEFD_EXEC_BINDINGS', '-DAEFD_FORK_BINDINGS',
                    '-Dclock_gettime=stream_clock', '-Dnanosleep=stream_sleep',
                    '-c', source, '-o', obj)
                objects.extend(['-C', 'link-arg=' + str(obj)])
            binary = work / 'streams'
            run('rustc', '+1.98.0', '--edition=2024', '--cfg', 'native_desktop_visible',
                '-Dwarnings', *objects, 'tests/desktop_streams.rs', '-o', binary)
            self.assertEqual(run(binary), 'PASS visible streams: pressure, interruption, '
                             'isolation, reconnect, retirement\n')
