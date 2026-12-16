#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build the pinned freestanding TinyCC and immutable-slot Aether runner offline."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import sys
import time

from bounded_tools import run_tool

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'userland/experiments/filesystem-service'
ARCHIVE_BYTES = 708943
ARCHIVE_SHA256 = 'd63c113bcdd657f51c8ee197a0b0a24203603313e19a52b5f678d40ab7f5df35'
LICENSE_SHA256 = '512d2d21b6b3384ba64781abb0208a1b87740bc31e2df48e2b206ddb7e4d5779'
SLOT_BYTES = 65536
DATA_BYTES = 65536
# Fit the complete AEDEVCC4 row, including header, notice and three fields.
COMBINED_BYTES = 480 * 1024 - 64 - 26428 - 72
CONFIG = '''#define TCC_VERSION "0.9.27"
#define CONFIG_TCC_STATIC 1
#define CONFIG_TCCBOOT 1
#define TCC_MUSL 1
#define TCC_TARGET_X86_64 1
#define CONFIG_TCCDIR ""
#define CONFIG_TCC_SYSINCLUDEPATHS ""
#define CONFIG_TCC_LIBPATHS ""
#define CONFIG_TCC_CRTPREFIX ""
'''


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runner_slot(raw, address, size):
    """Translate the sole slot symbol through an entirely file-backed RX load."""
    if (len(raw) < 64 or raw[:8] != b'\x7fELF\x02\x01\x01\0'
            or struct.unpack_from('<HHI', raw, 16) != (2, 62, 1) or size != SLOT_BYTES):
        raise ValueError('invalid runner ELF or slot symbol')
    phoff = struct.unpack_from('<Q', raw, 32)[0]
    phsize, count = struct.unpack_from('<HH', raw, 54)
    if phsize != 56 or not 1 <= count <= 16 or phoff > len(raw) - count * phsize:
        raise ValueError('invalid runner program headers')
    matches = []
    for i in range(count):
        kind, flags, offset, virtual, _, filesz, memsz, _ = struct.unpack_from('<IIQQQQQQ', raw, phoff + i * phsize)
        if (kind == 1 and flags == 5 and filesz <= memsz and offset <= len(raw)
                and filesz <= len(raw) - offset and address >= virtual
                and address - virtual <= filesz and size <= filesz - (address - virtual)):
            matches.append(offset + address - virtual)
    if len(matches) != 1 or matches[0] < 64 or any(raw[matches[0]:matches[0] + size]):
        raise ValueError('runner slot must be one zero-filled RX extent')
    return matches[0]


def check_exports(raw, offset, address, symbols):
    """Verify the final x86-64 rel32 jumps against the linked libc symbols."""
    names = {}
    for line in symbols:
        fields = line.split()
        if len(fields) >= 3 and fields[1] in ('T', 'W'):
            names[fields[0]] = int(fields[2], 16)
    exports = (SOURCE / 'development-cc-exports.def').read_text()
    rows = re.findall(r'^X\((\d+), (\w+)\)$', exports, re.M)
    if not rows or names.get('aether_cc_enter') != address + SLOT_BYTES + len(rows) * 8:
        raise ValueError('incorrect runner export table size')
    for n, (index, name) in enumerate(rows):
        at = offset + SLOT_BYTES + 8 * n
        if int(index) != n or at + 8 > len(raw) or raw[at] != 0xe9:
            raise ValueError('invalid runner jump slot')
        target = address + SLOT_BYTES + 8 * n + 5 + struct.unpack_from('<i', raw, at + 1)[0]
        if names.get('__wrap_fopen' if name == 'fopen' else name) != target:
            raise ValueError('incorrect runner export ' + name)
    return [name for _, name in rows]


def runner_data(raw, address, symbols):
    """Bind PC-relative data references to private aligned RW, non-executable BSS."""
    rows = [line.split() for line in symbols if line.split()[:1] == ['aether_cc_data']]
    if len(rows) != 1 or len(rows[0]) != 4 or rows[0][1] != 'B' or int(rows[0][3], 16) != DATA_BYTES:
        raise ValueError('missing unique runner data array')
    data = int(rows[0][2], 16)
    delta = data - address
    if data % 16 or delta % 16 or not SLOT_BYTES <= delta <= 65535 * 16:
        raise ValueError('invalid runner data displacement')
    phoff = struct.unpack_from('<Q', raw, 32)[0]
    count = struct.unpack_from('<H', raw, 56)[0]
    matches = 0
    for i in range(count):
        kind, flags, _, virtual, _, filesz, memsz, _ = struct.unpack_from('<IIQQQQQQ', raw, phoff + i * 56)
        if kind == 1 and virtual < data + DATA_BYTES and data < virtual + memsz:
            if flags != 6 or virtual + filesz > data or data + DATA_BYTES > virtual + memsz:
                raise ValueError('runner data must occupy private RW BSS')
            matches += 1
    if matches != 1:
        raise ValueError('runner data must have one writable mapping')
    return delta


def inputs(sdk, archive, lock):
    if (not archive.is_file() or archive.is_symlink() or archive.stat().st_size != ARCHIVE_BYTES
            or sha(archive) != ARCHIVE_SHA256):
        raise ValueError('unexpected TinyCC source archive')
    pins = json.loads(Path(__file__).with_name('r1-zsh-tool-pins.json').read_bytes())['tools']
    tools = {}
    for name, row in json.loads(lock.read_bytes())['tools'].items():
        path = Path(row['path'])
        if name not in pins or row['sha256'] != pins[name] or sha(path) != pins[name]:
            raise ValueError('unexpected tool ' + name)
        tools[name] = path
    if not {'clang', 'lld', 'nm', 'objcopy', 'objdump', 'readelf', 'zig'} <= tools.keys():
        raise ValueError('missing compiler tool')
    usr = sdk / 'stage/usr'
    record = json.loads((sdk / 'sdk.json').read_bytes())
    members = {str(p.relative_to(usr)): sha(p) for p in sorted(usr.rglob('*')) if p.is_file()}
    manifest = ''.join(f'{value}  {name}\n' for name, value in members.items()).encode()
    if members != record['members'] or hashlib.sha256(manifest).hexdigest() != record['sdk_stage_sha256']:
        raise ValueError('guarded SDK differs from receipt')
    return tools, record


def build(work, sdk, archive, lock):
    work = work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build') or re.search(r'[^a-zA-Z0-9._/-]', str(work)):
        raise ValueError('use fresh build scratch with a simple path')
    sdk, lock = sdk.resolve(strict=True), lock.resolve(strict=True)
    tools, sdk_record = inputs(sdk, archive, lock)
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir()
    logs = work / 'tool-logs'
    logs.mkdir()
    deadline = time.monotonic() + 300
    commands = []

    def run(command, cwd=work, environment=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('compiler build aggregate deadline')
        command = list(map(str, command))
        commands.append(command)
        (work / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        env = dict(PATH=str(tools['clang'].parent) + ':/usr/bin:/bin', LC_ALL='C', TMPDIR=str(work / 'tmp'))
        if environment:
            env.update(environment)
        env['TMPDIR'] = str(work / 'tmp')
        return run_tool(command, env, logs / f'{len(commands):03d}.log', timeout=min(180, remaining), cwd=cwd)

    spec = importlib.util.spec_from_file_location('r1_cc_source', SOURCE / 'r1-zsh-source.py')
    r1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r1)
    r1.BUILD, r1.SDK, r1.TOOLS = work, sdk, tools
    r1.LLVM, r1.LLD, r1.run = tools['clang'].parent, tools['lld'], run
    local = work / 'tinycc.tar.bz2'
    with archive.open('rb') as source:
        local.write_bytes(source.read(ARCHIVE_BYTES + 1))
    if sha(local) != ARCHIVE_SHA256:
        raise ValueError('TinyCC source changed')
    src = work / 'upstream'
    r1.extract(local, src)
    if (src / 'COPYING').stat().st_size != 26428 or sha(src / 'COPYING') != LICENSE_SHA256:
        raise ValueError('unexpected TinyCC notice')
    (src / 'config.h').write_text(CONFIG)
    usr = sdk / 'stage/usr'
    lib = usr / 'lib'
    native = r1._package_providers('development-cc', sdk / 'musl-1.2.6', work,
                                  lib, usr / 'include', tool=True, mawk=False,
                                  query=True, package_import=True, development=True)
    flags = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
             '-nostdinc', '-isystem', usr / 'include', '-I', src, '-I', SOURCE,
             '-Oz', '-ffreestanding', '-fno-builtin', '-fstack-protector-strong',
             '-ffunction-sections', '-fdata-sections', '-fstack-usage',
             '-ffile-prefix-map=' + str(work) + '=/build/aether',
             '-ffile-prefix-map=' + str(ROOT) + '=/src/aether']
    for name, source in (('runner', 'development-cc-runner.c'),
                         ('slot', 'development-cc-slot.S')):
        run([*flags, '-c', SOURCE / source, '-o', work / (name + '.o')])
    view = work / 'kernel-view'
    view.mkdir()
    for name in ('native_elf.zig', 'native_launch.zig', 'arch'):
        (view / name).symlink_to(ROOT / 'kernel' / name)
    (view / 'facade.zig').write_text('pub const elf=@import("native_elf.zig");\n'
                                   'pub const launch=@import("native_launch.zig");\n')
    geometry = {}

    def link(name):
        full, stripped = work / (name + '.elf'), work / (name + '.stripped.elf')
        objects = [work / (name + '.o')] + ([work / 'slot.o'] if name == 'runner' else [])
        run([tools['lld'], '-static', '--no-undefined', '--gc-sections', '-z', 'noexecstack',
             *native['wraps'], *(['--wrap=fopen'] if name == 'runner' else []), '-Map=' + str(work / (name + '.map')), lib / 'crt1.o', lib / 'crti.o',
             *objects, *native['objects'], lib / 'libc.a', lib / 'crtn.o', '-o', full])
        run([tools['objcopy'], '--strip-all', full, stripped])
        if (run([tools['nm'], '-u', '--extern-only', full]).strip()
                or b'no relocations' not in run([tools['readelf'], '-r', stripped])
                or re.search(rb'^\s*[0-9a-f]+:\s+syscall\b',
                             run([tools['objdump'], '-d', '--no-show-raw-insn', full]), re.M)):
            raise ValueError('unexpected target binding for ' + name)
        check = work / (name + '-check.zig')
        check.write_text('''const std=@import("std"); const kernel=@import("kernel");
pub fn main() !void {
    const image=try kernel.elf.parseApplication(@embedFile("BINARY.stripped.elf"));
    try kernel.launch.layout(&image);
    const pages=try kernel.launch.backingPages(&image);
    std.debug.print("{{\\"backing_pages\\":{d},\\"segments\\":{d},\\"stack_bytes\\":65536}}\\n",.{pages,image.count});
}
'''.replace('BINARY', name))
        geometry[name] = json.loads(run([tools['zig'], 'run', '-OReleaseSafe',
                                       '--cache-dir', work / 'cache', '--global-cache-dir', work / 'global',
                                       '--dep', 'kernel', '-Mroot=' + str(check),
                                       '-Mkernel=' + str(view / 'facade.zig')]))
    link('runner')
    cc, runner = work / 'cc.stripped.elf', work / 'runner.stripped.elf'
    symbols = run([tools['nm'], '--defined-only', '--format=posix', work / 'runner.elf']).decode().splitlines()
    slot = [row.split() for row in symbols if row.split()[0] == 'aether_cc_slot']
    if len(slot) != 1 or len(slot[0]) != 4:
        raise ValueError('missing unique runner slot')
    offset = runner_slot(runner.read_bytes(), int(slot[0][2], 16), int(slot[0][3], 16))
    exports = check_exports(runner.read_bytes(), offset, int(slot[0][2], 16), symbols)
    delta = runner_data(runner.read_bytes(), int(slot[0][2], 16), symbols)
    run([*flags, f'-DAETHER_CC_DATA_DELTA={delta}U', '-c', SOURCE / 'development-cc.c', '-o', work / 'cc.o'])
    link('cc')
    if (not 64 <= cc.stat().st_size <= 320 * 1024 or not SLOT_BYTES <= runner.stat().st_size <= 160 * 1024
            or cc.stat().st_size + runner.stat().st_size > COMBINED_BYTES):
        raise ValueError('compiler and runner exceed the combined fit')
    (work / 'COPYING').write_bytes((src / 'COPYING').read_bytes())
    receipt = dict(profile='development-cc', version='0.9.27-62c30a4a', source_sha256=ARCHIVE_SHA256,
                   license_sha256=LICENSE_SHA256, tools_sha256=sha(lock),
                   sdk_receipt_sha256=sha(sdk / 'sdk.json'), sdk_stage_sha256=sdk_record['sdk_stage_sha256'],
                   compiler_sha256=sha(cc), runner_sha256=sha(runner), slot_offset=offset, data_delta=delta,
                   compiler_bytes=cc.stat().st_size, runner_bytes=runner.stat().st_size, geometry=geometry,
                   config_sha256=sha(src / 'config.h'), recipe_sha256=sha(Path(__file__)),
                   provider_sha256=sha(SOURCE / 'r1-zsh-source.py'), patches=[],
                   exports=exports, sources={name: sha(SOURCE / name) for name in ('development-cc.c',
                            'development-cc-arguments.h', 'development-cc-archive.h', 'development-cc-headers.h',
                            'development-cc-link.h', 'development-cc-object.h', 'development-cc-exports.def',
                            'development-cc-runner.c', 'development-cc-slot.S', 'development-cc-format.h')})
    (work / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('work', 'sdk', 'archive', 'tools-lock'):
        parser.add_argument('--' + option, required=True, type=Path)
    args = parser.parse_args()
    build(args.work, args.sdk, args.archive, args.tools_lock)
