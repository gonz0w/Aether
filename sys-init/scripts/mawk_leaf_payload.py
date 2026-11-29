# SPDX-License-Identifier: BSD-2-Clause
"""Build the fixed read-only reference for the two package-state commands."""
import hashlib
import struct

HEADER_BYTES = 192
TOOL_BYTES_MAX = 272 * 1024
MAX_REFERENCE_PAGES = 72
MAX_OWNER_PAGES = 192
PAYLOAD_BYTES_MAX = 292282
INPUT_NAMES = ('check.sh', 'mawk.elf', 'state-schema.awk', 'state-views.awk',
               'package.tsv', 'database')
# Sources and captured output of the native bytecount record producer.
FIXED_DIGESTS = {
    'check.sh': '8f0b0279ef21fe1b128771a5136baa69aab41f556d22417b70abab8486b2299e',
    'state-schema.awk': '2b80447369f27e91219323c5fa331a1f7de1bac1a5c87cd5173bfbe268af1540',
    'state-views.awk': 'e944052b39f1ed77aa8e10836b03bfdde047723f0eb81d8da339949eb019cf0c',
    'package.tsv': '9c0fa56523b0805a3283d89451ffcd686b6afcca75103fa9da3e05e2c9a3b484',
    'database': '8eec2fc880a71e921c745e1870763c3075815446c8ffff888ecd57915dccbbcd',
}


def seed_mutations(tool_bytes):
    if type(tool_bytes) is not int or not 0 < tool_bytes <= TOOL_BYTES_MAX:
        raise ValueError('mawk exceeds the package-tool intake')
    # /pkg, six file creates, one write to each small file, then the ELF chunks.
    return 12 + (tool_bytes + 4095) // 4096


def pack(driver, awk, schema, view, record, database):
    members = (driver, awk, schema, view, record, database)
    seed_mutations(len(awk))
    for name, data in zip(INPUT_NAMES, members):
        if name in FIXED_DIGESTS and hashlib.sha256(data).hexdigest() != FIXED_DIGESTS[name]:
            raise ValueError(f'package-state input differs from its pin: {name}')
    total = HEADER_BYTES + sum(map(len, members))
    if total > PAYLOAD_BYTES_MAX:
        raise ValueError('package-state reference exceeds its mapping')
    header = bytearray(HEADER_BYTES)
    struct.pack_into('<8sIII', header, 0, b'AEPA0001', 1, len(members), total)
    start = len(header)
    for index, member in enumerate(members):
        struct.pack_into('<III', header, 32 + index * 24, index + 1, start, len(member))
        start += len(member)
    return bytes(header) + b''.join(members)
