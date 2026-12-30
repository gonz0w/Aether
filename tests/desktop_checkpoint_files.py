# SPDX-License-Identifier: BSD-2-Clause
"""Build and inspect the positive ABI 9 file peers without running them."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
USER = ROOT / 'userland/experiments'
SOURCE_NAMES = (
    'userland/experiments/native-process/fileio-libc-client.c',
    'userland/experiments/native-process/fileio-libc-adapter.h',
    'userland/experiments/native-process/fileio-libc-probe.c',
    'userland/experiments/native-channel/channel.c',
    'userland/experiments/native-channel/channel.h',
    'user/native-process/helper.c', 'user/native-memory/adapter.c',
    'user/native-memory/adapter.h', 'user/native-files/service.rs',
    'user/native-files/streams.rs', 'user/native-command/cat-input.bin',
    'user/native-connections/supervisor.rs', 'user/native-shared/owner.rs',
    'user/native-process/program-linker.ld',
    'userland/experiments/x11/build.py', 'tests/desktop_checkpoint_files.py',
)
LIMIT = 80 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory():
    return {name: digest(ROOT / name) for name in SOURCE_NAMES}


def inspect_elf(path):
    raw = path.read_bytes()
    require(64 <= len(raw) <= 1024 * 1024 and raw[:6] == b'\x7fELF\x02\x01',
            'ELF size or class')
    require(struct.unpack_from('<HH', raw, 16) == (2, 62), 'ELF type or machine')
    offset = struct.unpack_from('<Q', raw, 32)[0]
    width, count = struct.unpack_from('<HH', raw, 54)
    require(width == 56 and 0 < count <= 16 and offset + width * count <= len(raw),
            'ELF header table')
    headers = [struct.unpack_from('<II6Q', raw, offset + i * width) for i in range(count)]
    require(not any(h[0] in (2, 3) or (h[0] == 1 and h[1] & 3 == 3) for h in headers),
            'ELF dynamic or writable executable segment')
    tls = [h for h in headers if h[0] == 7]
    require(len(tls) == 1 and tls[0][1] == 4 and 0 < tls[0][6] <= 4096,
            'ELF TLS bound')
    require(any(h[0] == 0x6474e551 and not h[1] & 1 for h in headers), 'ELF stack executable')
    loads = [h for h in headers if h[0] == 1]
    require(loads and all(h[5] <= h[6] and h[2] + h[5] <= len(raw) for h in loads),
            'ELF load extent')
    pages = 16 + sum(((h[3] % 4096) + h[6] + 4095) // 4096 for h in loads)
    require(pages <= 128, 'ELF backing bound')
    return dict(bytes=len(raw), sha256=digest(path), tls_bytes=tls[0][6], pages=pages)


def build(sdk, output):
    scratch = ROOT / 'zig-out'
    scratch.mkdir(exist_ok=True)
    output = output.absolute()
    require(output.parent.resolve() == scratch.resolve() and
            output.name.startswith('desk-files-'), 'output must be fresh zig-out/desk-files-*')
    output.mkdir(mode=0o700, exist_ok=False)
    record = dict(schema='aether-desktop-file-peers-v1', status='incomplete',
                  scope='host build and inspection only', native='not-run', commands=[], artifacts={})
    deadline = time.monotonic() + 300

    def save():
        (output / 'receipt.json').write_text(json.dumps(record, indent=2) + '\n')

    def check_storage():
        require(sum(p.stat().st_size for p in output.rglob('*') if p.is_file()) <= LIMIT,
                'file peer output exceeds 80 MiB')

    def run(label, args):
        require(time.monotonic() < deadline, '300-second file peer build deadline')
        result = subprocess.run([str(arg) for arg in args], cwd=ROOT, capture_output=True,
                                timeout=min(180, deadline - time.monotonic()))
        require(len(result.stdout) <= 4 * 1024 * 1024 and len(result.stderr) <= 4 * 1024 * 1024,
                'command output exceeds 4 MiB')
        (output / (label + '.log')).write_bytes(result.stdout + result.stderr)
        record['commands'].append(dict(label=label, argv=[str(arg) for arg in args],
                                       exit=result.returncode))
        save()
        check_storage()
        require(result.returncode == 0, label + ' failed')
        return result.stdout

    try:
        spec = importlib.util.spec_from_file_location('file_peer_sdk', USER / 'x11/build.py')
        recipe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(recipe)
        sdk = sdk.resolve()
        tools = recipe.sdk_tools(sdk)
        record.update(sdk_manifest=recipe.SDK_PIN, sources=inventory(), tools=tools)
        record['rust'] = run('rust-version', ['rustc', '+1.98.0', '--version']).decode().strip()
        require(record['rust'].startswith('rustc 1.98.0 '), 'wrong Rust compiler')
        save()
        with tempfile.TemporaryDirectory(prefix='work-', dir=output) as temporary:
            work = Path(temporary)
            cc = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
                  '--sysroot=' + str(sdk / 'empty-root')]
            flags = ['-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-ffreestanding',
                     '-fno-builtin', '-fstack-protector-strong', '-nostdinc',
                     '-isystem', sdk / 'stage/usr/include']
            lib = sdk / 'stage/usr/lib'

            def link(name, objects):
                elf = output / (name + '.elf')
                mapfile = work / (name + '.map')
                run(name + '-link', cc + ['--ld-path=' + tools['lld'], '-nostdlib', '-static',
                    '-Wl,-z,noexecstack', '-Wl,--no-undefined', '-Wl,-Map,' + str(mapfile),
                    lib / 'crt1.o', lib / 'crti.o', *objects, lib / 'libc.a', lib / 'crtn.o',
                    '-o', elf])
                require('pthread_cancel.lo' not in mapfile.read_text(), 'threaded cancellation path')
                require(not run(name + '-undefined', [tools['nm'], '--undefined-only',
                    '--extern-only', elf]).strip(), 'unresolved ELF symbol')
                disassembly = run(name + '-disassembly', [tools['objdump'], '-d', elf])
                require(not re.search(rb'\b(syscall|sysenter)\b', disassembly), 'Linux syscall instruction')
                run(name + '-headers', [tools['readelf'], '-h', '-l', elf])
                record['artifacts'][name] = inspect_elf(elf)
                save()

            proc = USER / 'native-process'
            run('channel', cc + flags + ['-D_POSIX_C_SOURCE=200809L',
                '-D__aether_io=__aether_channel_io', '-c', USER / 'native-channel/channel.c',
                '-o', work / 'channel.o'])
            for name, source in [('client', proc / 'fileio-libc-client.c'),
                                 ('probe', proc / 'fileio-libc-probe.c')]:
                run('child-' + name, cc + flags + ['-D_POSIX_C_SOURCE=200809L', '-DCHILD_CLIENT',
                    '-c', source, '-o', work / (name + '.o')])
            link('child', [work / 'client.o', work / 'probe.o', work / 'channel.o'])
            for name, source, defines in [
                    ('helper', ROOT / 'user/native-process/helper.c', ['-DHELPER=2', '-DCOEXIST']),
                    ('adapter', ROOT / 'user/native-memory/adapter.c', [])]:
                run('backend-' + name, cc + flags + ['-D_GNU_SOURCE', *defines, '-c', source,
                    '-o', work / (name + '.o')])
            run('backend-service', ['rustc', '+1.98.0', '--edition=2024',
                '--target=x86_64-unknown-none', '--crate-type=staticlib', '-C', 'opt-level=2',
                '-C', 'panic=abort', '-C', 'relocation-model=static',
                'user/native-files/service.rs', '--cfg', 'writable', '-o', work / 'service.a'])
            link('backend', [work / 'helper.o', work / 'adapter.o', work / 'service.a'])
            broker = output / 'broker.raw'
            run('broker', ['rustc', '+1.98.0', '--edition=2024', '--target=x86_64-unknown-none',
                '-C', 'opt-level=s', '--cfg', 'coexist', '--cfg', 'shared_files', '--cfg', 'requested',
                '--cfg', 'file_io', '-C', 'panic=abort', '-C', 'relocation-model=static',
                '-C', 'lto=fat', '-C', 'codegen-units=1',
                '-C', 'link-arg=-Tuser/native-process/program-linker.ld',
                '-C', 'link-arg=--oformat=binary', 'user/native-connections/supervisor.rs',
                '-o', broker])
            require(0 < broker.stat().st_size <= 8192, 'broker exceeds two code pages')
            record['artifacts']['broker'] = dict(bytes=broker.stat().st_size, sha256=digest(broker))
        require(recipe.sdk_tools(sdk) == tools, 'SDK tools changed during build')
        require(inventory() == record['sources'], 'file peer source changed during build')
        record['status'] = 'pass'
        check_storage()
    except Exception as error:
        record['failure'] = str(error)
        raise
    finally:
        save()
    print(json.dumps(record['artifacts'], sort_keys=True))
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.sdk, args.output)
