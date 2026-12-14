# SPDX-License-Identifier: BSD-2-Clause
"""Creation-plan bindings and locked handoff over synthetic media."""
from contextlib import ExitStack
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
import storage_gpt as gpt
import storage_inventory as inventory
import storage_partition as partition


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
