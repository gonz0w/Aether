#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Register one independently reviewed wc link in a new disposable fixture."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import origins_wc as wc
import origins_wc_link as link
from origins_wc import require
from origins_wc_headers import sha

BUILDER = wc.PKG / 'tests/origins_wc_link.py'
COMMAND = 'usr/local/bin/wc'
NOTICE = 'usr/local/share/licenses/wc/LICENSE'


def members(trial, pin):
    wc.physical(trial)
    wc.private(trial)
    raw = wc.pinned(trial / 'link.json', 16384, pin)
    meta = json.loads(raw)
    require(raw == wc.encode(meta) and meta['schema'] == 'pkg-mgr-wc-link-v1'
            and meta['status'] == 'link-only' and meta['source_authority'] == 'not-enrolled'
            and meta['profile'] == 'development-wc' and meta['archive'] == wc.ARCHIVE
            and meta['sdk'] == link.h.SDK and meta['tools'] == link.sdk_check.TOOLS
            and meta['musl'] == link.sdk_check.MUSL_TREE
            and re.fullmatch('[0-9a-f]{64}', meta['headers']), 'unexpected link selection')
    for key, path in [('builder', BUILDER), ('provider', link.sdk_check.PROVIDERS)]:
        wc.pinned(path, 128 << 10, meta[key]['sha256'])
    # Never follow paths supplied by the receipt.
    item = meta['stripped']
    binary = wc.pinned(trial / 'link/wc.stripped.elf', 100 << 10, item['sha256'])
    require(item['bytes'] == len(binary), 'wrong executable length')
    link.bundle._validate(binary, meta['tools'], 100 << 10)
    notice = wc.pinned(wc.PKG / 'recipes/wc/LICENSE', 666, link.bundle.WC_LICENSE)
    require(len(notice) == 666, 'wrong notice length')
    evidence = dict(record_type='build', repo_origin='https://github.com/gonz0w/Aether',
                    namespace='base', package_name='wc', version='0.8.14',
                    recipe_path='pkg-mgr/tests/origins_wc_link.py', recipe_revision=meta['builder']['sha256'],
                    source_hash_alg='sha256', source_hash=wc.ARCHIVE, manifest_hash='pending',
                    materials_ref='sha256:' + pin, material_path='toybox-0.8.14.tar.gz',
                    sbom_ref='unavailable', builder_label='development-wc', phase_label='package',
                    command_label='headers-sha256:' + meta['headers'], provenance_confidence='advisory',
                    verification_result='warn', result_label='reproducible-build-success-not-proven')
    return link.bundle._members('wc', '0.8.14', binary, notice, evidence.items(), meta['tools'])


def run(root, *args):
    # macOS tool discovery may create a cache before init-root checks emptiness.
    with tempfile.TemporaryDirectory(dir=root.parent) as scratch:
        env = dict(PATH='/usr/bin:/bin', LC_ALL='C', HOME=scratch, TMPDIR=scratch)
        return subprocess.run(args, cwd=wc.PKG, timeout=60, check=True, capture_output=True,
                              stdin=subprocess.DEVNULL, env=env).stdout


def state(root, action, *args):
    return run(root, 'sh', 'mk/state.sh', action, root, *args)


def verify(root, record):
    wc.pinned(root / 'state/packages/wc.tsv', len(record), sha(record))
    state(root, 'verify')
    owners = state(root, 'owners')
    require(owners == f'{COMMAND}\twc\n{NOTICE}\twc\n'.encode('ascii'), 'unexpected owners')
    return owners


def register(trial, pin, root):
    # ROOT goes through Make expansion during initialization.
    require(re.fullmatch(r'/[a-zA-Z0-9_./-]+', str(root)) and not root.is_relative_to(trial),
            'use a separate simple absolute fixture path')
    parts = members(trial, pin)
    size = link.frame(parts)
    binary, notice, _, record, _, _ = parts
    wc.fresh(root)
    run(root, 'make', '-s', '-f', 'mk/pkg.mk', 'ROOT=' + str(root), 'init-root')
    state(root, 'init')
    rows = []
    for name, data, mode in [(COMMAND, binary, 0o755), (NOTICE, notice, 0o644)]:
        dest = root / 'stage/wc' / name
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with dest.open('xb') as stream:
            stream.write(data)
        dest.chmod(mode)
        require(dest.stat().st_mode & 0o7777 == mode, 'wrong staged mode')
        wc.pinned(dest, len(data), sha(data))
        rows.append(f'{sha(data)}\t{len(data)}\t{name}\n')
    manifest, build, deps = (root / name for name in ('manifest.tsv', 'build.kv', 'deps'))
    manifest.write_text(''.join(rows), encoding='ascii')
    fields = [row.split(b'\t') for row in record.splitlines() if row.startswith(b'evidence\t')]
    build.write_bytes(b''.join(k + b'=' + v + b'\n' for _, k, v in fields))
    deps.touch()
    state(root, 'check-register', manifest, build, deps)
    require(state(root, 'register', manifest, build, deps) == b'registered\twc\n', 'registration failed')
    owners = verify(root, record)
    return dict(status='private-registration-only', record_sha256=sha(record),
                frame_bytes=size, owners=owners.decode('ascii').splitlines())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('trial', type=Path)
    parser.add_argument('root', type=Path)
    parser.add_argument('--pin', required=True, help='independent SHA-256 of the reviewed link.json')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        sys.stdout.buffer.write(wc.encode(register(args.trial, args.pin, args.root)))
    except subprocess.CalledProcessError as error:
        sys.stderr.buffer.write(error.stdout + error.stderr)
        raise
