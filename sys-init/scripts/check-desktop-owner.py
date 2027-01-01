#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build the opt-in Owner and run injected-control host tests (no native execution).

--traffic-dir reads manager/child/module-requests.bin and steps.txt (one parent,
child or module per complete request). Fork child-ready is consumed inside its
parent fork step. Writes exact startup/reply and packed argument records there.
--stock-pair leaves only the opt-in host relay in a new stock-pair directory
under scratch on success. Remove that directory after the Desktop exchange.
Scratch .desktop-scratch/owner <=150 MiB, 300s total, 180s per leaf; temporary compiler
outputs are removed on completion; compact failed-command logs are retained.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


# Offline Slate versions share argv, but only these managers read personal rules.
RESTART_PINS = (
    '04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
    'b45d66aff95173a019c9afce2c3851f87959671836c6b745a6e2eea9356bbb30',
)
RESTART_SELECTIONS = frozenset((
    RESTART_PINS,
    (RESTART_PINS[0], '9cf9bc146d218c19ca6f1b8322d0a35cef5128a0d919c87c987e6a23ffa39586'),
))
PERSONAL_SLATE_PINS = frozenset((
    (RESTART_PINS[0], 'f16fffc0bc1d8d6c2487e4565e0950c6e9cbac90ebea405f129c79c667d1a703'),  # Lifecycle and focus offers
    (RESTART_PINS[0], 'b9340caf8f1c3d2239f2d0ab5a122b099b3640538b9cb68e7f957804e431370d'),  # Fullscreen monitor requests
    (RESTART_PINS[0], '831e4502c0f9dba515970edd5add56dea86e29e6a85d3a483d3da38fda641ae3'),  # Work area requests
    (RESTART_PINS[0], '6d6034378d3feb23ca08e9afdef87df67d59573d8de30939bbcb088957f0777e'),  # Desktop requests
    ('04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
     'bacfdaa79c35907633a5b4a2ac19e01b0f5c77ca51cd4cf91f5c2e2d506ffd50'),
    ('04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
     '08e96a6ab83833f34984f666015b3754d58133201e5628f920d41c6ffddc19d2'),
    ('04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
     '17d18e0830477ac5a7ae50232805c011add7273ddeaa18715d3e2b6ffa250022'),
    ('04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
     '3ee60ca95af2ec11654ee76685c2a6a612cf947fa791869b95d5dc4d53111877'),
    ('04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
     'fc6bc8bb7fd0467354a358565fa6ba4d487d789736e7a86dbe6a73cc79d99339'),
))


PROFILE = ('native_package_hash', 'native_desktop', 'fs_process_views', 'fs_wait',
           'fs_namespace', 'fs_lifetimes', 'fs_mixed', 'fs_in_place',
           'fs_bulk', 'fs_runtime', 'fs_activation', 'fs_names',
           'fs_directories', 'fs_metadata')


def crates(root, program=False):
    owner = root / 'sys-init/prototypes/native-filesystem-session'
    producer = root / 'userland/experiments/filesystem-service'
    service = [
        ('filesystem_metadata', 'metadata-lib.rs'),
        ('filesystem_policy', 'owner.rs'),
        ('filesystem_service', 'service.rs'),
        ('filesystem_client', 'client.rs'),
        ('filesystem_remote_descriptors', 'remote-descriptors.rs'),
        ('filesystem_fd_protocol', 'fd-protocol.rs'),
    ]
    names = ('fd_startup', 'fork_frames', 'exec_frames', 'fork_gate',
             'fork_streams', 'fd_dispatch', 'af07_transport', 'fork_transport',
             'owner_dispatch', 'owner_control', 'desktop_exec', 'owner_runtime')
    if program:
        names = (*names[:-1], 'desktop_file', 'desktop_program', names[-1])
    return ([(name, producer / path) for name, path in service] +
            [('abi29_dispatch_core', owner / 'lib.rs')] +
            [(name, owner / (name + '.rs')) for name in names])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--traffic-dir', type=Path)
    parser.add_argument('--joint', action='store_true')
    parser.add_argument('--stock-pair', action='store_true',
                        help='test the host-only Go pair and keep its relay in fresh scratch')
    args = parser.parse_args()
    if args.stock_pair and (args.joint or args.traffic_dir):
        parser.error('stock pair is a separate host profile')
    root = Path(__file__).resolve().parents[2]
    owner = root / 'sys-init/prototypes/native-filesystem-session'
    scratch = root / '.desktop-scratch/owner'
    scratch.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    env = dict(os.environ, RUSTUP_TOOLCHAIN='1.98.0')
    if args.traffic_dir:
        env['DESKTOP_TRAFFIC_DIR'] = str(args.traffic_dir.resolve())

    def run(command):
        left = 300 - (time.monotonic() - started)
        if left <= 0:
            raise SystemExit('failed: 300s aggregate deadline')
        result = subprocess.run(list(map(str, command)), cwd=root, env=env,
                                timeout=min(180, left), capture_output=True, text=True)
        print(result.stdout, end='')
        print(result.stderr, end='')
        if result.returncode:
            log = scratch / f'failure-{time.time_ns()}.log'
            log.write_text(str(command)+'\n'+result.stdout+result.stderr)
            raise SystemExit(f'failed: {command}')
        if sum(p.stat().st_size for p in scratch.rglob('*') if p.is_file()) > 150 * 1024**2:
            raise SystemExit('failed: 150 MiB scratch bound')
    rustc = shutil.which('rustc')
    if not rustc:
        raise SystemExit('unavailable: rustc')
    run([rustc, '--version'])

    def build(work, desktop):
        selected = [name for name in PROFILE if desktop or name.startswith('fs_')]
        if desktop and args.joint:
            selected.append('native_desktop_joint_probe')
        flags = ['--edition=2024', '-Dwarnings']
        for name in selected:
            flags.extend(['--cfg', name])
        deps = ['-Ldependency=' + str(work)]
        for name, path in crates(root):
            if args.stock_pair and name not in (
                    'abi29_dispatch_core', 'fd_startup', 'fork_streams', 'desktop_exec'):
                continue
            if name == 'desktop_exec' and not desktop:
                continue
            out = work / f'lib{name}.rlib'
            run([rustc, *flags, *deps, '--crate-type=lib', '--crate-name=' + name,
                 path, '-o', out])
            deps.extend(['--extern', name + '=' + str(out)])

        def test(name, extra=(), options=()):
            binary = work / (name + '-tests')
            run([rustc, *flags, *deps, *extra, '--test', '--crate-name=' + name,
                 owner / (name + '.rs'), '-o', binary])
            run([binary, '--test-threads=1', *options])

        if args.stock_pair:
            test('stock_pair')
            destination = scratch / 'stock-pair'
            destination.mkdir(mode=0o700)
            run([rustc, *flags, *deps, owner / 'stock_pair.rs',
                 '-o', destination / 'relay'])
            return
        options = ['--nocapture']
        if desktop and args.traffic_dir:
            options.append('--include-ignored')
        test('owner_runtime', options=options)
        if desktop and args.joint:
            test('fork_streams')
        if desktop:
            test('desktop_exec')
            test('owner_control', extra=['--cfg', 'owner_control_host_trap'])

    # Keep the ordinary helper closure independent of the desktop artifacts.
    for desktop in ((True,) if args.stock_pair else (True, False)):
        with tempfile.TemporaryDirectory(dir=scratch, prefix='check-') as temp:
            build(Path(temp), desktop)

    print('PASS: selected desktop Owner host checks; native execution unqualified')


if __name__ == '__main__':
    main()
