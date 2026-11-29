# SPDX-License-Identifier: BSD-2-Clause
"""Pack the selected bytecount import seed and direct-command references."""
import hashlib
from pathlib import Path
import re
import struct

HEADER = 2048
CHUNK = 4096
TOOL_CAP = 272 * 1024
OWNER_CODE_CAP = 132 * 1024
OWNER_STACK_BYTES = 16 * 1024
ROLES = ('import-seed-first', 'import-seed-tools', 'import-seed-inputs',
         'import', 'import-list', 'import-files', 'import-verify', 'import-run')
REQUEST_LIMITS = (256, 256, 256, 8192, 512, 512, 2048, 256)
SERIAL_STDOUT_LIMITS = {'import': 512 * 1024, 'import-verify': 128 * 1024}


def serial_stdout_limit(role):
    return SERIAL_STDOUT_LIMITS.get(role, 64 * 1024)


NAMES = (
    'mawk.elf', '.pkg-mgr-root', 'world', 'binary.sh', 'toybox.elf', 'state.sh',
    'check-root.sh', 'verify-metadata.sh', 'state-schema.awk', 'state-views.awk',
    'file-mode.sh', 'artifact.kv', 'package.tsv', 'target.kv', 'modes.tsv',
    'dependencies.tsv', 'bytecount.elf', 'LICENSE', 'input',
)
FIXED_LENGTHS = (None, 19, 0, 18531, None, 9717, 4422, 41089, 3101, 1757, 519,
                 None, None, None, None, 0, None, 1286, 6)
SCRIPT_IDS = (4, 6, 7, 8, 9, 10, 11)
SEED_MEMBERS = ({1, 2, 3}, {5}, {4, *range(6, 20)})
SCRIPT_ROOT = Path(__file__).resolve().parents[2] / 'pkg-mgr/mk'


def cap_for(i):
    return TOOL_CAP if i in (1, 5) else 48 * 1024 if i == 17 else 65536


def read_inputs(directory):
    members = []
    for index, name in enumerate(NAMES, start=1):
        path = Path(directory) / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('import member is not an ordinary file: ' + name)
        with path.open('rb') as stream:
            data = stream.read(cap_for(index) + 1)
        if len(data) > cap_for(index):
            raise ValueError('import member exceeds its intake: ' + name)
        members.append(data)
    return tuple(members)


def pack(role, members, *, pins):
    phase = ROLES.index(role) + 1
    if len(members) != len(NAMES) or len(pins) != 2:
        raise ValueError('wrong import member or independent pin count')
    if (members[1], members[2], members[15], members[18]) != (
        b'pkg-mgr-fixture-v1\n', b'', b'', b'abcdef',
    ):
        raise ValueError('import fixture markers, dependencies or input differ')
    if any(not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin) for pin in pins):
        raise ValueError('expected independently supplied descriptor and target SHA-256 pins')
    digests = tuple(hashlib.sha256(data).digest() for data in members)
    if (digests[11].hex(), digests[13].hex()) != tuple(pins):
        raise ValueError('bundle descriptor or target pin mismatch')
    for index in SCRIPT_IDS:
        if members[index - 1] != (SCRIPT_ROOT / NAMES[index - 1]).read_bytes():
            raise ValueError('selected package script differs: ' + NAMES[index - 1])
    for index in (1, 5, 17):
        if not members[index - 1].startswith(b'\x7fELF'):
            raise ValueError('selected import tool or payload has no ELF header')
    raw = bytearray(HEADER)
    chosen = SEED_MEMBERS[phase - 1] if phase <= 3 else ()
    effects = 8 if phase == 1 else 0
    for index, (data, expected, digest) in enumerate(zip(members, FIXED_LENGTHS, digests), start=1):
        length = len(data)
        if length > cap_for(index) or (not length if expected is None else length != expected):
            raise ValueError('wrong import member length: ' + NAMES[index - 1])
        offset = len(raw) if index in chosen and data else 0
        mode = 0o700 if index in (1, 5) else 0o600
        struct.pack_into('<IIII32s', raw, index * 64, index, mode, length, offset, digest)
        if index in chosen:
            raw.extend(data)
            effects += 1 + (length + CHUNK - 1) // CHUNK
    if effects > 80 or len(raw) > 72 * CHUNK:
        raise ValueError('import writer exceeds the existing reference or mutation limit')
    struct.pack_into('<8sIIII', raw, 0, b'AEPQ0002', 2, phase, len(NAMES), len(raw))
    return bytes(raw), effects


def describe(data):
    """Return the common identity and expected response from a packed reference."""
    phase = struct.unpack_from('<I', data, 12)[0]
    members = [struct.unpack_from('<IIII32s', data, i * 64) for i in range(1, len(NAMES) + 1)]
    common = bytearray(data[:HEADER])
    struct.pack_into('<I', common, 12, 0)
    struct.pack_into('<I', common, 20, 0)
    for i in range(1, len(NAMES) + 1):
        struct.pack_into('<I', common, i * 64 + 12, 0)
    effects = 8 if phase == 1 else 0
    if phase <= len(SEED_MEMBERS):
        effects += sum(1 + (members[i - 1][2] + CHUNK - 1) // CHUNK
                       for i in SEED_MEMBERS[phase - 1])
    output = {
        4: 'native-imported\tbytecount\t' + members[11][4].hex() + '\n',
        5: 'bytecount\t0.1\tdependency\n',
        6: ''.join(f'{path}\t{members[i][4].hex()}\t{members[i][2]}\t{mode}\n'
                   for i, path, mode in ((16, 'usr/local/bin/bytecount', '0755'),
                                         (17, 'usr/local/share/licenses/bytecount/LICENSE', '0644'))),
        7: 'verified\tstaged-regular-files\n',
    }.get(phase, '')
    return dict(phase=phase, seed_mutations=effects, request_limit=REQUEST_LIMITS[phase - 1],
                stdout_limit_bytes=serial_stdout_limit(ROLES[phase - 1]),
                reference_sha256=hashlib.sha256(data).hexdigest(), input_set_sha256=hashlib.sha256(common).hexdigest(),
                bytecount_bytes=members[16][2], expected_stdout_hex=output.encode('ascii').hex())
