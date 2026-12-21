#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build a diskless VM conformance payload. This command never launches a guest."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
LLVM = Path('/opt/homebrew/opt/llvm@21/bin')
LINKER = Path('/opt/homebrew/opt/lld@21/bin/ld.lld')


def executable(code):
    """One immutable RX load, a PHDR, tiny TLS template and NX stack."""
    address = 0x200000
    raw = bytearray(4096)
    raw[:16] = b'\x7fELF\x02\x01\x01' + bytes(9)
    struct.pack_into('<HHIQQQIHHHHHH', raw, 16, 2, 62, 1,
                     address + 4096, 64, 0, 0, 64, 56, 4, 0, 0, 0)
    headers = (
        (6, 4, 64, address + 64, address + 64, 4 * 56, 4 * 56, 8),
        (1, 5, 0, address, address, len(raw) + len(code), len(raw) + len(code), 4096),
        (7, 4, 768, address + 768, address + 768, 4, 4, 4),
        (0x6474e551, 6, 0, 0, 0, 0, 0, 16),
    )
    for i, row in enumerate(headers):
        struct.pack_into('<IIQQQQQQ', raw, 64 + i * 56, *row)
    return bytes(raw) + code


def mount(program):
    storage = io.BytesIO()
    with tarfile.open(fileobj=storage, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        for name, mode, data in [('readme', 0o444, b'AFSRPC07'), ('thread', 0o555, program)]:
            entry = tarfile.TarInfo(name)
            entry.mode = mode
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return storage.getvalue()


def build(output, runtime_sdk=None):
    if output.exists():
        raise ValueError('refusing to overwrite an existing payload')
    output.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 300
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        work = Path(temporary)

        def run(args):
            subprocess.run(list(map(str, args)), cwd=ROOT, check=True,
                           timeout=max(1, min(90, deadline - time.monotonic())))

        libraries = []
        source = 'probe.c'
        if runtime_sdk:
            import build_file
            import build_pthread
            source = 'runtime.c'
            libraries = [build_file.build(work)]
            thread = build_pthread.build(work / 'thread.elf', runtime_sdk)
            archive = mount(thread.read_bytes())
            (work / 'archive.h').write_text('static const unsigned char archive[] = {' +
                                           ','.join(str(b) for b in archive) + '};\n')
            receipt = json.loads(thread.with_suffix('.json').read_text())
            print('mounted thread', receipt['application_sha256'], 'sdk', receipt['sdk_seal_sha256'])

        def program(name, address, supervisor=False, helper=False):
            obj = work / (name + '.o')
            elf = work / (name + '.elf')
            raw = work / (name + '.raw')
            script = work / (name + '.ld')
            script.write_text('ENTRY(_start)\nSECTIONS { . = ' + hex(address) + ''';
.text : { *(.text) *(.text.*) *(.rodata*) *(.got*) }
ASSERT(_start == ADDR(.text), "unexpected image entry")
/DISCARD/ : { *(.eh_frame*) *(.comment) *(.note*) }
ASSERT(SIZEOF(.data) == 0, "unexpected writable data")
ASSERT(SIZEOF(.bss) == 0, "unexpected writable statics")
}
''')
            flags = ['-DSUPERVISOR'] if supervisor else ['-DHELPER'] if helper else []
            run([LLVM / 'clang', '--target=x86_64-unknown-none', '-std=c11',
                 '-Oz', '-ffreestanding', '-fno-builtin', '-fno-stack-protector',
                 '-fno-pic', '-mno-red-zone', '-mno-sse', '-mno-sse2',
                 '-fno-asynchronous-unwind-tables', '-Wall', '-Wextra', '-Werror',
                 *flags, '-I', work, '-c', Path(__file__).with_name(source), '-o', obj])
            run([LINKER, '-m', 'elf_x86_64', '-T', script, obj, '--gc-sections',
                 *(libraries if supervisor else []), '-o', elf])
            run([LLVM / 'llvm-objcopy', '-O', 'binary', elf, raw])
            code = raw.read_bytes()
            limit = 49152 if supervisor else 4096
            if runtime_sdk and not supervisor and not helper:
                limit = 5 * 1024 * 1024 - 4096
            if not 0 < len(code) <= limit:
                raise ValueError('probe code outside selected image budget')
            return code

        helper = executable(program('helper', 0x201000, helper=True))
        (work / 'helper.h').write_text('static const unsigned char helper_bytes[] = {' +
                                      ','.join(str(b) for b in helper) + '};\n')
        supervisor = program('supervisor', 0x400000, True)
        app = executable(program('application', 0x201000))
        # The engine is a valid ELF that exits immediately if ever launched.
        engine = executable(bytes.fromhex('b83c00010031ffcd810f0b'))
        inner = struct.pack('<8sIIII88x', b'AENMX013', len(app), len(app),
                            len(app), len(supervisor))
        inner += app * 3 + supervisor
        outer = struct.pack('<8sII32x', b'AENFS020', len(engine), len(inner))
        payload = outer + engine + inner
        with output.open('xb') as stream:
            stream.write(payload)
        print(json.dumps({'sha256': hashlib.sha256(payload).hexdigest(),
                          'bytes': len(payload), 'application_bytes': len(app),
                          'supervisor_bytes': len(supervisor),
                          'helper_bytes': len(helper),
                          'scope': 'freestanding native VM probe, no guest run'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--runtime-sdk', type=Path)
    args = parser.parse_args()
    build(args.output.resolve(), args.runtime_sdk)
