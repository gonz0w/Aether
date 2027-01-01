#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Stage a pinned Toybox grep/cut selection for offline Aether development."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import development_bundle as bundle
from origins_make import PKG, SDK, TOOLS, command, read, sha
from origins_make_build import MUSL_TREE, PROVIDERS, choices, require, toolchain
from bounded_tools import run_tool

ROOT = PKG.parent
BUILDER = ROOT / 'userland/experiments/package-hash-fit/build.py'
PACKAGE = 'base/toybox-dev'
CORRECTION = dict(file='files/line-read.patch', license='BSD-2-Clause', sha256=bundle.PAIR_PATCH)


def selection(args):
    plan = choices.inspect(PACKAGE, args.packages, args.preview, args.preview_sha256,
                           args.base_sha256, args.selection_sha256)
    require(plan['fixed'] == ['grep', 'cut'] and plan['source_sha256'] == bundle.WC_SOURCE
            and plan['patches'] in ([], [CORRECTION]), 'unsupported Toybox selection')
    package = args.packages / PACKAGE / plan['version']
    choices.checked(package / 'source.kv', args.record_sha256, 4096)
    choices.checked(package / 'miniconfig', bundle.PAIR_MINICONFIG)
    choices.checked(package / 'files/gpl-2.0.txt', bundle.PAIR_GPL)
    return plan


def stage(work, plan, binary, fit):
    require(all(fit.get(key) == pin for key, pin in SDK.items()), 'unexpected SDK in fit')
    files = bundle.pair_files(binary, TOOLS, fit, corrected=bool(plan['patches']))
    pending = work / 'pending'
    pending.mkdir(mode=0o700)
    manifest = []
    for data, name, mode in files:
        path = pending / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(data)
        path.chmod(int(mode, 8))
        require(read(path, len(data)) == data and path.stat().st_mode & 0o7777 == int(mode, 8),
                'stage verification failed')
        manifest.append(dict(path=name, sha256=sha(data), size=len(data), mode=oct(int(mode, 8))))
    receipt = dict(schema='toybox-dev-choice-stage-v1', status='private-stage-only',
                   target='x86_64-aether', inspection=plan, files=manifest,
                   source_trust='source-authenticity-not-proven', tools_sha256=TOOLS, **SDK,
                   musl_tree_sha256=MUSL_TREE, providers_sha256=sha(PROVIDERS.read_bytes()),
                   recipe_sha256=sha(Path(__file__).read_bytes()), builder_sha256=fit['builder_sha256'],
                   config_sha256=fit['selection']['config_sha256'],
                   fit_sha256=sha(choices.source.canonical(fit)))
    (pending / 'receipt.json').write_bytes(choices.source.canonical(receipt))
    require(not os.path.lexists(work / 'stage'), 'occupied stage')
    pending.rename(work / 'stage')


def build(args):
    work = args.work
    require(work.resolve() == work and work.is_relative_to(ROOT / 'userland/build')
            and re.fullmatch(r'[A-Za-z0-9._/-]+', str(work)) and not os.path.lexists(work)
            and work.parent.stat().st_uid == os.getuid() and work.parent.stat().st_mode & 0o777 == 0o700,
            'use fresh work below a private physical userland/build directory')
    require(args.sdk.resolve(strict=True) == args.sdk and re.fullmatch(r'[A-Za-z0-9._/-]+', str(args.sdk)),
            'use a physical SDK with a simple absolute path')
    plan = selection(args)
    package = args.packages / PACKAGE / plan['version']
    record = choices.checked(package / 'source.kv', args.record_sha256, 4096)
    data = read(args.archive, 3618474)
    require(sha(data) == bundle.WC_SOURCE, 'unexpected Toybox archive')
    tools = toolchain(args.tools_lock, args.sdk)
    work.mkdir(mode=0o700)
    archive = work / 'toybox-0.8.14.tar.gz'
    archive.write_bytes(data)
    (work / 'source.kv').write_bytes(record)
    command(PKG / 'mk/verify-metadata.sh', 'verify-source', work / 'source.kv', archive)
    fit = work / 'fit'
    cmd = [sys.executable, '-B', BUILDER, '--profile', 'development-grep-cut',
           '--sdk', args.sdk, '--tools-lock', args.tools_lock, '--archive', archive, '--work', fit]
    if plan['patches']:
        correction = work / 'line-read.patch'
        correction.write_bytes(choices.checked(package / CORRECTION['file'], bundle.PAIR_PATCH))
        cmd.extend(['--line-read-patch', correction])
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', HOME=str(work), TMPDIR=str(work),
               PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1')
    run_tool(list(map(str, cmd)), env, work / 'build.log', timeout=180, cwd=ROOT)
    require(toolchain(args.tools_lock, args.sdk) == tools and selection(args) == plan,
            'inputs changed during Toybox build')
    binary = read(fit / 'grep-cut/grep-cut.stripped.elf', 176 * 1024)
    report = json.loads(read(fit / 'receipt.json', 1024 * 1024))
    stage(work, plan, binary, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        epilog='Use an offline write-confined host. See docs/ORIGINS-CHOICES.md. No registration.')
    parser.add_argument('--version', action='version', version='pkg-origins-toybox-build 1.0 (host development)')
    for name in ('packages', 'preview', 'archive', 'sdk', 'tools-lock', 'work'):
        parser.add_argument('--' + name, required=True, type=Path)
    for name in ('preview-sha256', 'base-sha256', 'selection-sha256', 'record-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/bin:/bin', LC_ALL='C', HOME=str(args.work.parent), TMPDIR=str(args.work.parent))
    build(args)
    print('Verified private Toybox stage. See stage/receipt.json under --work.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f'Toybox build stopped. Keep diagnostics and retry in fresh scratch. {error}')
