# SPDX-License-Identifier: BSD-2-Clause
"""The Python producer must match the kernel's closed boot wire contract."""
import hashlib
import importlib.util
from pathlib import Path
import struct
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import hash_leaf_payload

SPEC = importlib.util.spec_from_file_location('hash_image', SCRIPTS / 'build-persistent-zsh.py')
IMAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(IMAGE)


class HashImage(unittest.TestCase):
    def test_reference_matches_canonical_fixed_object_descriptor(self):
        script = b's' * 41089
        raw = hash_leaf_payload.pack(script, b'd', b'h')
        self.assertEqual(raw[:32], b'AEPH0001' + struct.pack('<III', 1, 4, 41225) + bytes(12))
        self.assertEqual(raw[32:128], b''.join(
            struct.pack('<III12x', *entry) for entry in (
                (1, 128, 41089), (2, 41217, 1), (3, 41218, 1), (4, 41219, 6))))
        self.assertEqual(raw[128:], script + b'dhabcdef')

    def test_exact_maximum_inputs_fit_derived_mapping_and_mutation_bounds(self):
        raw = hash_leaf_payload.pack(b's' * 41089, b'd' * 98304, b'h' * 98304)
        self.assertEqual(len(raw), 237831)
        self.assertEqual((len(raw) + 4095) // 4096, 59)
        self.assertEqual(hash_leaf_payload.seed_mutations(98304, 98304), 67)
        for sizes in ((0, 1), (98305, 1), (1, 98305)):
            with self.subTest(sizes=sizes), self.assertRaises(ValueError):
                hash_leaf_payload.pack(b's' * 41089, b'd' * sizes[0], b'h' * sizes[1])

    def test_outer_hash_envelope_requires_three_identical_shell_images(self):
        data = hash_leaf_payload.pack(b's' * 41089, b'd', b'h')
        app = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o', 'boot-data.bin': data}
        session = (b'AENMX011' + struct.pack('<IIIIQ', 1, 1, 1, 1, 0)
                   + bytes(range(80)) + b'zzzo')
        expected = (b'AENFS009' + struct.pack('<IIII', 1, len(session), len(data), 0)
                    + bytes(range(32)) + bytes(8) + b'e' + session + data)
        self.assertEqual(IMAGE.pack_envelope('hash-cold', b'e', app,
                         hashlib.sha256(expected).hexdigest()), expected)
        with self.assertRaises(ValueError):
            IMAGE.pack_envelope('hash-cold', b'e', dict(app, **{'helper.elf': b't'}), '')
        with self.assertRaises(ValueError):
            IMAGE.pack_envelope('package-cold', b'e', app, '')


if __name__ == '__main__':
    unittest.main()
