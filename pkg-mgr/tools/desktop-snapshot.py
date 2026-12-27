# SPDX-License-Identifier: BSD-2-Clause
"""Capture a verified, reproducible desktop package root for OpenZFS."""
from pathlib import Path
import hashlib
import json
import runpy
import tempfile

pkg = runpy.run_path(str(Path(__file__).with_name('desktop-development.py')))
require = pkg['require']
MAX_BYTES = 16 * 1024 * 1024
MAX_FILES = 256


def capture(root, manifest_sha, receipt_sha):
    """Rebuild advisory state from the pinned files, then compare it byte for byte."""
    require(root.is_dir() and not root.is_symlink() and root.stat().st_mode & 0o7777 == 0o700,
            'private pkg root required')
    require(not (root / '.replacement').exists() and not (root / '.replacement').is_symlink(),
            'replacement pending')
    require(pkg['regular'](root / '.pkg-mgr-root') == b'pkg-mgr-fixture-v1\n', 'invalid pkg root')
    return _capture(root, manifest_sha, receipt_sha, staged=True)


def _capture(root, manifest_sha, receipt_sha, *, staged):
    evidence = (root if staged else root / 'var/db/pkg-mgr') / 'desktop-evidence'
    manifest, _ = pkg['load'](evidence / 'origins.json', manifest_sha)
    receipt, _ = pkg['load'](evidence / 'payloads.json', receipt_sha)
    require(receipt.get('manifest_sha256') == manifest_sha, 'different Origins selection')
    require(manifest.get('launch_abi') == 'aether-installed-af-unix-v1', 'installed ABI required')
    packages, _, owners = pkg['plan'](manifest, receipt)
    require(len(owners) + 4 * len(packages) + 4 <= MAX_FILES, 'desktop file count')
    require(set(pkg['program_paths'](owners).values()) <= owners.keys(), 'incomplete desktop')
    pins = manifest_sha, receipt_sha
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch).resolve()
        bundle, clean = work / 'bundle', work / 'clean'
        total = 0
        for name, package in packages.items():
            for item in package['files']:
                require(item['path'].startswith('usr/'), 'desktop payload outside usr')
                source = (root / 'stage' / name if staged else root) / item['path']
                total += source.lstat().st_size
                require(total <= MAX_BYTES, 'desktop byte limit')
                data = pkg['regular'](source)
                require(pkg['digest'](data) == receipt['files'][item['input']], 'payload mismatch')
                require(source.stat().st_mode & 0o7777 == int(item['mode'], 8), 'payload mode')
                target = bundle / item['input']
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    target.write_bytes(data)
        # The recipe and state implementation own the exact record format.
        # A consistent but edited build record or dependency graph is insufficient.
        pkg['stage'](evidence / 'origins.json', manifest_sha, evidence / 'payloads.json',
                     receipt_sha, bundle, clean)
        programs = pkg['installed_programs'](clean, *pins)
        files = {}
        total = 0
        for section in ('state', 'desktop-evidence', 'stage'):
            expected = clean / section
            if staged:
                for directory in [expected, *(p for p in expected.rglob('*') if p.is_dir())]:
                    other = root / directory.relative_to(clean)
                    require(not other.is_symlink() and other.is_dir(), 'invalid package directory')
                    require({p.name for p in other.iterdir()} == {p.name for p in directory.iterdir()},
                            'unexpected package membership')
            for path in sorted(expected.rglob('*')):
                if path.is_dir():
                    continue
                name = path.relative_to(clean).as_posix()
                data = pkg['regular'](path)
                total += len(data)
                require(total <= MAX_BYTES, 'desktop byte limit')
                if staged:
                    require((root / name).lstat().st_size == len(data) and
                            pkg['regular'](root / name) == data, 'changed package file ' + name)
                if section == 'stage':
                    target, mode = name.split('/', 2)[2], path.stat().st_mode & 0o777
                else:
                    target, mode = 'var/db/pkg-mgr/' + name, 0o600
                require(target not in files, 'duplicate installed path')
                files[target] = (mode, data)
        require(all(files[path] == (0o755, programs[role])
                    for role, path in pkg['program_paths'](owners).items()), 'inconsistent launch selection')
        return files, programs


def identity(files):
    records = [(name, mode, len(data), hashlib.sha256(data).hexdigest())
               for name, (mode, data) in sorted(files.items())]
    return hashlib.sha256(json.dumps(records, separators=(',', ':')).encode()).hexdigest()


def verify_installed(root, files):
    """Compare installed paths against a captured selection including private state."""
    for path in pkg['program_paths'](files).values():
        shadow = root / Path(path).name
        require(not shadow.exists() and not shadow.is_symlink(), 'flat launch shadow')
    directories = {str(p) for name in files for p in Path(name).parents if p != Path('.')}
    for name in sorted(directories):
        path = root / name
        require(not path.is_symlink() and path.is_dir(), 'missing installed directory ' + name)
        require(path.stat().st_mode & 0o7777 == 0o700, 'installed directory mode ' + name)
        expected = {Path(n).name for n in directories | files.keys() if str(Path(n).parent) == name}
        require({p.name for p in path.iterdir()} == expected, 'installed membership ' + name)
    for name, (mode, data) in files.items():
        path = root / name
        require(path.lstat().st_mode & 0o7777 == mode, 'installed mode ' + name)
        require(path.lstat().st_size == len(data) and pkg['regular'](path) == data,
                'installed content ' + name)
    return identity(files)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed', type=Path, required=True)
    parser.add_argument('--package-pins', nargs=2, required=True)
    args = parser.parse_args()
    files, _ = _capture(args.installed.absolute(), *args.package_pins, staged=False)
    print(verify_installed(args.installed.absolute(), files))
