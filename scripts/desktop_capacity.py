# SPDX-License-Identifier: BSD-2-Clause
"""Serial inputs and evidence checks for one installed desktop capacity sequence."""
from pathlib import Path
import importlib
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
import recovery_workload as recovery

STAGES = ('seed', 'half', 'full', 'free', 'cold')
CATALOG = b'bytecount 0.1'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def boot_time(raw, elapsed):
    """Personal VM starts a new fixed RTC on each open, including reopens."""
    driver = importlib.import_module('run-development')
    base = 1791290040  # run-persistent-zsh.command, 2026-10-06 12:34:00 UTC
    require(0 <= elapsed < 180, 'outside desktop boot deadline')
    return driver.check_time(raw.replace(b'\r', b''), base, base + int(elapsed), None)


def mode(stage):
    require(stage in STAGES, 'unknown desktop capacity stage')
    return 'capacity-' + stage


def inventory(label):
    return (b'print "' + label + b' BEGIN"\r',
            b'pkg list; print "' + label + b' $?"\r')


def commands(stage, quoted_source, clock):
    """Return bounded serial lines. The caller performs recovery and shutdown."""
    selected = mode(stage)
    prefix = (clock, b'print "CAPACITY ' + stage.encode() + b'"\r')
    if stage == 'seed':
        prefix += (*inventory(b'BASE'), b'pkg import; print "IMPORT $?"\r')
        prefix += (b'print workdir > desktop-prompt; print "SAVED $?"\r',)
    prefix += (b'pkg verify; print "CATALOG $?"\r',)
    if stage == 'seed':
        source = ROOT / 'sys-init/tests/desktop-capacity.c'
        workload = (*quoted_source(source.read_bytes()),
                    b'print -rn -- "$src" > check.c; print "SOURCE $?"\r',
                    b'print -r -- "keep my notes" > notes; print "NOTES $?"\r',
                    b'/bin/cc < check.c > slot1; print "BUILD $?"\r',
                    b'pkg install slot1; print "ADD1 $?"\r',
                    b'mv slot1 slot2; print "MOVE1 $?"\r',
                    b'pkg run slot1 < notes > limit; print "FILL $?"\r')
    else:
        # The first snapshot is already installed. Replace #410's named
        # reader grants with a single inherited home input on every boot.
        workload = recovery.capacity_inputs(selected, quoted_source, clock)[1:-2]
        if stage == 'half':
            workload = workload[2:]
    reader = {'seed': 1, 'half': 4, 'full': 8, 'free': 9, 'cold': 9}[stage]
    return (*prefix, *workload, b'pkg run slot%d < limit; print "READ $?"\r' % reader,
            *inventory(b'FINAL'), b'cat notes; print "NOTE $?"\r',
            b'pkg verify; print "PRESERVED $?"\r',
            b'cat desktop-prompt; print "PREF $?"\r')


def outcomes(stage):
    tags = recovery.capacity_markers(mode(stage))
    if stage == 'seed':
        tags[3:3] = [b'installed slot1 local', b'ADD1 0', b'MOVE1 0']
    if stage == 'half':
        tags = tags[3:]
    return [*tags[:-1], b'EXACT', tags[-1]]


def marker(text, expected, after=0):
    matches = list(re.finditer(rb'(?m)^' + re.escape(expected) + rb'\n', text))
    require(len(matches) == 1 and matches[0].start() >= after,
            'missing, repeated or reordered result ' + repr(expected))
    return matches[0]


def package_list(text, label, expected):
    start = marker(text, label + b' BEGIN')
    end = marker(text, label + b' 0', start.end())
    body = text[start.end():end.start()]
    lines = body.splitlines()
    echoed = [i for i, line in enumerate(lines)
              if b'pkg list; print "' + label + b' $?"' in line]
    require(len(echoed) == 1, 'missing inventory command echo')
    rows = [line for line in lines[echoed[0] + 1:] if line]
    require(sorted(rows) == sorted(expected), 'wrong ' + label.decode() + ' package membership')
    require(len(re.findall(rb'(?m)^' + label + rb' [^\n]*\n', text)) == 2,
            'ambiguous ' + label.decode() + ' inventory')
    return end.end()


def check(serial, stage):
    """Validate command outcomes. The runner also checks processes and export."""
    selected = mode(stage)
    text = serial.replace(b'\r', b'')
    require(not any(tag in text for tag in (b'AETHER PANIC:', b'NATIVE fault ',
                                           b'AETHER HASH FAIL', b'FS UNCERTAIN')),
            'desktop capacity session fault')
    begin = marker(text, b'CAPACITY ' + stage.encode())
    require(len(re.findall(rb'(?m)^CAPACITY [^\n]*\n', text)) == 1,
            'ambiguous capacity stage')
    cursor = begin.end()
    if stage == 'seed':
        require(marker(text, b'BASE BEGIN').start() >= cursor, 'baseline before stage')
        cursor = package_list(text, b'BASE', [])
        cursor = marker(text, b'installed bytecount 0.1', cursor).end()
        cursor = marker(text, b'IMPORT 0', cursor).end()
        cursor = marker(text, b'SAVED 0', cursor).end()
    catalog = list(re.finditer(rb'(?m)^verified bytecount 0.1\n', text))
    require(len(catalog) == 2 and catalog[0].start() >= cursor,
            'catalog verification count or order')
    cursor = marker(text, b'CATALOG 0', catalog[0].end()).end()
    positions = {}
    # Reuse #410's ordered expectations. Absent paths must report the existing
    # status 1, so a different failure cannot substitute for absence.
    filtered = re.sub(rb'(?m)^' + re.escape(CATALOG) + rb'\n', b'', text)
    filtered_cursor = len(re.sub(rb'(?m)^' + re.escape(CATALOG) + rb'\n', b'', text[:cursor]))
    for expected in outcomes(stage):
        expected = b'ABSENT 1' if expected == b'ABSENT' else expected
        found = marker(filtered, expected, filtered_cursor)
        if b' ' in expected and expected.split()[0].isupper():
            require(len(re.findall(rb'(?m)^' + expected.split()[0] + rb' [^\n]*\n', filtered)) == 1,
                    'ambiguous capacity status ' + repr(expected))
        positions[expected] = found.start()
        filtered_cursor = found.end()
    if stage == 'full':
        require(b'installed slot9 local\n' not in text, 'unexpected ninth publication')
    recovery.check_capacity(filtered[:filtered_cursor], selected, positions,
                            len(recovery.children(selected)) + 2)
    names = {'seed': range(1, 2), 'half': range(1, 5), 'full': range(1, 9),
             'free': range(2, 10), 'cold': range(2, 10)}[stage]
    expected = [CATALOG, *[b'slot%d local' % number for number in names]]
    final = package_list(text, b'FINAL', expected)
    require(marker(text, b'FINAL BEGIN').start() >= marker(text, b'READ 0').end(),
            'final inventory before readback')
    note = marker(text, b'keep my notes', final)
    note_status = marker(text, b'NOTE 0', note.end())
    require(catalog[1].start() >= note_status.end(), 'catalog verification before final inventory')
    preserved = marker(text, b'PRESERVED 0', catalog[1].end())
    saved = marker(text, b'workdir', preserved.end())
    marker(text, b'PREF 0', saved.end())
    return dict(catalog='bytecount 0.1', local_count=len(names), reader_status=0)


def session(raw, stage):
    """Require one complete serial session on the installed desktop owner."""
    driver = importlib.import_module('run-development')
    observed = check(raw, stage)
    text = raw.replace(b'\r', b'')
    require(text.count(b'AETHER TTY SESSION v=1\n') == 1, 'wrong session count')
    require(not any(tag in text for tag in (b'kernel trap', b'NATIVE assertion',
                                           b'AETHER DEVELOPMENT FAIL', b'AETHER DESKTOP CONSOLE')),
            'unexpected session event')
    results = recovery.children(mode(stage))
    positions = {line: marker(text, line).start() for line in results}
    driver.check_serial_children(text, results, set(), [0] * len(results), positions,
                                 marker(text, b'PREF 0').end(), installed_desktop=True)
    return dict(observed, reclaims=len(results) + 2, preference='workdir')
