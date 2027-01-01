#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Link the reviewed coreutils tr objects to the actual rescue providers."""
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

PINS = {
    'archive': 'a480198559733e9b3da999e90543ac6f888a2caa544d8d664c5a1f17e528e210',
    'sizes.json': '05c31a2ce231eca44f6afdc03dc9aeabed41b86f13356872404b27e9544edfe5',
    'coreutils-9.12/src/tr.o': '297613858427ea62b2d90d453203c22c619a296796ef3559e99309f5264f8f1b',
    'coreutils-9.12/src/libver.a': '3cf899283e396b09e4493045e59fa4bfdcb281a0540e8b14f662ac4d5b730157',
    'coreutils-9.12/lib/libcoreutils.a': 'bb90286a837701c64093f0967e197347b6b5bb570611ad392f5e9e3ea7c4e59a',
}
SDK = '80de91c4b35b7f778885595ac35b283842da8089a161a61f96cec41727878d46'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('reference', 'sdk', 'tools-lock', 'work'):
        p.add_argument('--' + name, type=Path, required=True)
    args = p.parse_args()
    work = args.work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build'):
        p.error('use a fresh private work directory under userland/build')
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir()
    report = dict(scope='actual rescue-provider target link; no native execution', source='coreutils 9.12',
                  original_archive=PINS['archive'], commands=[], input_objects={}, status='building')
    start = time.monotonic()

    def save():
        (work / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, cwd, env):
        if time.monotonic() - start >= 600:
            raise ValueError('rescue tr build exceeds 600 seconds')
        if sum(x.stat().st_size for x in work.rglob('*') if x.is_file()) > 1 << 30:
            raise ValueError('rescue tr build exceeds 1 GiB')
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
        reference = args.reference.resolve()
        inputs = work / 'inputs'
        inputs.mkdir()
        for name, digest in PINS.items():
            src = reference / name
            if src.is_symlink() or not stat.S_ISREG(src.stat().st_mode) or sha(src) != digest:
                raise ValueError('reviewed coreutils reference changed: ' + name)
            if name.endswith(('.o', '.a')):
                target = inputs / src.name
                target.write_bytes(src.read_bytes())
                if sha(target) != digest:
                    raise ValueError('copied object changed')
                report['input_objects'][target.name] = digest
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
                      entry_gate=sha(Path(__file__).with_name('rescue-tr-entry.h')))
        spec = importlib.util.spec_from_file_location('rescue_tr_source', ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py')
        r1 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r1)
        r1.BUILD, r1.SDK, r1.TOOLS = work, sdk, tools
        r1.LLVM, r1.LLD, r1.run = tools['clang'].parent, tools['lld'], run
        lib = sdk / 'stage/usr/lib'
        bound = r1._package_providers('rescue-tr', sdk / 'musl-1.2.6', work, lib, sdk / 'stage/usr/include',
                                      tool=True, mawk=False, query=True, package_import=True,
                                      development=True, rescue_tr=True)
        report['provider_flags'] = bound['flags']
        env = dict(PATH='/usr/bin:/bin', LC_ALL='C')
        binary = work / 'tr.elf'
        run([tools['lld'], '-static', '--no-undefined', '--gc-sections', '-z', 'noexecstack',
             *bound['wraps'], '-Map=' + str(work / 'tr.map'), lib / 'crt1.o', lib / 'crti.o',
             inputs / 'tr.o', inputs / 'libver.a', inputs / 'libcoreutils.a',
             *bound['objects'], inputs / 'libcoreutils.a', lib / 'libc.a', lib / 'crtn.o', '-o', binary], work, env)
        if run([tools['nm'], '--undefined-only', '--extern-only', binary], work, env).strip():
            raise ValueError('tr link has undefined symbols')
        code = run([tools['objdump'], '-d', '--no-show-raw-insn', binary], work, env).decode()
        if re.search(r'(?m)^\s*[0-9a-f]+:\s+(?:syscall|sysenter|int\s+\$0x80)\b', code):
            raise ValueError('tr contains a Linux syscall instruction')
        stripped = work / 'tr.stripped.elf'
        run([tools['objcopy'], '--strip-all', binary, stripped], work, env)
        if stripped.stat().st_size > 176 * 1024:
            raise ValueError('tr exceeds the 176 KiB executable ceiling')
        view = work / 'kernel-view'
        view.mkdir()
        for name in ('native_elf.zig', 'native_launch.zig', 'arch'):
            (view / name).symlink_to(ROOT / 'kernel' / name)
        (view / 'facade.zig').write_text('pub const elf=@import("native_elf.zig");\npub const launch=@import("native_launch.zig");\n')
        checker = work / 'check.zig'
        checker.write_text('''const std=@import("std");const K=@import("kernel");
pub fn main() !void {const image=try K.elf.parseApplication(@embedFile("tr.stripped.elf"));
try K.launch.layout(&image);const pages=try K.launch.backingPages(&image);
std.debug.print("{{\\"backing_pages\\":{d},\\"segments\\":{d},\\"stack_bytes\\":65536}}\\n",.{pages,image.count});}
''')
        geometry = run([tools['zig'], 'run', '-OReleaseSafe', '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
                        '--dep', 'kernel', '-Mroot=' + str(checker), '-Mkernel=' + str(view / 'facade.zig')], work, env)
        report.update(status='linked; native integration and review pending', bytes=stripped.stat().st_size,
                      sha256=sha(stripped), geometry=json.loads(geometry), undefined_symbols=[], linux_syscall_sites=0,
                      elapsed_seconds=time.monotonic() - start)
        save()
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        save()
        raise
    print(json.dumps({k: report[k] for k in ('status', 'bytes', 'sha256', 'geometry')}))


if __name__ == '__main__':
    import os
    os.umask(0o077)
    main()
