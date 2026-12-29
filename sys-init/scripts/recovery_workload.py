# SPDX-License-Identifier: BSD-2-Clause
"""Fixed scripts and serial checks for isolated development storage recovery."""
from pathlib import Path
import re

MODES = ('recovery-seed', 'recovery-cut', 'recovery-install', 'recovery-cold')
READER = b'/bin/run --read=notes,draft reader; print "READ $?"\r'
VERIFY = b'pkg verify make; print "VERIFY $?"\r'
ABSENT = b'pkg verify make; print "ABSENT $?"\r'


INSTALL = (b"print -P 'UTC %D{%s}'\r", b'pkg import make; print "INSTALL $?"\r',
           VERIFY, READER, b'exit 0\r')


CAPACITY = ('capacity-seed', 'capacity-half', 'capacity-full', 'capacity-free', 'capacity-cold')
CAPACITY_READ = b'pkg run --read=notes,limit slot%d; print "READ $?"\r'
LIST = b'pkg list; print "LIST $?"\r'


def capacity_inputs(mode, quoted_source, clock):
    if mode == 'capacity-seed':
        source = Path(__file__).resolve().parents[1] / 'tests/capacity-files.c'
        commands = (
            *quoted_source(source.read_bytes()),
            b'print -rn -- "$src" > check.c; print "SOURCE $?"\r',
            b'print -r -- "keep my notes" > notes; print "NOTES $?"\r',
            b'/bin/cc check.c -o slot1; print "BUILD $?"\r',
            b'/bin/run --create=limit slot1 fill; print "FILL $?"\r',
            b'/bin/run --read=notes,limit slot1; print "READ $?"\r',
        )
    elif mode in ('capacity-half', 'capacity-full'):
        names = range(1, 5) if mode == 'capacity-half' else range(5, 9)
        commands = []
        for n in names:
            commands.append(b'pkg install slot%d; print "ADD%d $?"\r' % (n, n))
            commands.append(b'mv slot%d slot%d; print "MOVE%d $?"\r' % (n, n + 1, n))
        if mode == 'capacity-full':
            commands.append(b'pkg install slot9; print "FULL $?"\r')
        commands.extend((LIST, CAPACITY_READ % names[-1]))
    elif mode == 'capacity-free':
        commands = (LIST, b'pkg verify slot9; print "ABSENT $?"\r',
                    b'pkg remove slot1; print "REMOVE $?"\r',
                    b'pkg install slot9; print "ADD9 $?"\r', CAPACITY_READ % 9)
    else:
        commands = (LIST, b'pkg verify slot1; print "ABSENT $?"\r',
                    b'pkg verify slot9; print "VERIFY $?"\r', CAPACITY_READ % 9)
    return (clock, *commands, b'exit 0\r')


def capacity_markers(mode):
    if mode == 'capacity-seed':
        return [b'SOURCE 0', b'NOTES 0', b'BUILD 0', b'FILL 0', b'READ 0']
    if mode in ('capacity-half', 'capacity-full'):
        output = []
        for n in (range(1, 5) if mode == 'capacity-half' else range(5, 9)):
            output.extend([b'installed slot%d local' % n, b'ADD%d 0' % n, b'MOVE%d 0' % n])
        if mode == 'capacity-full':
            output.append(b'FULL 1')
        return [*output, b'LIST 0', b'READ 0']
    if mode == 'capacity-free':
        return [b'LIST 0', b'ABSENT', b'removed slot1 local', b'REMOVE 0',
                b'installed slot9 local', b'ADD9 0', b'READ 0']
    return [b'LIST 0', b'ABSENT', b'verified slot9 local', b'VERIFY 0', b'READ 0']


def check_capacity(text, mode, positions, count):
    if mode != 'capacity-seed':
        names = {'capacity-half': range(1, 5), 'capacity-cold': range(2, 10)}.get(mode, range(1, 9))
        lines = [b'slot%d local' % n for n in names]
        listing = text[:positions[b'LIST 0']].splitlines()[-len(lines):]
        if sorted(listing) != lines or len(re.findall(rb'(?m)^[a-z][a-z0-9-]* (?:pending|local)$', text)) != len(lines):
            raise ValueError('wrong package membership at capacity')
    if mode == 'capacity-full':
        if b'installed slot9 local' in text or not re.search(
                rb'(?im)^pkg:[^\n]*no space left on device: /dev/pkg/install/slot9$', text):
            raise ValueError('missing package capacity refusal')
    return dict(export='confirmed', clean_halt=True, reader_status=0, reclaims=count,
                local_count={'capacity-seed': 0, 'capacity-half': 4}.get(mode, 8))


def inputs(mode, quoted_source, clock):
    if mode in CAPACITY:
        return capacity_inputs(mode, quoted_source, clock)
    if mode not in MODES:
        raise ValueError('unknown recovery workload')
    if mode == 'recovery-seed':
        source = Path(__file__).resolve().parents[1] / 'tests/recovery-files.c'
        commands = (
            *quoted_source(source.read_bytes()),
            b'print -rn -- "$src" > reader.c; print "SOURCE $?"\r',
            b'print -r -- "keep my notes" > notes; print "NOTES $?"\r',
            b'print -rn -- "chapter two" > draft; print "DRAFT $?"\r',
            b'/bin/cc reader.c -o reader; print "BUILD $?"\r', ABSENT,
        )
    elif mode == 'recovery-cut':
        commands = (
            b'IFS= read -r -d n part < /dev/pkg/make/import; print "CUT $? $part"\r',
            ABSENT,
        )
    elif mode == 'recovery-install':
        return INSTALL
    else:
        commands = (VERIFY, b'/pkg/make --version; print "VERSION $?"\r')
    return (clock, *commands, READER, b'exit 0\r')


def markers(mode):
    if mode in CAPACITY:
        return capacity_markers(mode)
    if mode not in MODES:
        raise ValueError('unknown recovery workload')
    return {
        'recovery-seed': [b'SOURCE 0', b'NOTES 0', b'DRAFT 0', b'BUILD 0',
                          b'ABSENT', b'READ 0'],
        'recovery-cut': [b'CUT 0 i', b'ABSENT', b'READ 0'],
        'recovery-install': [b'installed make 4.4.1', b'INSTALL 0',
                             b'verified make 4.4.1', b'VERIFY 0', b'READ 0'],
        'recovery-cold': [b'verified make 4.4.1', b'VERIFY 0',
                          b'GNU Make 4.4.1', b'VERSION 0', b'READ 0'],
    }[mode]


def children(mode):
    if mode in CAPACITY:
        return [b'BUILD 0', b'FILL 0', b'READ 0'] if mode == 'capacity-seed' else [b'READ 0']
    return {
        'recovery-seed': [b'BUILD 0', b'READ 0'],
        'recovery-cut': [b'READ 0'],
        'recovery-install': [b'READ 0'],
        'recovery-cold': [b'VERSION 0', b'READ 0'],
    }[mode]


def check(raw, mode, transport, selected_inputs, check_serial_children):
    """Require exact observed results and complete per-process settlement."""
    expected = markers(mode)
    text = raw.replace(b'\r', b'')
    def require(ok, message):
        if not ok:
            raise ValueError(message)
    if transport.get('error') == 'serial session deadline':
        raise ValueError('serial session deadline reached before recovery completed')
    require(all(transport.get(key) for key in ('stdout_eof', 'stderr_eof',
                'host_stop_confirmed', 'group_absent', 'capture_complete'))
            and transport.get('status') == 'complete'
            and transport.get('terminal') == 'halt'
            and not transport.get('hangup_sent')
            and transport.get('input_bytes') == sum(map(len, selected_inputs)),
            'recovery input or shutdown incomplete')
    require(not any(marker in text for marker in
                    (b'AETHER PANIC:', b'NATIVE fault ', b'AETHER HASH FAIL', b'FS UNCERTAIN')),
            'recovery session fault')
    cursor = 0
    positions = {}
    for marker in expected:
        pattern = (rb'ABSENT [1-9][0-9]*' if marker == b'ABSENT' else re.escape(marker))
        matches = list(re.finditer(rb'(?m)^' + pattern + rb'\n', text))
        require(len(matches) == 1 and matches[0].start() >= cursor,
                'missing, repeated or reordered recovery result ' + str(marker))
        if marker.split()[0].isupper():
            require(len(re.findall(rb'(?m)^' + marker.split()[0] + rb' [^\n]*\n', text)) == 1,
                    'ambiguous recovery result ' + str(marker))
        positions[marker] = matches[0].start()
        cursor = matches[0].end()
    # Unexpected publication invalidates a cut even if its progress marker exists.
    if mode in ('recovery-seed', 'recovery-cut'):
        require(b'installed make 4.4.1\n' not in text
                and b'verified make 4.4.1\n' not in text,
                'unpublished Make unexpectedly succeeded')
        require(len(re.findall(rb'(?m)^ABSENT [^\n]*\n', text)) == 1,
                'ambiguous absent-package result')
    results = children(mode)
    check_serial_children(text, results, set(), [0] * len(results), positions, cursor)
    if mode in CAPACITY:
        return check_capacity(text, mode, positions, len(results) + 2)
    return dict(export='confirmed', clean_halt=True, reader_status=0,
                make=dict(zip(MODES, ('absent', 'interrupted', 'installed', 'verified')))[mode],
                reclaims=len(results) + 2)
