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


def inputs(mode, quoted_source, clock):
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
    return dict(export='confirmed', clean_halt=True, reader_status=0,
                make=dict(zip(MODES, ('absent', 'interrupted', 'installed', 'verified')))[mode],
                reclaims=len(results) + 2)
