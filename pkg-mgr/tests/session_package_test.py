# SPDX-License-Identifier: BSD-2-Clause
"""Focused controls for private ABI24 package intake and tool failures."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mk'))
import session_package as package


class Package(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def test_wrong_archive_never_unpacked(self):
        bad = self.work / 'bad.tar.gz'
        bad.write_bytes(b'wrong candidate')
        with self.assertRaisesRegex(ValueError, 'archive'):
            package.unpack(bad, self.work)
        self.assertEqual(list(self.work.iterdir()), [bad])

    def test_occupied_and_unsafe_work_rejected(self):
        for leaf in ('wrong', '../session24-test', 'session24-bad$()'):
            with self.assertRaises(ValueError):
                package.new_work(leaf)
        (self.work / 'session24-test').mkdir()
        with self.assertRaises(FileExistsError):
            package.new_work('session24-test', self.work)
        self.assertEqual(len(list(self.work.iterdir())), 1)

    def test_command_failure_is_not_success(self):
        commands = []
        run = package.runner(self.work, commands)
        with self.assertRaisesRegex(ValueError, 'failed'):
            run('reject', ['/bin/sh', '-c', 'echo refused >&2; exit 23'])
        self.assertEqual(commands[0]['exit'], 23)
        self.assertIn('refused', commands[0]['stderr_tail'])
        self.assertTrue(commands[0]['group_absent'])

    def test_descendant_after_exit_is_stopped_before_reap(self):
        commands = []
        run = package.runner(self.work, commands)
        code = ('import os,time; print(os.getpgrp(),flush=True); '
                'pid=os.fork(); time.sleep(2) if pid==0 else None')
        try:
            with self.assertRaisesRegex(ValueError, 'failed'):
                run('orphan', [sys.executable, '-I', '-c', code])
            row = commands[0]
            self.assertEqual(row['exit'], 0)
            self.assertTrue(row['group_absent'])
            self.assertEqual(row['cleanup'], 'descendant-stopped')
            self.assertEqual(row['process_group'], row['pid'])
        finally:
            # Even the original broken runner leaves only a self-expiring
            # worker. Confirm its absence before disposing of the fixture.
            group = int((self.work / 'orphan.stdout').read_bytes())
            end = time.monotonic() + 4
            while not package.group_absent(group) and time.monotonic() < end:
                time.sleep(0.02)
            self.assertTrue(package.group_absent(group))

    @unittest.skipUnless(os.getenv('AETHER_SESSION_ARCHIVE'), 'requires pinned ABI24 candidate')
    def test_source_and_sdk_closure(self):
        members = package.unpack(Path(os.environ['AETHER_SESSION_ARCHIVE']), self.work)
        self.assertEqual(len(members), 574)
        self.assertFalse((self.work / 'source/sdk/stage').exists())
        self.assertTrue((self.work / 'source/sdk/empty-root').is_dir())
        self.assertEqual(sum(p.startswith('sdk/stage/usr/') for p in members), 231)
        (self.work / 'sdk').mkdir()
        with self.assertRaisesRegex(ValueError, 'SDK'):
            package.package_link.inputs(self.work / 'source', self.work / 'sdk')
        with self.assertRaises(FileExistsError):
            package.unpack(Path(os.environ['AETHER_SESSION_ARCHIVE']), self.work)


if __name__ == '__main__':
    unittest.main()
