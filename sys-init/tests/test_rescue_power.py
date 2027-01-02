# SPDX-License-Identifier: BSD-2-Clause
"""The cut is evidence only. It never becomes an ordinary rescue export."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
d = importlib.import_module('run-development')


# Optional historical replay only. No media preparation or launch.
CAPTURES = (
    ('session/boot-1', 'baa6f07d8122fd420efe3742bb766947c59631173ad2de3740272553f27d09ad'),
    ('session/boot-2', '037481d71aa267816d04495dcf65e4a4d4424e652607b9382686205573e39207'),
    ('recovery/boot-1', '7ee43ebe1bd7a9ac7e751d43441e6bf06c31065697b0b7c8031def24f0f0843b'),
    ('recovery/boot-2', '56cca37e73cc007c0f16dbe64599d2b5abbabc7a0ef40a877b0f1f9e0b987967'),
)
RESTORE = 'c239a3aee623776bba40036092a1a0baf70bd0fe29d297ad5c406c02825ff890'
COLD = 'bac19ed6137647bddd401ebb872abc6cbdba7cb58199a9352f0bf35a70724057'


def check_copy_history(origin, restored, cold):
    d.require(restored['power_checkpoint'] == cold['power_checkpoint'] == origin
              and restored['disk'] == cold['disk'] != origin['disk']
              and restored['before'] == origin['sha256']
              and restored['after'] == cold['before']
              and len({origin['sha256'], restored['after'], cold['after']}) == 3,
              'recovery copy history differs')


def replay_interruption(root):
    """Verify the retained #527 disk and captures without recreating the retired copy."""
    from contextlib import ExitStack
    recovery = root / 'recovery'
    restored = d.boot.read_json(d.boot.checked(recovery / 'boot-1/result.json', RESTORE))
    cold = d.boot.read_json(d.boot.checked(recovery / 'boot-2/result.json', COLD))
    names = list(d.POWER_NAMES)
    with ExitStack() as handles:
        # This helper locks and checks the original. It never opens the destination.
        cut, origin = d.power_cut_checkpoint(handles, (root / 'session', d.POWER_CUT_RECEIPT),
                                             recovery / 'native-namespace.raw', restored['qemu'], names)
        check_copy_history(origin, restored, cold)
        for stage, pin in CAPTURES:
            d.boot.checked(root / stage / 'uart.bin', pin)
        for stage, record, mode, iso in (
                ('boot-1', restored, d.POWER_RECOVER, d.POWER_RECOVERY_ISO),
                ('boot-2', cold, d.POWER_VERIFY, d.MOVE_ISO)):
            d.require(record['mode'] == mode and record['iso'] == iso
                      and record['role'] == d.MOVE_ROLE and record['status'] == 'passed'
                      and record['names'] == names and record['qemu'] == cut['qemu'],
                      'recovery profile differs')
            raw = d.boot.regular(recovery / stage / 'uart.bin').read_bytes()
            d.require(d.check(raw, mode, record['transport'], names=names) == record['observed'],
                      'recovery capture differs')
        d.verify_power_origin(origin)
    return cut['after'], restored['after'], cold['after']


class RescuePower(unittest.TestCase):
    def test_recovery_evidence_requires_a_distinct_continuous_copy(self):
        origin = dict(disk=[1, 2], sha256='cut')
        restored = dict(power_checkpoint=origin, disk=[1, 3], before='cut', after='restored')
        cold = dict(power_checkpoint=origin, disk=[1, 3], before='restored', after='cold')
        check_copy_history(origin, restored, cold)
        for change in (dict(disk=[1, 4]), dict(before='other'), dict(after='cut'),
                       dict(power_checkpoint={})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_copy_history(origin, restored, cold | change)
        with self.assertRaises(ValueError):
            check_copy_history(origin, restored | dict(disk=origin['disk']), cold | dict(disk=origin['disk']))

    def test_fixed_sequence(self):
        args = SimpleNamespace(with_make=False, names=['safe', 'copy', 'live'], fixture='fixture')
        self.assertEqual(d.selection(args, d.POWER_SEED), d.MOVE_ROLE)
        with self.assertRaises(ValueError):
            d.selection(args, d.POWER_CUT)
        args.fixture = None
        self.assertEqual(d.selection(args, d.POWER_CUT), d.MOVE_ROLE)
        with self.assertRaises(ValueError):
            d.selection(args, d.POWER_SEED)
        for names in (None, ['safe', 'copy', 'other'], ['live', 'copy', 'safe']):
            args.names = names
            with self.assertRaises(ValueError):
                d.selection(args, d.POWER_CUT)

    def test_uncertain_cut_never_inspects_disk(self):
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp).resolve()
            disk = stage / 'native-namespace.raw'
            disk.write_bytes(b'untouched')
            with patch.object(d.serial, 'capture', return_value=(b'', {'status': 'failed'})), \
                 patch.object(d.boot, 'written_native_media_snapshot') as snapshot:
                with self.assertRaises((ValueError, KeyError)):
                    d.run_power_cut(stage, disk, {'disk': d.boot.identity(disk), 'command': []})
                snapshot.assert_not_called()
            self.assertEqual(d.boot.read_json(stage / 'result.json')['status'], 'failed')
            self.assertFalse((stage / 'export.json').exists())


class RescuePowerRecovery(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        self.handles = ExitStack()
        self.addCleanup(self.handles.close)
        temp = self.handles.enter_context(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.seed = self.root / 'cut'
        self.seed.mkdir(mode=0o700)
        (self.seed / '.lock').touch(mode=0o600)
        for number in (1, 2):
            stage = self.seed / f'boot-{number}'
            stage.mkdir()
            (stage / 'uart.bin').write_bytes(b'seed' if number == 1 else b'cut')
        self.original = self.seed / 'native-namespace.raw'
        self.original.write_bytes(b'\xa5' * 4096 + b'X' * (2 << 20) + b'\xa5' * 4096)
        self.disk_hash = d.boot.digest(self.original)
        self.names = list(d.POWER_NAMES)
        identity = d.boot.identity(self.original)
        seed = dict(mode=d.POWER_SEED, status='passed', role=d.MOVE_ROLE, iso=d.MOVE_ISO,
                    qemu='qemu', names=self.names, disk=identity, after='a' * 64,
                    transport={'status': 'complete'}, observed={'seed': True})
        d.boot.write_json(self.seed / 'boot-1/result.json', seed)
        cut = dict(mode=d.POWER_CUT, status='interrupted', role=d.MOVE_ROLE, iso=d.MOVE_ISO,
                   qemu='qemu', names=self.names, disk=identity, before=seed['after'], after=self.disk_hash,
                   seed=d.boot.digest(self.seed / 'boot-1/result.json'), transport={'status': 'complete'},
                   observed={'cut': True})
        d.boot.write_json(self.seed / 'boot-2/result.json', cut)
        self.pin = d.boot.digest(self.seed / 'boot-2/result.json')
        self.checkpoint = (str(self.seed), self.pin)
        for target, name, value in ((d, 'POWER_CUT_RECEIPT', self.pin), (d, 'POWER_CUT_DISK', self.disk_hash),
                                    (d.boot, 'FIXTURE_BYTES', 2 << 20),
                                    (importlib.import_module('openzfs_namespace'), 'FIXTURE_BYTES', 2 << 20)):
            self.handles.enter_context(patch.object(target, name, value))
        self.replay = self.handles.enter_context(patch.object(d, 'check', return_value={'seed': True}))
        self.cut_replay = self.handles.enter_context(patch.object(d.serial, 'check_power_cut', return_value={'cut': True}))

    def copy(self, name='recovery', checkpoint=None, qemu='qemu'):
        from contextlib import ExitStack
        session = self.root / name
        session.mkdir(mode=0o700)
        disk = session / self.original.name
        with ExitStack() as handles:
            result = d.power_recovery_copy(handles, checkpoint or self.checkpoint, disk, qemu, self.names)
        return disk, result

    def test_changed_original_retains_failed_recovery_capture(self):
        disk, (_, _, origin) = self.copy()
        stage = disk.parent / 'boot-1'
        stage.mkdir()
        with self.original.open('r+b') as stream:
            stream.seek(4097)
            stream.write(b'Y')
        result = dict(transport={'status': 'complete'}, power_checkpoint=origin)
        with self.assertRaisesRegex(ValueError, 'original changed'):
            d.record_terminal(stage, b'', d.POWER_RECOVER, result, disk, d.boot.identity(disk))
        receipt = d.boot.read_json(stage / 'result.json')
        self.assertEqual(receipt['status'], 'failed')
        self.assertEqual(receipt['transport'], result['transport'])
        self.assertNotIn('after', receipt)

    def test_exact_remount_is_bound_to_the_held_original_only(self):
        old = [12, 45]
        current = [13, 45]
        stamp = 123456789
        command = [f'if=none,id=work,format=raw,cache=writeback,file={self.original}']
        cut = dict(disk=old, command=command)
        stat = dict(st_dev=current[0], st_ino=current[1], st_mtime_ns=stamp,
                    st_ctime_ns=stamp, st_nlink=1, st_uid=d.os.getuid())
        pin = d.hashlib.sha256(b'12:13:45:123456789').hexdigest()
        with patch.object(d, 'POWER_REMOUNT', pin), self.original.open('rb') as held, \
                patch.object(d.boot, 'identity', return_value=current), \
                patch.object(d.os, 'fstat', return_value=SimpleNamespace(**stat)) as observed:
            self.assertEqual(d.power_cut_identity(self.original, held, cut), current)
            for wrong in (dict(disk=[old[0], 1]), dict(disk=[0, old[1]]), dict(command=[])):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    d.power_cut_identity(self.original, held, cut | wrong)
            for key in stat:
                observed.return_value = SimpleNamespace(**(stat | {key: stat[key] + 1}))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    d.power_cut_identity(self.original, held, cut)

    def test_exclusive_copy_replays_seed_and_cut_and_preserves_original(self):
        before = self.original.read_bytes()
        disk, (previous, snapshot, origin) = self.copy()
        self.assertEqual(disk.read_bytes(), before)
        self.assertNotEqual(d.boot.identity(disk), d.boot.identity(self.original))
        self.assertEqual(snapshot['sha256'], self.disk_hash)
        self.assertEqual(origin['sha256'], self.disk_hash)
        self.assertEqual(self.original.read_bytes(), before)
        self.replay.assert_called_once_with(b'seed', d.POWER_SEED, {'status': 'complete'}, names=self.names)
        self.cut_replay.assert_called_once_with(b'cut', {'status': 'complete'})
        self.assertFalse((disk.parent / 'export.json').exists())

    def test_wrong_receipt_tool_or_replay_refuses_before_copy(self):
        for name, checkpoint, qemu in [('receipt', (str(self.seed), 'f' * 64), 'qemu'),
                                        ('qemu', self.checkpoint, 'other')]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.copy(name, checkpoint, qemu)
            self.assertFalse((self.root / name / self.original.name).exists())
        self.replay.return_value = {'wrong': True}
        with self.assertRaises(ValueError): self.copy('replay')
        self.assertFalse((self.root / 'replay' / self.original.name).exists())

    def test_locked_source_changed_disk_and_extra_attempt_refuse(self):
        with (self.seed / '.lock').open('rb') as lock:
            d.fcntl.flock(lock, d.fcntl.LOCK_EX | d.fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError): self.copy('locked')
        (self.seed / 'boot-3').mkdir()
        with self.assertRaises(ValueError): self.copy('attempt')
        (self.seed / 'boot-3').rmdir()
        with self.original.open('r+b') as stream: stream.seek(4097); stream.write(b'Y')
        with self.assertRaises(ValueError): self.copy('changed')
        self.assertFalse((self.root / 'changed' / self.original.name).exists())

    def test_existing_destination_never_overwrites(self):
        from contextlib import ExitStack
        session = self.root / 'existing'
        session.mkdir(mode=0o700)
        disk = session / self.original.name
        disk.write_bytes(b'unique')
        with ExitStack() as handles, self.assertRaises(FileExistsError):
            d.power_recovery_copy(handles, self.checkpoint, disk, 'qemu', self.names)
        self.assertEqual(disk.read_bytes(), b'unique')

    def test_recovery_selection_requires_fixed_checkpoint_and_operands(self):
        args = SimpleNamespace(with_make=False, names=self.names, fixture=None, checkpoint=self.checkpoint)
        self.assertEqual(d.selection(args, d.POWER_RECOVER), d.MOVE_ROLE)
        for attribute, value in [('checkpoint', None), ('fixture', 'fixture'), ('names', ['x', 'y', 'z']),
                                  ('with_make', True), ('with_terminal', True), ('with_cc', True)]:
            with self.subTest(attribute=attribute):
                bad = SimpleNamespace(**(vars(args) | {attribute: value}))
                with self.assertRaises(ValueError): d.selection(bad, d.POWER_RECOVER)
        with self.assertRaises(ValueError): d.selection(args, d.POWER_VERIFY)
        args.checkpoint = None
        self.assertEqual(d.selection(args, d.POWER_VERIFY), d.MOVE_ROLE)

    def test_verification_replays_only_one_completed_distinct_recovery(self):
        from contextlib import ExitStack
        disk, (_, _, origin) = self.copy()
        stage = disk.parent / 'boot-1'
        stage.mkdir()
        (stage / 'uart.bin').write_bytes(b'recovery')
        with disk.open('r+b') as stream: stream.seek(8192); stream.write(b'Z')
        changed = d.boot.digest(disk)
        previous = dict(mode=d.POWER_RECOVER, status='passed', role=d.MOVE_ROLE,
                        iso=d.POWER_RECOVERY_ISO, qemu='qemu', names=self.names,
                        disk=d.boot.identity(disk), before=self.disk_hash, after=changed,
                        power_checkpoint=origin, transport={'status': 'complete'}, observed={'recovered': True})
        d.boot.write_json(stage / 'result.json', previous)
        self.replay.side_effect = [{'seed': True}, {'recovered': True}]
        with ExitStack() as handles:
            snapshot, held = d.power_verify_continuity(handles, disk.parent, disk, 'qemu', self.names)
        self.assertEqual(snapshot['sha256'], changed)
        self.assertEqual(held, origin)
        for update in ({'after': None}, {'after': self.disk_hash}, {'after': 'f' * 64},
                       {'status': 'failed'}, {'mode': d.POWER_CUT}, {'iso': d.MOVE_ISO},
                       {'disk': origin['disk']}):
            with self.subTest(update=update):
                (stage / 'result.json').write_text(json.dumps(previous | update))
                self.replay.side_effect = [{'seed': True}, {'recovered': True}]
                with ExitStack() as handles, self.assertRaises(ValueError):
                    d.power_verify_continuity(handles, disk.parent, disk, 'qemu', self.names)
        (stage / 'result.json').write_text(json.dumps(previous))
        (disk.parent / 'boot-2').mkdir()
        with ExitStack() as handles, self.assertRaises(ValueError):
            d.power_verify_continuity(handles, disk.parent, disk, 'qemu', self.names)

    def test_recovery_image_cannot_enter_ordinary_profile(self):
        with patch.object(d, 'selection', return_value=d.MOVE_ROLE), \
             patch.object(d.boot, 'read_json', return_value={'power_recovery': True, 'iso_sha256': d.MOVE_ISO}), \
             patch.object(importlib.import_module('serial_boot'), 'verify_image', return_value=None):
            for mode in (d.POWER_SEED, d.POWER_CUT, d.POWER_VERIFY, 'manual'):
                with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'restricted'):
                    d.verified_selection(SimpleNamespace(image=self.root), mode)
