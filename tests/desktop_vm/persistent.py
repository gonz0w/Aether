# SPDX-License-Identifier: BSD-2-Clause
"""Two isolated desktop payloads, joined only by a stopped OpenZFS pool."""
import hashlib
import itertools
from pathlib import Path
import re
import struct
import sys
import tempfile

from openzfs_namespace import (FIXTURE, CURRENT, native_media_snapshot,
                               prepare_native_fixture, written_native_media_snapshot)

ENGINE = '9039e7b1d9a488076e3f8329b3666f39d85385f294d89954dd03df7c2df1753a'
ROLES = ('seed', 'cold')
JOINT = ('seed', 'joint')
INSTALLED = ('seed', 'manager', 'module')


def payload(engine, supervisor):
    from .build import executable
    # Each legacy cache slot traps. The cold Owner must stage the file.
    trap = executable(b'\x0f\x0b')
    inner = struct.pack('<8sIIII88x', b'AENMX013', len(trap), len(trap),
                        len(trap), len(supervisor)) + trap * 3 + supervisor
    return struct.pack('<8sII32x', b'AENFS020', len(engine), len(inner)) + engine + inner


def supervisor(work, seed, run_build, env):
    from .build import LLVM, LINKER
    (work / 'seed.ld').write_text("""ENTRY(_start)
SECTIONS {
 . = 0x400000;
 .text : { *(.text) *(.text.*) *(.rodata*) *(.got*) }
 ASSERT(_start == ADDR(.text), "unexpected entry")
 ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0, "unexpected writable statics")
 /DISCARD/ : { *(.eh_frame*) *(.comment) *(.note*) }
}
""")
    run_build([str(LLVM / 'clang'), '--target=x86_64-unknown-none', '-std=c11',
               '-Oz', '-ffreestanding', '-fno-builtin', '-fno-stack-protector',
               '-fno-pic', '-mno-red-zone', '-mno-sse', '-mno-sse2', '-Wall',
               '-Wextra', '-Werror', '-I', str(work), '-c', str(Path(__file__).with_name('seed.c')),
               '-o', str(work / 'seed.o')], seed, 'compile', env)
    run_build([str(LINKER), '-m', 'elf_x86_64', '-T', str(work / 'seed.ld'),
               str(work / 'seed.o'), '--oformat=binary', '-o', str(work / 'seed.bin')],
              seed, 'link', env)


def build_pair(directory, deps, run_build, env):
    from .build import ROOT
    engine = (deps / 'fs-launch-af07-2026-10-25-v3/filesystem.elf').read_bytes()
    if hashlib.sha256(engine).hexdigest() != ENGINE:
        raise ValueError('AF07 engine identity changed')
    seed, cold = (directory / role for role in ROLES)
    seed.mkdir()
    cold.mkdir()
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        work = Path(temp)
        program = work / 'thread.elf'
        run_build([sys.executable, '-B', str(Path(__file__).with_name('build_pthread.py')),
                   str(program), '--owner-bootstrap', '--sdk', str(deps / 'native-current/sdk')],
                  seed, 'musl', env)
        app = program.read_bytes()
        pin = hashlib.sha256(app).digest()
        (seed / 'thread.json').write_bytes(program.with_suffix('.json').read_bytes())
        (work / 'program.h').write_text('static const unsigned char program[] = {' +
                                        ','.join(map(str, app)) + '};\n')
        supervisor(work, seed, run_build, env)
        run_build([sys.executable, '-B', str(ROOT / 'sys-init/scripts/measure-desktop-owner.py'),
                   '--desktop-program', str(program), '--output', str(work / 'cold.bin')],
                  cold, 'owner', env)
        writer = (work / 'seed.bin').read_bytes()
        reader = (work / 'cold.bin').read_bytes()
        if not (0 < len(writer) <= 49152 and 0 < len(reader) <= 65536 and
                app in writer and pin in reader and app not in reader):
            raise ValueError('unexpected program custody or supervisor size')
        (seed / 'native-c.bin').write_bytes(payload(engine, writer))
        (cold / 'native-c.bin').write_bytes(payload(engine, reader))
    fixture = deps / 'native-current' / FIXTURE.relative_to(CURRENT)
    initial = prepare_native_fixture(directory, archive=fixture)
    return dict(engine=ENGINE, program=pin.hex(), program_bytes=len(app),
                seed_bytes=len(writer), cold_bytes=len(reader), pristine=initial['sha256'])


def media(directory, expected, *, pristine):
    path = directory / 'native-namespace.raw'
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('private regular pool file required')
    snap = native_media_snapshot(path) if pristine else written_native_media_snapshot(path)
    if expected is not None and expected != snap['sha256']:
        raise ValueError('stopped pool identity changed')
    return snap['sha256']


def joint_traces():
    # The child proves exec inheritance before parsing args and binding.
    # Parent fork return may interleave, but startup requires both paths.
    child = [(2, 1, 0, 172), (2, 1, 8, 163), (2, 1, 16, 169)]
    queued, applied = (2, 1, 24, 164), (1, 1, 32, 173)
    dispatched, processed = (1, 1, 40, 165), (2, 1, 32, 166)
    eof, exited = (1, 1, 48, 167), ('exit', 2)
    # SetEnv can run before the module queues the next frame. After a
    # flush, either side can report completion first. EOF races exit.
    for at in range(len(child) + 1):
        start = child[:at] + [(1, 1, 8, 162)] + child[at:]
        for command, reply, end in itertools.product(
                ((queued, applied), (applied, queued)),
                ((dispatched, processed), (processed, dispatched)),
                ((eof, exited), (exited, eof))):
            yield [(1, 1, 0, 161), *start, (1, 1, 16, 170), (1, 1, 24, 171),
                   *command, *reply, *end, (1, 1, 56, 168), (1, 1, 64, 174),
                   ('exit', 1), ('exit', 0), ('halt', 3), 'pass']


def observe(role, data, complete=False):
    """AF07 engine exit zero requires clean SPA export and shutdown."""
    if role not in ROLES + INSTALLED + JOINT or any(x in data for x in (b'PANIC', b'kernel trap', b'NATIVE fault ')):
        raise RuntimeError('invalid role or native failure')
    events = []
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        if line.startswith(b'NATIVE observation '):
            match = re.fullmatch(rb'NATIVE observation slot=(\d+) generation=(\d+) offset=(\d+) byte=(\d+)', line)
            if not match:
                raise RuntimeError('invalid observation')
            slot, generation, offset, value = map(int, match.groups())
            if (slot, generation) != (0, 1):
                events.append((slot, generation, offset, value))
        elif line.startswith(b'NATIVE terminal '):
            match = re.fullmatch(rb'NATIVE terminal slot=([012]) generation=1 kind=1 detail=([01])', line)
            if not match or int(match[2]) != int(role == 'module' and match[1] == b'1'):
                raise RuntimeError('unclean application or filesystem exit')
            events.append(('exit', int(match[1])))
        elif line.startswith(b'NATIVE init halted'):
            match = re.fullmatch(rb'NATIVE init halted ticks=\d+ idle=\d+ reclaimed=(\d+)', line)
            if not match:
                raise RuntimeError('invalid halt')
            events.append(('halt', int(match[1])))
        elif line == b'AETHER NATIVE BLOCK PASS':
            events.append('pass')
    required = ([(6, 0, 0, 216), (6, 0, 8, 217), ('exit', 0), (6, 0, 16, 218),
                 ('halt', 1), 'pass'] if role == 'seed' else
                [(1, 1, 0, 151), ('exit', 1), ('exit', 0), ('halt', 2), 'pass'])
    if role in ('manager', 'module'):
        # The sys-init ready gate must pass before the Owner can cleanly halt.
        required = [('exit', 1), ('exit', 0), ('halt', 2), 'pass']
    for trace in joint_traces() if role == 'joint' else (required,):
        if events == trace:
            return True
        if not complete and events == trace[:len(events)]:
            return False
    raise RuntimeError('invalid OpenZFS lifecycle ' + str(events))
