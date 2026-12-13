# SPDX-License-Identifier: BSD-2-Clause
"""Focused host envelope/metadata controls for the development image."""
import hashlib
import importlib.util
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('development_bundle', ROOT / 'development_bundle.py')
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)


def executable():
    raw = bytearray(64)
    raw[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HHI', raw, 16, 2, 62, 1)
    return bytes(raw)


class DevelopmentBundleTests(unittest.TestCase):
    def test_binds_existing_metadata_formats(self):
        raw = bundle.pack(executable(), 'a' * 64)
        header = bundle.HEADER.unpack(raw[:64])
        self.assertEqual(header[0], b'AEDEV001')
        self.assertEqual(raw[32:64], bytes(32))
        self.assertEqual(64 + sum(header[1:]), len(raw))
        at = 64
        members = []
        for length in header[1:]:
            members.append(raw[at:at + length])
            at += length
        binary, license_bytes, descriptor, record, target, modes = members
        self.assertEqual(binary, executable())
        self.assertEqual(hashlib.sha256(license_bytes).hexdigest(), bundle.LICENSE_SHA256)
        fields = dict(line.split('=', 1) for line in descriptor.decode().splitlines())
        for name, member in [('record', record), ('target', target), ('modes', modes), ('dependencies', b'')]:
            self.assertEqual(fields[name + '_sha256'], hashlib.sha256(member).hexdigest())
        self.assertEqual(fields['service_activation'], 'unsupported')
        self.assertIn(b'tools_sha256=' + b'a' * 64 + b'\n', target)
        rows = [line.split(b'\t') for line in record.splitlines()]
        manifest = b''.join(b'\t'.join(row[1:4]) + b'\n' for row in rows if row[0] == b'file')
        build = b''.join(row[1] + b'=' + row[2] + b'\n' for row in rows if row[0] == b'evidence')
        self.assertEqual(rows[2][1], hashlib.sha256(build).hexdigest().encode())
        self.assertIn([b'evidence', b'manifest_hash', b'sha256:' + hashlib.sha256(manifest).hexdigest().encode()], rows)
        with tempfile.TemporaryDirectory(prefix='aether-development-bundle-') as temporary:
            path = Path(temporary) / 'package.tsv'
            path.write_bytes(record)
            subprocess.run(['/usr/bin/awk', '-v', 'mode=record', '-v', 'expected=bytecount',
                            '-f', str(ROOT / 'mk/state-schema.awk'), str(path)], check=True)

    def test_rejects_wrong_identity_and_size(self):
        for tools in ['', 'A' * 64, 'a' * 63, 'x' * 64, None]:
            with self.assertRaises(ValueError):
                bundle.pack(executable(), tools)
        for binary in [b'', bytes(64), executable()[:63], executable() + bytes(49152)]:
            with self.assertRaises(ValueError):
                bundle.pack(binary, 'a' * 64)
        changed = bytearray(executable())
        struct.pack_into('<H', changed, 18, 183)
        with self.assertRaises(ValueError):
            bundle.pack(bytes(changed), 'a' * 64)
        with self.assertRaises(ValueError):
            bundle.pack(executable() + bytes(46000), 'a' * 64)


if __name__ == '__main__':
    unittest.main()
