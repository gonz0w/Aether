#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build the seed or note sys-init Owner from tracked Rust source."""
import argparse
import hashlib
import json
import rescue_set as suite
import rescue_tr as tr_module
from pathlib import Path
import struct
import subprocess
import sys
import time

from bounded_tools import run_tool
import mawk_leaf_payload as mawk
import package_query_payload as query
import package_import_payload as package_import

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from owner_stack import inspect
INPUTS = {
    'terminfo': (1268, '512924dc4f0c9d70e6628d63615884aa93fad7d7fc7a9f62ba3536db24702dc1'),
    'probe': (3548, '15d1a20d584543555420effcdb28fac2ca1f188dc2e1a88684e86f177a017de3'),
}
CODE_LIMITS = {'seed': 81920, 'note': 90112, 'package-seed': 124 * 1024, 'package-cold': 124 * 1024,
               'hash-seed': 124 * 1024, 'hash-cold': 124 * 1024,
               'mawk-seed': 124 * 1024, 'mawk-cold': 124 * 1024}
CODE_LIMITS.update(dict.fromkeys(query.ROLES, 124 * 1024))
CODE_LIMITS.update(dict.fromkeys(package_import.ROLES, package_import.OWNER_CODE_CAP))
DEVELOPMENT = ('development', 'development-make', 'development-disk', 'development-choices', 'development-cc')
CODE_LIMITS.update(dict.fromkeys(DEVELOPMENT, package_import.OWNER_CODE_CAP))
CODE_LIMITS['development-cc'] = 168 * 1024
IMPORT_HOST_ROLE = 'import-fit'
BYTECOUNT = (42904, '9be898e042f8770aaf58fd93ce6e1d04acf9b4721e8acf31651634017f6870f7')
LINKER = """ENTRY(_start)
PHDRS { code PT_LOAD FLAGS(5); }
SECTIONS {
  . = 0x400000;
  .text : { KEEP(*(.text.entry)) *(.text .text.*) *(.rodata .rodata.*) *(.got .got.*) } :code
  .data : { *(.data .data.*) } :code
  .bss : { *(.bss .bss.*) *(COMMON) } :code
  /DISCARD/ : { *(.eh_frame*) *(.comment*) *(.note*) }
}
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_inputs(args):
    result = {}
    if args.role in DEVELOPMENT:
        term = args.terminfo.resolve(strict=True)
        if (term.stat().st_size, digest(term.read_bytes())) != INPUTS['terminfo']:
            raise ValueError('unexpected development terminal database')
        return {'terminfo': term}
    if args.role in package_import.ROLES:
        members = package_import.read_inputs(args.import_inputs)
        package_import.pack(args.role, members, pins=(args.import_descriptor_sha256, args.import_target_sha256))
        return {name: args.import_inputs / name for name in package_import.NAMES}
    if args.role in query.ROLES:
        members = query.read_inputs(args.query_inputs)
        query.pack(args.role, members)
        return {name: args.query_inputs / name for name in query.NAMES}
    if args.role.startswith('mawk-'):
        paths = [(args.mawk_inputs / name).resolve(strict=True) for name in mawk.INPUT_NAMES]
        if any(not path.is_file() or path.stat().st_size > limit for path, limit in
               zip(paths, (512, mawk.TOOL_BYTES_MAX, 3101, 1757, 4096, 4096))):
            raise ValueError('invalid package-state input size')
        mawk.pack(*(path.read_bytes() for path in paths))
        return dict(zip(('driver', 'tool', 'schema', 'view', 'record', 'database'), paths))
    if args.role.startswith('hash-'):
        for name in ('dirname', 'sha256sum'):
            path = getattr(args, name).resolve(strict=True)
            if not 0 < path.stat().st_size <= 98304:
                raise ValueError('hash tool exceeds the selected 96 KiB intake')
            result[name] = path
        return result
    pins = dict(probe=BYTECOUNT) if args.role.startswith('package-') else INPUTS
    for name, (length, checksum) in pins.items():
        path = getattr(args, name).resolve(strict=True)
        with path.open('rb') as stream:
            raw = stream.read(length + 1)
        if len(raw) != length or digest(raw) != checksum:
            raise ValueError(f'{name} does not match the qualified source payload')
        result[name] = path
    return result


def removal_input(args):
    path, pin = getattr(args, 'removal_request', None), getattr(args, 'removal_request_sha256', None)
    if path is None and pin is None:
        return None
    if args.role != 'import' or path is None or pin is None:
        raise ValueError('removal requires both request inputs and the import role')
    if getattr(args, 'host_tests', False) or getattr(args, 'runtime_host_tests', False):
        raise ValueError('removal is a dedicated target build')
    import removal_request
    data = removal_request.read(path, pin)
    members = package_import.read_inputs(args.import_inputs)
    if (digest(members[12]) != removal_request.RECORD or
            args.import_descriptor_sha256 != removal_request.DESCRIPTOR or
            args.import_target_sha256 != removal_request.TARGET):
        raise ValueError('removal requires the reviewed bytecount inputs')
    return data


def extract_rx(raw, limit):
    if raw[:7] != b'\x7fELF\x02\x01\x01' or len(raw) < 120:
        raise ValueError('expected ELF64 little-endian Owner')
    kind, machine, _, entry, phoff = struct.unpack_from('<HHIQQ', raw, 16)
    phentsize, phnum = struct.unpack_from('<HH', raw, 54)
    if (kind, machine, entry, phentsize, phnum) != (2, 62, 0x400000, 56, 1) or phoff + 56 > len(raw):
        raise ValueError('invalid Owner ELF or entry')
    kind, flags, offset, address, physical, size, memory, align = struct.unpack_from('<IIQQQQQQ', raw, phoff)
    if ((kind, flags, address, physical, align) != (1, 5, entry, entry, 4096)
            or size != memory or not 0 < size <= limit or offset % align or offset + size > len(raw)):
        raise ValueError('Owner RX mapping exceeds the selected role geometry')
    return raw[offset:offset + size]


def owner_rows(role, *, installed=False, visible=False, installed_identity=False):
    """One closed role selects existing crates; hash has its own Runtime body."""
    profiles = json.loads((HERE / 'r1-zsh-owner-profiles.json').read_text())
    shared = {row[0]: row for row in profiles['shared']}
    package = role.startswith('package-')
    mawk_leaf = role.startswith('mawk-')
    development = role in DEVELOPMENT
    if installed_identity and (role not in ('development', 'development-cc') or installed or visible):
        raise ValueError('installed identity requires a development Owner')
    if installed and role != 'development':
        raise ValueError('Installed Owner requires the interactive development service')
    import_role = development or role in (*package_import.ROLES, IMPORT_HOST_ROLE)
    query_role = role in query.ROLES or import_role
    cold = development or role.endswith('-cold') or role in query.ROLES[2:] or role in package_import.ROLES[3:] or role == IMPORT_HOST_ROLE
    hash_leaf = mawk_leaf or role.startswith('hash-') or query_role
    for row in profiles['roles']['seed' if package or hash_leaf else role]:
        name, source, edition, cfg, dependencies = shared[row] if isinstance(row, str) else row
        cfg = list(cfg)
        if hash_leaf:
            cfg = [option for option in cfg if not option.startswith('native_zsh_')]
            cfg.append('native_package_hash')
            if mawk_leaf:
                cfg.append('native_package_mawk')
            if query_role:
                cfg.append('native_package_query')
            if import_role:
                cfg.append('native_package_import')
            if cold:
                cfg.append('native_package_hash_cold')
            if name in ('filesystem_client', 'filesystem_readonly'):
                cfg.append('fs_package_hash')
                if import_role:
                    cfg.append('fs_package_import')
                    if role in (*package_import.ROLES[:4], 'import-run'):
                        cfg.append('fs_package_import_write')
                if mawk_leaf:
                    cfg.append('fs_package_mawk')
                if query_role:
                    cfg.append('fs_package_query')
                    if name == 'filesystem_readonly':
                        cfg.append('fs_file16')
                if cold:
                    cfg.append('fs_package_hash_cold')
            if name == 'filesystem_readonly':
                source = 'userland/experiments/filesystem-service/' + ('query-files.rs' if query_role else 'hash-readonly.rs')
            elif name == 'native_app_runtime':
                source = 'sys-init/prototypes/native-filesystem-session/hash_runtime.rs'
        elif package and (name in ('filesystem_readonly', 'native_app_runtime', 'owner_control') or not name):
            legacy = {'native_zsh_login_startup', 'native_zsh_home_redirection',
                      'native_zsh_operator', 'native_zsh_idle_exit'}
            cfg = [option for option in cfg if option not in legacy]
            cfg.extend(('native_zsh_cold_reopen', 'native_filesystem_runner', 'native_package_bytecount'))
            if role == 'package-cold':
                cfg.append('native_package_bytecount_cold')
        if development:
            cfg.append('native_development')
            if (role == 'development' or visible and role == 'development-cc') and not installed and name == 'native_app_runtime':
                cfg.append('native_base_development')
            if role == 'development-cc' and name in ('abi29_dispatch_core', 'fd_startup'):
                cfg.append('fs_development_cc')
            if installed and name == 'native_app_runtime':
                cfg.append('native_installed')
            if role in ('development-make', 'development-disk', 'development-choices', 'development-cc') and name in (
                    'filesystem_client', 'filesystem_readonly', 'native_app_runtime', 'owner_control', None):
                cfg.append('fs_development_make')
                if role in ('development-disk', 'development-choices'):
                    cfg.append('fs_development_disk')
                if role == 'development-choices':
                    cfg.append('fs_development_choices')
                if role == 'development-cc':
                    cfg.append('fs_development_cc')
            if name in ('filesystem_readonly', 'filesystem_client'):
                cfg.extend(('fs_development', 'fs_package_import_write'))
                if installed:
                    cfg.append('fs_installed_root')
            if name in ('native_app_runtime', 'owner_control', 'serial_tty'):
                cfg.extend(('native_tty_mode_probe','native_tty_signal_probe','native_tty_canonical_probe'))
        if visible and name in ('filesystem_client', 'filesystem_readonly', 'native_app_runtime'):
            cfg.append('fs_visible_roles')
        if installed_identity and name == 'filesystem_readonly':
            cfg.append('fs_installed_identity')
        yield name, source, edition, cfg, dependencies


def desktop_profile(args):
    return args.role == 'development' or (
        args.role == 'development-cc' and args.interactive and args.visible_roles
        and not args.candidate_wc)


def desktop_role_flags(args, name, cfg):
    if getattr(args, 'pinned_restart', False) and name in ('native_app_runtime', 'filesystem_readonly'):
        cfg = [*cfg, 'native_desktop_restart']
    # The combined serial file store also provisions the personal home path.
    personal = getattr(args, 'network_slate', False) or getattr(args, 'offline_slate', False)
    if name not in ('filesystem_client', 'native_app_runtime') and not (
            personal and name == 'filesystem_readonly'):
        return cfg
    if getattr(args, 'desktop_network', False):
        cfg = [*cfg, 'native_desktop_network']
    if personal:
        cfg = [*cfg, 'native_desktop_personal']
    return cfg


def build(args, *, installed=None):
    if installed is not None and args.role != 'development':
        raise ValueError('installed build requires the original three-row service')
    loss = getattr(args, 'engine_loss', False)
    restart = getattr(args, 'engine_restart', False)
    configured = getattr(args, 'serial_boot', False)
    terminal = getattr(args, 'with_terminal', False)
    desktop = getattr(args, 'with_desktop', False)
    rescue_tools = getattr(args, 'rescue_tools', False)
    tr = getattr(args, 'rescue_tr', None)
    rescue_set = getattr(args, 'rescue_set', False)
    paths = suite.selection(args)
    storage = getattr(args, 'rescue_storage', False)
    diskless = (rescue_set and not storage) or tr is not None or rescue_tools or getattr(args, 'rescue_diskless', False)
    rescue = diskless or getattr(args, 'rescue', False)
    if rescue and (args.role != 'development' or installed is not None or terminal or configured or restart or loss):
        raise ValueError('rescue requires the base development Owner')
    candidate = getattr(args, 'candidate_wc', False)
    if desktop and (not desktop_profile(args) or not terminal):
        raise ValueError('desktop requires the base or interactive compiler terminal Owner')
    if candidate and (args.role != 'development-cc' or not terminal):
        raise ValueError('candidate wc requires the combined compiler terminal')
    if terminal and (args.role not in ('development', 'development-cc') or (installed is not None and not desktop)
                     or loss or restart or configured or args.puff_archive or args.zpipe_archive):
        raise ValueError('terminal requires the base or compiler development Owner')
    if configured and (loss or args.role != 'development' or installed is not None):
        raise ValueError('serial boot requires the base development Owner')
    if restart and (loss or args.role != 'development' or installed is not None):
        raise ValueError('engine restart requires the base development test image')
    if loss and (args.role != 'development' or installed is not None):
        raise ValueError('engine loss requires the base development test image')
    identity = getattr(args, 'installed_identity', False)
    if identity and (args.role != 'development' or installed is not None or loss or restart
                     or configured or terminal or desktop or candidate or rescue):
        raise ValueError('installed identity requires the base development Owner')
    inputs = load_inputs(args)
    removal = removal_input(args)
    rustc, linker = (tool.resolve(strict=True) for tool in (args.rustc, args.linker))
    work = args.work.resolve()
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir()
    (work / 'owner.ld').write_text(LINKER)
    if not (args.role.startswith(('hash-', 'mawk-', 'query-')) or args.role in package_import.ROLES):
        for name, path in inputs.items():
            (work / name).write_bytes(path.read_bytes())
    environment = {
        'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work / 'tmp'),
        'AETHER_ZSH_TERMINFO': str(work / 'terminfo'),
        'AETHER_ZSH_FILE_EXEC_ELF': str(work / 'probe'),
    }
    if removal is not None:
        request = work / 'removal-request.bin'
        request.write_bytes(removal)
        pin = work / 'removal-request.sha256'
        pin.write_bytes(bytes.fromhex(args.removal_request_sha256))
        environment.update(AETHER_REMOVAL_REQUEST=str(request), AETHER_REMOVAL_DIGEST=str(pin))
    libraries = {}
    hash_leaf = args.role in DEVELOPMENT or args.role.startswith(('hash-', 'mawk-', 'query-')) or args.role in package_import.ROLES
    if args.role in (*query.ROLES, *package_import.ROLES, *DEVELOPMENT):
        if installed is not None:
            # Trusted caller supplies the same verified bundle and settings
            # used to build the engine. No separate package selection here.
            reference, settings = installed
            config = work / 'first-boot.bin'
            config.write_bytes(settings)
            environment['AETHER_FIRST_BOOT_FILE'] = str(config)
        elif rescue_set:
            reference = suite.reference(paths)
        elif tr is not None:
            reference = tr_module.read(tr)
        elif args.role in DEVELOPMENT:
            binary = args.probe.read_bytes()
            if not binary.startswith(b'\x7fELF') or len(binary) > 49152:
                raise ValueError('invalid bytecount application')
            sys.path.insert(0, str(ROOT / 'pkg-mgr'))
            import development_bundle
            fit = json.loads((args.wc_fit / 'receipt.json').read_bytes())
            wc = args.wc_fit / 'wc/wc.stripped.elf'
            if wc.stat().st_size > 100 * 1024 or fit.get('status') != 'linked; development bundle and guest checks required':
                raise ValueError('missing complete development wc fit')
            if args.role == 'development-cc':
                cc = args.cc_fit
                tools = digest(args.tools_lock.read_bytes())
                reference = development_bundle.pack_pair(binary, wc.read_bytes(), tools, fit, candidate_wc=candidate)
                reference += development_bundle.cc_frame(
                    (cc / 'cc.stripped.elf').read_bytes(), (cc / 'COPYING').read_bytes(),
                    (cc / 'runner.stripped.elf').read_bytes(), tools,
                    json.loads((cc / 'receipt.json').read_bytes()), fit)
            else:
                pair_fit = json.loads((args.pair_fit / 'receipt.json').read_bytes())
                pair = args.pair_fit / 'grep-cut/grep-cut.stripped.elf'
                if (pair.stat().st_size > 176 * 1024
                        or pair_fit.get('status') != 'linked; command grants and native checks required'
                        or pair_fit.get('sdk_receipt_sha256') != fit.get('sdk_receipt_sha256')
                        or pair_fit.get('sdk_stage_sha256') != fit.get('sdk_stage_sha256')):
                    raise ValueError('missing or mismatched development grep/cut fit')
                if getattr(args, 'visible_roles', False):
                    pair_fit = development_bundle.visible_pair_fit(pair_fit, args.pair_fit)
                pack = development_bundle.pack_rescue_tools if rescue_tools else development_bundle.pack_development
                reference = pack(
                    binary, wc.read_bytes(), digest(args.tools_lock.read_bytes()), fit,
                    pair.read_bytes(), pair_fit)
            if args.role in ('development-make', 'development-cc'):
                make = args.make_fit
                reference = development_bundle.pack_make(
                    reference, (make / 'make.stripped.elf').read_bytes(), (make / 'COPYING').read_bytes(),
                    digest(args.tools_lock.read_bytes()), json.loads((make / 'receipt.json').read_bytes()), fit,
                    cc=args.role == 'development-cc')
            if args.zpipe_archive:
                reference = development_bundle.pack_zpipe(reference, args.zpipe_archive)
            elif args.puff_archive:
                reference = development_bundle.pack_puff(reference, args.puff_archive)
        if args.role in DEVELOPMENT:
            (work / 'boot-data.bin').write_bytes(reference)
            pin = work / 'development.sha256'
            pin.write_bytes(hashlib.sha256(reference).digest())
            environment['AETHER_DEVELOPMENT_PIN'] = str(pin)
            freeze_choices(args, work, environment)
            phase = 8
        elif args.role in package_import.ROLES:
            reference, _ = package_import.pack(
                args.role, package_import.read_inputs(args.import_inputs),
                pins=(args.import_descriptor_sha256, args.import_target_sha256))
            phase = package_import.ROLES.index(args.role) + 1
        else:
            reference, _ = query.pack(args.role, query.read_inputs(args.query_inputs))
            phase = query.ROLES.index(args.role) + 1
        environment.update(AETHER_QUERY_REFERENCE_BYTES=str(len(reference)),
                           AETHER_QUERY_PHASE=str(phase))
        # Use the pinned Zig standard library's SHA-256 in this freestanding
        # Rust Owner. Build the scalar implementation for the existing CPU.
        digest_object = work / 'query-sha256.o'
        run_tool([str(args.zig.resolve(strict=True)), 'build-obj',
                  str(ROOT / 'sys-init/prototypes/native-filesystem-session/query_digest.zig'),
                  '-target', 'x86_64-freestanding-none', '-mcpu=baseline-sse-sse2',
                  '-O', 'ReleaseSmall', '-fno-strip', '-fno-stack-check', '-fno-stack-protector',
                  '--cache-dir', str(work / 'zig-cache'), '--global-cache-dir', str(work / 'global-cache'),
                  '-femit-bin=' + str(digest_object)], environment, work / 'digest.log', timeout=60, cwd=work)
    elif args.role.startswith('mawk-'):
        for name, path in inputs.items():
            environment['AETHER_PACKAGE_MAWK_' + name.upper() + '_BYTES'] = str(path.stat().st_size)
    elif hash_leaf:
        environment.update(AETHER_PACKAGE_HASH_DIRNAME_BYTES=str(inputs['dirname'].stat().st_size),
                           AETHER_PACKAGE_HASH_SHA256SUM_BYTES=str(inputs['sha256sum'].stat().st_size))
    for name, source, edition, cfg, dependencies in owner_rows(
            args.role, installed=installed is not None, visible=getattr(args, 'visible_roles', False),
            installed_identity=identity):
        output = work / (f'lib{name}.rlib' if name else 'owner.elf')
        argv = [str(rustc), '--edition=' + edition, '-Dwarnings', '-Dunsafe_op_in_unsafe_fn',
                '--target=x86_64-unknown-none', '-Cpanic=abort', '-Crelocation-model=static',
                '-Ccodegen-units=1', '-Cjump-tables=no', '-Ldependency=' + str(work),
                f'--remap-path-prefix={work}=/build/aether/owner',
                f'--remap-path-prefix={ROOT}=/src/aether']
        cfg = desktop_role_flags(args, name, cfg)
        if terminal and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg = [*cfg, 'native_development_terminal' if name == 'native_app_runtime' else 'fs_development_terminal']
            if name == 'filesystem_readonly' and getattr(args, 'candidate_wc', False):
                cfg.append('fs_candidate_wc')
        if getattr(args, 'with_desktop', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg = [*cfg, 'native_development_desktop' if name == 'native_app_runtime' else 'fs_development_desktop']
            if installed is not None and name == 'native_app_runtime':
                cfg.append('native_base_development')
        if configured and name == 'native_app_runtime':
            cfg = [*cfg, 'native_serial_boot']
        if restart and name == 'native_app_runtime':
            cfg = [*cfg, 'native_engine_restart']
        if (rescue_set or tr is not None) and name in ('native_app_runtime', 'filesystem_readonly', None):
            cfg = [*cfg, 'native_rescue_tools', 'native_rescue_set' if rescue_set else 'native_rescue_tr']
            if getattr(args, 'rescue_storage', False):
                cfg.append('native_rescue_storage')
                if args.rescue_paths:
                    cfg.append('native_rescue_paths')
                    if args.rescue_names:
                        cfg.append('native_rescue_names')
                    if args.rescue_inspect:
                        cfg.append('native_rescue_inspect')
                    if args.rescue_transform:
                        cfg.append('native_rescue_transform')
        if getattr(args, 'rescue_dirs', False) and name in ('filesystem_client', 'filesystem_readonly', 'native_app_runtime', None):
            cfg = [*cfg, 'native_rescue_dirs']
            if getattr(args, 'rescue_backup', False):
                cfg.append('native_rescue_backup')
                if getattr(args, 'rescue_select', False):
                    cfg.append('native_rescue_select')
                if getattr(args, 'rescue_move', False):
                    cfg.append('native_rescue_move')
        if rescue and name == 'native_app_runtime':
            cfg = [*cfg, 'native_rescue']
            if diskless:
                cfg.append('native_rescue_diskless')
                if args.rescue_tools:
                    cfg.append('native_rescue_tools')
        if loss and name == 'native_app_runtime':
            cfg = [*cfg, 'native_engine_loss']
        if removal is not None and name == 'native_app_runtime':
            cfg = [*cfg, 'native_package_removal']
        if getattr(args, 'interactive', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg.append('native_interactive')
        for option in cfg:
            argv.extend(('--cfg', option))
        for dep in dependencies:
            argv.extend(('--extern', f'{dep}={libraries[dep]}'))
        if name:
            # Size-optimize the desktop dependencies. Keep filesystem_client's
            # direct slice comparisons visible to the static stack checker.
            opt = 'z' if getattr(args, 'with_desktop', False) and name != 'filesystem_client' else '2'
            argv.extend(('-Copt-level=' + opt, '--crate-name=' + name, '--crate-type=rlib'))
            libraries[name] = output
        else:
            argv.extend(('-Copt-level=z', '-Clto=fat', '-Clinker=' + str(linker),
                         '-Clink-arg=--no-dynamic-linker', '-Clink-arg=-static',
                         '-Clink-arg=-T' + str(work / 'owner.ld'), '-Clink-arg=--gc-sections',
                         '-Clink-arg=-u_start'))
            if desktop and args.visible_roles and (
                    args.role == 'development' or getattr(args, 'offline_slate', False)):
                argv.append('-Cllvm-args=-enable-machine-outliner=always')
            if removal is not None:
                argv.append('-Clink-arg=-uAETHER_REMOVAL_REQUEST')
            if args.role in (*query.ROLES, *package_import.ROLES, *DEVELOPMENT):
                argv.append('-Clink-arg=' + str(digest_object))
        argv.extend((str(ROOT / source), '-o', str(output)))
        run_tool(argv, environment, work / f'{name or "owner"}.log', timeout=30, cwd=work)
    elf = work / 'owner.elf'
    image = extract_rx(elf.read_bytes(), CODE_LIMITS[args.role])
    disassembly = run_tool([str(args.objdump.resolve(strict=True)), '-d', '--no-show-raw-insn',
                            '--x86-asm-syntax=intel', str(elf)], environment,
                           work / 'stack.log', timeout=30, cwd=work)
    stack_bytes = package_import.OWNER_STACK_BYTES if args.role in (*package_import.ROLES, *DEVELOPMENT) else 12288
    stack = inspect(disassembly.decode('ascii'), elf=elf, stack_bytes=stack_bytes)
    layout = work / 'runtime-layout.rs'
    layout.write_text('''#![no_std]
type Runtime = native_app_runtime::Runtime<af07_transport::native::Native>;
#[used]
#[unsafe(no_mangle)]
#[unsafe(link_section = ".rodata.runtime_layout")]
pub static LAYOUT: [u64; 2] =
    [core::mem::size_of::<Runtime>() as u64, core::mem::align_of::<Runtime>() as u64];
''')
    layout_object, layout_bytes = work / 'layout.o', work / 'layout.bin'
    run_tool([str(rustc), '--edition=2024', '--target=x86_64-unknown-none',
              '--crate-type=lib', '--emit=obj', '-Cpanic=abort', '-Ldependency=' + str(work),
              '--extern', f'native_app_runtime={libraries["native_app_runtime"]}',
              '--extern', f'af07_transport={libraries["af07_transport"]}',
              str(layout), '-o', str(layout_object)], environment,
             work / 'layout.log', timeout=30, cwd=work)
    run_tool([str(args.objcopy.resolve(strict=True)),
              '--dump-section=.rodata.runtime_layout=' + str(layout_bytes),
              str(layout_object)], environment, work / 'layout-copy.log', timeout=30, cwd=work)
    runtime, alignment = struct.unpack('<QQ', layout_bytes.read_bytes())
    if not 0 < runtime <= (32768 if hash_leaf else 4096) or alignment != 8:
        raise ValueError('Owner Runtime layout exceeds its workspace')
    if configured:
        import serial_boot
        if serial_boot.START not in image:
            raise ValueError('missing serial boot Owner marker')
    if restart != (b'AETHER FS RESTART v=1\n' in image):
        raise ValueError('engine restart marker does not match Owner selection')
    if loss != (b'AETHER FS STOP\n' in image):
        raise ValueError('engine loss marker does not match Owner selection')
    if desktop != (b'AETHER DESKTOP CONSOLE v=1\n' in image):
        raise ValueError('desktop marker does not match Owner selection')
    (work / 'owner.bin').write_bytes(image)
    result = dict(role=args.role, owner_bytes=len(image), owner_sha256=digest(image),
                  runtime_bytes=runtime, runtime_alignment=alignment,
                  stack_bytes=stack['entry_stack_bytes'])
    if identity:
        result['installed_identity'] = True
    if hash_leaf:
        result.update(inputs={name: dict(path=str(path), bytes=path.stat().st_size,
                                        sha256=digest(path.read_bytes())) for name, path in inputs.items()},
                      owner_abi=32, runtime_region_bytes=32768, workspace_address=0x909000,
                      snapshot_address=0x910000, snapshot_bytes=mawk.TOOL_BYTES_MAX if args.role.startswith('mawk-') else 98304)
    if args.role in (*query.ROLES, *package_import.ROLES, *DEVELOPMENT):
        result.pop('snapshot_bytes')
        result.pop('snapshot_address')
        result.update(reference_sha256=digest(reference), reference_bytes=len(reference),
                      cache_addresses=([] if rescue_set else [0xb00000] if args.role in ('development-make', 'development-disk', 'development-choices', 'development-cc') else
                                       [0x9c0000] if args.role in ('import-run', *DEVELOPMENT) else
                                       [0x910000, 0x954000, 0x9a0000]
                                       if args.role in (*query.ROLES[2:], *package_import.ROLES[3:7]) else []))
    if args.role == 'development-disk':
        result.update(package_disk_address=0xa58000, package_disk_pages=82, package_disk_bytes=333312)
    if args.role == 'development-choices':
        result.update(package_disk_address=0xa58000, package_disk_pages=86, package_disk_bytes=352256,
                      make_choices_sha256=args.make_choices_sha256)
    if args.role in package_import.ROLES:
        result['package_import'] = package_import.describe(reference)
        result['owner_stack_mapping_bytes'] = stack_bytes
    if removal is not None:
        result.update(role='removal', removal_request_sha256=args.removal_request_sha256,
                      removal_from=removal[-2], removal_to=removal[-1])
    if terminal:
        result.update(role=args.role + '-terminal')
    if desktop:
        result.update(role=args.role + '-desktop')
    if restart:
        result.update(role='development-engine-restart')
    if rescue:
        result.update(role=paths if paths in suite.NAMED_MODES else suite.PATH_MODE if paths else suite.STORAGE_MODE if storage else suite.MODE if rescue_set else tr_module.MODE if tr is not None else 'development-rescue-tools' if rescue_tools else 'development-rescue-diskless' if diskless else 'development-rescue')
    if loss:
        result.update(role='development-engine-loss')
    if installed is not None:
        result.update(role='installed', first_boot_sha256=digest(settings))
        if desktop:
            result['desktop_console'] = True
    (work / 'owner.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
    return result


def check_query_files(args):
    """Run the real query/import client and digest against framed host fixtures."""
    work = args.work.resolve()
    work.mkdir(mode=0o700)
    deadline = time.monotonic() + 300
    def run(argv, environment, log, *, timeout, cwd):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('filesystem host check aggregate deadline')
        return run_tool(argv, environment, log, timeout=min(timeout, remaining),
                        limit=4 * 1024 * 1024, cwd=cwd)
    importing = args.role == IMPORT_HOST_ROLE
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=str(work))
    if not importing:
        # Size the structural ELF data at the target baseline. Actual execution
        # admission still consumes the matched target build and its receipts.
        members = [b'\x7fELF' + bytes(270264 - 4), b'pkg-mgr-fixture-v1\n', b'',
                   (ROOT / 'pkg-mgr/fixtures/native-bytecount-state/package.tsv').read_bytes(),
                   b'\x7fELF' + bytes(208088 - 4)]
        members.extend((ROOT / 'pkg-mgr/mk' / name).read_bytes() for name in query.NAMES[5:])
        (work / 'cold').write_bytes(query.pack('query-list', members)[0])
        for index, data in enumerate(members, start=1):
            (work / str(index)).write_bytes(data)
        env['AETHER_QUERY_TEST_DATA'] = str(work)
    run([str(args.zig.resolve(strict=True)), 'build-obj',
              str(ROOT / 'sys-init/prototypes/native-filesystem-session/query_digest.zig'),
              '-O', 'ReleaseSmall', '--cache-dir', str(work / 'cache'),
              '--global-cache-dir', str(work / 'global'), '-femit-bin=' + str(work / 'digest.o')],
             env, work / 'digest.log', timeout=60, cwd=work)
    for name, src, edition, flags, deps in owner_rows('import' if importing else 'query-list'):
        argv = [str(args.rustc.resolve(strict=True)), '--edition=' + edition, '-Dwarnings',
                '-Dunsafe_op_in_unsafe_fn', '-Ldependency=' + str(work), '--crate-name=' + name]
        for opt in flags:
            argv.extend(('--cfg', opt))
        for dep in deps:
            argv.extend(('--extern', dep + '=' + str(work / ('lib' + dep + '.rlib'))))
        if name == 'filesystem_readonly':
            argv += ['--test', '-Clink-arg=' + str(work / 'digest.o'), str(ROOT / src),
                     '-o', str(work / 'query-files-test')]
        else:
            argv += ['--crate-type=rlib', str(ROOT / src), '-o', str(work / ('lib' + name + '.rlib'))]
        run(argv, env, work / (name + '.log'), timeout=30, cwd=work)
        if name == 'filesystem_readonly':
            break
    output = run([str(work / 'query-files-test'), '--nocapture'],
                      env, work / 'result.log', timeout=30, cwd=work)
    required = (b'import_metadata_path_reuses_one_same_lease_receipt_and_closes_once ... ok' if importing else
                b'verify_disk_bytes_actual_directory_entries_and_disposable_scratch ... ok')
    if required not in output or b'0 failed' not in output:
        raise ValueError('cold filesystem fixture did not execute')
    print(output.decode())


def freeze_choices(args, work, environment):
    if args.role == 'development-choices':
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        import development_choices
        data = development_choices.pins(args.make_choices, args.make_choices_sha256)
        path = work / 'make-choices.bin'
        development_choices.write(path, data)
        environment['AETHER_MAKE_CHOICES'] = str(path)


def check_hash_runtime(args):
    """Actual host Runtime/ABI/control bodies; no target or storage qualification."""
    if args.role in DEVELOPMENT and (args.probe is None or args.probe.stat().st_size != 32):
        raise ValueError('development --runtime-host-tests requires --probe pointing to the raw 32-byte development.sha256')
    work = args.work.resolve()
    work.mkdir(mode=0o700)
    environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work)}
    libraries = {}
    deadline = time.monotonic() + 300
    def run(label, argv):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('hash host check aggregate deadline')
        return run_tool(argv, environment, work / (label + '.log'), timeout=min(180, remaining), cwd=work)
    if args.role in DEVELOPMENT:
        pin = args.probe
        if args.rescue_set or args.rescue_tr is not None:
            pin = work / 'development.sha256'
            reference = suite.reference(suite.selection(args)) if args.rescue_set else tr_module.read(args.rescue_tr)
            pin.write_bytes(hashlib.sha256(reference).digest())
        environment.update(AETHER_ZSH_TERMINFO=str(args.terminfo.resolve(strict=True)),
                           AETHER_DEVELOPMENT_PIN=str(pin.resolve(strict=True)))
        freeze_choices(args, work, environment)
    if args.installed_settings:
        environment['AETHER_FIRST_BOOT_FILE'] = str(args.installed_settings.resolve(strict=True))
        environment['AETHER_INSTALLED_LAUNCH'] = str(work / 'launch.bin')
    rows = list(owner_rows('import' if args.role == IMPORT_HOST_ROLE else args.role,
                           installed=args.installed_settings is not None, visible=args.visible_roles,
                           installed_identity=args.installed_identity))
    for name, source, edition, cfg, dependencies in rows:
        cfg = desktop_role_flags(args, name, cfg)
        if (args.rescue_set or args.rescue_tr is not None) and name in ('filesystem_readonly', 'native_app_runtime'):
            cfg = [*cfg, 'native_rescue_tools', 'native_rescue_set' if args.rescue_set else 'native_rescue_tr']
            if getattr(args, 'rescue_storage', False):
                cfg.append('native_rescue_storage')
                if args.rescue_paths:
                    cfg.append('native_rescue_paths')
                    if args.rescue_names:
                        cfg.append('native_rescue_names')
                    if args.rescue_inspect:
                        cfg.append('native_rescue_inspect')
                    if args.rescue_transform:
                        cfg.append('native_rescue_transform')
            if name == 'native_app_runtime':
                cfg.append('native_rescue')
                if args.rescue_diskless:
                    cfg.append('native_rescue_diskless')
        if getattr(args, 'rescue_dirs', False) and name in ('filesystem_client', 'filesystem_readonly', 'native_app_runtime', None):
            cfg = [*cfg, 'native_rescue_dirs']
            if getattr(args, 'rescue_backup', False):
                cfg.append('native_rescue_backup')
                if getattr(args, 'rescue_select', False):
                    cfg.append('native_rescue_select')
                if getattr(args, 'rescue_move', False):
                    cfg.append('native_rescue_move')
        if getattr(args, 'with_terminal', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg = [*cfg, 'native_development_terminal' if name == 'native_app_runtime' else 'fs_development_terminal']
            if name == 'filesystem_readonly' and getattr(args, 'candidate_wc', False):
                cfg.append('fs_candidate_wc')
        if getattr(args, 'with_desktop', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg = [*cfg, 'native_development_desktop' if name == 'native_app_runtime' else 'fs_development_desktop']
            if args.installed_settings and name == 'native_app_runtime':
                cfg.append('native_base_development')
        if name in (None, 'owner_entry'):
            continue
        output = work / ('lib' + name + '.rlib')
        argv = [str(args.rustc), '--edition=' + edition, '-Dwarnings', '-Dunsafe_op_in_unsafe_fn',
                '-Ldependency=' + str(work), '--crate-name=' + name, '--crate-type=rlib']
        if getattr(args, 'interactive', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg.append('native_interactive')
        for option in cfg:
            argv.extend(('--cfg', option))
        for dep in dependencies:
            argv.extend(('--extern', dep + '=' + str(libraries[dep])))
        argv.extend((str(ROOT / source), '-o', str(output)))
        run(name, argv)
        libraries[name] = output
    if args.role == 'development-cc':
        run('digest', [str(args.zig.resolve(strict=True)), 'build-obj',
                       str(ROOT / 'sys-init/prototypes/native-filesystem-session/query_digest.zig'),
                       '-O', 'ReleaseSmall', '--cache-dir', str(work / 'cache'),
                       '--global-cache-dir', str(work / 'global'), '-femit-bin=' + str(work / 'digest.o')])
    selections = ('native_app_runtime', 'owner_control')
    if args.role not in (*query.ROLES, IMPORT_HOST_ROLE):
        selections += ('owner_region',)
    if args.role in DEVELOPMENT:
        selections = ('native_app_runtime',) if args.installed_settings else (
            'native_app_runtime', 'filesystem_readonly', 'owner_control')
    if getattr(args, 'interactive', False):
        selections = ('native_app_runtime', 'filesystem_readonly', 'fork_streams') if args.role == 'development-cc' else ('native_app_runtime',)
    for name in selections:
        row = next(row for row in rows if row[0] == name)
        _, source, edition, cfg, dependencies = row
        cfg = desktop_role_flags(args, name, cfg)
        if (args.rescue_set or args.rescue_tr is not None) and name in ('filesystem_readonly', 'native_app_runtime'):
            cfg = [*cfg, 'native_rescue_tools', 'native_rescue_set' if args.rescue_set else 'native_rescue_tr']
            if getattr(args, 'rescue_storage', False):
                cfg.append('native_rescue_storage')
                if args.rescue_paths:
                    cfg.append('native_rescue_paths')
                    if args.rescue_names:
                        cfg.append('native_rescue_names')
                    if args.rescue_inspect:
                        cfg.append('native_rescue_inspect')
                    if args.rescue_transform:
                        cfg.append('native_rescue_transform')
        if getattr(args, 'rescue_dirs', False) and name in ('filesystem_client', 'filesystem_readonly', 'native_app_runtime', None):
            cfg = [*cfg, 'native_rescue_dirs']
            if getattr(args, 'rescue_backup', False):
                cfg.append('native_rescue_backup')
                if getattr(args, 'rescue_select', False):
                    cfg.append('native_rescue_select')
                if getattr(args, 'rescue_move', False):
                    cfg.append('native_rescue_move')
        if getattr(args, 'with_terminal', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg = [*cfg, 'native_development_terminal' if name == 'native_app_runtime' else 'fs_development_terminal']
            if name == 'filesystem_readonly' and getattr(args, 'candidate_wc', False):
                cfg.append('fs_candidate_wc')
        if getattr(args, 'with_desktop', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg = [*cfg, 'native_development_desktop' if name == 'native_app_runtime' else 'fs_development_desktop']
            if args.installed_settings and name == 'native_app_runtime':
                cfg.append('native_base_development')
        if getattr(args, 'interactive', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg.append('native_interactive')
        binary = work / (name + '-tests')
        # Compile the normal library above, then exercise the opt-in client
        # replacement path with controlled kernel replies in the test binary.
        if name == 'native_app_runtime' and 'native_base_development' in cfg and 'native_development_terminal' not in cfg:
            cfg = [*cfg, 'native_rescue' if args.rescue else 'native_engine_restart']
            if args.rescue_diskless:
                cfg.append('native_rescue_diskless')
                if args.rescue_tools:
                    cfg.append('native_rescue_tools')
        argv = [str(args.rustc), '--edition=' + edition, '-Dwarnings', '-Dunsafe_op_in_unsafe_fn',
                '-Ldependency=' + str(work), '--test']
        for option in cfg + (['owner_control_host_trap'] if name == 'owner_control' else []):
            argv.extend(('--cfg', option))
        for dep in dependencies:
            argv.extend(('--extern', dep + '=' + str(libraries[dep])))
        if name == 'filesystem_readonly' and args.role == 'development-cc':
            argv.append('-Clink-arg=' + str(work / 'digest.o'))
        if name == 'native_app_runtime' and args.role == IMPORT_HOST_ROLE:
            # Exercise the real Client retirement against the armed Namespace.
            argv.extend(('--extern', 'filesystem_client=' + str(libraries['filesystem_client'])))
        argv.extend((str(ROOT / source), '-o', str(binary)))
        run(name + '-tests-build', argv)
        options = []
        if name == 'native_app_runtime':
            options = ['query_tests::' if args.role in (*query.ROLES, IMPORT_HOST_ROLE) else
                       'mawk_' if args.role.startswith('mawk-') else 'hash_']
        if args.role in DEVELOPMENT:
            options = {'native_app_runtime': ['development'],
                       'filesystem_readonly': [],
                       'fork_streams': ['workstation'],
                       'owner_control': ['installed_cache_is_import_only_and_bounded']}[name]
        if getattr(args, 'interactive', False):
            if name == 'native_app_runtime':
                options = ['interactive_']
                if args.role == 'development-cc':
                    options.extend(('development_terminal::', 'development_containment_tests::'))
            elif name == 'filesystem_readonly':
                options = ['desktop_controls::', 'graphical_files_tests::']
        if args.installed_settings:
            options = ['installed', 'first_boot::']
        result = run(name + '-tests', [str(binary), *options, '--test-threads=1'])
        if name == 'fork_streams' and b'workstation_exhaustion_preserves_serial_recovery ... ok' not in result:
            raise ValueError('missing workstation serial recovery control')
        required = (b'interactive_runtime_uses_granted_elapsed_clock_and_retains_cleanup_reserve ... ok' if getattr(args, 'interactive', False) and name == 'native_app_runtime' else b'installed_' if args.installed_settings else
                    b'mode_grant_is_attached_only_to_original_shell_identity ... ok')
        if args.role in DEVELOPMENT and name == 'native_app_runtime' and (required not in result or b'0 failed' not in result):
            raise ValueError('development Runtime controls missing')
        if args.installed_settings and (work / 'launch.bin').stat().st_size != 1200:
            raise ValueError('Missing installed Zsh launch record')
        if args.role in DEVELOPMENT and (b'0 failed' not in result
                                         or b'running 0 tests' in result):
            raise ValueError('missing development controls for ' + name)
        if args.role in query.ROLES and name == 'native_app_runtime':
            required = b'query_namespace_directory_request_has_exact_transfer_and_one_request_credit ... ok'
            if required not in result or b'0 failed' not in result:
                raise ValueError('query namespace runtime control did not pass')
        print(result.decode('utf-8'), end='')


def check_package_files(args):
    if not args.role.startswith('package-'):
        raise ValueError('package host tests require a package role')
    work = args.work.resolve()
    work.mkdir(mode=0o700)
    environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
    profiles = json.loads((HERE / 'r1-zsh-owner-profiles.json').read_text())
    shared = {row[0]: row for row in profiles['shared']}
    libraries = {}
    for name in ('filesystem_metadata', 'filesystem_policy', 'filesystem_service', 'filesystem_client', 'abi29_dispatch_core', 'fd_startup', 'fork_streams', 'af07_transport'):
        row = shared[name] if name in shared else next(row for row in profiles['roles']['seed'] if not isinstance(row, str) and row[0] == name)
        _, source, edition, cfg, dependencies = row
        output = work / ('lib' + name + '.rlib')
        argv = [str(args.rustc), '--edition=' + edition, '-Dwarnings', '-Ldependency=' + str(work),
                '--crate-name=' + name, '--crate-type=rlib']
        if getattr(args, 'pinned_restart', False) and name == 'native_app_runtime':
            cfg.append('native_desktop_restart')
        if getattr(args, 'interactive', False) and name in ('native_app_runtime', 'filesystem_readonly'):
            cfg.append('native_interactive')
        for option in cfg:
            argv.extend(('--cfg', option))
        for dep in dependencies:
            argv.extend(('--extern', dep + '=' + str(libraries[dep])))
        argv.extend((str(ROOT / source), '-o', str(output)))
        run_tool(argv, environment, work / (name + '.log'), timeout=30, cwd=work)
        libraries[name] = output
    row = next(row for row in profiles['roles']['seed'] if not isinstance(row, str) and row[0] == 'filesystem_readonly')
    cfg = [option for option in row[3] if option not in {'native_zsh_operator', 'native_zsh_home_redirection', 'native_zsh_login_startup', 'native_zsh_idle_exit'}]
    cfg.extend(('native_zsh_cold_reopen', 'native_filesystem_runner', 'native_package_bytecount'))
    binary = work / 'package-files-tests'
    argv = [str(args.rustc), '--edition=2024', '-Dwarnings', '-Ldependency=' + str(work), '--test']
    for option in cfg:
        argv.extend(('--cfg', option))
    for name, library in libraries.items():
        argv.extend(('--extern', name + '=' + str(library)))
    argv.extend((str(ROOT / row[1]), '-o', str(binary)))
    run_tool(argv, environment, work / 'files-build.log', timeout=30, cwd=work)
    result = run_tool([str(binary), '--test-threads=1'], environment, work / 'files-tests.log', timeout=30, cwd=work)
    print(result.decode('utf-8'), end='')
    row = shared['owner_control']
    for package_cfg in (False, True):
        label = 'package-control' if package_cfg else 'default-control'
        binary = work / (label + '-tests')
        argv = [str(args.rustc), '--edition=2024', '-Dwarnings', '-Ldependency=' + str(work),
                '--test', '--cfg', 'owner_control_host_trap']
        for option in row[3] + (['native_package_bytecount'] if package_cfg else []):
            argv.extend(('--cfg', option))
        argv.extend(('--extern', 'af07_transport=' + str(libraries['af07_transport']),
                     str(ROOT / row[1]), '-o', str(binary)))
        run_tool(argv, environment, work / (label + '-build.log'), timeout=30, cwd=work)
        result = run_tool([str(binary), '--test-threads=1'], environment,
                          work / (label + '-tests.log'), timeout=30, cwd=work)
        print(result.decode('utf-8'), end='')
    binary = work / 'package-stream-tests'
    argv = [str(args.rustc), '--edition=2024', '-Dwarnings', '-Ldependency=' + str(work), '--test']
    for name in ('abi29_dispatch_core', 'fd_startup', 'fork_streams'):
        argv.extend(('--extern', name + '=' + str(libraries[name])))
    argv.extend((str(ROOT / 'sys-init/prototypes/native-filesystem-session/package_exec_streams.rs'), '-o', str(binary)))
    run_tool(argv, environment, work / 'streams-build.log', timeout=30, cwd=work)
    result = run_tool([str(binary), '--test-threads=1'], environment, work / 'streams-tests.log', timeout=30, cwd=work)
    print(result.decode('utf-8'), end='')



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=(*CODE_LIMITS, IMPORT_HOST_ROLE))
    parser.add_argument('--host-tests', action='store_true', help='run package Client/AF09 synthetic-storage controls')
    parser.add_argument('--runtime-host-tests', action='store_true',
                        help='run selected hash, mawk or query Runtime controls without a guest')
    parser.add_argument('--mawk-inputs', type=Path, help='directory containing the six package-state inputs')
    parser.add_argument('--query-inputs', type=Path)
    parser.add_argument('--import-inputs', type=Path)
    parser.add_argument('--import-descriptor-sha256')
    parser.add_argument('--import-target-sha256')
    parser.add_argument('--removal-request', type=Path)
    parser.add_argument('--removal-request-sha256')
    parser.add_argument('--zig', type=Path)
    parser.add_argument('--installed-settings', type=Path,
                        help='80-byte expected input for installed Runtime host controls only')
    trial = parser.add_mutually_exclusive_group()
    parser.add_argument('--serial-boot', action='store_true',
                        help='use the configured serial development lifecycle')
    parser.add_argument('--installed-identity', action='store_true',
                        help='report installed record sizes and digests during base development verification')
    parser.add_argument('--candidate-wc', action='store_true', help='require the combined candidate wc bundle')
    parser.add_argument('--interactive', action='store_true', help='use the approved interactive desktop lifecycle')
    parser.add_argument('--desktop-network', action='store_true')
    parser.add_argument('--network-slate', action='store_true', help='select the matched personal Slate configuration relay')
    parser.add_argument('--offline-slate', action='store_true', help='select the interactive offline R1 Slate configuration relay')
    parser.add_argument('--pinned-restart', action='store_true',
                        help='relay pinned diagnostic reads while both shells remain live')
    parser.add_argument('--visible-roles', action='store_true', help='relay AF09 role reads during the private desktop handoff')
    parser.add_argument('--with-desktop', action='store_true', help='enable the private foreground desktop request')
    trial.add_argument('--with-terminal', action='store_true', help='enable the framed development terminal')
    trial.add_argument('--engine-restart', action='store_true',
                       help='test only, restart the filesystem after Zsh exits')
    trial.add_argument('--rescue-move', action='store_true')
    trial.add_argument('--rescue-select', action='store_true')
    trial.add_argument('--rescue-backup', action='store_true')
    trial.add_argument('--rescue-dirs', action='store_true')
    trial.add_argument('--rescue-transform', action='store_true')
    trial.add_argument('--rescue-inspect', action='store_true')
    trial.add_argument('--rescue-names', action='store_true')
    trial.add_argument('--rescue-paths', action='store_true')
    trial.add_argument('--rescue-storage', action='store_true', help='bind rescue set with storage')
    trial.add_argument('--rescue-set', action='store_true', help='bind the kernel-held command set')
    trial.add_argument('--rescue-tr', type=Path, help='select the standalone pinned GNU tr ELF')
    trial.add_argument('--rescue-tools', action='store_true', help='select the diskless tools Owner')
    trial.add_argument('--rescue-diskless', action='store_true', help='boot rescue without a data disk')
    trial.add_argument('--rescue', action='store_true', help='select the rescue sh entry')
    trial.add_argument('--engine-loss', action='store_true',
                        help='test only, stop the ready filesystem before shell admission')
    parser.add_argument('--wc-fit', type=Path)
    tools = parser.add_mutually_exclusive_group()
    tools.add_argument('--pair-fit', type=Path)
    tools.add_argument('--cc-fit', type=Path)
    parser.add_argument('--make-fit', type=Path)
    parser.add_argument('--make-choices', type=Path)
    parser.add_argument('--make-choices-sha256')
    source_set = parser.add_mutually_exclusive_group()
    source_set.add_argument('--zpipe-archive', type=Path,
                            help='pinned zlib decoder archive; compiler image only')
    source_set.add_argument('--puff-archive', type=Path,
                        help='pinned zlib 1.3.2 source archive; compiler image only')
    parser.add_argument('--tools-lock', type=Path)
    for name in ('work', 'rustc', 'linker', 'terminfo', 'probe', 'objcopy', 'objdump', 'dirname', 'sha256sum'):
        parser.add_argument('--' + name, required=name in ('work', 'rustc'), type=Path)
    try:
        args = parser.parse_args()
        args.rescue_diskless |= args.rescue_set or args.rescue_tools or args.rescue_tr is not None
        args.rescue_select |= args.rescue_move
        args.rescue_backup |= args.rescue_select
        args.rescue_dirs |= args.rescue_backup
        args.rescue_transform |= args.rescue_dirs
        args.rescue_inspect |= args.rescue_transform
        args.rescue_names |= args.rescue_inspect
        args.rescue_paths |= args.rescue_names
        args.rescue_storage |= args.rescue_paths
        args.rescue_set |= args.rescue_storage
        args.rescue |= args.rescue_diskless or args.rescue_storage
        if (args.rescue_set or args.rescue_tr is not None) and (args.probe or args.wc_fit or args.pair_fit or args.make_fit or args.cc_fit):
            parser.error('standalone rescue cannot include development utilities')
        if args.pinned_restart and not (args.visible_roles and args.with_terminal
                and args.with_desktop and args.role == 'development'
                and not args.interactive and not args.desktop_network):
            parser.error('pinned restart requires the offline development desktop')
        if args.interactive and not (args.visible_roles and args.with_desktop and args.with_terminal):
            parser.error('--interactive requires --visible-roles --with-desktop --with-terminal')
        if args.installed_identity:
            expected = 'development-cc' if args.runtime_host_tests else 'development'
            if (args.role != expected or args.rescue or args.host_tests or args.installed_settings or args.with_terminal
                    or args.engine_loss or args.engine_restart or args.serial_boot or args.with_desktop):
                parser.error('--installed-identity requires the base development build or development-cc runtime host tests')
        if args.network_slate and not args.desktop_network:
            parser.error('--network-slate requires --desktop-network')
        if args.offline_slate and (args.desktop_network or args.network_slate or not (
                args.interactive and args.visible_roles and args.with_desktop
                and args.with_terminal and args.role == 'development-cc')):
            parser.error('--offline-slate requires the interactive visible compiler owner without networking')
        if args.desktop_network and not (args.interactive and args.visible_roles
                and args.role == 'development-cc'):
            parser.error('--desktop-network requires the interactive visible compiler owner')
        if args.visible_roles and (not args.with_desktop or args.installed_settings):
            parser.error('--visible-roles requires --with-desktop without installed settings')
        if args.with_desktop and (not desktop_profile(args) or not args.with_terminal or args.serial_boot):
            parser.error('--with-desktop requires base or interactive compiler development --with-terminal')
        if args.candidate_wc and (args.role != 'development-cc' or not args.with_terminal):
            parser.error('--candidate-wc requires development-cc --with-terminal')
        if args.with_terminal and (args.role not in ('development', 'development-cc') or args.serial_boot
                                   or args.host_tests or (args.installed_settings and not args.with_desktop) or args.puff_archive or args.zpipe_archive):
            parser.error('--with-terminal requires the base or compiler development Owner')
        if args.rescue and (args.role != 'development' or args.serial_boot or args.host_tests or args.installed_settings):
            parser.error('--rescue requires the base development Owner')
        if args.serial_boot and (args.role != 'development' or args.runtime_host_tests or args.host_tests or args.engine_loss):
            parser.error('--serial-boot requires a base development image build')
        if args.engine_restart and (args.role != 'development' or args.runtime_host_tests or args.host_tests):
            parser.error('--engine-restart requires a base development image build')
        if args.engine_loss and (args.role != 'development' or args.runtime_host_tests or args.host_tests):
            parser.error('--engine-loss requires a base development image build')
        removal_input(args)
        if any((arg is not None) != (args.role == 'development-choices')
               for arg in (args.make_choices, args.make_choices_sha256)):
            parser.error('provide both Make pin inputs only for development-choices')
        if args.zpipe_archive and (args.role != 'development-cc' or args.runtime_host_tests or args.host_tests):
            parser.error('--zpipe-archive is only for a compiler image build')
        if args.puff_archive and (args.role != 'development-cc' or args.runtime_host_tests or args.host_tests):
            parser.error('--puff-archive is only for a compiler image build')
        if not args.runtime_host_tests:
            if (args.role in ('development-make', 'development-cc')) != bool(args.make_fit):
                parser.error('--make-fit is required only for embedded Make and compiler images')
            if (args.role == 'development-cc') != bool(args.cc_fit):
                parser.error('--cc-fit is required only for the compiler image')
        if args.role == IMPORT_HOST_ROLE and not (args.runtime_host_tests or args.host_tests):
            parser.error('import-fit selects only Runtime or filesystem host controls')
        if args.installed_settings and (args.role != 'development' or not args.runtime_host_tests):
            parser.error('--installed-settings is only for development --runtime-host-tests')
        if args.runtime_host_tests:
            if args.role == 'development-cc' and args.zig is None:
                parser.error('--zig is required for the local package digest')
            if args.host_tests or not (args.role in (*query.ROLES, IMPORT_HOST_ROLE, *DEVELOPMENT) or args.role.startswith(('hash-', 'mawk-'))):
                parser.error('--runtime-host-tests selects one hash, mawk or query Runtime check')
            check_hash_runtime(args)
        elif args.host_tests:
            if args.role in (*query.ROLES, IMPORT_HOST_ROLE):
                if args.zig is None:
                    parser.error('--zig is required for the package query digest')
                check_query_files(args)
            elif args.role.startswith(('hash-', 'mawk-')):
                check_hash_runtime(args)
            else:
                check_package_files(args)
        else:
            required = ('linker', 'objcopy', 'objdump', 'dirname', 'sha256sum') if args.role.startswith('hash-') else ('linker', 'terminfo', 'probe', 'objcopy', 'objdump')
            if args.rescue_set or args.rescue_tr is not None:
                required = ('linker', 'terminfo', 'objcopy', 'objdump', 'zig', 'tools_lock')
            elif args.role in DEVELOPMENT:
                required = (*required, 'zig', 'tools_lock', 'wc_fit', 'cc_fit' if args.role == 'development-cc' else 'pair_fit')
            elif args.role in query.ROLES:
                required = ('linker', 'objcopy', 'objdump', 'zig', 'query_inputs')
            elif args.role in package_import.ROLES:
                required = ('linker', 'objcopy', 'objdump', 'zig', 'import_inputs',
                            'import_descriptor_sha256', 'import_target_sha256')
            elif args.role.startswith('mawk-'):
                required = ('linker', 'objcopy', 'objdump', 'mawk_inputs')
            for name in required:
                if getattr(args, name) is None:
                    parser.error('--' + name + ' is required for a target build')
            build(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Owner build failed: {error}\n')


if __name__ == '__main__':
    main()
