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
SERVICES = ('package-seed', 'services')
JOINT = ('seed', 'joint')
PACKAGE_CHECK = ('package-seed', 'package-cold')
INSTALLED = ('seed', 'manager', 'module')


def payload(engine, supervisor):
    from .build import executable
    # Each legacy cache slot traps. The cold Owner must stage the file.
    trap = executable(b'\x0f\x0b')
    inner = struct.pack('<8sIIII88x', b'AENMX013', len(trap), len(trap),
                        len(trap), len(supervisor)) + trap * 3 + supervisor
    return struct.pack('<8sII32x', b'AENFS020', len(engine), len(inner)) + engine + inner


def validate_package_pair(directory, pair):
    roles = SERVICES if 'services' in pair else PACKAGE_CHECK
    expected = {'engine', 'writer', 'installed', 'package_state', 'supervisors',
                'pristine', *roles}
    if set(pair) != expected:
        raise ValueError('mixed package verification roles')
    state, images, owners = pair['package_state'], pair['installed'], pair['supervisors']
    if (not isinstance(state, dict) or set(state) != {'sha256', 'files', 'origins', 'receipt'}
            or type(state['files']) is not int or not 0 < state['files'] <= 256
            or not isinstance(images, dict) or set(images) != {'manager', 'module', 'xserver', 'goclient'}
            or not isinstance(owners, dict) or set(owners) != set(roles)):
        raise ValueError('incomplete installed selection')
    pins = [pair[k] for k in ('engine', 'writer', 'pristine', *roles)]
    pins.extend(state[k] for k in ('sha256', 'origins', 'receipt'))
    pins.extend(owners.values())
    for image in images.values():
        if (not isinstance(image, dict) or set(image) != {'bytes', 'sha256'}
                or type(image['bytes']) is not int or not 0 < image['bytes'] <= 5 * 1024**2):
            raise ValueError('invalid installed program')
        pins.append(image['sha256'])
    if (any(not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin) for pin in pins)
            or len(set(pins)) != len(pins) or ENGINE in pins):
        raise ValueError('invalid or reused package identity')
    for role, key in zip(roles, ('writer', 'engine')):
        path = directory / role / 'native-c.bin'
        if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                or not 48 <= path.stat().st_size <= 9 * 1024**2):
            raise ValueError('invalid package payload')
        raw = path.read_bytes()
        size = struct.unpack_from('<I', raw, 8)[0]
        if not 0 < size <= 8 * 1024**2 or len(raw) < 48 + size + 112:
            raise ValueError('invalid engine size')
        engine = raw[48:48 + size]
        length = struct.unpack_from('<I', raw, 48 + size + 20)[0]
        owner = raw[-length:]
        if (not 0 < length <= (65536 if role == 'services' else 49152) or hashlib.sha256(engine).hexdigest() != pair[key]
                or hashlib.sha256(owner).hexdigest() != owners[role] or payload(engine, owner) != raw):
            raise ValueError('package engine or supervisor mismatch')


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


DRAW_CAUSES = {0: 'zero completion', 1: 'short completion', 2: 'oversized completion',
               9: 'closed grant', 13: 'access denied', 14: 'invalid destination',
               22: 'invalid request', 28: 'quota exhausted', 255: 'other negative result'}


def draw_failure(rows):
    # Only attribute a complete site-29 record after contiguous writer progress.
    if not 3 <= len(rows) <= 19 or any(offset != 8*i for i, (offset, _) in enumerate(rows)):
        return None
    *progress, site, cause, encoded = [value for _, value in rows]
    if progress and progress[-1] == 255:
        progress.pop()
    if (len(progress) > 15 or progress != list(range(1, len(progress) + 1))
            or site != 29 or cause not in DRAW_CAUSES or not 0 <= encoded <= 255):
        return None
    return f'package seed entropy draw failed (site 29, {DRAW_CAUSES[cause]}, requested {encoded + 1} bytes)'


def observe(role, data, complete=False):
    """AF07 engine exit zero requires clean SPA export and shutdown."""
    stock = role == 'stock-services'
    services = stock or role == 'services'
    if ((not services and role not in ROLES + INSTALLED + JOINT + PACKAGE_CHECK) or
            any(x in data for x in (b'PANIC', b'kernel trap', b'NATIVE fault '))):
        raise RuntimeError('invalid role or native failure')
    events = []
    writer = []
    xmarks = 0
    for line in data[:data.rfind(b'\n') + 1].splitlines():
        if line.startswith(b'NATIVE observation '):
            match = re.fullmatch(rb'NATIVE observation slot=(\d+) generation=(\d+) offset=(\d+) byte=(\d+)', line)
            if not match:
                raise RuntimeError('invalid observation')
            slot, generation, offset, value = map(int, match.groups())
            if services and slot == 3:
                # Fixed setup sequence, then requests 2, 4, ... 1024.
                if xmarks >= 19 or (generation, offset, value) != (1, 8 * xmarks, 221 + xmarks):
                    raise RuntimeError('invalid X11 startup observation')
                xmarks += 1
            elif (slot, generation) != (0, 1):
                events.append((slot, generation, offset, value))
            elif role == 'package-seed' and len(writer) < 20:
                writer.append((offset, value))
        elif services and line.startswith(b'NATIVE desktop exit '):
            match = re.fullmatch(rb'NATIVE desktop exit slot=([024]) ticks=\d+' if stock else
                                 rb'NATIVE desktop exit slot=([04]) ticks=\d+', line)
            if not match:
                raise RuntimeError('unexpected service exit')
            events.append(('ticks', int(match[1])))
        elif services and line.startswith(b'NATIVE terminal '):
            if xmarks < 9:
                if stock:
                    early = re.fullmatch(
                        rb'NATIVE terminal slot=3 generation=1 kind=1 detail=([1-9][0-9]{0,2})', line)
                    if early and int(early[1]) <= 255:
                        raise RuntimeError(f'Xvfb exited with status {int(early[1])} '
                                           f'before first reply completed (X11 markers: {xmarks}/9)')
                raise RuntimeError('missing X11 setup or first reply')
            match = re.fullmatch(rb'NATIVE terminal slot=([024]) generation=1 kind=1 detail=0' if stock else
                                 rb'NATIVE terminal slot=([04]) generation=1 kind=1 detail=0', line)
            if match:
                events.append(('exit', int(match[1])))
            else:
                match = re.fullmatch(rb'NATIVE terminal slot=([123]) generation=1 kind=3 detail=143', line)
                if not match:
                    raise RuntimeError('unexpected desktop terminal')
                events.append(('stop', int(match[1])))
        elif services and line.startswith(b'NATIVE CLEANUP ') and b' phase=7 ' in line:
            match = re.fullmatch(rb'NATIVE CLEANUP v=1 slot=([0-4]) generation=1 phase=7 '
                                 rb'selected=6 pages=\d+ reclaimed=([1-5])', line)
            if not match:
                raise RuntimeError('invalid desktop reclaim')
            events.append(('reclaim', int(match[1]), int(match[2])))
        elif line.startswith(b'NATIVE terminal '):
            if not events and line == b'NATIVE terminal slot=0 generation=1 kind=1 detail=125':
                reason = draw_failure(writer)
                if reason:
                    raise RuntimeError(reason)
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
                 ('halt', 1), 'pass'] if role in ('seed', 'package-seed') else
                [(1, 1, 0, 151), ('exit', 1), ('exit', 0), ('halt', 2), 'pass'])
    if role == 'services':
        # Only the pinned Go client can occupy slot four. Its successful
        # exit requires all four replies from the manager-launched module.
        required = [('exit', 4), ('ticks', 4), ('stop', 1), ('stop', 2), ('reclaim', 2, 1),
                    ('stop', 3), ('reclaim', 3, 2), ('reclaim', 4, 3), ('reclaim', 1, 4),
                    ('exit', 0), ('ticks', 0), ('reclaim', 0, 5), ('halt', 5), 'pass']
    if role == 'package-cold':
        required = [(6, 0, 0, 219), (6, 0, 8, 220), ('exit', 0), (6, 0, 16, 221),
                    ('halt', 1), 'pass']
    if role in ('manager', 'module'):
        # The sys-init ready gate must pass before the Owner can cleanly halt.
        required = [('exit', 1), ('exit', 0), ('halt', 2), 'pass']
    traces = joint_traces() if role == 'joint' else (required,)
    if stock:
        # The panel closes its peer after ACK. Both Go programs return 0.
        # The manager may collect its panel before the Owner drains the rest.
        panel = [('exit', 2), ('ticks', 2)]
        worker = [('exit', 4), ('ticks', 4)]
        manager = [('stop', 1)]
        collect = [('reclaim', 2, 1)]
        tail = [('stop', 3), ('reclaim', 3, 2), ('reclaim', 4, 3), ('reclaim', 1, 4),
                ('exit', 0), ('ticks', 0), ('reclaim', 0, 5), ('halt', 5), 'pass']
        traces = [prefix + tail for prefix in (
            panel + collect + worker + manager,
            panel + worker + collect + manager,
            panel + worker + manager + collect,
            worker + panel + manager + collect,
            worker + manager + panel + collect)]
    for trace in traces:
        if events == trace:
            return True
        if not complete and events == trace[:len(events)]:
            return False
    raise RuntimeError('invalid OpenZFS lifecycle ' + str(events))
