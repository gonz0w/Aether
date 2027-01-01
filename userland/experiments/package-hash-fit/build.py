#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Measure selected pinned Toybox commands with the existing Aether providers."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shlex
import re
import struct
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()



def apply_hash_patch(tree, run):
    """Only the selected builtin SHA source; archive and other applets stay exact."""
    source = tree / 'lib/hash.c'
    patch = HERE / 'sha256-read-error.patch'
    expected = dict(before_sha256='38dac9744df94223f789998eb103873d3831cd4d759381cf00895ebf7e90ff95', after_sha256='5909c0d8b76580dff7b5746b84c6635a7fb5d8003fe0fe9063c03d3d16dcc107', patch_sha256='9cf739236d2661b8e14e37da024b715b19d6eefca2668e7e9b41cea3dfbccb96')
    if sha(source) != expected['before_sha256'] or sha(patch) != expected['patch_sha256']:
        raise ValueError('selected SHA read-error patch input changed')
    patch_tool = Path('/usr/bin/patch')
    if sha(patch_tool) != '66cbc7f30b7bd9469e1b7297c8423e78d3e2af7ca81e6a9bfc1bd65e4cbd9ce7':
        raise ValueError('existing pinned patch utility changed')
    run([patch_tool, '-p1', '--batch', '--forward', '-i', patch], tree,
        {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    if sha(source) != expected['after_sha256']:
        raise ValueError('selected SHA read-error patch output changed')
    return expected


def apply_id_patch(tree, run):
    """Only the state-query no-operand numeric uid path skips passwd lookup."""
    source = tree / 'toys/posix/id.c'
    patch = HERE / 'id-numeric-uid.patch'
    expected = {'before_sha256': '7bf6f9e95190ca6c1724fd2e74c46fd633db4a94c91ff462fddc9e19fe6880a3', 'after_sha256': 'fab28f3d3db0fa5b8d127d63b8d8df8013c2f5841753b33260495b8bde83521f', 'patch_sha256': '5e1e4090df03e8c28f4f7649d72558efc38613643940f3886dc4e0d33cc5caad'}
    if sha(source) != expected['before_sha256'] or sha(patch) != expected['patch_sha256']:
        raise ValueError('selected numeric uid patch input changed')
    patch_tool = Path('/usr/bin/patch')
    if sha(patch_tool) != '66cbc7f30b7bd9469e1b7297c8423e78d3e2af7ca81e6a9bfc1bd65e4cbd9ce7':
        raise ValueError('existing pinned patch utility changed')
    run([patch_tool, '-p1', '--batch', '--forward', '-i', patch], tree,
        {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    if sha(source) != expected['after_sha256']:
        raise ValueError('selected numeric uid patch output changed')
    return expected


GREP_CUT = ('cut', 'grep')
RESCUE_TOOLS = ('[', 'basename', 'cat', 'dirname', 'echo', 'false', 'head', 'ln', 'mkdir', 'mktemp', 'printf', 'pwd', 'rmdir', 'test', 'true', 'wc')


LINE_PATCH = '15a45881354a030f3a9b5b7fe9c28f5a6a54ce20453cc9b51e0bdc2971db2462'
LINE_SOURCES = {
    'lib/lib.c': (
        'b01c3ff78efe2b7d3e9501949229e8088bbdf9d5fade3c2abaa7fc25fc316579',
        '9a70f75a17c3e039252e272252f080d1d2c26e9a4b7db6c663c2585b7e9e8540'),
    'toys/posix/grep.c': (
        'a4af55f98c96af7a83264ea1921f0f13eadeb1ca511577ab5e71861ef2955fc6',
        'fe629a74b356333c03d092f828041a700458ae43d1646d0b477c13b995d7ac29'),
}


def check_lines(tree, patched):
    for name, hashes in LINE_SOURCES.items():
        if sha(tree / name) != hashes[int(patched)]:
            raise ValueError('line-read source changed: ' + name)


def apply_line_patch(tree, candidate, run):
    data = candidate.read_bytes()
    if hashlib.sha256(data).hexdigest() != LINE_PATCH:
        raise ValueError('line-read patch input changed')
    check_lines(tree, patched=False)
    tool = Path('/usr/bin/patch')
    if sha(tool) != '66cbc7f30b7bd9469e1b7297c8423e78d3e2af7ca81e6a9bfc1bd65e4cbd9ce7':
        raise ValueError('existing pinned patch utility changed')
    checked = tree.parent / 'line-read.patch'
    with checked.open('xb') as output:
        output.write(data)
    run([tool, '-p1', '-F', '0', '-f', '-i', checked], tree,
        {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    check_lines(tree, patched=True)
    return dict(sha256=LINE_PATCH, tool_sha256=sha(tool), before_after=LINE_SOURCES)


def check_grep_cut(text):
    """Accept only the selected effective settings, including hidden defaults."""
    expected = {name: 'y' for name in (
        'TOYBOX', 'TOYBOX_HELP', 'TOYBOX_HELP_DASHDASH', 'TOYBOX_LSM_NONE',
        'TOYBOX_FORK', 'CUT', 'GREP')}
    expected.update(TOYBOX_UID_SYS='100', TOYBOX_UID_USR='500')
    disabled = {'EGREP', 'FGREP', 'TOYBOX_SUID', 'TOYBOX_LIBCRYPTO',
                'TOYBOX_LIBZ', 'TOYBOX_ZHELP'}
    seen = set()
    for line in text.splitlines():
        if line.startswith('# CONFIG_') and line.endswith(' is not set'):
            key = line[9:-11]
            value = None
        elif line.startswith('CONFIG_') and '=' in line:
            key, value = line[7:].split('=', 1)
        elif not line or (line.startswith('#') and not line.startswith('# CONFIG_')):
            continue
        else:
            raise ValueError('malformed grep/cut setting: ' + line)
        if key in seen or expected.get(key) != value:
            raise ValueError('unexpected grep/cut setting: ' + line)
        seen.add(key)
    if not (expected.keys() | disabled) <= seen:
        raise ValueError('missing grep/cut setting')


def check_rescue_tools(text):
    active = [line for line in text.splitlines() if line.startswith('CONFIG_') and line.endswith('=y')]
    expected = {'CONFIG_' + name.upper() + '=y' for name in RESCUE_TOOLS if name != '['}
    expected.update('CONFIG_' + name + '=y' for name in ('TEST_GLUE', 'TOYBOX', 'TOYBOX_FLOAT',
                    'TOYBOX_HELP', 'TOYBOX_HELP_DASHDASH', 'TOYBOX_LSM_NONE', 'TOYBOX_FORK'))
    if len(active) != len(set(active)) or set(active) != expected:
        raise ValueError('unexpected rescue applet configuration')


def check_table(effective, names):
    if effective != '\n'.join('APPLET(' + name + ')' for name in names):
        raise ValueError('unexpected effective applet table: ' + effective)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('sdk', 'archive', 'tools-lock', 'work'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--applet', choices=('dirname', 'sha256sum'), help='build only the affected provider')
    parser.add_argument('--profile', choices=('development-wc', 'development-grep-cut', 'bytecount', 'hash-leaf', 'state-query-fit', 'state-query', 'state-import'), default='bytecount',
                        help='closed provider binding or target-only package query multicall fit')
    parser.add_argument('--line-read-patch', type=Path, help='compare the pinned grep/cut correction only')
    parser.add_argument('--rescue-tools', action='store_true', help='restricted rescue applets in the development pair slot')
    parser.add_argument('--candidate-wc', action='store_true',
                        help='use the approved Debian Toybox source for development-wc only')
    args = parser.parse_args()
    development = args.profile == 'development-wc'
    if args.candidate_wc and not development:
        parser.error('candidate-wc requires development-wc')
    pair = args.profile == 'development-grep-cut'
    rescue_tools = args.rescue_tools
    if rescue_tools and (not pair or args.line_read_patch):
        parser.error('rescue-tools requires the unpatched development-grep-cut profile')
    if args.line_read_patch and not pair:
        parser.error('line-read comparison requires development-grep-cut')
    if (development or pair) and args.applet is not None:
        parser.error('development profiles have a fixed command selection')
    import_role = args.profile == 'state-import'
    multicall = args.profile in ('state-query-fit', 'state-query', 'state-import')
    if multicall and args.applet is not None:
        parser.error('state-query-fit measures the complete fixed multicall')
    work = args.work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build'):
        parser.error('work must be a fresh directory under userland/build')
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir()
    report = dict(scope='target build fit only; no native execution', commands=[], candidates={})

    def save():
        (work / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, cwd, env):
        argv = list(map(str, argv))
        label = f'{len(report["commands"]):03d}-{Path(argv[0]).name}'
        row = dict(argv=argv, cwd=str(cwd), log=label + '.log', status='running')
        report['commands'].append(row)
        save()
        try:
            result = run_tool(argv, dict(env, TMPDIR=str(work / 'tmp')), work / row['log'],
                              timeout=180, limit=4 * 1024 * 1024, cwd=cwd)
        except Exception:
            row['status'] = 'failed'
            save()
            raise
        row['status'] = 'passed'
        save()
        return result

    try:
        lock = json.loads(args.tools_lock.read_text())['tools']
        tools = {name: Path(lock[name]['path']) for name in ('clang', 'lld', 'ar', 'ranlib', 'nm', 'objdump', 'objcopy', 'zig')}
        for name, path in tools.items():
            if sha(path) != lock[name]['sha256']:
                raise ValueError('tool differs from supplied lock: ' + name)
        source_lock = 'candidate.lock.json' if args.candidate_wc else 'source.lock.json'
        source = json.loads((HERE.parent / 'toybox-reference' / source_lock).read_text())
        if sha(args.archive) != source['sha256']:
            raise ValueError('Toybox archive differs from source pin')
        gsed = json.loads((HERE.parent / 'toybox-reference/host-tools.lock.json').read_text())['gsed']
        if sha(Path(gsed['path'])) != gsed['sha256']:
            raise ValueError('generator sed differs from existing pin')
        sdk = args.sdk.resolve()
        sdk_receipt = json.loads((sdk / 'sdk.json').read_text())
        for name, expected in sdk_receipt['members'].items():
            if sha(sdk / 'stage/usr' / name) != expected:
                raise ValueError('guarded SDK changed: ' + name)
        report.update(source=source, tools={name: lock[name] for name in tools}, gsed=gsed,
                      sdk_receipt_sha256=sha(sdk / 'sdk.json'), sdk_stage_sha256=sdk_receipt['sdk_stage_sha256'],
                      consumer_sha256=sha(ROOT / 'pkg-mgr/mk/verify-metadata.sh'),
                      builder_sha256=sha(Path(__file__)))
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
        host_sdk = run(['/usr/bin/xcrun', '--show-sdk-path'], work, env).decode().splitlines()[-1]
        if not Path(host_sdk).is_dir():
            raise ValueError('host generator SDK path is unavailable')
        # Use the unchanged current helper builder, including its actual stdio,
        # process startup, FILE binding, finalizer and memory providers.
        spec = importlib.util.spec_from_file_location('r1_source', ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py')
        r1 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r1)
        r1.BUILD, r1.SDK, r1.TOOLS = work, sdk, tools
        r1.LLVM, r1.LLD, r1.run = tools['clang'].parent, tools['lld'], run
        report['provider_profile'] = args.profile
        if rescue_tools:
            report['rescue_tools'] = list(RESCUE_TOOLS)
        if development or pair:
            report['tools_sha256'] = sha(args.tools_lock)
            bound = r1._package_providers(args.profile, sdk / 'musl-1.2.6', work,
                                          sdk / 'stage/usr/lib', sdk / 'stage/usr/include',
                                          tool=True, mawk=False, query=True,
                                          package_import=True, development=True, rescue_tools=rescue_tools)
            provider, providers, wraps = bound['directory'], bound['objects'], bound['wraps']
            report['provider_flags'] = bound['flags']
        elif args.profile == 'state-query' or import_role:
            bound = r1.build_query_providers('query-tool', sdk / 'musl-1.2.6', work,
                                            sdk / 'stage/usr/lib', sdk / 'stage/usr/include',
                                            package_import=import_role)
            provider, providers, wraps = bound['directory'], bound['objects'], bound['wraps']
        elif args.profile in ('hash-leaf', 'state-query-fit'):
            bound = r1.build_hash_providers('hash-tool', sdk / 'musl-1.2.6', work,
                                           sdk / 'stage/usr/lib', sdk / 'stage/usr/include', tool=True)
            provider, providers, wraps = bound['directory'], bound['objects'], bound['wraps']
            report['provider_flags'] = bound['flags']
        else:
            profile = dict(filesystem=True, external=True, home_redirection=True, login_startup=True,
                           home_cwd=True, home_cwd_exec=True, operator_note=True)
            baseline = r1.build_helper_profile('provider-baseline', profile, sdk / 'musl-1.2.6', work,
                                              sdk / 'stage/usr/lib', sdk / 'stage/usr/include', bytecount=True)
            report['baseline'] = dict(bytes=baseline.stat().st_size, sha256=sha(baseline))
            provider = baseline.parent / 'providers'
            providers = sorted(provider.glob('*.o'))
            # The exact helper link lists _Fork separately; glob includes it once.
            wraps = ['--wrap=' + name for name in ('main', '_exit', '_Exit', 'getuid', 'geteuid',
                                                   'getgid', 'getegid', 'access', 'getcwd', 'chdir')]
        lib = sdk / 'stage/usr/lib'
        common = [str(tools['clang']), '--no-default-config', '--target=x86_64-linux-musl',
                  '-nostdinc', '-isystem', str(sdk / 'stage/usr/include'), '-Oz',
                  '-ffreestanding', '-fno-builtin', '-fstack-protector-strong',
                  '-ffunction-sections', '-fdata-sections', '-fstack-usage',
                  '-funsigned-char', '-fno-strict-aliasing', '-Werror=implicit-function-declaration',
                  '-Wno-pointer-sign', '-Wno-string-plus-int', '-Wno-invalid-source-encoding',
                  '-ffile-prefix-map=' + str(ROOT) + '=/src/aether',
                  '-ffile-prefix-map=' + str(work) + '=/build/aether']
        host = [str(tools['clang']), '--no-default-config', '--target=arm64-apple-macos',
                '-isysroot', host_sdk]
        hostcc = work / 'hostcc'
        hostcc.write_text('#!/bin/sh\nexec ' + shlex.join(host) + ' "$@"\n')
        hostcc.chmod(0o755)
        targetcc = work / 'targetcc'
        targetcc.write_text('#!/bin/sh\nexec ' + shlex.join(common) + ' "$@"\n')
        targetcc.chmod(0o755)
        view = work / 'kernel-view'
        view.mkdir()
        for name in ('native_elf.zig', 'native_launch.zig', 'arch'):
            (view / name).symlink_to(ROOT / 'kernel' / name)
        (view / 'facade.zig').write_text('pub const elf=@import("native_elf.zig");\n'
                                       'pub const launch=@import("native_launch.zig");\n')
        state_tools = ('cat', 'dirname', 'find', 'id', 'ls', 'mktemp', 'rm', 'sha256sum', 'sort')
        selected_applets = (args.applet,) if args.applet else ('dirname', 'sha256sum')
        if development:
            selected_applets = ('wc',)
        elif pair:
            selected_applets = ('grep-cut',)
            state_tools = RESCUE_TOOLS if rescue_tools else GREP_CUT
        elif multicall:
            selected_applets = ('state-import' if import_role else 'state-query',)
        if import_role:
            state_tools = tuple(sorted((*state_tools, 'basename', 'chmod', 'cmp', 'cp',
                                        'mkdir', 'mv', 'sed', 'stat', 'tr', 'wc')))
        for applet in selected_applets:
            case = work / applet
            case.mkdir()
            with tarfile.open(args.archive) as archive:
                archive.extractall(case, filter='data')
            tree = case / ('toybox-' + source['version'])
            if args.candidate_wc:
                notice = ROOT / 'pkg-mgr/recipes/wc/LICENSE'
                if (tree / 'LICENSE').read_bytes() != notice.read_bytes():
                    raise ValueError('candidate Toybox notice differs from the wc package')
            if args.line_read_patch:
                report['line_read_patch'] = apply_line_patch(tree, args.line_read_patch, run)
                report['source'] = dict(source, patches=[LINE_PATCH])
            if applet == 'sha256sum' or multicall:
                report['sha256_read_error_patch'] = apply_hash_patch(tree, run)
            if multicall:
                report['id_numeric_uid_patch'] = apply_id_patch(tree, run)
            config = (HERE.parent / 'toybox-reference/miniconfig-wc' if development
                      else HERE / ('miniconfig-' + applet))
            if development and sha(config) != '9bf90c55c72b9db6b0c048c5aabb6fc768bff889f8ba14a4f875e4483fa78eac':
                raise ValueError('standalone wc configuration changed')
            if rescue_tools:
                config = HERE / 'miniconfig-rescue-tools'
                if sha(config) != '99c6b4603ccf151718f86f783b40a67ff7df2419cc4bd49f75dbcafbdaa5bf23':
                    raise ValueError('rescue tools configuration changed')
            if pair:
                report['miniconfig_sha256'] = sha(config)
                if not rescue_tools and report['miniconfig_sha256'] != '931b6720a2a442a53ce6e3e5ba2739d02a109acbd8b05ab2c3d8fa2f80bd8e19':
                    raise ValueError('grep/cut configuration changed')
            selected = dict(env, CC=str(targetcc), HOSTCC=str(hostcc), CPUS='2',
                            SED=gsed['path'], VERSION=source['version'], NOSTRIP='1', NOBUILD='1',
                            KCONFIG_ALLCONFIG=str(config), KCONFIG_CONFIG='.config',
                            GENDIR='generated', UNSTRIPPED=str(case / 'generators'),
                            OUTNAME=str(case / 'not-built'), CFLAGS='',
                            LDOPTIMIZE='-Wl,--gc-sections', LDFLAGS='-static')
            run(['/bin/bash', 'scripts/genconfig.sh', '-n'], tree, selected)
            generated = tree / '.config'
            text = generated.read_text()
            # 0.8.15 honors miniconfig's disabled multiplexer during generation.
            anchor = '# CONFIG_TOYBOX is not set' if args.candidate_wc else 'CONFIG_TOYBOX=y'
            if text.splitlines().count(anchor) != 1:
                raise ValueError('standalone hidden TOYBOX anchor changed')
            if rescue_tools:
                check_rescue_tools(text)
            elif pair:
                check_grep_cut(text)
            elif not multicall and not args.candidate_wc:
                generated.write_text(text.replace('CONFIG_TOYBOX=y', '# CONFIG_TOYBOX is not set'))
            run(['/bin/bash', 'scripts/make.sh'], tree, selected)
            active = [line for line in generated.read_text().splitlines() if line.endswith('=y')]
            if rescue_tools:
                check_rescue_tools(generated.read_text())
            elif pair:
                check_grep_cut(generated.read_text())
            if development:
                required = {'CONFIG_WC=y', 'CONFIG_TOYBOX_FLOAT=y', 'CONFIG_TOYBOX_HELP=y',
                            'CONFIG_TOYBOX_HELP_DASHDASH=y'}
                if not required.issubset(active) or set(active) - required - {
                        'CONFIG_TOYBOX_FORK=y', 'CONFIG_TOYBOX_LSM_NONE=y'}:
                    raise ValueError('unexpected standalone wc settings')
            if 'CONFIG_TOYBOX_LIBCRYPTO=y' in active:
                raise ValueError('selected SHA patch requires the builtin hash implementation')
            names = ('toybox', ':', *state_tools) if rescue_tools else (('toybox', *state_tools) if multicall or pair else (applet,))
            allowed = tuple('CONFIG_' + name.upper() + '=' for name in names)
            hidden = ('CONFIG_TEST_GLUE=',) if rescue_tools else ()
            unexpected = [line for line in active if not line.startswith((*allowed, 'CONFIG_TOYBOX_', 'CONFIG_IS_', *hidden))]
            if unexpected:
                raise ValueError('unselected applets: ' + str(unexpected))
            # Preprocess the actual applet table, rather than infer selection.
            table = case / 'table.c'
            table.write_text('#include "generated/config.h"\n#define NEWTOY(name,...) APPLET(name)\n#define OLDTOY(name,...) APPLET(name)\n#include "generated/newtoys.h"\n')
            effective = run([*common, '-I' + str(tree), '-E', '-P', table], tree, env).decode().strip()
            check_table(effective, names)
            if pair:
                report['selection'] = dict(active_config=active, effective_table=effective,
                                           config_sha256=sha(generated))
                applet_sources = ([tree / 'toys/posix' / (name + '.c') for name in RESCUE_TOOLS if name not in ('[', 'mktemp')] + [tree / 'toys/lsb/mktemp.c']) if rescue_tools else [tree / 'toys/posix' / (name + '.c') for name in GREP_CUT]
            elif multicall:
                applet_sources = [*(tree / ('toys/posix/' + name + '.c') for name in
                                    ('cat', 'dirname', 'find', 'id', 'ls', 'rm', 'sort')),
                                  tree / 'toys/lsb/mktemp.c', tree / 'toys/lsb/md5sum.c']
                if import_role:
                    applet_sources.extend(tree / ('toys/posix/' + name + '.c') for name in
                                          ('basename', 'chmod', 'cmp', 'cp', 'mkdir', 'sed', 'wc'))
                    applet_sources.extend((tree / 'toys/other/stat.c', tree / 'toys/pending/tr.c'))
            elif development:
                applet_sources = [tree / 'toys/posix/wc.c']
            else:
                applet_sources = [tree / ('toys/posix/dirname.c' if applet == 'dirname' else 'toys/lsb/md5sum.c')]
            source_files = [tree / 'main.c', *applet_sources, *sorted((tree / 'lib').glob('*.c'))]
            objects = []
            for number, path in enumerate(source_files):
                obj = case / (f'{number:02d}-' + path.stem + '.o')
                run([*common, '-I' + str(tree), '-DTOYBOX_VERSION="' + source['version'] + '"', '-c', path, '-o', obj], tree, env)
                objects.append(obj)
            binary = case / (applet + '.elf')
            run([tools['lld'], '-static', '--no-undefined', '--gc-sections', '-z', 'noexecstack',
                 *wraps, '-Map=' + str(case / 'target.map'), lib / 'crt1.o', lib / 'crti.o',
                 *objects, *providers, lib / 'libc.a', lib / 'crtn.o', '-o', binary], case, env)
            checker = case / 'check.zig'
            checker.write_text('''const std=@import("std");
const kernel=@import("kernel");
pub fn main() !void {
    const image=try kernel.elf.parseApplication(@embedFile("APPLET.elf"));
    try kernel.launch.layout(&image);
    const pages=try kernel.launch.backingPages(&image);
    std.debug.print("{{\\"backing_pages\\":{d},\\"segments\\":{d},\\"stack_bytes\\":65536}}\\n", .{pages,image.count});
}
'''.replace('APPLET', applet))
            geometry = run([tools['zig'], 'run', '-OReleaseSafe', '--cache-dir', work / 'cache',
                            '--global-cache-dir', work / 'global', '--dep', 'kernel',
                            '-Mroot=' + str(checker), '-Mkernel=' + str(view / 'facade.zig')], case, env)
            undefined = run([tools['nm'], '--undefined-only', '--extern-only', binary], case, env).decode().strip()
            if undefined:
                raise ValueError('linked candidate has unresolved symbols: ' + undefined)
            imports = run([tools['nm'], '--undefined-only', *objects], case, env).decode()
            (case / 'object-imports.txt').write_text(imports)
            disassembly = run([tools['objdump'], '-d', '--no-show-raw-insn', '--x86-asm-syntax=intel', binary], case, env).decode()
            if re.search(r'^\s*[0-9a-f]+:\s+syscall\b', disassembly, re.M):
                raise ValueError('Linux syscall instruction in linked native candidate')
            symbols = run([tools['nm'], '--defined-only', '--format=posix', binary], case, env).decode()
            linked = {line.split()[0] for line in symbols.splitlines()
                      if len(line.split()) > 1 and line.split()[1] in ('t', 'T')}
            row = dict(bytes=binary.stat().st_size, sha256=sha(binary), active_config=active,
                       effective_table=effective, config_sha256=sha(generated),
                       geometry=json.loads(geometry), undefined_symbols=[], syscall_instruction_sites=0)
            frames = []
            for path in (*case.glob('*.su'), *provider.glob('*.su')):
                for line in path.read_text().splitlines():
                    identity, size, kind = line.split('\t')
                    name = identity.rsplit(':', 1)[-1]
                    if name in linked:
                        frames.append(dict(function=name, bytes=int(size), kind=kind))
            row['largest_linked_source_local_frames'] = sorted(frames, key=lambda item: item['bytes'], reverse=True)[:12]
            row['stack_limitations'] = 'Source local frames only; no complete musl/indirect-call stack or heap peak proof'
            stripped = case / (applet + '.stripped.elf')
            run([tools['objcopy'], '--strip-all', binary, stripped], case, env)
            before, after = binary.read_bytes(), stripped.read_bytes()
            offset = struct.unpack_from('<Q', before, 32)[0]
            count = struct.unpack_from('<H', before, 56)[0]
            changed = []
            for number in range(count):
                a = struct.unpack_from('<IIQQQQQQ', before, offset + number * 56)
                b = struct.unpack_from('<IIQQQQQQ', after, offset + number * 56)
                if a != b:
                    raise ValueError('strip changed a program header')
                if a[0] in (1, 7):
                    changes = [a[2] + i for i in range(a[5]) if before[a[2] + i] != after[a[2] + i]]
                    if a[0] == 7 and changes:
                        raise ValueError('strip changed TLS bytes')
                    changed.extend(changes)
            if any(at not in (*range(40, 48), *range(58, 64)) for at in changed):
                raise ValueError('strip changed loaded bytes outside section metadata in ELF header')
            checker.write_text(checker.read_text().replace(applet + '.elf', applet + '.stripped.elf'))
            stripped_geometry = run([tools['zig'], 'run', '-OReleaseSafe', '--cache-dir', work / 'cache',
                                     '--global-cache-dir', work / 'global', '--dep', 'kernel',
                                     '-Mroot=' + str(checker), '-Mkernel=' + str(view / 'facade.zig')], case, env)
            if json.loads(stripped_geometry) != row['geometry']:
                raise ValueError('strip changed actual parser geometry')
            row['stripped'] = dict(bytes=stripped.stat().st_size, sha256=sha(stripped),
                                   intake_48k_fits=stripped.stat().st_size <= 49152,
                                   intake_96k_fits=stripped.stat().st_size <= 98304,
                                   program_headers_identical=True, tls_bytes_identical=True,
                                   load_byte_changes_only_section_metadata_at=changed)
            if rescue_tools:
                if len(after) > 176 * 1024:
                    raise ValueError('rescue tools exceed the existing 176 KiB executable limit')
                row['shared_executable_bytes'] = len(after)
            elif pair:
                row['two_regular_files_bytes'] = len(GREP_CUT) * len(after)
            if rescue_tools:
                row['rescue_tools'] = list(RESCUE_TOOLS)
                row['entry_sha256'] = sha(HERE.parent / 'filesystem-service/fd-zsh-helper-entry.c')
                row['allowlist_sha256'] = sha(HERE / 'rescue-names.h')
            report['candidates'][applet] = row
            if development:
                sys.path.insert(0, str(ROOT / 'pkg-mgr'))
                import development_bundle as bundle
                members = bundle.wc_fit_members(after, report['tools_sha256'], report, candidate_wc=args.candidate_wc)
                (case / 'package.tsv').write_bytes(members[3])
                report['wc_package'] = dict(
                    member_sizes=list(map(len, members)),
                    envelope_bytes=bundle.HEADER.size + sum(map(len, members)),
                    record_sha256=sha(case / 'package.tsv'))
            save()
        if args.profile == 'hash-leaf' and any(
                not row['stripped']['intake_96k_fits'] for row in report['candidates'].values()):
            raise ValueError('matched hash tool exceeds the approved 96 KiB intake')
        report['status'] = {
            'development-grep-cut': 'linked; command grants and native checks required',
            'development-wc': 'linked; development bundle and guest checks required',
            'state-query-fit': 'linked; state query command authority and native APIs require integration',
            'state-query': 'linked; full package query workload requires matched native qualification',
            'state-import': 'linked; native import requires matched Owner and storage qualification',
            'hash-leaf': 'linked; matched hash bindings require native qualification',
            'bytecount': 'linked; native runtime unsupported by current package bindings',
        }[args.profile]
        save()
    except Exception as error:
        report['status'] = 'failed'
        report['error'] = type(error).__name__ + ': ' + str(error)
        save()
        raise
    print(json.dumps({name: dict(bytes=row['bytes'], stripped=row['stripped'],
                                     geometry=row['geometry']) for name, row in report['candidates'].items()}, indent=2))


if __name__ == '__main__':
    main()
