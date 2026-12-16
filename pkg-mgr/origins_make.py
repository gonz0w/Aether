#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build the reviewed Make package offline into a private pkg-mgr development root."""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import development_bundle as bundle

PKG = Path(__file__).resolve().parent
SCRIPTS = PKG.parent / 'sys-init/scripts'
BUILDER = SCRIPTS / 'build-development-make.py'
sys.path.insert(0, str(SCRIPTS))
from bounded_tools import run_recorded
read_member = importlib.import_module('build-persistent-zsh').read_member
STATE = PKG / 'mk/state.sh'

# Independent #265 development selection. No digests from a downloaded bundle.
TOOLS = '876ed411a78b869292023e801ad58c21abde9f3b3d25e5e57e8e93d94440a972'
SDK = dict(sdk_receipt_sha256='80de91c4b35b7f778885595ac35b283842da8089a161a61f96cec41727878d46',
           sdk_stage_sha256='42d77bdc51cad2eb2f05a5cc39d63f675d5897681d688c37c623024658ff0e14')
DESCRIPTOR = '53999e70b35884847dd7d1a317cb4e5239f8fc93c074acabf89a307c013a3ce6'
TARGET = '721c19529111197ac27e0a1a713656f6f15b37364807d1c980dac9114d250720'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path, limit):
    raw = read_member(path.parent, path.name, limit)
    if path.stat().st_nlink != 1:
        raise ValueError('linked input')
    return raw


def command(*args):
    subprocess.run(['sh', *args], check=True, timeout=60, stdout=subprocess.DEVNULL)


def source(record, pin, archive, work):
    """Freeze just the selected record and archive. Never load repository code."""
    raw = read(record, 4096)
    lines = raw.split(b'\n')
    if (sha(raw) != pin or any(c != 10 and not 32 <= c <= 126 for c in raw)
            or lines[-1] or any(line.startswith(b'patch_hash=') for line in lines)
            or b'source_kind=release-archive' not in lines):
        raise ValueError('expected the reviewed vanilla release record')
    data = read(archive, 2348200)
    if sha(data) != bundle.MAKE_SOURCE:
        raise ValueError('unexpected source archive')
    work.mkdir(mode=0o700)
    frozen = work / 'source.kv'
    local = work / 'make-4.4.1.tar.gz'
    frozen.write_bytes(raw)
    local.write_bytes(data)
    command(PKG / 'mk/verify-metadata.sh', 'verify-source', frozen, local)
    return local


def preflight(root):
    if root.resolve(strict=True) != root:
        raise ValueError('expected a physical absolute root')
    command(STATE, 'verify', root)
    stage = root / 'stage'
    if (stage.is_symlink() or (stage.exists() and not stage.is_dir())
            or os.path.lexists(stage / 'make') or os.path.lexists(root / 'state/packages/make.tsv')):
        raise ValueError('occupied or unsafe Make destination')


def install(root, parts):
    """Reconstruct the exact reviewed record through state.sh before publication."""
    binary, notice, descriptor, record, target, modes = parts
    if (sha(descriptor) != DESCRIPTOR or sha(target) != TARGET
            or any(key + b'_sha256=' + sha(value).encode() not in descriptor.splitlines()
                   for key, value in [(b'record', record), (b'target', target),
                                      (b'modes', modes), (b'dependencies', b'')])):
        raise ValueError('unreviewed native directory metadata')
    publish(root, (binary, notice), record)


def publish(root, payload, record):
    """Publish only a locally constructed or independently pinned Make record."""
    rows = [row.split(b'\t') for row in record.splitlines()]
    files = [row[1:] for row in rows if row[0] == b'file']
    if any(sha(data).encode() != row[0] for data, row in zip(payload, files, strict=True)):
        raise ValueError('payload changed')
    preflight(root)
    with tempfile.TemporaryDirectory(dir=root, prefix='.make-') as tmp:
        candidate = Path(tmp)
        stage = candidate / 'stage/make'
        for data, (_, _, path, mode) in zip(payload, files, strict=True):
            dest = stage / path.decode('ascii')
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            dest.write_bytes(data)
            dest.chmod(int(mode, 8))
        (candidate / '.pkg-mgr-root').write_bytes((root / '.pkg-mgr-root').read_bytes())
        command(STATE, 'init', candidate)
        manifest, build, deps = (candidate / name for name in ('manifest.tsv', 'build.kv', 'deps'))
        manifest.write_bytes(b''.join(b'\t'.join(row[:3]) + b'\n' for row in files))
        build.write_bytes(b''.join(b'='.join(row[1:]) + b'\n' for row in rows if row[0] == b'evidence'))
        deps.touch()
        command(STATE, 'register', candidate, manifest, build, deps)
        pending = candidate / 'state/packages/make.tsv'
        if pending.read_bytes() != record:
            raise ValueError('package record round-trip mismatch')
        # As with binary.sh, one cooperating writer. An interruption can leave
        # an unregistered stage. Never adopt or replace one on a later run.
        destination = root / 'stage/make'
        created = not destination.parent.exists()
        if created:
            destination.parent.mkdir(mode=0o700)
        try:
            stage.rename(destination)
            command(STATE, 'check-register', root, manifest, build, deps)
            pending.rename(root / 'state/packages/make.tsv')
        except BaseException:
            if not stage.exists() and not os.path.lexists(root / 'state/packages/make.tsv'):
                destination.rename(stage)
            if created and not os.path.lexists(destination):
                destination.parent.rmdir()
            raise
    command(STATE, 'verify', root)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'Use a trusted guarded SDK and offline build sandbox. See docs/BINARY-PACKAGE.md. '
        'No guest activation, network fetch or source authentication.'))
    for name in ('root', 'origins', 'archive', 'work', 'sdk', 'tools-lock'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--record-sha256', required=True, help='independently reviewed source.kv digest')
    args = parser.parse_args()
    preflight(args.root)
    work = args.work
    if (work.resolve() != work or not work.is_relative_to(PKG.parent / 'userland/build')
            or work.is_relative_to(args.root)):
        raise ValueError('use separate fresh physical scratch under userland/build')
    if sha(BUILDER.read_bytes()) != '57a3320caddbd2d280e77bac0d6d21c2232df67fa847e9e231bb0dac600486a7':
        raise ValueError('unexpected Make builder')
    if (sha(read(args.tools_lock, 65536)) != TOOLS
            or sha(read(args.sdk / 'sdk.json', 65536)) != SDK['sdk_receipt_sha256']):
        raise ValueError('unexpected tools or SDK receipt')
    archive = source(args.origins / 'packages/base/make/4.4.1/source.kv',
                     args.record_sha256, args.archive, work)
    out = work / 'fit'
    run_recorded([sys.executable, '-B', str(BUILDER), '--work', str(out), '--archive', str(archive),
                  '--sdk', str(args.sdk), '--tools-lock', str(args.tools_lock)],
                 work / 'build.log', __file__, timeout=180)
    fit = json.loads(read(out / 'receipt.json', 16384))
    parts = bundle.make_fit_members(read(out / 'make.stripped.elf', 320 * 1024),
                                    read(out / 'COPYING', 35151), TOOLS, fit, SDK)
    install(args.root, parts)
    print('Registered GNU Make 4.4.1 for x86_64-aether in the private stage.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Package intake stopped. Inspect the private root and build logs. {error}')
