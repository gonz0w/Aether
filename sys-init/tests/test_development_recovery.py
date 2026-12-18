# SPDX-License-Identifier: BSD-2-Clause
"""Read-only controls for the stopped development storage checkpoint."""
from contextlib import ExitStack
import hashlib
import importlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from bounded_tools import run_tool
runner = importlib.import_module('run-development')


class RecoveryTests(unittest.TestCase):
    @patch.object(runner.boot, 'FIXTURE_BYTES', 2 << 20)
    def test_exact_label_loss_preserves_every_other_byte(self):
        # Independent raw offsets for a small, nonzero fixture with two guards.
        guard = b'\xa5' * 4096
        clean = bytearray(guard + b'U' * (2 << 20) + guard)
        offsets = [20480, 282624, 1593344, 1855488]
        for start in offsets:
            clean[start:start + 13] = b'testpool_zstd'
        expected = hashlib.sha256(clean).hexdigest()
        damaged = clean.copy()
        for start in offsets:
            damaged[start:start + 114688] = bytes(114688)
        projected = runner.label_loss_digest(io.BytesIO(clean), expected)
        self.assertEqual(projected, hashlib.sha256(damaged).hexdigest())
        for offset in (0, 20479, 20480, 135168, 1 << 20, -1):
            changed = clean.copy()
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                runner.label_loss_digest(io.BytesIO(changed), expected)
        for value in (clean[:-1], clean + b'x', damaged, b'X' + clean[1:], clean[:-1] + b'Y'):
            with self.assertRaises(ValueError):
                runner.label_loss_digest(io.BytesIO(value), hashlib.sha256(value).hexdigest())

    def test_only_combined_recovery_copies_take_a_checkpoint(self):
        args = SimpleNamespace(with_make=False, with_cc=True, with_terminal=True,
                               fixture=None, checkpoint=('seed', 'a' * 64))
        for mode in runner.RECOVERY_COPIES:
            self.assertEqual(runner.selection(args, mode), 'development-cc-terminal')
            for change in (dict(with_cc=False), dict(with_terminal=False),
                           dict(checkpoint=None), dict(fixture='pool'), dict(package_disk='other')):
                with self.subTest(mode=mode, change=change), self.assertRaises(ValueError):
                    runner.selection(SimpleNamespace(**(vars(args) | change)), mode)
        for mode in ('failure', 'manual', 'recovery-cold', 'recovery-seed', 'runner-cold'):
            with self.assertRaises(ValueError):
                runner.selection(args, mode)

    @patch.object(runner.boot, 'FIXTURE_BYTES', 2 << 20)
    @patch('openzfs_namespace.FIXTURE_BYTES', 2 << 20)
    def test_copies_are_exclusive_and_bound_to_the_latest_clean_seed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            seed = root / 'seed'
            seed.mkdir(mode=0o700)
            (seed / '.lock').touch()
            (seed / 'boot-1').mkdir()
            original = seed / 'native-namespace.raw'
            guard = b'\xa5' * 4096
            data = bytearray(guard + b'U' * (2 << 20) + guard)
            for start in (20480, 282624, 1593344, 1855488):
                data[start:start + 13] = b'testpool_zstd'
            original.write_bytes(data)
            report = dict(iso_sha256=runner.RECOVERY_ISO)
            previous = dict(mode='recovery-seed', role='development-cc-terminal',
                            observed=dict(export='confirmed', clean_halt=True, make='absent', reader_status=0),
                            status='passed', guest_utc=1, iso=runner.RECOVERY_ISO,
                            disk=runner.boot.identity(original), after=runner.boot.digest(original),
                            transport=dict(status='complete', host_stop_confirmed=True, group_absent=True,
                                           capture_complete=True, terminal='halt'))
            export = seed / 'export.json'
            result = seed / 'boot-1/result.json'
            for path in (export, result):
                runner.boot.write_json(path, previous)
            checkpoint = (str(seed), runner.boot.digest(export))

            def copy(destination, damage=False, pair=checkpoint):
                with ExitStack() as stack:
                    return runner.recovery_copy(stack, pair, destination, report, damage)

            for damage in (False, True):
                session = root / str(damage)
                session.mkdir()
                disk = session / original.name
                _, snapshot = copy(disk, damage)
                with original.open('rb') as stream:
                    digest = runner.label_loss_digest(stream, previous['after']) if damage else previous['after']
                self.assertEqual(snapshot['sha256'], digest)
                self.assertNotEqual(runner.boot.identity(disk), previous['disk'])
                self.assertEqual(original.read_bytes(), data)
                with self.assertRaises(FileExistsError):
                    copy(disk)
                self.assertEqual(runner.boot.digest(disk), digest)

            session = root / 'invalid'
            session.mkdir()
            disk = session / original.name
            with self.assertRaises(ValueError):
                copy(disk, pair=(str(seed), 'f' * 64))
            with (seed / '.lock').open('rb') as lock:
                runner.fcntl.flock(lock, runner.fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    copy(disk)
            with original.open('r+b') as stream:
                stream.seek(1 << 20)
                stream.write(b'X')
            with self.assertRaises(ValueError):
                copy(disk)
            original.write_bytes(data)
            (seed / 'boot-2').mkdir()
            with self.assertRaises(ValueError):
                copy(disk)
            self.assertFalse(disk.exists())

    def test_independent_reader_requires_both_exact_files_and_eof(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            source = Path(__file__).resolve().with_name('recovery-files.c')
            executable = work / 'reader'
            run_tool(['cc', '-std=c11', '-Werror', '-Wall', '-Wextra', str(source),
                      '-o', str(executable)], dict(os.environ), work / 'compile.log',
                     timeout=20, cwd=work)

            def check(expected):
                result = subprocess.run([str(executable)], cwd=work, timeout=2)
                self.assertEqual(result.returncode, expected)

            files = {'notes': b'keep my notes\n', 'draft': b'chapter two'}
            for name, data in files.items():
                (work / name).write_bytes(data)
            check(0)
            for name, error in [('notes', 41), ('draft', 42)]:
                path = work / name
                data = files[name]
                path.unlink()
                check(error)
                for bad in (b'', data[:-1], b'X' + data[1:], data + b'\x00'):
                    path.write_bytes(bad)
                    check(error)
                path.write_bytes(data)


if __name__ == '__main__':
    unittest.main()
