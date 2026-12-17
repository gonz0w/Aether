#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Observe a quiescent private host fixture. Never issue removal authority."""
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
FILES = {
    Path('usr/local/bin/bytecount'): 0o755,
    Path('usr/local/share/licenses/bytecount/LICENSE'): 0o644,
}


class Blocked(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def inspect_inputs(root, pin):
    """Check each parent before its children, including empty directories."""
    observed = {}

    def inspect(path, kind, reason):
        info = path.lstat()
        require(kind(info.st_mode), reason)
        if stat.S_ISREG(info.st_mode):
            require(info.st_nlink == 1, reason)
        observed[path] = (info.st_dev, info.st_ino, info.st_mode, info.st_size,
                          info.st_mtime_ns, info.st_ctime_ns)
        return info

    info = inspect(root, stat.S_ISDIR, 'root')
    require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, 'root')
    guards = ('.prepare', '.removal', '.replacement')
    for name in guards:
        try:
            (root / name).lstat()
        except FileNotFoundError:
            continue
        raise Blocked('pending')
    for name in os.listdir(root):
        require(name not in guards, 'pending')
        require(not name.startswith(('.state-init.', '.binary-work.', '.replacement-preparing.')),
                'pending')
    marker = root / '.pkg-mgr-root'
    inspect(marker, stat.S_ISREG, 'root')
    require(marker.read_bytes() == b'pkg-mgr-fixture-v1\n', 'root')

    state = root / 'state'
    inspect(state, stat.S_ISDIR, 'state')
    require(set(os.listdir(state)) == {'packages', 'world'}, 'state')
    inspect(state / 'world', stat.S_ISREG, 'state')
    require(b'\0' not in (state / 'world').read_bytes(), 'state')
    packages = state / 'packages'
    inspect(packages, stat.S_ISDIR, 'state')
    names = os.listdir(packages)
    require('bytecount.tsv' in names, 'record')
    for name in names:
        require(not name.startswith('.pending.'), 'pending')
        inspect(packages / name, stat.S_ISREG, 'state')
        require(b'\0' not in (packages / name).read_bytes(), 'state')
    record = (packages / 'bytecount.tsv').read_bytes()
    require(sha256(record).hexdigest() == pin and record.endswith(b'\n') and
            record.startswith(b'format\tpkg-state-v2\npackage\tbytecount\t0.1\n'), 'record')
    rows = [row.split(b'\t') for row in record.split(b'\n')]
    require([row[3:] for row in rows if row[0] == b'file'] ==
            [[bytes(path), f'{mode:04o}'.encode()] for path, mode in FILES.items()], 'record')
    require(not any(row[0] == b'dependency' for row in rows), 'record')

    inspect(root / 'stage', stat.S_ISDIR, 'stage')
    stage = root / 'stage/bytecount'
    directories = {parent for path in FILES for parent in path.parents}
    entries = (directories - {Path('.')}) | FILES.keys()
    for directory in sorted(directories):
        inspect(stage / directory, stat.S_ISDIR, 'stage')
        expected = {p.name for p in entries if p.parent == directory}
        require(set(os.listdir(stage / directory)) == expected, 'stage')
    for path, mode in FILES.items():
        info = inspect(stage / path, stat.S_ISREG, 'stage')
        require(stat.S_IMODE(info.st_mode) == mode, 'stage')
    return observed


def preflight(selected, pin):
    root = Path(selected)
    require(root.is_absolute() and str(root.resolve(strict=True)) == selected, 'root')
    # Never let caller-supplied TMPDIR redirect the engine's scratch into ROOT.
    scratch = Path('/tmp').resolve(strict=True)
    require(not scratch.is_relative_to(root), 'root')
    before = inspect_inputs(root, pin)

    def state(action, *args):
        result = subprocess.run(['sh', 'mk/state.sh', action, root, *args], cwd=REPO,
                                env=dict(os.environ, TMPDIR=str(scratch)), capture_output=True)
        require(result.returncode == 0 and not result.stderr, 'state')
        return result.stdout

    # Reuse the engine's schema, evidence, ownership, graph and content checks.
    listing = state('list').splitlines()
    listed = {os.fsdecode(row.split(b'\t', 1)[0]) + '.tsv' for row in listing}
    require(listed == set(os.listdir(root / 'state/packages')), 'state')
    require(b'bytecount\t0.1\tdependency' in listing, 'requested')
    require(not state('rdeps', 'bytecount'), 'dependent')
    require(state('verify') == b'verified\tstaged-regular-files\n', 'state')
    require(inspect_inputs(root, pin) == before, 'changed')


def main(args):
    if len(args) != 2:
        print('blocked\targuments', file=sys.stderr)
        return 64
    try:
        preflight(*args)
    except Blocked as failure:
        print(f'blocked\t{failure}', file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print('blocked\tlookup', file=sys.stderr)
        return 1
    print(f'preflight\tbytecount\t0.1\t{args[1]}\tread-only')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
