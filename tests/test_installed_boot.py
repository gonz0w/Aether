# SPDX-License-Identifier: BSD-2-Clause
"""Locked installed-disk handoff over small disposable host files."""
import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import installed_boot as boot


ADMIT = b'NATIVE MEMORY admitted slot=0 generation=1 used=1341 remaining=6851\n'
EXIT = b'NATIVE terminal slot=0 generation=1 kind=1 detail=5\n'
PANIC = b'AETHER PANIC: native supervisor terminated\n'
REFUSAL = ADMIT + EXIT + b'NATIVE PANIC pc=123\n' + PANIC


def stopped_failure():
    return dict(status='failed', terminal=None, error='unexpected guest panic',
                input_bytes=0, input_stages=[], host_stop_confirmed=True, group_absent=True,
                stdout_eof=True, stderr_eof=True, capture_complete=True, stop_signal_sent=True,
                returncode=-15)


class InstalledHandoff(unittest.TestCase):
    def setUp(self):
        self.media = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.disk = self.media / 'blank.raw'
        self.disk.write_bytes(b'private disposable backing')
        with self.disk.open('rb') as stream:
            self.before = boot.inventory.observe([stream])[0]
        self.plan = b'P' * 2728
        self.pin = 'a' * 64
        self.enterContext(patch.object(boot.partition, 'verify_metadata'))
        self.protected = self.enterContext(patch.object(
            boot.partition, 'protected_digest', return_value=self.pin))
        self.esp = self.enterContext(patch.object(boot, 'verify_esp'))

    def run_locked(self, **kwargs):
        return boot.run_locked(self.media, self.before, self.plan, b'aether-test',
                               'b' * 64, '/unused/qemu', 'c' * 64, **kwargs)

    def lock_status(self):
        command = """
import fcntl, os, sys
with open(sys.argv[1], 'r+b') as stream:
    try:
        fcntl.lockf(stream, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0, os.SEEK_SET)
    except BlockingIOError:
        raise SystemExit(23)
"""
        return subprocess.run([sys.executable, '-B', '-c', command, str(self.disk)],
                              capture_output=True, timeout=5)

    def test_success_holds_one_backing_and_closes_both_descriptors(self):
        held = []

        def session(out, qemu, fds, hostname, mode):
            self.assertEqual(out, self.media / 'installed-run')
            self.assertEqual(qemu, '/unused/qemu')
            self.assertEqual(hostname, b'aether-test')
            self.assertEqual(len(fds), 2)
            self.assertEqual(len(set(fds)), 2)
            expected = self.disk.stat()
            for fd in fds:
                actual = os.fstat(fd)
                self.assertEqual((actual.st_dev, actual.st_ino, actual.st_size),
                                 (expected.st_dev, expected.st_ino, expected.st_size))
            access = {fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE for fd in fds}
            self.assertEqual(access, {os.O_RDONLY, os.O_RDWR})
            contention = self.lock_status()
            self.assertEqual(contention.returncode, 23, contention.stderr.decode())
            held.extend(fds)

        with patch.object(boot, 'session', side_effect=session) as launch:
            result = self.run_locked()
        launch.assert_called_once()
        self.assertEqual(result['after'], self.before)
        self.assertEqual(result['protected_sha256'], self.pin)
        self.esp.assert_called_once()
        for fd in held:
            with self.assertRaises(OSError):
                os.fstat(fd)
        unlocked = self.lock_status()
        self.assertEqual(unlocked.returncode, 0, unlocked.stderr.decode())

    def test_changed_content_or_replaced_backing_never_starts_session(self):
        root = self.media
        for replacement in (False, True):
            with self.subTest(replacement=replacement):
                self.media = root / ('replaced' if replacement else 'changed')
                self.media.mkdir()
                self.disk = self.media / 'blank.raw'
                self.disk.write_bytes(b'private disposable backing')
                with self.disk.open('rb') as stream:
                    self.before = boot.inventory.observe([stream])[0]
                if replacement:
                    self.disk.rename(self.media / 'retired')
                    self.disk.write_bytes(b'private disposable backing')
                else:
                    self.disk.write_bytes(b'changed disposable backing')
                with patch.object(boot, 'session') as launch:
                    with self.assertRaises((OSError, ValueError, RuntimeError)):
                        self.run_locked()
                launch.assert_not_called()
                self.assertFalse((self.media / 'installed-run/result.json').exists())

    def test_failed_session_consumes_attempt_and_closes_descriptors(self):
        held = []

        def fail(out, qemu, fds, hostname, mode):
            held.extend(fds)
            raise RuntimeError('Unconfirmed guest completion')

        with patch.object(boot, 'session', side_effect=fail) as launch:
            with self.assertRaises(RuntimeError):
                self.run_locked()
            self.assertTrue((self.media / 'installed-run').is_dir())
            self.assertFalse((self.media / 'installed-run/result.json').exists())
            with self.assertRaises((OSError, ValueError, RuntimeError)):
                self.run_locked()
        launch.assert_called_once()
        for fd in held:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_startup_failure_records_stopped_disk_without_export_or_retry(self):
        # Exercise the real capture, signal and reap path with a short-lived stand-in.
        program = 'import os, time; os.write(1, ' + repr(REFUSAL) + '); time.sleep(5)'
        args = [sys.executable, '-B', '-c', program]
        with patch.object(boot, 'command', return_value=args) as command, \
                patch.object(boot.shutil, 'copyfile'), patch.object(boot.roots, 'digest', return_value=self.pin):
            with self.assertRaisesRegex(RuntimeError, 'filesystem'):
                self.run_locked()
            with self.assertRaises(FileExistsError):
                self.run_locked()
        command.assert_called_once()
        out = self.media / 'installed-run'
        failure = boot.roots.checked_json(out / 'failure.json')
        self.assertEqual(failure['schema'], 'aether-installed-startup-failure-v1')
        self.assertEqual(failure['plan_sha256'], hashlib.sha256(self.plan).hexdigest())
        self.assertEqual(failure['engine_exit'], 5)
        self.assertEqual(failure['after'], self.before)
        self.assertEqual(failure['protected_after_sha256'], self.pin)
        self.assertEqual(failure['export'], 'unknown')
        self.assertEqual((out / 'uart.bin').read_bytes(), REFUSAL)
        self.assertTrue(boot.roots.checked_json(out / 'transport.json')['group_absent'])
        self.assertFalse((out / 'result.json').exists())

    def test_startup_failure_cli_checks_protected_ranges_in_every_mode(self):
        root = self.media
        for mode, flags in [('check', []), ('save', ['--save']), ('readback', ['--reboot-from-sha256', self.pin])]:
            with self.subTest(mode=mode), contextlib.ExitStack() as stack:
                self.media = root / 'userland/build' / mode
                self.media.mkdir(parents=True, mode=0o700)
                self.disk = self.media / 'blank.raw'
                self.disk.write_bytes(b'private backing')
                with self.disk.open('rb') as disk:
                    before = boot.inventory.observe([disk])[0]
                stack.enter_context(patch.object(boot, 'ROOT', root))
                stack.enter_context(patch.object(boot, 'admit', return_value=(
                    before, self.plan, b'lab', self.pin, self.pin)))
                stack.enter_context(patch.object(boot, 'verify'))
                stack.enter_context(patch.object(boot.shutil, 'which', return_value=sys.executable))
                stack.enter_context(patch.object(boot.shutil, 'copyfile'))
                stack.enter_context(patch.object(boot.subprocess, 'check_output',
                                                 return_value='QEMU emulator version ' + boot.LOCK['qemu']))
                capture = stack.enter_context(patch.object(boot.serial, 'capture', return_value=(
                    b'never-echo\n' + REFUSAL, stopped_failure())))
                expected = 'f' * 64 if mode == 'save' else self.pin
                self.protected.side_effect = [self.pin, expected]
                output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                errors = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
                self.assertEqual(boot.main(['--media', str(self.media), '--stage-receipt-sha256', self.pin,
                                           '--selection', 'ignored', '--installed-build', 'ignored', *flags]), 1)
                capture.assert_called_once()
                self.assertEqual(output.getvalue(), '')
                self.assertIn('filesystem', errors.getvalue())
                self.assertIn('detached', errors.getvalue())
                self.assertNotIn('never-echo', errors.getvalue())
                self.assertEqual('protected bytes changed' in errors.getvalue(), mode == 'save')
                out = self.media / ('installed-reboot' if mode == 'readback' else 'installed-run')
                failure = boot.roots.checked_json(out / 'failure.json')
                self.assertEqual(failure['protected_after_sha256'], expected)
                self.assertFalse((out / 'result.json').exists())

    def test_uncertain_stop_prevents_post_failure_inspection(self):
        lost = dict(stopped_failure(), group_absent=False, host_stop_confirmed=False)
        with patch.object(boot.shutil, 'copyfile'), patch.object(boot.roots, 'digest', return_value=self.pin), \
                patch.object(boot.serial, 'capture', return_value=(REFUSAL, lost)), \
                patch.object(boot.inventory, 'observe', wraps=boot.inventory.observe) as observe:
            with self.assertRaises(ValueError):
                self.run_locked()
            observe.assert_called_once()
            self.protected.assert_called_once()
        out = self.media / 'installed-run'
        self.assertTrue((out / 'attempt.json').exists())
        self.assertFalse((out / 'failure.json').exists())
        self.assertFalse((out / 'result.json').exists())

    def test_sealed_fixture_never_sends_input_or_publishes_export(self):
        transport = stopped_failure()
        del transport['error']
        transport.update(status='complete', terminal='startup-failure')
        root = self.media
        cases = [('missing', 201, True, True), ('corrupt', 202, True, True),
                 ('missing', 202, True, False), ('corrupt', 203, True, False),
                 ('missing', 201, False, False), ('unavailable', 204, False, True),
                 ('unavailable', 204, True, False), ('unavailable', 203, False, False)]
        for index, (mode, code, changed, expected) in enumerate(cases):
            self.media = root / str(index)
            self.media.mkdir()
            self.disk = self.media / 'blank.raw'
            self.disk.write_bytes(b'original')
            with self.disk.open('rb') as disk:
                self.before = boot.inventory.observe([disk])[0]

            def capture(argv, *, inputs, failure, pass_fds, file_limit):
                self.assertTrue(failure)
                self.assertEqual(inputs, ())
                if changed:
                    os.pwrite(pass_fds[0], b'x', 0)
                return REFUSAL.replace(b'detail=5', f'detail={code}'.encode()), transport

            with self.subTest(mode=mode, code=code, changed=changed), patch.object(boot.shutil, 'copyfile'), \
                    patch.object(boot.roots, 'digest', return_value=self.pin), \
                    patch.object(boot.serial, 'capture', side_effect=capture) as start:
                with self.assertRaises(boot.StartupFailure) as failure:
                    self.run_locked(mode=mode)
                if mode == 'unavailable':
                    self.assertEqual('Root pool import failed' in str(failure.exception), code == 204)
                    self.assertEqual('disk changed unexpectedly' in str(failure.exception), changed and code == 204)
                    with self.assertRaises((FileExistsError, ValueError)):
                        self.run_locked(mode=mode)
                start.assert_called_once()
                out = self.media / 'installed-run'
                report = boot.roots.checked_json(out / 'failure.json')
                key = 'root_import_fixture' if mode == 'unavailable' else 'settings_fixture'
                self.assertEqual(report[key], mode)
                self.assertIs(report['expected_refusal'], expected)
                self.assertEqual(report['export'], 'unknown')
                self.assertFalse((out / 'result.json').exists())

    def test_changed_protected_bytes_withhold_success_and_prevent_replay(self):
        launched = False

        def session(out, qemu, fds, hostname, mode):
            nonlocal launched
            launched = True

        self.protected.side_effect = lambda disk: ('d' * 64 if launched else self.pin)
        with patch.object(boot, 'session', side_effect=session) as launch:
            with self.assertRaises((OSError, ValueError, RuntimeError)):
                self.run_locked()
            self.assertFalse((self.media / 'installed-run/result.json').exists())
            with self.assertRaises((OSError, ValueError, RuntimeError)):
                self.run_locked()
        launch.assert_called_once()

    def test_reboot_checks_protected_bytes_and_consumes_its_own_attempt(self):
        with patch.object(boot, 'session', side_effect=RuntimeError('lost stop')) as start:
            with self.assertRaises(ValueError):
                self.run_locked(mode='readback', save_pin='d' * 64, prior_protected='e' * 64)
            start.assert_not_called()
            with self.assertRaises(RuntimeError):
                self.run_locked(mode='readback', save_pin='d' * 64, prior_protected=self.pin)
            with self.assertRaises(FileExistsError):
                self.run_locked(mode='readback', save_pin='d' * 64, prior_protected=self.pin)
            start.assert_called_once()
        out = self.media / 'installed-reboot'
        self.assertFalse((out / 'result.json').exists())
        self.assertEqual(boot.roots.checked_json(out / 'attempt.json')['save_receipt_sha256'], 'd' * 64)


class InstalledBoot(unittest.TestCase):
    def test_only_unambiguous_engine_exit_before_shell_is_diagnosed(self):
        stopped = stopped_failure()
        self.assertEqual(boot.startup_exit(REFUSAL, stopped), 5)
        self.assertEqual(boot.startup_exit(ADMIT + EXIT.replace(b'=5', b'=2') + PANIC, stopped), 2)
        for change in (dict(error='timeout'), dict(stop_error='timeout'), dict(input_bytes=1),
                       dict(input_stages=[{}]), dict(returncode=-9), dict(capture_complete=False),
                       dict(host_stop_confirmed=False), dict(group_absent=False), dict(terminal='halt'),
                       dict(stderr_eof=False), dict(stop_signal_sent=False), dict(first_prompt_offset=4)):
            with self.subTest(change=change):
                self.assertIsNone(boot.startup_exit(REFUSAL, dict(stopped, **change)))
        for raw in (PANIC, EXIT + ADMIT + PANIC, ADMIT + PANIC, ADMIT + EXIT, REFUSAL[:-1],
                    ADMIT + REFUSAL, ADMIT.replace(b'slot=0', b'slot=1') + REFUSAL,
                    EXIT + REFUSAL, REFUSAL + PANIC, REFUSAL + boot.serial.PROMPT,
                    b'AETHER NATIVE BLOCK PASS\n' + REFUSAL, b'NATIVE init halted ticks=3\n' + REFUSAL,
                    REFUSAL.replace(b'kind=1', b'kind=2'), REFUSAL.replace(b'generation=1', b'generation=2'),
                    REFUSAL.replace(b'detail=5', b'detail=0'), REFUSAL.replace(b'detail=5', b'detail=256')):
            with self.subTest(raw=raw):
                self.assertIsNone(boot.startup_exit(raw, stopped))

    def test_only_matching_qemu_version_reaches_locked_handoff(self):
        from types import SimpleNamespace

        def version(argv, *, timeout, text=False):
            return line.decode() if text else line

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        args = SimpleNamespace(media=root / 'userland/build/media', stage_receipt_sha256='c' * 64,
                               selection=None, installed_build=None, save=False, reboot_from_sha256=None)
        args.media.mkdir(mode=0o700, parents=True)
        self.enterContext(patch.object(boot, 'ROOT', root))
        self.enterContext(patch.object(boot, 'verify'))
        self.enterContext(patch.object(boot, 'admit', return_value=([42], b'', b'lab', 'pin', None)))
        self.enterContext(patch.object(boot.shutil, 'which', return_value='/unused/qemu'))
        self.enterContext(patch.object(boot.subprocess, 'check_output', side_effect=version))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        boundary = self.enterContext(patch.object(boot, 'run_locked', side_effect=RuntimeError('at lock')))
        line = b'QEMU emulator version other\n'
        with self.assertRaises(ValueError):
            boot.launch(args)
        boundary.assert_not_called()
        line = ('QEMU emulator version ' + boot.LOCK['qemu'] + '\n').encode()
        with self.assertRaisesRegex(RuntimeError, 'at lock'):
            boot.launch(args)
        boundary.assert_called_once()

    SETTINGS = b'AEBT0001' + bytes([1] * 4 + [0] * 4) + b'lab-7'.ljust(64, b'\0')

    def staged(self, settings, fixture=None):
        from test_storage_partition import sample_inputs
        records, guids = sample_inputs()
        checkout = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root = checkout / 'userland/build/media'
        root.mkdir(mode=0o700, parents=True)
        (root / 'esp-stage').mkdir()
        (root / 'owner').mkdir()
        (root / 'owner/first-boot.bin').write_bytes(settings)
        envelope = b'AENFS015early'
        (root / 'envelope.bin').write_bytes(envelope)
        cold = records[2]
        before = [*cold[:4], 'a' * 64]
        pins = boot.installed.selection(before[0], guids, 41, 42, envelope)
        selected = dict(pool_guid=41, leaf_guid=42, gpt_guids=guids.hex(),
                        members={'BOOT/NATIVE.BIN': dict(bytes=len(envelope), sha256=pins[:32].hex())},
                        installed=dict(target_sha256=pins[32:].hex()),
                        installation=dict(first_boot_sha256=hashlib.sha256(settings).hexdigest()))
        if fixture == 'unavailable':
            selected['installed']['root_import_fixture'] = fixture
        elif fixture is not None:
            selected['installed']['settings_fixture'] = fixture
        inspection = root / 'inspection.json'
        inspection.write_text(json.dumps(dict(selection=selected)))
        canonical = (json.dumps(selected, sort_keys=True, separators=(',', ':')) + '\n').encode()
        receipt = root / 'esp-stage/result.json'
        boot.roots.save_json(receipt, dict(before=cold, after=before, state='staged and verified',
                            first_lba=2048, bytes=256 << 20, preview_sha256='b' * 64,
                            selection_sha256=hashlib.sha256(canonical).hexdigest(), cold_receipt_sha256='c' * 64))
        return root, boot.roots.digest(receipt), selected, cold, before, pins

    def test_fixture_must_match_reviewed_selection_before_launch(self):
        for sealed in (None, 'missing', 'corrupt', 'unavailable', 'unknown'):
            root, pin, _, cold, _, _ = self.staged(self.SETTINGS, sealed)
            with patch.object(boot.stage, 'admission', return_value=(cold, b'')):
                for requested in (None, 'missing', 'corrupt', 'unavailable'):
                    args = (root, pin, root / 'inspection.json', root)
                    with self.subTest(sealed=sealed, requested=requested):
                        if requested == sealed:
                            boot.admit(*args, fixture=requested)
                        else:
                            with self.assertRaisesRegex(ValueError, 'fixture'):
                                boot.admit(*args, fixture=requested)

    def test_import_fixture_cannot_mix_profiles_or_reboot(self):
        root, pin, _, _, _, _ = self.staged(self.SETTINGS, 'unavailable')
        with self.assertRaisesRegex(ValueError, 'reboot'):
            boot.admit(root, pin, root / 'inspection.json', root, 'a' * 64, fixture='unavailable')
        for record in (dict(root_import_fixture='missing'), dict(settings_fixture='unavailable'),
                       dict(settings_fixture='missing', root_import_fixture='unavailable')):
            with self.assertRaisesRegex(ValueError, 'fixture'):
                boot.installed.fixture_binding('unavailable', record)
        for extra in (['--save'], ['--reboot-from-sha256', pin], ['--settings-fixture', 'corrupt']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                boot.main(['--media', str(root), '--stage-receipt-sha256', pin, '--selection', 'unused',
                           '--installed-build', 'unused', '--root-import-fixture', *extra])
            self.assertEqual(error.exception.code, 64)

    def test_matching_digest_cannot_admit_malformed_build_settings(self):
        malformed = b'AEBT0001' + bytes(8) + b'never-echo'.ljust(64, b'\0')
        root, pin, _, cold, _, _ = self.staged(malformed)
        with patch.object(boot.stage, 'admission', return_value=(cold, b'')):
            with self.assertRaisesRegex(boot.InvalidSettings, 'settings'):
                boot.admit(root, pin, root / 'inspection.json', root)

    def test_settings_refusal_is_before_qemu_and_does_not_echo_input(self):
        root, pin, _, _, _, _ = self.staged(self.SETTINGS)
        settings = root / 'owner/first-boot.bin'
        settings.unlink()
        self.enterContext(patch.object(boot, 'ROOT', root.parents[2]))
        verify = self.enterContext(patch.object(boot, 'verify'))
        version = self.enterContext(patch.object(boot.subprocess, 'check_output'))
        start = self.enterContext(patch.object(boot, 'run_locked'))
        args = ['--media', str(root), '--stage-receipt-sha256', pin, '--installed-build', str(root),
                '--selection', str(root / 'inspection.json')]
        replacement = self.SETTINGS[:16] + b'never-echo'.ljust(64, b'\0')
        for data in (None, self.SETTINGS[:-1], self.SETTINGS + b'\0', replacement, 'symlink'):
            if data == 'symlink':
                original = root / 'never-echo'
                original.write_bytes(self.SETTINGS)
                settings.unlink()
                settings.symlink_to(original)
            elif data is not None:
                settings.write_bytes(data)
            for flags in ([], ['--save'], ['--reboot-from-sha256', 'd' * 64]):
                output, errors = io.StringIO(), io.StringIO()
                with self.subTest(data=data, flags=flags), contextlib.redirect_stdout(output), \
                        contextlib.redirect_stderr(errors):
                    self.assertEqual(boot.main(args + flags), 1)
                    self.assertEqual(output.getvalue(), '')
                    message = errors.getvalue()
                    self.assertIn('first-boot settings', message)
                    self.assertIn('QEMU did not start', message)
                    self.assertNotIn('never-echo', message)
                    self.assertNotIn(str(root), message)
        verify.assert_not_called()
        version.assert_not_called()
        start.assert_not_called()
        self.assertFalse((root / 'installed-run').exists())
        self.assertFalse((root / 'installed-reboot').exists())

    def test_launch_admission_binds_the_reviewed_export_and_session(self):
        root, pin, selected, cold, before, pins = self.staged(self.SETTINGS)
        inspection = root / 'inspection.json'
        envelope = (root / 'envelope.bin').read_bytes()
        guids = bytes.fromhex(selected['gpt_guids'])
        with patch.object(boot.stage, 'admission', return_value=(cold, b'')) as prior:
            with patch.object(boot.secrets, 'randbelow', return_value=22):
                observed, plan, host, esp, protected = boot.admit(root, pin, inspection, root)
            prior.assert_called_once_with(root, 'c' * 64, selected)
            self.assertEqual((observed, host, esp), (before, b'lab-7', 'b' * 64))
            self.assertEqual(plan, boot.installed.launch_plan(before, 23, guids, 41, 42, envelope, pins))
            with self.assertRaises(ValueError):
                boot.admit(root, 'f' * 64, inspection, root)
            self.assertIsNone(protected)
            run = root / 'installed-run'
            run.mkdir()
            after = [*before[:2], 100, 101, 'f' * 64]
            saved = dict(state='exported and stopped', mode='save', stage_receipt_sha256=pin,
                         before=before, after=after, generation=23, plan_sha256=hashlib.sha256(plan).hexdigest(),
                         protected_sha256='d' * 64)
            result = run / 'result.json'
            result.write_text(json.dumps(saved))
            save_pin = boot.roots.digest(result)
            with patch.object(boot.secrets, 'randbelow', return_value=23):
                reboot = boot.admit(root, pin, inspection, root, save_pin)
            self.assertEqual(reboot, (after, boot.installed.launch_plan(after, 24, guids, 41, 42,
                                                                       envelope, pins), host, esp, 'd' * 64))
            with patch.object(boot.secrets, 'randbelow', return_value=22), self.assertRaises(ValueError):
                boot.admit(root, pin, inspection, root, save_pin)
            with self.assertRaises(ValueError):
                boot.admit(root, pin, inspection, root, '0' * 64)
            for key, value in [('state', 'uncertain'), ('mode', 'check'), ('before', after),
                               ('generation', 0), ('stage_receipt_sha256', 'b' * 64), ('after', before),
                               ('after', [99, *after[1:]]), ('plan_sha256', 'a' * 64)]:
                result.write_text(json.dumps({**saved, key: value}))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    boot.admit(root, pin, inspection, root, boot.roots.digest(result))
            for path in (root / 'envelope.bin', root / 'owner/first-boot.bin', inspection):
                original = path.read_bytes()
                path.write_bytes(json.dumps(dict(selection={**selected, 'pool_guid': 43})).encode()
                                 if path == inspection else bytes(len(original)))
                with self.subTest(path=path.name), self.assertRaises(ValueError):
                    boot.admit(root, pin, inspection, root)
                path.write_bytes(original)

    def test_offline_one_disk_only_and_settings_before_clean_halt(self):
        out = Path('work')
        argv = boot.command(out, 'qemu', out / 'vars.fd', (5, 6))
        self.assertEqual(argv[argv.index('-nic') + 1], 'none')
        self.assertNotIn('-cdrom', argv)
        self.assertEqual(argv.count('-drive'), 3)
        self.assertEqual(sum('/dev/fdset/3' in s for s in argv), 1)
        self.assertIn('name=opt/org.aether/installed-snapshot,file=work/snapshot.bin', argv)
        self.assertIn('name=opt/org.aether/installed-plan,file=work/plan.bin', argv)
        self.assertTrue(any('virtio-blk-pci,drive=root,addr=0x6,' in s for s in argv))
        transport = dict(status='complete', terminal='halt', host_stop_confirmed=True, group_absent=True,
                         capture_complete=True, returncode=0,
                         input_stages=[dict(accepted_bytes=len(command)) for command in boot.INPUTS])
        raw = b'AETHER-ZSH> print ...\r\nINSTALLED lab-7 vt100 C UTC0 /home\r\nAETHER-ZSH> exit 0\r\n'
        for slot in (b'1', b'0'):
            raw += b'NATIVE terminal slot=' + slot + b' generation=1 kind=1 detail=0\n'
            raw += b'NATIVE CLEANUP v=1 slot=' + slot + b' generation=1 phase=7 reclaimed=1\n'
        raw += (b'AETHER DEVELOPMENT OWNER v=1 requests=23 descendants=0 root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
                b'NATIVE init halted ticks=389 idle=4 reclaimed=2\nAETHER NATIVE BLOCK PASS\n')
        boot.check(raw, transport, b'lab-7')
        for wrong in (b'lab-7', b'UTC0', b'phase=7', b'root_status=0', b'BLOCK PASS'):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                boot.check(raw.replace(wrong, b'changed'), transport, b'lab-7')
        with self.assertRaises(ValueError):
            boot.check(raw, dict(transport, host_stop_confirmed=False), b'lab-7')

    def test_save_and_readback_require_their_own_prompt_results(self):
        child = (b'6\nNATIVE terminal slot=2 generation=1 kind=1 detail=0\n'
                 b'NATIVE CLEANUP v=1 slot=2 generation=1 phase=7 reclaimed=1\nRUN 0')
        for mode, outputs in [('save', [b'WRITE 0', b'installed bytecount 0.1\nIMPORT 0']),
                              ('readback', [b'abcdef SAVED 0', b'verified bytecount 0.1\nVERIFY 0', child])]:
            count = int(mode == 'readback')
            commands = boot.COMMANDS[mode]
            self.assertTrue(all(len(c) <= 71 and c.endswith(b'\r') for c in commands))
            self.assertEqual(b'pkg import' in b''.join(commands), not count)
            transport = dict(status='complete', terminal='halt', host_stop_confirmed=True, group_absent=True,
                             capture_complete=True, returncode=0,
                             input_stages=[dict(accepted_bytes=len(c)) for c in commands])
            raw = b''.join(boot.serial.PROMPT + b'echo\r\n' + line + b'\r\n'
                           for line in [b'INSTALLED lab-7 vt100 C UTC0 /home', *outputs, b'exit 0'])
            for slot in (b'1', b'0'):
                raw += b'NATIVE terminal slot=' + slot + b' generation=1 kind=1 detail=0\n'
                raw += b'NATIVE CLEANUP v=1 slot=' + slot + b' generation=1 phase=7 reclaimed=1\n'
            raw += (f'AETHER DEVELOPMENT OWNER v=1 requests=23 descendants={count} root_status=0 '
                    f'pipe_cleanup=0 mode_cleanup=0\nNATIVE init halted ticks=389 idle=4 reclaimed={count+2}\n'
                    'AETHER NATIVE BLOCK PASS\n').encode()
            boot.check(raw, transport, b'lab-7', mode)
            for bad in [*outputs, b'descendants=', b'lab-7', b'phase=7', b'BLOCK PASS']:
                with self.subTest(mode=mode, bad=bad), self.assertRaises(ValueError):
                    boot.check(raw.replace(bad, b'bad'), transport, b'lab-7', mode)
            if count:
                for bad in (b'abcdef', b'6\n', b'RUN 0', b'slot=2', b'verified bytecount'):
                    with self.subTest(bad=bad), self.assertRaises(ValueError):
                        boot.check(raw.replace(bad, b'bad'), transport, b'lab-7', mode)


if __name__ == '__main__':
    unittest.main()
