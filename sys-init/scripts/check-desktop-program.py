#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Test verified Owner staging with the actual AF07 client and SHA-256 object."""
from pathlib import Path
import argparse
import stock_profile
import hashlib
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
OWNER = ROOT / 'sys-init/prototypes/native-filesystem-session'
sys.path.insert(0, str(ROOT / 'scripts'))
from desktop_selection import network_slate, offline_slate


def check_visible_provider(work, digest, run, network, personal_network=False, personal_offline=False):
    source = ROOT / 'userland/experiments/filesystem-service'
    engine = runpy.run_path(str(source / 'home_engine_build.py'))
    profile = engine['select_profile'](False, False, False, False, False, 0, development=True,
        development_make=network or personal_offline, development_cc=network or personal_offline)
    if network or personal_offline:
        profile += ('fs_interactive',)
    if network:
        profile += ('native_desktop_network',)
    if personal_network or personal_offline:
        profile += ('native_desktop_personal',)
    flags = ['--edition=2021', *engine['LINTS'], '-Ldependency=' + str(work)]
    for name in (*profile, 'fs_visible_roles'):
        flags.extend(['--cfg', name])
    crates = (*engine['CRATES'], ('filesystem_client', 'client.rs', ('filesystem_service',)))
    for name, file, imports in crates:
        output = work / ('lib' + name + '.rlib')
        safe = ['-Funsafe-code'] if name in engine['SAFE_CRATES'] else []
        deps = ['--extern=' + dep + '=' + str(work / ('lib' + dep + '.rlib')) for dep in imports]
        run(['rustc', *flags, *safe, *deps, '--crate-type=lib', '--crate-name=' + name,
             source / file, '-o', output])
    # Exercise directory leases and mutation limits in the actual visible
    # engine profile, separately from the client and relay fixtures.
    run(['rustc', *flags, '-Funsafe-code', '--test', '--crate-name=filesystem_policy',
         '--extern=filesystem_metadata=' + str(work / 'libfilesystem_metadata.rlib'),
         source / 'owner.rs', '-o', work / 'directory-policy'])
    run([work / 'directory-policy', 'personal_', '--test-threads=1'])
    for name, _, _ in crates:
        flags.extend(['--extern', name + '=' + str(work / ('lib' + name + '.rlib'))])
    run(['rustc', *flags, '--test', '--crate-name=visible_role_tests',
         source / 'visible-role-tests.rs', '-Clink-arg=' + str(digest), '-o', work / 'relay'])
    run([work / 'relay', '--test-threads=1'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--desktop-manager', type=Path)
    parser.add_argument('--desktop-module', type=Path)
    parser.add_argument('--desktop-xserver', type=Path)
    parser.add_argument('--desktop-goclient', type=Path)
    parser.add_argument('--visible-root', type=Path, help='pkg-mgr root for a visible session')
    parser.add_argument('--package-pins', nargs=2, metavar=('ORIGINS', 'RECEIPT'))
    parser.add_argument('--record', type=Path, help='export the visible manager record for Desktop verification')
    parser.add_argument('--desktop-network', action='store_true')
    parser.add_argument('--pinned-restart', action='store_true',
                        help='one pinned manager replacement, separate offline diagnostic only')
    stock_profile.option(parser)
    args = parser.parse_args()
    stock_profile.select(parser, args)
    personal_network = network_slate(args.package_pins, args.desktop_network)
    personal_offline = offline_slate(args.package_pins, args.desktop_network)
    if args.desktop_network and not args.visible_root:
        parser.error('network controls require installed package inputs')
    services = args.desktop_xserver is not None
    if services != (args.desktop_goclient is not None) or (services and not args.desktop_manager):
        parser.error('all four installed programs required for services')
    roles = [('manager', args.desktop_manager), ('module', args.desktop_module)]
    if services:
        roles += [('xserver', args.desktop_xserver), ('goclient', args.desktop_goclient)]
    visible = args.visible_root is not None
    if visible != bool(args.package_pins) or (args.record and not visible):
        parser.error('visible selection requires a pkg-mgr root and both pins')
    if visible and any(path is not None for _, path in roles):
        parser.error('visible selection excludes individual image paths')
    if not visible and bool(args.desktop_manager) != bool(args.desktop_module):
        parser.error('supply both installed executables')
    installed = visible or args.desktop_manager is not None
    config = runpy.run_path(str(Path(__file__).with_name('check-desktop-owner.py')))
    restart_pair = tuple(args.package_pins or ()) in config['RESTART_SELECTIONS']
    if args.pinned_restart != restart_pair or (args.pinned_restart and
            (not visible or args.desktop_network or getattr(args, 'interactive', False)
             or getattr(args, 'command_faults', False)
             or getattr(args, 'stop_before_manager_greeting', False))):
        parser.error('pinned restart requires the exact separate offline package and profile')
    scratch = ROOT / ('userland/build' if visible else '.desktop-scratch/program')
    scratch.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 300
    env = dict(os.environ, RUSTUP_TOOLCHAIN='1.98.0')
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        work = Path(directory)
        pin = work / 'program.pin'
        pin.write_bytes((4).to_bytes(8, 'little') + hashlib.sha256(b'abcd').digest())
        env['AETHER_DESKTOP_PROGRAM_PIN'] = str(pin)
        if visible:
            snapshot = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-snapshot.py'))
            tree, images = snapshot['capture'](args.visible_root.resolve(strict=True), *args.package_pins)
            if list(images) != ['manager', 'module', 'xserver', 'goclient', 'display', 'terminal']:
                raise ValueError('expected the six visible roles')
            if args.desktop_network:
                for name in ('netdrv', 'netstack', 'netcheck'):
                    mode, raw = tree['usr/libexec/aether/' + name]
                    if mode != 0o755:
                        raise ValueError('expected an executable network role')
                    images[name] = raw
            argv = snapshot['pkg']['visible_manager_arguments'](tree)
            source = work / 'manager.argv'
            source.write_bytes(argv)
            env['AETHER_VISIBLE_ARGV'] = str(source)
            env['AETHER_VISIBLE_RECORD'] = str(work / 'manager.bin')
            roles = []
            for role, data in images.items():
                image = work / (role + '.elf')
                image.write_bytes(data)
                roles.append((role, image))
            services = True
        if installed:
            manifest = bytearray((b'AESTK001' if args.stock_pair else b'AEDSK005' if args.desktop_network else b'AEDSK003' if visible else b'AEDSK002' if services else b'AEDSK001') + bytes(8))
            for role, path in roles:
                data = path.resolve(strict=True).read_bytes()
                tag = stock_profile.tag(role) if args.stock_pair else role
                manifest.extend(tag.encode().ljust(8,b'\0') + len(data).to_bytes(8,'little') + hashlib.sha256(data).digest() + bytes(8))
                env['AETHER_TEST_' + role.upper()] = str(path.resolve(strict=True))
            pin.write_bytes(manifest)
            env['AETHER_DESKTOP_MANIFEST'] = str(pin)
        flags = ['--edition=2024', '-Dwarnings']
        for name in (*config['PROFILE'], 'native_desktop_file', *(['native_desktop_installed'] if installed else [])):
            flags += ['--cfg', name]
        if services:
            flags += ['--cfg', 'native_desktop_services', '--cfg', 'native_desktop_joint_probe']
        if args.stock_pair:
            flags += ['--cfg', 'native_desktop_stock']
        if visible:
            flags += ['--cfg', 'native_desktop_visible']
            # The old Slate manager has identical argv but no config client.
            if args.pinned_restart or personal_network or personal_offline or tuple(args.package_pins) in config['PERSONAL_SLATE_PINS']:
                if argv != snapshot['pkg']['VISIBLE_ARGV_V2']:
                    raise ValueError('personal configuration requires Slate')
                flags += ['--cfg', 'native_desktop_personal']
        if args.pinned_restart:
            flags += ['--cfg', 'native_desktop_restart']
            if tuple(args.package_pins) != config['RESTART_PINS']:
                flags += ['--cfg', 'native_desktop_order']
        deps = ['-Ldependency=' + str(work)]

        def run(command):
            left = deadline - time.monotonic()
            if left <= 0:
                raise SystemExit('desktop program check exceeded 300s')
            subprocess.run(list(map(str, command)), env=env, check=True, timeout=min(180,left))
            if sum(p.stat().st_size for p in work.rglob('*') if p.is_file()) > 180 * 1024**2:
                raise SystemExit('desktop program scratch exceeded 180 MiB')

        digest = work / 'digest.o'
        run([shutil.which('zig'), 'build-obj', OWNER / 'query_digest.zig', '-O', 'ReleaseSmall',
             '-fno-strip', '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
             '-femit-bin=' + str(digest)])
        if visible:
            env.update(AETHER_PACKAGE_IMPORT_PHASE='4', AETHER_PACKAGE_HASH_SEED_MUTATIONS='80')
            provider = work / 'provider'
            provider.mkdir()
            check_visible_provider(provider, digest, run, args.desktop_network, personal_network, personal_offline)
            del env['AETHER_PACKAGE_IMPORT_PHASE'], env['AETHER_PACKAGE_HASH_SEED_MUTATIONS']
        for name, source in config['crates'](ROOT, program=True):
            if name == 'owner_runtime':
                continue
            if args.desktop_network and name == 'abi29_dispatch_core':
                flags += ['--cfg', 'native_desktop_network', '--cfg', 'native_interactive']
            output = work / ('lib' + name + '.rlib')
            run(['rustc', *flags, *deps, '--crate-type=lib', '--crate-name=' + name,
                 source, '-o', output])
            deps += ['--extern', name + '=' + str(output)]
        controls = work / 'controls'
        run(['rustc', *flags, *deps, '--cfg', 'owner_control_host_trap', '--test',
             '--crate-name=owner_control', OWNER / 'owner_control.rs', '-o', controls])
        run([controls])
        if args.stock_pair:
            for name in ('desktop_exec', 'desktop_socket'):
                binary = work / (name + '-stock')
                run(['rustc', *flags, *deps, '--test', OWNER / (name + '.rs'), '-o', binary])
                filters = ['stock_']
                if name == 'desktop_exec':
                    filters.extend(['selected_module_image_', 'confirmed_exec_', 'bad_directions_'])
                run([binary, *filters])
        variants = [None]
        if installed and not services:
            variants.extend(['native_desktop_manager_probe', 'native_desktop_module_probe'])
        for variant in variants:
            extra = ['--cfg', variant] if variant else []
            binary = work / (variant or 'tests')
            run(['rustc', *flags, *extra, *deps, '--test', '--crate-name=desktop_program',
                 OWNER / 'desktop_program.rs', '-Clink-arg=' + str(digest), '-o', binary])
            run([binary])
        if visible:
            for name, file, filters in [('desktop_exec', 'desktop_exec.rs', ['terminal_']),
                                        ('owner_runtime', 'visible_owner.rs', [])]:
                binary = work / (name + '-tests')
                run(['rustc', *flags, *deps, '--test', '--crate-name=' + name,
                     OWNER / file, '-Clink-arg=' + str(digest), '-o', binary])
                if args.desktop_network and file == 'visible_owner.rs':
                    run([binary, 'desktop_network::', 'interactive_', *(['personal_'] if personal_network else [])])
                    continue
                run([binary, *filters])
                if file == 'visible_owner.rs' and not args.pinned_restart:
                    probe = work / 'command-fault-tests'
                    run(['rustc', *flags, *deps, '--cfg', 'native_command_faults',
                         '--test', '--crate-name=' + name, OWNER / file,
                         '-Clink-arg=' + str(digest), '-o', probe])
                    run([probe, 'command_'])
                    probe = work / 'interactive-tests'
                    run(['rustc', *flags, *deps, '--cfg', 'native_interactive',
                         '--test', '--crate-name=' + name, OWNER / file,
                         '-Clink-arg=' + str(digest), '-o', probe])
                    run([probe, 'interactive_'])
        if visible and args.record:
            record = (work / 'manager.bin').read_bytes()
            if len(record) != 512:
                raise ValueError('incomplete visible launch record')
            with args.record.open('xb') as stream:
                stream.write(record)
        if services and not visible:
            runtime = work / 'launcher'
            run(['rustc', *flags, *deps, '--test', '--crate-name=owner_runtime',
                 OWNER / 'owner_runtime.rs', '-Clink-arg=' + str(digest), '-o', runtime])
            run([runtime, 'installed_services_wait_for_x_and_bind_fresh_channels',
                 'compact_request_is_exact_and_preserves_full_hex'])


if __name__ == '__main__':
    main()
