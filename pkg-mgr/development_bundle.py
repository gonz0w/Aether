# SPDX-License-Identifier: BSD-2-Clause
"""Compose pinned local package records for the development image.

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


def _validate(binary, tools_sha256, limit):
    if not isinstance(tools_sha256, str) or not re.fullmatch('[0-9a-f]{64}', tools_sha256):
        raise ValueError('expected a reviewed tool receipt SHA-256')
    if (not isinstance(binary, bytes) or not 64 <= len(binary) <= limit
            or binary[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HHI', binary, 16) != (2, 62, 1)):
        raise ValueError('expected bounded ELF64 x86-64 executable bytes')


def pack(binary: bytes, tools_sha256: str) -> bytes:
    """Keep the original bytecount record and envelope byte-for-byte."""
    _validate(binary, tools_sha256, MAX_BYTES)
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
    template = (ROOT / 'fixtures/native-bytecount-state/package.tsv').read_text()
    evidence = [line.split('\t', 2)[1:] for line in template.splitlines()
                if line.startswith('evidence\t')]
    if len(evidence) != 19 or dict(evidence).get('source_hash') != SOURCE_SHA256:
        raise ValueError('native bytecount record template changed')
    members = _members('bytecount', '0.1', binary, license_bytes, evidence, tools_sha256)
    raw = HEADER.pack(b'AEDEV001', *(len(member) for member in members)) + b''.join(members)
    if len(raw) > MAX_BYTES:
        raise ValueError('development bundle exceeds its 48 KiB intake')
    return raw


WC_SOURCE = '827e4cdfd69f5da973e00e2a59b30b3c9857fb7fae74c362fd0b4f96be7929b0'
WC_LICENSE = '948039f91e7e23916019047a035c69214447323c5fc272aefc0fd21e505bf41d'


def pack_pair(bytecount, wc, tools_sha256, fit):
    """Frame the two closed applications. Only the development Owner uses this."""
    first = pack(bytecount, tools_sha256)
    if wc == bytecount:
        raise ValueError('development applications must be distinct')
    members = wc_fit_members(wc, tools_sha256, fit)
    second = HEADER.pack(b'AEDEVWC1', *map(len, members)) + b''.join(members)
    if len(second) > 100 * 1024:
        raise ValueError('wc bundle exceeds its 100 KiB intake')
    return first + second


def wc_fit_members(binary, tools_sha256, fit):
    """Cross-check the local build result. This does not authenticate a receipt."""
    source = fit.get('source', {})
    candidates = fit.get('candidates', {})
    wc = candidates.get('wc', {})
    stripped = wc.get('stripped', {})
    recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
    if (fit.get('provider_profile') != 'development-wc'
            or fit.get('tools_sha256') != tools_sha256
            or fit.get('builder_sha256') != _digest(recipe.read_bytes())
            or source.get('sha256') != WC_SOURCE or source.get('patches') != []
            or set(candidates) != {'wc'} or wc.get('effective_table') != 'APPLET(wc)'
            or wc.get('undefined_symbols') != [] or wc.get('syscall_instruction_sites') != 0
            or stripped.get('bytes') != len(binary) or stripped.get('sha256') != _digest(binary)):
        raise ValueError('wc does not match its standalone development build')
    return _wc_members(binary, tools_sha256, (ROOT / 'recipes/wc/LICENSE').read_bytes())


def _wc_members(binary, tools_sha256, notice):
    """Measure the standalone target with its own development evidence."""
    _validate(binary, tools_sha256, 1572864)  # Application parser file ceiling.
    if _digest(notice) != WC_LICENSE:
        raise ValueError('wc license differs from the Toybox source')
    recipe = 'userland/experiments/package-hash-fit/build.py'
    evidence = dict(record_type='build', repo_origin='https://github.com/gonz0w/Aether',
                    namespace='base', package_name='wc', version='0.8.14',
                    recipe_path=recipe, recipe_revision=_digest((ROOT.parent / recipe).read_bytes()),
                    source_hash_alg='sha256', source_hash=WC_SOURCE, manifest_hash='pending',
                    materials_ref='userland/experiments/toybox-reference/source.lock.json',
                    material_path='toybox-0.8.14.tar.gz', sbom_ref='unavailable',
                    builder_label='development-wc', phase_label='package',
                    command_label='development-wc', provenance_confidence='advisory',
                    verification_result='warn', result_label='reproducible-build-success-not-proven')
    return _members('wc', '0.8.14', binary, notice, evidence.items(), tools_sha256)


def _members(name, version, binary, license_bytes, evidence, tools_sha256):
    files = ((binary, f'usr/local/bin/{name}', '0755'),
             (license_bytes, f'usr/local/share/licenses/{name}/LICENSE', '0644'))
    manifest = ''.join(f'{_digest(raw)}\t{len(raw)}\t{path}\n'
                       for raw, path, _ in files).encode('ascii')
    evidence = [(key, 'sha256:' + _digest(manifest) if key == 'manifest_hash' else value)
                for key, value in evidence]
    build = ''.join(f'{key}={value}\n' for key, value in evidence).encode('ascii')
    record = (f'format\tpkg-state-v2\npackage\t{name}\t{version}\nbuild-record\t{_digest(build)}\n'
              + ''.join(f'evidence\t{key}\t{value}\n' for key, value in evidence)
              + ''.join(f'file\t{_digest(raw)}\t{len(raw)}\t{path}\t{mode}\n'
                        for raw, path, mode in files)).encode('ascii')
    target = (f'format=aether-native-target-v1\ntarget=x86_64-aether\n'
              f'runtime=aether-native-v1\nsource_sha256={dict(evidence)["source_hash"]}\n'
              f'tools_sha256={tools_sha256}\nmodes=recorded-0000-0777\n').encode('ascii')
    modes = ''.join(f'{mode}\t{path}\n' for _, path, mode in files).encode('ascii')
    descriptor = (f'format=local-native-directory-v1\nrecord_sha256={_digest(record)}\n'
                  f'target_sha256={_digest(target)}\nmodes_sha256={_digest(modes)}\n'
                  f'dependencies_sha256={_digest(b"")}\n'
                  f'authenticity=not-proven\nservice_activation=unsupported\n').encode('ascii')
    return binary, license_bytes, descriptor, record, target, modes
