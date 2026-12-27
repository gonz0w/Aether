# SPDX-License-Identifier: BSD-2-Clause
"""Opt-in base package commands and prompt-local child checks."""
import math
import re


def command(body, label):
    return body + b'; print "' + label + b' $?"\r'


CREATE = (command(b'print -rn -- tail > tail', b'TAILFILE'),
          command(b'v=""; print -rn -- ${(pl:4096::\\n:)v} > lf', b'LFFILE'))
# Reuse the existing LINES and EMPTY checks without repeating either read.
COUNTS = {
    command(b'/pkg/wc -l < /home/lines', b'LINES'): b'2',
    command(b'/pkg/wc -l < /home/empty', b'EMPTY'): b'0',
    command(b'/pkg/bytecount --decimal < /home/empty', b'BEMPTY'): b'0',
    command(b'/pkg/bytecount --decimal < /home/lines', b'BLINES'): b'12',
    command(b'/pkg/wc -l < /home/tail', b'WTAIL'): b'0',
    command(b'/pkg/bytecount --decimal < /home/tail', b'BTAIL'): b'4',
    command(b'/pkg/wc -l < /home/lf', b'WLF'): b'4096',
    command(b'/pkg/bytecount --decimal < /home/lf', b'BLF'): b'4096',
}
REFUSALS = (
    command(b'/pkg/wc < /home/lines', b'NOFLAG'),
    command(b'/pkg/wc -w < /home/lines', b'WORDS'),
    command(b'/pkg/wc -l lines < /home/lines', b'OPERANDWC'),
    command(b'/home/wc -l < /home/lines', b'HOMEWC'),
    command(b'/pkg/../pkg/wc -l < /home/lines', b'DOTWC'),
)
CASES = (*CREATE, *COUNTS, *REFUSALS)


def schedule(base, first):
    return (*base[:-1], *(CREATE if first else ()), *(cmd for cmd in COUNTS if cmd not in base),
            *REFUSALS, base[-1])


def check(output, cmd, label, prior, seen):
    """Check one echo, result and complete child lifetime before the next prompt."""
    rows = output.rstrip(b' ').removesuffix(b'%').removesuffix(b'\n').split(b'\n')
    echo = rows.pop(0)
    if echo not in (cmd[:-1], b'\x1b[?2004h' + cmd[:-1] + b'\x1b[?2004l'):
        raise ValueError('wrong paired command echo')
    if cmd in CREATE:
        if rows != [label + b' 0']:
            raise ValueError('failed paired input creation')
        return
    if len(rows) != (10 if cmd in REFUSALS else 11):
        raise ValueError('unexpected paired output')
    end = re.fullmatch(rb'NATIVE terminal slot=([2-9]) generation=([1-9]\d*) kind=1 detail=(0|126|127)', rows[-9])
    if not end or end.group(1, 2) in seen or int(end[2]) > 48 or rows[-1] != label + b' ' + end[3]:
        raise ValueError('wrong paired child or status')
    slot, generation, status = end.groups()
    seen.add((slot, generation))
    who = b'slot=%s generation=%s' % (slot, generation)
    if cmd in REFUSALS:
        path = cmd.split()[0]
        if status == b'0' or rows[0] not in (b'zsh: ' + reason + b': ' + path for reason in
                (b'argument list too long', b'permission denied', b'no such file or directory')):
            raise ValueError('missing wc refusal')
    else:
        admit = re.fullmatch(rb'NATIVE MEMORY admitted ' + who + rb' used=([1-9]\d*) remaining=(\d+)', rows[0])
        if not admit or int(admit[1]) + int(admit[2]) != 640 or status != b'0' or rows[1] != COUNTS[cmd]:
            raise ValueError('wrong paired admission or count')
    for phase, row in enumerate(rows[-8:-1], 1):
        selected = slot if phase == 1 else b'10'
        if row != b'NATIVE CLEANUP v=1 %s phase=%d selected=%s pages=640 reclaimed=%d' % (
                who, phase, selected, prior + (phase == 7)):
            raise ValueError('incomplete paired cleanup')


def intervals(inputs, times, transport):
    """Partition transport wall time. An observed interval does not imply success."""
    stages = transport['input_stages']
    stop = transport['stop_started_seconds']
    elapsed = transport['elapsed_seconds']
    halt = transport['terminal'] == 'halt'
    if len(times) != len(stages) or len(times) > len(inputs) or (halt and len(times) != len(inputs)):
        raise ValueError('inconsistent paired timing stages')
    prior = 0
    for stamp in (*times, stop, elapsed):
        if not math.isfinite(stamp) or stamp < prior:
            raise ValueError('invalid paired clock')
        prior = stamp
    for i, stage in enumerate(stages):
        size = len(inputs[i])
        accepted = stage['accepted_bytes']
        if (stage['input_bytes'] != size or not 0 <= accepted <= size
                or (accepted != size and (halt or i + 1 < len(stages)))):
            raise ValueError('inconsistent paired input progress')
    boundaries = [*times, stop]
    return dict(startup_seconds=boundaries[0], cleanup_seconds=elapsed - stop,
                command_seconds=[end - start for start, end in zip(times, boundaries[1:])],
                last_boundary='halt' if halt else 'interrupted')
