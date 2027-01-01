#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build one serial development ISO from the offline R1 prerequisites."""
import argparse
import importlib
import json
import rescue_set as suite
import rescue_tr as tr_module
import os
from pathlib import Path
import subprocess
import sys

import serial_boot

image = importlib.import_module('build-persistent-zsh')
ROOT = image.ROOT
HERE = Path(__file__).resolve().parent


def assemble(work, tools, engine, shell, owner, role='development', choices=None, engine_loss=False, engine_restart=False,
             services=None, terminal=False, rescue=False, diskless=False, rescue_tools=False, rescue_tr=False, rescue_set=None, rescue_storage=False, rescue_paths=False):
    inputs = work / 'inputs'
    inputs.mkdir(mode=0o700)
    members = {}
    for name, path in (
        ('filesystem.elf', engine / 'filesystem.elf'),
        ('zsh.elf', shell / 'development-zsh.elf'),
        ('helper.elf', shell / 'development-zsh.elf'),
        ('owner.bin', owner / 'owner.bin'),
        ('boot-data.bin', owner / 'boot-data.bin'),
    ):
        members[name] = image.read_member(path.parent, path.name)
        (inputs / name).write_bytes(members[name])
    if rescue_storage and (rescue_set is None or diskless):
        raise ValueError('storage rescue requires the command set and disk')
    if rescue_set is not None:
        if rescue_tr or rescue_tools:
            raise ValueError('rescue profiles are exclusive')
        data = suite.read(rescue_set, rescue_paths)
        suite.validate(data, rescue_paths)
        members['rescue.bin'] = data
        (inputs / 'rescue.bin').write_bytes(data)
    raw = image.pack_envelope(role, members['filesystem.elf'], members, None,
                              rescue_tr=rescue_tr, rescue_set=rescue_set is not None)
    lock = dict(schema='aether-r1-source-zsh-v1', roles={role: dict(
        envelope=image.digest(raw), members={k: image.digest(v) for k, v in members.items()})})
    if rescue_tr and rescue_tools:
        raise ValueError('rescue profiles are exclusive')
    if rescue or diskless or rescue_tools or rescue_tr or rescue_set is not None:
        if role != 'development' or terminal or engine_loss or engine_restart or services is not None:
            raise ValueError('rescue requires the base development image')
        lock['roles'][role]['mode'] = (
            rescue_paths if rescue_paths in suite.NAMED_MODES else suite.PATH_MODE if rescue_paths else suite.STORAGE_MODE if rescue_storage else suite.MODE if rescue_set is not None else tr_module.MODE if rescue_tr else
            'development-rescue-tools' if rescue_tools else 'development-rescue-diskless' if diskless
            else 'development-rescue')
    if services is not None:
        entry = lock['roles'][role]
        retries = serial_boot.validate(services, entry['members'])
        if role != 'development' or engine_loss or bool(retries) != engine_restart:
            raise ValueError('serial boot plan conflicts with development selection')
        entry['serial_boot'] = services
    if terminal:
        if role not in ('development', 'development-cc') or engine_loss or engine_restart or services is not None or b'AETHER TTY SESSION v=1\n' not in members['owner.bin']:
            raise ValueError('missing dedicated terminal Owner')
        lock['roles'][role]['mode'] = role + '-terminal'
    if engine_restart:
        if role != 'development' or engine_loss or b'AETHER FS RESTART v=1\n' not in members['owner.bin']:
            raise ValueError('missing dedicated engine restart Owner')
        lock['roles'][role]['mode'] = 'development-engine-restart'
    if engine_loss:
        if role != 'development' or b'AETHER FS STOP\n' not in members['owner.bin']:
            raise ValueError('missing dedicated engine loss Owner')
        lock['roles'][role]['mode'] = 'development-engine-loss'
    if choices is not None:
        if role != 'development-choices' or choices not in members['owner.bin']:
            raise ValueError('Make pins differ from linked Owner')
        (inputs / 'make-choices.bin').write_bytes(choices)
        lock['roles'][role]['members']['make-choices.bin'] = image.digest(choices)
    data = json.dumps(lock, sort_keys=True).encode()
    (inputs / 'artifacts.json').write_bytes(data)
    subprocess.run([sys.executable, '-B', HERE / 'build-persistent-zsh.py', role,
                    work / 'iso', '--source-inputs', inputs, '--source-artifact-lock-sha256',
                    image.digest(data), '--zig', tools['zig'], '--rustc', tools['rustc'],
                    '--xorriso', tools['xorriso']], cwd=ROOT, check=True)

def check_candidate(args, sdk):
    review = importlib.import_module('check-r1-sources')
    review.verify(args)
    pins = json.loads((ROOT / 'userland/experiments/native-c/candidate-sdk.json').read_bytes())
    receipt = json.loads(review.checked(sdk / 'sdk.json', pins['sdk_receipt_sha256']))
    if (receipt['sdk_stage_sha256'] != pins['sdk_stage_sha256']
            or image.identity(sdk / 'stage/usr/lib/libc.a') != pins['libc_archive_sha256']):
        raise ValueError('candidate requires the reviewed corrected SDK')
    return dict(source_review_sha256=image.identity(HERE / 'r1-source-review.json'),
                gpg_sha256=image.identity(args.gpg), gpgv_sha256=image.identity(args.gpgv), **pins)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work', type=Path, help='new output directory under userland/build')
    parser.add_argument('--tools-lock', type=Path, required=True)
    parser.add_argument('--sources', type=Path, required=True)
    parser.add_argument('--candidate-inputs', type=Path, help='combined candidate Debian input directory')
    parser.add_argument('--signatures', type=Path, help='candidate Zsh and ncurses signatures and keys')
    parser.add_argument('--gpg', type=Path, help='trusted GnuPG executable for the candidate')
    parser.add_argument('--gpgv', type=Path, help='trusted signature verifier for the candidate')
    parser.add_argument('--base', type=Path, required=True, help='directory with sdk, runtime and support')
    selection = parser.add_mutually_exclusive_group()
    parser.add_argument('--with-terminal', action='store_true', help='enable framed terminal input and foreground commands')
    parser.add_argument('--installed-identity', action='store_true',
                        help='report installed bytecount and wc record sizes and digests on verification')
    selection.add_argument('--services', type=Path, metavar='PLAN',
                           help='bind the serial service plan to the base image')
    selection.add_argument('--engine-restart', action='store_true',
                           help='test two filesystem replacements after Zsh exits')
    selection.add_argument('--rescue-move', type=Path, help='rename files between rescue directories')
    selection.add_argument('--rescue-select', type=Path, help='enumerate backups and recover a selected file')
    selection.add_argument('--rescue-backup', type=Path, help='single-level rescue file backup')
    selection.add_argument('--rescue-dirs', type=Path, help='controlled home directory operations')
    selection.add_argument('--rescue-transform', type=Path, help='transform selected home files with storage')
    selection.add_argument('--rescue-inspect', type=Path, help='read selected home files with five inspection tools')
    selection.add_argument('--rescue-names', type=Path, help='controlled home filenames with storage')
    selection.add_argument('--rescue-paths', type=Path, help='fixed pathname rescue archive with storage')
    selection.add_argument('--rescue-storage', type=Path, help='verified rescue archive with disposable storage')
    selection.add_argument('--rescue-set', type=Path, help='verified GNU, mawk and Toybox rescue archive')
    selection.add_argument('--rescue-tr', type=Path, help='select the standalone pinned GNU tr ELF')
    selection.add_argument('--rescue-tools', action='store_true', help='launch diskless sh with restricted Toybox')
    selection.add_argument('--rescue-diskless', action='store_true', help='boot rescue without a data disk')
    selection.add_argument('--rescue', action='store_true', help='launch interactive sh on the serial console')
    selection.add_argument('--engine-loss', action='store_true',
                           help='test only, stop the ready filesystem before shell admission')
    selection.add_argument('--with-make', action='store_true', help='include GNU Make with direct recipe support')
    selection.add_argument('--with-cc', action='store_true', help='include TinyCC and Make in the compiler image')
    selection.add_argument('--with-package-disk', action='store_true', help='prepare the image without the external Make payload')
    selection.add_argument('--with-make-choices', type=Path, metavar='PINS',
                           help='build one development ISO for four pinned external Make packages')
    parser.add_argument('--make-choices-sha256', help='independently reviewed digest of PINS')
    source_set = parser.add_mutually_exclusive_group()
    source_set.add_argument('--with-zpipe', action='store_true',
                            help='include pinned zlib decoder sources and recipe; requires --with-cc')
    source_set.add_argument('--with-puff', action='store_true',
                            help='include pinned read-only puff sources; requires --with-cc')
    args = parser.parse_args()
    args.rescue_diskless |= args.rescue_set is not None or args.rescue_tools or args.rescue_tr is not None
    if args.rescue_move:
        args.rescue_select = args.rescue_move
    if args.rescue_select:
        args.rescue_backup = args.rescue_select
    if args.rescue_backup:
        args.rescue_dirs = args.rescue_backup
    if args.rescue_dirs:
        args.rescue_transform = args.rescue_dirs
    if args.rescue_transform:
        args.rescue_inspect = args.rescue_transform
    if args.rescue_inspect:
        args.rescue_names = args.rescue_inspect
    if args.rescue_names:
        args.rescue_paths = args.rescue_names
    profile = suite.selection(args)
    named_flag = '--' + profile.removeprefix('development-') if profile in suite.NAMED_MODES else None
    if args.rescue_paths:
        args.rescue_storage = args.rescue_paths
    if args.rescue_storage:
        args.rescue_set = args.rescue_storage
    args.rescue |= args.rescue_diskless or args.rescue_storage is not None
    if args.installed_identity and (args.rescue or args.with_terminal or args.services or args.engine_restart or args.engine_loss
                                    or args.with_make or args.with_cc or args.with_package_disk or args.with_make_choices):
        parser.error('--installed-identity requires the base development image')
    review_args = (args.signatures, args.gpg, args.gpgv)
    if args.candidate_inputs:
        if not (args.with_cc and args.with_terminal and all(review_args)):
            parser.error('candidate requires --with-cc --with-terminal --signatures --gpg --gpgv')
    elif any(review_args):
        parser.error('signature options require --candidate-inputs')
    if args.with_terminal and (args.rescue or args.services is not None or args.engine_restart or args.engine_loss
                               or args.with_make or args.with_package_disk or args.with_make_choices is not None
                               or args.with_puff or args.with_zpipe):
        parser.error('--with-terminal requires the base image or --with-cc alone')
    if args.with_zpipe and not args.with_cc:
        parser.error('--with-zpipe requires --with-cc')
    if args.with_puff and not args.with_cc:
        parser.error('--with-puff requires --with-cc')
    if (args.with_make_choices is None) != (args.make_choices_sha256 is None):
        parser.error('supply both Make pin inputs together')
    choices = None
    if args.with_make_choices is not None:
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        import development_choices
        choices = development_choices.pins(args.with_make_choices, args.make_choices_sha256)
    services = None
    if args.services is not None:
        try:
            services = serial_boot.read_plan(args.services)
        except (ValueError, OSError) as error:
            parser.error(f'cannot load serial boot plan {ascii(str(error))}')
        args.engine_restart = bool(services['filesystem']['replacements_after_exit'])
    embedded = args.with_make or args.with_cc
    role = ('development-choices' if choices else 'development-cc' if args.with_cc else 'development-disk' if args.with_package_disk
            else 'development-make' if args.with_make else 'development')
    work = args.work.absolute()
    base = args.base.resolve(strict=True)
    sources = args.sources.resolve(strict=True)
    source_args = ()
    if args.with_puff or args.with_zpipe:
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        import development_bundle
        archive = sources / 'zlib-1.3.2.tar.gz'
        if args.with_zpipe:
            development_bundle.zpipe_sources(archive)
            source_args = ('--zpipe-archive', archive)
        else:
            development_bundle.puff_sources(archive)
            source_args = ('--puff-archive', archive)
    if args.rescue_set is not None:
        suite.validate(suite.read(args.rescue_set, profile), profile)
    if args.rescue_tr is not None:
        tr_module.read(args.rescue_tr)
        args.rescue_tr = args.rescue_tr.resolve(strict=True)
    lock = args.tools_lock.resolve(strict=True)
    tools = {}
    for name, row in json.loads(lock.read_bytes())['tools'].items():
        path = Path(row['path'])
        if image.identity(path) != row['sha256']:
            raise ValueError('tool changed: ' + name)
        tools[name] = path
    candidate = args.candidate_inputs
    wc_source = sources / 'toybox-0.8.14.tar.gz'
    if candidate:
        evidence = check_candidate(args, base / 'sdk')
        wc_source = candidate.resolve(strict=True) / 'toybox_0.8.15+dfsg.orig.tar.xz'
    work.mkdir(mode=0o700)

    def run(script, *argv):
        env = dict(os.environ)
        env.pop('AETHER_MAKE_RECIPES', None)
        env.pop('AETHER_DEVELOPMENT_CC', None)
        if embedded and script.name in ('build-development-make.py', 'r1-zsh-source.py'):
            env['AETHER_MAKE_RECIPES'] = '1'
        if args.with_cc and script.name in ('build-development-make.py', 'r1-zsh-source.py', 'build.py'):
            env['AETHER_DEVELOPMENT_CC'] = '1'
        subprocess.run([sys.executable, '-B', script, *argv], cwd=ROOT, env=env, check=True)

    sdk = base / 'sdk'
    engine, shell, assets, owner = (work / name for name in ('engine', 'shell', 'assets', 'owner'))
    compiler = ('--rustc', tools['rustc'], '--linker', tools['lld'], '--objcopy', tools['objcopy'])
    run(HERE / 'build-r1-zsh-assets.py', '--terminfo-only', '--work', assets, '--ncurses',
        sources / 'ncurses-6.6.tar.gz', '--tic', tools['tic'], *compiler)
    run(ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py',
        '--sdk', sdk, '--sources', sources, '--tools-lock', lock, '--out-dir', shell,
        named_flag if named_flag else '--rescue-paths' if args.rescue_paths else '--rescue-set' if args.rescue_set else '--rescue-tr' if args.rescue_tr else '--rescue-tools' if args.rescue_tools else '--rescue' if args.rescue else '--development-make' if embedded or args.with_package_disk or choices else '--development-only')
    ordinary = ()
    if not args.rescue_set and args.rescue_tr is None:
        ordinary = ('--probe', shell / 'development-bytecount.elf', '--wc-fit', work / 'wc-fit')
        run(ROOT / 'userland/experiments/package-hash-fit/build.py',
            '--profile', 'development-wc', '--sdk', sdk, '--tools-lock', lock,
            '--archive', wc_source, '--work', work / 'wc-fit', *(['--candidate-wc'] if candidate else []))
    fit = ROOT / 'userland/experiments/package-hash-fit'
    if args.rescue_set:
        tools_fit = (named_flag if named_flag else '--rescue-paths' if args.rescue_paths else '--rescue-storage' if args.rescue_storage else '--rescue-set',)
    elif args.rescue_tr:
        tools_fit = ('--rescue-tr', args.rescue_tr)
    elif args.with_cc:
        run(HERE / 'build-development-cc.py', '--work', work / 'cc-fit',
            '--tools-lock', lock, '--sdk', sdk,
            '--archive', sources / 'tcc_0.9.27+git20200814.62c30a4a.orig.tar.bz2')
        tools_fit = ('--cc-fit', work / 'cc-fit')
    else:
        run(fit / 'build.py', '--profile', 'development-grep-cut',
            *(['--rescue-tools'] if args.rescue_tools else ['--line-read-patch', fit / 'line-read.patch']),
            '--sdk', sdk, '--tools-lock', lock,
            '--archive', sources / 'toybox-0.8.14.tar.gz', '--work', work / 'pair-fit')
        tools_fit = ('--pair-fit', work / 'pair-fit')
    make_args = ('--engine-loss',) if args.engine_loss else ('--engine-restart',) if args.engine_restart else ()
    if args.installed_identity:
        make_args += ('--installed-identity',)
    if args.with_terminal:
        make_args += ('--with-terminal',)
    if embedded:
        run(HERE / 'build-development-make.py', '--work', work / 'make-fit',
            '--tools-lock', lock, '--sdk', sdk, '--archive', sources / 'make-4.4.1.tar.gz')
        config = (work / 'make-fit/unpacked/make-4.4.1/src/config.h').read_text().splitlines()
        if ('#define vfork fork' not in config or '#define HAVE_WORKING_FORK 1' not in config
                or '#define USE_POSIX_SPAWN 1' in config):
            raise ValueError('GNU Make must use the staged fork provider')
        make_args += ('--make-fit', work / 'make-fit')
    if choices:
        make_args = ('--make-choices', args.with_make_choices.resolve(strict=True),
                     '--make-choices-sha256', args.make_choices_sha256)
    if args.rescue and not args.rescue_tr and not args.rescue_set:
        make_args += ('--rescue-tools' if args.rescue_tools else '--rescue-diskless' if args.rescue_diskless else '--rescue',)
    if services is not None:
        make_args += ('--serial-boot',)
    engine_role = profile if args.rescue_dirs else 'development-disk' if choices else role
    run(ROOT / 'scripts/r1_openzfs_engine.py', engine_role, '--work', engine,
        '--support', base / 'support', '--sdk', sdk / 'stage/usr', '--runtime', base / 'runtime',
        '--toolchain', lock, *(['--candidate-musl'] if candidate else []))
    if candidate:
        make_args += ('--candidate-wc',)
    run(HERE / 'build-r1-zsh-owner.py', role, '--work', owner, '--tools-lock', lock,
        '--terminfo', assets / 'vt100', *ordinary, *tools_fit,
        '--zig', tools['zig'], '--objdump', tools['objdump'], *make_args, *source_args, *compiler)
    assemble(work, tools, engine, shell, owner, role, choices=choices, engine_loss=args.engine_loss,
             engine_restart=args.engine_restart, services=services, terminal=args.with_terminal, rescue=args.rescue,
             diskless=args.rescue_diskless, rescue_tools=args.rescue_tools, rescue_tr=args.rescue_tr is not None,
             rescue_set=args.rescue_set, rescue_storage=args.rescue_storage is not None,
             rescue_paths=profile)
    if candidate:
        if check_candidate(args, sdk) != evidence:
            raise ValueError('candidate inputs changed during assembly')
        evidence.update(tools_sha256=image.identity(lock),
                        wc_fit_sha256=image.identity(work / 'wc-fit/receipt.json'),
                        image_receipt_sha256=image.identity(work / 'iso/image.json'),
                        iso_sha256=image.identity(work / 'iso/image/aether.iso'))
        (work / 'candidate.json').write_text(json.dumps(evidence, indent=2) + '\n')


if __name__ == '__main__':
    main()
