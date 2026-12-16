#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Install one reviewed GNU Make choice stage into a private pkg-mgr root."""
import argparse
import os
from pathlib import Path
import stat
import subprocess
import sys

import origins_make as intake
import origins_make_build as build
from origins_make import read, sha
from origins_make_build import choices, require


def validate_receipt(args, plan):
    """The receipt pin comes from the operator, separately from the stage."""
    receipt = choices.document(args.stage / 'receipt.json', args.receipt_sha256, 16384)
    choices.fields(receipt, 'schema status inspection target musl_tree_sha256 tools_sha256 '
                   'sdk_receipt_sha256 sdk_stage_sha256 configure generated provider_profile '
                   'driver_sha256 libgnu_sha256 record_sha256 recipe_sha256 providers_sha256 files')
    generated = receipt['generated']
    choices.fields(generated, 'build.cfg config.status src/config.h build.sh')
    for value in [*generated.values(), receipt['driver_sha256'], receipt['libgnu_sha256']]:
        require(isinstance(value, str) and choices.source.DIGEST.fullmatch(value), 'invalid build digest')
    script = build.SCRIPT
    if plan['patches']:
        patch, = plan['patches']
        require(patch['license'] == 'GPL-3.0-or-later', 'unexpected correction license')
        script = build.CORRECTED
    require(generated['build.sh'] == script, 'bootstrap selection mismatch')
    expected = dict(schema='make-choice-stage-v1', status='private-stage-only', inspection=plan,
                    target='x86_64-aether', provider_profile='development-make-recipes',
                    recipe_sha256=sha(Path(build.__file__).read_bytes()),
                    providers_sha256=sha(build.PROVIDERS.read_bytes()),
                    record_sha256=sha(read(args.packages / 'base/make/4.4.1/source.kv', 4096)),
                    musl_tree_sha256=build.MUSL_TREE, tools_sha256=intake.TOOLS, **intake.SDK,
                    configure=['/bin/dash', './configure', '--prefix=/usr', '--build=aarch64-apple-darwin',
                               '--host=x86_64-linux-musl', *build.FIXED])
    require(all(receipt[k] == v for k, v in expected.items()), 'receipt does not match selected build')
    return receipt


def payload(stage, plan, files):
    # Derive all paths and modes locally. Never follow names supplied in metadata.
    layout = [('usr/bin/make', 0o755, 320 * 1024, None),
              ('usr/share/licenses/make/copying.txt', 0o644, 35151, build.bundle.MAKE_LICENSE)]
    if plan['environment']['ORIGINS_DOCS'] == 'yes':
        layout.append(('usr/share/man/man1/make.1', 0o644, 65536, build.MANUAL))
    children = {stage: {'receipt.json'}}
    data, expected, rows = [], [], []
    for name, mode, limit, pin in layout:
        path = stage / name
        raw = read(path, limit)
        require(stat.S_IMODE(path.stat().st_mode) == mode, 'unexpected payload mode')
        digest = sha(raw)
        require(pin is None or digest == pin, 'changed Make notice or manual')
        expected.append(dict(path=name, mode=oct(mode), size=len(raw), sha256=digest))
        data.append(raw)
        rows.append(f'{digest}\t{len(raw)}\t{name}')
        while path != stage:
            children.setdefault(path.parent, set()).add(path.name)
            path = path.parent
    for directory, names in children.items():
        for entry in directory.iterdir():
            require(entry.name in names, 'unexpected stage member')
            names.remove(entry.name)
        require(not names, 'missing stage member')
    require(files == expected, 'payload does not match receipt')
    build.bundle._validate(data[0], intake.TOOLS, 320 * 1024)
    return data, rows


def review(args):
    root, stage = args.root, args.stage
    require(stage.resolve(strict=True) == stage and root.resolve(strict=True) == root
            and not stage.is_relative_to(root) and not root.is_relative_to(stage),
            'use separate physical absolute paths')
    plan = build.selection(args)
    receipt = validate_receipt(args, plan)
    data, rows = payload(stage, plan, receipt['files'])
    manifest = ''.join(row + '\n' for row in rows).encode('ascii')
    # Keep the authorized receipt and effective selection distinct even for equal ELFs.
    evidence = dict(record_type='build', repo_origin='https://github.com/gonz0w/Aether',
                    namespace='base', package_name='make', version='4.4.1',
                    recipe_path='pkg-mgr/origins_make_build.py', recipe_revision=receipt['recipe_sha256'],
                    source_hash_alg='sha256', source_hash=plan['source_sha256'],
                    manifest_hash='sha256:' + sha(manifest), materials_ref='sha256:' + args.receipt_sha256,
                    material_path='make-4.4.1.tar.gz', sbom_ref='unavailable',
                    builder_label='development-make-recipes', phase_label='package',
                    command_label='selection-sha256:' + plan['selection_sha256'],
                    provenance_confidence='advisory', verification_result='warn',
                    result_label='reproducible-build-success-not-proven')
    build_hash = sha(''.join(f'{k}={v}\n' for k, v in evidence.items()).encode('ascii'))
    record = ('format\tpkg-state-v2\npackage\tmake\t4.4.1\nbuild-record\t' + build_hash + '\n'
              + ''.join(f'evidence\t{k}\t{v}\n' for k, v in evidence.items())
              + ''.join(f'file\t{row}\t0{file["mode"][2:]}\n'
                        for row, file in zip(rows, receipt['files'], strict=True))).encode('ascii')
    return data, record, plan


def install(args):
    data, record, _ = review(args)
    intake.publish(args.root, data, record)
    return sha(record)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, epilog=(
        'Use independent pins, a separate initialized private root and the reviewed offline stage. '
        'No upgrade or activation. See docs/ORIGINS-CHOICES.md.'))
    parser.add_argument('--version', action='version', version='pkg-origins-make-install 1.0 (host development)')
    for name in ('root', 'stage', 'packages', 'preview'):
        parser.add_argument('--' + name, required=True, type=Path)
    for name in ('preview', 'base', 'selection', 'receipt'):
        parser.add_argument('--' + name + '-sha256', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    record = install(args)
    print(f'Registered GNU Make 4.4.1 in the private root. Record SHA-256 {record}', flush=True)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError, KeyboardInterrupt):
        sys.exit('Make install stopped. Inspect the private stage and run pkg-mgr verify before retrying.')
