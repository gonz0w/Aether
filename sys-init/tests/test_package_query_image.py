# SPDX-License-Identifier: BSD-2-Clause
"""Selected query inputs, role pins and source-only envelope construction."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import package_query_payload as payload

SPEC = importlib.util.spec_from_file_location('query_image', SCRIPTS / 'build-persistent-zsh.py')
IMAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(IMAGE)
ROOT = SCRIPTS.parents[1]


def members():
    files = ROOT / 'pkg-mgr/mk'
    return (b'\x7fELF' + bytes(270260), b'pkg-mgr-fixture-v1\n', b'',
            (ROOT / 'pkg-mgr/fixtures/native-bytecount-state/package.tsv').read_bytes(),
            b'\x7fELF' + bytes(208084),
            *((files / name).read_bytes() for name in payload.NAMES[5:]))


def envelope(role, data):
    nested = struct.pack('<8sIIIIQ', b'AENMX011', 1, 1, 1, 1, 0) + bytes(range(80)) + b'zzzo'
    return struct.pack('<8sIIII32sQ', b'AENFS011', 1, len(nested), len(data), 0, bytes(range(32)), 0) + b'e' + nested + data


class QueryImage(unittest.TestCase):
    def test_two_seed_bounds_and_two_manifest_only_cold_roles(self):
        values = members()
        for role, effects in zip(payload.ROLES, (78, 75, 0, 0)):
            with self.subTest(role=role):
                data, actual_effects = payload.pack(role, values)
                self.assertEqual(effects, actual_effects)
                self.assertLessEqual(len(data), 72 * 4096)
                self.assertEqual(len(data) == 1024, role in ('query-list', 'query-files'))
                expected = envelope(role, data)
                app = dict(zip(('zsh.elf', 'helper.elf', 'owner.bin'), (b'z', b'z', b'o')),
                           **{'boot-data.bin': data})
                self.assertEqual(IMAGE.pack_envelope(role, b'e', app, hashlib.sha256(expected).hexdigest()), expected)
                for changes in ({'helper.elf': b'h'}, {'owner.bin': bytes(124 * 1024 + 1)},
                                {'boot-data.bin': data[:12] + bytes(4) + data[16:]}):
                    with self.assertRaises(ValueError):
                        IMAGE.pack_envelope(role, b'e', dict(app, **changes), '')

    def test_query_source_lock_pin_and_original_scripts_bind_empty_world(self):
        role = 'query-list'
        values = members()
        data, _ = payload.pack(role, values)
        expected = envelope(role, data)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            objects = dict(zip(payload.NAMES, values), **{'zsh.elf': b'z', 'helper.elf': b'z',
                           'owner.bin': b'o', 'filesystem.elf': b'e'})
            for name, raw in objects.items():
                (root / name).write_bytes(raw)
            lock = dict(schema='aether-r1-source-zsh-v1', roles={role: dict(
                envelope=hashlib.sha256(expected).hexdigest(),
                members={name: hashlib.sha256(raw).hexdigest() for name, raw in objects.items()})})
            path = root / 'artifacts.json'
            path.write_text(json.dumps(lock))
            pin = IMAGE.identity(path)
            self.assertEqual(IMAGE.source_envelope(role, root, lock_sha256=pin), (expected, pin))
            for wrong in (None, 'f' * 64):
                with self.assertRaisesRegex(ValueError, 'reviewed pin'):
                    IMAGE.source_envelope(role, root, lock_sha256=wrong)
            (root / 'world').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'world'):
                IMAGE.source_envelope(role, root, lock_sha256=pin)
            (root / 'world').write_bytes(b'')
            (root / 'state.sh').write_bytes(b'exit 0\n')
            lock['roles'][role]['members']['state.sh'] = IMAGE.identity(root / 'state.sh')
            path.write_text(json.dumps(lock))
            with self.assertRaisesRegex(ValueError, 'source changed: state.sh'):
                IMAGE.source_envelope(role, root, lock_sha256=IMAGE.identity(path))


if __name__ == '__main__':
    unittest.main()
