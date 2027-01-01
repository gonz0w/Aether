#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Boot a development ISO with private storage or an explicit diskless rescue check."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import importlib
import io
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time

import paired_counts
import persistent_zsh_serial as serial
from persistent_zsh_serial import (capture, HALT, INTERRUPT_CHECK, TERMINAL_INPUTS, TTY_HANGUP,
                                   PIPELINE_INPUTS, RESCUE_PROMPT, RESCUE_LIFECYCLE, RESCUE_PAUSE,
                                   RESCUE_TR, TR_EXEC, TR_ECHO, SET_CASES, RESCUE_SET,
                                   TOYBOX_STEPS, RESCUE_COMPLETE)

boot = importlib.import_module('run-persistent-zsh')
require = boot.require
ROOT = boot.ROOT
sys.path.insert(0, str(ROOT / 'pkg-mgr'))
import development_bundle
import recovery_workload
PROMPT = b'AETHER-ZSH> '
STORAGE_CHECK = 'rescue-storage'
RESCUE_CHECKS = ('rescue', 'rescue-lifecycle', STORAGE_CHECK)
DISKLESS_CHECK = 'rescue-diskless'
TOOLS_CHECK = 'rescue-tools'
APPLETS_CHECK = 'rescue-applets'
TR_CHECK = 'rescue-tr'
SET_CHECK = 'rescue-set'
SET_ISO = '18696b54535aa64ff05e3891fb997348e969574c7aadb72e8b0533764ae68ddd'
COMPLETE_CHECK = 'rescue-complete'
COMPLETE_ISO = '67e335589d64e94ab251503d2d2b98ddb7377294d8f7fd634b7df03355ce633f'
DISK_FREE_CHECKS = (DISKLESS_CHECK, TOOLS_CHECK, APPLETS_CHECK, TR_CHECK, SET_CHECK, COMPLETE_CHECK)
RESCUE_STEPS = (
    (b'echo "$0|$ZSH_VERSION|$-|$HOME|$ENV|$TERM|$ZDOTDIR"\r', b'sh|5.9.2|is||||'),
    (b'echo "clean${HOME+x}${ENV+x}${TERM+x}${ZDOTDIR+x}$CDPATH"\r', b'clean'),
    (b'status=ok; path=local; echo "$status|$path|$PATH"\r', b'ok|local|/nonexistent'),
    (b'x="a b"; set -- $x; echo "$#|$1|$2|"no-match-*\r', b'2|a|b|no-match-*'),
)
RESCUE_INPUTS = tuple(command for command, _ in RESCUE_STEPS) + (b'exit 0\r',)
# These reads stop at EOF (1). Brackets expose truncation and trailing bytes.
FILE_ISO = '7969976f29ccab3412b6d24144a761319a8ad605758d76f1e2f7abcc7b3556c6'
FILE_SEED = 'rescue-files'
FILE_RESTORE = 'rescue-restore'
FILE_VERIFY = 'rescue-verify'
FILE_ID = (RESCUE_STEPS[0][0], RESCUE_STEPS[0][1] + b'\n')
FILE_EXIT = (b'exit 0\r', b'')
READ_ACTIVE = b'''IFS= read -r -d '' a < /home/active; echo "ACTIVE $? [$a]"\r'''
READ_BACKUP = (b'''IFS= read -r -d '' b < /home/backup; echo "BACKUP $? [$b]"\r''',
               b'BACKUP 1 [mode=safe]\n')
GOOD = (READ_ACTIVE, b'ACTIVE 1 [mode=safe]\n')
DAMAGED = (READ_ACTIVE, b'ACTIVE 1 [bad]\n')
FILE_STEPS = {
    FILE_SEED: (
        FILE_ID,
        (b'test -e /home/active; echo "ACTIVE EXISTS $?"\r', b'ACTIVE EXISTS 1\n'),
        (b'test -e /home/backup; echo "BACKUP EXISTS $?"\r', b'BACKUP EXISTS 1\n'),
        (b'printf mode=safe > /home/active; echo "CREATE $?"\r', b'CREATE 0\n'),
        GOOD,
        (b'printf %s "$a" > /home/backup; echo "SAVE $?"\r', b'SAVE 0\n'),
        READ_BACKUP,
        (b'[ "$b" = mode=safe ] && printf bad > /home/active; echo $?\r', b'0\n'),
        DAMAGED, FILE_EXIT),
    FILE_RESTORE: (
        FILE_ID, DAMAGED, READ_BACKUP,
        (b'[ "$b" = mode=safe ] && printf %s "$b" > /home/active; echo $?\r', b'0\n'),
        GOOD, FILE_EXIT),
    FILE_VERIFY: (FILE_ID, GOOD, READ_BACKUP, FILE_EXIT),
}
FILE_INPUTS = {mode: tuple(line for line, _ in steps) for mode, steps in FILE_STEPS.items()}


DISKLESS_STEPS = (
    RESCUE_STEPS[0],
    (b"printf 'PRINTF:%s:%d\\n' ok 7\r", b'PRINTF:ok:7'),
    (b'test 4 -eq 4; echo "TEST $?"\r', b'TEST 0'),
    (b'[ yes = yes ]; echo "BRACKET $?"\r', b'BRACKET 0'),
    (b'true; echo "TRUE $?"\r', b'TRUE 0'),
    (b'false; echo "FALSE $?"\r', b'FALSE 1'),
    (b'echo ECHO ok\r', b'ECHO ok'),
    (b'pwd; echo "PWD $?"\r', b'/\nPWD 0'),
    (b'test -e /home; echo "HOME $?"\r', b'HOME 1'),
    (b'test -e /pkg; echo "PKG $?"\r', b'PKG 1'),
)
DISKLESS_INPUTS = tuple(command for command, _ in DISKLESS_STEPS) + (b'exit 0\r',)
TOOLS_STEPS = (
    (RESCUE_STEPS[0][0], RESCUE_STEPS[0][1], None),
    *TOYBOX_STEPS[:4],
    (b'/bin/toybox; echo "DENIED $?"\r', b'zsh: permission denied: /bin/toybox\nDENIED 126', 126),
)
TOOLS_INPUTS = tuple(command for command, _, _ in TOOLS_STEPS) + (b'exit 0\r',)
APPLETS_STEPS = (
    TOOLS_STEPS[0],
    *TOYBOX_STEPS[4:],
)
APPLETS_INPUTS = tuple(command for command, _, _ in APPLETS_STEPS) + (b'exit 0\r',)
TR_STEPS = (TOOLS_STEPS[0], (RESCUE_TR[1], b'TR 0', 0))
SET_STEPS = (TOOLS_STEPS[0],) + tuple(
    (line, command.split()[0] + b' %d' % status, status)
    for line, (command, _, status, _) in zip(
        (item for item in RESCUE_SET if item.startswith(b'/bin/')), SET_CASES))
COMPLETE_STEPS = SET_STEPS + TOYBOX_STEPS
DISK_FREE_INPUTS = {COMPLETE_CHECK: RESCUE_COMPLETE, SET_CHECK: RESCUE_SET, TR_CHECK: RESCUE_TR, DISKLESS_CHECK: DISKLESS_INPUTS, TOOLS_CHECK: TOOLS_INPUTS, APPLETS_CHECK: APPLETS_INPUTS}
STORAGE_ISO = 'f6ade88162c5bbffae7f132ac08e35983a44929b5ba7565e538ff55d0f99fd69'
STORAGE_GOOD = b'zulu\nAether new\n'


def file_hash(data):
    return hashlib.sha256(data).hexdigest().encode() + b'  -\n'


# The argument vectors stay fixed. Only sh opens the named files.
STORAGE_CASES = (
    (b'echo TOOLS ok >/home/active', 68, b''),
    (b'sha256sum </home/active', 58, file_hash(b'TOOLS ok\n')),
    (b'sed s/old/new/g </home/seed >/home/active', 91, b''),
    (b'grep -F Aether </home/active', 112, b'Aether new\n'),
    (b"awk '{print $1}' </home/active", 108, b'zulu\nAether\n'),
    (b'sort --parallel=1 -S 64K </home/active', 82, b'Aether new\nzulu\n'),
    (b"tr -d '[:space:]' </home/active >/home/tiny", 55, b''),
    (b'sha256sum </home/tiny', 58, file_hash(b'zuluAethernew')),
    (b'tail -n 2 </home/active >/home/backup', 63, b''),
    (b'sha256sum </home/backup', 58, file_hash(STORAGE_GOOD)),
    (b"printf 'TOOL:%s:%d\\n' ok 7 >/home/active", 68, b''),
    (b'sha256sum </home/active', 58, file_hash(b'TOOL:ok:7\n')),
    (b'tail -n 2 </home/backup >/home/active', 63, b''),
    (b'sha256sum </home/active', 58, file_hash(STORAGE_GOOD)),
)
STORAGE_STEPS = (TOOLS_STEPS[0],
                 (b"printf 'zulu\\nAether old\\n' >/home/seed; echo $?\r", b'0', None)) + tuple(
    (b'/bin/' + command + b'; echo "RC $?"\r', output + b'RC 0', 0)
    for command, _, output in STORAGE_CASES)
STORAGE_INPUTS = tuple(line for line, _, _ in STORAGE_STEPS) + (b'exit 0\r',)
PATH_ISO = 'e5781110644954560f2b603a13e1d34ed468253a1ecac22bf7e8c5c6237c659d'
PATH_ROLE = 'development-rescue-paths'
PATH_SEED = 'rescue-paths'
PATH_RESTORE = 'rescue-paths-restore'
PATH_VERIFY = 'rescue-paths-verify'


def path_tool(command, output=b''):
    return (b'/bin/' + command + b'; echo "RC $?"\r', output + b'RC 0', 0)


def path_exists(name, present):
    return (b'test -e /home/' + name + b'; echo "EXISTS $?"\r',
            b'EXISTS 0' if present else b'EXISTS 1', None)


PATH_LIST = path_tool(b'ls /home/active', b'/home/active\n')
PATH_READ = path_tool(b'cat /home/active', b'mode=safe\n')
PATH_BACKUP = path_tool(b'sha256sum </home/backup', file_hash(b'mode=safe\n'))
PATH_MOVED = path_tool(b'sha256sum </home/moved', file_hash(b'damaged\n'))
PATH_STEPS = {
    PATH_SEED: (TOOLS_STEPS[0], path_exists(b'active', False), path_exists(b'backup', False),
                path_exists(b'moved', False),
                (b'echo mode=safe >/home/backup; echo $?\r', b'0', None),
                (b'echo damaged >/home/active; echo $?\r', b'0', None),
                PATH_BACKUP, PATH_LIST, path_tool(b'cat /home/active', b'damaged\n'),
                path_tool(b'mv /home/active /home/moved'), path_exists(b'active', False), PATH_MOVED),
    PATH_RESTORE: (TOOLS_STEPS[0], path_exists(b'active', False), PATH_MOVED, PATH_BACKUP,
                   path_tool(b'cp /home/backup /home/active'), PATH_READ, PATH_LIST,
                   path_tool(b'rm /home/moved'), path_exists(b'moved', False)),
    PATH_VERIFY: (TOOLS_STEPS[0], PATH_LIST, PATH_READ, PATH_BACKUP, path_exists(b'moved', False)),
}
PATH_INPUTS = {mode: tuple(line for line, _, _ in steps) + (b'exit 0\r',)
               for mode, steps in PATH_STEPS.items()}
PATH_PAGES = {b'cat': 68, b'cp': 70, b'ls': 86, b'mv': 71, b'rm': 60, b'sha256sum': 58}

NAME_ISO = 'aac2225e74b091c85d60701573a2fb3ac4fd62c7249f9b1dd3a275e28df6885b'
NAME_ROLE = 'development-rescue-names'
NAME_SEED = 'rescue-names'
NAME_RESTORE = 'rescue-names-restore'
NAME_VERIFY = 'rescue-names-verify'
NAME_MODES = (NAME_SEED, NAME_RESTORE, NAME_VERIFY)


INSPECT_ISO = '578ff1c6a7d712b2b6a8a88861486670861f2c99b30ee1bfc75e8759c9037d83'
INSPECT_ROLE = 'development-rescue-inspect'
INSPECT_SEED = 'rescue-inspect'
INSPECT_VERIFY = 'rescue-inspect-verify'
INSPECT_MODES = (INSPECT_SEED, INSPECT_VERIFY)
TRANSFORM_ISO = '6c92289ed00666e94c84ebacdd305ab8cbf8754d132ab34553c231541ca5c9e4'
TRANSFORM_ROLE = 'development-rescue-transform'
TRANSFORM_SEED = 'rescue-transform'
TRANSFORM_RESTORE = 'rescue-transform-restore'
TRANSFORM_VERIFY = 'rescue-transform-verify'
TRANSFORM_MODES = (TRANSFORM_SEED, TRANSFORM_RESTORE, TRANSFORM_VERIFY)
DIRS_ISO = 'cd1f5961d0f712b64615290b83441afd368bd006de1262e15d586865254e7246'
DIRS_ROLE = 'development-rescue-dirs'
DIRS_SEED = 'rescue-dirs'
DIRS_REMOVE = 'rescue-dirs-remove'
DIRS_VERIFY = 'rescue-dirs-verify'
DIRS_MODES = (DIRS_SEED, DIRS_REMOVE, DIRS_VERIFY)
BACKUP_ISO = 'd53b6e7e7ecb638a00a219a79cb8497e1dc9a1523ba18be118f9ed4e54b215d7'
BACKUP_ROLE = 'development-rescue-backup'
BACKUP_SEED = 'rescue-backup'
BACKUP_RESTORE = 'rescue-backup-restore'
BACKUP_VERIFY = 'rescue-backup-verify'
BACKUP_MODES = (BACKUP_SEED, BACKUP_RESTORE, BACKUP_VERIFY)
SELECT_ISO = '403887b98fe0acbfaf56af5eb638badabc8364bfb9b78a1d78b41c36b692e9c1'
SELECT_ROLE = 'development-rescue-select'
SELECT_SEED = 'rescue-select'
SELECT_RESTORE = 'rescue-select-restore'
SELECT_VERIFY = 'rescue-select-verify'
SELECT_MODES = (SELECT_SEED, SELECT_RESTORE, SELECT_VERIFY)
MOVE_ISO = '1c457a794b2f3625a12011a57ab653750b7437e36ecb4595f9b98f158eb596c5'
MOVE_ROLE = 'development-rescue-move'
MOVE_SEED = 'rescue-move'
MOVE_RESTORE = 'rescue-move-restore'
MOVE_VERIFY = 'rescue-move-verify'
MOVE_MODES = (MOVE_SEED, MOVE_RESTORE, MOVE_VERIFY)
DAMAGE_CHECK = 'rescue-damage'
INTERRUPT_SEED = 'rescue-interrupt'
INTERRUPT_ROLLBACK = 'rescue-interrupt-rollback'
INTERRUPT_VERIFY = 'rescue-interrupt-verify'
INTERRUPT_MODES = (INTERRUPT_SEED, INTERRUPT_ROLLBACK, INTERRUPT_VERIFY)
POWER_SEED = 'rescue-power-seed'
POWER_CUT = 'rescue-power-cut'
POWER_RECOVER = 'rescue-power-recover'
POWER_VERIFY = 'rescue-power-verify'
POWER_RECOVERY_MODES = (POWER_RECOVER, POWER_VERIFY)
# Recovery image built from the separate ACTIVE-only engine and sealed payloads.
POWER_RECOVERY_ISO = '85424c70c56e75ce5a84a5a040a2844a8ad4dd825a7940f052bf5eb9018bb373'
POWER_CUT_RECEIPT = 'dd9a26fdb40547031d3cdebac11aadd83cdca6be541f4fef8788e2fd4c253fa0'
POWER_REMOUNT = '07959f143db8c8319cf1bdbf508822cd442cbf7e56a044a81ddb3e5ed35537b5'
POWER_CUT_DISK = 'f00d33876cc1f7f2e1ad8c6f689ad6b605a8639e78e92a8d41d53592e12b7592'
POWER_NAMES = ('safe', 'copy', 'live')
SELECTED_MODES = (*POWER_RECOVERY_MODES, POWER_SEED, *INTERRUPT_MODES, *MOVE_MODES, *SELECT_MODES, *BACKUP_MODES, *NAME_MODES, *INSPECT_MODES, *TRANSFORM_MODES, *DIRS_MODES)
INSPECT_PAGES = {**PATH_PAGES, b'grep': 112, b'sed': 92, b'tail': 63, b'sha256sum': 59, b'cmp': 64}


TRANSFORM_PAGES = {**INSPECT_PAGES, b'head': 68, b'wc': 68, b'sort': 82, b'awk': 108, b'tr': 55}


DIRS_PAGES = {b'mkdir': 68, b'rmdir': 68, b'ls': 86, b'find': 129, b'chmod': 59}


BACKUP_PAGES = {**INSPECT_PAGES, **DIRS_PAGES, b'cmp': 65}


def selected_profile(mode):
    if mode in POWER_RECOVERY_MODES:
        return POWER_RECOVERY_MODES, MOVE_ROLE, POWER_RECOVERY_ISO if mode == POWER_RECOVER else MOVE_ISO
    if mode in (POWER_SEED, POWER_CUT):
        return (POWER_SEED, POWER_CUT), MOVE_ROLE, MOVE_ISO
    if mode in INTERRUPT_MODES:
        return INTERRUPT_MODES, MOVE_ROLE, MOVE_ISO
    if mode in MOVE_MODES:
        return MOVE_MODES, MOVE_ROLE, MOVE_ISO
    if mode in SELECT_MODES:
        return SELECT_MODES, SELECT_ROLE, SELECT_ISO
    if mode in BACKUP_MODES:
        return BACKUP_MODES, BACKUP_ROLE, BACKUP_ISO
    if mode in DIRS_MODES:
        return DIRS_MODES, DIRS_ROLE, DIRS_ISO
    if mode in TRANSFORM_MODES:
        return TRANSFORM_MODES, TRANSFORM_ROLE, TRANSFORM_ISO
    if mode in INSPECT_MODES:
        return INSPECT_MODES, INSPECT_ROLE, INSPECT_ISO
    return NAME_MODES, NAME_ROLE, NAME_ISO


def name_steps(mode, names):
    """Validate before constructing any serial input, including receipt replay."""
    count = 1 if mode in DIRS_MODES else 3
    require(isinstance(names, (list, tuple)) and len(names) == count
            and all(isinstance(n, str) and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,15}', n)
                    and '..' not in n for n in names) and len(set(names)) == count,
            'expected one flat directory name' if count == 1 else 'expected three distinct flat rescue filenames')
    paths = [b'/home/' + n.encode('ascii') for n in names]

    def tool(command, output=b'', status=0):
        return (b'/bin/' + command + b'; echo $?\r', output + b'%d' % status, status)

    def denied(command):
        return (b'/bin/' + command + b'; echo $?\r',
                b'zsh: permission denied: /bin/' + command.split()[0] + b'\n126', 126)

    def absent(path):
        return path_exists(path[6:], False)

    def checksum(path, content):
        digest = hashlib.sha256(content).hexdigest().encode()
        return tool(b'sha256sum ' + path, digest + b'  ' + path + b'\n')


    if mode in POWER_RECOVERY_MODES:
        require(tuple(names) == POWER_NAMES, 'wrong rescue power operands')
        initial = (TOOLS_STEPS[0],
                   tool(b'ls -1 /home/safe', b'copy\n'),
                   checksum(b'/home/live', b'stable\n'),
                   checksum(b'/home/safe/copy', b'stable\n'),
                   tool(b'cmp /home/live /home/safe/copy'))
        if mode == POWER_RECOVER:
            return (*initial, (b'echo damaged >/home/live; echo $?\r', b'0', None),
                    checksum(b'/home/live', b'damaged\n'),
                    checksum(b'/home/safe/copy', b'stable\n'),
                    tool(b'rm /home/live'), absent(b'/home/live'),
                    tool(b'cp /home/safe/copy /home/live'),
                    checksum(b'/home/live', b'stable\n'),
                    tool(b'cmp /home/live /home/safe/copy'),
                    tool(b'ls -1 /home/safe', b'copy\n'))
        return (*initial, tool(b'cat /home/live', b'stable\n'),
                tool(b'cat /home/safe/copy', b'stable\n'))

    if mode == POWER_SEED:
        require(tuple(names) == POWER_NAMES, 'wrong rescue power operands')
        directory, child, target = paths
        backup = directory + b'/' + child[6:]
        return (TOOLS_STEPS[0], absent(directory), absent(target),
                (b'echo stable >/home/live; echo $?\r', b'0', None),
                tool(b'mkdir ' + directory), tool(b'cp ' + target + b' ' + backup),
                tool(b'ls -1 ' + directory, b'copy\n'), checksum(target, b'stable\n'),
                checksum(backup, b'stable\n'), tool(b'cmp ' + target + b' ' + backup))

    if mode in MOVE_MODES or mode in INTERRUPT_MODES:
        left, right, source = paths
        live, staged = (folder + b'/' + source[6:] for folder in (left, right))
        saved, retained = left + b'/old', right + b'/new'
        require(source[6:] not in (b'old', b'new'), 'reserved move name')
        require(max(map(len, (live, staged, saved, retained))) <= 22, 'move relative path exceeds 16 bytes')
        original, update = b'mode=safe\n', b'mode=new\n'

        def listing(folder, *files):
            output = b''.join(path.split(b'/')[-1] + b'\n' for path in sorted(files))
            return tool(b'ls -1 ' + folder, output)

        def move(src, dst):
            return tool(b'mv ' + src + b' ' + dst)

        interrupted = (listing(left, saved), listing(right, staged),
                       checksum(saved, original), checksum(staged, update))
        recovered = (listing(left, live), listing(right, retained),
                     checksum(live, original), checksum(retained, update),
                     tool(b'cmp ' + source + b' ' + retained))
        installed = (listing(left, saved, live), listing(right), checksum(saved, original),
                     checksum(live, update), tool(b'cmp ' + source + b' ' + live))
        if mode in (MOVE_SEED, INTERRUPT_SEED):
            seed = (TOOLS_STEPS[0], absent(left), absent(right), absent(source),
                    tool(b'mkdir ' + left), tool(b'mkdir ' + right),
                    (b'echo mode=safe >' + source + b'; echo $?\r', b'0', None),
                    tool(b'cp ' + source + b' ' + live),
                    (b'echo mode=new >' + source + b'; echo $?\r', b'0', None),
                    tool(b'cp ' + source + b' ' + staged))
            if mode == INTERRUPT_SEED:
                return (*seed, move(live, saved), move(staged, live),
                        (RESCUE_PAUSE[0], b'WAIT\n\x03', None),
                        (RESCUE_PAUSE[2], b'130', None), *installed)
            return (*seed, tool(b'mv ' + staged + b' ' + live,
                         b"mv: cannot overwrite '" + live + b"': File exists\n", 1),
                    checksum(live, original), checksum(staged, update),
                    move(live, saved), *interrupted,
                    denied(b'mv ' + saved + b' ' + saved),
                    denied(b'mv ' + source + b' ' + live),
                    denied(b'mv ' + staged + b' ' + source),
                    denied(b'mv ' + staged + b' /home/a/../x'),
                    denied(b'mv ' + saved + b' /pkg/x'))
        if mode == INTERRUPT_ROLLBACK:
            return (TOOLS_STEPS[0], *installed,
                    tool(b'mv ' + saved + b' ' + live,
                         b"mv: cannot overwrite '" + live + b"': File exists\n", 1),
                    tool(b'mv ' + staged + b' ' + retained,
                         b"mv: cannot stat '" + staged + b"': No such file or directory\n", 1),
                    *installed, move(live, retained), move(saved, live), *recovered)
        if mode == MOVE_RESTORE:
            return (TOOLS_STEPS[0], *interrupted, move(staged, live),
                    tool(b'mv ' + staged + b' ' + retained,
                         b"mv: cannot stat '" + staged + b"': No such file or directory\n", 1),
                    *installed,
                    move(live, retained), move(saved, live), *recovered)
        return (TOOLS_STEPS[0], *recovered, tool(b'rm ' + retained), listing(right),
                tool(b'rmdir ' + right), absent(right), checksum(live, original),
                tool(b'rm ' + source), tool(b'cp ' + live + b' ' + source),
                tool(b'cmp ' + source + b' ' + live), tool(b'rm ' + live),
                listing(left), tool(b'rmdir ' + left), absent(left), checksum(source, original))

    if mode in SELECT_MODES:
        target, sibling, directory = paths
        first, second = (directory + b'/' + path[6:] for path in (target, sibling))
        require(max(len(first), len(second)) <= 22, 'backup relative path exceeds 16 bytes')
        original, other = b'mode=safe\n', b'keep=other\n'

        def listing(*files):
            output = b''.join(name[6:] + b'\n' for name in sorted(files))
            return tool(b'ls -1 ' + directory, output)

        both = listing(target, sibling)
        remaining = listing(sibling)
        intact = checksum(target, original)
        saved = checksum(first, original)
        equal = tool(b'cmp ' + target + b' ' + first)
        unchanged = (checksum(sibling, other), checksum(second, other),
                     tool(b'cmp ' + sibling + b' ' + second))
        if mode == SELECT_SEED:
            return (TOOLS_STEPS[0], absent(target), absent(sibling), absent(directory),
                    (b'echo mode=safe >' + target + b'; echo $?\r', b'0', None),
                    (b'echo keep=other >' + sibling + b'; echo $?\r', b'0', None),
                    tool(b'mkdir ' + directory), listing(),
                    tool(b'cp ' + sibling + b' ' + second),
                    tool(b'cp ' + target + b' ' + first), both, saved, equal, *unchanged,
                    tool(b'rmdir ' + directory, b'rmdir: ' + directory + b': Directory not empty\n', 1),
                    (b'echo damaged >' + target + b'; echo $?\r', b'0', None),
                    checksum(target, b'damaged\n'), saved,
                    denied(b'ls -1 /home/..'), denied(b'ls -1 ' + first),
                    denied(b'ls -R ' + directory), denied(b'ls -1 /pkg'),
                    denied(b'rm /home/a/b/c'))
        if mode == SELECT_RESTORE:
            return (TOOLS_STEPS[0], both, checksum(target, b'damaged\n'), saved, *unchanged,
                    tool(b'rm ' + target), absent(target), tool(b'cp ' + first + b' ' + target),
                    intact, equal, tool(b'rm ' + first), remaining, *unchanged)
        return (TOOLS_STEPS[0], remaining, intact, tool(b'cat ' + target, original),
                *unchanged, tool(b'rm ' + second), listing(), tool(b'rmdir ' + directory),
                absent(directory), intact, checksum(sibling, other))

    if mode in BACKUP_MODES:
        active, directory, leaf = paths
        backup = directory + b'/' + leaf[6:]
        require(len(backup) <= 22, 'backup relative path exceeds 16 bytes')
        original = b'mode=safe\n'
        intact = checksum(active, original)
        saved = checksum(backup, original)
        equal = tool(b'cmp ' + active + b' ' + backup)
        read = tool(b'cat ' + backup, original)
        if mode == BACKUP_SEED:
            return (TOOLS_STEPS[0], absent(active), absent(directory),
                    (b'echo mode=safe >' + active + b'; echo $?\r', b'0', None),
                    tool(b'mkdir ' + directory), tool(b'cp ' + active + b' ' + backup),
                    read, equal, tool(b'rmdir ' + directory,
                                      b'rmdir: ' + directory + b': Directory not empty\n', 1),
                    saved, (b'echo damaged >' + active + b'; echo $?\r', b'0', None),
                    checksum(active, b'damaged\n'), saved,
                    denied(b'cat /home/../x'), denied(b'rm /home/a/b/c'),
                    denied(b'cp /home/d/a /home/d/b'), denied(b'cmp /pkg/x ' + backup),
                    denied(b'sha256sum /home/a/.bad'))
        if mode == BACKUP_RESTORE:
            return (TOOLS_STEPS[0], checksum(active, b'damaged\n'), saved, read,
                    tool(b'rm ' + active), absent(active), tool(b'cp ' + backup + b' ' + active),
                    intact, equal, tool(b'rm ' + backup), tool(b'rmdir ' + directory),
                    absent(directory), intact)
        return (TOOLS_STEPS[0], absent(directory), intact, tool(b'cat ' + active, original))

    if mode in DIRS_MODES:
        directory = paths[0]
        create = tool(b'mkdir ' + directory)
        remove = tool(b'rmdir ' + directory)
        listed = tool(b'ls -d ' + directory, directory + b'\n')

        def permissions(actual):
            # Require both a positive match and silence for the other mode.
            return tuple(tool(b'find ' + directory + b' -maxdepth 0 -type d -perm ' + bits,
                              directory + b'\n' if bits == actual else b'')
                         for bits in (b'0700', b'0755'))

        private = permissions(b'0700')
        shared = permissions(b'0755')
        if mode == DIRS_SEED:
            return (TOOLS_STEPS[0], absent(directory), create, listed, *private,
                    tool(b'chmod 755 ' + directory), *shared,
                    denied(b'mkdir /home/a/b'), denied(b'rmdir /home/..'),
                    denied(b'ls -d /pkg'), denied(b'find ' + directory + b' -print'),
                    denied(b'chmod 777 ' + directory))
        if mode == DIRS_REMOVE:
            return (TOOLS_STEPS[0], listed, *shared, tool(b'chmod 700 ' + directory),
                    *private, remove, absent(directory))
        return (TOOLS_STEPS[0], absent(directory), create, *private, remove, absent(directory))

    active, backup, moved = paths
    if mode in TRANSFORM_MODES:
        output = moved
        original = b'z 3\na 1\nb 2\n'

        def transform(command, expected):
            return (tool(command + active + b' >' + output),
                    tool(b'cat ' + output, expected))

        saved = checksum(backup, original)
        intact = checksum(active, original)
        compact = checksum(output, b'z3a1b2')
        equal = tool(b'cmp ' + active + b' ' + backup)
        if mode == TRANSFORM_SEED:
            return (TOOLS_STEPS[0], absent(active), absent(backup), absent(output),
                    (b"printf 'z 3\\na 1\\nb 2\\n' >" + active + b'; echo $?\r', b'0', None),
                    tool(b'cp ' + active + b' ' + backup),
                    *transform(b'head -n 2 ', b'z 3\na 1\n'),
                    *transform(b'wc -l ', b'3 ' + active + b'\n'),
                    *transform(b'sort --parallel=1 -S 64K ', b'a 1\nb 2\nz 3\n'),
                    *transform(b"awk '{print $1}' ", b'z\na\nb\n'),
                    tool(b"tr -d '[:space:]' <" + active + b' >' + output),
                    compact, intact, equal,
                    (b'echo damaged >' + active + b'; echo $?\r', b'0', None),
                    denied(b'head -n 2 /home/../pkg'), denied(b'wc -l /home/a/b'),
                    denied(b'sort --parallel=1 -S 64K /pkg/x'),
                    denied(b'awk -f ' + active), denied(b"tr -d '[:space:]' " + active))
        if mode == TRANSFORM_RESTORE:
            return (TOOLS_STEPS[0], checksum(active, b'damaged\n'), saved, compact,
                    tool(b'rm ' + active), absent(active),
                    tool(b'cp ' + backup + b' ' + active), intact, equal)
        return (TOOLS_STEPS[0], intact, saved, equal, compact,
                tool(b'head -n 2 ' + active, b'z 3\na 1\n'),
                tool(b'wc -l ' + active, b'3 ' + active + b'\n'))

    if mode in INSPECT_MODES:
        data = b'a\nAether old\nz\n'
        digest = hashlib.sha256(data).hexdigest().encode()
        checks = (
            tool(b'grep -F Aether ' + active, b'Aether old\n'),
            tool(b'grep -F Aether ' + moved, status=1),
            tool(b'sed s/old/new/g ' + active, b'a\nAether new\nz\n'),
            tool(b'tail -n 2 ' + active, b'Aether old\nz\n'),
            tool(b'sha256sum ' + active, digest + b'  ' + active + b'\n'),
            tool(b'cmp ' + active + b' ' + backup),
            tool(b'cmp ' + active + b' ' + moved,
                 active + b' ' + moved + b' differ: char 1, line 1\n', 1),
        )
        if mode == INSPECT_VERIFY:
            return (TOOLS_STEPS[0], *checks)
        return (TOOLS_STEPS[0], absent(active), absent(backup), absent(moved),
                (b"printf 'a\\nAether old\\nz\\n' >" + active + b'; echo $?\r', b'0', None),
                tool(b'cp ' + active + b' ' + backup),
                (b'echo other >' + moved + b'; echo $?\r', b'0', None),
                *checks, denied(b'grep -F Aether /home/../pkg'),
                denied(b'sed -i ' + active), denied(b'tail -n 2 /home/a/b'),
                denied(b'sha256sum /pkg/x'), denied(b'cmp ' + active + b' ' + active))

    good = tool(b'cat ' + active, b'mode=safe\n')
    saved = tool(b'cat ' + backup, b'mode=safe\n')
    bad = tool(b'cat ' + moved, b'damaged\n')
    listed = tool(b'ls ' + active, active + b'\n')
    if mode == NAME_SEED:
        return (TOOLS_STEPS[0], absent(active), absent(backup), absent(moved),
                (b'echo mode=safe >' + backup + b'; echo $?\r', b'0', None),
                (b'echo damaged >' + active + b'; echo $?\r', b'0', None),
                saved, listed, tool(b'cat ' + active, b'damaged\n'),
                tool(b'mv ' + active + b' ' + moved), absent(active), bad,
                denied(b'cat /home/../pkg'), denied(b'ls /home/a/b'),
                denied(b'cp ' + backup + b' /pkg/x'), denied(b'mv /home/x /home/x'),
                denied(b'rm -f ' + backup))
    if mode == NAME_RESTORE:
        return (TOOLS_STEPS[0], absent(active), bad, saved, tool(b'ls ' + moved, moved + b'\n'),
                tool(b'cp ' + backup + b' ' + active), good, listed,
                tool(b'rm ' + moved), absent(moved), saved)
    require(mode == NAME_VERIFY, 'unknown named rescue stage')
    return (TOOLS_STEPS[0], listed, good, saved, absent(moved))


def step_inputs(steps):
    return tuple(data for line, _, _ in steps
                 for data in (RESCUE_PAUSE[:2] if line == RESCUE_PAUSE[0] else (line,))) + (b'exit 0\r',)

RESTART_INPUT = b'print FS-SESSION; exit 0\r'
OWNER = re.compile(rb'AETHER DEVELOPMENT OWNER v=1 requests=(\d+) descendants=(\d+) '
                   rb'root_status=0 pipe_cleanup=0 mode_cleanup=0\n')
TRUNCATE_READS = (
    b'print -n "LONG["; cat long; x=$?; print "] $x"\r',
    b'print -n "EMPTY["; cat empty; x=$?; print "] $x"\r',
    b'print -n "HELD["; cat held; x=$?; print "] $x"\r',
    b'print -n "AFTER["; cat after; x=$?; print "] $x"\r',
)
TRUNCATE_INPUTS = {
    'truncate': (
        b'print -rn -- abcdefghijkl > long; print "TSEED $?"\r',
        b'print -rn -- xy > long; print "TSHORT $?"\r',
        b'print -rn -- z >> long; print "TAPPEND $?"\r',
        b'print -rn -- nonempty > empty; print "TESEED $?"\r',
        b': > empty; print "TEMPTY $?"\r',
        b'print -rn -- kept > held; exec {fd}< held; print "THOLD $?"\r',
        b'print -rn -- lost > held; print "TDENY $?"\r',
        b'exec {fd}<&-; print "TCLOSE $?"\r',
        b'print -rn -- works > after; print "THEALTH $?"\r',
        *TRUNCATE_READS,
        b'print "TDONE $?"; exit 0\r',
    ),
    'truncate-cold': (*TRUNCATE_READS, b'print "TCOLD $?"; exit 0\r'),
}

RUN = b'/pkg/bytecount --decimal < /home/saved; print "RUN $?"\r'
RUN_RESULT = re.compile(rb'(?m)^6\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*RUN 0\n')
CHECK_PACKAGES = (
    b'pkg list; print "LIST $?"\r',
    b'pkg verify; print "VERIFY $?"\r',
    b'pkg verify wc; print "WCVERIFY $?"\r',
    b'print -r -- FILES *.c\r',
    b'print BEGIN; cat sources; print "END $?"\r',
    b'/pkg/wc -l < /home/sources; print "SOURCES $?"\r',
    RUN,
    b'/pkg/wc -l < /home/lines; print "LINES $?"\r',
    b'/pkg/wc -l < /home/empty; print "EMPTY $?"\r',
    RUN,
    b'exit 0\r',
)
FIRST = (
    b'print EDITX\x7fED\r',
    INTERRUPT_CHECK,
    b'print -rn -- longer > first; cat first; print " CREATE $?"\r',
    b'print -rn -- abc > first; print -rn -- def >> first\r',
    b'cat first; print " APPEND $?"\r',
    b'mv first saved; print "MOVE $?"\r',
    b'print temp > gone; rm gone; [[ ! -e gone ]]; print "REMOVE $?"\r',
    b'print no > /pkg/unauthorized; print "DENIED $?"\r',
    b'printf %4097s x > full; print "LIMIT $?"\r',
    b'rm full; pkg verify; print "MISSING $?"\r',
    b'pkg import; print "IMPORT $?"\r',
    b'pkg verify wc; print "WCMISSING $?"\r',
    b'pkg import wc; print "WCIMPORT $?"\r',
    b'pkg import wc; print "REPLACE $?"\r',
    b"printf 'one\\ntwo\\ntail' > lines\r",
    b'print -rn -- "" > empty\r',
    b'/pkg/wc -c < /home/lines; print "BADFLAG $?"\r',
    b'/pkg/wc -l; print "NOSTDIN $?"\r',
    b'/pkg/wc -l < /home/absent; print "NOFILE $?"\r',
    b'print "int z;" > z.c; print "int a;" > a.c\r',
    b'print -rl -- *.c > sources; print "MANIFEST $?"\r',
    *CHECK_PACKAGES,
)
GREP = b'/pkg/grep \'GENERATE_STDIO_H_FALSE"]=""\''
AFTER_IMPORT = FIRST.index(b'pkg import; print "IMPORT $?"\r') + 1
IDENTITY_FIRST = (*FIRST[:AFTER_IMPORT], b'pkg verify; print "PREVERIFY $?"\r', *FIRST[AFTER_IMPORT:])
TOOLS = (
    b'pkg verify toybox-dev; print "TV $?"\r',
    b'pkg list toybox-dev; print "TL $?"\r',
    b'/pkg/cut -f3 < /home/rows; print "FIELDS $?"\r',
    GREP + b' < /home/conf; print "HIT $?"\r',
    GREP + b' < /home/lines; print "MISS $?"\r',
    b'/pkg/cut -f3 < /home/empty; print "ZERO $?"\r',
    b'/pkg/cut -f2 < /home/rows; print "FLAG $?"\r',
    b'/pkg/grep bogus < /home/conf; print "PATTERN $?"\r',
    b'/pkg/cut -f3; print "INPUT $?"\r',
    b'/pkg/cut -f3 /home/rows; print "OPERAND $?"\r',
    b'/pkg/grep -f3 < /home/rows; print "SWAPPED $?"\r',
    b'/pkg/toybox cut -f3 < /home/rows; print "ALIAS $?"\r',
    *CHECK_PACKAGES,
)
INSTALL = (
    b'cat saved; print " SAVED $?"\r',
    b'pkg verify toybox-dev; print "ABSENT $?"\r',
    b'pkg import toybox-dev; print "ADD $?"\r',
    b'pkg import toybox-dev; print "DUP $?"\r',
    b"""print -r -- 'S["GENERATE_STDIO_H_FALSE"]=""' > conf\r""",
    b"printf 'aaa\\t1\\tusr/bin/grep\\nbbb\\t2\\ta b\\n' > rows\r",
    *TOOLS,
)
COLD = (b'cat saved; print " SAVED $?"\r', *TOOLS)
PAIRED_FIRST = paired_counts.schedule(IDENTITY_FIRST, True)
PAIRED_COLD = paired_counts.schedule(COLD, False)


MAKE_VERSION = (
    b'GNU Make 4.4.1\nBuilt for x86_64-pc-linux-musl\n'
    b'Copyright (C) 1988-2023 Free Software Foundation, Inc.\n'
    b'License GPLv3+: GNU GPL version 3 or later <https://gnu.org/licenses/gpl.html>\n'
    b'This is free software: you are free to change and redistribute it.\n'
    b'There is NO WARRANTY, to the extent permitted by law.\n'
)
MAKE_CHECK = (
    b'pkg list; print "LIST $?"\r',
    b'pkg verify make; print "MVERIFY $?"\r',
    b'/pkg/make -f bad; print "MFLAG $?"\r',
    b'/pkg/make --version; print "MVERSION $?"\r',
    b'exit 0\r',
)
MAKE_INSTALL = (
    b'pkg verify make; print "MABSENT $?"\r',
    b'pkg import make; print "MADD $?"\r',
    b'pkg import make; print "MDUP $?"\r',
    *MAKE_CHECK,
)
MAKE_COLD = (
    b'cat saved; print " SAVED $?"\r',
    b'pkg verify; print "VERIFY $?"\r',
    b'pkg verify wc; print "WCVERIFY $?"\r',
    b'pkg verify toybox-dev; print "TV $?"\r',
    RUN,
    *MAKE_CHECK,
)

RECIPE_VERIFY = (
    b'pkg verify make; print "MV $?"\r',
    b'pkg verify wc; print "WV $?"\r',
)
READ_CLOCK = b"print -P 'UTC %D{%s}'\r"
RECIPE_INPUTS = {
    'recipe-seed': (
        b'pkg import wc; print "WCADD $?"\r',
        b'print "int z;" > z.c; print "int a;" > a.c\r',
        b'print -rl -- *.c > sources; cat sources; print "FILES $?"\r',
        b"printf '.PHONY: all bad\\nall:\\n\\t@/pkg/wc -l\\n' > Makefile\r",
        b"printf 'count: sources\\n\\t@/pkg/wc -l\\n' >> Makefile\r",
        b"printf 'bad:\\n\\t@/pkg/wc -c\\n' >> Makefile\r",
        b'cat Makefile; print "RULES $?"\r',
        READ_CLOCK,
        b'exit 0\r',
    ),
    'recipe-build': (
        b'pkg import make; print "MADD $?"\r',
        READ_CLOCK,
        *RECIPE_VERIFY,
        b'/pkg/make --version; print "MVERSION $?"\r',
        b'/pkg/make -f/home/Makefile < sources > count; print "BUILD $?"\r',
        b'cat count; print "RESULT $?"\r',
        b'exit 0\r',
    ),
    'recipe-rebuild': (
        READ_CLOCK,
        *RECIPE_VERIFY,
        b'cat count; print "SAVED $?"\r',
        b'[[ count -nt sources ]]; print "NEWER $?"\r',
        b'/pkg/make -f/home/Makefile count < sources; print "SKIP $?"\r',
        b'print "int b;" > b.c; print -rl -- *.c > sources\r',
        b'[[ sources -nt count ]]; print "STALE $?"\r',
        b'/pkg/make -f/home/Makefile count < sources > next; print "BUILD $?"\r',
        b'cat next; print "RESULT $?"\r',
        b'/pkg/make -f/home/Makefile bad < sources; print "BAD $?"\r',
        b'cat next; print "AFTER $?"\r',
        b'exit 0\r',
    ),
}


def package_inputs(part=slice(None)):
    path = ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c'
    return source_inputs(path, '257dc3ebecc91aa28d2f6819d27507591331e9256e436c9bcbb1a0f2c740a57e', part)


def source_inputs(path, digest, part=slice(None)):
    """Type pinned source as data using Zsh's quoted strings."""
    source = boot.regular(path).read_bytes()
    require(hashlib.sha256(source).hexdigest() == digest, 'unexpected source ' + path.name)
    return quoted_source(source[part])


def quoted_source(source):
    lines = [b"src=''\r"]
    chunk = bytearray()
    for byte in source:
        token = {9: b'\\t', 10: b'\\n', 39: b"\\'", 92: b'\\\\'}.get(byte, bytes([byte]))
        if len(chunk) + len(token) > 60:
            lines.append(b"src+=$'" + chunk + b"'\r")
            chunk.clear()
        chunk.extend(token)
    lines.append(b"src+=$'" + chunk + b"'\r")
    return tuple(lines)


def copy_inputs():
    helper = source_inputs(ROOT / 'sys-init/examples/puff/copy.c',
                           '1256bf5cd6f1308e65cf16f05395c8f91c4bcce94e89ae80490f445500384c9b')
    return helper + (b'print -rn -- "$src" > copy.c; print "HELPER $? ${#src}"\r',)


def puff_inputs():
    rules = source_inputs(ROOT / 'pkg-mgr/recipes/puff/Makefile',
                          '74cf32d2e7acb288ff6732c753df6f77618c6fdd24cb4b13ecb83075ec15e9cc')
    return (rules + (b'print -rn -- "$src" > Makefile; print "RULES $? ${#src}"\r',)
            + copy_inputs())


def writer_inputs(archive):
    """Read only the reviewed source member. Never unpack or run archive contents."""
    pin = importlib.import_module('fetch-r1-zsh-sources').ARCHIVES['zlib-1.3.2.tar.gz'][1]
    with boot.regular(archive).open('rb') as stream:
        raw = stream.read(1502830 + 1)
    require(len(raw) == 1502830 and hashlib.sha256(raw).hexdigest() == pin, 'unexpected zlib archive')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as bundle:
        member = bundle.getmember('zlib-1.3.2/contrib/puff/bin-writer.c')
        require(member.isfile() and member.size == 748, 'unexpected bin-writer member')
        with bundle.extractfile(member) as stream:
            source = stream.read()
    require(hashlib.sha256(source).hexdigest() ==
            '3e425db304213f97b268a5372b606224e3ea72f3728d277e640bdc1ec5315cd8',
            'unexpected bin-writer source')
    rules = source_inputs(ROOT / 'pkg-mgr/recipes/bin-writer/Makefile',
                          '2a606db9ed8dffd299c427abd6a73c31f568f7b3acead83285a981e2c3cb5efe')
    return (rules + (b'print -rn -- "$src" > Makefile; print "RULES $? ${#src}"\r',)
            + quoted_source(source)
            + (b'print -rn -- "$src" > src/bin-writer.c; print "SRC $? ${#src}"\r',))


STATS = {
    'Makefile': '2c56d8e442ca45ce059d9d8266713ba5fdbc2d255341a7e08a8019f8c3b363ef',
    'main.c': 'fc5955cc4167ca3911e0eb84a5c1f129dee5f24c693eb54706ad53f87646df8c',
    'scan.c': '298631a7946e0748dc19d42e52c20a44d57b83293ebf9d0878dafd2e1c064f05',
    'stats.h': 'd866dab3daea0b374c866ab98e0e6c49698b51edabde4676d0f2a30773504e4b',
    'tabs.h': 'e4a028641e7784a2cd019262ade4ef573c1a799790806bd2820d73a22a239619',
}


# Keep each source transfer well under the interactive session credit
# ceiling. Verify the entire pinned file before selecting either part.
STATS_PARTS = {
    'object-prepare': (('Makefile', slice(None)), ('stats.h', slice(None)),
                       ('tabs.h', slice(None)), ('main.c', slice(682))),
    'object-main': (('main.c', slice(682, None)),),
    'object-build': (('scan.c', slice(None)),),
}


RECASE = {
    'Makefile': '65a546dcd14391fa6b935b88487332f5f010cfffa0822b05cdfb6164a020a6d4',
    'main.c': '7e4e4464c8448f8f6859a908dbb169d74dbd6cf838d4211e4b51ff3962ecf471',
    'map.c': 'ec383ebbef46b753f12eac5f2b1b2ea64a48fe389284e0b10b6863ab29cea448',
    'mode.h': '1c916fbb2a76cfaa4181019a0b653c7475cd6cb832b81de597b8c1f0255c0b5b',
}


FREQ = {
    'Makefile': 'c70a5a93ce5b963bf536e0c864dc69ce687107baebf2090b84ddcc0a84c71263',
    'freq.c': '03ba84a9a22dd506364bc25741b3020df18475171603cb8a807e7f7a51508910',
    'words.h': '8df33164a33f7f15f786e76a255eac332e17318ef5b8a1ba600c2c9a398871e5',
    'words.c': '551f65707bd773a8162c3987c51a1dca2397b5e3b9098b91c7d6157e46189a03',
}


LINES = {
    'Makefile': '294c7a494902e3d99ed7d731290dfec34b7b8f5968fafc5a80a0a60a6f7745d1',
    'inc/lines.h': 'b485ef12966a3f5a9dd729e00543c0bf5d6ef1fa3c365dde5402b436b3c671bf',
    'src/main.c': '97233517b510c198834ed9dc668d9b8b2d5f86cf28b6e841e948e1db7354499a',
    'src/lines.c': '6638d1186ab8c9599b5c2d5d82d5ed0c000d14aad535704db0028ac31f853f2b',
}


XXD = {
    'Makefile': '9f8b93a0963e419bb08d1943035e06299e13482aa5266053ae75bf5cf552c84e',
    'xxd.c': '1bf4af981f0767661d34f8d276c642f60d93c44efb64cfb03e19cd624d2e0e16',
    'LICENSE': '948039f91e7e23916019047a035c69214447323c5fc272aefc0fd21e505bf41d',
}
XXD_PARTS = {
    'xxd-seed': (('Makefile', slice(None)), ('LICENSE', slice(None))),
    'xxd-first': (('xxd.c', slice(1390)),),
    'xxd-next': (('xxd.c', slice(1390, 2780)),),
    'xxd-last': (('xxd.c', slice(2780, None)),),
}


COMM = {
    'Makefile': '26e793ee51535b017b87dd6b71c60543cc0945838ccb5d01a0a09a0cb4389a59',
    'comm.c': 'e96acf87d6187b8c29dbf7708723ff7437f4a56f338cde59ac868db72a8e435f',
    'LICENSE': '948039f91e7e23916019047a035c69214447323c5fc272aefc0fd21e505bf41d',
}
COMM_PARTS = {
    'comm-first': (('Makefile', slice(None)), ('comm.c', slice(1180))),
    'comm-next': (('comm.c', slice(1180, 2460)),),
    'comm-last': (('comm.c', slice(2460, None)), ('LICENSE', slice(None))),
}


def example_inputs(mode):
    if mode in ('library-first', 'library-last', 'local-first', 'local-last'):
        return package_inputs(slice(1144) if mode.endswith('-first') else slice(1144, None))
    if mode in XXD_PARTS:
        return file_inputs(ROOT / 'pkg-mgr/recipes/xxd', XXD, XXD_PARTS[mode])
    if mode in COMM_PARTS:
        return file_inputs(ROOT / 'pkg-mgr/recipes/comm', COMM, COMM_PARTS[mode])
    if mode in ('project-source', 'project-data'):
        example, pins = 'lines', LINES
        names = ('Makefile', 'inc/lines.h', 'src/main.c') if mode == 'project-source' else ('src/lines.c',)
        parts = ((name, slice(None)) for name in names)
    elif mode in ('local-source', 'local-words'):
        example, pins = 'freq', FREQ
        names = ('Makefile', 'freq.c', 'words.h') if mode == 'local-source' else ('words.c',)
        parts = ((name, slice(None)) for name in names)
    elif mode == 'library-source':
        example, pins = 'recase', RECASE
        parts = ((name, slice(None)) for name in pins)
    else:
        example, pins = 'stats', STATS
        parts = STATS_PARTS[mode]
    return file_inputs(ROOT / 'sys-init/examples' / example, pins, parts)


def file_inputs(directory, pins, parts):
    lines = []
    for name, part in parts:
        lines.extend(source_inputs(directory / name, pins[name], part))
        write = b'>>' if part.start else b'>'
        lines.append(b'print -rn -- "$src" %s %s; print "FILE %s $? ${#src}"\r'
                     % (write, name.encode(), name.encode()))
    return tuple(lines)


LIBRARY_STAGES = ('library-seed', 'library-source', 'library-first', 'library-last',
                  'library-build', 'library-rebuild')
LOCAL_STAGES = ('local-seed', 'local-source', 'local-words', 'local-first', 'local-last',
                'local-build', 'local-install', 'local-cold', 'local-withdraw', 'local-recover', 'local-absent')
PROJECT_STAGES = ('project-seed', 'project-source', 'project-data', 'project-build',
                  'project-rebuild', 'project-cold')
XXD_STAGES = (*XXD_PARTS, 'xxd-build', 'xxd-cold')
COMM_STAGES = ('comm-seed', *COMM_PARTS, 'comm-build', 'comm-cold')
ZPIPE_STAGES = ('zpipe-seed', 'zpipe-source', 'zpipe-build', 'zpipe-config', 'zpipe-cold')
ZPIPE_COPIES = tuple(f'/bin/run copy {size} < /src/{name} > {name}; print "SRC {i} $?"\r'.encode()
                     for i, (name, size) in enumerate(development_bundle.ZPIPE_MEMBERS))
PUFF_STAGES = ('puff-seed', 'puff-prepare', 'puff-source', 'puff-build', 'puff-cold')
WRITER_STAGES = ('writer-seed', 'writer-source', 'writer-build', 'writer-cold')
RECOVERY_COPIES = ('recovery-damage', 'recovery-cut', 'recovery-install')
CAPACITY = recovery_workload.CAPACITY
RECOVERY = ('recovery-seed', *RECOVERY_COPIES, 'recovery-cold', *CAPACITY)
RECOVERY_ISO = '4d2ac5073fa4b0623e5e21246e2efa386bd644e39b5a7a2104d03071ee6418da'
RUNNER_STAGES = ('runner-seed', 'runner-cold')
RUNNER_TEXT = b'runner arguments and input'
RUNNER_SOURCE = (b'#include <stdio.h>\n#include <string.h>\n'
                 b'int main(int n,char **v){if(n!=3 || strcmp(v[0],"sample") || strcmp(v[1],"--help")'
                 b' || v[2][0] || getchar()!=81)return 99; puts("runner arguments and input"); return 23;}\n')
RUNNER_RUN = b'aether-run -- sample --help "" < input > result; print "RRUN $?"\r'
RUNNER_READ = b'cat result; print "RTEXT $?"\r'
CC_SEEDS = ('runner-seed', 'zpipe-seed', 'xxd-seed', 'comm-seed', 'puff-seed', 'writer-seed', 'cc-seed', 'link-seed', 'object-seed', 'library-seed', 'local-seed', 'project-seed')
ZPIPE_BUILD = (
    b'/pkg/make -f/home/Makefile zpipe; print "BUILD $?"\r',
    b'/pkg/make -f/home/Makefile zpipe; print "SKIP $?"\r',
    b'/bin/run zpipe -d < data > out; print "RUN $?"\r',
    b'cat out; print "TEXT $?"\r',
)
CC_INPUTS = {
    'runner-seed': (
        READ_CLOCK,
        b'aether-run --help > help; x=$?; [[ -s help ]]; print "RHELP $x $?"\r',
        b'aether-run --version > v; x=$?; cat v; print "RVERSION $x $?"\r',
        b'aether-run --bogus; print "RUSAGE $?"\r',
        b'aether-run @sample; print "RDENIED $?"\r',
        *quoted_source(RUNNER_SOURCE),
        b'print -rn -- "$src" > main.c; print "RSOURCE $?"\r',
        b'print -rn -- Q > input; print "RINPUT $?"\r',
        b'/bin/cc main.c -o sample; print "RBUILD $?"\r',
        RUNNER_RUN, RUNNER_READ,
        b'aether-run missing; print "RMISSING $?"\r',
        b'print -rn -- malformed > bad; aether-run bad; print "RBAD $?"\r',
        *quoted_source(RUNNER_SOURCE.replace(b'return 23;', b'return 126;')),
        b'print -rn -- "$src" > main.c\r',
        b'/bin/cc main.c -o sample; print "RREBUILD $?"\r',
        b'aether-run sample --help "" < input > result; print "RREPLACED $?"\r',
        b'aether-run sample --help "" < input > result; print "RFOLLOW $?"\r',
        b'cat result; print "RFINAL $?"\r',
        b'exit 0\r',
    ),
    'runner-cold': (
        READ_CLOCK,
        b'aether-run sample --help "" < input > result; print "RSAVED $?"\r',
        b'cat result; print "RTEXT $?"\r',
        b'aether-run -- sample --help "" < input > result; print "RFOLLOW $?"\r',
        b'cat result; print "RFINAL $?"\r',
        b'exit 0\r',
    ),

    'zpipe-seed': (
        READ_CLOCK,
        b'pkg import make; print "MADD $?"\r',
        b'/bin/cc copy.c -o copy; print "COPY $?"\r',
        b'exit 0\r',
    ),
    'zpipe-source': (
        READ_CLOCK,
        *ZPIPE_COPIES,
        b"printf '\\x78\\x9c\\x73\\x4c\\x2d\\xc9\\x48\\x2d\\x52' > data\r",
        b"printf '\\x70\\x44\\xa6\\xb8\\x00\\x52\\xa0\\x07\\x56' >> data\r",
        b"printf '\\x78\\x9c\\x73' > bad; print BAD $?\r",
        b'exit 0\r',
    ),
    'zpipe-build': (READ_CLOCK, *ZPIPE_BUILD, b'exit 0\r'),
    'zpipe-config': (
        READ_CLOCK,
        b"""print '#define NO_DIVIDE' > config.h; print "CONFIG $?"\r""",
        *ZPIPE_BUILD,
        b'pkg install zpipe; print "ADD $?"\r',
        b'rm zpipe; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'zpipe-cold': (
        READ_CLOCK,
        b'[[ ! -e zpipe ]]; print "GONE $?"\r',
        b'pkg verify zpipe; print "VERIFY $?"\r',
        b'pkg run zpipe -d < data > cold; print "RUN $?"\r',
        b'cat cold; print "TEXT $?"\r',
        b'pkg run zpipe -d < bad > partial; print "INVALID $?"\r',
        b'exit 0\r',
    ),
    'xxd-seed': (
        READ_CLOCK,
        b'pkg import make; print "MADD $?"\r',
        b"print -rl -- '00000404: 0041 425a 0a' '00000406: ff' > h\r",
        b"print -rl -- '00000405: 43' '00000408: 21' >> h; print PATCH $?\r",
        b'print Aether > a; print "INPUT $?"\r',
        b"print '00000000: 0g' > bad; print BAD $?\r",
        b'exit 0\r',
    ),
    'xxd-first': (READ_CLOCK, b'exit 0\r'),
    'xxd-next': (READ_CLOCK, b'exit 0\r'),
    'xxd-last': (READ_CLOCK, b'exit 0\r'),
    'xxd-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile xxd; print "BUILD $?"\r',
        b'/pkg/make -f/home/Makefile xxd; print "SKIP $?"\r',
        b'/bin/run --read=h --create=out xxd -r h out; print "HOME $?"\r',
        b'/bin/run --read=out xxd -s 1024 out; print "SEEK $?"\r',
        b'pkg install xxd; print "ADD $?"\r',
        b'rm xxd; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'xxd-cold': (
        READ_CLOCK,
        b'[[ ! -e xxd ]]; print "GONE $?"\r',
        b'pkg verify xxd; print "VERIFY $?"\r',
        b'pkg run --read=a --create=hex xxd a hex; print "DUMP $?"\r',
        b'pkg run --read=hex --create=b xxd -r hex b; print "REVERSE $?"\r',
        b'print COPY; cat b; print "TEXT $?"\r',
        b'pkg run --create=q xxd -r h q; print "DENIED $?"\r',
        b'pkg run --read=h xxd -r h q; print "NOOUT $?"\r',
        b'[[ ! -e q ]]; print "ABSENT $?"\r',
        b'pkg run --read=hex --create=out xxd -r hex out; print "EXISTS $?"\r',
        b'pkg run --read=bad --create=f xxd -r bad f; print "INVALID $?"\r',
        b'pkg run --read=out xxd -s 1024 out; print "SAVED $?"\r',
        b'exit 0\r',
    ),
    'comm-seed': (
        b'pkg import make; print "MADD $?"\r',
        READ_CLOCK,
        b'mkdir d; print "DIR $?"\r',
        b'exit 0\r',
    ),
    'comm-first': (READ_CLOCK, b'exit 0\r'),
    'comm-next': (READ_CLOCK, b'exit 0\r'),
    'comm-last': (
        READ_CLOCK,
        b'print -rl -- ant bee bee fox yak > a; print "LEFT $?"\r',
        b'print -rl -- bee cat fox hen > b; print "RIGHT $?"\r',
        b'exit 0\r',
    ),
    'comm-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile comm; print "BUILD $?"\r',
        b'/pkg/make -f/home/Makefile comm; print "SKIP $?"\r',
        b'/bin/run --read=a,b --create=d/l,d/r,d/c comm a b d/l d/r d/c\r',
        b'print "HOME $?"\r',
        b'print L; cat d/l; print "LEFT $?"\r',
        b'print R; cat d/r; print "RIGHT $?"\r',
        b'print C; cat d/c; print "BOTH $?"\r',
        b'pkg install comm; print "ADD $?"\r',
        b'rm comm; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'comm-cold': (
        READ_CLOCK,
        b'[[ ! -e comm ]]; print "GONE $?"\r',
        b'pkg verify comm; print "VERIFY $?"\r',
        b'print OLD; cat d/l; cat d/r; cat d/c; print "SAVED $?"\r',
        b'pkg run --read=a,b --create=x,y,z comm a b x y z; print "RUN $?"\r',
        b'pkg run --read=a,b comm -12 a b > same; print "FILTER $?"\r',
        b'print S; cat same; print "TEXT $?"\r',
        b'pkg run --read=a comm a b; print "DENIED $?"\r',
        b'pkg run --read=a,lost comm a lost; print "MISSING $?"\r',
        b'pkg run --read=a,b comm a b q m n; print "NOOUT $?"\r',
        b'pkg run --read=a,b --create=x,m,n comm b a x m n; print "EXISTS $?"\r',
        b'[[ ! -e q && ! -e m && ! -e n ]]; print "ABSENT $?"\r',
        b'print L; cat x; print "LEFT $?"\r',
        b'print R; cat y; print "RIGHT $?"\r',
        b'print C; cat z; print "BOTH $?"\r',
        b'exit 0\r',
    ),
    'puff-seed': (
        b'pkg import make; print "MADD $?"\r',
        READ_CLOCK,
        b'mkdir data; print "DIR $?"\r',
        b'exit 0\r',
    ),
    'puff-prepare': (
        READ_CLOCK,
        b'/bin/cc copy.c -o copy; print "COPY $?"\r',
        b'exit 0\r',
    ),
    'puff-source': (
        READ_CLOCK,
        b'/bin/run copy 37891 < /src/puff.c > puff.c; print "CORE $?"\r',
        b'/bin/run copy 1415 < /src/puff.h > puff.h; print "HEADER $?"\r',
        b'/bin/run copy 4994 < /src/pufftest.c > pufftest.c; print "CLI $?"\r',
        b"printf '\\x73\\x4c\\x2d\\xc9\\x48\\x2d\\x52\\x70\\x44\\xa6\\xb8\\x00' > data/in\r",
        b'print "INPUT $?"\r',
        b"printf '\\x73' > data/bad; print \"SHORT $?\"\r",
        b'exit 0\r',
    ),
    'puff-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile puff; print "BUILD $?"\r',
        b'/pkg/make -f/home/Makefile puff; print "SKIP $?"\r',
        b'/bin/run --read data/in puff -w data/in > out; print "HOME $?"\r',
        b'cat out; print "TEXT $?"\r',
        b'pkg install puff; print "ADD $?"\r',
        b'rm puff; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'puff-cold': (
        READ_CLOCK,
        b'[[ ! -e puff ]]; print "GONE $?"\r',
        b'pkg verify puff; print "VERIFY $?"\r',
        b'pkg run --read data/in puff -w data/in > cold; print "RUN $?"\r',
        b'cat cold; print "COLD $?"\r',
        b'pkg run puff data/in; print "DENIED $?"\r',
        b'pkg run --read data/bad puff data/in; print "OTHER $?"\r',
        b'pkg run --read data/lost puff data/lost; print "MISSING $?"\r',
        b'pkg run --read data/bad puff data/bad; print "TRUNCATED $?"\r',
        b'exit 0\r',
    ),
    'writer-seed': (
        b'pkg import make; print "MADD $?"\r',
        READ_CLOCK,
        b'mkdir src; print "DIR $?"\r',
        b'exit 0\r',
    ),
    'writer-source': (READ_CLOCK, b'pkg verify make; print "MV $?"\r', b'exit 0\r'),
    'writer-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile bin-writer; print "BUILD $?"\r',
        b'/pkg/make -f/home/Makefile bin-writer; print "SKIP $?"\r',
        b'print "41 65 74 68 65 72 0a" > hex; print "INPUT $?"\r',
        b'/bin/run bin-writer < hex > text; print "HOME $?"\r',
        b'cat text; print "TEXT $?"\r',
        b'pkg install bin-writer; print "ADD $?"\r',
        b'rm bin-writer; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'writer-cold': (
        READ_CLOCK,
        b'[[ ! -e bin-writer ]]; print "GONE $?"\r',
        b'pkg verify bin-writer; print "VERIFY $?"\r',
        b'pkg run bin-writer < hex > copy; print "RUN $?"\r',
        b'cat copy; print "COPY $?"\r',
        b'print -rn -- "41,00,7A,21" > pairs; print "PAIRS $?"\r',
        b'pkg run bin-writer < pairs > raw; print "BINARY $?"\r',
        b'exec {fd}< raw; print "OPEN $?"\r',
        b"IFS= read -r -u $fd -d '' left; print \"NUL $?\"\r",
        b"IFS= read -r -u $fd -d '' right; print \"EOF $?\"\r",
        b"[[ $left == A && $right == 'z!' ]]; print \"BYTES $?\"\r",
        b'exec {fd}<&-; print "CLOSE $?"\r',
        b'print -rn -- "" > empty; print "EMPTY $?"\r',
        b'pkg run bin-writer < empty > zero; print "ZERO $?"\r',
        b'[[ -f zero && ! -s zero ]]; print "SIZE $?"\r',
        b'exit 0\r',
    ),
    'project-seed': (
        b'pkg import make; print "MADD $?"\r',
        READ_CLOCK,
        b'mkdir src inc build; print "DIRS $?"\r',
        b'[[ -d src && -d inc && -d build ]]; print "READY $?"\r',
        b'exit 0\r',
    ),
    'project-source': (READ_CLOCK, b'pkg verify make; print "MV $?"\r', b'exit 0\r'),
    'project-data': (
        READ_CLOCK,
        b'print -rl -- src/*.c; print "SOURCES $?"\r',
        b'mkdir src/sub; print "DEEP $?"\r',
        b'[[ ! -d src/sub ]]; print "ABSENT $?"\r',
        b"printf 'one\\ntwo\\n\\nfour' > input; print \"INPUT $?\"\r",
        b'exit 0\r',
    ),
    'project-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile all; print "BUILD $?"\r',
        b'/bin/run lines -c < build/lines.o > size; print "OBJ $?"\r',
        b'cat size; print "OBJECT $?"\r',
        b'/bin/run lines -c < build/liblines.a > size; print "LIB $?"\r',
        b'cat size; print "ARCHIVE $?"\r',
        b'/bin/run lines -c < lines > size; print "EXE $?"\r',
        b'cat size; print "PROGRAM $?"\r',
        b'/bin/run lines < input > report; print "RUN $?"\r',
        b'cat report; print "OUTPUT $?"\r',
        b'/pkg/make -f/home/Makefile lines; print "SKIP $?"\r',
        b'exit 0\r',
    ),
    'project-rebuild': (
        READ_CLOCK,
        b'print >> src/lines.c; print "EDIT $?"\r',
        b'[[ src/lines.c -nt build/lines.o ]]; print "STALE $?"\r',
        b'/pkg/make -f/home/Makefile lines; print "REBUILD $?"\r',
        b'pkg install lines; print "ADD $?"\r',
        b'rm lines; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'project-cold': (
        READ_CLOCK,
        b'[[ ! -e lines && -e build/liblines.a ]]; print "COLD $?"\r',
        b'pkg verify lines; print "VERIFY $?"\r',
        b'pkg run lines < input > report; print "RUN $?"\r',
        b'cat report; print "OUTPUT $?"\r',
        b'exit 0\r',
    ),
    'local-seed': (b'pkg import make; print "MADD $?"\r', READ_CLOCK, b'exit 0\r'),
    'local-source': (READ_CLOCK, b'pkg verify make; print "MV $?"\r', b'exit 0\r'),
    'local-words': (READ_CLOCK, b'exit 0\r'),
    'local-first': (
        READ_CLOCK,
        b'print -rn -- "$src" > bytecount.c; print "FIRST $? ${#src}"\r',
        b'exit 0\r',
    ),
    'local-last': (
        READ_CLOCK,
        b'print -rn -- "$src" >> bytecount.c; print "LAST $? ${#src}"\r',
        b'print "Red blue RED green Red blue" > input\r',
        b'exit 0\r',
    ),
    'local-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile all; print "BUILD $?"\r',
        b'/bin/run bc --decimal < freq > size; print "MEASURE $?"\r',
        b'cat size; print "BYTES $?"\r',
        b'/bin/run freq < input > result; print "FREQ $?"\r',
        b'cat result; print "WORDS $?"\r',
        b'exit 0\r',
    ),
    'local-install': (
        READ_CLOCK,
        b'pkg install freq; print "ADD $?"\r',
        b'pkg install bc; print "SECOND $?"\r',
        b'pkg install freq; print "DUP $?"\r',
        b'pkg install input; print "BAD $?"\r',
        b'pkg install make; print "BUILTIN $?"\r',
        b'pkg verify freq; print "CHECK $?"\r',
        b'rm freq bc; print "REMOVE $?"\r',
        b'[[ ! -e freq && ! -e bc ]]; print "GONE $?"\r',
        b'exit 0\r',
    ),
    'local-cold': (
        READ_CLOCK,
        b'[[ ! -e freq && ! -e bc ]]; print "GONE $?"\r',
        b'pkg list; print "LIST $?"\r',
        b'pkg verify freq; print "FV $?"\r',
        b'pkg verify bc; print "BV $?"\r',
        b'pkg run freq 2 < input > result; print "RUN $?"\r',
        b'cat result; print "FILTER $?"\r',
        b'pkg run bc --decimal < result > size; print "BC $?"\r',
        b'cat size; print "COUNT $?"\r',
        b'pkg run freq 0 < input; print "USAGE $?"\r',
        b'exit 0\r',
    ),
    # Use precisely the first request of pkg remove and export before cleanup.
    'local-withdraw': (
        READ_CLOCK,
        b'pkg remove make; print "BUILTIN $?"\r',
        b'pkg recover freq; print "LIVE $?"\r',
        b'IFS= read -r r < /dev/pkg/remove/freq; print "CUT $? $r"\r',
        b'pkg list; print "LIST $?"\r',
        b'exit 0\r',
    ),
    'local-recover': (
        READ_CLOCK,
        b'pkg list; print "LIST $?"\r',
        b'/bin/cc freq.o libwords.a -o freq; print "RELINK $?"\r',
        b'pkg install freq; print "BLOCK $?"\r',
        b'pkg recover freq; print "RECOVER $?"\r',
        b'pkg recover freq; print "AGAIN $?"\r',
        b'pkg install freq; print "REINSTALL $?"\r',
        b'pkg remove freq; print "REMOVE $?"\r',
        b'exit 0\r',
    ),
    'local-absent': (
        READ_CLOCK,
        b'pkg list; print "LIST $?"\r',
        b'pkg verify freq; print "ABSENT $?"\r',
        b'pkg run freq < input; print "DENIED $?"\r',
        b'pkg verify bc; print "BV $?"\r',
        b'pkg run bc --decimal < input > size; print "BC $?"\r',
        b'cat size; print "COUNT $?"\r',
        b'aether-run freq 2 < input > proof; print "HOME $?"\r',
        b'cat proof; print "WORDS $?"\r',
        b'exit 0\r',
    ),
    'library-seed': (b'pkg import make; print "MADD $?"\r', READ_CLOCK, b'exit 0\r'),
    'library-source': (READ_CLOCK, b'pkg verify make; print "MV $?"\r', b'exit 0\r'),
    'library-first': (
        READ_CLOCK,
        b'print -rn -- "$src" > bytecount.c; print "FIRST $? ${#src}"\r',
        b'exit 0\r',
    ),
    'library-last': (
        READ_CLOCK,
        b'print -rn -- "$src" >> bytecount.c; print "LAST $? ${#src}"\r',
        b'print "AeTher 42" > input\r',
        b'exit 0\r',
    ),
    'library-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile all; print "BUILD $?"\r',
        b'/bin/run recase < input > result; print "CASE $?"\r',
        b'cat result; print "UPPER $?"\r',
        b'/bin/run bc --decimal < result > size; print "BC $?"\r',
        b'cat size; print "COUNT $?"\r',
        b'exit 0\r',
    ),
    'library-rebuild': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile recase; print "SKIP $?"\r',
        b"print '#define MAP tolower' > mode.h\r",
        b'[[ mode.h -nt map.o ]]; print "STALE $?"\r',
        b'/pkg/make -f/home/Makefile all; print "REBUILD $?"\r',
        b'/bin/cc main.o libcase.a -o input; print "PROTECT $?"\r',
        b'print broken > broken.a\r',
        b'/bin/cc main.o broken.a -o recase; print "INVALID $?"\r',
        b'/bin/run recase < input > result; print "RUN $?"\r',
        b'cat result; print "LOWER $?"\r',
        b'exit 0\r',
    ),
    'object-seed': (b'pkg import make; print "MADD $?"\r', READ_CLOCK, b'exit 0\r'),
    'object-prepare': (READ_CLOCK, b'pkg verify make; print "MV $?"\r', b'exit 0\r'),
    'object-main': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile main.o > tmp; print "MAIN $?"\r',
        b'mv tmp main.o; print "FIRST $?"\r',
        b'exit 0\r',
    ),
    'object-build': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile scan.o > tmp; print "SCAN $?"\r',
        b'mv tmp scan.o; print "SECOND $?"\r',
        b"printf 'a\\tb\\none two' > input\r",
        b'exit 0\r',
    ),
    'object-link': (
        READ_CLOCK,
        b'/pkg/make -f/home/Makefile stats > tmp; print "LINK $?"\r',
        b'mv tmp stats; print "SAVE $?"\r',
        b'/bin/run stats < input > result; print "RUN $?"\r',
        b'cat result; print "OUTPUT $?"\r',
        b'/bin/run stats -c < main.o > size; print "MEASURE $?"\r',
        b'cat size; print "OBJECT $?"\r',
        b'/bin/run stats -c < stats > size; print "PROGRAM $?"\r',
        b'cat size; print "BYTES $?"\r',
        b'/bin/run main.o; print "REFUSED $?"\r',
        b'print broken > bad.o\r',
        b'/bin/cc main.o bad.o > bad; print "INVALID $?"\r',
        b'[[ ! -s bad ]]; print "EMPTY $?"\r',
        b'exit 0\r',
    ),
    'object-rebuild': (
        READ_CLOCK,
        b'/bin/run stats < input > result; print "COLD $?"\r',
        b'cat result; print "RESET $?"\r',
        b'/pkg/make -f/home/Makefile stats; print "SKIP $?"\r',
        b"print '#define TAB_WIDTH 4' > tabs.h\r",
        b'[[ tabs.h -nt scan.o ]]; print "STALE $?"\r',
        b'/pkg/make -f/home/Makefile scan.o > tmp; print "REBUILD $?"\r',
        b'mv scan.o old.o; mv tmp scan.o; print "REPLACE $?"\r',
        b'/pkg/make -f/home/Makefile stats > next; print "RELINK $?"\r',
        b'/bin/run next < input > result; print "CHANGED $?"\r',
        b'cat result; print "UPDATED $?"\r',
        b'/bin/run stats < input > result; print "SAVED $?"\r',
        b'cat result; print "ORIGINAL $?"\r',
        b'exit 0\r',
    ),
    'link-seed': (
        b'pkg import make; print "MADD $?"\r',
        b"printf 'app: main.c plus.c api.h\\n' > Makefile\r",
        b"printf '\\t@/bin/cc main.c plus.c api.h\\n' >> Makefile\r",
        b"printf 'bc: bc.c\\n\\t@/bin/cc bc.c\\n' >> Makefile\r",
        b'cat Makefile; print "RULES $?"\r',
        READ_CLOCK,
        b'exit 0\r',
    ),
    'link-build': (
        READ_CLOCK,
        b'pkg verify make; print "MV $?"\r',
        b"printf '#define STEP 0\\nint plus(int);\\n' > api.h\r",
        b'printf \'#include "api.h"\\n#include <string.h>\\n\' > main.c\r',
        b'print \'int main(void){return plus(strlen("aether"));}\' >> main.c\r',
        b'print \'#include "api.h"\' > plus.c\r',
        b"print 'int plus(int n){return n*7+STEP;}' >> plus.c\r",
        b'/pkg/make -f/home/Makefile app > new; print "BUILD $?"\r',
        b'mv new app; print "SAVE $?"\r',
        b'/bin/run app; print "RUN $?"\r',
        b'exit 0\r',
    ),
    'link-rebuild': (
        READ_CLOCK,
        b'/bin/run app; print "SAVED $?"\r',
        b'/pkg/make -f/home/Makefile app; print "SKIP $?"\r',
        b"printf '#define STEP 1\\nint plus(int);\\n' > api.h\r",
        b'[[ api.h -nt app ]]; print "STALE $?"\r',
        b'/pkg/make -f/home/Makefile app > new; print "BUILD $?"\r',
        b'/bin/run new; print "CHANGED $?"\r',
        b'/bin/cc main.c plus.c > bad; print "MISSING $?"\r',
        b'[[ ! -s bad ]]; print "EMPTY $?"\r',
        b'/bin/run main.c; print "REFUSED $?"\r',
        b'/bin/run app; print "ORIGINAL $?"\r',
        b'exit 0\r',
    ),
    'link-package': (
        READ_CLOCK,
        b'print -rn -- "$src" > bc.c; print "SOURCE $? ${#src}"\r',
        b'print -rn -- abcdef > data\r',
        b'/pkg/make -f/home/Makefile bc > out; print "BC $?"\r',
        b'/bin/run out --decimal < data > count; print "COUNT $?"\r',
        b'cat count; print "VALUE $?"\r',
        b'exit 0\r',
    ),
    'cc-seed': (
        b'pkg import make; print "MADD $?"\r',
        b"printf 'app: main.c\\n\\t@/bin/cc\\n' > Makefile\r",
        b'cat Makefile; print "RULES $?"\r',
        b"print 'int main(void) { return 6 * 7; }' > main.c\r",
        b'cat main.c; print "SOURCE $?"\r',
        READ_CLOCK,
        b'exit 0\r',
    ),
    'cc-build': (
        READ_CLOCK,
        b'pkg verify make; print "MV $?"\r',
        b'/pkg/make -f/home/Makefile app < main.c > new; print "BUILD $?"\r',
        b'mv new app; print "SAVE $?"\r',
        b'/bin/run < app; print "RUN $?"\r',
        b'exit 0\r',
    ),
    'cc-rebuild': (
        READ_CLOCK,
        b'/bin/run < app; print "SAVED $?"\r',
        b'/pkg/make -f/home/Makefile app < main.c; print "SKIP $?"\r',
        b"print 'int main(void) { return 6 * 7 + 1; }' > main.c\r",
        b'/pkg/make -f/home/Makefile app < main.c > new; print "BUILD $?"\r',
        b'/bin/run < new; print "CHANGED $?"\r',
        b"print 'int main(void) { return +; }' > bad.c\r",
        b'/bin/cc < bad.c > rejected; print "INVALID $?"\r',
        b'[[ ! -s rejected ]]; print "EMPTY $?"\r',
        b'/bin/run < bad.c; print "REFUSED $?"\r',
        b'/bin/run < app; print "ORIGINAL $?"\r',
        b'exit 0\r',
    ),
}


def check_cc(text, mode, descendants):
    if mode == 'xxd-seed':
        children = 0
        markers = (b'FILE Makefile 0 69', b'FILE LICENSE 0 666',
                   b'installed make 4.4.1\nMADD 0', b'PATCH 0', b'INPUT 0', b'BAD 0')
    elif mode in XXD_PARTS:
        children = 0
        markers = (b'FILE xxd.c 0 1387' if mode == 'xxd-last' else b'FILE xxd.c 0 1390',)
    elif mode in ('xxd-build', 'xxd-cold'):
        # The last nine bytes span a zero-filled gap and three out-of-order patches.
        markers = (b'00000400: 0000 0000 0043 ff5a 21                   .....C.Z!',)
        if mode == 'xxd-build':
            children = 5
            require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == [b'/bin/cc xxd.c -o xxd'],
                    'unexpected xxd build')
            markers += (b'BUILD 0', b"make: 'xxd' is up to date.", b'SKIP 0', b'HOME 0',
                        b'SEEK 0', b'installed xxd local\nADD 0', b'REMOVE 0')
        else:
            children = 7
            markers += (b'GONE 0', b'verified xxd local\nVERIFY 0', b'DUMP 0', b'REVERSE 0',
                        b'COPY\nAether\nTEXT 0', b'xxd: cannot read h', b'DENIED 1',
                        b'xxd: cannot create q', b'NOOUT 1', b'ABSENT 0',
                        b'xxd: cannot create out', b'EXISTS 1',
                        b'xxd: invalid data or I/O failure', b'INVALID 1', b'SAVED 0')
    elif mode == 'comm-seed':
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0', b'DIR 0')
    elif mode == 'comm-first':
        children = 0
        markers = (b'FILE Makefile 0 71', b'FILE comm.c 0 1180')
    elif mode == 'comm-next':
        children = 0
        markers = (b'FILE comm.c 0 1280',)
    elif mode == 'comm-last':
        children = 0
        markers = (b'FILE comm.c 0 593', b'FILE LICENSE 0 666', b'LEFT 0', b'RIGHT 0')
    elif mode in ('comm-build', 'comm-cold'):
        markers = (b'L\nant\nbee\nyak\nLEFT 0', b'R\ncat\nhen\nRIGHT 0', b'C\nbee\nfox\nBOTH 0')
        if mode == 'comm-build':
            children = 4
            require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == [b'/bin/cc comm.c -o comm'],
                    'unexpected comm build')
            markers += (b'BUILD 0', b"make: 'comm' is up to date.", b'SKIP 0', b'HOME 0',
                        b'installed comm local\nADD 0', b'REMOVE 0')
        else:
            children = 6
            markers += (b'GONE 0', b'verified comm local\nVERIFY 0',
                        b'OLD\nant\nbee\nyak\ncat\nhen\nbee\nfox\nSAVED 0', b'RUN 0',
                        b'FILTER 0', b'S\nbee\nfox\nTEXT 0', b'comm: cannot read b', b'DENIED 1',
                        b'comm: cannot read lost', b'MISSING 1', b'comm: cannot create q',
                        b'NOOUT 1', b'comm: cannot create x', b'EXISTS 1', b'ABSENT 0')
    elif mode == 'zpipe-seed':
        children = 1
        markers = (b'HELPER 0 597', b'installed make 4.4.1\nMADD 0', b'COPY 0')
    elif mode == 'zpipe-source':
        children = len(ZPIPE_COPIES)
        markers = tuple(b'SRC %d 0' % i for i in range(children)) + (b'BAD 0',)
    elif mode in ('zpipe-build', 'zpipe-config'):
        recipes = [b'/bin/cc -c zpipe.c zutil.h -o zpipe.o',
                   b'/bin/cc -c inflate.c zutil.h inftrees.h inflate.h inffast.h -o inflate.o',
                   b'/bin/cc -c inftrees.c zutil.h inftrees.h inflate.h inffixed.h -o inftrees.o',
                   b'/bin/cc -c inffast.c zutil.h inftrees.h inflate.h inffast.h -o inffast.o',
                   b'/bin/cc -c adler32.c zutil.h config.h -o adler32.o',
                   b'/bin/cc -ar inflate.o inftrees.o inffast.o adler32.o -o libinflate.a',
                   b'/bin/cc zpipe.o libinflate.a -o zpipe']
        markers = (b'BUILD 0', b"make: 'zpipe' is up to date.", b'SKIP 0',
                   b'RUN 0', b'Aether Aether Aether\nTEXT 0')
        if mode == 'zpipe-config':
            recipes = recipes[-3:]
            markers += (b'CONFIG 0', b'installed zpipe local\nADD 0', b'REMOVE 0')
        children = len(recipes) + 3
        before, _, after = text.partition(b'\nBUILD 0\n')
        require(re.findall(rb'(?m)^/bin/cc [^\n]+$', before) == recipes and b'/bin/cc ' not in after,
                'unexpected zpipe build')
    elif mode == 'zpipe-cold':
        children = 2
        markers = (b'GONE 0', b'verified zpipe local\nVERIFY 0', b'RUN 0',
                   b'Aether Aether Aether\nTEXT 0', b'zpipe: invalid input or I/O failure', b'INVALID 1')
    elif mode == 'puff-seed':
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0', b'DIR 0')
    elif mode == 'puff-prepare':
        children = 1
        markers = (b'RULES 0 176', b'HELPER 0 597', b'COPY 0')
    elif mode == 'puff-source':
        children = 3
        markers = (b'CORE 0', b'HEADER 0', b'CLI 0', b'INPUT 0', b'SHORT 0')
    elif mode == 'puff-build':
        children = 6
        recipes = [b'/bin/cc -c pufftest.c puff.h -o pufftest.o',
                   b'/bin/cc -c puff.c puff.h -o puff.o', b'/bin/cc pufftest.o puff.o -o puff']
        require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == recipes, 'unexpected puff build')
        markers = (b'BUILD 0', b"make: 'puff' is up to date.", b'SKIP 0', b'HOME 0',
                   b'puff() succeeded uncompressing 21 bytes', b'Aether Aether Aether\nTEXT 0',
                   b'installed puff local\nADD 0', b'REMOVE 0')
    elif mode == 'puff-cold':
        children = 5
        require(text.count(b'\ncould not read data/in, or it was empty\n') == 2,
                'missing ungranted input refusals')
        markers = (b'GONE 0', b'verified puff local\nVERIFY 0', b'RUN 0',
                   b'puff() succeeded uncompressing 21 bytes', b'Aether Aether Aether\nCOLD 0',
                   b'DENIED 3', b'OTHER 3', b'could not read data/lost, or it was empty',
                   b'MISSING 3', b'puff() failed with return code 2', b'TRUNCATED 2')
    elif mode == 'writer-seed':
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0', b'DIR 0')
    elif mode == 'writer-source':
        children = 0
        markers = (b'RULES 0 87', b'SRC 0 748', b'verified make 4.4.1\nMV 0')
    elif mode == 'writer-build':
        children = 4
        require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == [b'/bin/cc src/bin-writer.c -o bin-writer'],
                'unexpected bin-writer recipe')
        markers = (b'BUILD 0', b"make: 'bin-writer' is up to date.", b'SKIP 0', b'INPUT 0',
                   b'HOME 0', b'Aether\nTEXT 0', b'installed bin-writer local\nADD 0', b'REMOVE 0')
    elif mode == 'writer-cold':
        children = 3
        markers = (b'GONE 0', b'verified bin-writer local\nVERIFY 0', b'RUN 0', b'Aether\nCOPY 0',
                   b'PAIRS 0', b'BINARY 0', b'OPEN 0', b'NUL 0', b'EOF 1', b'BYTES 0', b'CLOSE 0',
                   b'EMPTY 0', b'ZERO 0', b'SIZE 0')
    elif mode == 'project-seed':
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0', b'DIRS 0', b'READY 0')
    elif mode == 'project-source':
        children = 0
        markers = (b'FILE Makefile 0 278', b'FILE inc/lines.h 0 90', b'FILE src/main.c 0 576',
                   b'verified make 4.4.1\nMV 0')
    elif mode == 'project-data':
        children = 0
        markers = (b'FILE src/lines.c 0 616', b'src/lines.c\nsrc/main.c\nSOURCES 0',
                   b'ABSENT 0', b'INPUT 0')
        require(len(re.findall(rb'(?m)^DEEP [1-9]\d*$', text)) == 1, 'missing depth refusal')
    elif mode in ('project-build', 'project-rebuild'):
        recipes = [b'/bin/cc -c src/lines.c inc/lines.h -o build/lines.o',
                   b'/bin/cc -ar build/lines.o -o build/liblines.a',
                   b'/bin/cc build/main.o build/liblines.a -o lines']
        if mode == 'project-build':
            children = 10
            recipes.insert(0, b'/bin/cc -c src/main.c inc/lines.h -o build/main.o')
            markers = (b'BUILD 0', b'OBJ 0', b'LIB 0', b'EXE 0', b'RUN 0', b'0 1\n3 2\n4 1\nOUTPUT 0',
                       b"make: 'lines' is up to date.", b'SKIP 0')
            for kind in (b'OBJECT', b'ARCHIVE', b'PROGRAM'):
                sizes = re.findall(rb'(?m)^(\d+)\n' + kind + rb' 0$', text)
                require(len(sizes) == 1 and 32768 < int(sizes[0]) <= 65536, 'unexpected project size')
        else:
            children = 4
            markers = (b'EDIT 0', b'STALE 0', b'REBUILD 0', b'installed lines local\nADD 0', b'REMOVE 0')
        require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == recipes, 'unexpected project recipes')
    elif mode == 'project-cold':
        children = 1
        markers = (b'COLD 0', b'verified lines local\nVERIFY 0', b'RUN 0', b'0 1\n3 2\n4 1\nOUTPUT 0')
    elif mode == 'local-source':
        children = 0
        markers = (b'verified make 4.4.1\nMV 0', b'FILE Makefile 0 261', b'FILE freq.c 0 698',
                   b'FILE words.h 0 108')
    elif mode == 'local-words':
        children = 0
        markers = (b'FILE words.c 0 965',)
    elif mode == 'local-build':
        children = 8
        recipes = [b'/bin/cc -c freq.c words.h -o freq.o', b'/bin/cc -c words.c words.h -o words.o',
                   b'/bin/cc -ar words.o -o libwords.a', b'/bin/cc freq.o libwords.a -o freq',
                   b'/bin/cc bytecount.c -o bc']
        require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == recipes, 'unexpected Make recipe order')
        sizes = re.findall(rb'(?m)^(\d+)\nBYTES 0$', text)
        require(len(sizes) == 1 and 16384 < int(sizes[0]) <= 32768, 'expected a larger program')
        markers = (b'BUILD 0', b'MEASURE 0', b'FREQ 0', b'  3 red\n  2 blue\n  1 green\nWORDS 0')
    elif mode == 'local-install':
        children = 0
        markers = (b'installed freq local\nADD 0', b'installed bc local\nSECOND 0',
                   b'verified freq local\nCHECK 0', b'REMOVE 0', b'GONE 0')
        for label in (b'DUP', b'BAD', b'BUILTIN'):
            require(len(re.findall(rb'(?m)^' + label + rb' [1-9]\d*$', text)) == 1,
                    'missing installation refusal ' + str(label))
    elif mode == 'local-cold':
        children = 3
        listings = re.findall(rb'(?m)^make 4\.4\.1\n((?:[a-z]+ local\n){2})LIST 0$', text)
        require(len(listings) == 1 and sorted(listings[0].splitlines()) == [b'bc local', b'freq local'],
                'unexpected installed packages')
        markers = (b'GONE 0', b'verified freq local\nFV 0', b'verified bc local\nBV 0',
                   b'RUN 0', b'  3 red\n  2 blue\nFILTER 0', b'BC 0', b'17\nCOUNT 0', b'USAGE 64')
    elif mode in ('local-withdraw', 'local-recover'):
        listings = re.findall(rb'(?m)^make 4\.4\.1\n((?:[a-z]+ (?:local|pending)\n){2})LIST 0$', text)
        require(len(listings) == 1 and sorted(listings[0].splitlines()) == [b'bc local', b'freq pending'],
                'unexpected pending packages')
        if mode == 'local-withdraw':
            children = 0
            markers = (b'BUILTIN 1', b'LIVE 1', b'CUT 0 pending', b'LIST 0')
        else:
            children = 1
            markers = (b'LIST 0', b'RELINK 0', b'BLOCK 1', b'removed freq local\nRECOVER 0',
                       b'AGAIN 1', b'installed freq local\nREINSTALL 0', b'removed freq local\nREMOVE 0')
    elif mode == 'local-absent':
        children = 3
        denied = re.findall(rb'(?m)^DENIED (?:126|127)$', text)
        require(len(denied) == 1, 'expected removed package refusal')
        markers = (b'make 4.4.1\nbc local\nLIST 0', b'ABSENT 1', denied[0], b'verified bc local\nBV 0',
                   b'BC 0', b'28\nCOUNT 0', b'HOME 0', b'  3 red\n  2 blue\nWORDS 0')
    elif mode == 'library-source':
        children = 0
        markers = (b'verified make 4.4.1\nMV 0', b'FILE Makefile 0 248', b'FILE main.c 0 403',
                   b'FILE map.c 0 210', b'FILE mode.h 0 64')
    elif mode in ('library-first', 'library-last', 'local-first', 'local-last'):
        children = 0
        markers = (b'FIRST 0 1144' if mode.endswith('-first') else b'LAST 0 1144',)
    elif mode in ('library-build', 'library-rebuild'):
        children = 8
        recipes = [b'/bin/cc -c map.c mode.h -o map.o', b'/bin/cc -ar map.o -o libcase.a',
                   b'/bin/cc main.o libcase.a -o recase']
        if mode == 'library-build':
            recipes.insert(0, b'/bin/cc -c main.c -o main.o')
            recipes.append(b'/bin/cc bytecount.c -o bc')
            markers = (b'BUILD 0', b'CASE 0', b'AETHER 42\nUPPER 0', b'BC 0', b'10\nCOUNT 0')
        else:
            markers = (b"make: 'recase' is up to date.", b'SKIP 0', b'STALE 0', b'REBUILD 0',
                       b'PROTECT 2', b'INVALID 2', b'RUN 0', b'aether 42\nLOWER 0')
        require(re.findall(rb'(?m)^/bin/cc [^\n]+$', text) == recipes, 'unexpected Make recipe order')
    elif mode in ('object-seed', 'library-seed', 'local-seed'):
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0',)
    elif mode == 'object-prepare':
        children = 0
        markers = (b'verified make 4.4.1\nMV 0', b'FILE Makefile 0 201', b'FILE main.c 0 682',
                   b'FILE stats.h 0 165', b'FILE tabs.h 0 64')
    elif mode == 'object-main':
        children = 2
        markers = (b'FILE main.c 0 1201', b'MAIN 0', b'FIRST 0')
    elif mode == 'object-build':
        children = 2
        markers = (b'FILE scan.c 0 1025', b'SCAN 0', b'SECOND 0')
    elif mode == 'object-link':
        children = 7
        markers = (b'LINK 0', b'SAVE 0', b'RUN 0', b'1 4 11 9\nOUTPUT 0', b'MEASURE 0',
                   b'PROGRAM 0', b'REFUSED 126', b'INVALID 2', b'EMPTY 0')
        for label in (b'OBJECT', b'BYTES'):
            sizes = re.findall(rb'(?m)^(\d+)\n' + label + rb' 0$', text)
            require(len(sizes) == 1 and 4096 < int(sizes[0]) <= 16384, 'expected a multi-page file')
    elif mode == 'object-rebuild':
        children = 8
        markers = (b'COLD 0', b'1 4 11 9\nRESET 0', b"make: 'stats' is up to date.", b'SKIP 0',
                   b'STALE 0', b'REBUILD 0', b'REPLACE 0', b'RELINK 0', b'CHANGED 0',
                   b'1 4 11 7\nUPDATED 0', b'SAVED 0', b'1 4 11 9\nORIGINAL 0')
    elif mode == 'link-seed':
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0',
                   b'app: main.c plus.c api.h\n\t@/bin/cc main.c plus.c api.h\n'
                   b'bc: bc.c\n\t@/bin/cc bc.c\nRULES 0')
    elif mode == 'link-build':
        children = 3
        markers = (b'verified make 4.4.1\nMV 0', b'BUILD 0', b'SAVE 0', b'RUN 42')
    elif mode == 'link-rebuild':
        children = 8
        markers = (b'SAVED 42', b"make: 'app' is up to date.", b'SKIP 0', b'STALE 0',
                   b'BUILD 0', b'CHANGED 43', b'MISSING 2', b'EMPTY 0', b'REFUSED 126', b'ORIGINAL 42')
    elif mode == 'link-package':
        children = 3
        markers = (b'SOURCE 0 2288', b'BC 0', b'COUNT 0', b'6\nVALUE 0')
    elif mode == 'cc-seed':
        children = 0
        markers = (b'installed make 4.4.1\nMADD 0', b'app: main.c\n\t@/bin/cc\nRULES 0',
                   b'int main(void) { return 6 * 7; }\nSOURCE 0')
    elif mode == 'cc-build':
        children = 3
        markers = (b'verified make 4.4.1\nMV 0', b'BUILD 0', b'SAVE 0', b'RUN 42')
    else:
        children = 8
        markers = (b'SAVED 42', b"make: 'app' is up to date.", b'SKIP 0', b'BUILD 0',
                   b'CHANGED 43', b'INVALID 2', b'EMPTY 0', b'ORIGINAL 42')
        require(len(re.findall(rb'(?m)^REFUSED (?:126|127)$', text)) == 1,
                'expected invalid executable refusal')
    require(descendants == children, 'unexpected compiler process count')
    installing = (*CC_SEEDS, 'local-recover', 'zpipe-config', 'project-rebuild', 'writer-build', 'puff-build', 'comm-build', 'xxd-build')
    installs = 2 if mode == 'local-install' else int(mode in installing)
    require(text.count(b'\ninstalled ') == installs, 'unexpected install count')
    require(b'Timestamp out of range' not in text and b'clock skew' not in text.lower()
            and b'in the future' not in text, 'invalid compiler build time')
    if mode in LOCAL_STAGES:
        require(text.count(b'\nremoved ') == (2 if mode == 'local-recover' else 0),
                'unexpected removal count')
    cursor = 0
    for marker in markers:
        if mode in LOCAL_STAGES[-3:]:
            position = text.find(b'\n' + marker + b'\n', cursor)
            require(position >= 0, 'missing or out of order removal result')
            cursor = position + len(marker) + 1
        require(text.count(b'\n' + marker + b'\n') == 1, f'missing compiler result {marker!r}')


def check_time(text, start, end, previous):
    samples = re.findall(rb'(?m)^UTC ([0-9]{1,12})$', text)
    require(len(samples) == 1, 'expected one Zsh UTC observation')
    sample = int(samples[0])
    # The guest anchors to an integral RTC second before launching Zsh.
    require(start - 1 <= sample <= end + 1, 'guest UTC outside the boot window')
    require(previous is None or sample > previous, 'guest UTC did not advance')
    return sample


def check_recipe(text, mode, descendants):
    require(b'Timestamp out of range' not in text and b'clock skew' not in text.lower()
            and b'in the future' not in text, 'invalid Make clock or file time')
    expected = [b'verified make 4.4.1\nMV 0', b'verified wc 0.8.14\nWV 0', b'BUILD 0']
    if mode == 'recipe-seed':
        require(descendants == 0, 'unexpected external command during recipe setup')
        expected = [b'installed wc 0.8.14\nWCADD 0', b'a.c\nz.c\nFILES 0',
                    b'.PHONY: all bad\nall:\n\t@/pkg/wc -l\ncount: sources\n\t@/pkg/wc -l\n'
                    b'bad:\n\t@/pkg/wc -c\nRULES 0']
    elif mode == 'recipe-build':
        expected.extend([b'installed make 4.4.1\nMADD 0', b'2\nRESULT 0'])
        require(text.count(MAKE_VERSION) == 1 and b'\nMVERSION 0\n' in text,
                'missing Make version or exit')
        require(descendants == 3, 'expected version, Make and one recipe child')
    else:
        expected.extend([b'2\nSAVED 0', b'NEWER 0', b"make: 'count' is up to date.",
                         b'SKIP 0', b'STALE 0', b'3\nRESULT 0', b'make: /pkg/wc: Permission denied',
                         b'BAD 2', b'3\nAFTER 0'])
        require(descendants == 5, 'expected three Make and only two recipe children')
    require(text.count(b'\ninstalled ') == (0 if mode == 'recipe-rebuild' else 1),
            'wrong number of package installations')
    for line in expected:
        require(text.count(b'\n' + line + b'\n') == 1, f'missing or duplicate recipe result {line!r}')


def check_make(text, mode, make_choice=None):
    require(make_choice is None or make_choice in MAKE_CHOICES, 'unknown Make choice')
    verified = b'verified make 4.4.1' + (b' ' + make_choice.encode() if make_choice else b'')
    if make_choice is not None:
        require(text.count(b'\nverified make 4.4.1') == 1, 'ambiguous Make choice verification')
    expected = [b'bytecount 0.1\nwc 0.8.14\ntoybox-dev 0.8.14\nmake 4.4.1\nLIST 0',
                verified + b'\nMVERIFY 0']
    denied = [b'MFLAG']
    if mode == 'make-install':
        expected.append(b'installed make 4.4.1\nMADD 0')
        denied.extend((b'MABSENT', b'MDUP'))
        require(text.count(b'\ninstalled ') == 1, 'unexpected publication')
    else:
        require(b'\ninstalled ' not in text, 'unexpected cold installation')
        expected.extend((b'abcdef SAVED 0', b'verified bytecount 0.1\nVERIFY 0',
                         b'verified wc 0.8.14\nWCVERIFY 0', b'verified toybox-dev 0.8.14\nTV 0'))
        require(re.search(rb'(?m)^6\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*RUN 0\n', text),
                'cold bytecount failed')
    for line in expected:
        require(text.count(b'\n' + line + b'\n') == 1, f'missing or duplicate output {line!r}')
    for label in denied:
        require(re.search(rb'\n' + label + rb' [1-9]\d*\n', text), 'missing refusal ' + str(label))
    pattern = rb'(?m)^' + re.escape(MAKE_VERSION) + rb'(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*MVERSION 0\n'
    require(text.count(b'\nGNU Make ') == 1 and re.search(pattern, text), 'wrong Make version or exit')


def check_retirement(raw, expected, retired):
    admits = list(re.finditer(rb'^NATIVE MEMORY admitted slot=(\d+) generation=(\d+) .*$', raw, re.M))
    terms = list(re.finditer(boot.TERMINAL, raw, re.M))
    cleanup = list(re.finditer(rb'^NATIVE CLEANUP [^\n]*$', raw, re.M))
    require([row.groups() for row in admits] == expected
            and len(admits) == raw.count(b'NATIVE MEMORY admitted ')
            and [row.groups() for row in terms] == [(*who, b'1', b'0') for who in retired]
            and len(terms) == raw.count(b'NATIVE terminal ')
            and len(cleanup) == raw.count(b'NATIVE CLEANUP') == 7 * len(retired),
            'wrong guest admissions, terminal states or cleanup count')
    # A terminal result alone cannot settle a generation. Require all seven
    # kernel boundaries before the next restart, including the exact count
    # transition at final reclaim. Slot 10 is the supervisor on this image.
    reclaims = []
    for index, (slot, generation) in enumerate(retired):
        steps = cleanup[index * 7:(index + 1) * 7]
        require(terms[index].end() <= steps[0].start(), 'cleanup before terminal')
        for phase, row in enumerate(steps, 1):
            selected = slot if phase == 1 else b'10'
            pages = 640 if slot == b'1' else 8192
            count = index + (phase == 7)
            require(row.group() == b'NATIVE CLEANUP v=1 slot=%s generation=%s phase=%d '
                    b'selected=%s pages=%d reclaimed=%d' % (slot, generation, phase, selected, pages, count),
                    'wrong guest cleanup phase, identity or progress')
        reclaims.append(steps[-1])
    return admits, terms, reclaims


def check_rescue_console(parts, transport):
    stages = transport.get('input_stages', [])
    require(len(stages) == len(RESCUE_LIFECYCLE) and all(
        row['input_bytes'] == row['accepted_bytes'] == len(command)
        for row, command in zip(stages, RESCUE_LIFECYCLE)), 'incomplete rescue control input')
    require(len(parts) == 5 and not parts[-1].strip(), 'expected EOF at an empty prompt')
    start, wait, after = (part.splitlines() for part in parts[1:4])
    match = re.fullmatch(rb'START sh is ([1-9][0-9]*) fresh', start[-1]) if start else None
    require(match and start == [RESCUE_LIFECYCLE[0][:-1], match[0]]
            and wait == [RESCUE_LIFECYCLE[1][:-1], b'WAIT', b'\x03']
            and after == [RESCUE_LIFECYCLE[3][:-1], b'AFTER 130 ' + match[1] + b' kept'],
            'rescue interrupt did not preserve the original shell and state')
    return dict(pid=int(match[1]), interrupt_status=130, eof=True, mode_restored=True)


def file_continuity(session, mode, disk, qemu_digest, names=None):
    """Only advance from the preceding successful, stopped rescue boot."""
    paths = mode in PATH_STEPS
    sequence = tuple(PATH_STEPS if paths else FILE_STEPS)
    role, pin = (PATH_ROLE, PATH_ISO) if paths else ('development-rescue', FILE_ISO)
    if mode in SELECTED_MODES or mode == POWER_CUT:
        name_steps(POWER_SEED if mode == POWER_CUT else mode, names)
        sequence, role, pin = selected_profile(mode)
    number = sequence.index(mode)
    require(number in (1, 2) and len(list(session.glob('boot-*'))) == number,
            'wrong rescue boot sequence')
    stage = session / f'boot-{number}'
    previous = boot.read_json(stage / 'result.json')
    prior = sequence[number - 1]
    require(previous.get('mode') == prior and previous.get('status') == 'passed'
            and previous.get('role') == role and previous.get('names') == names
            and previous.get('iso') == pin
            and previous.get('qemu') == qemu_digest and previous.get('disk') == boot.identity(disk)
            and isinstance(previous.get('after'), str)
            and re.fullmatch('[a-f0-9]{64}', previous['after']),
            'missing or mismatched rescue export')
    raw = boot.regular(stage / 'uart.bin').read_bytes()
    require(check(raw, prior, previous['transport'], names=names) == previous.get('observed'),
            'rescue export does not match capture')
    return boot.written_native_media_snapshot(disk, previous['after'])


def check_file_steps(raw, parts, mode, transport):
    steps = FILE_STEPS[mode]
    stages = transport.get('input_stages', [])
    require(len(stages) == len(steps) == len(parts) - 1 == raw.count(RESCUE_PROMPT)
            and not parts[0].strip() and not transport.get('hangup_sent')
            and b'AETHER DISKLESS RESCUE' not in raw, 'wrong rescue file session')
    cursor = 0
    for stage, (line, expected), response in zip(stages, steps, parts[1:]):
        start = raw.index(RESCUE_PROMPT, cursor)
        cursor = start + len(RESCUE_PROMPT)
        require(stage.get('prompt_offset') == start and stage.get('uart_offset') == cursor
                and stage.get('input_bytes') == stage.get('accepted_bytes') == len(line),
                'rescue file input missed its prompt')
        require(response == line[:-1] + b'\n' + expected,
                f'wrong rescue file response for {line!r}')


def check_rescue(raw, transport, mode):
    inputs = FILE_INPUTS.get(mode, RESCUE_LIFECYCLE if mode == 'rescue-lifecycle' else RESCUE_INPUTS)
    # Zsh can clear a partial line with a padded percent before each prompt.
    padding = b'%' + b' ' * 78 + b'\r \r'
    text = raw.replace(padding + RESCUE_PROMPT, RESCUE_PROMPT).replace(b'\r', b'')
    require(transport.get('terminal') == 'halt' and transport.get('stdout_eof')
            and transport.get('stderr_eof') and transport.get('input_bytes') == sum(map(len, inputs))
            and not any(token in text for token in (PROMPT, b'AETHER PANIC:', b'NATIVE fault ',
                                                    b'AETHER HASH FAIL', b'FS UNCERTAIN')),
            'incomplete rescue session or unexpected failure')
    # An empty canonical EOF does not echo a newline after the prompt.
    if mode == 'rescue-lifecycle':
        text = text.replace(RESCUE_PROMPT + b'NATIVE terminal ', RESCUE_PROMPT + b'\nNATIVE terminal ')
    identities = [(b'0', b'1'), (b'1', b'1')]
    admits, terms, reclaims = check_retirement(text, identities, identities[::-1])
    owner = OWNER.search(text)
    halt = HALT.search(text)
    require(owner and int(owner[1]) > 0 and owner[2] == b'0' and halt and b'reclaimed=2\n' in halt[0]
            and text.count(b'AETHER DEVELOPMENT OWNER') == text.count(b'NATIVE init halted')
            == text.count(b'AETHER NATIVE BLOCK PASS') == 1
            and admits[0].end() <= admits[1].start() < text.find(RESCUE_PROMPT) < terms[0].start()
            and reclaims[0].end() <= terms[1].start() and reclaims[1].end() <= owner.start()
            and owner.end() <= halt.start() + 1, 'wrong rescue lifecycle')
    session = text[admits[1].end():terms[0].start()]
    parts = session.split(RESCUE_PROMPT)
    result = dict(shell='sh', interactive=True, descendants=0, reclaims=2, clean_halt=True)
    if mode in FILE_STEPS:
        check_file_steps(raw, parts, mode, transport)
        result.update(active='bad' if mode == FILE_SEED else 'mode=safe', backup='mode=safe')
        return result
    if mode == 'rescue-lifecycle':
        require(text.count(RESCUE_PROMPT) == 4, 'unexpected lifecycle prompt count')
        result.update(check_rescue_console(parts, transport))
        return result
    require(text.count(RESCUE_PROMPT) == len(parts) - 1 == len(RESCUE_INPUTS),
            'unexpected rescue prompt count')
    for (_, expected), response in zip(RESCUE_STEPS, parts[1:]):
        require(response.splitlines()[-1:] == [expected] and response.splitlines().count(expected) == 1,
                f'wrong rescue response for {expected!r}')
    return result


def check_diskless_rescue(raw, transport):
    """Require the disk-free sh workload and the sole admitted shell's retirement."""
    padding = b'%' + b' ' * 78 + b'\r \r'
    text = raw.replace(padding + RESCUE_PROMPT, RESCUE_PROMPT).replace(b'\r', b'')
    stages = transport.get('input_stages', [])
    require(transport.get('terminal') == 'halt' and transport.get('stdout_eof')
            and transport.get('stderr_eof') and not transport.get('hangup_sent')
            and transport.get('input_bytes') == sum(map(len, DISKLESS_INPUTS))
            and len(stages) == len(DISKLESS_INPUTS) and all(
                row.get('input_bytes') == row.get('accepted_bytes') == len(command)
                for row, command in zip(stages, DISKLESS_INPUTS)),
            'incomplete diskless rescue input or transport')
    require(not any(token in text for token in (PROMPT, b'AETHER PANIC:', b'NATIVE fault ',
                    b'AETHER HASH FAIL', b'FS UNCERTAIN', b'AETHER FS RESTART', b'AETHER TTY ',
                    b'AETHER RESCUE TOOLS', b'AETHER RESCUE EXEC')),
            'unexpected diskless rescue failure or profile')
    admits, terms, reclaims = check_retirement(text, [(b'1', b'1')], [(b'1', b'1')])
    banner = list(re.finditer(rb'^AETHER DISKLESS RESCUE v=1\n', text, re.M))
    owner = re.search(rb'^' + OWNER.pattern, text, re.M)
    halt = HALT.search(text)
    require(len(banner) == text.count(b'AETHER DISKLESS RESCUE') == 1
            and owner and owner[2] == b'0' and halt and b'reclaimed=1\n' in halt[0]
            and text.count(b'AETHER DEVELOPMENT OWNER') == text.count(b'NATIVE init halted')
                == text.count(b'AETHER NATIVE BLOCK PASS') == 1
            and banner[0].end() <= admits[0].start()
            and admits[0].end() <= text.find(RESCUE_PROMPT) < terms[0].start()
            and reclaims[0].end() <= owner.start() and owner.end() <= halt.start() + 1
            and text.endswith(b'reclaimed=1\nAETHER NATIVE BLOCK PASS\n'),
            'wrong diskless rescue lifecycle')
    session = text[admits[0].end():terms[0].start()]
    parts = session.split(RESCUE_PROMPT)
    require(text.count(RESCUE_PROMPT) == len(parts) - 1 == len(DISKLESS_INPUTS),
            'unexpected diskless rescue prompt count')
    for (command, expected), response in zip(DISKLESS_STEPS, parts[1:]):
        require(response == command[:-1] + b'\n' + expected + b'\n',
                f'wrong diskless rescue response for {command!r}')
    require(parts[-1] == b'exit 0\n', 'missing diskless rescue exit')
    return dict(shell='sh', interactive=True, descendants=0, reclaims=1,
                clean_halt=True, storage=False, builtins=7, cwd='/')


def check_tr_stream(raw, stages):
    """Bind the two echoed records and un-terminated output to separate writes."""
    cursor = 0
    for stage, marker in zip(stages, (RESCUE_PROMPT, RESCUE_PROMPT, TR_EXEC, TR_ECHO, RESCUE_PROMPT)):
        start = raw.find(marker, cursor)
        cursor = start + len(marker)
        require(start >= 0 and stage.get('prompt_offset') == start
                and stage.get('uart_offset') == cursor, 'tr input stage crossed its marker')
    output = b'AbC7z'
    stream = TR_EXEC + TR_ECHO + output
    require(raw.count(TR_EXEC) == 1 and raw.count(stream + b'NATIVE terminal slot=2 ') == 1,
            'tr input echo or buffered output at EOF differs')
    # tr strips both record terminators. Restore the receipt boundary only
    # after matching every byte, then reuse the common retirement checks.
    return raw.replace(stream, TR_EXEC, 1)


SET_OUTPUT = {
    b'tr': b'AbC7z', b'sed': b'new new\r\n',
    b'sha256sum': hashlib.sha256(b'abc\n').hexdigest().encode() + b'  -\r\n',
    b'tail': b'b\r\nc\r\n', b'grep': b'Aether yes\r\n',
    b'sort': b'a\r\nz\r\nz\r\n', b'awk': b'Alpha\r\n',
}


def check_set_output(raw, stages, inputs):
    """Validate each complete child byte interval before parsing lifetime receipts."""
    cursor = 0
    for stage, item in zip(stages, inputs):
        marker = TR_EXEC if item.endswith(b'\x04') else RESCUE_PROMPT
        start = raw.find(marker, cursor)
        cursor = start + len(marker)
        require(start >= 0 and stage.get('prompt_offset') == start
                and stage.get('uart_offset') == cursor, 'rescue set input crossed its marker')
    prefix, *children = raw.split(TR_EXEC)
    count = len(COMPLETE_STEPS if inputs == RESCUE_COMPLETE else SET_STEPS) - 1
    require(len(children) == count, 'rescue set exec count differs')
    verified = [prefix]
    mismatches = []
    for child, (command, _, _, records) in zip(children, SET_CASES):
        name = command.split()[0]
        body, terminal, rest = child.partition(b'NATIVE terminal slot=2 ')
        require(terminal, 'missing child terminal receipt')
        if records:
            expected = records.replace(b'\r', b'\r\n') + SET_OUTPUT[name]
            matches = body == expected
        elif name == b'find':
            # GNU findutils quotes diagnostics with locale quotation marks.
            matches = body == "find: ‘/missing’: Permission denied\r\n".encode()
        elif name == b'ls':
            matches = body == b"ls: cannot access '/missing': Permission denied\r\n"
        elif name == b'stty':
            matches = body == b"stty: 'standard input': Permission denied\r\n"
        else:
            subject = rb"(?:cannot (?:access|stat|remove) )?(?:'/missing'|/missing)"
            error = rb'(?:Permission denied|No such file or directory)'
            matches = re.fullmatch(name + b': ' + subject + b': ' + error + rb'\r\n', body)
        if not matches:
            mismatches.append(name.decode())
        verified.append(terminal + rest)
    # Toybox output is checked against its prompt interval by the shared checker.
    verified.extend(children[len(SET_CASES):])
    return TR_EXEC.join(verified), mismatches


def check_power_response(raw, stages, mode, next_prompt):
    """Validate the completed fixed recovery command before sending another."""
    require(mode in POWER_RECOVERY_MODES and isinstance(stages, list) and stages,
            'power recovery response has no completed input')
    steps = name_steps(mode, list(POWER_NAMES))
    number = len(stages) - 1
    require(number < len(steps), 'unexpected prompt after recovery exit')
    line, expected, status = steps[number]
    stage = stages[-1]
    require(stage.get('accepted_bytes') == stage.get('input_bytes') == len(line)
            and stage['uart_offset'] == stage['prompt_offset'] + len(RESCUE_PROMPT)
            and raw[stage['prompt_offset']:stage['uart_offset']] == RESCUE_PROMPT
            and next_prompt > stage['uart_offset'], 'power recovery input missed prompt')
    response = raw[stage['uart_offset']:next_prompt].removesuffix(serial.POWER_DECORATION).replace(b'\r', b'')
    if status is not None:
        generation = sum(row[2] is not None for row in steps[:number + 1])
        pages = BACKUP_PAGES[line[5:].split()[0]]
        admission = (b'NATIVE MEMORY admitted slot=2 generation=%d used=%d remaining=%d\n'
                     b'AETHER RESCUE EXEC v=1\n' % (generation, pages, 640 - pages))
        terminal = b'NATIVE terminal slot=2 generation=%d kind=1 detail=%d\n' % (generation, status)
        cleanup = b''.join(b'NATIVE CLEANUP v=1 slot=2 generation=%d phase=%d selected=%d pages=640 reclaimed=%d\n' %
                           (generation, phase, 2 if phase == 1 else 10, generation - 1 + (phase == 7))
                           for phase in range(1, 8))
        output, separator, result = expected.rpartition(b'\n')
        expected = admission + output + separator + terminal + cleanup + result
    require(response == line[:-1] + b'\n' + expected + b'\n',
            'power recovery response differs before next input')


def check_rescue_tools(raw, transport, mode, names=None):
    """Require each child to retire before its shell status and the next prompt."""
    tr = mode == TR_CHECK
    paths = mode in PATH_STEPS
    named = mode in SELECTED_MODES
    storage = named or paths or mode == STORAGE_CHECK
    workload = name_steps(mode, names) if named else {**PATH_STEPS, STORAGE_CHECK: STORAGE_STEPS, COMPLETE_CHECK: COMPLETE_STEPS, SET_CHECK: SET_STEPS, TR_CHECK: TR_STEPS, APPLETS_CHECK: APPLETS_STEPS, TOOLS_CHECK: TOOLS_STEPS}[mode]
    inputs = step_inputs(workload) if named else PATH_INPUTS[mode] if paths else STORAGE_INPUTS if storage else DISK_FREE_INPUTS[mode]
    statuses = [status for _, _, status in workload if status is not None]
    padding = b'%' + b' ' * 78 + b'\r \r'
    stages = transport.get('input_stages', [])
    require(transport.get('terminal') == 'halt' and transport.get('stdout_eof')
            and transport.get('stderr_eof') and not transport.get('hangup_sent')
            and transport.get('input_bytes') == sum(map(len, inputs))
            and len(stages) == len(inputs) and all(
                row.get('input_bytes') == row.get('accepted_bytes') == len(command)
                for row, command in zip(stages, inputs)), 'incomplete rescue tools input')
    if storage:
        cursor = 0
        for stage, line in zip(stages, inputs):
            marker = b'\r\nWAIT\r\n' if line == b'\x03' else RESCUE_PROMPT
            start = raw.find(marker, cursor)
            cursor = start + len(marker)
            require(start >= 0 and stage.get('prompt_offset') == start
                    and stage.get('uart_offset') == cursor, 'storage input missed prompt')
    if tr:
        raw = check_tr_stream(raw, stages)
    if mode in (SET_CHECK, COMPLETE_CHECK):
        raw, mismatches = check_set_output(raw, stages, inputs)
    text = raw.replace(padding + RESCUE_PROMPT, RESCUE_PROMPT).replace(b'\r', b'')
    require(not any(token in text for token in (PROMPT, b'AETHER PANIC:', b'NATIVE fault ',
                    b'AETHER HASH FAIL', b'FS UNCERTAIN', b'AETHER FS RESTART', b'AETHER TTY ')),
            'unexpected rescue tools failure or profile')
    admits = list(re.finditer(rb'^NATIVE MEMORY admitted slot=(\d+) generation=(\d+) '
                              rb'used=(\d+) remaining=(\d+)\n', text, re.M))
    ends = list(re.finditer(rb'^NATIVE terminal slot=(\d+) generation=(\d+) kind=(\d+) detail=(\d+)\n', text, re.M))
    cleanup = list(re.finditer(rb'^NATIVE CLEANUP [^\n]+\n', text, re.M))
    execs = list(re.finditer(rb'^AETHER RESCUE EXEC v=1\n', text, re.M))
    expected_admits = [(b'1', b'1')] + [(b'2', str(g).encode()) for g, status in enumerate(statuses, 1) if status != 126]
    retired = [(b'2', str(g).encode(), status) for g, status in enumerate(statuses, 1)]
    retired.append((b'1', b'1', 0))
    if storage:
        expected_admits.insert(0, (b'0', b'1'))
        retired.append((b'0', b'1', 0))
    require([m.group(1, 2) for m in admits] == expected_admits
            and len(admits) == text.count(b'NATIVE MEMORY admitted ')
            and [m.groups() for m in ends] == [(slot, gen, b'1', str(status).encode()) for slot, gen, status in retired]
            and len(ends) == text.count(b'NATIVE terminal ')
            and len(cleanup) == text.count(b'NATIVE CLEANUP') == 7 * len(retired)
            and len(execs) == text.count(b'AETHER RESCUE EXEC') == len(expected_admits) - 1 - storage,
            'rescue tools process identities or counts differ')
    require(all(0 < int(m[3]) and int(m[3]) + int(m[4]) == (8192 if m[1] == b'0' else 640) for m in admits),
            'rescue tools admission pages differ')
    owner = re.search(rb'^' + OWNER.pattern, text, re.M)
    halt = HALT.search(text)
    profile = b'AETHER RESCUE TR' if tr else b'AETHER RESCUE TOOLS'
    if mode in (SET_CHECK, COMPLETE_CHECK):
        profile = b'AETHER RESCUE SET'
    banner = b'AETHER DISKLESS RESCUE v=1\n' + profile + b' v=1\n'
    if storage:
        banner = b'AETHER STORAGE RESCUE v=1\nAETHER RESCUE SET v=1\n'
    if paths or named:
        banner += b'AETHER PATH RESCUE v=1\n'
    if named:
        banner += b'AETHER NAME RESCUE v=1\n'
    moving = mode in (POWER_SEED, *POWER_RECOVERY_MODES) or mode in MOVE_MODES or mode in INTERRUPT_MODES
    selecting = moving or mode in SELECT_MODES
    backing_up = selecting or mode in BACKUP_MODES
    directories = backing_up or mode in DIRS_MODES
    transforming = directories or mode in TRANSFORM_MODES
    inspecting = transforming or mode in INSPECT_MODES
    if inspecting:
        banner += b'AETHER INSPECT RESCUE v=1\n'
    if transforming:
        banner += b'AETHER TRANSFORM RESCUE v=1\n'
    if directories:
        banner += b'AETHER DIRS RESCUE v=1\n'
    if backing_up:
        banner += b'AETHER BACKUP RESCUE v=1\n'
    if selecting:
        banner += b'AETHER SELECT RESCUE v=1\n'
    if moving:
        banner += b'AETHER MOVE RESCUE v=1\n'
    require(text.count(b'AETHER MOVE RESCUE') == int(moving)
            and text.count(b'AETHER SELECT RESCUE') == int(selecting)
            and text.count(b'AETHER BACKUP RESCUE') == int(backing_up)
            and text.count(b'AETHER DIRS RESCUE') == int(directories)
            and text.count(b'AETHER TRANSFORM RESCUE') == int(transforming)
            and text.count(b'AETHER INSPECT RESCUE') == int(inspecting)
            and text.count(b'AETHER NAME RESCUE') == int(named)
            and text.count(b'AETHER PATH RESCUE') == int(paths or named)
            and text.count(banner) == text.count(b'AETHER DISKLESS RESCUE') + text.count(b'AETHER STORAGE RESCUE')
                == text.count(b'AETHER RESCUE TOOLS') + text.count(b'AETHER RESCUE TR') + text.count(b'AETHER RESCUE SET') == 1 and text.index(banner) < admits[int(storage)].start()
            and (not storage or admits[0].end() <= text.index(banner))
            and owner and int(owner[1]) > 0 and int(owner[2]) == len(statuses)
            and text.count(b'AETHER DEVELOPMENT OWNER') == text.count(b'NATIVE init halted')
                == text.count(b'AETHER NATIVE BLOCK PASS') == 1
            and halt and owner.end() <= halt.start() + 1 and halt.end() == len(text)
            and text.endswith(b'reclaimed=%d\nAETHER NATIVE BLOCK PASS\n' % len(retired)),
            'rescue tools Owner or final halt differs')
    for index, (end, (slot, gen, _)) in enumerate(zip(ends, retired)):
        steps = cleanup[index * 7:(index + 1) * 7]
        require(end.end() <= steps[0].start(), 'rescue tools cleanup before terminal')
        for phase, row in enumerate(steps, 1):
            require(row.group() == b'NATIVE CLEANUP v=1 slot=%s generation=%s phase=%d '
                    b'selected=%s pages=%d reclaimed=%d\n' %
                    (slot, gen, phase, slot if phase == 1 else b'10', 8192 if slot == b'0' else 640, index + (phase == 7)),
                    'rescue tools cleanup phase or progress differs')
        require(steps[-1].end() <= (ends[index + 1].start() if index + 1 < len(ends) else owner.start()),
                'rescue tools retirement out of order')
    # Each prompt interval owns one exact command, output and completed child.
    # Verify receipts first; removing them can then expose only application output.
    session_start = admits[int(storage)].end()
    parts = text[session_start:ends[-2 if storage else -1].start()].split(RESCUE_PROMPT)
    require(len(parts) - 1 == text.count(RESCUE_PROMPT) == len(workload) + 1
            and not parts[0].strip() and parts[-1] == b'exit 0\n',
            'rescue tools prompt count or exit differs')
    offset = session_start + len(parts[0])
    child = 0
    for (command, expected, status), response in zip(workload, parts[1:]):
        start = offset + len(RESCUE_PROMPT)
        stop = start + len(response)
        visible = re.sub(rb'(?m)^(?:NATIVE (?:MEMORY admitted |terminal |CLEANUP )[^\n]*|AETHER RESCUE EXEC v=1)\n', b'', response)
        ending = b'' if command == RESCUE_PAUSE[0] else b'\n'
        require(visible == command[:-1] + b'\n' + expected + ending,
                f'wrong rescue tools response for {command!r}')
        if status is not None:
            end = ends[child]
            reclaim = cleanup[child * 7 + 6]
            label = expected.splitlines()[-1] + b'\n'
            label_at = stop - len(label)
            require(start + len(command) <= end.start() and reclaim.end() <= label_at,
                    'rescue tools status preceded child retirement')
            if status != 126:
                admit, marker = admits[child + 1 + storage], execs[child]
                require(start + len(command) <= admit.start() and admit.end() <= marker.start()
                        and marker.end() <= end.start(), 'rescue tools exec outside child lifetime')
                pages = (b'55', b'585') if tr else (b'68', b'572')
                if storage:
                    page_counts = BACKUP_PAGES if backing_up else DIRS_PAGES if directories else TRANSFORM_PAGES if transforming else INSPECT_PAGES if inspecting else PATH_PAGES
                    used = page_counts[command[5:].split()[0]] if paths or named else STORAGE_CASES[child][1]
                    pages = (b'%d' % used, b'%d' % (640 - used))
                if mode in (SET_CHECK, COMPLETE_CHECK) and child < len(SET_CASES):
                    used = SET_CASES[child][1]
                    pages = (b'%d' % used, b'%d' % (640 - used))
                require(admit.group(3, 4) == pages
                        and expected + b'\n' == text[marker.end():end.start()] + label,
                        'rescue tools image size or child output differs')
            child += 1
        offset = stop
    result = dict(shell='sh', interactive=True, descendants=len(statuses), reclaims=len(retired),
                  clean_halt=True, storage=storage, tools=len(execs))
    if named:
        result.update(names=list(names), denied=statuses.count(126))
        if mode in POWER_RECOVERY_MODES:
            result.update(phase='restored' if mode == POWER_RECOVER else 'verified', backup_verified=True)
        elif mode == POWER_SEED:
            result.update(phase='backed-up')
        elif mode in INTERRUPT_MODES:
            result.update(phase=('interrupted', 'rolled-back', 'recovered')[INTERRUPT_MODES.index(mode)])
        elif moving:
            result.update(phase=('saved', 'rolled-back', 'recovered')[MOVE_MODES.index(mode)])
        elif selecting:
            result.update(restored=mode != SELECT_SEED, sibling_verified=True,
                          backups_remaining=2 - SELECT_MODES.index(mode))
        elif backing_up:
            result.update(restored=mode != BACKUP_SEED, backup_removed=mode != BACKUP_SEED)
        elif directories:
            result.update(directory_mode='0755' if mode == DIRS_SEED else 'absent')
        elif transforming:
            result.update(transformed=True, restored=mode != TRANSFORM_SEED)
        elif inspecting:
            result.update(inspected=True, cold=mode == INSPECT_VERIFY)
        else:
            result.update(restored=mode != NAME_SEED)
    elif paths:
        result.update(active='absent' if mode == PATH_SEED else 'mode=safe',
                      moved='damaged' if mode == PATH_SEED else 'absent', backup='mode=safe')
    elif storage:
        result.update(restored_sha256=hashlib.sha256(STORAGE_GOOD).hexdigest(), utilities=sorted(
            {cmd.split()[0].decode() for cmd, _, _ in STORAGE_CASES}))
    if tr:
        result.update(output='AbC7z', canonical_eof=True, child_status=0)
    if mode in (SET_CHECK, COMPLETE_CHECK):
        require(not mismatches, 'rescue output differs for ' + ', '.join(mismatches))
        result['statuses'] = {cmd[5:].split(b';')[0].split()[0].decode(): status
                              for cmd, _, status in workload if status is not None}
    if mode == TOOLS_CHECK:
        result['refused_status'] = 126
    return result


def check_restart(raw, transport):
    """Require the complete fixed session and three-generation lifecycle."""
    raw = raw.replace(b'\r', b'')
    require(transport.get('terminal') == 'halt' and transport.get('stdout_eof')
            and transport.get('stderr_eof') and transport.get('input_bytes') == len(RESTART_INPUT)
            and raw.count(PROMPT) == 1 and b'AETHER PANIC:' not in raw
            and b'NATIVE fault ' not in raw and b'AETHER HASH FAIL' not in raw
            and b'AETHER FS STOP' not in raw and b'FS UNCERTAIN' not in raw,
            'incomplete restart session or unexpected failure')
    expected = [(b'0', b'1'), (b'1', b'1'), (b'0', b'2'), (b'0', b'3')]
    retired = [(b'1', b'1'), (b'0', b'1'), (b'0', b'2'), (b'0', b'3')]
    admits, terms, reclaims = check_retirement(raw, expected, retired)
    labels = [b'AETHER FS RESTART v=1', b'FS DENY used=0 cleanup=unknown started=0',
              b'FS START used=1 cleanup=ok generation=2',
              b'FS START used=2 cleanup=ok generation=3',
              b'FS DENY used=2 cleanup=live started=0']
    markers = []
    for label in labels:
        rows = list(re.finditer(rb'^' + re.escape(label) + rb'\r?$', raw, re.M))
        require(len(rows) == 1, 'missing or duplicate restart result')
        markers.append(rows[0])
    require(raw.count(b'AETHER FS RESTART') == 1 and raw.count(b'FS START ') == 2
            and raw.count(b'FS DENY ') == 2, 'unexpected restart result')
    session = list(re.finditer(rb'^FS-SESSION\r?$', raw, re.M))
    owner = list(re.finditer(rb'^' + OWNER.pattern, raw, re.M))
    halt = list(re.finditer(rb'^NATIVE init halted ticks=\d+ idle=\d+ reclaimed=4\r?$', raw, re.M))
    passed = list(re.finditer(rb'^AETHER NATIVE BLOCK PASS\r?$', raw, re.M))
    require(len(session) == len(owner) == len(halt) == len(passed) == 1
            and int(owner[0].group(1)) > 0 and owner[0].group(2) == b'0'
            and raw.count(b'AETHER DEVELOPMENT OWNER') == raw.count(b'NATIVE init halted')
                == raw.count(b'AETHER NATIVE BLOCK PASS') == 1,
            'missing session result, Owner success or final halt')
    prompt = re.search(re.escape(PROMPT), raw)
    sequence = [admits[0], admits[1], prompt, session[0], terms[0], reclaims[0], markers[0],
                terms[1], reclaims[1], markers[1], admits[2], markers[2], terms[2], reclaims[2], admits[3],
                markers[3], markers[4], terms[3], reclaims[3], owner[0], halt[0], passed[0]]
    require(all(left.end() <= right.start() for left, right in zip(sequence, sequence[1:])),
            'restart lifecycle observations are out of order')
    return dict(engine_generations=3, retries_used=2, reclaims=4, shell_admitted=True,
                descendants=0, export='confirmed', clean_halt=True,
                uncertain_cleanup_refused=True, exhausted_restart_refused=True)


def check_terminal(raw, mode, transport, *, scripted=True):
    text = raw.replace(b'\r', b'')
    require(raw.count(b'AETHER TTY SESSION v=1\n') == 1 and HALT.search(raw),
            'missing terminal session or halt')
    require(b'AETHER PANIC:' not in raw, 'unexpected terminal panic')
    require(transport['terminal'] == 'halt', 'terminal session did not halt')
    cleanups = re.findall(rb'NATIVE CLEANUP v=1 slot=(\d+) generation=(\d+) phase=7 [^\n]+', raw)
    admitted = re.findall(rb'NATIVE MEMORY admitted slot=(\d+) generation=(\d+) [^\n]+', raw)
    endings = list(re.finditer(rb'NATIVE terminal slot=(\d+) generation=(\d+) kind=(\d+) detail=(\d+)\n', raw))
    denied = writer = None
    if mode == 'pipeline':
        refused = [m for m in endings if m.group(1, 2) not in set(admitted)
                   and m.group(3, 4) == (b'1', b'127') and m.group(1) not in (b'0', b'1')]
        require(len(refused) == 1, 'expected one refused pipeline copy without an executable admission')
        denied = refused[0]
        substitution = re.search(rb'\nSUB 11 0\r?\n', raw)
        refusal = re.search(rb'\nBAD 127\r?\n', raw)
        require(substitution is not None and refusal is not None
                and substitution.end() <= denied.start() < refusal.start(),
                'refused pipeline stage out of order')
        # The writer may finish before the denied reader exits. If it loses
        # that race, bytecount returns 1 and reports the failed write on
        # stderr (the serial transport can accept a 16-byte prefix).
        upstream = [m for m in endings if m is not denied
                    and substitution.end() <= m.start() < refusal.start()]
        require(len(upstream) == 1, 'missing or extra writer in refused pipeline')
        writer = upstream[0]
        require(writer.group(1) not in (b'0', b'1') and writer.group(3) == b'1'
                and (writer.group(4) == b'0' or
                     writer.group(4) == b'1' and denied.start() < writer.start()
                     and b'bytecount: I/O f' in raw[denied.end():writer.start()]),
                'unexpected writer outcome in refused pipeline')
    expected = set(admitted) | ({denied.group(1, 2)} if denied is not None else set())
    require(len(admitted) == len(set(admitted)) and expected == set(cleanups),
            'terminal generations were not all reclaimed')
    require(len(cleanups) == len(set(cleanups)) and len(cleanups) >= 2, 'missing terminal reclamation')
    require(re.search(rb'reclaimed=' + str(len(cleanups)).encode() + rb'\nAETHER NATIVE BLOCK PASS\n\Z', raw),
            'terminal final reclaim count differs')
    require(len(endings) == len(expected) and len({m.group(1, 2) for m in endings}) == len(endings)
            and {m.group(1, 2) for m in endings} == expected, 'terminal outcome identities differ')
    receipt_offset = raw.find(b'AETHER TTY HANGUP v=1' if mode == 'hangup' else b'AETHER DEVELOPMENT OWNER v=1')
    for ending in endings:
        slot, generation, kind, detail = ending.groups()
        identity = rb'slot=' + slot + rb' generation=' + generation + rb' '
        admission = re.search(rb'NATIVE MEMORY admitted ' + identity, raw)
        reclaim = re.search(rb'NATIVE CLEANUP v=1 ' + identity + rb'phase=7 ', raw)
        require((admission is not None and admission.start() < ending.start() or ending is denied)
                and ending.start() < reclaim.start() < receipt_offset,
                'terminal observation or reclamation out of order')
        if mode == 'hangup':
            require((kind, detail) == ((b'1', b'0') if slot == b'0' else (b'3', b'143')),
                    'hangup did not stop the admitted process')
        elif ending is not denied and ending is not writer and (kind != b'1' or detail != b'0'):
            require(slot not in (b'0', b'1') and (kind, detail) == (b'4', b'2'),
                    'terminal child did not terminate with SIGINT')
    if mode in ('terminal', 'pipeline'):
        signalled = [m for m in endings if m.group(3, 4) == (b'4', b'2')]
        require(len(signalled) == (2 if mode == 'pipeline' else 1)
                and all(m.start() < raw.rfind(b'AETHER TTY SIGINT v=1\n') for m in signalled),
                'missing native SIGINT termination')
    if mode == 'hangup':
        receipt = b'AETHER TTY HANGUP v=1 mode_cleanup=0 export=confirmed\n'
        require(raw.count(receipt) == 1 and OWNER.search(raw) is None
                and raw.find(receipt) < HALT.search(raw).start()
                and (not scripted or len(cleanups) == 2) and transport.get('hangup_sent') is True,
                'hangup cleanup or export unconfirmed')
        require(not scripted or raw.count(PROMPT) == 1 and raw.count(b'AETHER TTY FOREGROUND v=1\n') == 0,
                'hangup admitted an unexpected command')
    elif mode == 'pipeline':
        return check_pipeline(text, endings, cleanups)
    else:
        receipt = OWNER.findall(raw)
        require(len(receipt) == 1 and int(receipt[0][1]) == 2,
                'terminal child settlement missing')
        require(raw.count(b'AETHER TTY FOREGROUND v=1\n') == 2
                and raw.count(b'AETHER TTY SIGINT v=1\n') == 1,
                'terminal foreground or interrupt missing')
        for line in (b'IMPORT 0', b'TTYCOUNT 0', b'TTYINT 130', b'TTYERR', b'TTYAFTER'):
            require(text.count(b'\n' + line + b'\n') == 1, 'missing terminal output ' + str(line))
        require(re.search(rb'(?m)^4\n(?:NATIVE [^\n]*\n)*TTYCOUNT 0\n', text),
                'terminal input count mismatch')
        require(len(cleanups) == 4, 'terminal cleanup count mismatch')
    return dict(mode_cleanup=0, export='confirmed', clean_halt=True, reclaims=len(cleanups))


def check_pipeline(text, endings, cleanups):
    receipt = OWNER.findall(text)
    require(len(receipt) == 1 and int(receipt[0][1]) == 8 and len(cleanups) == 10,
            'pipeline child settlement missing')
    require(text.count(b'AETHER TTY SIGINT v=1\n') == 2
            and b'AETHER TTY PIPELINE v=1\n' in text, 'pipeline interruption missing')
    for line in (b'PIMPORT 0', b'PSEED 0', b'PIPE 0', b'PREAD 0', b'SUB 11 0',
                 b'PKEEP 0', b'PINT 130', b'AFTER 11', b'PFOLLOW 0', b'PERR'):
        require(text.count(b'\n' + line + b'\n') == 1, 'missing pipeline result ' + str(line))
    for label in (b'PREAD', b'PKEEP'):
        require(re.search(rb'(?m)^1\n(?:NATIVE [^\n]*\n)*' + label + rb' 0\n', text),
                'pipeline file result changed ' + str(label))
    require(re.search(rb'(?m)^11\n(?:NATIVE [^\n]*\n)*PFOLLOW 0\n', text),
            'pipeline follow-up input changed')
    require(text.count(b'\nBAD 127\n') == 1,
            'denied pipeline returned success')
    require(sum(m.group(3, 4) == (b'1', b'127') for m in endings) == 1,
            'missing failed stage terminal outcome')
    pipeline_at = text.rfind(b'AETHER TTY PIPELINE v=1\n')
    signals = list(re.finditer(rb'AETHER TTY SIGINT v=1\n', text))
    signal_at = signals[0].start()
    native_signals = list(re.finditer(rb'NATIVE terminal slot=\d+ generation=\d+ kind=4 detail=2\n', text))
    require(all(pipeline_at < m.start() for m in native_signals)
            and all(pipeline_at < m.start() < text.find(b'\nPINT 130\n') for m in signals),
            'signals preceded the active pipeline')
    require(pipeline_at < signal_at < text.find(b'\nPINT 130\n')
            < text.find(b'\nAFTER 11\n') < text.find(b'\nPFOLLOW 0\n'),
            'pipeline interruption or follow-up out of order')
    return dict(mode_cleanup=0, export='confirmed', clean_halt=True, reclaims=len(cleanups),
                interrupted=2, failed_stage=True)


def check_truncate(raw, mode):
    text = raw.replace(b'\r', b'')
    require(b'AETHER PANIC:' not in raw and b'NATIVE fault ' not in raw,
            'truncate session faulted')
    receipt = list(OWNER.finditer(raw))
    halt = HALT.search(raw)
    require(len(receipt) == 1 and int(receipt[0][2]) == 0 and halt is not None
            and receipt[0].end() <= halt.start() + 1, 'truncate clean exit missing')
    admitted = list(re.finditer(rb'NATIVE MEMORY admitted slot=(\d+) generation=(\d+) [^\n]+\n', raw))
    ended = list(re.finditer(rb'NATIVE terminal slot=(\d+) generation=(\d+) kind=(\d+) detail=(\d+)\n', raw))
    reclaimed = list(re.finditer(rb'NATIVE CLEANUP v=1 slot=(\d+) generation=(\d+) phase=7 [^\n]+\n', raw))
    expected = {(b'0', b'1'), (b'1', b'1')}
    require(len(admitted) == len(ended) == len(reclaimed) == 2
            and all({m.group(1, 2) for m in group} == expected for group in (admitted, ended, reclaimed)),
            'truncate session process identities differ')
    for end in ended:
        identity = end.group(1, 2)
        admit = next(m for m in admitted if m.group(1, 2) == identity)
        reclaim = next(m for m in reclaimed if m.group(1, 2) == identity)
        require(end.group(3, 4) == (b'1', b'0')
                and admit.end() <= end.start() < reclaim.start() < receipt[0].start(),
                'truncate session cleanup out of order')
    require(raw.endswith(b'reclaimed=2\nAETHER NATIVE BLOCK PASS\n'), 'truncate halt cleanup count differs')
    expected_lines = [b'LONG[xyz] 0', b'EMPTY[] 0', b'HELD[kept] 0', b'AFTER[works] 0']
    if mode == 'truncate':
        expected_lines = [b'TSEED 0', b'TSHORT 0', b'TAPPEND 0', b'TESEED 0', b'TEMPTY 0',
                          b'THOLD 0', b'TCLOSE 0', b'THEALTH 0', *expected_lines, b'TDONE 0']
        denied = list(re.finditer(rb'(?m)^TDENY [1-9]\d*\n', text))
        require(len(denied) == 1 and text.find(b'\nTHOLD 0\n') < denied[0].start()
                < text.find(b'\nTCLOSE 0\n'), 'live alias truncation was not refused')
    else:
        expected_lines.append(b'TCOLD 0')
    cursor = 0
    for line in expected_lines:
        marker = b'\n' + line + b'\n'
        require(len(re.findall(rb'(?m)^' + re.escape(line) + rb'\n', text)) == 1,
                'truncate output mismatch ' + str(line))
        at = text.find(marker)
        require(at >= cursor, 'truncate results out of order')
        cursor = at + len(marker) - 1
    root_end = re.search(rb'NATIVE terminal slot=1 generation=1 kind=1 detail=0\n', text)
    root_reclaim = re.search(rb'NATIVE CLEANUP v=1 slot=1 generation=1 phase=7 ', raw)
    engine_end = re.search(rb'NATIVE terminal slot=0 generation=1 kind=1 detail=0\n', raw)
    require(cursor <= root_end.start() and root_reclaim.start() < engine_end.start(),
            'truncate output or shutdown out of order')
    return dict(export='confirmed', clean_halt=True, reclaims=2,
                contents=dict(long='xyz', empty='', held='kept', after='works'))


def truncate_continuity(previous, report, disk):
    require(previous.get('mode') == 'truncate' and previous.get('status') == 'passed'
            and previous.get('iso') == report['iso_sha256'] and previous.get('disk') == boot.identity(disk)
            and previous.get('observed') == dict(export='confirmed', clean_halt=True, reclaims=2,
                contents=dict(long='xyz', empty='', held='kept', after='works')),
            'truncate cold boot requires the checked writer export')
    transport = previous.get('transport', {})
    require(transport.get('status') == 'complete' and transport.get('host_stop_confirmed')
            and transport.get('group_absent') and transport.get('capture_complete')
            and transport.get('terminal') == 'halt', 'truncate writer cleanup unconfirmed')
    return boot.written_native_media_snapshot(disk, previous['after'])


def runner_markers(mode):
    if mode == 'runner-seed':
        return [b'RHELP 0 0', b'aether-run 0.1 (experimental)', b'RVERSION 0 0',
                b'RUSAGE 64', b'RDENIED 2', b'RSOURCE 0', b'RINPUT 0',
                b'RBUILD 0', b'RRUN 23', RUNNER_TEXT, b'RTEXT 0',
                b'RMISSING 2', b'RBAD 2', b'RREBUILD 0', b'RREPLACED 126',
                b'RFOLLOW 126', RUNNER_TEXT, b'RFINAL 0']
    return [b'RSAVED 126', RUNNER_TEXT, b'RTEXT 0',
            b'RFOLLOW 126', RUNNER_TEXT, b'RFINAL 0']


def check_runner(raw, mode, transport):
    text = raw.replace(b'\r', b'')
    # A refused exec has a terminal copied shell but no new image admission.
    results = ([b'RBUILD 0', b'RRUN 23', b'RMISSING 2', b'RBAD 2', b'RREBUILD 0',
                b'RREPLACED 126', b'RFOLLOW 126'] if mode == 'runner-seed'
               else [b'RSAVED 126', b'RFOLLOW 126'])
    refusals = {b'RMISSING 2', b'RBAD 2'}
    statuses = [int(line.split()[1]) for line in results]
    require(transport.get('terminal') == 'halt' and transport.get('stdout_eof')
            and transport.get('stderr_eof') and transport.get('input_bytes') ==
                sum(map(len, CC_INPUTS[mode])), 'runner input or shutdown incomplete')
    require(not any(marker in text for marker in
                    (b'AETHER PANIC:', b'NATIVE fault ', b'AETHER HASH FAIL', b'FS UNCERTAIN')),
            'runner session fault')
    cursor = 0
    positions = {}
    for marker in runner_markers(mode):
        found = re.search(rb'(?m)^' + re.escape(marker) + rb'\n', text[cursor:])
        require(found is not None, 'missing or out of order runner result ' + str(marker))
        positions[marker] = cursor + found.start()
        cursor += found.end()
    for marker in set(runner_markers(mode)):
        expected = runner_markers(mode).count(marker)
        require(len(re.findall(rb'(?m)^' + re.escape(marker) + rb'\n', text)) == expected,
                'duplicate runner result ' + str(marker))
    check_serial_children(text, results, refusals, statuses, positions, cursor)
    return dict(export='confirmed', clean_halt=True, reclaims=len(results) + 2,
                descendants=len(statuses), last_status=126, output=RUNNER_TEXT.decode())


def check_serial_children(text, results, refusals, statuses, positions, cursor, *, installed_desktop=False):
    owner_pages = 16384 if installed_desktop else 8192
    admits = list(re.finditer(rb'(?m)^NATIVE MEMORY admitted slot=(\d+) generation=(\d+) '
                              rb'used=(\d+) remaining=(\d+)\n', text))
    ends = list(re.finditer(rb'(?m)^NATIVE terminal slot=(\d+) generation=(\d+) kind=(\d+) detail=(\d+)\n', text))
    cleanup = list(re.finditer(rb'(?m)^NATIVE CLEANUP [^\n]+\n', text))
    owner = list(OWNER.finditer(text))
    require(len(ends) == len(statuses) + 2
            and len(admits) == text.count(b'NATIVE MEMORY admitted ')
            and len(ends) == text.count(b'NATIVE terminal ')
            and len(cleanup) == text.count(b'NATIVE CLEANUP') == 7 * len(ends)
            and len(owner) == text.count(b'AETHER DEVELOPMENT OWNER') == 1,
            'runner process or cleanup count differs')
    identities = [m.group(1, 2) for m in ends]
    # These scripts start fresh and use fewer than eight children. Tree.stage
    # takes the lowest unused slot, even for a copy whose exec is refused.
    children = [(str(i).encode(), b'1') for i in range(2, 2 + len(results))]
    roots = [(b'0', b'1'), (b'1', b'1')]
    expected = roots + [child for child, line in zip(children, results) if line not in refusals]
    require(identities == children + roots[::-1]
            and [m.group(1, 2) for m in admits] == expected,
            'runner process identity differs')
    for admit in admits:
        capacity = owner_pages if admit[1] == b'0' else 640
        require(0 < int(admit[3]) <= capacity and int(admit[3]) + int(admit[4]) == capacity,
                'runner admission pages differ')
    for index, (end, status) in enumerate(zip(ends, [*statuses, 0, 0])):
        identity = end.group(1, 2)
        admit = next((m for m in admits if m.group(1, 2) == identity), None)
        steps = cleanup[index * 7:(index + 1) * 7]
        require(end.group(3, 4) == (b'1', str(status).encode())
                and (admit is None or admit.end() <= end.start())
                and end.end() <= steps[0].start(),
                'runner terminal differs')
        slot, generation = identity
        pages = owner_pages if slot == b'0' else 640
        for phase, row in enumerate(steps, 1):
            selected = slot if phase == 1 else b'10'
            require(row.group() == b'NATIVE CLEANUP v=1 slot=%s generation=%s phase=%d '
                    b'selected=%s pages=%d reclaimed=%d\n' %
                    (slot, generation, phase, selected, pages, index + (phase == 7)),
                    'runner cleanup differs')
        if index < len(results):
            earliest = positions[results[index - 1]] if index else admits[1].end()
            require(earliest <= (admit or end).start() and steps[-1].end() <= positions[results[index]],
                    'runner result outside child lifetime order')
        require(steps[-1].end() <= (ends[index + 1].start() if index + 1 < len(ends)
                                   else owner[0].start()), 'runner cleanup out of order')
    # HALT includes the preceding newline. Require the actual final record
    # after export, even when the transport reports a successful stop.
    halt = HALT.search(text, owner[0].end() - 1)
    require(int(owner[0][1]) > 0 and int(owner[0][2]) == len(statuses)
            and cursor <= ends[-2].start()
            and text.count(b'NATIVE init halted') == text.count(b'AETHER NATIVE BLOCK PASS') == 1
            and halt is not None and halt.end() == len(text)
            and text.endswith(b'reclaimed=%d\nAETHER NATIVE BLOCK PASS\n' % len(ends)),
            'runner final result or halt differs')


def check_local(text, mode, transport, children):
    inputs = CC_INPUTS[mode]
    if mode in LOCAL_STAGES[1:5]:
        inputs += example_inputs(mode)
    require(transport.get('terminal') == 'halt' and transport.get('stdout_eof')
            and transport.get('stderr_eof') and transport.get('input_bytes') == sum(map(len, inputs))
            and text.endswith(b'reclaimed=%d\nAETHER NATIVE BLOCK PASS\n' % (children + 2))
            and not any(marker in text for marker in
                        (b'AETHER PANIC:', b'NATIVE fault ', b'AETHER HASH FAIL', b'FS UNCERTAIN')),
            'local session incomplete')
    if mode in LOCAL_STAGES[-4:]:
        results = {'local-cold': [b'RUN 0', b'BC 0', b'USAGE 64'], 'local-withdraw': [],
                   'local-recover': [b'RELINK 0'], 'local-absent': [b'DENIED 126', b'BC 0', b'HOME 0']}[mode]
        if mode == 'local-absent' and b'\nDENIED 127\n' in text:
            results[0] = b'DENIED 127'
        positions = {line: text.index(b'\n' + line + b'\n') + 1 for line in results}
        final = {'local-cold': b'USAGE 64', 'local-withdraw': b'LIST 0',
                 'local-recover': b'REMOVE 0', 'local-absent': b'WORDS 0'}[mode]
        check_serial_children(text, results, {b'DENIED 126', b'DENIED 127'},
                              [int(line.split()[1]) for line in results], positions,
                              text.index(b'\n' + final + b'\n') + len(final) + 2)
    return dict(export='confirmed', clean_halt=True, reclaims=children + 2, descendants=children)


def runner_continuity(previous, report, disk, *, combined=False):
    observed = dict(export='confirmed', clean_halt=True, reclaims=9,
                    descendants=7, last_status=126, output=RUNNER_TEXT.decode())
    transport = previous.get('transport', {})
    if combined:
        observed['mode_cleanup'] = 0
    require(previous.get('mode') == 'runner-seed' and previous.get('observed') == observed,
            'runner cold requires the checked writer export')
    if combined:
        require(transport.get('stdout_eof') and transport.get('stderr_eof'),
                'runner writer capture incomplete')
        return combined_continuity(previous, report, disk)
    require(previous.get('status') == 'passed' and previous.get('iso') == report['iso_sha256']
            and previous.get('disk') == boot.identity(disk), 'runner cold requires the checked writer export')
    require(transport.get('status') == 'complete' and transport.get('host_stop_confirmed')
            and transport.get('group_absent') and transport.get('capture_complete')
            and transport.get('terminal') == 'halt', 'runner writer cleanup unconfirmed')
    return boot.written_native_media_snapshot(disk, previous['after'])


def check_combined_failure(raw, transport):
    """Blank media must fail before terminal or shell admission, with full engine reclaim."""
    observed = boot.observe(raw, transport, 'failure', False)
    text = raw.replace(b'\r\n', b'\n')
    require(not transport.get('hangup_sent') and not any(marker in text for marker in
            (b'AETHER TTY ', b'AETHER DEVELOPMENT OWNER', b'FS UNCERTAIN', b'NATIVE fault ')),
            'unexpected session or fault during blank storage startup')
    admission = re.search(rb'(?m)^NATIVE MEMORY admitted slot=0 generation=1 used=(\d+) remaining=(\d+)$', text)
    require(admission and int(admission[1]) > 0 and int(admission[1]) + int(admission[2]) == 8192,
            'wrong engine admission on blank storage')
    # The combined Owner omits the base-only FS RECLAIMED line. Check the
    # kernel's seven ordered boundaries before accepting the ready failure.
    terminal = text.index(b'NATIVE terminal ')
    panic = text.index(b'AETHER PANIC:')
    cleanup = b''.join(
        b'NATIVE CLEANUP v=1 slot=0 generation=1 phase=%d selected=%d pages=8192 reclaimed=%d\n'
        % (phase, 0 if phase == 1 else 10, phase == 7) for phase in range(1, 8))
    failure = re.search(rb'(?m)^AETHER HASH FAIL v=1 c=-5 p=ready t=\d+ n=0 b=\d+$', text)
    require(text.count(b'NATIVE CLEANUP') == 7 and text.count(b'AETHER HASH FAIL') == 1
            and failure and failure.end() < panic and cleanup in text[terminal:failure.start()],
            'expected complete engine cleanup and storage readiness failure')
    return observed


def identity_lines(image, report, pins):
    """Read the two installed identities from a separately pinned base envelope."""
    iso, envelope, owner, reference = pins
    require(report['iso_sha256'] == iso and report['envelope_sha256'] == envelope
            and all(re.fullmatch('[0-9a-f]{64}', pin) for pin in pins), 'wrong identity image')
    with boot.regular(image / 'envelope.bin').open('rb') as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    require(64 <= len(raw) <= 16 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == envelope,
            'wrong identity envelope')
    magic, engine, nested, size = struct.unpack_from('<8sIII', raw)
    start = 64 + engine
    end = start + nested
    require(magic == b'AENFS014' and nested >= 192 and end + size == len(raw),
            'expected base development envelope')
    tag, shell, copy, helper, code = struct.unpack_from('<8sIIII', raw, start)
    require(tag == b'AENMX012' and shell == copy == helper and 192 + shell * 3 + code == nested,
            'wrong nested identity layout')
    program, data = raw[end - code:end], raw[end:]
    require(hashlib.sha256(program).hexdigest() == owner and hashlib.sha256(data).hexdigest() == reference
            and bytes.fromhex(reference) in program, 'wrong identity inputs')
    rows = development_bundle.development_rows(data, False)
    lines = {}
    offset = 0
    for fields, (label, name) in zip(rows[:2], VERIFY_NAMES.items(), strict=True):
        offset += development_bundle.HEADER.size
        length = sum(fields[1:])
        digest = hashlib.sha256(data[offset:offset + length]).hexdigest()
        lines[label] = name + f' bytes={length} sha256={digest}'.encode()
        offset += length
    return lines


VERIFY_NAMES = {b'VERIFY': b'verified bytecount 0.1', b'WCVERIFY': b'verified wc 0.8.14'}


def package_timing(raw, inputs, stages, times, elapsed, *, identities=None, paired=False):
    """Measure successful base-package commands and the final stop interval."""
    first = IDENTITY_FIRST if identities is not None else FIRST
    cold = COLD
    if paired:
        require(identities is not None, 'paired counts require installed identities')
        first, cold = PAIRED_FIRST, PAIRED_COLD
    require(inputs in (first, INSTALL, cold) and len(inputs) == len(stages) == len(times),
            'incomplete package timing')
    prompts = [m.start() for m in re.finditer(re.escape(PROMPT), raw)]
    require(prompts == [stage['prompt_offset'] for stage in stages], 'ambiguous package prompts')
    previous = 0
    for stamp in (*times, elapsed):
        require(math.isfinite(stamp) and stamp >= previous, 'invalid package timing')
        previous = stamp

    listing = b'bytecount 0.1\nwc 0.8.14' + (b'' if inputs == first else b'\ntoybox-dev 0.8.14')
    expected = {b'LIST': listing, **(identities or VERIFY_NAMES),
                b'SOURCES': b'2', b'LINES': b'2', b'EMPTY': b'0'}
    if identities is not None:
        if inputs == first:
            expected[b'PREVERIFY'] = identities[b'VERIFY']
        text = raw.replace(b'\r', b'')
        outputs = re.findall(rb'(?m)^verified (?:bytecount|wc)\b.*$', text)
        statuses = re.findall(rb'(?m)^(?:PREVERIFY|VERIFY|WCVERIFY)\b.*$', text)
        labels = ([b'PREVERIFY'] if inputs == first else []) + list(VERIFY_NAMES)
        require(outputs == [expected[label] for label in labels]
                and statuses == [label + b' 0' for label in labels], 'unexpected installed identity')
    if inputs == first:
        expected.update({b'IMPORT': b'installed bytecount 0.1', b'WCIMPORT': b'installed wc 0.8.14'})
    seen = set()
    check_pairs = paired and inputs != INSTALL
    if check_pairs:
        for cmd in paired_counts.CASES:
            if cmd in inputs:
                expected[cmd.split(b'"')[-2].split()[0]] = None
    durations = {}
    for index, (command, stage) in enumerate(zip(inputs, stages)):
        start = stage['uart_offset']
        end = prompts[index + 1] if index + 1 < len(prompts) else len(raw)
        require(prompts[index] + len(PROMPT) <= start <= end
                and stage['accepted_bytes'] == stage['input_bytes'] == len(command),
                'incomplete package input')
        marker = re.search(rb'print "([A-Z]+) \$\?"\r$', command)
        if not marker or marker[1] not in expected:
            continue
        label = marker[1]
        output = raw[start:end].replace(b'\r', b'')
        if check_pairs and command in paired_counts.CASES:
            paired_counts.check(output, command, label, raw.count(b'NATIVE terminal ', 0, start), seen)
            durations[label.decode()] = times[index + 1] - times[index]
            continue
        pattern = (rb'(?m)^' + re.escape(expected[label]) +
                   rb'\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*' + label + rb' 0\n')
        require(len(re.findall(pattern, output)) == 1 and label.decode() not in durations,
                f'invalid package interval {label!r}')
        durations[label.decode()] = times[index + 1] - times[index]
    require(len(durations) == len(expected), 'missing package timing')
    durations['exit_to_stop'] = elapsed - times[-1]
    return durations


def bytecount_seconds(raw, inputs, stages, times):
    """Attribute both checked outputs to their own prompt intervals."""
    require(len(times) == len(stages) == len(inputs), 'incomplete prompt timing')
    durations = []
    for index, command in enumerate(inputs):
        if command != RUN:
            continue
        start = stages[index]['uart_offset']
        end = stages[index + 1]['prompt_offset']
        output = raw[start:end].replace(b'\r', b'')
        require(RUN_RESULT.search(output),
                'bytecount result outside its prompt interval')
        durations.append(times[index + 1] - times[index])
    require(len(durations) == 2 and min(durations) >= 0, 'invalid bytecount timing')
    return durations


def check(raw, mode, transport, make_choice=None, *, role='development', identities=None, names=None):
    require(transport['status'] == 'complete' and transport['host_stop_confirmed']
            and transport['group_absent'] and transport['capture_complete'],
            'serial capture or QEMU cleanup incomplete')
    if mode in (*SELECTED_MODES, *PATH_STEPS, STORAGE_CHECK, TOOLS_CHECK, APPLETS_CHECK, TR_CHECK, SET_CHECK, COMPLETE_CHECK):
        return check_rescue_tools(raw, transport, mode, names)
    if mode == DISKLESS_CHECK:
        return check_diskless_rescue(raw, transport)
    if mode in RUNNER_STAGES:
        return check_runner(raw, mode, transport)
    if mode in TRUNCATE_INPUTS:
        return check_truncate(raw, mode)
    if mode in ('terminal', 'hangup', 'pipeline'):
        return check_terminal(raw, mode, transport)
    if mode in RESCUE_CHECKS or mode in FILE_STEPS or mode in PATH_STEPS or mode in SELECTED_MODES:
        return check_rescue(raw, transport, mode)
    if mode == 'engine-restart':
        return check_restart(raw, transport)
    if mode == 'failure' and role == 'development-cc-terminal':
        return check_combined_failure(raw, transport)
    if mode in ('failure', 'engine-loss'):
        return boot.observe(raw, transport, 'engine-loss' if mode == 'engine-loss' else
                            'development-failure' if role == 'development' else 'failure', False)
    receipt = OWNER.findall(raw)
    require(len(receipt) == 1 and HALT.search(raw), 'missing clean Owner exit or halt')
    if mode == 'manual':
        return
    text = raw.replace(b'\r', b'')
    if mode in CC_INPUTS:
        check_cc(text, mode, int(receipt[0][1]))
        if mode in LOCAL_STAGES:
            return check_local(text, mode, transport, int(receipt[0][1]))
        return
    if mode in RECIPE_INPUTS:
        check_recipe(text, mode, int(receipt[0][1]))
        return
    if mode in ('make-install', 'make-cold'):
        require(int(receipt[0][1]) >= 1, 'missing Make collection')
        check_make(text, mode, make_choice)
        return
    first = mode == 'first'
    require(int(receipt[0][1]) >= 5, 'missing child reclamation')
    expected = ([b'EDITED', b'longer CREATE 0', b'abcdef APPEND 0', b'MOVE 0',
                 b'REMOVE 0', b'installed bytecount 0.1', b'IMPORT 0',
                 b'installed wc 0.8.14', b'WCIMPORT 0', b'MANIFEST 0']
                if first else [b'abcdef SAVED 0'])
    for line in (b'FILES a.c z.c', b'BEGIN\na.c\nz.c\nEND 0'):
        require(text.count(b'\n' + line + b'\n') == 1, f'wrong source list {line!r}')
    listing = b'bytecount 0.1\nwc 0.8.14\n' + (b'' if first else b'toybox-dev 0.8.14\n')
    verified = identities or VERIFY_NAMES
    for line in expected + [verified[b'VERIFY'], b'VERIFY 0',
                            verified[b'WCVERIFY'], b'WCVERIFY 0',
                            listing + b'LIST 0']:
        require(b'\n' + line + b'\n' in text, f'missing output {line!r}')
    # Kernel child exit and reclamation records share the UART with Zsh.
    runs = RUN_RESULT.findall(text)
    require(len(runs) == 2, 'bytecount result mismatch')
    for count, label in [(b'2', b'LINES'), (b'0', b'EMPTY'), (b'2', b'SOURCES')]:
        pattern = rb'(?m)^' + count + rb'\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*' + label + rb' 0\n'
        require(len(re.findall(pattern, text)) == 1, 'wc result mismatch ' + str(label))
    if not first:
        for line in (b'verified toybox-dev 0.8.14\nTV 0', b'toybox-dev 0.8.14\nTL 0',
                     b'MISS 1', b'ZERO 0'):
            require(text.count(b'\n' + line + b'\n') == 1, f'missing output {line!r}')
        for output, label in [(b'usr/bin/grep\na b', b'FIELDS'), (b'S["GENERATE_STDIO_H_FALSE"]=""', b'HIT')]:
            pattern = rb'(?m)^' + re.escape(output) + rb'\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*' + label + rb' 0\n'
            require(len(re.findall(pattern, text)) == 1, 'wrong tool result ' + str(label))
        denied = [b'FLAG', b'PATTERN', b'INPUT', b'OPERAND', b'SWAPPED', b'ALIAS']
        if mode == 'install':
            require(text.count(b'\ninstalled toybox-dev 0.8.14\nADD 0\n') == 1, 'missing package publication')
            denied.extend([b'ABSENT', b'DUP'])
        else:
            require(b'\ninstalled ' not in text, 'unexpected cold installation')
        for label in denied:
            require(re.search(rb'\n' + label + rb' [1-9]\d*\n', text), 'missing refusal ' + str(label))
    if first:
        require(b'\nSHOULD_NOT_RUN\n' not in text, 'interrupt failed')
        for label in (b'DENIED', b'LIMIT', b'MISSING', b'WCMISSING', b'REPLACE', b'BADFLAG', b'NOSTDIN', b'NOFILE'):
            require(re.search(rb'\n' + label + rb' [1-9]\d*\n', text), 'missing refusal ' + str(label))


import development_disk as package_disk_format
PACKAGE_BYTES = 333312
CHOICE_PACKAGE_BYTES = 688 * 512
MAKE_CHOICES = ('vanilla', 'lean', 'docs', 'corrected')


def selection(args, mode):
    terminal_profile = getattr(args, 'with_terminal', False)
    disk_profile = getattr(args, 'with_package_disk', False)
    package = getattr(args, 'package_disk', None)
    compiler = getattr(args, 'with_cc', False)
    choices_profile = getattr(args, 'with_make_choices', False)
    choice = getattr(args, 'make_choice', None)
    checkpoint = getattr(args, 'checkpoint', None)
    names = getattr(args, 'names', None)
    if mode == POWER_RECOVER:
        require(checkpoint and len(checkpoint) == 2 and checkpoint[1] == POWER_CUT_RECEIPT
                and not any((args.fixture, terminal_profile, disk_profile, args.with_make, compiler,
                             choices_profile, package, choice, getattr(args, 'zlib_archive', None))),
                'power recovery requires the exact stopped cut checkpoint')
        name_steps(mode, names)
        return MOVE_ROLE
    if mode == POWER_CUT:
        require(not any((args.fixture, checkpoint, terminal_profile, disk_profile, args.with_make, compiler,
                         choices_profile, package, choice, getattr(args, 'zlib_archive', None))),
                'power cut requires a stopped rescue seed only')
        name_steps(POWER_SEED, names)
        return MOVE_ROLE
    if mode == DAMAGE_CHECK:
        require(checkpoint and len(checkpoint) == 2 and re.fullmatch('[a-f0-9]{64}', checkpoint[1])
                and not any((args.fixture, terminal_profile, disk_profile, args.with_make, compiler,
                             choices_profile, package, choice, getattr(args, 'zlib_archive', None))),
                'damage check needs a pinned rescue checkpoint')
        name_steps(INTERRUPT_SEED, names)
        return MOVE_ROLE
    require((names is not None) == (mode in SELECTED_MODES), 'use --names only for named rescue checks')
    if mode in SELECTED_MODES or mode in PATH_STEPS or mode == STORAGE_CHECK:
        inputs = step_inputs(name_steps(mode, names)) if names else PATH_INPUTS.get(mode, STORAGE_INPUTS)
        require(all((mode == INTERRUPT_SEED and line == b'\x03') or (line.endswith(b'\r') and len(line) <= 64) for line in inputs),
                'storage rescue exceeds canonical TTY line')
        require(bool(args.fixture) == (mode in (POWER_SEED, INTERRUPT_SEED, MOVE_SEED, SELECT_SEED, BACKUP_SEED, DIRS_SEED, TRANSFORM_SEED, INSPECT_SEED, NAME_SEED, PATH_SEED, STORAGE_CHECK))
                and not any((terminal_profile, disk_profile, args.with_make, compiler,
                choices_profile, package, choice, checkpoint, getattr(args, 'zlib_archive', None))),
                'storage rescue requires a fresh fixture only for the first boot')
        if mode in SELECTED_MODES:
            return selected_profile(mode)[1]
        return PATH_ROLE if mode in PATH_STEPS else 'development-rescue-storage'
    if mode in FILE_STEPS:
        require(not any((terminal_profile, disk_profile, args.with_make, compiler, choices_profile,
                         package, choice, checkpoint, getattr(args, 'zlib_archive', None)))
                and bool(args.fixture) == (mode == FILE_SEED),
                'rescue files require a fresh fixture only for the seed')
        return 'development-rescue'
    if mode in DISK_FREE_CHECKS:
        require(not any((terminal_profile, disk_profile, args.with_make, compiler, choices_profile,
                         package, choice, checkpoint, args.fixture, getattr(args, 'zlib_archive', None))),
                'diskless rescue requires no fixture, disk or other profile')
        if mode == COMPLETE_CHECK:
            return 'development-rescue-set'
        return 'development-rescue-tools' if mode == APPLETS_CHECK else 'development-' + mode
    if mode in RECOVERY or checkpoint is not None:
        require(mode in RECOVERY and terminal_profile and compiler
                and not any((disk_profile, args.with_make, choices_profile, package, choice,
                             getattr(args, 'zlib_archive', None)))
                and (mode in ('recovery-seed', 'capacity-seed')) == bool(args.fixture)
                and (mode in RECOVERY_COPIES) == (checkpoint is not None),
                'recovery requires the combined image and matching seed or checkpoint')
        return 'development-cc-terminal'
    if mode in TRUNCATE_INPUTS:
        require(not any((terminal_profile, disk_profile, args.with_make, compiler, choices_profile,
                         package, choice, getattr(args, 'zlib_archive', None)))
                and bool(args.fixture) == (mode == 'truncate'),
                'truncate checks require the base development profile and writer fixture only')
        return 'development'
    if terminal_profile and compiler:
        require(not any((disk_profile, args.with_make, choices_profile, package, choice,
                         getattr(args, 'zlib_archive', None)))
                and (mode in (*CC_INPUTS, 'terminal', 'hangup', 'pipeline', 'manual')
                     or (mode == 'failure' and args.fixture is None))
                and mode not in (*ZPIPE_STAGES, *PUFF_STAGES, *WRITER_STAGES),
                'combined terminal checks require the compiler profile without other selections')
        return 'development-cc-terminal'
    if terminal_profile or mode in ('terminal', 'hangup', 'pipeline'):
        require(terminal_profile and not any((disk_profile, args.with_make, compiler, choices_profile, package, choice,
                                              getattr(args, 'zlib_archive', None)))
                and mode in ('terminal', 'hangup', 'pipeline', 'manual')
                and args.fixture is not None, 'terminal checks require a fresh framed terminal image')
        return 'development-terminal'
    if mode in ('engine-loss', 'engine-restart', *RESCUE_CHECKS):
        require(not any((disk_profile, args.with_make, compiler, choices_profile, package, choice,
                         getattr(args, 'zlib_archive', None))) and args.fixture is not None,
                'scripted test requires the base development test image and fresh fixture')
        return 'development-rescue' if mode in RESCUE_CHECKS else 'development-' + mode
    require(sum((disk_profile, args.with_make, compiler, choices_profile)) <= 1,
            'choose one development profile')
    require((getattr(args, 'zlib_archive', None) is not None) == (mode == 'writer-source'),
            'supply --zlib-archive only for writer-source')
    require(choices_profile or choice is None, '--make-choice requires --with-make-choices')
    if choices_profile:
        require(mode in ('first', 'install', 'make-install', 'make-cold'),
                'expected an isolated Make choice check')
        if mode == 'make-install':
            require(package is not None and choice in MAKE_CHOICES,
                    'Make choice import requires its read-only disk and --make-choice')
        else:
            require(package is None and choice is None,
                    'select and attach Make choice media only for import')
        return 'development-choices'
    require(mode not in CC_INPUTS or compiler, 'compiler checks require --with-cc')
    require(not compiler or mode in (*CC_INPUTS, 'manual'), 'expected a compiler check')
    require(mode not in RECIPE_INPUTS or args.with_make, 'recipe checks require --with-make')
    require(disk_profile or package is None, '--package-disk requires --with-package-disk')
    if compiler:
        return 'development-cc'
    if disk_profile:
        require(mode != 'make-install' or package is not None, 'Make import requires its read-only disk')
        require(mode in ('make-install', 'manual') or package is None,
                'attach package media only for Make import or a manual session')
    return 'development-disk' if disk_profile else 'development-make' if args.with_make else 'development'


def label_loss_digest(stream, expected):
    """Predict the digest after losing only the four vdev configurations.

    Read a stopped export from its first byte. This is an independent check
    on a fault fixture, never authorization to attach or repair a disk.
    Geometry follows user/storage/openzfs-volume/pool-label.c.
    """
    original = hashlib.sha256()
    projected = hashlib.sha256()

    def read(size):
        data = stream.read(size)
        require(len(data) == size, 'truncated storage checkpoint')
        original.update(data)
        return data

    def guard():
        data = read(4096)
        require(data == b'\xa5' * 4096, 'storage checkpoint guard differs')
        projected.update(data)

    guard()
    label = 262144
    count = boot.FIXTURE_BYTES // label
    for index in range(count):
        data = read(label)
        if index in (0, 1, count - 2, count - 1):
            require(b'testpool_zstd' in data[16384:131072],
                    'missing original pool configuration')
            data = data[:16384] + bytes(114688) + data[131072:]
        projected.update(data)
    guard()
    require(not stream.read(1) and original.hexdigest() == expected,
            'storage checkpoint differs from the clean export')
    return projected.hexdigest()


def recovery_copy(handles, checkpoint, disk, report, damage, *, rescue=None):
    """Fork a verified stopped seed. Only the exclusively new file is writable."""
    source = Path(checkpoint[0]).absolute()
    pin = checkpoint[1]
    require(source.parent == disk.parent.parent and source != disk.parent
            and source == source.resolve(strict=True) and source.is_dir()
            and source.stat().st_uid == os.getuid() and not source.stat().st_mode & 0o077,
            'expected a private sibling seed session')
    lock = handles.enter_context(boot.regular(source / '.lock').open('rb'))
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    export = boot.checked(source / ('boot-1/result.json' if rescue is not None else 'export.json'), pin)
    previous = boot.read_json(export)
    original = source / disk.name
    require(list(source.glob('boot-*')) == [source / 'boot-1'],
            'expected a single checked recovery seed')
    if rescue is not None:
        require(damage and report.get('role') == MOVE_ROLE and report.get('iso_sha256') == MOVE_ISO
                and previous.get('mode') == INTERRUPT_SEED,
                'expected the reviewed interrupted rescue seed')
        file_continuity(source, INTERRUPT_ROLLBACK, original, rescue[0], rescue[1])
    else:
        require(previous.get('mode') == 'recovery-seed'
                and previous.get('observed', {}).get('reader_status') == 0
                and previous.get('observed', {}).get('make') == 'absent'
                and type(previous.get('guest_utc')) is int
                and type(previous.get('after')) is str,
                'expected a single checked recovery seed')
        combined_continuity(previous, report, original)
    expected = previous['after']
    with original.open('rb') as src, disk.open('xb') as dest:
        if damage:
            expected = label_loss_digest(src, expected)
            src.seek(0)
        shutil.copyfileobj(src, dest, 1024 * 1024)
        if damage:
            for offset in (0, 262144, boot.FIXTURE_BYTES - 524288, boot.FIXTURE_BYTES - 262144):
                dest.seek(4096 + offset + 16384)
                dest.write(bytes(114688))
        dest.flush()
        os.fsync(dest.fileno())
        created = os.fstat(dest.fileno())
    require(boot.identity(disk) == [created.st_dev, created.st_ino] != previous['disk']
            and boot.identity(original) == previous['disk']
            and boot.digest(original) == previous['after'] and boot.digest(export) == pin,
            'recovery seed or new disk changed')
    return previous, boot.written_native_media_snapshot(disk, expected)


def power_cut_identity(original, held, cut):
    """Bind the locked original across the one reviewed #527 host remount."""
    current = boot.identity(original)
    info = os.fstat(held.fileno())
    require(current == [info.st_dev, info.st_ino] and info.st_nlink == 1
            and info.st_uid == os.getuid(), 'power-cut file changed during locking')
    if cut.get('disk') != current:
        # The pinned receipt names the pre-reboot device. Do not generalize
        # this transition or apply it to a live disk or the recovery copy.
        old = cut.get('disk')
        require(isinstance(old, list) and len(old) == 2 and type(old[0]) is int
                and old[1] == current[1] and info.st_mtime_ns == info.st_ctime_ns,
                'unreviewed power-cut file identity transition')
        transition = f'{old[0]}:{current[0]}:{current[1]}:{info.st_mtime_ns}'.encode('ascii')
        require(hashlib.sha256(transition).hexdigest() == POWER_REMOUNT
                and f'if=none,id=work,format=raw,cache=writeback,file={original}' in cut['command'],
                'unreviewed power-cut file identity transition')
    return current


def power_cut_checkpoint(handles, checkpoint, destination, qemu_digest, names):
    """Hold and replay the sole reviewed interrupted source without booting it."""
    source = Path(checkpoint[0]).absolute()
    require(checkpoint[1] == POWER_CUT_RECEIPT and source.parent == destination.parent.parent
            and source != destination.parent and source == source.resolve(strict=True)
            and source.is_dir() and source.stat().st_uid == os.getuid()
            and source.stat().st_mode & 0o077 == 0, 'expected a private sibling power-cut checkpoint')
    lock = handles.enter_context(boot.regular(source / '.lock').open('rb'))
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    require(sorted(p.name for p in source.glob('boot-*')) == ['boot-1', 'boot-2']
            and not (source / 'export.json').exists(), 'power-cut source has another attempt or export')
    receipt = boot.checked(source / 'boot-2/result.json', checkpoint[1])
    cut = boot.read_json(receipt)
    seed_path = boot.checked(source / 'boot-1/result.json', cut['seed'])
    seed = boot.read_json(seed_path)
    original = boot.regular(source / destination.name)
    held = handles.enter_context(original.open('rb'))
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    identity = power_cut_identity(original, held, cut)
    require(cut.get('mode') == POWER_CUT and cut.get('status') == 'interrupted'
            and seed.get('mode') == POWER_SEED and seed.get('status') == 'passed'
            and cut.get('role') == seed.get('role') == MOVE_ROLE
            and cut.get('iso') == seed.get('iso') == MOVE_ISO
            and cut.get('qemu') == seed.get('qemu') == qemu_digest
            and cut.get('names') == seed.get('names') == names == list(POWER_NAMES)
            and cut.get('disk') == seed.get('disk')
            and cut.get('before') == seed.get('after') and cut.get('after') == POWER_CUT_DISK,
            'power-cut source identity or history differs')
    require(check(boot.regular(source / 'boot-1/uart.bin').read_bytes(), POWER_SEED,
                  seed['transport'], names=names) == seed.get('observed'), 'power seed replay differs')
    require(serial.check_power_cut(boot.regular(source / 'boot-2/uart.bin').read_bytes(),
                                  cut['transport']) == cut.get('observed'), 'power cut replay differs')
    boot.written_native_media_snapshot(original, POWER_CUT_DISK)
    origin = dict(source=str(source), receipt_sha256=checkpoint[1], disk=identity,
                  recorded_disk=cut['disk'], sha256=POWER_CUT_DISK)
    return cut, origin


def verify_power_origin(origin):
    source = Path(origin['source'])
    require(boot.identity(source / 'native-namespace.raw') == origin['disk']
            and boot.digest(source / 'native-namespace.raw') == origin['sha256'] == POWER_CUT_DISK
            and boot.digest(source / 'boot-2/result.json') == origin['receipt_sha256'] == POWER_CUT_RECEIPT,
            'preserved power-cut original changed')


def power_recovery_copy(handles, checkpoint, disk, qemu_digest, names):
    previous, origin = power_cut_checkpoint(handles, checkpoint, disk, qemu_digest, names)
    original = Path(origin['source']) / disk.name
    with original.open('rb') as src, disk.open('xb') as dest:
        shutil.copyfileobj(src, dest, 1024 * 1024)
        dest.flush()
        os.fsync(dest.fileno())
        created = os.fstat(dest.fileno())
    require(boot.identity(disk) == [created.st_dev, created.st_ino] != origin['disk'],
            'power recovery requires an exclusive new copy')
    verify_power_origin(origin)
    return previous, boot.written_native_media_snapshot(disk, POWER_CUT_DISK), origin


def power_verify_continuity(handles, session, disk, qemu_digest, names):
    require(sorted(p.name for p in session.glob('boot-*')) == ['boot-1'],
            'power verification requires exactly one completed recovery')
    previous = boot.read_json(session / 'boot-1/result.json')
    origin = previous.get('power_checkpoint', {})
    _, held_origin = power_cut_checkpoint(handles, (origin.get('source', ''), origin.get('receipt_sha256')),
                                         disk, qemu_digest, names)
    require(origin == held_origin and previous.get('mode') == POWER_RECOVER
            and previous.get('status') == 'passed' and previous.get('role') == MOVE_ROLE
            and previous.get('iso') == POWER_RECOVERY_ISO and previous.get('qemu') == qemu_digest
            and previous.get('names') == names and previous.get('disk') == boot.identity(disk)
            and previous['disk'] != origin['disk'] and previous.get('before') == POWER_CUT_DISK
            and isinstance(previous.get('after'), str)
            and re.fullmatch('[a-f0-9]{64}', previous['after'])
            and previous['after'] != POWER_CUT_DISK,
            'missing or mismatched completed power recovery')
    raw = boot.regular(session / 'boot-1/uart.bin').read_bytes()
    require(check(raw, POWER_RECOVER, previous['transport'], names=names) == previous.get('observed'),
            'power recovery replay differs')
    return boot.written_native_media_snapshot(disk, previous['after']), origin


def run_power_cut(stage, disk, result):
    """Record stopped crash bytes separately. Never issue an export."""
    result.update(status='failed', role=MOVE_ROLE)
    try:
        raw, transport = serial.capture(result['command'], file_limit=boot.FIXTURE_BYTES + 8192,
                                        inputs=serial.POWER_INPUTS, ready_marker=RESCUE_PROMPT,
                                        power_cut=True)
        (stage / 'uart.bin').write_bytes(raw)
        result['transport'] = transport
        require(transport.get('status') == 'complete', 'power cut not confirmed')
        result['observed'] = serial.check_power_cut(raw, transport)
        require(boot.identity(disk) == result['disk'], 'power-cut disk replaced')
        result['after'] = boot.written_native_media_snapshot(disk)['sha256']
        require(result['after'] != result['before'], 'power-cut disk unchanged')
        result['status'] = 'interrupted'
        return result
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        result['error'] = str(error)
        raise
    finally:
        boot.write_json(stage / 'result.json', result)


def run_rescue_damage(handles, args, session, report, iso, code, template, qemu):
    """Refuse startup on one new label-loss copy; never publish an export."""
    disk = session / 'native-namespace.raw'
    previous, before = recovery_copy(handles, args.checkpoint, disk, report, True,
                                     rescue=(boot.digest(qemu), args.names))
    identity = boot.identity(disk)
    stage = session / 'boot-1'
    stage.mkdir(mode=0o700)
    variables = stage / 'vars.fd'
    shutil.copyfile(template, variables)
    argv = boot.command(qemu, iso, code, variables, disk)
    result = dict(mode=DAMAGE_CHECK, role=MOVE_ROLE, iso=report['iso_sha256'],
                  disk=identity, before=before['sha256'], qemu=boot.digest(qemu), command=argv,
                  names=args.names, checkpoint=dict(result_sha256=args.checkpoint[1],
                      disk=previous['disk'], sha256=previous['after']))
    boot.write_json(stage / 'attempt.json', result)
    result.update(status='failed', observed=dict(engine_reclaimed=None, shell_admitted=None,
                  export='unverified', clean_halt=False))
    try:
        raw, transport = capture(argv, file_limit=boot.FIXTURE_BYTES + 8192,
                                 failure=True, ready_marker=RESCUE_PROMPT, inputs=())
        (stage / 'uart.bin').write_bytes(raw)
        result['transport'] = transport
        require(transport.get('capture_complete') and not transport.get('hangup_sent')
                and transport.get('input_bytes') == 0 and not transport.get('input_stages'),
                'damage check sent input or capture is incomplete')
        observed = boot.observe(raw, transport, 'development-failure', False)
        check_combined_failure(raw, transport)
        require(raw.index(b'AETHER HASH FAIL') < raw.index(b'FS RECLAIMED'),
                'engine cleanup confirmation preceded the readiness failure')
        require(not any(marker in raw for marker in
                    (RESCUE_PROMPT, b'AETHER DEVELOPMENT OWNER', b'FS UNCERTAIN', b'NATIVE fault ')),
                'unexpected shell or fault during damaged storage startup')
        require(boot.identity(disk) == identity, 'damaged copy replaced')
        result['after'] = boot.digest(disk)
        result['disk_changed'] = result['after'] != result['before']
        require(not result['disk_changed'], 'damaged storage startup changed media')
        seed = Path(args.checkpoint[0]).absolute()
        original = seed / disk.name
        require(boot.identity(original) == previous['disk'] and boot.digest(original) == previous['after']
                and boot.digest(boot.regular(seed / 'boot-1/result.json')) == args.checkpoint[1],
                'rescue checkpoint changed during damaged storage check')
        result.update(status='passed', observed=observed)
        return result
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        result['error'] = str(error)
        raise
    finally:
        boot.write_json(stage / 'result.json', result)
        stopped = result.get('transport', {})
        if stopped.get('host_stop_confirmed') and stopped.get('group_absent'):
            variables.unlink()


def combined_continuity(previous, report, disk):
    """Only a clean stopped combined session can publish reusable media."""
    stages = list(disk.parent.glob('boot-*'))
    require(stages and all(re.fullmatch(r'boot-[1-9][0-9]*', p.name) for p in stages),
            'combined session attempt history missing or invalid')
    latest = max(stages, key=lambda p: int(p.name[5:]))
    require(boot.read_json(latest / 'result.json') == previous,
            'combined export is older than the last attempt')
    transport = previous.get('transport', {})
    require(previous.get('role') == 'development-cc-terminal'
            and previous.get('iso') == report['iso_sha256']
            and previous.get('disk') == boot.identity(disk)
            and previous.get('status') == 'passed'
            and previous.get('observed', {}).get('export') == 'confirmed'
            and previous.get('observed', {}).get('clean_halt') is True
            and transport.get('status') == 'complete'
            and transport.get('host_stop_confirmed') and transport.get('group_absent')
            and transport.get('capture_complete') and transport.get('terminal') == 'halt'
            and not transport.get('hangup_sent'), 'combined session cleanup or export unconfirmed')
    return boot.written_native_media_snapshot(disk, previous['after'])


def check_combined(raw, mode, transport, inputs=()):
    """Check full settlement before publishing a combined image's export."""
    if mode in RECOVERY:
        observed = recovery_workload.check(raw, mode, transport, inputs, check_serial_children)
    else:
        observed = check(raw, mode, transport)
    require(not transport.get('hangup_sent'), 'hangup session cannot publish reusable media')
    require(raw.count(b'AETHER TTY SESSION v=1\n') == 1
            and b'AETHER PANIC:' not in raw and transport.get('terminal') == 'halt',
            'combined terminal session did not halt cleanly')
    receipt = list(OWNER.finditer(raw))
    admitted = list(re.finditer(rb'NATIVE MEMORY admitted slot=(\d+) generation=(\d+) [^\n]+\n', raw))
    endings = list(re.finditer(rb'NATIVE terminal slot=(\d+) generation=(\d+) kind=\d+ detail=\d+\n', raw))
    cleanups = list(re.finditer(rb'NATIVE CLEANUP v=1 slot=(\d+) generation=(\d+) phase=7 [^\n]+\n', raw))
    identities = lambda rows: [m.group(1, 2) for m in rows]
    require(len(receipt) == 1 and len(admitted) == len(set(identities(admitted)))
            and len(endings) == len(set(identities(endings)))
            and len(cleanups) == len(set(identities(cleanups)))
            and set(identities(admitted)) <= set(identities(endings)) == set(identities(cleanups))
            and {(b'0', b'1'), (b'1', b'1')} <= set(identities(admitted))
            and len(cleanups) == int(receipt[0].group(2)) + 2,
            'combined process settlement mismatch')
    require(re.search(rb'NATIVE terminal slot=1 generation=1 kind=1 detail=0\n', raw)
            and re.search(rb'NATIVE terminal slot=0 generation=1 kind=1 detail=0\n', raw),
            'combined shell or filesystem did not exit successfully')
    for ending in endings:
        identity = ending.group(1, 2)
        admission = next((m for m in admitted if m.group(1, 2) == identity), None)
        reclaim = next(m for m in cleanups if m.group(1, 2) == identity)
        require((admission is None or admission.end() <= ending.start())
                and ending.end() <= reclaim.start() < receipt[0].start(),
                'combined cleanup out of order')
    require(re.search(rb'reclaimed=' + str(len(cleanups)).encode()
                      + rb'\nAETHER NATIVE BLOCK PASS\n\Z', raw),
            'combined final reclaim count differs')
    return dict(observed or {}, mode_cleanup=0, export='confirmed', clean_halt=True,
                reclaims=len(cleanups))


def choice_pins(image, report):
    pins = report.get('make_choices')
    require(isinstance(pins, dict) and set(pins) == set(MAKE_CHOICES),
            'expected exactly four Make choice pins')
    require(all(isinstance(pin, str) and re.fullmatch('[0-9a-f]{64}', pin)
                and pin != '0' * 64 for pin in pins.values())
            and len(set(pins.values())) == len(MAKE_CHOICES),
            'expected distinct nonzero Make choice pins')
    envelope = boot.checked(image / 'envelope.bin', report['envelope_sha256'])
    with envelope.open('rb') as stream:
        require(stream.read(8) == b'AENFS019', 'expected an AENFS019 Make choice image')
    return pins


def choice_continuity(pins, mode, previous, selected):
    if mode == 'first':
        require(previous is None and selected is None, 'unexpected initial Make choice')
        return None
    require(previous is not None and previous.get('role') == 'development-choices',
            'Make choice session role mismatch')
    if mode == 'make-cold':
        choice = previous.get('make_choice')
        medium = previous.get('package_disk')
        require(choice in MAKE_CHOICES and isinstance(medium, dict)
                and medium.get('sha256') == pins[choice], 'Make choice export mismatch')
        require(selected is None, 'cold Make choice must come from the clean export')
        return choice
    require(previous.get('make_choice') is None, 'Make choice was already selected')
    require(selected in MAKE_CHOICES if mode == 'make-install' else selected is None,
            'invalid Make choice selection')
    return selected


def check_embedded_make(image, report):
    # Older four-row images used the tag now reserved for installed boots.
    envelope = boot.checked(image / 'envelope.bin', report['envelope_sha256'])
    with envelope.open('rb') as stream:
        require(stream.read(8) == b'AENFS017', 'rebuild the embedded Make image for AENFS017')


def package_identity(path, pool, iso, *, choice_pin=None):
    """Check a stopped, owner-held file without accepting identity from its contents."""
    path = boot.regular(path)
    before = path.stat()
    size = CHOICE_PACKAGE_BYTES if choice_pin is not None else PACKAGE_BYTES
    require(choice_pin is None or isinstance(choice_pin, str)
            and re.fullmatch('[0-9a-f]{64}', choice_pin) and choice_pin != '0' * 64,
            'invalid Make choice pin')
    require(before.st_uid == os.getuid() and before.st_nlink == 1
            and before.st_mode & 0o222 == 0 and before.st_size == size,
            'package file must be owned, singly linked, read-only and exactly '
            + ('688 sectors' if choice_pin is not None else '651 sectors'))
    for other in (pool, iso):
        require(path != other.resolve(), 'package file aliases another role')
        if other.exists():
            require(boot.identity(path) != boot.identity(other), 'package backing aliases another role')
    with path.open('rb') as stream:
        raw = stream.read(size + 1)
    if choice_pin is None:
        package_disk_format.validate(raw)
    else:
        require(len(raw) == size and hashlib.sha256(raw).hexdigest() == choice_pin,
                'Make choice media does not match its image pin')
    after = path.stat()
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns', 'st_mode', 'st_nlink')
    require(all(getattr(before, name) == getattr(after, name) for name in fields),
            'package file changed during verification')
    return dict(identity=[before.st_dev, before.st_ino], bytes=before.st_size, sha256=choice_pin or package_disk_format.DISK_SHA256,
                mode=before.st_mode & 0o777, stamp=[getattr(before, name) for name in fields])


def hold_package(handles, package, pool, iso, *, choice_pin=None):
    # Keep the inode open. QEMU owns the image lock during use. A separate
    # flock on this descriptor conflicts with its consistent-read lock.
    handle = handles.enter_context(boot.regular(package).open('rb'))
    before = package_identity(package, pool, iso, choice_pin=choice_pin)
    opened = os.fstat(handle.fileno())
    require([opened.st_dev, opened.st_ino] == before['identity'],
            'package changed while opening')
    return before


def command(qemu, image, code, variables, pool, package=None):
    """Give the new profile explicit PCI roles while preserving the original command."""
    argv = boot.command(qemu, image, code, variables, pool)
    old = 'virtio-blk-pci,drive=work,disable-modern=on'
    require(argv.count(old) == 1, 'unexpected base disk command')
    argv[argv.index(old)] = old + ',addr=0x5'
    if package is not None:
        package = boot.regular(package)
        argv.extend(('-drive', f'if=none,id=packages,format=raw,readonly=on,file={package}',
                     '-device', 'virtio-blk-pci,drive=packages,disable-modern=on,addr=0x6'))
    return argv


def record_negative(stage, raw, transport, mode, result, disk, identity, *, role='development'):
    """Retain failure evidence without publishing a reusable export."""
    result.update(status='failed', observed=dict(engine_reclaimed=None,
                  export='unverified', clean_halt=False, shell_admitted=None))
    try:
        require(transport.get('host_stop_confirmed') and transport.get('group_absent'),
                'cannot inspect media before confirmed host stop')
        require(boot.identity(disk) == identity, 'disk replaced')
        result['after'] = boot.digest(disk)
        result['disk_changed'] = result['after'] != result['before']
        result['observed'] = check(raw, mode, transport, role=role)
        if mode == 'failure':
            require(not result['disk_changed'], 'failed import changed media')
        result['status'] = 'passed'
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        result['error'] = str(error)
        raise
    finally:
        boot.write_json(stage / 'result.json', result)


def record_terminal(stage, raw, mode, result, disk, identity):
    """Publish exactly one terminal result, including a failed verification."""
    transport = result['transport']
    result['status'] = 'failed'
    try:
        if mode in POWER_RECOVERY_MODES:
            verify_power_origin(result['power_checkpoint'])
        if mode == 'manual' and transport.get('hangup_sent'):
            require(transport['status'] == 'complete' and transport['host_stop_confirmed']
                    and transport['group_absent'] and transport['capture_complete'], 'serial capture incomplete')
            result['observed'] = check_terminal(raw, 'hangup', transport, scripted=False)
        else:
            result['observed'] = check(raw, mode, transport, names=result.get('names'))
        require(boot.identity(disk) == identity, 'disk replaced')
        result['after'] = boot.written_native_media_snapshot(disk)['sha256']
        if mode in (POWER_SEED, POWER_RECOVER, STORAGE_CHECK, PATH_SEED, PATH_RESTORE, NAME_SEED, NAME_RESTORE, INSPECT_SEED, TRANSFORM_SEED, TRANSFORM_RESTORE, BACKUP_SEED, BACKUP_RESTORE, *INTERRUPT_MODES, *MOVE_MODES, *SELECT_MODES, *DIRS_MODES):
            require(result['after'] != result['before'], 'rescue disk unchanged')
        result['status'] = 'passed'
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        result['error'] = str(error)
        raise
    finally:
        boot.write_json(stage / 'result.json', result)


def record_restart(stage, raw, transport, result, disk, identity):
    """Record the completed test without authorizing ordinary cold continuation."""
    result['status'] = 'failed'
    try:
        result['observed'] = check(raw, 'engine-restart', transport)
        require(boot.identity(disk) == identity, 'disk replaced')
        result['after'] = boot.written_native_media_snapshot(disk)['sha256']
        result['status'] = 'passed'
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        result['error'] = str(error)
        raise
    finally:
        boot.write_json(stage / 'result.json', result)


def verified_selection(args, mode):
    """Validate the selected image before creating a session or opening media."""
    import serial_boot
    image = args.image.resolve(strict=True)
    report = boot.read_json(image / 'image.json')
    configured = serial_boot.verify_image(image, report)
    require(mode not in TRUNCATE_INPUTS or configured is None,
            'truncate checks require an unconfigured base development image')
    role = selection(args, mode)
    if mode == POWER_RECOVER:
        require(report.get('power_recovery') is True, 'power recovery image marker missing')
    else:
        require(not report.get('power_recovery') and report.get('iso_sha256') != POWER_RECOVERY_ISO,
                'power recovery image is restricted to the single recovery mode')
    if mode in (DAMAGE_CHECK, POWER_CUT):
        require(configured is None and role == report.get('role') == MOVE_ROLE
                and report.get('iso_sha256') == MOVE_ISO, 'expected the reviewed rescue-move ISO')
    if mode in SELECTED_MODES:
        require(configured is None and report.get('iso_sha256') == selected_profile(mode)[2],
                'expected the reviewed named rescue ISO')
    if mode in PATH_STEPS:
        require(configured is None and report.get('iso_sha256') == PATH_ISO,
                'expected the reviewed pathname rescue ISO')
    if mode == STORAGE_CHECK:
        require(configured is None and report.get('iso_sha256') == STORAGE_ISO,
                'expected the reviewed storage command ISO')
    if mode in FILE_STEPS:
        require(configured is None and report.get('iso_sha256') == FILE_ISO,
                'expected the reviewed storage rescue ISO')
    if mode in (SET_CHECK, COMPLETE_CHECK):
        require(configured is None and report.get('iso_sha256') == (COMPLETE_ISO if mode == COMPLETE_CHECK else SET_ISO),
                'expected the reviewed rescue set ISO')
    if mode in RECOVERY:
        require(configured is None and report['iso_sha256'] == RECOVERY_ISO,
                'expected the frozen combined recovery image')
    if configured is not None:
        require(mode != 'failure' or args.fixture is None,
                'configured startup refusal requires blank media')
        require(type(configured) is int and configured in (0, 2), 'invalid configured retry policy')
        if configured == 2:
            require(report['role'] == 'development-engine-restart' and mode in ('engine-restart', 'failure')
                    and not any((getattr(args, name, None) for name in
                        ('with_make', 'with_cc', 'with_package_disk', 'with_make_choices',
                         'package_disk', 'make_choice', 'zlib_archive'))),
                    'configured restart image requires its scripted check or blank-storage refusal')
            role = 'development-engine-restart'
        else:
            require(role == report['role'] == 'development', 'configured base image requires the base profile')
    require(report['role'] == role and report['status'] == 'prepared',
            'expected a prepared development image')
    return image, report, configured, role


def configured_summary(mode, result):
    if mode == 'manual':
        return
    if mode in ('failure', 'recovery-damage'):
        print('Filesystem startup failed. Zsh withheld. Cleanup confirmed. Export unknown.',
              file=sys.stderr)
    elif mode == 'engine-restart':
        print(f"Filesystem used {result['observed']['retries_used']} retries. Shutdown confirmed.", file=sys.stderr)
    else:
        print('Serial session completed. Shutdown confirmed.', file=sys.stderr)


def run(args):
    mode = args.check or 'manual'
    image, report, configured, role = verified_selection(args, mode)
    try:
        result = run_selected(args, image, report, configured, role)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
        if configured is not None or mode == DAMAGE_CHECK or role in ('development-terminal', 'development-cc-terminal'):
            print('[WARN] Session incomplete. Cleanup and export are unconfirmed. Preserve the session.',
                  file=sys.stderr)
        raise
    if mode == DAMAGE_CHECK:
        print('Damaged storage startup refused. Engine cleanup confirmed. Copy unchanged. No export.', file=sys.stderr)
    elif configured is not None or (role == 'development-cc-terminal' and mode in ('failure', 'recovery-damage')):
        configured_summary(mode, result)
    elif mode == 'recovery-cut':
        print('Import interrupted. Cleanup confirmed. Keep this copy isolated.', file=sys.stderr)
    elif role in ('development-terminal', 'development-cc-terminal'):
        print('Terminal session ended. Cleanup and export confirmed.', file=sys.stderr)


def run_diskless_rescue(session, report, iso, code, template, qemu, mode=DISKLESS_CHECK):
    """Use the reviewed transport without creating or inspecting storage media."""
    stage = session / 'boot-1'
    stage.mkdir(mode=0o700)
    variables = stage / 'vars.fd'
    shutil.copyfile(template, variables)
    argv = boot.command(qemu, iso, code, variables, None)
    inputs = DISK_FREE_INPUTS[mode]
    result = dict(mode=mode, role=report['role'],
                  iso=report['iso_sha256'], qemu=boot.digest(qemu), command=argv)
    boot.write_json(stage / 'attempt.json', result)
    result['status'] = 'failed'
    try:
        raw, transport = capture(argv, file_limit=boot.FIXTURE_BYTES + 8192,
                                 ready_marker=RESCUE_PROMPT, inputs=inputs)
        (stage / 'uart.bin').write_bytes(raw)
        result['transport'] = transport
        result['observed'] = check(raw, mode, transport)
        result['status'] = 'passed'
        return result
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        result['error'] = str(error)
        raise
    finally:
        boot.write_json(stage / 'result.json', result)
        stopped = result.get('transport', {})
        if stopped.get('host_stop_confirmed') and stopped.get('group_absent'):
            variables.unlink()


def run_selected(args, image, report, configured, role):
    session = args.session.absolute()
    mode = args.check or 'manual'
    inputs = {**PATH_INPUTS, **FILE_INPUTS, **CC_INPUTS, **RECIPE_INPUTS, **TRUNCATE_INPUTS, 'first': FIRST, 'install': INSTALL, 'cold': COLD,
              'make-install': MAKE_INSTALL, 'make-cold': MAKE_COLD,
              STORAGE_CHECK: STORAGE_INPUTS, 'rescue': RESCUE_INPUTS, 'rescue-lifecycle': RESCUE_LIFECYCLE,
              'engine-restart': (RESTART_INPUT,), 'terminal': TERMINAL_INPUTS, 'hangup': (TTY_HANGUP,), 'pipeline': PIPELINE_INPUTS}.get(mode, ())
    pins = getattr(args, 'installed_identity', None)
    paired = getattr(args, 'paired_counts', False)
    require(not paired or pins is not None, 'paired counts require installed identities')
    identities = None
    if pins is not None:
        require(role == 'development' and configured is None and mode in ('first', 'install', 'cold'),
                'installed identities require unconfigured base package checks')
        identities = identity_lines(image, report, pins)
        if mode == 'first':
            inputs = PAIRED_FIRST if paired else IDENTITY_FIRST
        elif paired and mode == 'cold':
            inputs = PAIRED_COLD
        if paired:
            require(sum(map(len, inputs)) < 1900, 'paired script exceeds serial input bound')
    if mode in RECOVERY and mode != 'recovery-damage':
        inputs = recovery_workload.inputs(mode, quoted_source, READ_CLOCK)
        require(sum(map(len, inputs)) < 1900, 'recovery script exceeds input limit')
    if mode in SELECTED_MODES:
        inputs = step_inputs(name_steps(mode, args.names))
    if mode == 'link-package':
        inputs = inputs[:1] + package_inputs() + inputs[1:]
    if (mode in XXD_PARTS or mode in COMM_PARTS or mode in STATS_PARTS
            or mode in LIBRARY_STAGES[1:4] or mode in LOCAL_STAGES[1:5]
            or mode in PROJECT_STAGES[1:3] or mode in ('puff-prepare', 'writer-source', 'zpipe-seed')):
        if mode == 'zpipe-seed':
            transfer = copy_inputs()
        elif mode == 'puff-prepare':
            transfer = puff_inputs()
        elif mode == 'writer-source':
            transfer = writer_inputs(args.zlib_archive)
        else:
            transfer = example_inputs(mode)
        inputs = inputs[:1] + transfer + inputs[1:]
        require(sum(map(len, inputs)) < 1900, 'source transfer exceeds the reviewed serial input bound')
    if mode in DISK_FREE_CHECKS or mode in (DAMAGE_CHECK, POWER_RECOVER):
        require(session.parent == session.parent.resolve(strict=True), 'use a private session parent')
    if args.fixture or mode == 'failure' or mode in RECOVERY_COPIES or mode in DISK_FREE_CHECKS or mode in (DAMAGE_CHECK, POWER_RECOVER):
        session.mkdir(mode=0o700)
    require(session == session.resolve(strict=True), 'use a private session directory')
    require(session.is_dir() and session.stat().st_uid == os.getuid()
            and session.stat().st_mode & 0o077 == 0, 'session must be private and owned')
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
    with os.fdopen(os.open(session / '.lock', flags, 0o600), 'w') as lock, ExitStack() as handles:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        make_pins = choice_pins(image, report) if role == 'development-choices' else None
        choice = getattr(args, 'make_choice', None)
        choice_pin = make_pins[choice] if make_pins is not None and choice is not None else None
        if role == 'development-make':
            check_embedded_make(image, report)
        if role in ('development-cc', 'development-cc-terminal'):
            envelope = boot.checked(image / 'envelope.bin', report['envelope_sha256'])
            with envelope.open('rb') as stream:
                require(stream.read(8) == b'AENFS018', 'expected a compiler image')
                if mode in ZPIPE_STAGES:
                    stream.seek(-development_bundle.ZPIPE_BYTES, os.SEEK_END)
                    development_bundle.validate_zpipe_sources(stream.read())
                elif mode in PUFF_STAGES:
                    stream.seek(-development_bundle.PUFF_BYTES, os.SEEK_END)
                    development_bundle.validate_puff_sources(stream.read())
        iso = boot.checked(image / 'image/aether.iso', report['iso_sha256'])
        fw = ROOT / '.deps/firmware'
        firmware = boot.read_json(ROOT / 'boot/dependencies.json')['firmware']
        code = boot.checked(fw / 'code.fd', firmware['code']['unpacked_sha256'])
        template = boot.checked(fw / 'vars.fd', firmware['vars']['unpacked_sha256'])
        qemu = boot.regular(args.qemu.resolve(strict=True))
        version = subprocess.check_output([qemu, '--version'], timeout=5)
        require(version.split()[3] == boot.read_json(ROOT / 'boot/dependencies.json')['qemu'].encode(),
                'unexpected QEMU version')
        if mode in DISK_FREE_CHECKS:
            return run_diskless_rescue(session, report, iso, code, template, qemu, mode)
        if mode == DAMAGE_CHECK:
            return run_rescue_damage(handles, args, session, report, iso, code, template, qemu)
        disk = session / 'native-namespace.raw'
        state = session / 'export.json'
        package = getattr(args, 'package_disk', None)
        package_before = None
        if package is not None:
            package = boot.regular(package)
            package_before = hold_package(handles, package, disk, iso, choice_pin=choice_pin)
        power_origin = None
        if mode == POWER_RECOVER:
            previous, before, power_origin = power_recovery_copy(handles, args.checkpoint, disk, boot.digest(qemu), args.names)
        elif mode == POWER_VERIFY:
            before, power_origin = power_verify_continuity(handles, session, disk, boot.digest(qemu), args.names)
        elif args.fixture:
            before = boot.prepare_native_fixture(session, archive=boot.regular(args.fixture))
        elif mode in FILE_STEPS or mode in PATH_STEPS or mode in SELECTED_MODES or mode == POWER_CUT:
            before = file_continuity(session, mode, disk, boot.digest(qemu), getattr(args, 'names', None))
        elif mode in RECOVERY_COPIES:
            previous, before = recovery_copy(handles, args.checkpoint, disk, report,
                                             mode == 'recovery-damage')
        elif mode == 'failure':
            boot.failure_disk(disk)
            before = {'sha256': boot.digest(disk)}
        else:
            previous = boot.read_json(state)
            require(previous.get('paired_counts', False) is paired, 'paired counts selection changed')
            require(previous.get('installed_identity') == pins, 'installed identity selection changed')
            if mode in CAPACITY[1:]:
                require(previous.get('mode') == CAPACITY[CAPACITY.index(mode) - 1]
                        and previous.get('observed', {}).get('reader_status') == 0
                        and type(previous.get('after')) is str
                        and type(previous.get('guest_utc')) is int,
                        'capacity check requires its previous verified stage')
            if mode == 'recovery-cold':
                require(previous.get('mode') == 'recovery-install'
                        and previous.get('observed', {}).get('make') == 'installed'
                        and previous.get('observed', {}).get('reader_status') == 0
                        and type(previous.get('after')) is str
                        and type(previous.get('guest_utc')) is int,
                        'cold recovery requires the checked installation')
            require(previous['iso'] == report['iso_sha256'] and previous['disk'] == boot.identity(disk)
                    and (mode != 'install' or previous['mode'] == 'first')
                    and (mode != 'make-install' or previous['mode'] == 'install')
                    and (mode != 'make-cold' or previous['mode'] == 'make-install')
                    and (mode != 'cc-build' or previous['mode'] == 'cc-seed')
                    and (mode != 'cc-rebuild' or previous['mode'] == 'cc-build')
                    and (mode != 'link-build' or previous['mode'] == 'link-seed')
                    and (mode != 'link-rebuild' or previous['mode'] == 'link-build')
                    and (mode != 'link-package' or previous['mode'] == 'link-rebuild')
                    and (mode not in XXD_STAGES[1:]
                         or previous['mode'] == XXD_STAGES[XXD_STAGES.index(mode) - 1])
                    and (mode not in COMM_STAGES[1:]
                         or previous['mode'] == COMM_STAGES[COMM_STAGES.index(mode) - 1])
                    and (mode not in ZPIPE_STAGES[1:]
                         or previous['mode'] == ZPIPE_STAGES[ZPIPE_STAGES.index(mode) - 1])
                    and (mode not in PUFF_STAGES[1:]
                         or previous['mode'] == PUFF_STAGES[PUFF_STAGES.index(mode) - 1])
                    and (mode not in WRITER_STAGES[1:]
                         or previous['mode'] == WRITER_STAGES[WRITER_STAGES.index(mode) - 1])
                    and (mode not in PROJECT_STAGES[1:]
                         or previous['mode'] == PROJECT_STAGES[PROJECT_STAGES.index(mode) - 1])
                    and (mode not in LOCAL_STAGES[1:]
                         or (previous['mode'] == LOCAL_STAGES[LOCAL_STAGES.index(mode) - 1]
                             and previous.get('status') == 'passed'
                             and previous.get('observed', {}).get('export') == 'confirmed'
                             and previous['transport']['host_stop_confirmed']
                             and previous['transport']['group_absent']))
                    and (mode not in LIBRARY_STAGES[1:]
                         or previous['mode'] == LIBRARY_STAGES[LIBRARY_STAGES.index(mode) - 1])
                    and (mode != 'object-prepare' or previous['mode'] == 'object-seed')
                    and (mode != 'object-main' or previous['mode'] == 'object-prepare')
                    and (mode != 'object-build' or previous['mode'] == 'object-main')
                    and (mode != 'object-link' or previous['mode'] == 'object-build')
                    and (mode != 'object-rebuild' or previous['mode'] == 'object-link')
                    and (mode != 'recipe-build' or previous['mode'] == 'recipe-seed')
                    and (mode != 'recipe-rebuild' or previous['mode'] == 'recipe-build')
                    and (mode != 'cold' or previous['mode'] == 'install'), 'session identity mismatch')
            before = (runner_continuity(previous, report, disk,
                                        combined=role == 'development-cc-terminal') if mode == 'runner-cold' else
                      combined_continuity(previous, report, disk) if role == 'development-cc-terminal' else
                      truncate_continuity(previous, report, disk) if mode == 'truncate-cold' else
                      boot.written_native_media_snapshot(disk, previous['after']))
        if make_pins is not None:
            choice = choice_continuity(make_pins, mode, None if args.fixture else previous, choice)
        identity = boot.identity(disk)
        stage = session / f'boot-{len(list(session.glob("boot-*"))) + 1}'
        stage.mkdir(mode=0o700)
        variables = stage / 'vars.fd'
        shutil.copyfile(template, variables)
        argv = (command(qemu, iso, code, variables, disk, package) if role in ('development-disk', 'development-choices')
                else boot.command(qemu, iso, code, variables, disk))
        if role in ('development-make', 'development-cc', 'development-cc-terminal'):
            require(argv.count('-rtc') == 1, 'expected one QEMU RTC source')
            argv[argv.index('-rtc') + 1] = 'base=utc,clock=vm'
        result = dict(mode=mode, iso=report['iso_sha256'], disk=identity, before=before['sha256'],
                      qemu=boot.digest(qemu), command=argv)
        if role in ('development-disk', 'development-choices'):
            result.update(role=role, package_disk=package_before)
        if role == 'development-cc-terminal':
            result['role'] = role
        if mode in RECOVERY_COPIES:
            result['checkpoint'] = dict(export_sha256=args.checkpoint[1], disk=previous['disk'],
                                        sha256=previous['after'])
        if make_pins is not None:
            result['make_choice'] = choice
        if pins is not None:
            result['installed_identity'] = pins
        if paired:
            result['paired_counts'] = True

        if mode == POWER_CUT:
            argv.extend(serial.POWER_TRACE_ARGS)
            result.update(names=args.names, seed=boot.digest(session / 'boot-1/result.json'))
            boot.write_json(stage / 'attempt.json', result)
            run_power_cut(stage, disk, result)
            variables.unlink()
            return result
        if mode in SELECTED_MODES:
            result['names'] = args.names
        if mode in POWER_RECOVERY_MODES:
            result['power_checkpoint'] = power_origin
        boot.write_json(stage / 'attempt.json', result)
        if state.exists():
            state.rename(stage / 'prior.json')
        prompt_times = [] if role == 'development' and mode in ('first', 'install', 'cold') else None
        start = int(time.time())
        power_options = {'power_recovery': mode} if mode in POWER_RECOVERY_MODES else {}
        raw, transport = capture(argv, prompt_times=prompt_times, record_stop=paired,
                                 file_limit=boot.FIXTURE_BYTES + 8192,
                                 manual=mode == 'manual',
                                 compiler_manual=mode == 'manual' and role == 'development-cc',
                                 recovery_install=mode == 'recovery-install',
                                 failure=mode in ('failure', 'engine-loss', 'recovery-damage'),
                                 ready_marker=RESCUE_PROMPT if mode in RESCUE_CHECKS or mode in FILE_STEPS or mode in PATH_STEPS or mode in SELECTED_MODES else PROMPT,
                                 inputs=inputs, **power_options, framed=role in ('development-terminal', 'development-cc-terminal'),
                                 terminal_check=mode if mode in ('terminal', 'hangup', 'pipeline') else None)
        if mode != 'manual':
            (stage / 'uart.bin').write_bytes(raw)
        result['transport'] = transport
        if paired and 'stop_started_seconds' in transport:
            result['paired_timing'] = paired_counts.intervals(inputs, prompt_times, transport)
        if mode in RECIPE_INPUTS or mode in CC_INPUTS or (mode in RECOVERY and mode != 'recovery-damage'):
            result['utc_window'] = [start, int(time.time())]
        if role == 'development-cc-terminal' and mode in ('failure', 'recovery-damage'):
            record_negative(stage, raw, transport, 'failure', result, disk, identity, role=role)
            variables.unlink()
            return result
        if role == 'development-terminal' or (role == 'development-cc-terminal'
                and (mode == 'hangup' or transport.get('hangup_sent'))):
            record_terminal(stage, raw, mode, result, disk, identity)
            variables.unlink()
            return result
        if role == 'development-cc-terminal':
            result['status'] = 'failed'
            try:
                result['observed'] = check_combined(raw, mode, transport, inputs)
                if mode in CC_INPUTS or mode in RECOVERY:
                    prior = None if mode in (*CC_SEEDS, 'recovery-seed', 'capacity-seed') else previous['guest_utc']
                    result['guest_utc'] = check_time(raw.replace(b'\r', b''), *result['utc_window'], prior)
                require(boot.identity(disk) == identity, 'disk replaced')
                result['after'] = boot.written_native_media_snapshot(disk)['sha256']
                result['status'] = 'passed'
            except (OSError, ValueError, KeyError, RuntimeError) as error:
                result['error'] = str(error)
                raise
            finally:
                boot.write_json(stage / 'result.json', result)
            if mode != 'recovery-cut':
                boot.write_json(state, result)
            variables.unlink()
            return result
        if mode in RESCUE_CHECKS or mode in FILE_STEPS or mode in PATH_STEPS or mode in SELECTED_MODES:
            result['role'] = role
            record_terminal(stage, raw, mode, result, disk, identity)
            variables.unlink()
            return result
        if mode not in ('failure', 'engine-loss', 'engine-restart'):
            boot.write_json(stage / 'result.json', result)
        if package is not None:
            require(package_identity(package, disk, iso, choice_pin=choice_pin) == package_before,
                    'package media changed during the session')
        if mode in ('failure', 'engine-loss'):
            record_negative(stage, raw, transport, mode, result, disk, identity,
                            role='development' if configured is not None else role)
            variables.unlink()
            return result
        if mode == 'engine-restart':
            record_restart(stage, raw, transport, result, disk, identity)
            variables.unlink()
            return result
        observed = check(raw, mode, transport, choice, identities=identities)
        if paired:
            require(result.get('paired_timing', {}).get('last_boundary') == 'halt',
                    'incomplete paired timing')
        if prompt_times is not None:
            result['package_prompt_seconds'] = package_timing(
                raw, inputs, transport['input_stages'], prompt_times, transport['elapsed_seconds'],
                identities=identities, paired=paired)
            result['bytecount_prompt_seconds'] = bytecount_seconds(
                raw, inputs, transport['input_stages'], prompt_times)
        if mode in (*TRUNCATE_INPUTS, *RUNNER_STAGES, *LOCAL_STAGES):
            result.update(status='passed', observed=observed)
        if mode in RECIPE_INPUTS or mode in CC_INPUTS:
            prior = None if mode in ('recipe-seed', *CC_SEEDS) else previous['guest_utc']
            result['guest_utc'] = check_time(raw.replace(b'\r', b''), *result['utc_window'], prior)
        require(boot.identity(disk) == identity, 'disk replaced')
        result['after'] = boot.written_native_media_snapshot(disk)['sha256']
        boot.write_json(state, result)
        variables.unlink()
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('session', type=Path)
    parser.add_argument('--checkpoint', nargs=2, metavar=('SEED', 'SHA256'),
                        help='private sibling seed and retained export digest (rescue-damage pins boot-1/result.json)')
    operands = parser.add_mutually_exclusive_group()
    operands.add_argument('--directory', dest='names', nargs=1, metavar='LEAF',
                          help='one direct /home directory name for rescue-dirs checks')
    operands.add_argument('--names', nargs=3, metavar=('ACTIVE', 'BACKUP', 'MOVED'),
                        help='three distinct names, rescue-move and rescue-damage take two directories and filename, rescue-select takes target, sibling, directory and rescue-backup takes source, directory, child')
    parser.add_argument('--fixture', type=Path, help='initialize a fresh disposable disk')
    parser.add_argument('--qemu', type=Path, required=True)
    parser.add_argument('--paired-counts', action='store_true',
                        help='add paired counts and wc refusals to pinned package sessions')
    parser.add_argument('--installed-identity', nargs=4, metavar=('ISO', 'ENVELOPE', 'OWNER', 'REFERENCE'),
                        help='independent SHA-256 pins for instrumented base package checks')
    selected = parser.add_mutually_exclusive_group()
    parser.add_argument('--with-terminal', action='store_true', help='require the framed development terminal image')
    selected.add_argument('--with-cc', action='store_true', help='require an AENFS018 development image')
    selected.add_argument('--with-make', action='store_true', help='require an AENFS017 development image')
    selected.add_argument('--with-package-disk', action='store_true', help='require an AENFS016 development image')
    selected.add_argument('--with-make-choices', action='store_true', help='require an AENFS019 four-choice Make image')
    parser.add_argument('--make-choice', choices=MAKE_CHOICES, help='explicit Make selection for import')
    parser.add_argument('--package-disk', type=Path, help='reviewed read-only Make image for import only')
    parser.add_argument('--zlib-archive', type=Path, help='pinned source archive for writer-source only')
    parser.add_argument('--check', choices=('first', 'install', 'cold', 'failure', 'engine-loss', 'engine-restart', *RESCUE_CHECKS, DAMAGE_CHECK, POWER_CUT, *SELECTED_MODES, *PATH_STEPS, *FILE_STEPS, *DISK_FREE_CHECKS, 'terminal', 'hangup', 'pipeline', *TRUNCATE_INPUTS, 'make-install',
                                            'make-cold', *RECIPE_INPUTS, *CC_INPUTS, *RECOVERY))
    options = parser.parse_args()
    if options.check in ('make-install', 'make-cold') and not (options.with_make or options.with_package_disk or options.with_make_choices):
        parser.error('Make checks require a Make development profile')
    combined_terminal = options.with_terminal and options.with_cc and options.check in ('terminal', 'hangup', 'pipeline')
    if options.check and not combined_terminal and (options.check in ('first', 'engine-loss', 'engine-restart', *RESCUE_CHECKS, POWER_SEED, INTERRUPT_SEED, MOVE_SEED, SELECT_SEED, BACKUP_SEED, DIRS_SEED, TRANSFORM_SEED, INSPECT_SEED, NAME_SEED, PATH_SEED, FILE_SEED, 'terminal', 'hangup', 'pipeline', 'truncate', 'recipe-seed', 'recovery-seed', 'capacity-seed', *CC_SEEDS)) != bool(options.fixture):
        parser.error('first, engine-loss, engine-restart, rescue checks, terminal, hangup, pipeline and seed checks require --fixture')
    try:
        run(options)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Development session failed: {exc}\n')
