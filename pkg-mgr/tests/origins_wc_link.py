#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Opt-in offline standalone wc link rehearsal. Never execute the target."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import struct
import sys

import origins_wc as wc
import origins_wc_headers as h
from origins_wc import require

sys.path.insert(0, str(wc.PKG))
import origins_make_build as sdk_check
from bounded_tools import run_tool
import development_bundle as bundle


def retained(prior, pin):
    wc.physical(prior)
    wc.private(prior)
    meta = json.loads(wc.pinned(prior / 'headers.json', 16384, pin))
    record = json.loads(wc.pinned(prior / 'wc.json', 4096, meta['extraction_sha256']))
    root = Path(record['wrkdir'])
    require(root.parent == prior and record['archive_sha256'] == wc.ARCHIVE
            and record['tree_sha256'] == wc.TREE and record['preflight_sha256'] == wc.PREFLIGHT
            and meta['sdk_sha256'] == h.SDK and h.verify(root / 'source', meta) == meta,
            'wrong generator inputs')
    return root / 'source', meta


def runner(work, sdk):
    sandbox = h.tools()['sandbox']
    wc.pinned(h.PROFILE, 1024, '6c743eeb25a177b3761ceda3b205b93b02aa2a72b314bff603edc810ec4cd04a')
    prefix = [sandbox, '-D', 'SOURCE=' + str(work), '-D', 'TMP=' + str(work),
              '-D', 'SDK=' + str(sdk), '-f', str(h.PROFILE)]
    logs = work / 'logs'
    logs.mkdir()

    def run(argv, cwd, env=None):
        command = prefix + list(map(str, argv))
        env = dict(env or {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, HOME=str(work), TMPDIR=str(work))
        log = logs / f'{len(list(logs.iterdir())):03}.log'
        with (work / 'commands.jsonl').open('ab') as journal:
            journal.write(wc.encode(dict(argv=command, cwd=str(cwd), env=env, log=log.name)))
        data = run_tool(command, env, log, cwd=cwd)
        require(sum(p.lstat().st_size for p in work.parent.rglob('*')) <= 512 << 20,
                'scratch exceeds 512 MiB')
        return data
    return run


def geometry(run, tools, work):
    # Only this host program runs. Both targets are embedded data.
    view = work / 'kernel-view'
    view.mkdir()
    for name in ('native_elf.zig', 'native_launch.zig', 'arch'):
        (view / name).symlink_to(sdk_check.ROOT / 'kernel' / name)
    (view / 'facade.zig').write_text('pub const elf=@import("native_elf.zig");\n'
                                     'pub const launch=@import("native_launch.zig");\n')
    checker = work / 'check.zig'
    checker.write_text(r'''const std=@import("std");
const kernel=@import("kernel");
pub fn main() !void {
    inline for (.{ "wc.elf", "wc.stripped.elf" }) |file| {
        const image=try kernel.elf.parseApplication(@embedFile(file));
        try kernel.launch.layout(&image);
        const pages=try kernel.launch.backingPages(&image);
        std.debug.print("{{\"pages\":{d},\"segments\":{d}}}\n", .{pages,image.count});
    }
}
''')
    raw = run([tools['zig'], 'run', '-OReleaseSafe', '--cache-dir', work / 'cache',
               '--global-cache-dir', work / 'global', '--dep', 'kernel',
               '-Mroot=' + str(checker), '-Mkernel=' + str(view / 'facade.zig')], work)
    before, after = map(json.loads, raw.splitlines())
    require(before == after, 'loader geometry changed')
    return after


def check_strip(before, after):
    require(min(len(before), len(after)) >= 64 and before[:40] == after[:40]
            and before[48:58] == after[48:58], 'changed executable header')
    offset, = struct.unpack_from('<Q', before, 32)
    size, count = struct.unpack_from('<HH', before, 54)
    end = offset + size * count
    require(size == 56 and count and end <= min(len(before), len(after))
            and before[offset:end] == after[offset:end], 'changed program headers')
    for kind, _, start, _, _, length, _, _ in struct.iter_unpack('<IIQQQQQQ', before[offset:end]):
        if kind in (1, 7):
            stop = start + length
            require(stop <= min(len(before), len(after)), 'truncated segment')
            for pos in range(start, stop):
                if kind == 1 and (40 <= pos < 48 or 58 <= pos < 64):
                    continue
                require(before[pos] == after[pos], 'changed loaded bytes')


def check_symbols(undefined, defined, code, reloc):
    names = {row[0] for row in map(bytes.split, defined.splitlines())
             if len(row) >= 2 and row[1] in (b'T', b't')}
    require(not undefined.strip() and {b'_start', b'wc_main', b'__wrap_main'} <= names,
            'missing entry or unresolved symbols')
    require(re.search(rb'^\s*[0-9a-f]+:\s+\w', code, re.M)
            and not re.search(rb'^\s*[0-9a-f]+:\s+syscall\b', code, re.M), 'unexpected disassembly')
    require(reloc.strip() == b'There are no relocations in this file.', 'unexpected relocations')


def frame(members):
    size = bundle.HEADER.size + sum(map(len, members))
    require(size <= 100 * 1024, 'projected wc frame exceeds limit')
    return size


def providers(run, work, sdk, tools):
    spec = importlib.util.spec_from_file_location('r1_source', sdk_check.PROVIDERS)
    r1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r1)
    r1.BUILD, r1.SDK, r1.TOOLS = work, sdk, tools
    r1.LLVM, r1.LLD, r1.run = tools['clang'].parent, tools['lld'], run
    usr = sdk / 'stage/usr'
    return r1._package_providers('development-wc', sdk / 'musl-1.2.6', work,
                                 usr / 'lib', usr / 'include', tool=True, mawk=False,
                                 query=True, package_import=True, development=True)


def compile_wc(run, work, src, usr, tools):
    flags = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
             '-nostdinc', '-isystem', usr / 'include', '-Oz', '-ffreestanding', '-fno-builtin',
             '-fstack-protector-strong', '-ffunction-sections', '-fdata-sections', '-fstack-usage',
             '-funsigned-char', '-fno-strict-aliasing', '-Werror=implicit-function-declaration',
             '-Wno-pointer-sign', '-Wno-string-plus-int', '-Wno-invalid-source-encoding',
             f'-ffile-prefix-map={sdk_check.ROOT}=/src/aether',
             f'-ffile-prefix-map={work.parent}=/build/aether', '-I', src, '-DTOYBOX_VERSION="0.8.14"']
    table = work / 'table.c'
    table.write_bytes(h.TABLE)
    h.dispatch(run([*flags, '-E', '-P', table], src))
    objects = []
    for path in [src / 'main.c', src / 'toys/posix/wc.c', *sorted((src / 'lib').glob('*.c'))]:
        obj = work / f'{len(objects):02}-{path.stem}.o'
        run([*flags, '-c', path, '-o', obj], src)
        objects.append(obj)
    return objects


def identity(path):
    return dict(path=str(path), bytes=path.stat().st_size, sha256=h.sha(path.read_bytes()))


def build(args):
    require(not any(k in os.environ for k in ('AETHER_MAKE_RECIPES', 'AETHER_DEVELOPMENT_CC')),
            'unexpected provider overrides')
    old, meta = retained(args.prior, args.pin)
    tools = sdk_check.toolchain(args.lock, args.sdk)
    usr = h.sdk_inputs(args.sdk)
    lib = usr / 'lib'
    receipt = wc.extract(args.origins, args.archive, args.out)
    src = Path(json.loads(receipt)['wrkdir']) / 'source'
    gen = src / 'generated'
    gen.mkdir()
    for name, digest in h.HEADERS.items():
        (gen / name).write_bytes(wc.pinned(old / 'generated' / name, 1 << 20, digest))
    notice = wc.pinned(src / 'LICENSE', 666, bundle.WC_LICENSE)
    wc.pinned(wc.PKG / 'recipes/wc/LICENSE', 666, bundle.WC_LICENSE)
    work = args.out / 'link'
    wc.fresh(work)
    run = runner(work, args.sdk)
    objects = compile_wc(run, work, src, usr, tools)
    bound = providers(run, work, args.sdk, tools)
    inputs = [lib / 'crt1.o', lib / 'crti.o', *objects, *bound['objects'], lib / 'libc.a', lib / 'crtn.o']
    ordered = list(map(identity, inputs))
    binary, stripped, linkmap = work / 'wc.elf', work / 'wc.stripped.elf', work / 'target.map'
    run([tools['lld'], '-static', '--no-undefined', '--gc-sections', '-z', 'noexecstack',
         *bound['wraps'], '-Map=' + str(linkmap), *inputs, '-o', binary], work)
    require(b'wc_main' in linkmap.read_bytes(), 'missing wc link map')
    check_symbols(run([tools['nm'], '--undefined-only', '--extern-only', binary], work),
                  run([tools['nm'], '--defined-only', '--format=posix', binary], work),
                  run([tools['objdump'], '-d', '--no-show-raw-insn', '--x86-asm-syntax=intel', binary], work),
                  run([tools['readelf'], '-r', binary], work))
    run([tools['objcopy'], '--strip-all', binary, stripped], work)
    check_strip(binary.read_bytes(), stripped.read_bytes())
    layout = geometry(run, tools, work)
    # Compare only with the existing envelope size. Never emit its other builder's record.
    size = frame(bundle._wc_members(stripped.read_bytes(), sdk_check.TOOLS, notice))
    require(retained(args.prior, args.pin) == (old, meta) and h.headers(gen) == h.HEADERS
            and sdk_check.toolchain(args.lock, args.sdk) == tools and list(map(identity, inputs)) == ordered,
            'link input drift')
    result = wc.encode(dict(schema='pkg-mgr-wc-link-v1', status='link-only', source_authority='not-enrolled',
                            archive=wc.ARCHIVE, extraction=h.sha(receipt), headers=args.pin,
                            sdk=h.SDK, tools=sdk_check.TOOLS, musl=sdk_check.MUSL_TREE,
                            builder=identity(Path(__file__)), provider=identity(sdk_check.PROVIDERS),
                            profile='development-wc', flags=list(map(str, bound['flags'])), wraps=bound['wraps'],
                            inputs=ordered, link_map=identity(linkmap), commands=identity(work / 'commands.jsonl'),
                            executable=identity(binary), stripped=identity(stripped), geometry=layout,
                            projected_reference_bytes=size))
    pending = args.out / 'link.pending'
    with pending.open('xb') as stream:
        stream.write(result)
    pending.rename(args.out / 'link.json')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--approved-link-trial', action='store_true', required=True)
    for field in ('origins', 'archive', 'sdk', 'lock', 'prior', 'out'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--pin', required=True, help='independent SHA-256 of retained headers.json')
    os.umask(0o077)
    sys.stdout.buffer.write(build(parser.parse_args()))
