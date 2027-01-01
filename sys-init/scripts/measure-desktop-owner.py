#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Cross-link the ABI31 desktop Owner and check its existing memory limits."""
import argparse
import stock_profile
import hashlib
import shutil
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time

from owner_measure import measure

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from desktop_selection import network_slate, offline_slate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        help='write the checked Owner code to a new file')
    parser.add_argument('--desktop-program', type=Path,
                        help='pin persisted thread ELF bytes for Owner bootstrap')
    parser.add_argument('--desktop-manager', type=Path)
    parser.add_argument('--desktop-module', type=Path)
    parser.add_argument('--desktop-entry', choices=('manager', 'module', 'joint'))
    parser.add_argument('--desktop-xserver', type=Path)
    parser.add_argument('--desktop-goclient', type=Path)
    probes = parser.add_mutually_exclusive_group()
    probes.add_argument('--command-faults', action='store_true')
    probes.add_argument('--stop-before-manager-greeting', action='store_true',
                        help='probe visible startup recovery after X listens')
    parser.add_argument('--interactive-rescue-probe', action='store_true', help='freeze the second seat and terminals for serial rescue')
    parser.add_argument('--interactive', action='store_true', help='use the approved interactive lifecycle')
    parser.add_argument('--desktop-network', action='store_true')
    parser.add_argument('--visible-root', type=Path)
    parser.add_argument('--package-pins', nargs=2)
    parser.add_argument('--pinned-restart', action='store_true',
                        help='one pinned manager replacement, separate offline diagnostic only')
    stock_profile.option(parser)
    args = parser.parse_args()
    stock_profile.select(parser, args)
    visible = args.visible_root is not None
    personal_network = network_slate(args.package_pins, args.desktop_network)
    personal_offline = offline_slate(args.package_pins, args.desktop_network)
    if personal_offline and not args.interactive:
        parser.error('offline R1 Slate requires the interactive visible session')
    if args.desktop_network and (not args.interactive or args.interactive_rescue_probe):
        parser.error('desktop networking requires the interactive visible session')
    if args.interactive_rescue_probe and not args.interactive:
        parser.error('rescue probe requires interactive lifecycle')
    if args.interactive and (not visible or args.command_faults or args.stop_before_manager_greeting):
        parser.error('interactive lifecycle requires the ordinary visible session')
    if args.command_faults and not visible:
        parser.error('command faults require the visible session')
    if args.stop_before_manager_greeting and not visible:
        parser.error('manager loss probe requires the visible session')
    if visible != bool(args.package_pins):
        parser.error('visible session requires both package pins and the staged root')
    if visible and any(v for k, v in vars(args).items() if k.startswith('desktop_') and k != 'desktop_network'):
        parser.error('visible session excludes separate paths and probes')
    services = args.desktop_xserver is not None
    if services != (args.desktop_goclient is not None) or (services and not args.desktop_manager):
        parser.error('all four installed programs required for services')
    roles = [('manager', args.desktop_manager), ('module', args.desktop_module)]
    if services:
        roles += [('xserver', args.desktop_xserver), ('goclient', args.desktop_goclient)]
    installed = args.desktop_manager is not None
    if installed != (args.desktop_module is not None) or (installed and args.desktop_program) or (args.desktop_entry and not installed):
        parser.error('supply a manager/module pair, separately from --desktop-program')
    if visible:
        installed = services = True
        args.desktop_entry = 'joint'
    loading = installed or args.desktop_program is not None
    root = Path(__file__).resolve().parents[2]
    owner = root / 'sys-init/prototypes/native-filesystem-session'
    config = runpy.run_path(str(root / 'sys-init/scripts/check-desktop-owner.py'))
    restart_pair = tuple(args.package_pins or ()) in config['RESTART_SELECTIONS']
    if args.pinned_restart != restart_pair or (args.pinned_restart and
            (not visible or args.desktop_network or getattr(args, 'interactive', False)
             or getattr(args, 'command_faults', False)
             or getattr(args, 'stop_before_manager_greeting', False))):
        parser.error('pinned restart requires the exact separate offline package and profile')
    selected = (*config['PROFILE'], *(['native_desktop_file'] if loading else []), *(['native_desktop_installed'] if installed else []), *(['native_desktop_' + args.desktop_entry + '_probe'] if args.desktop_entry else []))
    if services:
        if args.desktop_entry != 'joint':
            parser.error('services require joint dispatch')
        selected += ('native_desktop_services',)
    if visible:
        selected += ('native_desktop_visible',)
    if args.stock_pair:
        selected += ('native_desktop_stock',)
    if args.desktop_network:
        selected += ('native_desktop_network',)
    if args.pinned_restart:
        selected += ('native_desktop_restart',)
        if tuple(args.package_pins) != config['RESTART_PINS']:
            selected += ('native_desktop_order',)
    if args.stop_before_manager_greeting:
        selected += ('native_desktop_manager_loss',)
    if args.command_faults:
        selected += ('native_command_faults',)
    if args.interactive:
        selected += ('native_interactive',)
    if args.interactive_rescue_probe:
        selected += ('native_interactive_rescue_probe',)
    cfg = [item for flag in selected for item in ('--cfg', flag)]
    llvm = Path('/opt/homebrew/Cellar/llvm@21/21.1.8/bin')
    tools = {name: {'path': llvm / ('llvm-' + name)} for name in ('nm', 'readelf')}
    scratch = root / ('userland/build' if visible else '.desktop-scratch/measure')
    scratch.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 300

    env = dict(os.environ)

    def run(label, command):
        left = deadline - time.monotonic()
        if left <= 0:
            raise SystemExit('desktop Owner measurement timed out')
        result = subprocess.run(command, cwd=root, stdout=subprocess.PIPE,
                                env=env if Path(command[0]).name == "rustc" else None,
                                timeout=min(180, left), check=True)
        if sum(p.stat().st_size for p in work.iterdir() if p.is_file()) > 96 * 1024**2:
            raise SystemExit('desktop Owner scratch exceeded 96 MiB at ' + label)
        return result.stdout

    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        work = Path(directory)
        rust = Path(run('compiler', ['rustup', 'which', '--toolchain', '1.98.0',
                                     'rustc']).decode().strip())
        env['DYLD_LIBRARY_PATH'] = str(rust.parent.parent / 'lib')
        extra_link = []
        program = None
        identities = {}
        if visible:
            snapshot = runpy.run_path(str(root / 'pkg-mgr/tools/desktop-snapshot.py'))
            tree, images = snapshot['capture'](args.visible_root.resolve(strict=True), *args.package_pins)
            if list(images) != ['manager', 'module', 'xserver', 'goclient', 'display', 'terminal']:
                raise ValueError('expected the six visible roles')
            if args.desktop_network:
                for role in ('netdrv', 'netstack', 'netcheck'):
                    mode, payload = tree['usr/libexec/aether/' + role]
                    if mode != 0o755:
                        raise ValueError('non-executable network role')
                    images[role] = payload
            argv = snapshot['pkg']['visible_manager_arguments'](tree)
            # The old Slate manager has identical argv but no config client.
            if args.pinned_restart or personal_network or personal_offline or tuple(args.package_pins) in config['PERSONAL_SLATE_PINS']:
                if argv != snapshot['pkg']['VISIBLE_ARGV_V2']:
                    raise ValueError('personal configuration requires Slate')
                cfg += ['--cfg', 'native_desktop_personal']
            source = work / 'manager.argv'
            source.write_bytes(argv)
            env['AETHER_VISIBLE_ARGV'] = str(source)
            roles = images.items()
        if installed:
            manifest = bytearray((b'AESTK001' if args.stock_pair else b'AEDSK005' if args.desktop_network else b'AEDSK003' if visible else b'AEDSK002' if services else b'AEDSK001') + bytes(8))
            for role, path in roles:
                data = path if visible else path.resolve(strict=True).read_bytes()
                if not 0 < len(data) <= 5 * 1024 * 1024 or data[:4] != b'\x7fELF':
                    raise SystemExit('installed executable exceeds ELF budget')
                digest = hashlib.sha256(data).digest()
                identities[stock_profile.tag(role) if args.stock_pair else role] = {'bytes': len(data), 'sha256': digest.hex()}
                tag = stock_profile.tag(role) if args.stock_pair else role
                manifest.extend(tag.encode().ljust(8, b'\0') + len(data).to_bytes(8, 'little') + digest + bytes(8))
            pin = work / 'desktop.manifest'
            pin.write_bytes(manifest)
            env['AETHER_DESKTOP_MANIFEST'] = str(pin)
        if args.desktop_program:
            program = args.desktop_program.resolve(strict=True).read_bytes()
            if not 0 < len(program) <= 5 * 1024 * 1024:
                raise SystemExit('desktop program exceeds image budget')
            pin = work / 'program.pin'
            pin.write_bytes(len(program).to_bytes(8, 'little') + hashlib.sha256(program).digest())
            env['AETHER_DESKTOP_PROGRAM_PIN'] = str(pin)
        if loading:
            digest = work / 'digest.o'
            zig = shutil.which('zig')
            if not zig:
                raise SystemExit('desktop digest needs zig')
            run('digest', [zig, 'build-obj', owner / 'query_digest.zig',
                '-target', 'x86_64-freestanding-none', '-mcpu=baseline-sse-sse2',
                '-O', 'ReleaseSmall', '-fno-strip', '-fno-stack-check', '-fno-stack-protector',
                '--cache-dir', work / 'zig-cache', '--global-cache-dir', work / 'global-cache',
                '-femit-bin=' + str(digest)])
            extra_link = ['-Clink-arg=' + str(digest)]
        deps = ['-Ldependency=' + str(work)]
        for name, source in config['crates'](root, program=loading) + [
                ('owner_entry', owner / 'owner_entry.rs'),
                ('owner_region', owner / 'owner_region.rs')]:
            if visible and name == 'owner_runtime':
                source = owner / 'visible_owner.rs'
            obj = work / f'lib{name}.rlib'
            # The graphical peer has no filesystem service authority.
            crate_cfg = cfg
            if args.desktop_network and name.startswith('filesystem_'):
                crate_cfg = [item for flag in selected if flag != 'native_desktop_network'
                             for item in ('--cfg', flag)]
            run(name, [rust, '--edition=2024', '-Dwarnings', *crate_cfg,
                       '--target=x86_64-unknown-none', '-Cpanic=abort',
                       '-Copt-level=z', '-Cjump-tables=no', '-Ccodegen-units=1',
                       '-Crelocation-model=static', '--crate-type=lib',
                       '--crate-name=' + name, *deps, source, '-o', obj])
            deps += ['--extern', name + '=' + str(obj)]
        result = measure(root, work, rust, tools, run, deps, extra_link,
                         guarded_stack=True, extra_cfg=cfg, desktop_stack=True)
        if program is not None:
            result['program_sha256'] = hashlib.sha256(program).hexdigest()
            result['program_bytes'] = len(program)
            result['filesystem_loading'] = True
        if installed:
            result['installed'] = identities
            result['entry'] = args.desktop_entry or 'session'
        if args.stock_pair:
            result['entry'] = 'stock-pair'
        result['scope'] = 'Desktop Owner with native controls, cross-linked only.'
        print(json.dumps({k: result[k] for k in (
            'raw_sha256', 'code_bytes', 'code_budget', 'runtime_bytes', 'stack',
            'native_executed', *(['installed', 'entry'] if installed else []), *(['program_sha256', 'program_bytes', 'filesystem_loading'] if program is not None else []))}, sort_keys=True))
        if not (result['code_fits'] and result['resident_fits'] and
                result['stack']['status'] == 'pass'):
            failure = scratch / ('failure-' + str(time.time_ns()))
            failure.mkdir()
            raise SystemExit('desktop Owner exceeds ABI31 limits')
        if args.output:
            with args.output.open('xb') as output:
                output.write((work / 'owner.bin').read_bytes())


if __name__ == '__main__':
    main()
