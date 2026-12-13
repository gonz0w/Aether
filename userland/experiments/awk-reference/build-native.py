#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build pinned mawk with the closed Aether package providers; never execute it."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import struct
import sys
import tarfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool

VERSION = 'mawk-1.3.4-20260302'
TOOLS = ('clang', 'lld', 'ar', 'ranlib', 'make', 'nm', 'objcopy', 'objdump', 'zig')
EPOCH = '1767225600'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identifiers(value, locations):
    for path, label in sorted(locations.items(), key=lambda row: -len(row[0])):
        value = value.replace(path, label)
    return value


def wrapper(common, linker, tail):
    return '''#!/bin/sh
link=yes
source=no
for arg do
  case "$arg" in -c|-E|-S|-M|-MM|--version|-V|-qversion|-version) link=no;; esac
  case "$arg" in *.c|*.o|*.s|*.S) source=yes;; esac
done
if [ "$source" = no ]; then link=no; fi
if [ "$link" = yes ]; then
  exec ''' + shlex.join(common + linker) + ' "$@" ' + shlex.join(tail) + '''
else
  exec ''' + shlex.join(common) + ''' "$@"
fi
'''


def ordered_providers(binding, work):
    objects = [Path(path).resolve() for path in binding['objects']]
    if not objects or len(objects) != len(set(objects)):
        raise ValueError('provider objects must be nonempty, ordered and unique')
    for path in objects:
        if not path.is_relative_to(work.resolve()):
            raise ValueError('provider object is outside this build')
        data = path.read_bytes()
        if data[:6] != b'\x7fELF\x02\x01' or len(data) < 20 or struct.unpack_from('<HH', data, 16) != (1, 62):
            raise ValueError('provider is not a real ELF64 x86_64 relocatable object')
    if sum(path.name == '_Fork.o' for path in objects) != 1:
        raise ValueError('provider closure must contain exactly one staged _Fork.o')
    return objects


def ordered_mawk_objects(makefile):
    text = makefile.read_text().replace('\\\n', ' ')
    rows = re.findall(r'(?m)^OBJS\s*=\s*(.*)$', text)
    if len(rows) != 1:
        raise ValueError('pinned mawk OBJS assignment changed')
    names = [word.replace('$o', '.o') for word in rows[0].split()]
    if not names or len(names) != len(set(names)) or any(not re.fullmatch(r'[a-z_]+\.o', word) for word in names):
        raise ValueError('unexpected mawk object expression')
    return [makefile.parent / name for name in names]


def elf_summary(data):
    if len(data) < 64 or data[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<HH', data, 16) != (2, 62):
        raise ValueError('mawk is not an ELF64 x86_64 executable')
    offset = struct.unpack_from('<Q', data, 32)[0]
    size, count = struct.unpack_from('<HH', data, 54)
    if size != 56 or not count or offset + size * count > len(data):
        raise ValueError('invalid ELF program headers')
    headers = [struct.unpack_from('<IIQQQQQQ', data, offset + i * size) for i in range(count)]
    loads = [row for row in headers if row[0] == 1]
    if not loads or any(row[0] in (2, 3) or (row[0] == 1 and row[1] & 3 == 3) for row in headers):
        raise ValueError('dynamic, interpreted or writable/executable target')
    if not any(row[0] == 0x6474e551 and not row[1] & 1 for row in headers):
        raise ValueError('missing non-executable stack declaration')
    return [dict(flags=row[1],vaddr=row[3],filesz=row[5],memsz=row[6],
                 pages=(row[3] + row[6] + 4095) // 4096 - row[3] // 4096) for row in loads]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'sdk', 'tools-lock', 'out-dir'):
        parser.add_argument('--' + name, type=Path, required=True)
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument('--query', action='store_true', help='bind the full package query file transport')
    profile.add_argument('--import', dest='package_import', action='store_true',
                         help='bind the selected native package import file transport')
    args = parser.parse_args()
    archive, sdk, output = args.archive.resolve(), args.sdk.resolve(), args.out_dir.resolve()
    if not output.is_relative_to(ROOT / 'userland/build') or output.exists():
        parser.error('out-dir must be fresh and beneath userland/build')
    pin = json.loads((HERE / 'source.lock.json').read_text())['mawk']
    if sha(archive) != pin['sha256']:
        raise ValueError('mawk archive differs from source.lock.json')
    lock = json.loads(args.tools_lock.read_text())['tools']
    tools = {name: Path(lock[name]['path']) for name in TOOLS}
    for name, path in tools.items():
        if sha(path) != lock[name]['sha256']:
            raise ValueError('tool differs from supplied lock: ' + name)
    sdk_record = json.loads((sdk / 'sdk.json').read_text())
    for name, expected in sdk_record['members'].items():
        if sha(sdk / 'stage/usr' / name) != expected:
            raise ValueError('guarded SDK member changed: ' + name)
    provider_source = ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py'
    spec = importlib.util.spec_from_file_location('mawk_providers', provider_source)
    providers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(providers)
    if not hasattr(providers, 'build_mawk_providers'):
        raise ValueError('matching closed mawk provider selector is unavailable')
    if sdk_record['source_sha256'] != providers.MUSL_ARCHIVE_SHA256:
        raise ValueError('provider musl source and guarded SDK differ')
    output.mkdir(parents=True, mode=0o700)
    work, logs = output / 'work', output / 'logs'
    work.mkdir()
    logs.mkdir()
    (work / 'tmp').mkdir()
    locations = {str(output): '$OUT', str(sdk): '$SDK', str(ROOT): '$ROOT', str(archive): '$SOURCE'}
    report = dict(scope='Aether target build and loader fit only; no native execution or admission',
                  status='building', source=pin, builder_sha256=sha(Path(__file__)),
                  provider_builder_sha256=sha(provider_source), tools={name: lock[name] for name in TOOLS},
                  sdk_receipt_sha256=sha(sdk / 'sdk.json'), sdk_stage_sha256=sdk_record['sdk_stage_sha256'],
                  locations={label: path for path,label in locations.items()}, commands=[])
    started = time.monotonic()
    environment = dict(PATH=str(tools['clang'].parent) + ':/usr/bin:/bin', LC_ALL='C', TZ='UTC', SOURCE_DATE_EPOCH=EPOCH)

    def save():
        (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, cwd, env):
        argv = list(map(str, argv))
        remaining = 300 - (time.monotonic() - started)
        if remaining <= 0:
            raise TimeoutError('300-second build aggregate exhausted')
        log = logs / f'{len(report["commands"]):03d}-{Path(argv[0]).name}.log'
        selected_env = dict(env,TMPDIR=str(work / 'tmp'))
        row = dict(argv=[identifiers(arg,locations) for arg in argv],
                   cwd=identifiers(str(cwd),locations), environment={key:identifiers(value,locations) for key,value in selected_env.items()},
                   log=str(log.relative_to(output)), status='running')
        inputs = [Path(arg) if Path(arg).is_absolute() else Path(cwd) / arg for arg in argv
                  if not arg.startswith('-') and Path(arg).suffix in ('.c','.h','.s','.S','.o','.a','.ld')]
        row['inputs'] = {identifiers(str(path),locations):sha(path) for path in inputs if path.is_file()}
        report['commands'].append(row)
        save()
        def retain(raw):
            row.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            if len(raw) > 1024 * 1024:
                log.write_bytes(raw[-1024 * 1024:])
                row['retained'] = 'last 1 MiB; captured hash/size above'

        try:
            raw = run_tool(argv,selected_env,log,
                           timeout=min(180,remaining),limit=4 * 1024 * 1024,cwd=cwd)
        except BaseException:
            row['status'] = 'failed'
            if log.exists():
                retain(log.read_bytes())
            save()
            raise
        row['status'] = 'passed'
        retain(raw)
        save()
        return raw

    try:
        providers.BUILD,providers.SDK,providers.TOOLS = output,sdk,tools
        providers.LLVM,providers.LLD,providers.run = tools['clang'].parent,tools['lld'],run
        lib,inc = sdk / 'stage/usr/lib',sdk / 'stage/usr/include'
        if args.query or args.package_import:
            selector = 'build_query_providers'
            label = 'mawk-import' if args.package_import else 'mawk-query'
            bound = providers.build_query_providers(
                label, sdk / 'musl-1.2.6', work, lib, inc, package_import=args.package_import)
        else:
            selector = 'build_mawk_providers'
            bound = providers.build_mawk_providers('mawk', sdk / 'musl-1.2.6', work, lib, inc)
        objects = ordered_providers(bound,work)
        report['provider'] = dict(selector=selector,
                                flags=[identifiers(flag,locations) for flag in bound['flags']],wraps=bound['wraps'],
                                objects=[dict(id=str(path.relative_to(output)),sha256=sha(path)) for path in objects])
        providers.extract(archive,work / 'src')
        tree = work / 'src' / VERSION
        # Preserve release timestamps so make does not regenerate the parser
        # with an unrelated host yacc. The two normal table generators remain.
        with tarfile.open(archive) as source:
            original_c = {}
            for member in source.getmembers():
                if member.isfile():
                    path = work / 'src' / member.name
                    os.utime(path,(member.mtime,member.mtime))
                    if path.suffix == '.c':
                        original_c[str(path.relative_to(tree))] = sha(path)
        common = [str(tools['clang']),'--no-default-config','--target=x86_64-linux-musl',
                  '--sysroot=' + str(sdk / 'empty-root'),'-ffreestanding','-fno-builtin','-nostdinc','-isystem',str(inc)]
        common += ['-ffile-prefix-map=' + path + '=' + label for path,label in
                   ((str(ROOT),'/src/aether'),(str(output),'/build/aether'),(str(sdk),'/sdk/aether'))]
        linker = ['--ld-path=' + str(tools['lld']),'-nostdlib','-static','-Wl,--no-undefined,-z,noexecstack,--gc-sections',
                  *('-Wl,' + flag for flag in bound['wraps']),'-L' + str(lib),str(lib / 'crt1.o'),str(lib / 'crti.o')]
        targetcc = work / 'targetcc'
        targetcc.write_text(wrapper(common,linker,[*map(str,objects),str(lib / 'libc.a'),str(lib / 'crtn.o')]))
        targetcc.chmod(0o700)
        host_sdk = run(['/usr/bin/xcrun','--show-sdk-path'],work,environment).decode().strip().splitlines()[-1]
        hostcc = work / 'hostcc'
        hostcc.write_text('#!/bin/sh\nexec ' + shlex.join([str(tools['clang']),'--no-default-config',
                          '--target=arm64-apple-macos','-isysroot',host_sdk]) + ' "$@"\n')
        hostcc.chmod(0o700)
        env = dict(environment,CC=str(targetcc),BUILD_CC=str(hostcc),
                   CFLAGS='-std=c17 -Oz -fstack-protector-strong -ffunction-sections -fdata-sections -fstack-usage',
                   AR=str(tools['ar']),RANLIB=str(tools['ranlib']),CONFIG_SITE='/dev/null')
        run([targetcc,'-std=c17','-Wall','-Wextra','-Werror',HERE / 'math-probe.c','-o',work / 'math-probe.elf'],tree,env)
        report['math_probe'] = dict(source_sha256=sha(HERE / 'math-probe.c'),
                                    executable_sha256=sha(work / 'math-probe.elf'),executed=False)
        env.update(ac_cv_func_isnan='yes',ac_cv_func_isinf='yes')
        run(['/bin/sh','configure','--build=aarch64-apple-darwin','--host=x86_64-linux-musl',
             '--with-build-cc=' + str(hostcc)],tree,env)
        run([tools['make'],'-j2','mawk','BUILD_CC=' + str(hostcc)],tree,env)
        if any(sha(tree / name) != expected for name,expected in original_c.items()):
            raise ValueError('upstream mawk C source changed during build')
        report['upstream_c'] = original_c
        mawk_objects = ordered_mawk_objects(tree / 'Makefile')
        ordered_providers(dict(objects=[*mawk_objects,*objects]),work)
        report['mawk_objects'] = [dict(id=str(path.relative_to(output)),sha256=sha(path)) for path in mawk_objects]
        report['makefile_sha256'] = sha(tree / 'Makefile')
        report['config_sha256'] = sha(tree / 'config.h')
        shutil.copyfile(tree / 'config.h',output / 'config.h')
        binary = tree / 'mawk'
        report['unstripped'] = dict(bytes=binary.stat().st_size,sha256=sha(binary))
        if run([tools['nm'],'--undefined-only','--extern-only',binary],tree,environment).strip():
            raise ValueError('mawk has undefined external symbols')
        run([tools['objcopy'],'--strip-all',binary,output / 'mawk.elf'],tree,environment)
        report['load_segments'] = elf_summary((output / 'mawk.elf').read_bytes())
        disassembly = run([tools['objdump'],'-d','--no-show-raw-insn',output / 'mawk.elf'],work,environment).decode()
        if re.search(r'(?m)^\s*[0-9a-f]+:\s+(?:syscall|sysenter)\b',disassembly):
            raise ValueError('Linux syscall instruction in Aether executable')
        view = work / 'kernel-view'
        view.mkdir()
        for name in ('native_elf.zig','native_launch.zig','arch'):
            (view / name).symlink_to(ROOT / 'kernel' / name)
        (view / 'facade.zig').write_text('pub const elf=@import("native_elf.zig");\npub const launch=@import("native_launch.zig");\n')
        report['geometry_sources'] = {str(path.relative_to(ROOT)):sha(path)
                                      for path in (ROOT / 'kernel/native_elf.zig',ROOT / 'kernel/native_launch.zig')}
        checker = output / 'geometry.zig'
        checker.write_text('''const std=@import("std");
const kernel=@import("kernel");
pub fn main() !void {
 const image=try kernel.elf.parseApplication(@embedFile("mawk.elf"));
 try kernel.launch.layout(&image);
 const pages=try kernel.launch.backingPages(&image);
 std.debug.print("{{\\"backing_pages\\":{d},\\"segments\\":{d}}}\\n", .{pages,image.count});
}
''')
        geometry = run([tools['zig'],'run','-OReleaseSafe','--cache-dir',work / 'cache','--global-cache-dir',work / 'global',
                        '--dep','kernel','-Mroot=' + str(checker),'-Mkernel=' + str(view / 'facade.zig')],output,environment)
        report['geometry'] = json.loads(geometry.decode())
        report['artifact'] = dict(id='mawk.elf',bytes=(output / 'mawk.elf').stat().st_size,sha256=sha(output / 'mawk.elf'))
        if sha(provider_source) != report['provider_builder_sha256']:
            raise ValueError('provider builder changed during this build')
        for name,expected in sdk_record['members'].items():
            if sha(sdk / 'stage/usr' / name) != expected:
                raise ValueError('guarded SDK changed during this build')
        report['status'] = 'passed-target-build-only'
        report['removed_generated_work'] = True
        shutil.rmtree(work)
        checker.unlink()
    except BaseException as error:
        report.update(status='failed',error=str(error))
        raise
    finally:
        save()
    print(json.dumps(report['artifact'],sort_keys=True))


if __name__ == '__main__':
    main()
