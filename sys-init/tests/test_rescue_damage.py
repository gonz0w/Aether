# SPDX-License-Identifier: BSD-2-Clause
"""Host-only controls for the isolated rescue label-loss refusal."""
from contextlib import ExitStack
import importlib
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
runner = importlib.import_module('run-development')


def failure_uart():
    cleanup = b''.join(
        (f'NATIVE CLEANUP v=1 slot=0 generation=1 phase={phase} '
         f'selected={0 if phase == 1 else 10} pages=8192 reclaimed={int(phase == 7)}\n').encode()
        for phase in range(1, 8))
    return (b'NATIVE MEMORY admitted slot=0 generation=1 used=1339 remaining=6853\n'
            b'NATIVE terminal slot=0 generation=1 kind=1 detail=5\n' + cleanup
            + b'AETHER HASH FAIL v=1 c=-5 p=ready t=62 n=0 b=3999614\n'
            b'FS RECLAIMED\nAETHER PANIC: native supervisor terminated\n')


def failure_host():
    return dict(status='complete', terminal='startup-failure', host_stop_confirmed=True,
                group_absent=True, capture_complete=True, stdout_eof=True, stderr_eof=True,
                input_bytes=0, input_stages=[])


class RescueDamage(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.seed = self.root / 'seed'
        self.seed.mkdir(mode=0o700)
        (self.seed / '.lock').touch(mode=0o600)
        (self.seed / 'boot-1').mkdir()
        self.original = self.seed / 'native-namespace.raw'
        data = bytearray(b'\xa5' * 4096 + b'U' * (2 << 20) + b'\xa5' * 4096)
        for start in (20480, 282624, 1593344, 1855488):
            data[start:start + 13] = b'testpool_zstd'
        self.original.write_bytes(data)
        self.clean = bytes(data)
        self.previous = dict(mode=runner.INTERRUPT_SEED, status='passed', role=runner.MOVE_ROLE,
                             iso=runner.MOVE_ISO, qemu='qemu', names=['one', 'two', 'live'],
                             disk=runner.boot.identity(self.original), after=runner.boot.digest(self.original))
        self.receipt = self.seed / 'boot-1/result.json'
        runner.boot.write_json(self.receipt, self.previous)
        self.checkpoint = (str(self.seed), runner.boot.digest(self.receipt))
        self.report = dict(role=runner.MOVE_ROLE, iso_sha256=runner.MOVE_ISO, status='prepared')
        self.args = SimpleNamespace(checkpoint=self.checkpoint, names=self.previous['names'], with_make=False,
                                    fixture=None, image=self.root)
        self.qemu = self.root / 'qemu'; self.qemu.write_bytes(b'fake executable')
        self.template = self.root / 'template'; self.template.write_bytes(b'fresh firmware')
        for target in (runner.boot, importlib.import_module('openzfs_namespace')):
            change = patch.object(target, 'FIXTURE_BYTES', 2 << 20)
            change.start(); self.addCleanup(change.stop)

    def replay(self, source, mode, disk, qemu_digest, names):
        self.assertEqual((source, mode, disk, names),
                         (self.seed, runner.INTERRUPT_ROLLBACK, self.original, self.previous['names']))
        self.assertIn(qemu_digest, ('qemu', runner.boot.digest(self.qemu)))
        return runner.boot.written_native_media_snapshot(disk, self.previous['after'])

    def copy(self, name='copy', checkpoint=None, **kwargs):
        session = self.root / name; session.mkdir(mode=0o700)
        with ExitStack() as handles, patch.object(runner, 'file_continuity', side_effect=self.replay) as replay:
            result = runner.recovery_copy(handles, checkpoint or self.checkpoint,
                session / self.original.name, self.report, True, rescue=('qemu', self.args.names), **kwargs)
        return session, result, replay

    def execute(self, name, raw=None, host=None, effect=None):
        session = self.root / name; session.mkdir(mode=0o700)
        def capture(*args, **kwargs):
            self.assertTrue(kwargs['failure']); self.assertEqual(kwargs['inputs'], ())
            self.assertEqual(kwargs['ready_marker'], runner.RESCUE_PROMPT)
            if effect is not None: effect(session)
            return failure_uart() if raw is None else raw, failure_host() if host is None else host
        with ExitStack() as handles, patch.object(runner, 'file_continuity', side_effect=self.replay), \
             patch.object(runner.boot, 'command', return_value=['fake-qemu']), \
             patch.object(runner, 'capture', side_effect=capture):
            result = runner.run_rescue_damage(handles, self.args, session, self.report,
                                              self.root / 'iso', self.root / 'code', self.template, self.qemu)
        return session, result

    def test_copy_uses_exact_label_loss_and_replays_locked_receipt(self):
        session, (_, snapshot), replay = self.copy()
        replay.assert_called_once()
        changed = bytearray(self.clean)
        for start in (20480, 282624, 1593344, 1855488): changed[start:start + 114688] = bytes(114688)
        disk = session / self.original.name
        self.assertEqual(disk.read_bytes(), changed)
        self.assertEqual(snapshot['sha256'], runner.boot.digest(disk))
        self.assertNotEqual(runner.boot.identity(disk), self.previous['disk'])
        self.assertEqual(self.original.read_bytes(), self.clean)
        self.assertFalse((session / 'export.json').exists())
        with ExitStack() as handles, patch.object(runner, 'file_continuity', side_effect=self.replay):
            with self.assertRaises(FileExistsError):
                runner.recovery_copy(handles, self.checkpoint, disk, self.report, True,
                                     rescue=('qemu', self.args.names))

    def test_bad_pin_replay_extra_attempt_and_locked_seed_refuse_before_copy(self):
        with self.assertRaises(ValueError): self.copy('pin', (str(self.seed), 'f' * 64))
        with (self.seed / '.lock').open('rb') as lock:
            runner.fcntl.flock(lock, runner.fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError): self.copy('locked')
        (self.seed / 'boot-2').mkdir()
        with self.assertRaises(ValueError): self.copy('later')
        (self.seed / 'boot-2').rmdir()
        with self.original.open('r+b') as stream: stream.seek(1 << 20); stream.write(b'X')
        with self.assertRaises(ValueError): self.copy('changed')
        for name in ('pin', 'locked', 'later', 'changed'):
            self.assertFalse((self.root / name / self.original.name).exists())

    def test_success_requires_confirmed_engine_cleanup_and_never_exports(self):
        session, result = self.execute('success')
        self.assertEqual(result['status'], 'passed')
        self.assertTrue(result['observed']['engine_reclaimed'])
        self.assertFalse(result['observed']['shell_admitted'])
        self.assertEqual(result['observed']['export'], 'unverified')
        self.assertEqual(result['before'], result['after'])
        self.assertEqual(runner.boot.read_json(session / 'boot-1/result.json'), result)
        self.assertFalse((session / 'boot-1/vars.fd').exists())
        self.assertFalse((session / 'export.json').exists())
        self.assertEqual(self.original.read_bytes(), self.clean)

    def test_bad_diagnostics_and_transport_retain_failed_result_without_export(self):
        cases = [
            (failure_uart().replace(b'FS RECLAIMED\n', b''), failure_host()),
            (failure_uart() + runner.RESCUE_PROMPT, failure_host()),
            (failure_uart().replace(b'kind=1 detail=5', b'kind=1 detail=0'), failure_host()),
            (failure_uart().replace(b'FS RECLAIMED', b'FS UNCERTAIN'), failure_host()),
            (failure_uart().replace(b'phase=4 selected=10 pages=8192 reclaimed=0\n', b'phase=3 selected=10 pages=8192 reclaimed=0\n'), failure_host()),
            (failure_uart().replace(b'p=ready', b'p=root'), failure_host()),
            (failure_uart().replace(b'c=-5', b'c=-13'), failure_host()),
            (failure_uart().replace(b'FS RECLAIMED\n', b'').replace(b'AETHER HASH FAIL', b'FS RECLAIMED\nAETHER HASH FAIL'), failure_host()),
            (failure_uart(), failure_host() | dict(capture_complete=False)),
            (failure_uart(), failure_host() | dict(host_stop_confirmed=False)),
            (failure_uart(), failure_host() | dict(input_bytes=1)),
            (failure_uart(), failure_host() | dict(hangup_sent=True)),
        ]
        for index, (raw, host) in enumerate(cases):
            name = f'bad-{index}'
            with self.subTest(index=index), self.assertRaises(ValueError): self.execute(name, raw, host)
            session = self.root / name
            result = runner.boot.read_json(session / 'boot-1/result.json')
            self.assertEqual(result['status'], 'failed'); self.assertIn('error', result)
            self.assertFalse((session / 'export.json').exists())
            if not host['host_stop_confirmed']: self.assertTrue((session / 'boot-1/vars.fd').exists())

    def test_copy_or_seed_mutation_is_rejected_and_capture_exception_is_retained(self):
        def change_copy(session):
            with (session / self.original.name).open('r+b') as stream: stream.seek(1 << 20); stream.write(b'X')
        with self.assertRaisesRegex(ValueError, 'changed media'): self.execute('changed-copy', effect=change_copy)
        def change_seed(_):
            with self.original.open('r+b') as stream: stream.seek(1 << 20); stream.write(b'X')
        with self.assertRaisesRegex(ValueError, 'checkpoint changed'): self.execute('changed-seed', effect=change_seed)
        self.original.write_bytes(self.clean)
        def broken(_): raise RuntimeError('capture failed')
        with self.assertRaisesRegex(RuntimeError, 'capture failed'): self.execute('capture-error', effect=broken)
        for name in ('changed-copy', 'changed-seed', 'capture-error'):
            session = self.root / name
            self.assertEqual(runner.boot.read_json(session / 'boot-1/result.json')['status'], 'failed')
            self.assertFalse((session / 'export.json').exists())
        self.assertTrue((self.root / 'capture-error/boot-1/vars.fd').exists())

    def test_prepared_image_requires_move_role_pin_and_unconfigured_image(self):
        import serial_boot
        for report, configured, accepted in [
            (self.report, None, True), (self.report | dict(iso_sha256='f' * 64), None, False),
            (self.report | dict(role='development-rescue-select'), None, False),
            (self.report, 0, False), (self.report | dict(status='failed'), None, False),
        ]:
            with patch.object(runner.boot, 'read_json', return_value=report), \
                 patch.object(serial_boot, 'verify_image', return_value=configured):
                if accepted:
                    self.assertEqual(runner.verified_selection(self.args, runner.DAMAGE_CHECK)[3], runner.MOVE_ROLE)
                else:
                    with self.assertRaises(ValueError): runner.verified_selection(self.args, runner.DAMAGE_CHECK)

    def test_cli_exposes_damage_and_rejects_a_fixture(self):
        script = Path(runner.__file__)
        result = subprocess.run([sys.executable, '-B', str(script), '--help'], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0); self.assertIn(b'rescue-damage', result.stdout)
        result = subprocess.run([sys.executable, '-B', str(script), 'image', 'session', '--qemu', 'qemu',
                                 '--check', runner.DAMAGE_CHECK, '--names', 'one', 'two', 'live', '--fixture', 'disk'],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2); self.assertIn(b'require --fixture', result.stderr)


if __name__ == '__main__':
    unittest.main()
