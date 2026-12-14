# SPDX-License-Identifier: BSD-2-Clause
"""Seal the fixed development root files for an explicitly selected build."""
import hashlib
import json
import zlib

import offline_base

CHUNK = 128 * 1024
LIMIT = 8 * 1024 * 1024
FILES = ('filesystem.elf', 'owner.bin', 'zsh.elf', 'boot-data.bin')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def installation(build, pin):
    # Reopen against the same reviewed lock. No paths come from package data.
    report = offline_base.inspect_base(build, pin, LIMIT, ())
    files = offline_base.inputs(build.absolute(), pin)
    inventory = []
    for name in FILES:
        content = files[name]
        inventory.append(dict(name=name, type='regular', uid=0, gid=0,
                              mode='0600' if name == 'boot-data.bin' else '0700',
                              bytes=len(content), sha256=digest(content)))
    record = dict(schema='aether-installed-base-v1', target=report['target'],
                  profile=report['profile'], manifest_sha256=pin, owner_abi=32,
                  runtime='static', root='rpool/ROOT/default', directory='aether-base',
                  packages=report['packages'], dependencies=report['dependencies'],
                  extras=[], files=inventory, authenticity=report['authenticity'],
                  freshness=report['freshness'])
    raw = (json.dumps(record, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')
    if len(raw) > 4096 or report['required_bytes'] + len(raw) > LIMIT:
        raise ValueError('Installation exceeds the private payload budget')
    identity = dict(manifest_sha256=pin, record_sha256=digest(raw),
                    payload_bytes=report['required_bytes'] + len(raw))
    return identity, [files[name] for name in FILES] + [raw]


def seal(build, pin, work):
    """Generate a read-only blob plus fixed C offsets and expected file hashes."""
    identity, items = installation(build, pin)
    packed = bytearray()
    offsets, rows = [], []
    for raw in items:
        first = len(offsets)
        for start in range(0, len(raw), CHUNK):
            offsets.append(len(packed))
            packed.extend(zlib.compress(raw[start:start + CHUNK], 9))
        checksum = ','.join(str(byte) for byte in hashlib.sha256(raw).digest())
        rows.append(f'    {{{len(raw)}, {first}, {{{checksum}}}}},')
    offsets.append(len(packed))
    table = ('static const struct base_file base_files[5] = {\n' + '\n'.join(rows) +
             '\n};\nstatic const unsigned base_offsets[] = {' +
             ','.join(map(str, offsets)) + '};\n' +
             f'extern const unsigned char base_blob[{len(packed)}];\n')
    (work / 'base-index.inc').write_text(table, encoding='ascii')
    (work / 'base.z').write_bytes(packed)
    (work / 'installed.json').write_bytes(items[-1])
    return identity
