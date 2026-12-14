# SPDX-License-Identifier: BSD-2-Clause
"""Inspect a stopped x86_64 Aether development build without installing it."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import re
import struct
import sys

import development_bundle as bundle

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sys-init/scripts'))
image = importlib.import_module('build-persistent-zsh')
owner = importlib.import_module('build-r1-zsh-owner')

SCHEMA = 'aether-offline-base-v1'
REQUIRED = {'openzfs': 'filesystem.elf', 'local-bundle': 'boot-data.bin',
            'sys-init': 'owner.bin', 'zsh': 'zsh.elf'}
OPTIONAL = ('bytecount', 'wc', 'toybox-dev')
LIMITS = {'filesystem.elf': 8388608, 'owner.bin': image.PROFILES['development']['owner_limit'],
          'zsh.elf': 1572864, 'helper.elf': 1572864, 'boot-data.bin': 344 * 1024}


class Blocked(Exception):
    """Only fixed diagnostic text and known role names reach the terminal."""


def unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('duplicate field')
    return row


def read(root, name, limit, reason):
    try:
        return image.read_member(root, name, limit)
    except (OSError, ValueError, RuntimeError):
        raise Blocked(f'{reason} Missing, unsafe or oversized {name}') from None


def executable(data, name):
    # The reviewed build runs the kernel loader checks. Check the target here
    # too, including the absence of a dynamic runtime outside this closure.
    if (len(data) < 64 or data[:8] != b'\x7fELF\x02\x01\x01\x00'
            or struct.unpack_from('<HHI', data, 16) != (2, 62, 1)
            or struct.unpack_from('<HH', data, 52) != (64, 56)):
        raise Blocked(f'PKG-TARGET Expected an x86_64 executable for {name}')
    entry, offset = struct.unpack_from('<QQ', data, 24)
    count = struct.unpack_from('<H', data, 56)[0]
    if not 1 <= count <= 16 or offset < 64 or offset + count * 56 > len(data):
        raise Blocked(f'PKG-TARGET Invalid program headers for {name}')
    found = False
    ceiling = 0x40000000 if name == 'openzfs' else 0x400000
    for i in range(count):
        kind, flags, at, addr, _, size, memory, _ = struct.unpack_from(
            '<II6Q', data, offset + i * 56)
        if kind in (2, 3) or at + size > len(data) or size > memory:
            raise Blocked(f'PKG-TARGET Invalid or dynamic executable for {name}')
        if kind == 1:
            if (flags not in (4, 5, 6) or addr < 0x200000 or not memory
                    or addr + memory > ceiling or at % 4096 != addr % 4096):
                raise Blocked(f'PKG-TARGET Incompatible load segment for {name}')
            if flags == 5 and addr <= entry < addr + size:
                found = True
    if not found:
        raise Blocked(f'PKG-TARGET Missing executable entry for {name}')


def inputs(root, pin):
    if not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin):
        raise Blocked('PKG-PIN Expected a lowercase SHA-256 digest')
    directory = root / 'inputs'
    raw = read(directory, 'artifacts.json', 65536, 'PKG-LOCK')
    if image.digest(raw) != pin:
        raise Blocked('PKG-PIN The reviewed development manifest does not match')
    try:
        lock = json.loads(raw, object_pairs_hook=unique)
        role = lock['roles']['development']
        if (set(lock) != {'schema', 'roles'} or lock['schema'] != 'aether-r1-source-zsh-v1'
                or set(lock['roles']) != {'development'} or set(role) != {'members', 'envelope'}
                or set(role['members']) != set(LIMITS)
                or not re.fullmatch('[a-f0-9]{64}', role['envelope'])):
            raise ValueError
        files = {}
        for name, limit in LIMITS.items():
            files[name] = read(directory, name, limit, 'PKG-MEMBER')
            if image.digest(files[name]) != role['members'][name]:
                raise Blocked(f'PKG-MEMBER Digest mismatch for {name}')
        image.pack_envelope('development', files['filesystem.elf'], files, role['envelope'])
    except (ValueError, TypeError, KeyError, RecursionError):
        raise Blocked('PKG-LOCK Invalid development manifest or envelope') from None
    if files['filesystem.elf'] == files['zsh.elf']:
        raise Blocked('PKG-TARGET Expected distinct filesystem and shell roles')
    executable(files['filesystem.elf'], 'openzfs')
    executable(files['zsh.elf'], 'zsh')
    term = read(root, 'assets/vt100', owner.INPUTS['terminfo'][0], 'PKG-OWNER')
    if ((len(term), image.digest(term)) != owner.INPUTS['terminfo']
            or term not in files['owner.bin']
            or hashlib.sha256(files['boot-data.bin']).digest() not in files['owner.bin']):
        raise Blocked('PKG-OWNER Missing terminal data or bundle binding')
    return files


def optional_sizes(root, raw):
    """Rebuild every record using the producer, including unselected tools."""
    sizes, binaries = {}, []
    cursor = 0
    try:
        for name in OPTIONAL:
            _, n, *rest = bundle.HEADER.unpack_from(raw, cursor)
            start = cursor + bundle.HEADER.size
            cursor = start + n + sum(rest)
            if cursor > len(raw):
                raise ValueError
            binary = raw[start:start + n]
            executable(binary, name)
            binaries.append(binary)
            # The package records give cut and grep separate ordinary files.
            sizes[name] = cursor - start + (n if name == 'toybox-dev' else 0)
        wc, pair = (json.loads(read(root, path, 256 * 1024, 'PKG-BUNDLE'),
                               object_pairs_hook=unique)
                    for path in ('wc-fit/receipt.json', 'pair-fit/receipt.json'))
        if (wc['status'] != 'linked; development bundle and guest checks required'
                or wc['sdk_receipt_sha256'] != pair['sdk_receipt_sha256']
                or wc['sdk_stage_sha256'] != pair['sdk_stage_sha256']
                or bundle.pack_development(binaries[0], binaries[1], wc['tools_sha256'],
                                           wc, binaries[2], pair) != raw):
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, struct.error):
        raise Blocked('PKG-BUNDLE Invalid package records or build inputs') from None
    return sizes


def inspect_base(root, pin, budget, extras):
    if type(budget) is not int or not 0 < budget < 2**63:
        raise Blocked('PKG-SPACE Expected a positive 63-bit payload budget')
    if len(extras) != len(set(extras)) or not set(extras).issubset(OPTIONAL):
        raise Blocked('PKG-SELECTION Unknown or repeated optional package')
    root = root.absolute()
    files = inputs(root, pin)
    optional = optional_sizes(root, files['boot-data.bin'])
    selected = [name for name in OPTIONAL if name in extras]
    extra_bytes = sum(optional[name] for name in selected)
    members = {key: dict(file=name, bytes=len(files[name]), sha256=image.digest(files[name]))
               for key, name in REQUIRED.items()}
    required = sum(row['bytes'] for row in members.values()) + extra_bytes
    if required > budget:
        raise Blocked(f'PKG-SPACE Need {required} payload bytes, budget is {budget}')
    dependencies = {'openzfs': [], 'local-bundle': [], 'sys-init': ['openzfs', 'local-bundle'],
                    'zsh': ['sys-init']}
    for name in selected:
        dependencies[name] = ['local-bundle', 'sys-init']
    return dict(schema=SCHEMA, profile='development', target='x86_64-aether',
                manifest_sha256=pin, members=members, optional_bytes=optional,
                packages=list(REQUIRED) + selected, dependencies=dependencies, extras=selected,
                extra_bytes=extra_bytes, required_bytes=required, payload_budget=budget,
                authenticity='not-proven', freshness='unknown', install_authorized=False)


def main():
    parser = image.Usage(description=__doc__, allow_abbrev=False,
                         epilog='Requires an independent lock pin. Success grants no install authority.')
    parser.add_argument('--version', action='version', version=SCHEMA)
    parser.add_argument('build', type=Path, help='build-development.py output directory')
    parser.add_argument('--lock-sha256', required=True, action='append', help='reviewed artifacts.json digest')
    parser.add_argument('--payload-budget', required=True, action='append', type=int,
                        help='available bytes after filesystem and recovery reserves')
    parser.add_argument('--extra', action='append', default=[], help='optional bytecount, wc or toybox-dev')
    args = parser.parse_args()
    if len(args.lock_sha256) != 1 or len(args.payload_budget) != 1:
        parser.error('provide one lock pin and one payload budget')
    try:
        report = inspect_base(args.build, args.lock_sha256[0], args.payload_budget[0], args.extra)
    except Blocked as error:
        print('[BLOCKED]', error, file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
