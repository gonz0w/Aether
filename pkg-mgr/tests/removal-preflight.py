#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check the host observation against disposable package-engine state."""
from contextlib import redirect_stderr, redirect_stdout
import errno
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
HELPER = REPO / 'mk/removal-preflight.py'
snapshot = runpy.run_path(str(REPO / 'tests/removal-model.py'))['snapshot']


def run(*args):
    subprocess.run(args, cwd=REPO, check=True, stdout=subprocess.DEVNULL, timeout=30)


def register(root, name, files):
    stage = root / 'stage' / name
    for relative, mode in files.items():
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(relative.encode())
        target.chmod(mode)
    work = root.parent / name
    work.mkdir()
    manifest = work / 'manifest.tsv'
    build = work / 'build.kv'
    deps = work / 'deps'
    deps.write_bytes(b'')
    run('sh', 'mk/verify-metadata.sh', 'manifest', stage, manifest)
    template = (REPO / 'fixtures/metadata-boundary/build-input.kv').read_text()
    source = work / 'input.kv'
    source.write_text(template.replace('package_name=hello-local', 'package_name=' + name)
                      .replace('manifests/hello-local.hashed-manifest',
                               str(manifest.relative_to(REPO))))
    run('sh', 'mk/verify-metadata.sh', 'build-record', source, build)
    run('sh', 'mk/state.sh', 'register', root, manifest, build, deps)


def check_preflight(root):
    root.mkdir(mode=0o700)
    run('make', '-s', '-f', 'mk/pkg.mk', 'ROOT=' + str(root), 'init-root')
    run('sh', 'mk/state.sh', 'init', root)
    register(root, 'bytecount', {'usr/local/bin/bytecount': 0o755,
                                'usr/local/share/licenses/bytecount/LICENSE': 0o644})
    register(root, 'other', {'usr/local/bin/other': 0o755})
    world = root / 'state/world'
    world.write_bytes(b'# user selection\nother\n')
    (root / 'keep').write_bytes(b'unrelated')
    record = root / 'state/packages/bytecount.tsv'
    original = record.read_bytes()
    pin = sha256(original).hexdigest()

    def expect(reason=None, key=pin, selected=root):
        before = snapshot(root)
        result = subprocess.run([sys.executable, '-I', '-B', HELPER, selected, key],
                                env=dict(os.environ, TMPDIR=str(root)), capture_output=True,
                                timeout=30)
        assert snapshot(root) == before, reason
        if reason is None:
            assert result.returncode == 0 and not result.stderr, result.stderr
            assert result.stdout == f'preflight\tbytecount\t0.1\t{pin}\tread-only\n'.encode()
        else:
            assert result.returncode == 1 and not result.stdout, (reason, result)
            assert result.stderr == f'blocked\t{reason}\n'.encode(), (reason, result.stderr)

    expect()
    expect('record', '0' * 64)
    expect('record', '')
    damaged = original.replace(b'local-fixture', b'other-fixture')
    record.write_bytes(damaged)
    expect('state', sha256(damaged).hexdigest())
    record.write_bytes(original)
    world.write_bytes(b'other\nbytecount\n')
    expect('requested')
    world.write_bytes(b'unknown\n')
    expect('state')
    world.write_bytes(b'other\n')
    other = root / 'state/packages/other.tsv'
    data = other.read_bytes()
    other.write_bytes(data.replace(b'\nfile\t', b'\ndependency\tbytecount\nfile\t', 1))
    expect('dependent')
    other.write_bytes(data)
    for name in ('.prepare', '.removal', '.replacement', '.binary-work.interrupted',
                 'state/packages/.pending.interrupted'):
        path = root / name
        path.mkdir()
        expect('pending')
        path.rmdir()
    guard = root / '.removal'
    guard.symlink_to('missing')
    expect('pending')
    guard.unlink()
    alias = root.parent / 'alias'
    alias.symlink_to(root)
    expect('root', selected=alias)
    root.chmod(0o755)
    expect('root')
    root.chmod(0o700)
    stage = root / 'stage/bytecount'
    extra = stage / 'extra'
    extra.mkdir()
    expect('stage')
    extra.rmdir()
    extra.touch()
    expect('stage')
    extra.unlink()
    payload = stage / 'usr/local/bin/bytecount'
    payload.chmod(0o644)
    expect('stage')
    payload.chmod(0o755)
    content = payload.read_bytes()
    payload.write_bytes(b'!' + content[1:])
    expect('state')
    payload.write_bytes(content)
    held = root / 'held'
    payload.rename(held)
    expect('stage')
    payload.symlink_to(held)
    expect('stage')
    payload.unlink()
    payload.hardlink_to(held)
    expect('stage')
    payload.unlink()
    held.rename(payload)

    # A policy can hide the guard even when listing the root succeeds.
    helper = runpy.run_path(str(HELPER))
    real_lstat = Path.lstat
    for error, fail_on in ((errno.EACCES, 1), (errno.EIO, 2)):
        calls = 0

        def lookup(path):
            nonlocal calls
            if path == guard:
                calls += 1
                if calls == fail_on:
                    raise OSError(error, 'injected guard failure')
            return real_lstat(path)

        before = snapshot(root)
        out, err = StringIO(), StringIO()
        with patch.object(Path, 'lstat', lookup), redirect_stdout(out), redirect_stderr(err):
            status = helper['main']([str(root), pin])
        assert calls == fail_on and status == 1 and not out.getvalue()
        assert err.getvalue() == 'blocked\tlookup\n'
        assert snapshot(root) == before
    expect()


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    with tempfile.TemporaryDirectory(dir=REPO, prefix='.pkg-mgr-preflight.') as scratch:
        check_preflight(Path(scratch) / 'private root')
    print('PASS: read-only bytecount preflight and refusal cases')
