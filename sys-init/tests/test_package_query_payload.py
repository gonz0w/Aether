# SPDX-License-Identifier: BSD-2-Clause
import hashlib
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
import package_query_payload as query


class PackageQueryPayload(unittest.TestCase):
    def setUp(self):
        # Structural tool inputs sized at the measured baseline. Native
        # admission and gate selection require matched real target builds.
        self.members = [b'\x7fELF' + bytes(270264 - 4), b'pkg-mgr-fixture-v1\n', b'',
                        (ROOT / 'pkg-mgr/fixtures/native-bytecount-state/package.tsv').read_bytes(),
                        b'\x7fELF' + bytes(208088 - 4)]
        self.members.extend((ROOT / 'pkg-mgr/mk' / name).read_bytes() for name in query.NAMES[5:])

    def test_both_writers_and_cold_manifests_bind_the_same_ten_inputs(self):
        for phase, (role, effects) in enumerate(zip(query.ROLES, (78, 75, 0, 0)), start=1):
            with self.subTest(role=role):
                raw, total = query.pack(role, self.members)
                self.assertEqual(total, effects)
                self.assertEqual(struct.unpack_from('<8sIIII', raw),
                                 (b'AEPQ0001', 1, phase, 10, len(raw)))
                end = query.HEADER
                for i, member in enumerate(self.members):
                    idx, mode, length, offset, digest = struct.unpack_from('<IIII32s', raw, 64 + i * 64)
                    self.assertEqual((idx, mode, length, digest),
                                     (i + 1, 0o700 if i in (0, 4) else 0o600,
                                      len(member), hashlib.sha256(member).digest()))
                    if phase == (1 if i < 4 else 2) and member:
                        self.assertEqual(offset, end)
                        end += length
                        self.assertEqual(raw[offset:end], member)
                    else:
                        self.assertEqual(offset, 0)
                self.assertEqual(end, len(raw))

    def test_changed_package_source_and_seed_overflow_are_rejected(self):
        self.members[-1] += b'\n'
        with self.assertRaisesRegex(ValueError, 'source changed'):
            query.pack('query-files', self.members)
        self.members[-1] = self.members[-1][:-1]
        self.members[4] = b'\x7fELF' + bytes(query.TOOL_CAP - 4)
        with self.assertRaisesRegex(ValueError, 'budget'):
            query.pack('query-seed-second', self.members)


if __name__ == '__main__':
    unittest.main()
