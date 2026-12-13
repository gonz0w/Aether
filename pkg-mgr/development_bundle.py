# SPDX-License-Identifier: BSD-2-Clause
"""Compose the one reviewed bytecount bundle for the development image.

The envelope carries existing native-directory metadata. Its complete digest is
admitted separately by the image owner. These bytes confer no service authority.
"""
import hashlib
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parent
HEADER = struct.Struct('<8s6I32x')
MAX_BYTES = 49152
SOURCE_SHA256 = '257dc3ebecc91aa28d2f6819d27507591331e9256e436c9bcbb1a0f2c740a57e'
LICENSE_SHA256 = '904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(binary: bytes, tools_sha256: str) -> bytes:
    """Return a bounded envelope binding the payload, license and metadata."""
    if not isinstance(tools_sha256, str) or not re.fullmatch('[0-9a-f]{64}', tools_sha256):
        raise ValueError('expected a reviewed tool receipt SHA-256')
    if (not isinstance(binary, bytes) or not 64 <= len(binary) <= MAX_BYTES
            or binary[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HHI', binary, 16) != (2, 62, 1)):
        raise ValueError('expected bounded ELF64 x86-64 executable bytes')
    recipe = ROOT / 'recipes/bytecount'
    source = (recipe / 'bytecount.c').read_bytes()
    source_record = (recipe / 'source.kv').read_bytes()
    if (len(source) != 2288 or _digest(source) != SOURCE_SHA256
            or source_record.count(b'source_hash=' + SOURCE_SHA256.encode() + b'\n') != 1
            or source_record.count(b'source_size=2288\n') != 1):
        raise ValueError('bytecount differs from the reviewed source record')
    license_bytes = (recipe / 'LICENSE').read_bytes()
    if len(license_bytes) != 1286 or _digest(license_bytes) != LICENSE_SHA256:
        raise ValueError('bytecount license differs from the reviewed recipe')
    files = ((binary, 'usr/local/bin/bytecount', '0755'),
             (license_bytes, 'usr/local/share/licenses/bytecount/LICENSE', '0644'))
    manifest = ''.join(f'{_digest(raw)}\t{len(raw)}\t{path}\n'
                       for raw, path, _ in files).encode('ascii')
    template = (ROOT / 'fixtures/native-bytecount-state/package.tsv').read_text()
    evidence = [line.split('\t', 2)[1:] for line in template.splitlines()
                if line.startswith('evidence\t')]
    evidence = [(key, 'sha256:' + _digest(manifest) if key == 'manifest_hash' else value)
                for key, value in evidence]
    if len(evidence) != 19 or dict(evidence).get('source_hash') != SOURCE_SHA256:
        raise ValueError('native bytecount record template changed')
    build = ''.join(f'{key}={value}\n' for key, value in evidence).encode('ascii')
    record = (f'format\tpkg-state-v2\npackage\tbytecount\t0.1\nbuild-record\t{_digest(build)}\n'
              + ''.join(f'evidence\t{key}\t{value}\n' for key, value in evidence)
              + ''.join(f'file\t{_digest(raw)}\t{len(raw)}\t{path}\t{mode}\n'
                        for raw, path, mode in files)).encode('ascii')
    target = (f'format=aether-native-target-v1\ntarget=x86_64-aether\n'
              f'runtime=aether-native-v1\nsource_sha256={SOURCE_SHA256}\n'
              f'tools_sha256={tools_sha256}\nmodes=recorded-0000-0777\n').encode('ascii')
    modes = ''.join(f'{mode}\t{path}\n' for _, path, mode in files).encode('ascii')
    descriptor = (f'format=local-native-directory-v1\nrecord_sha256={_digest(record)}\n'
                  f'target_sha256={_digest(target)}\nmodes_sha256={_digest(modes)}\n'
                  f'dependencies_sha256={_digest(b"")}\n'
                  f'authenticity=not-proven\nservice_activation=unsupported\n').encode('ascii')
    members = (binary, license_bytes, descriptor, record, target, modes)
    raw = HEADER.pack(b'AEDEV001', *(len(member) for member in members)) + b''.join(members)
    if len(raw) > MAX_BYTES:
        raise ValueError('development bundle exceeds its 48 KiB intake')
    return raw
