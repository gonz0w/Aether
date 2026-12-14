#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Boot a development ISO on a new or previously exported private disk."""
import argparse
import fcntl
import importlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from persistent_zsh_serial import capture, HALT, INTERRUPT_CHECK

boot = importlib.import_module('run-persistent-zsh')
require = boot.require
ROOT = boot.ROOT
PROMPT = b'AETHER-ZSH> '
OWNER = re.compile(rb'AETHER DEVELOPMENT OWNER v=1 requests=(\d+) descendants=(\d+) '
                   rb'root_status=0 pipe_cleanup=0 mode_cleanup=0\n')
RUN = b'/pkg/bytecount --decimal < /home/saved; print "RUN $?"\r'
CHECK_PACKAGES = (
    b'pkg list; print "LIST $?"\r',
    b'pkg verify; print "VERIFY $?"\r',
    b'pkg verify wc; print "WCVERIFY $?"\r',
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
    *CHECK_PACKAGES,
)
GREP = b'/pkg/grep \'GENERATE_STDIO_H_FALSE"]=""\''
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


def check(raw, mode, transport):
    require(transport['status'] == 'complete' and transport['host_stop_confirmed']
            and transport['group_absent'] and transport['capture_complete'],
            'serial capture or QEMU cleanup incomplete')
    if mode == 'failure':
        boot.observe(raw, transport, 'failure', False)
        return
    receipt = OWNER.findall(raw)
    require(len(receipt) == 1 and HALT.search(raw), 'missing clean Owner exit or halt')
    if mode == 'manual':
        return
    text = raw.replace(b'\r', b'')
    first = mode == 'first'
    require(int(receipt[0][1]) >= 4, 'missing child reclamation')
    expected = ([b'EDITED', b'longer CREATE 0', b'abcdef APPEND 0', b'MOVE 0',
                 b'REMOVE 0', b'installed bytecount 0.1', b'IMPORT 0',
                 b'installed wc 0.8.14', b'WCIMPORT 0']
                if first else [b'abcdef SAVED 0'])
    listing = b'bytecount 0.1\nwc 0.8.14\n' + (b'' if first else b'toybox-dev 0.8.14\n')
    for line in expected + [b'verified bytecount 0.1', b'VERIFY 0',
                            b'verified wc 0.8.14', b'WCVERIFY 0',
                            listing + b'LIST 0']:
        require(b'\n' + line + b'\n' in text, f'missing output {line!r}')
    # Kernel child exit and reclamation records share the UART with Zsh.
    runs = re.findall(rb'(?m)^6\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*RUN 0\n', text)
    require(len(runs) == 2, 'bytecount result mismatch')
    for count, label in [(b'2', b'LINES'), (b'0', b'EMPTY')]:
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


def run(args):
    session = args.session.absolute()
    mode = args.check or 'manual'
    if args.fixture or mode == 'failure':
        session.mkdir(mode=0o700)
    require(session == session.resolve(strict=True), 'use a private session directory')
    require(session.is_dir() and session.stat().st_uid == os.getuid()
            and session.stat().st_mode & 0o077 == 0, 'session must be private and owned')
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
    with os.fdopen(os.open(session / '.lock', flags, 0o600), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        image = args.image.resolve(strict=True)
        report = boot.read_json(image / 'image.json')
        require(report['role'] == 'development' and report['status'] == 'prepared',
                'expected a prepared development image')
        iso = boot.checked(image / 'image/aether.iso', report['iso_sha256'])
        fw = ROOT / '.deps/firmware'
        pins = boot.read_json(ROOT / 'boot/dependencies.json')['firmware']
        code = boot.checked(fw / 'code.fd', pins['code']['unpacked_sha256'])
        template = boot.checked(fw / 'vars.fd', pins['vars']['unpacked_sha256'])
        qemu = boot.regular(args.qemu.resolve(strict=True))
        version = subprocess.check_output([qemu, '--version'], timeout=5)
        require(version.split()[3] == boot.read_json(ROOT / 'boot/dependencies.json')['qemu'].encode(),
                'unexpected QEMU version')
        disk = session / 'native-namespace.raw'
        state = session / 'export.json'
        if args.fixture:
            before = boot.prepare_native_fixture(session, archive=boot.regular(args.fixture))
        elif mode == 'failure':
            boot.failure_disk(disk)
            before = {'sha256': boot.digest(disk)}
        else:
            previous = boot.read_json(state)
            require(previous['iso'] == report['iso_sha256'] and previous['disk'] == boot.identity(disk)
                    and (mode != 'install' or previous['mode'] == 'first')
                    and (mode != 'cold' or previous['mode'] == 'install'), 'session identity mismatch')
            before = boot.written_native_media_snapshot(disk, previous['after'])
        identity = boot.identity(disk)
        stage = session / f'boot-{len(list(session.glob("boot-*"))) + 1}'
        stage.mkdir(mode=0o700)
        variables = stage / 'vars.fd'
        shutil.copyfile(template, variables)
        argv = boot.command(qemu, iso, code, variables, disk)
        result = dict(mode=mode, iso=report['iso_sha256'], disk=identity, before=before['sha256'],
                      qemu=boot.digest(qemu), command=argv)
        boot.write_json(stage / 'attempt.json', result)
        if state.exists():
            state.rename(stage / 'prior.json')
        raw, transport = capture(argv, file_limit=boot.FIXTURE_BYTES + 8192, manual=mode == 'manual',
                                 failure=mode == 'failure', ready_marker=PROMPT,
                                 inputs={'first': FIRST, 'install': INSTALL, 'cold': COLD}.get(mode, ()))
        if mode != 'manual':
            (stage / 'uart.bin').write_bytes(raw)
        result['transport'] = transport
        boot.write_json(stage / 'result.json', result)
        check(raw, mode, transport)
        require(boot.identity(disk) == identity, 'disk replaced')
        if mode == 'failure':
            require(boot.digest(disk) == result['before'], 'failed import changed media')
        else:
            result['after'] = boot.written_native_media_snapshot(disk)['sha256']
            boot.write_json(state, result)
        variables.unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('session', type=Path)
    parser.add_argument('--fixture', type=Path, help='initialize a fresh disposable disk')
    parser.add_argument('--qemu', type=Path, required=True)
    parser.add_argument('--check', choices=('first', 'install', 'cold', 'failure'))
    options = parser.parse_args()
    if options.check and (options.check == 'first') != bool(options.fixture):
        parser.error('only first boot requires --fixture')
    try:
        run(options)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Development session failed: {exc}\n')
