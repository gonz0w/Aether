# SPDX-License-Identifier: BSD-2-Clause
"""Offline acceptance examples for the proposed source consumer."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

from origins_recovery import Settlement, recover
from origins_recovery import Space, Volume, reserve, reopen
from origins_recovery import Platform, Witness, reconcile, restore
from origins_recovery import Checkpoint, Disk, Operation, Refused, Selection


BODY = b'12345678'
REF = (sha256(BODY).hexdigest(), len(BODY))


class Recovery(unittest.TestCase):
    def setUp(self):
        self.disk = Disk()
        self.checkpoint = Checkpoint()
        self.selection = Selection(7, b'meta', (REF, REF), 20)

    def open(self):
        return Operation(self.disk, self.checkpoint, self.selection)

    def start(self):
        op = self.open()
        op.metadata(b'meta', (11, 12))
        return op

    def restart(self, op):
        op.stop()
        self.disk = deepcopy(self.disk)
        return self.open()

    def test_exact_fit(self):
        op = self.start()
        op.begin(18)
        op.receive(BODY)
        self.assertEqual(op.finish((12, 13)), 'inspection-only')
        self.assertEqual(self.disk.current.requests, 2)
        self.assertEqual(self.disk.current.payload, 8)
        self.assertEqual(self.checkpoint.state.time, 12)

    def test_limits_before_transfer(self):
        for size, reason in [(5, 'aggregate'), (7, 'role')]:
            with self.subTest(size=size):
                self.setUp()
                body = b'm' * size
                self.selection = replace(self.selection, metadata=body)
                op = self.open()
                with self.assertRaisesRegex(Refused, reason):
                    op.metadata(body, (11, 12))
                    op.begin(18)
                self.assertEqual(self.disk.current.requests, int(size == 5))

    def test_references(self):
        for refs in [(REF, (REF[0], 7)), ((REF[0], 9),),
                     (REF, (sha256(b'a').hexdigest(), 1))]:
            with self.subTest(refs=refs):
                self.setUp()
                self.selection = replace(self.selection, refs=refs)
                with self.assertRaises(Refused):
                    self.start().begin(100)
                self.assertLessEqual(self.disk.current.requests, 1)

    def test_disk_and_retained_failure(self):
        op = self.start()
        with self.assertRaisesRegex(Refused, 'disk'):
            op.begin(17)
        self.assertEqual(self.disk.current.requests, 1)
        op.begin(18)
        with self.assertRaisesRegex(Refused, 'short'):
            op.receive(b'')
        op = self.restart(op)
        op.begin(18)
        with self.assertRaisesRegex(Refused, 'short'):
            op.receive(b'')
        with self.assertRaisesRegex(Refused, 'retry'):
            op.begin(18)

    def test_retained_space_and_successful_retry(self):
        self.selection = replace(self.selection, refs=((sha256(b'four').hexdigest(), 4),))
        op = self.start()
        op.begin(10)
        with self.assertRaisesRegex(Refused, 'short'):
            op.receive(b'fo')
        op = self.restart(op)
        with self.assertRaisesRegex(Refused, 'disk'):
            op.begin(11)
        op.begin(12)
        op.receive(b'four')
        self.assertEqual(op.finish((11, 12)), 'inspection-only')

    def test_request_count(self):
        refs = tuple((sha256(bytes([i])).hexdigest(), 1) for i in range(4))
        self.selection = replace(self.selection, refs=refs)
        op = self.start()
        with self.assertRaisesRegex(Refused, 'request'):
            op.begin(100)
        self.assertEqual(self.disk.current.requests, 1)

    def test_budget_restore_same_version(self):
        op = self.start()
        old = deepcopy(self.disk)
        op.begin(18)
        op.stop()
        with self.assertRaises(Refused):
            Operation(old, self.checkpoint, self.selection)

    def test_short_retry_and_restart(self):
        op = self.start()
        op.begin(18)
        with self.assertRaisesRegex(Refused, 'short'):
            op.receive(b'123')
        op = self.restart(op)
        self.assertEqual(self.disk.current.payload, 3)
        with self.assertRaisesRegex(Refused, 'payload'):
            op.begin(100)
        self.assertEqual(self.disk.current.requests, 2)
        with self.assertRaises(Refused):
            op.finish((12, 13))

    def test_inflight_reservation_survives_restart(self):
        op = self.start()
        op.begin(18)
        op = self.restart(op)
        self.assertEqual(self.disk.current.payload, 8)
        with self.assertRaises(Refused):
            op.begin(100)
        with self.assertRaises(Refused):
            op.receive(BODY)

    def test_wrong_payload_and_excess(self):
        for body in (b'12345679', BODY + b'x'):
            with self.subTest(body=body):
                self.setUp()
                op = self.start()
                op.begin(18)
                with self.assertRaises(Refused):
                    op.receive(body)
                with self.assertRaises(Refused):
                    op.finish((12, 13))
                self.assertEqual(self.checkpoint.state.version, 7)

    def test_writer_and_selection(self):
        op = self.start()
        with self.assertRaisesRegex(Refused, 'writer'):
            self.open()
        op.stop()
        self.selection = replace(self.selection, expiry=21)
        with self.assertRaises(Refused):
            self.open()
        with self.assertRaises(Refused):
            op.begin(18)

    def test_uncertain_publication(self):
        for phase in ('before', 'after'):
            with self.subTest(phase=phase):
                self.setUp()
                op = self.open()
                old = deepcopy(self.checkpoint)
                with self.assertRaises(InterruptedError):
                    op.metadata(b'meta', (11, 12), interrupt=phase)
                for proof in (None, old):
                    with self.assertRaises(Refused):
                        Operation(self.disk, proof, self.selection)
                op = self.open()
                self.assertEqual(self.disk.current, self.checkpoint.state)
                self.assertEqual(self.checkpoint.state.version, 7)
                self.assertEqual(self.disk.current.requests, 1)
                op.begin(18)

    def test_metadata_failure_is_terminal(self):
        op = self.open()
        with self.assertRaises(Refused):
            op.metadata(b'bad', (11, 12))
        self.assertEqual(self.disk.current.requests, 1)
        self.assertEqual(self.disk.current.metadata_bytes, 3)
        self.assertEqual(self.checkpoint.state.version, 6)
        op = self.restart(op)
        with self.assertRaises(Refused):
            op.metadata(b'meta', (11, 12))
        with self.assertRaises(Refused):
            op.begin(18)

    def test_lost_proof_and_changed_generation(self):
        with self.assertRaises(Refused):
            Operation(self.disk, None, self.selection)
        op = self.start()
        self.checkpoint.state = replace(self.checkpoint.state, generation=99)
        with self.assertRaises(Refused):
            op.begin(18)

    def test_two_objects_with_interrupted_first_transfer(self):
        a, b = b'ab', b'cd'
        self.selection = replace(self.selection, refs=tuple(
            (sha256(data).hexdigest(), 2) for data in (a, b)))
        op = self.start()
        op.begin(8)
        op = self.restart(op)
        op.begin(8)
        op.receive(a)
        op = self.restart(op)
        op.begin(10)
        op.receive(b)
        self.assertEqual(op.finish((11, 12)), 'inspection-only')
        self.assertEqual(self.checkpoint.state.requests, 4)
        self.assertEqual(self.checkpoint.state.payload, 6)

    def test_invalid_input_types(self):
        for field, value in [('version', 7.5), ('expiry', float('inf')),
                             ('metadata', bytearray(b'meta')), ('refs', [REF])]:
            with self.subTest(field=field):
                self.setUp()
                self.selection = replace(self.selection, **{field: value})
                with self.assertRaises(Refused):
                    self.start()

    def test_stale_restore(self):
        backup = deepcopy(self.disk)
        self.start().stop()
        with self.assertRaises(Refused):
            Operation(backup, self.checkpoint, self.selection)

    def test_time_and_identity(self):
        for sel, window in [(replace(self.selection, version=5), (11, 12)),
                            (replace(self.selection, version=6), (11, 12)),
                            (self.selection, (9, 12)), (self.selection, (12, 11)),
                            (self.selection, None), (self.selection, (12, 20))]:
            with self.subTest(sel=sel, window=window):
                self.setUp()
                with self.assertRaises(Refused):
                    Operation(self.disk, self.checkpoint, sel).metadata(b'meta', window)

    def test_wrong_pending_does_not_lower_local_history(self):
        op = self.start()
        op.stop()
        current = self.disk.current
        stale = Checkpoint()
        self.disk.pending = (stale.state, replace(stale.state, generation=1))
        stale.state = self.disk.pending[1]
        with self.assertRaises(Refused):
            Operation(self.disk, stale, self.selection)
        self.assertEqual(self.disk.current, current)

    def test_late_time_regression(self):
        op = self.start()
        op.begin(18)
        op.receive(BODY)
        with self.assertRaises(Refused):
            op.finish((10, 11))
        self.assertEqual(self.disk.current.time, 11)

    def test_payload_boundary(self):
        first, last = b'12345678', b'ab'
        self.selection = replace(self.selection, metadata=b'hi', refs=tuple(
            (sha256(data).hexdigest(), len(data)) for data in (first, last)))
        op = self.open()
        op.metadata(b'hi', (10, 12))
        for data in (first, last):
            op.begin(18)
            op.receive(data)
        self.assertEqual(op.finish((12, 13)), 'inspection-only')
        self.assertEqual(self.disk.current.payload, 10)

    def test_late_expiry(self):
        op = self.start()
        op.begin(18)
        op.receive(BODY)
        with self.assertRaises(Refused):
            op.finish((12, 20))
        self.assertEqual(self.checkpoint.state.version, 7)
        self.assertEqual(self.checkpoint.state.time, 11)


class Disconnected(unittest.TestCase):
    def setUp(self):
        # Capture an actual OC-H4 metadata and payload reservation transition.
        disk = Disk()
        op = Operation(disk, Checkpoint(), Selection(7, b'meta', (REF,), 20))
        op.metadata(b'meta', (11, 12))
        prior = disk.current
        op.begin(18)
        op.stop()
        self.intent = prior, disk.current
        self.before, self.after = self.intent
        self.platform = Platform(True, True, (11, 19))

    def step(self, live, published, receipt=None):
        self.assertEqual(published, self.disk.current)
        return reconcile(self.disk, self.intent, live, receipt, self.platform,
                         fenced=True)

    def test_invalid_reservation(self):
        for bad in [replace(self.after, version=6), replace(self.after, payload=0),
                    replace(self.after, requests=0), replace(self.after, time=10)]:
            intent = self.before, bad
            local = Disk(self.before, intent)
            with self.assertRaises(Refused):
                reconcile(local, intent, bad, None, self.platform, fenced=True)
            self.assertEqual(local, Disk(self.before, intent))

    def test_missing_anchor_is_not_replacement(self):
        with self.assertRaises(Refused):
            restore(Witness(self.after), self.after, self.platform, replacement=('a', 'b'))

    def test_disconnected_restart(self):
        old, new = self.intent
        self.disk = Disk(old, self.intent)
        with self.assertRaisesRegex(Refused, 'reservation'):
            reconcile(self.disk, None, old, None, self.platform, fenced=True)
        self.assertEqual(self.step(old, old), 'extend')
        self.assertEqual(self.step(new, old), 'publish')
        self.disk = deepcopy(self.disk)
        self.assertEqual(self.step(new, new), 'pending')
        self.assertEqual(self.step(new, new), 'pending')
        self.assertEqual(self.disk.pending, self.intent)
        self.assertEqual(self.step(new, new, self.intent), 'inspection-only')
        self.assertIsNone(self.disk.pending)
        self.assertEqual(self.disk.current, new)
        self.assertEqual(new.retained, 8)
        with self.assertRaises(Refused):
            self.step(new, new, self.intent)

    def test_conflicting_observations(self):
        old, new = self.intent
        other = replace(new, payload=0)
        for disk, reservation, live, receipt, fenced in [
                (old, self.intent, old, None, False),
                (old, self.intent, None, None, True),
                (old, self.intent, other, None, True),
                (other, self.intent, new, None, True),
                (new, self.intent, old, None, True),
                (old, (old, other), new, None, True),
                (old, (replace(old, requests=0), new), new, None, True),
                (old, self.intent, old, self.intent, True),
                (new, self.intent, new, (old, other), True)]:
            local = Disk(disk, self.intent)
            with self.assertRaises(Refused):
                reconcile(local, reservation, live, receipt, self.platform, fenced=fenced)
            self.assertEqual(local, Disk(disk, self.intent))

    def test_platform_at_every_step(self):
        old, new = self.intent
        for platform in [Platform(False, True, (11, 12)), Platform(True, False, (11, 12)),
                         *(Platform(True, True, t) for t in
                           (None, (10, 12), (13, 12), (11, 20), (11, '19')))]:
            for live, published in [(old, old), (new, old), (new, new)]:
                local = Disk(published, self.intent)
                with self.assertRaises(Refused):
                    reconcile(local, self.intent, live, None, platform, fenced=True)
                self.assertEqual(local, Disk(published, self.intent))
            with self.assertRaises(Refused):
                restore(Witness(new), new, platform, retired=True, replacement=('a', 'b'))

    def test_exact_restore_and_replacement(self):
        proof = Witness(self.after)
        self.assertEqual(restore(proof, self.after, self.platform, live=self.after),
                         'inspection-only')
        for signers in [('a', 'a'), ('publisher', 'b'), (), ('a',)]:
            with self.assertRaises(Refused):
                restore(proof, self.after, self.platform, retired=True, replacement=signers)
        for invalid in [None, self.before, replace(self.after, requests=0)]:
            with self.assertRaises(Refused):
                restore(proof, invalid, self.platform, retired=True, replacement=('a', 'b'))
            with self.assertRaises(Refused):
                restore(proof, self.after, self.platform, live=invalid)
        self.assertEqual(restore(proof, self.after, self.platform, retired=True, replacement=('a', 'c')),
                         'inspection-only')
        self.assertEqual(proof.state, self.after)

    def test_unresolved_and_consumed(self):
        new = self.after
        with self.assertRaises(Refused):
            restore(Witness(self.before, self.intent), self.before, self.platform,
                    retired=True, replacement=('a', 'b'))
        for proof in [None,
                      Witness(new, incident='pending'), Witness(new, incident='unknown')]:
            with self.assertRaises(Refused):
                restore(proof, new, self.platform, retired=True, replacement=('a', 'b'))
        proof = Witness(new)
        with self.assertRaises(InterruptedError):
            restore(proof, new, self.platform, retired=True, replacement=('a', 'b'), interrupt=True)
        self.assertEqual(proof.incident, 'pending')
        with self.assertRaises(Refused):
            restore(proof, new, self.platform, retired=True, replacement=('a', 'b'))
        proof = Witness(new)
        restore(proof, new, self.platform, retired=True, replacement=('a', 'b'))
        self.assertEqual(proof.incident, 'consumed')
        with self.assertRaises(Refused):
            restore(proof, new, self.platform, retired=True, replacement=('b', 'c'))


class Accounting(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'charge'
        self.op = charged_operation()
        self.prior = self.op.state()
        self.split = Space('cache', 'store', 'history', {
            'cache': Volume(12, 2, 2), 'store': Volume(6, 1, 1),
            'history': Volume(6, 2, 1)})

    def test_volume_fit(self):
        self.split.check(4)
        for name, volume in self.split.volumes.items():
            for free in (volume.free - 1, None, True, -1):
                short = replace(self.split, volumes={
                    **self.split.volumes, name: replace(volume, free=free)})
                with self.assertRaisesRegex(Refused, 'space'):
                    reserve(self.op, short, self.path, 'attempt')
                self.assertEqual(self.op.state(), self.prior)
                self.assertIsNone(self.op.inflight)
                self.assertFalse(self.path.exists())
        reserve(self.op, self.split, self.path, 'attempt')
        self.assertEqual(self.op.state().retained, 4)
        self.op.receive(b'data')
        self.assertEqual(self.op.finish((12, 13)), 'inspection-only')

    def test_shared_volume_and_retained(self):
        shared = Space('v', 'v', 'v', {'v': Volume(17, 1, 1)})
        with self.assertRaisesRegex(Refused, 'space'):
            replace(shared, volumes={'v': Volume(16, 1, 1)}).check(4)
        self.op.begin(10)
        with self.assertRaisesRegex(Refused, 'short'):
            self.op.receive(b'x')
        # Net free already excludes the retained byte.
        reserve(self.op, shared, self.path, 'attempt')
        self.assertEqual(self.op.state().retained, 5)

    def test_allocation_failure(self):
        with mock.patch.object(Path, 'open', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                reserve(self.op, self.split, self.path, 'attempt')
        self.assertFalse(self.path.exists())
        self.assertIsNone(self.op.inflight)
        self.assertEqual(self.op.state(), self.prior)

    def test_failed_flush_and_duplicate(self):
        with mock.patch('origins_recovery.os.fsync', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                reserve(self.op, self.split, self.path, 'attempt')
        original = self.path.read_bytes()
        self.assertEqual(self.op.state(), self.prior)
        self.assertIsNone(self.op.inflight)
        with self.assertRaises(FileExistsError):
            reserve(self.op, self.split, self.path, 'attempt')
        self.assertEqual(self.path.read_bytes(), original)

    def test_directory_flush_failure(self):
        with mock.patch('origins_recovery.os.fsync', side_effect=[None, OSError('full')]):
            with self.assertRaises(OSError):
                reserve(self.op, self.split, self.path, 'attempt')
        self.assertTrue(self.path.exists())
        self.assertEqual(self.op.state(), self.prior)
        self.assertIsNone(self.op.inflight)
        with self.assertRaises(Refused):
            reopen(self.path, 'attempt', self.prior)

    def test_restart_space_debt(self):
        reserve(self.op, self.split, self.path, 'attempt')
        current = self.op.state()
        self.op.stop()
        op = reopen(self.path, 'attempt', current)
        retry = self.path.with_name('retry')
        for name in ('cache', 'store', 'history'):
            room = {'cache': Volume(20, 2, 2), 'store': Volume(10, 1, 1),
                    'history': Volume(9, 2, 1)}
            room[name] = replace(room[name], free=room[name].free - 1)
            with self.assertRaisesRegex(Refused, 'space'):
                reserve(op, replace(self.split, volumes=room), retry, 'attempt')
            self.assertFalse(retry.exists())
        with self.assertRaisesRegex(Refused, 'operation'):
            reserve(op, self.split, retry, 'other')
        with self.assertRaisesRegex(Refused, 'volume accounting'):
            op.begin(100)
        self.assertEqual(op.state(), current)

    def test_restart_accounting(self):
        reserve(self.op, self.split, self.path, 'attempt')
        self.op.stop()
        result = subprocess.run([sys.executable, '-B', __file__, '--reopen', str(self.path)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '2 4 4 0\n3 8 8 1\nretry limit\n')

    def interrupted(self):
        reserve(self.op, self.split, self.path, 'attempt')
        state = self.op.state()
        self.op.stop()
        return state

    def test_release_restart(self):
        prior = self.interrupted()
        successor = replace(prior, generation=prior.generation + 1, reserved=())
        proof = Settlement(prior, successor, True, True)
        path = self.path.with_name('settled')
        for phase in ('before', 'after'):
            result = subprocess.run([sys.executable, '-B', __file__, '--settle-' + phase,
                                     str(self.path)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = prior if phase == 'before' else successor
            self.assertEqual(result.stdout, f'2 4 4 0 {expected.reserved}\n')
            if phase == 'before':
                self.assertEqual(recover(self.path, path, proof), successor)
        with self.assertRaises(Refused):
            recover(path, self.path.with_name('duplicate'),
                    Settlement(successor, replace(successor, generation=successor.generation + 1),
                               True, True))
        original = path.read_bytes()
        self.assertEqual(recover(self.path, path, proof), successor)
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(Refused):
            reopen(self.path, 'attempt', successor)
        op = reopen(path, 'attempt', successor)
        with self.assertRaises(Refused):
            op.begin(100)
        reserve(op, self.split, self.path.with_name('retry'), 'attempt')
        self.assertEqual((op.state().payload, op.state().retries), (8, 1))

    def test_release_flush_failure(self):
        prior = self.interrupted()
        successor = replace(prior, generation=prior.generation + 1, reserved=())
        path = self.path.with_name('settled')
        proof = Settlement(prior, successor, True, True)
        with mock.patch('origins_recovery.os.fsync', side_effect=[None, OSError]):
            with self.assertRaises(OSError):
                recover(self.path, path, proof)
        with mock.patch('origins_recovery.os.fsync', side_effect=OSError):
            with self.assertRaises(OSError):
                recover(self.path, path, proof)
        original = path.read_bytes()
        result = subprocess.run([sys.executable, '-B', __file__, '--replay', str(self.path)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '2 4 4 0 ()\n3 8 8 1\nretry limit\n')
        self.assertEqual(path.read_bytes(), original)

    def test_refuse_uncertain_release(self):
        prior = self.interrupted()
        successor = replace(prior, generation=prior.generation + 1, reserved=())
        path = self.path.with_name('settled')
        for proof in [None, Settlement(prior, successor, False, True),
                      Settlement(prior, successor, True, False),
                      Settlement(replace(prior, attempt='other'), successor, True, True),
                      Settlement(prior, replace(successor, requests=1), True, True),
                      Settlement(prior, replace(successor, generation=0), True, True),
                      Settlement(prior, prior, True, True)]:
            with self.assertRaises(Refused):
                recover(self.path, path, proof)
            self.assertFalse(path.exists())
        path.write_bytes(b'partial')
        with self.assertRaises(Refused):
            recover(self.path, path, Settlement(prior, successor, True, True))
        self.assertEqual(path.read_bytes(), b'partial')

    def test_wrong_history(self):
        with self.assertRaises(FileNotFoundError):
            reopen(self.path, 'attempt', self.prior)
        reserve(self.op, self.split, self.path, 'attempt')
        state = self.op.state()
        self.op.stop()
        for name, expected in [('other', state), ('attempt', self.prior),
                               ('attempt', replace(state, retained=0)),
                               ('attempt', replace(state, generation=state.generation - 1)),
                               ('attempt', replace(state, reserved=(('cache', 1),))),
                               ('attempt', replace(state, payload=0))]:
            with self.assertRaises(Refused):
                reopen(self.path, name, expected)
        data = self.path.read_bytes()
        for bad in (b'', data[:-1], data + b'x', b'?' + data[1:]):
            self.path.write_bytes(bad)
            with self.assertRaises(Refused):
                reopen(self.path, 'attempt', state)
            self.assertEqual(self.path.read_bytes(), bad)


def charged_operation():
    disk = Disk()
    ref = (sha256(b'data').hexdigest(), 4)
    op = Operation(disk, Checkpoint(), Selection(7, b'meta', (ref,), 20))
    op.metadata(b'meta', (11, 12))
    return op


def expected_charge():
    # Independently reconstruct the expected charge, never from the backup.
    oracle = charged_operation()
    oracle.begin(10)
    expected = replace(oracle.state(), attempt='attempt',
                       reserved=(('cache', 8), ('history', 3), ('store', 4)))
    oracle.stop()
    return expected


def restart_reader(path, scratch, replay):
    expected = expected_charge()
    if replay:
        successor = replace(expected, generation=expected.generation + 1, reserved=())
        settled = path.with_name('settled')
        if not settled.is_file():
            raise Refused('missing replay fixture')
        expected = recover(path, settled, Settlement(expected, successor, True, True))
        path = settled
    op = reopen(path, 'attempt', expected)
    state = op.state()
    print(state.requests, state.payload, state.retained, state.retries,
          *([state.reserved] if replay else []))
    space = Space('cache', 'store', 'history', {
        'cache': Volume(20, 2, 2), 'store': Volume(10, 1, 1),
        'history': Volume(9, 2, 1)})
    next_path = scratch / 'retry'
    reserve(op, space, next_path, 'attempt')
    state = op.state()
    op.stop()
    op = reopen(next_path, 'attempt', state)
    state = op.state()
    print(state.requests, state.payload, state.retained, state.retries)
    try:
        reserve(op, space, scratch / 'excess', 'attempt')
    except Refused as error:
        print(error)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] in ('--reopen', '--replay'):
        with tempfile.TemporaryDirectory() as scratch:
            restart_reader(Path(sys.argv[2]), Path(scratch), sys.argv[1] == '--replay')
    elif len(sys.argv) == 3 and sys.argv[1] in ('--settle-before', '--settle-after'):
        path = Path(sys.argv[2])
        expected = expected_charge()
        if sys.argv[1] == '--settle-after':
            path = path.with_name('settled')
            expected = replace(expected, generation=expected.generation + 1, reserved=())
        state = reopen(path, 'attempt', expected).state()
        print(state.requests, state.payload, state.retained, state.retries, state.reserved)
    else:
        unittest.main()
