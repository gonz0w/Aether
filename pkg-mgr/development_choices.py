#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Prepare the four reviewed development Make disks and a separate ISO input."""
import argparse
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
from types import SimpleNamespace

import origins_make_install as install
from origins_make import command, read, sha, STATE, TOOLS
from origins_make_build import bundle, require

NAMES = ('vanilla', 'lean', 'docs', 'corrected')
DISK_BYTES = 688 * 512
HEADER = struct.Struct('<8s7I28x')
ELF = 'da00bb12fbf6fb631095282845065239dc7fd7bd56b7245c64540ef7fcc272d9'


def pins(path, expected):
    """Only independently approved, ordered disk and installed digest pairs."""
    raw = read(path, 256)
    return validate_pins(raw, expected)


def validate_pins(raw, expected):
    values = [raw[i:i+32] for i in range(0, len(raw), 32)]
    require(len(raw) == 256 and sha(raw) == expected and len(set(values)) == 8
            and bytes(32) not in values, 'invalid Make selection pins')
    return raw


def pack(name, args):
    data, record, plan = install.review(args)
    preview = install.choices.document(args.preview, args.preview_sha256, install.choices.source.MAX_BYTES)
    decisions = preview['decisions']
    docs_from = {'lean': 'profile', 'docs': 'explicit'}.get(name, 'default')
    patch_from = 'explicit' if name == 'corrected' else 'default'
    require(decisions['docs']['from'] == docs_from and decisions['grep-status']['from'] == patch_from,
            'unexpected Make option source')
    expected = ('lean' if name in ('lean', 'docs') else 'default',
                'no' if name == 'lean' else 'yes', name == 'corrected')
    require(name in NAMES and (plan['profile'], plan['environment']['ORIGINS_DOCS'],
                               bool(plan['patches'])) == expected, 'wrong Make variant')
    require(sha(data[0]) == ELF and len(data[0]) == 302960, 'unexpected Make executable')
    root = args.root
    command(STATE, 'verify', root)
    require(sha(record) == args.record_sha256 and read(root / 'state/packages/make.tsv', 2048) == record,
            'unselected Make registration')
    # The record and names were regenerated locally from the approved stage.
    rows = [line.split('\t') for line in record.decode('ascii').splitlines() if line.startswith('file\t')]
    for row, raw in zip(rows, data, strict=True):
        path = root / 'stage/make' / row[3]
        require(read(path, len(raw)) == raw and stat.S_IMODE(path.stat().st_mode) == int(row[4], 8),
                'changed installed file')
    modes = ''.join(f'{row[4]}\t{row[3]}\n' for row in rows).encode('ascii')
    descriptor, target = bundle.native_metadata(record, modes, bundle.MAKE_SOURCE, TOOLS)
    members = (data[0], data[1], data[2] if len(data) == 3 else b'', descriptor, record, target, modes)
    frame = HEADER.pack(b'AEDEVMC1', *map(len, members)) + b''.join(members)
    require(len(frame) <= DISK_BYTES, 'Make frame too large')
    return frame.ljust(DISK_BYTES, b'\0')


def write(path, data):
    with path.open('xb') as f:
        os.fchmod(f.fileno(), 0o400)
        f.write(data)
    require(read(path, len(data)) == data, 'incomplete Make output')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        epilog='Use independent pins and a new private directory. Discard partial outputs. See docs/ORIGINS-CHOICES.md.')
    parser.add_argument('--version', action='version', version='pkg-development-choices 1.0 (host development)')
    parser.add_argument('--packages', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--base-sha256', required=True)
    for name in NAMES:
        parser.add_argument('--' + name, required=True, nargs=7,
                            metavar=('ROOT', 'STAGE', 'PREVIEW', 'PREVIEW_SHA', 'SELECTION_SHA', 'RECEIPT_SHA', 'RECORD_SHA'))
    a = parser.parse_args()
    os.umask(0o077)
    out = a.output
    require(out.parent.resolve(strict=True) == out.parent and out.name not in ('', '..')
            and not os.path.lexists(out), 'use a fresh absolute output path')
    packets = {}
    for name in NAMES:
        root, stage, preview, pin, selection, receipt, record = getattr(a, name)
        inputs = SimpleNamespace(root=Path(root), stage=Path(stage), packages=a.packages, preview=Path(preview),
                                 base_sha256=a.base_sha256, preview_sha256=pin, selection_sha256=selection,
                                 receipt_sha256=receipt, record_sha256=record)
        require(all(not out.is_relative_to(p) for p in (inputs.root, inputs.stage, a.packages)),
                'keep media outside inputs')
        packets[name] = pack(name, inputs)
    table = b''.join(bytes.fromhex(sha(part)) for disk in packets.values() for part in (disk, disk[64:]))
    out.mkdir(mode=0o700)
    for name, disk in packets.items():
        write(out / (name + '.raw'), disk)
    write(out / 'pins.bin', table)
    pins(out / 'pins.bin', sha(table))
    print('Review the four disk and installed digests before building the ISO. Pin file SHA-256', sha(table))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f'Make disk preparation stopped. Reject any partial output. {error}')
