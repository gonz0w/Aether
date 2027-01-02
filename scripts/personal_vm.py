#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Create a private Aether VM once and reopen the same disk."""
import argparse
import contextlib
import fcntl
import importlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import termios
import time
import tty

from personal_vm_kit import BOOT, check, pool, prepare, validate, vm

DISK = 'native-namespace.raw'
HALT = re.compile(
    rb'\nNATIVE CLEANUP v=1 slot=0 generation=1 phase=7 selected=10 pages=16384 reclaimed=(\d+)\n'
    rb'AETHER DEVELOPMENT OWNER v=1 requests=\d+ descendants=(\d+) root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
    rb'NATIVE init halted ticks=\d+ idle=\d+ reclaimed=(\d+)\nAETHER NATIVE BLOCK PASS\n\Z')


def note(message):
    print('[VM] ' + message, file=sys.stderr, flush=True)


def directory(value):
    path = Path(value).absolute()
    check(path == path.resolve() and not any(c in str(path) for c in ',\n\r'),
          'use a direct path without links, commas or line breaks')
    return path


def identity(path):
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
          f'expected a private regular file at {path!a}')
    return [info.st_dev, info.st_ino]


def sync(path):
    with path.open('rb') as stream:
        os.fsync(stream.fileno())


@contextlib.contextmanager
def exclusive(home):
    info = home.lstat()
    check(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
          and not info.st_mode & 0o077, 'VM directory must be private and owned by you')
    fd = os.open(home, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('VM is already in use') from None
        yield fd
    finally:
        os.close(fd)


def publish(home, fd, state):
    disk = home / DISK
    check(identity(disk) == state['identity'], 'disk was replaced during use')
    sync(disk)
    digest = pool.media(home, None, pristine=False)
    check(digest != state['disk'], 'no new disk export')
    state = dict(state, disk=digest, generation=state['generation'] + 1)
    with (home / 'next.json').open('xb') as output:
        output.write(vm.packed(state))
        output.flush()
        os.fsync(output.fileno())
    os.replace(home / 'next.json', home / 'state.json')
    os.fsync(fd)
    (home / 'running.json').unlink()
    os.fsync(fd)
    note(f"Clean stop {state['generation']}. Disk SHA-256 {digest}")


def create(args):
    home = args.directory
    check(not os.path.lexists(home), 'target already exists, choose a new directory or use open')
    seed_pin, boot = validate(args.kit, args.sha256)
    home.mkdir(mode=0o700)
    with exclusive(home) as fd:
        note(f'Installing the private OpenZFS disk in {home!a}. Allow up to 1500 seconds.')
        seed = home / 'seed'
        for parent, names in [(seed, (*vm.ARTIFACTS, 'candidate.json')), (home, BOOT)]:
            (parent / 'install/bin').mkdir(parents=True)
            source = args.kit / ('seed' if parent == seed else 'cold')
            for name in names:
                shutil.copyfile(source / name, parent / name)
                if parent == home:
                    check(vm.digest(home / name) == boot[name], 'boot input changed')
                    sync(home / name)
        pool.prepare_native_fixture(home, archive=args.kit / 'fixture.tar.gz')
        (home / DISK).chmod(0o600)
        initial = pool.media(home, None, pristine=True)
        state = dict(version=1, kit=args.sha256, generation=-1, boot=boot,
                     identity=identity(home / DISK), disk=initial)
        (home / 'running.json').write_bytes(vm.packed(state))
        sync(home / 'running.json')
        os.fsync(fd)
        with contextlib.redirect_stdout(sys.stderr):
            vm.boot(seed, seed_pin, role='package-seed', installed=True)
        # Keep the bounded proof of the install, without a reusable seed image.
        audit = {name: json.loads((seed / (name + '.json')).read_bytes())
                 for name in ('attempt', 'command', 'result')}
        audit['initial'] = initial
        audit['tail'] = (seed / 'serial.log').read_bytes()[-1600:].decode('ascii', 'replace')
        (home / 'install.json').write_bytes(vm.packed(audit))
        sync(home / 'install.json')
        shutil.rmtree(seed)
        publish(home, fd, state)


def state_object(pairs):
    fields = dict(pairs)
    check(len(fields) == len(pairs), 'invalid VM state')
    return fields


def stopped(home):
    for name in ('running.json', 'next.json', 'display.sock', 'halt', 'vars.fd'):
        check(not os.path.lexists(home / name),
              'incomplete session or occupied output. Keep this disk for recovery')
    path = home / 'state.json'
    identity(path)
    check(path.stat().st_size <= 4096, 'oversized VM state')
    state = json.loads(path.read_bytes(), object_pairs_hook=state_object)
    check(type(state['version']) is int and state['version'] == 1
          and type(state['generation']) is int and state['generation'] >= 0
          and isinstance(state['identity'], list) and len(state['identity']) == 2
          and all(type(value) is int for value in state['identity'])
          and re.fullmatch('[0-9a-f]{64}', state['kit']), 'invalid VM state')
    check(re.fullmatch('[0-9a-f]{64}', state['disk']), 'missing disk digest')
    check(identity(home / DISK) == state['identity'], 'different disk identity')
    check(not (home / 'install').is_symlink(), 'linked boot directory')
    for name in BOOT:
        identity(home / name)
        check(vm.digest(home / name) == state['boot'][name], 'boot media changed')
    pool.media(home, state['disk'], pristine=False)
    return state


def command(home):
    base = importlib.import_module('run-persistent-zsh').command
    args = base('qemu-system-x86_64', home / 'install/aether.iso', home / 'code.fd',
                home / 'vars.fd', home / DISK)
    args[args.index('-m') + 1] = '512M'
    return args + ['-vnc', 'unix:display.sock', '-chardev', 'file,id=export,path=halt',
                   '-device', 'isa-debugcon,iobase=0x505,chardev=export']


def spawn(command, directory, inherited=()):
    return subprocess.Popen(command, cwd=directory, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, start_new_session=True, pass_fds=inherited)


@contextlib.contextmanager
def raw_terminal():
    saved = termios.tcgetattr(0) if os.isatty(0) else None
    try:
        if saved is not None:
            tty.setraw(0)
        yield
    finally:
        if saved is not None:
            termios.tcsetattr(0, termios.TCSADRAIN, saved)


def clean_tail(data):
    match = HALT.search(data.replace(b'\r', b''))
    return bool(match and int(match[1]) == int(match[2]) + 2 == int(match[3]))


def console(process, receipt, observe=None):
    tail = b''
    started = time.monotonic()
    ready = False
    firmware = True
    sent = None
    with selectors.DefaultSelector() as events, raw_terminal():
        events.register(process.stdout, selectors.EVENT_READ)
        events.register(0, selectors.EVENT_READ)
        while True:
            check(process.poll() is None, 'QEMU exited before confirmed export')
            now = time.monotonic()
            if observe is not None:
                observe(firmware=firmware)
            check(ready or now - started < 180, 'serial startup timed out')
            if receipt.exists() and receipt.stat().st_size:
                check(receipt.stat().st_size == 1 and receipt.read_bytes() == b'S',
                      'invalid kernel halt signal')
                if clean_tail(tail):
                    if observe is not None:
                        observe(firmware=firmware, final=True)
                    return
                if sent is None:
                    sent = now
                check(now - sent < 5, 'missing clean export record')
            for key, _ in events.select(0.1):
                serial = key.fd != 0
                chunk = os.read(key.fd, 8192 if serial else 1)
                check(chunk, 'serial connection closed before clean shutdown')
                if serial:
                    if firmware and b"AETHER M1 PASS" in tail + chunk:
                        firmware = False
                    tail = (tail + chunk)[-4096:]
                    ready |= b'AETHER-ZSH> ' in tail
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()
                else:
                    process.stdin.write(chunk)
                    process.stdin.flush()


def reopen(args):
    home = args.directory
    with exclusive(home) as fd:
        state = stopped(home)
        from personal_vm_network import private_link, verify_peer
        peer_pin = getattr(args, 'private_peer_sha256', None)
        verify_peer(state['boot'], peer_pin)
        version = subprocess.check_output(['qemu-system-x86_64', '--version'], timeout=10)
        check(version.decode().splitlines()[0] == 'QEMU emulator version ' + vm.LOCK['qemu'],
              'QEMU version differs from boot/dependencies.json')
        os.rename(home / 'state.json', home / 'running.json')
        os.fsync(fd)
        shutil.copyfile(home / 'vars-seed.fd', home / 'vars.fd')
        note(f'Opening {home!a} with 1 CPU, 512 MiB, 800x600. Private VNC at display.sock.')
        note('Run desktop from Zsh. Ctrl+] returns to serial. Use exit 0 there to export.')
        link = (private_link(command(home), home, spawn, note) if peer_pin is not None
                else contextlib.nullcontext((spawn(command(home), home), None)))
        with link as (process, observe):
            try:
                if observe is None:
                    console(process, home / 'halt')
                else:
                    console(process, home / 'halt', observe)
            finally:
                vm.stop(process)
                process.stdin.close()
                process.stdout.close()
        check(process.returncode == 0, 'QEMU did not stop normally')
        for name in ('halt', 'vars.fd', 'display.sock'):
            (home / name).unlink(missing_ok=True)
        publish(home, fd, state)


def interrupted(signum, frame):
    raise KeyboardInterrupt


def workstation_budget():
    """Run only the host model, without opening media or starting QEMU."""
    if not shutil.which('zig'):
        raise ValueError(f"install Zig {vm.LOCK['zig']} to check the workstation budget")
    version = subprocess.check_output(['zig', 'version'], text=True, timeout=10).strip()
    check(version == vm.LOCK['zig'], f"workstation budget requires Zig {vm.LOCK['zig']}")
    subprocess.run(['zig', 'run', 'kernel/workstation.zig'], cwd=vm.ROOT,
                   check=True, timeout=180)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        epilog='Example: personal_vm.py open ./my-vm. See docs/PERSONAL-VM.md for setup and recovery.')
    parser.add_argument('--version', action='version', version='personal_vm 1')
    actions = parser.add_subparsers(required=True)
    actions.add_parser('budget', help='check workstation sizing on the host and print JSON').set_defaults(
        handler=workstation_budget)
    for name, handler, help_text in [('prepare', prepare, 'build a pinned offline kit'),
                                     ('create', create, 'install into a new private directory'),
                                     ('open', reopen, 'start the installed VM')]:
        sub = actions.add_parser(name, help=help_text, allow_abbrev=False)
        sub.add_argument('directory', type=directory)
        sub.set_defaults(handler=handler)
        if name in ('prepare', 'open'):
            sub.add_argument('--private-peer-sha256', help='select the reviewed private TCP/UDP peer')
        if name == 'prepare':
            sub.add_argument('--network-slate', action='store_true',
                             help='use the personal Slate private network image')
            for item in ('seed', 'system', 'peer', 'fixture'):
                sub.add_argument('--' + item, type=Path, required=True)
        if name == 'create':
            sub.add_argument('--kit', type=directory, required=True)
        if name != 'open':
            sub.add_argument('--sha256', required=True)
    args = parser.parse_args()
    if args.handler == workstation_budget:
        try:
            workstation_budget()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f'[FAIL] {error!a}\nSee docs/PERSONAL-VM.md for workstation prerequisites.\n')
        return
    os.umask(0o077)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        if args.handler != reopen and args.directory.is_relative_to(vm.ROOT):
            ignored = subprocess.run(['git', 'check-ignore', '-q', '--',
                                      str(args.directory / 'probe')], cwd=vm.ROOT)
            check(ignored.returncode == 0, 'create outside the source tree or in ignored build space')
        args.handler(args)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError,
            KeyboardInterrupt) as error:
        parser.exit(1, f'[FAIL] {error!a}\nKeep incomplete media for recovery. See docs/PERSONAL-VM.md.\n')


if __name__ == '__main__':
    main()
