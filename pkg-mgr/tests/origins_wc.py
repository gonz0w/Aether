#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Extract only the fixed standalone wc research input. See docs/ORIGINS-CHOICES.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

PKG = Path(__file__).resolve().parents[1]
# Public Origins f1c7d867e056ac93489bd36849e618c0864bee7a.
TOOLS = {
    'prepare_toybox.py': '3ba1b37ba241d26871c1f7b7f7d550a447f875fe9f60ddde59d2ef6218c3f28f',
    'wc_preflight.py': '214a1de699ecaea6a209687343d7b54f0fa32b0467b89dc0ba601e9cec8ca3c7',
    'package_choices.py': 'bce3b222787fb0ac5aa02158ed610d2d20ed1a9a739ba7e2c280bc7dc8eae85b',
    'research_intake.py': 'ffc8527b648eb7e5c7f9267d1d439c666edf069de7463b825bb5a49b2bdf39c5',
    'source_store.py': '8d6262214a98de2140e85c29f6e01c8a0af14a5fd8f2f464a1c95601851c8af6',
}
RECIPE = Path('packages/base/wc/0.8.14')
FILES = {
    'miniconfig': '9bf90c55c72b9db6b0c048c5aabb6fc768bff889f8ba14a4f875e4483fa78eac',
    'package.mk.in': 'ab2a28f55544f65b59f8017b7dbb4fd29c38b3f560c45ecc0e8062e84fef0988',
    'phases.sh.in': '7f4523be6e5b7b7fd7e53dc3cd2c2ca20081b84d1c2d3068173bab4e95e85485',
    'source.kv': 'b40a31adbd58ab5de30839e68f690c7b7ca31c98aa388adcaf77ef8beb5c7d5c',
}
ARCHIVE = '827e4cdfd69f5da973e00e2a59b30b3c9857fb7fae74c362fd0b4f96be7929b0'
PREFLIGHT = 'dd65287346a4ac90a41dd07d8edde646b7ddd0d8215fdbde3df98f339ddce2fa'
TREE = '4ee30eb4108a5ff426fead9ec0afc52dbb26f31fda6d32cd316841e10d0af694'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


def physical(path):
    require(path.is_absolute() and path.resolve(strict=True) == path, 'expected physical absolute path')


def private(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
            and info.st_uid == os.geteuid(), 'expected owned private directory')


def fresh(out):
    physical(out.parent)
    private(out.parent)
    out.mkdir(mode=0o700)
    private(out)


def pinned(path, limit, expected):
    physical(path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
            'invalid file type, link count or size')
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, 'input digest mismatch: ' + path.name)
    return data


def run(args):
    return subprocess.run(args, cwd=PKG, env={'PATH': os.defpath, 'LC_ALL': 'C'},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          timeout=60, check=True).stdout


def prepare(origins, archive, out):
    # Never import from the supplied checkout. Copy only reviewed bytes.
    for folder, pins in [(Path('tools'), TOOLS), (RECIPE, FILES)]:
        (out / folder).mkdir(parents=True)
        for name, digest in pins.items():
            data = pinned(origins / folder / name, 16384, digest)
            (out / folder / name).write_bytes(data)
    dist = out / 'toybox-0.8.14.tar.gz'
    dist.write_bytes(pinned(archive, 3618474, ARCHIVE))
    run(['sh', 'mk/verify-metadata.sh', 'verify-source', out / RECIPE / 'source.kv', dist])
    # Only the fresh script directory and standard library are importable.
    tool = [sys.executable, '-E', '-B', '-S', out / 'tools/prepare_toybox.py']
    facts = run([*tool, '--wc-preflight', dist])
    require(hashlib.sha256(facts).hexdigest() == PREFLIGHT, 'wc preflight mismatch')
    (out / 'preflight.json').write_bytes(facts)
    return run([*tool, dist, out])


def check_tree(source, rows):
    # Authenticate all relative paths before using a row to access the tree.
    ordered = sorted(rows, key=lambda row: row['path'])
    require(hashlib.sha256(encode(ordered)).hexdigest() == TREE, 'wrong member plan')
    private(source)
    expected = {row['path'] for row in rows}
    seen = set()
    for row in ordered:
        path = source / row['path']
        info = path.lstat()
        if 'link' in row:
            require(stat.S_ISLNK(info.st_mode) and os.readlink(path) == row['link'], 'wrong link')
        elif row['directory']:
            private(path)
        else:
            require(oct(stat.S_IMODE(info.st_mode)) == row['mode'], 'wrong mode')
            pinned(path, row['size'], row['sha256'])
        if row.get('directory'):
            seen.update(str(child.relative_to(source)) for child in path.iterdir())
    seen.update(child.name for child in source.iterdir())
    require(seen == expected, 'unexpected tree contents')


def extract(origins, archive, out):
    fresh(out)
    raw = prepare(origins, archive, out)
    receipt = json.loads(raw)
    work = Path(receipt['directory'])
    require(work.parent == out and work.name.startswith('toybox-intake-'), 'wrong work directory')
    private(work)
    require(receipt['archive_sha256'] == ARCHIVE and receipt['archive_size'] == 3618474
            and receipt['source_authority'] == 'not-enrolled' and receipt['sdk'] == 'unbound'
            and receipt['status'] == 'research-only'
            and receipt['schema'] == 'origins-toybox-research-intake-v1', 'wrong intake identity')
    digest = hashlib.sha256(raw).hexdigest()
    pinned(work / 'receipt.json', len(raw), digest)
    check_tree(work / 'source', receipt['members'])
    result = encode(dict(schema='pkg-mgr-wc-extract-v1', status='extraction-only',
                         archive_sha256=ARCHIVE, preflight_sha256=PREFLIGHT, tree_sha256=TREE,
                         intake_sha256=digest, wrkdir=str(work), sdk='unbound',
                         source_authority='not-enrolled'))
    pending = out / 'wc.pending'
    with pending.open('xb') as stream:
        stream.write(result)
    pending.rename(out / 'wc.json')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('origins', type=Path)
    parser.add_argument('archive', type=Path)
    parser.add_argument('out', type=Path, help='absent child of an owned mode-0700 directory')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        sys.stdout.buffer.write(extract(args.origins, args.archive, args.out))
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError) as error:
        sys.exit(f'wc extraction failed: {error}. Inspect retained output and use a fresh destination.')
