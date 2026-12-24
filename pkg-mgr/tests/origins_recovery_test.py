# SPDX-License-Identifier: BSD-2-Clause
"""Offline acceptance examples for the proposed source consumer."""
import unittest
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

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


if __name__ == '__main__':
    unittest.main()
