# SPDX-License-Identifier: BSD-2-Clause
"""Pack the two writers and two cold package queries from the same input set."""
import hashlib
import struct
from pathlib import Path

HEADER = 1024
CHUNK = 4096
TOOL_CAP = 272 * 1024
ROLES = ('query-seed-first', 'query-seed-second', 'query-list', 'query-files')
NAMES = ('mawk.elf', '.pkg-mgr-root', 'world', 'bytecount.tsv', 'toybox.elf',
         'state.sh', 'check-root.sh', 'verify-metadata.sh', 'state-schema.awk', 'state-views.awk')
PINS = {
    'bytecount.tsv': '9c0fa56523b0805a3283d89451ffcd686b6afcca75103fa9da3e05e2c9a3b484',
    'state.sh': 'b9b282063b9d662967ab3770eb4a300d7c767a609feb637e49563f91144b8f36',
    'check-root.sh': '2e091950260b2b57558c9b0fcf677d95e7e30bc06b63df59c1b32e2e471dac53',
    'verify-metadata.sh': 'e58ecb22378f751caf98f59bcf2a358da8064f83385e59c6624247e0188351f9',
    'state-schema.awk': '2b80447369f27e91219323c5fa331a1f7de1bac1a5c87cd5173bfbe268af1540',
    'state-views.awk': 'e944052b39f1ed77aa8e10836b03bfdde047723f0eb81d8da339949eb019cf0c',
}


def read_inputs(directory):
    """Bound reads before allocating. Source-build receipts bind the two ELFs."""
    members = []
    for index, name in enumerate(NAMES):
        path = Path(directory) / name
        cap = TOOL_CAP if index in (0, 4) else 16 * CHUNK
        if path.is_symlink() or not path.is_file() or path.stat().st_size > cap:
            raise ValueError(f'invalid package query member {name}')
        with path.open('rb') as stream:
            data = stream.read(cap + 1)
        if len(data) > cap:
            raise ValueError(f'package query member grew: {name}')
        members.append(data)
    return tuple(members)


def pack(role, members):
    phase = ROLES.index(role) + 1
    if len(members) != len(NAMES) or members[1] != b'pkg-mgr-fixture-v1\n' or members[2] != b'':
        raise ValueError('invalid package root marker, world or member count')
    raw = bytearray(HEADER)
    effects = 6 if phase == 1 else 0  # six directories, including the bootstrap root
    for index, (name, data) in enumerate(zip(NAMES, members), start=1):
        digest = hashlib.sha256(data).digest()
        tool = index in (1, 5)
        if tool and (not data.startswith(b'\x7fELF') or len(data) > TOOL_CAP):
            raise ValueError(f'invalid executable {name}')
        if name in PINS and PINS[name] != digest.hex():
            raise ValueError(f'package query source changed: {name}')
        selected = phase == (1 if index <= 4 else 2)
        offset = len(raw) if selected and data else 0
        struct.pack_into('<IIII32s', raw, 64 + (index - 1) * 64,
                         index, 0o700 if tool else 0o600, len(data), offset, digest)
        if selected:
            raw.extend(data)
            effects += 1 + (len(data) + CHUNK - 1) // CHUNK
    if len(raw) > 72 * CHUNK or effects > 80:
        raise ValueError('query writer exceeds its reference or mutation budget')
    struct.pack_into('<8sIIII', raw, 0, b'AEPQ0001', 1, phase, len(NAMES), len(raw))
    return bytes(raw), effects
