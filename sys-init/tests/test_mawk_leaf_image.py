# SPDX-License-Identifier: BSD-2-Clause
"""The closed mawk image uses the exact package-state reference and role pins."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import mawk_leaf_payload as payload

SPEC = importlib.util.spec_from_file_location('mawk_image', SCRIPTS / 'build-persistent-zsh.py')
IMAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(IMAGE)
ROOT = SCRIPTS.parents[1]


def members(tool=b'a'):
    fixture = ROOT / 'pkg-mgr/fixtures/native-bytecount-state'
    return {'check.sh': (fixture / 'check.sh').read_bytes(), 'mawk.elf': tool,
            'state-schema.awk': (ROOT / 'pkg-mgr/mk/state-schema.awk').read_bytes(),
            'state-views.awk': (ROOT / 'pkg-mgr/mk/state-views.awk').read_bytes(),
            'package.tsv': (fixture / 'package.tsv').read_bytes(),
            'database': (fixture / 'database.tsv').read_bytes()}


def reference(data):
    return payload.pack(*(data[name] for name in payload.INPUT_NAMES))


def outer(data):
    session = (struct.pack('<8sIIIIQ', b'AENMX011', 1, 1, 1, 1, 0)
               + bytes(range(80)) + b'zzzo')
    return (struct.pack('<8sIIII32sQ', b'AENFS010', 1, len(session), len(data), 0,
                        bytes(range(32)), 0) + b'e' + session + data)


class MawkImage(unittest.TestCase):
    def test_six_ordered_objects_match_actual_descriptor_and_fixed_bytes(self):
        data = members()
        raw = reference(data)
        self.assertEqual(raw[:32], struct.pack('<8sIII12x', b'AEPA0001', 1, 6, len(raw)))
        start = 192
        for index, name in enumerate(payload.INPUT_NAMES):
            self.assertEqual(raw[32 + index * 24:56 + index * 24],
                             struct.pack('<III12x', index + 1, start, len(data[name])))
            self.assertEqual(raw[start:start + len(data[name])], data[name])
            start += len(data[name])
        self.assertEqual(raw[176:192], bytes(16))
        self.assertEqual(start, len(raw))

    def test_actual_approved_intake_and_mapping_bounds(self):
        raw = reference(members(bytes(payload.TOOL_BYTES_MAX)))
        self.assertEqual(len(raw), 285277)
        self.assertLessEqual(len(raw), payload.PAYLOAD_BYTES_MAX)
        self.assertEqual((len(raw) + 4095) // 4096, 70)
        self.assertLessEqual((len(raw) + 4095) // 4096, payload.MAX_REFERENCE_PAGES)
        self.assertEqual(payload.seed_mutations(payload.TOOL_BYTES_MAX), 80)
        for size in (0, payload.TOOL_BYTES_MAX + 1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                reference(members(bytes(size)))

    def test_envelope_is_pinned_and_all_three_shells_identical(self):
        raw = reference(members())
        app = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o', 'boot-data.bin': raw}
        expected = outer(raw)
        self.assertEqual(IMAGE.pack_envelope('mawk-cold', b'e', app,
                         hashlib.sha256(expected).hexdigest()), expected)
        for change in ({'helper.elf': b'h'}, {'boot-data.bin': b'BADBYTES' + raw[8:]},
                       {'owner.bin': bytes(124 * 1024 + 1)}):
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                IMAGE.pack_envelope('mawk-cold', b'e', dict(app, **change), '')

    def test_source_lock_is_exact_and_canonical_inputs_cannot_be_replaced(self):
        data = dict(members(), **{'zsh.elf': b'z', 'helper.elf': b'z',
                                 'owner.bin': b'o', 'filesystem.elf': b'e'})
        expected = hashlib.sha256(outer(reference(data))).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            inputs = root / 'inputs'
            inputs.mkdir()
            lock = root / 'lock.json'
            for name, raw in data.items():
                (inputs / name).write_bytes(raw)

            def write_lock(values):
                lock.write_text(json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={
                    'mawk-seed': dict(envelope=expected, members={name: hashlib.sha256(raw).hexdigest()
                                                                for name, raw in values.items()})})))

            write_lock(data)
            with patch.object(IMAGE, 'SOURCE_ARTIFACT_LOCK', lock):
                self.assertEqual(IMAGE.source_envelope('mawk-seed', inputs)[0], outer(reference(data)))
                (inputs / 'mawk.elf').write_bytes(b'b')
                with self.assertRaisesRegex(ValueError, 'source-built.*mawk.elf'):
                    IMAGE.source_envelope('mawk-seed', inputs)
                (inputs / 'mawk.elf').write_bytes(data['mawk.elf'])
                (inputs / 'check.sh').write_bytes(b'exit 0\n')
                write_lock(dict(data, **{'check.sh': b'exit 0\n'}))
                with self.assertRaisesRegex(ValueError, 'selected package fixture: check.sh'):
                    IMAGE.source_envelope('mawk-seed', inputs)
                write_lock({name: raw for name, raw in data.items() if name != 'database'})
                with self.assertRaisesRegex(ValueError, 'incomplete'):
                    IMAGE.source_envelope('mawk-seed', inputs)


if __name__ == '__main__':
    unittest.main()
