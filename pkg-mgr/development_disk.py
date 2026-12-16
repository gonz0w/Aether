#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Pack one verified development root into a new read-only Make disk file."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import development_bundle as bundle
from origins_make import DESCRIPTOR, SDK, STATE, TARGET, TOOLS, command, read, sha

DISK_SHA256 = '5866d45b24ed2f49f25a1991eb0bfcb32679ee6acf5cd95a23edddf716585ed5'
LENGTHS = (296016, 35151, 409, 1239, 259, 67)


def validate(raw):
    if len(raw) != 651 * 512 or sha(raw) != DISK_SHA256:
        raise ValueError('expected the exact reviewed development Make disk')


def pack(root, fit):
    if root.resolve(strict=True) != root:
        raise ValueError('expected an absolute physical package root')
    command(STATE, 'verify', root)
    stage = root / 'stage/make/usr/local'
    parts = bundle.make_fit_members(
        read(stage / 'bin/make', LENGTHS[0]), read(stage / 'share/licenses/make/LICENSE', LENGTHS[1]),
        TOOLS, json.loads(read(fit, 16384)), SDK)
    if (tuple(map(len, parts)) != LENGTHS or sha(parts[2]) != DESCRIPTOR or sha(parts[4]) != TARGET
            or read(root / 'state/packages/make.tsv', LENGTHS[3]) != parts[3]):
        raise ValueError('Make stage does not match the reviewed native record')
    frame = bundle.HEADER.pack(b'AEDEVMA1', *LENGTHS) + b''.join(parts)
    raw = frame + bytes(-len(frame) % 512)
    validate(raw)
    return raw


def publish(output, raw, root):
    parent = output.parent
    if root in output.parents:
        raise ValueError("keep the package disk outside the registered root")
    if (parent.resolve(strict=True) != parent or parent.stat().st_uid != os.getuid()
            or stat.S_IMODE(parent.stat().st_mode) != 0o700):
        raise ValueError('use an absolute physical private output directory with mode 0700')
    validate(raw)
    with output.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o400)
        stream.write(raw)
    validate(read(output, len(raw)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--fit', required=True, type=Path, help='offline Make fit/receipt.json')
    parser.add_argument('--output', required=True, type=Path, help='fresh regular file in private scratch')
    args = parser.parse_args()
    publish(args.output, pack(args.root, args.fit), args.root)
    print('Verified 651 sectors for the development Make disk.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Package disk refused. Inspect any partial output before continuing. {error}')
