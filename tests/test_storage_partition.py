# SPDX-License-Identifier: BSD-2-Clause
"""Creation-plan bindings and locked handoff over synthetic media."""
from contextlib import ExitStack
import fcntl
import os
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import native_installer as installer
import storage_gpt as gpt
import storage_inventory as inventory
import storage_partition as partition
import storage_roots as roots


class SyntheticDisk:
    """A seekable GPT image generated on reads, without creating a disk file."""
    def __init__(self, plan):
        self.offset = 0
        self.sectors = {lba: plan[168 + i * 512:168 + (i + 1) * 512]
                        for i, lba in enumerate(gpt.WRITE_LBAS)}
        self.changes = {}

    def seek(self, offset):
        self.offset = offset

    def read(self, count):
        count = min(count, max(0, gpt.DISK_BYTES - self.offset))
        data = bytearray(count)
        for lba, sector in self.sectors.items():
            start = lba * 512 - self.offset
            left, right = max(0, start), min(count, start + 512)
            if left < right:
                data[left:right] = sector[left - start:right - start]
        for at, value in self.changes.items():
            if self.offset <= at < self.offset + count:
                data[at - self.offset] = value
        self.offset += count
        return bytes(data)


def sample_inputs():
    records = [[11, 4096, 1, 1, '1' * 64],
                   [22, inventory.FIXTURE_BYTES, 2, 2, inventory.FIXTURE_IMAGE_SHA256],
                   [33, gpt.DISK_BYTES, 3, 3, '0' * 64]]
    guids = b''.join(uuid.UUID(value).bytes_le for value in (
        'f1f5ab44-8b54-407a-8583-d84a6d40aa54',
        '68aff192-017a-45fc-b2af-d4270126dba1',
        '6f66fc7d-4e9a-4380-a74b-74da897f3636'))
    return records, guids


class Partition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.guids = sample_inputs()
        plan = partition.make_plan(cls.records, 42, cls.guids)
        cls.records[2][4] = gpt.verify_disk(SyntheticDisk(plan), plan)['target_sha256']
        cls.plan = partition.make_plan(cls.records, 42, cls.guids)
        cls.pin = hashlib.sha256(cls.plan).hexdigest()

    def records_copy(self):
        return [row[:] for row in self.records]

    def test_plan_binds_generation_guids_geometry_and_exact_payload(self):
        partition.verify_plan(self.plan, self.records, self.pin)
        self.assertEqual(len(self.plan), 2728)
        self.assertEqual(self.plan[:8], b'AEZFS001')
        self.assertEqual(self.plan[112:120], bytes([6, 8, 2, 0, 0, 0, 0, 0]))
        self.assertEqual(self.plan[120:168], self.guids)
        for at in (0, 8, 16, 88, 112, 120, 168, 700, 2727):
            changed = bytearray(self.plan)
            changed[at] ^= 1
            with self.assertRaises(ValueError):
                partition.verify_plan(bytes(changed), self.records, self.pin)
        changed = bytearray(self.plan)
        changed[170] ^= 1
        with self.assertRaises(ValueError):
            partition.verify_plan(bytes(changed), self.records, hashlib.sha256(changed).hexdigest())
        with self.assertRaises(ValueError):
            partition.verify_plan(self.plan[:-1], self.records, self.pin)
        with self.assertRaises(ValueError):
            partition.verify_plan(self.plan, self.records, 'invalid')

    def test_invalid_alias_stale_and_protected_bindings(self):
        for row, field, value in ((0, 0, 0), (2, 0, 22), (2, 1, gpt.DISK_BYTES - 512),
                                  (1, 4, 'a' * 64), (0, 1, 4097), (2, 0, True),
                                  (1, 2, -1), (2, 3, 2**64), (0, 4, 'z' * 64)):
            records = self.records_copy()
            records[row][field] = value
            with self.assertRaises(ValueError):
                partition.make_plan(records, 42, self.guids)
        for generation in (0, -1, 2**64, True):
            with self.assertRaises(ValueError):
                partition.make_plan(self.records, generation, self.guids)
        records = self.records_copy()
        records[2][0] += 1
        with self.assertRaises(ValueError):
            partition.verify_plan(self.plan, records, self.pin)
        with self.assertRaises(ValueError):
            partition.validate_records(self.records, 'a' * 64)
        with self.assertRaises(ValueError):
            partition.make_plan(self.records, 42, bytes(48))

    def test_inspection_requires_distinct_generation_and_canonical_creation(self):
        snapshot = partition.inspection_snapshot(self.records, 41)
        for invalid in (partition.inspection_snapshot(self.records, 42), self.plan[8:120],
                        inventory.describe(self.records, (1, 2), 41)[0]):
            with self.assertRaises(ValueError):
                partition.inspection_review(self.records, invalid, self.plan)
        for offset in (0, 16, 72, 88, 112, 120, 168, 2727):
            bad = bytearray(self.plan)
            bad[offset] ^= 42
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                partition.inspection_review(self.records, snapshot, bytes(bad))
        cold = partition.make_plan(self.records, 42, self.guids, readonly=True)
        with self.assertRaises(ValueError):
            partition.inspection_review(self.records, snapshot, cold)

    def test_inspection_only_sends_readonly_descriptors_and_public_observations(self):
        snapshot = partition.inspection_snapshot(self.records, 41)
        review = partition.inspection_review(self.records, snapshot, self.plan)
        pin = hashlib.sha256(review).hexdigest()

        def boot(iso_sha, live, *, out, iso, media, fds, inspection):
            self.assertEqual(inspection, (snapshot, self.guids))
            self.assertEqual(len(fds), 3)
            for fd in fds:
                self.assertEqual(fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDONLY)
            self.assertEqual(sum('readonly=on' in arg for arg in media), 3)
            self.assertEqual([arg.split(',')[0] for arg in media if arg.startswith('name=')],
                             ['name=opt/org.aether/storage', 'name=opt/org.aether/gpt',
                              'name=opt/org.aether/gpt-observation'])
            self.assertEqual((out / 'observation.bin').read_bytes(), self.plan)
            self.assertEqual((out / 'snapshot.bin').read_bytes(), snapshot)
            self.assertEqual((out / 'guids.bin').read_bytes(), self.guids)
            steps = list(installer.gpt_commands(None, False, inspection))
            self.assertEqual([s[0] for s in steps], [b'i', b'Z', b'2'])
            self.assertIn('EFI excluded read-only', steps[1][2])
            self.assertIn('generation 0000000000000029 state valid', steps[0][2])
            self.assertIn(self.guids[32:].hex(), steps[0][2])

        for case in ('pass', 'changed', 'stale', 'corrupt'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'image').mkdir()
                for name in ('image/aether.iso', 'namespace-pool.img', 'blank.raw'):
                    (root / name).touch()
                (root / 'snapshot.bin').write_bytes(snapshot)
                (root / 'creation.bin').write_bytes(self.plan)
                (root / 'review.json').write_bytes(review)
                after = self.records_copy()
                if case == 'changed':
                    after[2][4] = 'a' * 64
                with (patch.object(inventory, 'observe', side_effect=[self.records, after]),
                      patch.object(gpt, 'verify_disk', return_value={'target_sha256': self.records[2][4]}) as verify,
                      patch.object(installer, 'boot', side_effect=boot) as start):
                    if case == 'corrupt':
                        verify.side_effect = ValueError('bad GPT')
                    args = (start, self.records[0][4], '0' * 64 if case == 'stale' else pin, root)
                    if case == 'pass':
                        partition.launch_inspection(*args)
                        with self.assertRaises(FileExistsError):
                            partition.launch_inspection(*args)
                    else:
                        with self.assertRaises(ValueError):
                            partition.launch_inspection(*args)
                    self.assertEqual(start.call_count, int(case in ('pass', 'changed')))
                    self.assertEqual((root / 'inspection/passed').exists(), case == 'pass')

    def test_rejections_bind_specific_observations_and_serial_outcomes(self):
        snapshot = partition.inspection_snapshot(self.records, 41)
        expected = {'match': 'valid', 'blank': 'blank', 'primary': 'partial', 'backup': 'partial',
                    'missing': 'valid', 'stale': 'valid', 'backing': 'valid', 'guid': 'valid',
                    'roles': 'valid', 'cold': 'valid', 'extent': 'valid'}
        self.assertCountEqual(partition.CASES, expected)
        for case, state in expected.items():
            with self.subTest(case=case):
                observation = partition.observation(case, snapshot, self.plan)
                if case == 'missing':
                    self.assertIsNone(observation)
                elif case in ('match', 'blank', 'primary', 'backup'):
                    self.assertEqual(observation, self.plan)
                else:
                    self.assertEqual(len(observation), 2728)
                    self.assertNotEqual(observation, self.plan)
                steps = list(installer.gpt_commands(None, False, (snapshot, self.guids), case))
                self.assertEqual([s[0] for s in steps], [b'p' if case == 'blank' else b'i', b'Z', b'2'])
                self.assertIn('state ' + state, steps[0][2])
                self.assertNotIn('preview writes', steps[0][2])
                if case == 'match':
                    self.assertIn('Z match ZFS #2', steps[1][2])
                else:
                    self.assertEqual(steps[1][2], 'AEGPT1 Z rejected\r\nChoice> ')
        with self.assertRaises(ValueError):
            partition.observation('other', snapshot, self.plan)

    def test_rejection_set_stops_on_failure_and_cannot_resume(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(partition, '_launch') as launch:
            root = Path(tmp)
            pins = {case: self.pin for case in partition.CASES}
            manifest = json.dumps(pins).encode()
            (root / 'cases.json').write_bytes(manifest)
            pin = hashlib.sha256(manifest).hexdigest()
            with self.assertRaises(ValueError):
                partition.launch_rejections(None, self.records[0][4], '0' * 64, root)
            launch.assert_not_called()
            launch.side_effect = [None, RuntimeError('unexpected output')]
            with self.assertRaises(RuntimeError):
                partition.launch_rejections(None, self.records[0][4], pin, root)
            self.assertEqual([call.args[-1] for call in launch.call_args_list], ['match', 'missing'])
            self.assertFalse((root / 'passed').exists())
            with self.assertRaises(FileExistsError):
                partition.launch_rejections(None, self.records[0][4], pin, root)
            self.assertEqual(launch.call_count, 2)

    def test_damaged_media_fixtures_are_exact_and_do_not_pass_normal_inspection(self):
        for case, changed in [('primary', [1536]), ('backup', [512]), ('blank', None)]:
            data = partition.fixture_metadata(case, self.guids)
            if changed is None:
                self.assertEqual(data, bytes(2560))
            else:
                self.assertEqual([i for i, b in enumerate(data) if b != self.plan[168 + i]], changed)
            disk = SyntheticDisk(self.plan[:168] + data)
            with self.assertRaises(ValueError):
                partition.target_digest(disk, self.plan, None)
            partition.target_digest(disk, self.plan, case)
            disk.changes[4096] = 1
            with self.assertRaises(ValueError):
                partition.target_digest(disk, self.plan, case)

    def test_blank_gpt_serial_sequences_remain_separate(self):
        plan = gpt.make_plan(self.records, 42, self.guids)
        for preview, keys in ((True, b'ip2'), (False, b'ipai2')):
            steps = installer.gpt_commands(plan, preview)
            self.assertEqual(b''.join(key for key, _, _ in steps), keys)

    def context(self, root, *, after=None, before=None):
        stack = ExitStack()
        self.addCleanup(stack.close)
        disk = SyntheticDisk(self.plan)
        events = []
        def opened(owner, media_root):
            self.assertEqual(media_root, root)
            owner.callback(events.append, 'closed')
            return [None, None, disk]
        stack.enter_context(patch.object(inventory, 'open_media', side_effect=opened))
        stack.enter_context(patch.object(partition.claim, 'lock_target',
                                        side_effect=lambda target: events.append('locked')))
        stack.enter_context(patch.object(inventory, 'observe',
                                        side_effect=[before or self.records, after or self.records]))
        def media(owner, files, snapshot, order):
            self.assertEqual(order, (1, 2))
            self.assertEqual(snapshot.read_bytes(), self.plan[8:120])
            return ['-fw_cfg', f'name=opt/org.aether/storage,file={snapshot}'], (101, 102, 103, 104)
        stack.enter_context(patch.object(inventory, 'media_args', side_effect=media))
        return disk, events, partition.handoff(root, root / 'run', self.records,
                                              self.plan, self.records[0][4], self.pin)

    def test_one_handoff_keeps_lock_and_verifies_partition_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk, events, context = self.context(root)
            with context as bound:
                self.assertEqual(events, ['locked'])
                self.assertEqual(bound.fds, (101, 102, 103, 104))
                self.assertEqual(bound.args[-2], '-fw_cfg')
                self.assertIn('name=opt/org.aether/roots,file=', bound.args[-1])
                self.assertNotIn('claim', ' '.join(bound.args))
                self.assertEqual((root / 'run/roots.bin').read_bytes(), self.plan)
                disk.changes[partition.FIRST * 512] = 5
                disk.changes[(partition.FIRST + partition.COUNT) * 512 - 1] = 7
                bound.confirm_stopped()
            self.assertEqual(events, ['locked', 'closed'])
            receipt = json.loads((root / 'run/reconcile.json').read_text())
            self.assertEqual(receipt['state'], 'protected media unchanged; launch stopped')
            with self.assertRaises(FileExistsError):
                with partition.handoff(root, root / 'run', self.records,
                                       self.plan, self.records[0][4], self.pin):
                    self.fail('Reused a consumed handoff')

    def test_uncertain_stop_and_outside_writes_require_reconciliation(self):
        for changed in (None, partition.FIRST * 512 - 1,
                        (partition.FIRST + partition.COUNT) * 512):
            with self.subTest(offset=changed), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                disk, _, context = self.context(root)
                with self.assertRaises((ValueError, RuntimeError)):
                    with context as bound:
                        if changed is not None:
                            disk.changes[changed] = 1
                            bound.confirm_stopped()
                receipt = json.loads((root / 'run/reconcile.json').read_text())
                self.assertEqual(receipt['state'], 'reconciliation required')
                self.assertIn('error', receipt)

    def test_replaced_before_handoff_or_changed_protected_medium(self):
        records = self.records_copy()
        records[2][0] += 1
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, events, context = self.context(root, before=records)
            with self.assertRaises(ValueError):
                with context:
                    self.fail('Replacement was admitted')
            self.assertEqual(events, ['locked', 'closed'])
            self.assertFalse((root / 'run/roots.bin').exists())
        for row in (0, 1, 2):
            records = self.records_copy()
            records[row][0] += 1
            with self.subTest(row=row), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _, _, context = self.context(root, after=records)
                with self.assertRaises(ValueError):
                    with context as bound:
                        bound.confirm_stopped()

    def test_nonblank_partition_is_rejected_before_approval_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk, _, context = self.context(root)
            disk.changes[partition.FIRST * 512] = 1
            with self.assertRaises(ValueError):
                with context:
                    self.fail('Nonblank creation target admitted')
            self.assertFalse((root / 'run/roots.bin').exists())

    def test_handoff_requires_reviewed_iso_pin_and_fixed_run_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                with partition.handoff(root, root / 'elsewhere', self.records,
                                       self.plan, self.records[0][4], self.pin):
                    self.fail('Alternate run directory admitted')
            self.assertFalse((root / 'elsewhere').exists())
            with self.assertRaises(ValueError):
                with partition.handoff(root, root / 'run', self.records,
                                       self.plan, None, self.pin):
                    self.fail('Missing ISO pin admitted')
            self.assertTrue((root / 'run').is_dir())


class ColdPartition(unittest.TestCase):
    def setUp(self):
        self.records, self.guids = sample_inputs()
        self.plan = partition.make_plan(self.records, 43, self.guids, readonly=True)
        self.pin = hashlib.sha256(self.plan).hexdigest()
        self.disk = SyntheticDisk(self.plan)
        self.disk.changes[partition.FIRST * 512] = 65
        protected = partition.protected_digest(self.disk)
        self.creation = {'role': 'root-create', 'success': True, 'pool_guid': 101, 'leaf_guid': 202,
                         'gpt_guids': self.guids.hex(), 'after': self.records}
        self.stopped = {'state': 'protected media unchanged; launch stopped', 'stopped': True,
                        'after': self.records, 'protected_sha256': protected}

    def context(self, root, *, after=None):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(partition, 'cold_media', return_value=(
            [None, None, self.disk], ['-drive', 'readonly=on'], (101, 102, 103))))
        stack.enter_context(patch.object(inventory, 'observe', side_effect=[self.records, after or self.records]))
        return partition.cold_handoff(root, self.records, self.plan, self.records[0][4], self.pin,
                                      self.creation, self.stopped)

    def test_read_only_plan_is_distinct_and_cannot_replay_creation(self):
        partition.verify_plan(self.plan, self.records, self.pin, readonly=True)
        self.assertEqual(self.plan[:8], b'AEZFR001')
        with self.assertRaises(ValueError):
            partition.verify_plan(self.plan, self.records, self.pin)
        original = partition.make_plan(self.records, 43, self.guids)
        with self.assertRaises(ValueError):
            partition.verify_plan(original, self.records, hashlib.sha256(original).hexdigest(), readonly=True)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.context(root) as bound:
                self.assertEqual(bound.fds, (101, 102, 103))
                self.assertEqual((root / 'cold-run/roots.bin').read_bytes(), self.plan)
                bound.confirm_stopped()
            result = json.loads((root / 'cold-run/reconcile.json').read_text())
            self.assertEqual(result['state'], 'all media unchanged; launch stopped')
            with self.assertRaises(FileExistsError):
                with self.context(root):
                    self.fail('Cold handoff reused')

    def test_only_successful_matching_export_can_authorize_cold_import(self):
        partition.verify_export(self.creation, self.stopped, self.records, self.guids)
        for field, value in (('role', 'root-read'), ('success', False), ('pool_guid', 0),
                              ('leaf_guid', True), ('leaf_guid', 101), ('gpt_guids', 'a' * 96),
                              ('after', [])):
            changed = {**self.creation, field: value}
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                partition.verify_export(changed, self.stopped, self.records, self.guids)
        for field, value in (('state', 'reconciliation required'), ('stopped', False),
                              ('protected_sha256', 'missing')):
            with self.subTest(field=field), self.assertRaises(ValueError):
                partition.verify_export(self.creation, {**self.stopped, field: value}, self.records, self.guids)
        replaced = [row[:] for row in self.records]
        replaced[2][0] += 1
        with self.assertRaises(ValueError):
            partition.verify_export(self.creation, self.stopped, replaced, self.guids)

    def test_cold_refuses_changed_gpt_protected_bytes_or_unconfirmed_stop(self):
        for at in (0, 33 * 512, partition.FIRST * 512 - 1):
            with self.subTest(at=at), tempfile.TemporaryDirectory() as temp:
                self.disk.changes[at] = 1
                with self.assertRaises(ValueError):
                    with self.context(Path(temp)):
                        self.fail('Changed protected bytes admitted')
                del self.disk.changes[at]
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(RuntimeError):
                with self.context(Path(temp)):
                    pass
            result = json.loads((Path(temp) / 'cold-run/reconcile.json').read_text())
            self.assertEqual(result['state'], 'reconciliation required')

    def test_any_cold_media_write_is_detected_even_inside_the_partition(self):
        after = [row[:] for row in self.records]
        after[2][4] = 'f' * 64
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                with self.context(Path(temp), after=after) as bound:
                    bound.confirm_stopped()

    def test_trace_requires_guid_and_complete_ordered_cleanup(self):
        tags = b'BTIC' + (101).to_bytes(8, 'little') + (202).to_bytes(8, 'little') + b'R'
        observations = [f'NATIVE observation slot=0 generation=1 offset={i * 8} byte={value}'
                        for i, value in enumerate(tags)]
        terminal = 'NATIVE terminal slot=0 generation=1 kind=1 detail=0'
        cleanup = [f'NATIVE CLEANUP v=1 slot=0 generation=1 phase={phase} '
                   f'selected={0 if phase == 1 else 2} pages=8192 reclaimed={1 if phase == 7 else 0}'
                   for phase in range(1, 8)]
        lines = observations + [terminal, *cleanup, 'NATIVE supervisor result=100 reclaimed=1',
                                'AETHER NATIVE BLOCK PASS']
        serial = '\n'.join(lines)
        self.assertEqual(roots.trace(serial, False)['pool_guid'], 101)
        cold = serial.replace('offset=24 byte=67', 'offset=24 byte=86')
        self.assertEqual(roots.trace(cold, True, 101, 202)['leaf_guid'], 202)
        with self.assertRaises(ValueError):
            roots.trace(cold, True, 101, 203)
        for at in (3, 4, 20, 21, 23, 28, 29):
            changed = lines[:at] + lines[at + 1:]
            with self.subTest(removed=at), self.assertRaises(ValueError):
                roots.trace('\n'.join(changed), False)
        with self.assertRaises(ValueError):
            roots.trace(serial + '\n' + terminal, False)

    def test_runner_always_reaps_before_confirming_descriptor_release(self):
        class Child:
            returncode = None
            terminated = False
            waited = False
            def poll(self):
                return self.returncode
            def terminate(self):
                self.terminated = True
            def wait(self, timeout):
                self.assert_timeout = timeout
                self.waited = True
                self.returncode = -15
                return self.returncode
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'firmware').mkdir()
                (root / 'firmware/vars.fd').write_bytes(b'control')
                child = Child()
                bound = partition.Handoff(['-drive', 'readonly=on'], (101, 102, 103))
                commands = []
                def run(command, **options):
                    commands.append((command, options))
                    return child
                def observe(process, serial, timeout, **options):
                    self.assertIs(process, child)
                    self.assertEqual(timeout, 60)
                    serial.write_text('captured serial')
                    if failure:
                        raise TimeoutError('synthetic guest deadline')
                with patch.object(roots, 'DEPS', root), patch.object(roots, 'verify'), \
                        patch.object(roots.shutil, 'which', return_value='/qemu'), \
                        patch.object(roots.subprocess, 'check_output', return_value='QEMU emulator version ' + roots.LOCK['qemu']), \
                        patch.object(roots, 'digest', return_value='a' * 64), \
                        patch.object(roots.subprocess, 'Popen', side_effect=run), \
                        patch.object(roots, 'wait_for_boot', side_effect=observe):
                    if failure:
                        with self.assertRaises(TimeoutError):
                            roots.boot(root, bound)
                    else:
                        self.assertEqual(roots.boot(root, bound), 'captured serial')
                self.assertTrue(child.waited and child.terminated and bound.stopped)
                command, options = commands[0]
                self.assertEqual(command[command.index('-nic') + 1], 'none')
                self.assertEqual(command[command.index('-m') + 1], '256M')
                self.assertTrue(any('virtio-rng-pci' in item and 'addr=0x4' in item for item in command))
                self.assertEqual(options['pass_fds'], (101, 102, 103))
                self.assertTrue(options['start_new_session'])
                self.assertTrue(json.loads((root / 'stop.json').read_text())['stopped'])
