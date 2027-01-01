#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Link the fourteen reviewed rescue commands to the actual Aether providers."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import stat
import sys
import time

from build import ROOT, sha, run_tool

INPUTS = '612fbf038b20b11797207151c42fcfab6833366661d17d031d38f0ba575dc160'

SDK = '80de91c4b35b7f778885595ac35b283842da8089a161a61f96cec41727878d46'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('references', 'tr', 'sdk', 'tools-lock', 'work'):
        p.add_argument('--' + name, type=Path, required=True)
    profile = p.add_mutually_exclusive_group()
    profile.add_argument('--rescue-paths', action='store_true')
    profile.add_argument('--rescue-inspect', action='store_true')
    profile.add_argument('--rescue-names', action='store_true')
    profile.add_argument('--rescue-transform', action='store_true')
    profile.add_argument('--rescue-move', action='store_true')
    profile.add_argument('--rescue-select', action='store_true')
    profile.add_argument('--rescue-backup', action='store_true')
    profile.add_argument('--rescue-dirs', action='store_true')
    args = p.parse_args()
    args.rescue_select |= args.rescue_move
    args.rescue_backup |= args.rescue_select
    args.rescue_dirs |= args.rescue_backup
    args.rescue_transform |= args.rescue_dirs
    args.rescue_inspect |= args.rescue_transform
    work = args.work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build'):
        p.error('use a fresh private work directory under userland/build')
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir()
    report = dict(scope='actual rescue-provider target link; no native execution', source='reviewed rescue source providers', candidates={}, commands=[], input_objects={}, status='building')
    start = time.monotonic()

    def save():
        (work / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, cwd, env):
        if time.monotonic() - start >= 600:
            raise ValueError('rescue set build exceeds 600 seconds')
        if sum(x.stat().st_size for x in work.rglob('*') if x.is_file()) > 2 << 30:
            raise ValueError('rescue set build exceeds 2 GiB')
        argv = list(map(str, argv))
        log = f'{len(report["commands"]):03d}-{Path(argv[0]).name}.log'
        row = dict(argv=argv, cwd=str(cwd), log=log, status='running')
        report['commands'].append(row)
        save()
        try:
            output = run_tool(argv, dict(env, TMPDIR=str(work / 'tmp')), work / log,
                              timeout=180, limit=4 << 20, cwd=cwd)
        except BaseException:
            row['status'] = 'failed'
            save()
            raise
        row['status'] = 'passed'
        save()
        return output

    try:
        manifest = Path(__file__).with_name('rescue-set-inputs.json')
        if sha(manifest) != INPUTS:
            raise ValueError('rescue set input selection changed')
        selected = json.loads(manifest.read_text())
        base = args.references.resolve()
        if sha(base / 'cross-layout-fit1/layout.json') != selected['layout_sha256']:
            raise ValueError('reviewed cross layout changed')
        inputs = work / 'inputs'
        inputs.mkdir()
        for ref, pins in selected['references'].items():
            root = base / ('cross-' + ref)
            for name, digest in pins.items():
                src = root / name
                if src.is_symlink() or not stat.S_ISREG(src.stat().st_mode) or sha(src) != digest:
                    raise ValueError('reviewed reference changed: ' + ref + '/' + name)
                if name.endswith(('.o', '.a')):
                    target = inputs / ref / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(src.read_bytes())
                    if sha(target) != digest:
                        raise ValueError('copied reference changed')
                    report['input_objects'][ref + '/' + name] = digest
        if args.tr.is_symlink() or sha(args.tr) != selected['tr']['sha256'] or args.tr.stat().st_size != selected['tr']['bytes']:
            raise ValueError('qualified standalone tr changed')
        (work / 'tr.stripped.elf').write_bytes(args.tr.read_bytes())
        report['candidates']['tr'] = selected['tr']
        sdk = args.sdk.resolve()
        if sha(sdk / 'sdk.json') != SDK:
            raise ValueError('reviewed SDK receipt changed')
        for name, digest in json.loads((sdk / 'sdk.json').read_text())['members'].items():
            if sha(sdk / 'stage/usr' / name) != digest:
                raise ValueError('SDK member changed: ' + name)
        lock = json.loads(args.tools_lock.read_text())['tools']
        tools = {name: Path(lock[name]['path']) for name in ('clang', 'lld', 'ar', 'ranlib', 'nm', 'objdump', 'objcopy', 'zig')}
        if any(sha(path) != lock[name]['sha256'] for name, path in tools.items()):
            raise ValueError('tool identity changed')
        report.update(sdk=SDK, tools={name: lock[name] for name in tools}, builder=sha(Path(__file__)),
                      entry=sha(ROOT / 'userland/experiments/filesystem-service/fd-zsh-helper-entry.c'),
                      entry_gate=sha(ROOT / 'userland/experiments/filesystem-service/rescue-set.h'))
        spec = importlib.util.spec_from_file_location('rescue_tr_source', ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py')
        r1 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r1)
        r1.BUILD, r1.SDK, r1.TOOLS = work, sdk, tools
        r1.LLVM, r1.LLD, r1.run = tools['clang'].parent, tools['lld'], run
        lib = sdk / 'stage/usr/lib'
        bound = r1._package_providers('rescue-set', sdk / 'musl-1.2.6', work, lib, sdk / 'stage/usr/include',
                                      tool=True, mawk=False, query=True, package_import=True, development=True, rescue_set=True, rescue_paths=args.rescue_paths or args.rescue_names or args.rescue_inspect,
                                      rescue_names=args.rescue_names or args.rescue_inspect, rescue_inspect=args.rescue_inspect,
                                      rescue_transform=args.rescue_transform, rescue_dirs=args.rescue_dirs, rescue_backup=args.rescue_backup, rescue_select=args.rescue_select, rescue_move=args.rescue_move)
        report['provider_flags'] = bound['flags']
        providers = bound['objects']
        env = dict(PATH='/usr/bin:/bin', LC_ALL='C')
        view = work / 'kernel-view'
        view.mkdir()
        for name in ('native_elf.zig', 'native_launch.zig', 'arch'):
            (view / name).symlink_to(ROOT / 'kernel' / name)
        (view / 'facade.zig').write_text('pub const elf=@import("native_elf.zig");\npub const launch=@import("native_launch.zig");\n')
        for name, selection in selected['commands'].items():
            entry = work / (name + '-entry.o')
            run([tools['clang'], *bound['flags'], '-DAEFD_RESCUE_NAME="' + name + '"',
                 '-c', ROOT / 'userland/experiments/filesystem-service/fd-zsh-helper-entry.c', '-o', entry], work, env)
            objects = [arg if arg.startswith('-') else inputs / selection['reference'] / arg for arg in selection['objects']]
            binary = work / (name + '.elf')
            run([tools['lld'], '-static', '--no-undefined', '--gc-sections', '-z', 'noexecstack',
                 *bound['wraps'], '-Map=' + str(work / (name + '.map')), '-L' + str(lib), lib / 'crt1.o', lib / 'crti.o',
                 *objects, *providers, entry, lib / 'libc.a', lib / 'crtn.o', '-o', binary], work, env)
            if run([tools['nm'], '--undefined-only', '--extern-only', binary], work, env).strip():
                raise ValueError(name + ' has undefined symbols')
            code = run([tools['objdump'], '-d', '--no-show-raw-insn', binary], work, env).decode()
            if re.search(r'(?m)^\s*[0-9a-f]+:\s+(?:syscall|sysenter|int\s+\$0x80)\b', code):
                raise ValueError(name + ' contains a Linux syscall instruction')
            stripped = work / (name + '.stripped.elf')
            run([tools['objcopy'], '--strip-all', binary, stripped], work, env)
            checker = work / 'check.zig'
            checker.write_text('''const std=@import("std");const K=@import("kernel");
pub fn main() !void {const image=try K.elf.parseApplication(@embedFile("NAME.stripped.elf"));
try K.launch.layout(&image);const pages=try K.launch.backingPages(&image);
std.debug.print("{{\\"backing_pages\\":{d},\\"segments\\":{d},\\"stack_bytes\\":65536}}\\n",.{pages,image.count});}
'''.replace('NAME', name))
            geometry = run([tools['zig'], 'run', '-OReleaseSafe', '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
                            '--dep', 'kernel', '-Mroot=' + str(checker), '-Mkernel=' + str(view / 'facade.zig')], work, env)
            report['candidates'][name] = dict(bytes=stripped.stat().st_size, sha256=sha(stripped),
                                             geometry=json.loads(geometry), undefined_symbols=[], linux_syscall_sites=0)
            save()
            print(name, stripped.stat().st_size, sha(stripped), flush=True)
        report.update(status='linked; native integration and review pending', elapsed_seconds=time.monotonic() - start)
        save()
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        save()
        raise
    print(json.dumps(report['candidates']))


if __name__ == '__main__':
    import os
    os.umask(0o077)
    main()
