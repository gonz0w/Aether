# SPDX-License-Identifier: BSD-2-Clause
"""Check the offline import envelope and shared input identity."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from test_package_query_image import IMAGE
import package_import_payload as payload


def members():
    inputs = [b'x' * (n if n is not None else 32) for n in payload.FIXED_LENGTHS]
    for i in (1, 5, 17):
        inputs[i - 1] = b'\x7fELF' + bytes(28)
    inputs[1] = b'pkg-mgr-fixture-v1\n'
    inputs[18] = b'abcdef'
    for i in payload.SCRIPT_IDS:
        inputs[i - 1] = (payload.SCRIPT_ROOT / payload.NAMES[i - 1]).read_bytes()
    return tuple(inputs)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def envelope(reference, owner=b'o', engine=b'e'):
    nested = struct.pack('<8sIIIIQ', b'AENMX012', 1, 1, 1, len(owner), 0) + bytes(range(160)) + b'zzz' + owner
    return (struct.pack('<8sIIII32sQ', b'AENFS012', len(engine), len(nested), len(reference), 0,
                        bytes(range(32)), 0) + engine + nested + reference)


class ImportImage(unittest.TestCase):
    def test_owner_code_increase_only_applies_to_import(self):
        inputs = members()
        reference, _ = payload.pack('import', inputs, pins=(digest(inputs[11]), digest(inputs[13])))
        owner = b'o' * (132 * 1024)
        expected = envelope(reference, owner)
        app = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': owner, 'boot-data.bin': reference}
        self.assertEqual(IMAGE.pack_envelope('import', b'e', app, digest(expected)), expected)
        for role, blob in (('import', owner + b'o'), ('query-list', owner)):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, 'payload sizes'):
                IMAGE.pack_envelope(role, b'e', dict(app, **{'owner.bin': blob}), digest(expected))

    def test_all_roles_share_input_identity_but_enforce_phase(self):
        inputs = members()
        pins = (digest(inputs[11]), digest(inputs[13]))
        identities = set()
        for phase, role in enumerate(payload.ROLES, start=1):
            with self.subTest(role=role):
                reference, effects = payload.pack(role, inputs, pins=pins)
                expected = envelope(reference)
                meta = payload.describe(reference)
                self.assertEqual(meta['phase'], phase)
                self.assertEqual(meta['seed_mutations'], effects)
                self.assertEqual(meta['request_limit'], (256, 256, 256, 8192, 512, 512, 2048, 256)[phase - 1])
                self.assertEqual(meta['stdout_limit_bytes'], {4: 512, 7: 128}.get(phase, 64) * 1024)
                self.assertEqual(len(reference) == payload.HEADER, phase >= 4)
                identities.add(meta['input_set_sha256'])
                app = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o',
                       'boot-data.bin': reference}
                self.assertEqual(IMAGE.pack_envelope(role, b'e', app, digest(expected)), expected)
                wrong_role = payload.ROLES[phase % len(payload.ROLES)]
                with self.assertRaisesRegex(ValueError, 'reference shape'):
                    IMAGE.pack_envelope(wrong_role, b'e', app, digest(expected))
        self.assertEqual(len(identities), 1)

    def test_source_envelope_requires_lock_and_independent_pins(self):
        role = 'import'
        inputs = members()
        pins = (digest(inputs[11]), digest(inputs[13]))
        expected = envelope(payload.pack(role, inputs, pins=pins)[0])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            files = dict(zip(payload.NAMES, inputs), **{'zsh.elf': b'z', 'helper.elf': b'z',
                         'owner.bin': b'o', 'filesystem.elf': b'e'})
            for name, data in files.items():
                (root / name).write_bytes(data)
            lock = dict(schema='aether-r1-source-zsh-v1', roles={role: dict(
                envelope=digest(expected), members={name: digest(raw) for name, raw in files.items()})})
            lock_file = root / 'artifacts.json'
            lock_file.write_text(json.dumps(lock))
            pin = digest(lock_file.read_bytes())
            self.assertEqual(IMAGE.source_envelope(role, root, lock_sha256=pin, import_pins=pins),
                             (expected, pin))
            with self.assertRaisesRegex(ValueError, 'reviewed pin'):
                IMAGE.source_envelope(role, root, import_pins=pins)
            with self.assertRaisesRegex(ValueError, 'pin mismatch'):
                IMAGE.source_envelope(role, root, lock_sha256=pin, import_pins=(pins[0], '0' * 64))


if __name__ == '__main__':
    unittest.main()
