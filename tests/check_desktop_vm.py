#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Prepare a desktop VM candidate, then boot its reviewed digest once.

The prepare step builds only. The boot step consumes the candidate before
launching offline QEMU. Only the OpenZFS pair attaches disposable media. Keep candidate.json and logs as evidence.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from deps import DEPS, LOCK, verify

LIMIT = 4 * 1024 * 1024
ARTIFACTS = ('install/bin/aether', 'install/aether.iso', 'native-c.bin',
             'code.fd', 'vars-seed.fd')
FLAGS = '''memory memory-large image-large backing service-memory threads
thread-pair thread-reuse thread-origin service-workers clock entropy rtc
service-block service-cleanup-trace service-channel service-channel-wait
service-activation service-zpl-budget process-freeze process-copy process-exec
signal-actions signal-public copy-signals runner-local parent-identity
pipeline-capacity session-lifecycle fs-session fs-session-init fs-owner-data
fs-owner-stack fs-application-profile desktop desktop-vm-probe'''.split()
# Process generations distinguish recycled slots in the dynamic fork probe.
CHILDREN = ((2, 1), (3, 1), (2, 2))
BASE_TOUCHES = {(1, 0x7fff000): 1, (1, 0x7810000): 1,
                (1, 0x10000000): 2, (1, 0x107ff000): 1,
                (1, 0x10001000): 1, (2, 0x10001000): 1}


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('candidate input must be a regular file: ' + str(path))
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def packed(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def source_hashes():
    names = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others',
                                     '--exclude-standard'], cwd=ROOT).decode().split('\0')
    names += ['tests/check_desktop_vm.py', 'pkg-mgr/tools/desktop-development.py']
    names += [str(p.relative_to(ROOT)) for p in (ROOT / 'tests/desktop_vm').rglob('*')
              if p.is_file() and p.suffix in ('.c', '.h', '.S', '.ld', '.py')]
    return {name: digest(ROOT / name) for name in sorted(set(names)) if name}


def versions():
    result = {}
    for name, command in [('zig', ['zig', 'version']),
                          ('qemu', ['qemu-system-x86_64', '--version']),
                          ('xorriso', ['xorriso', '-version'])]:
        output = subprocess.check_output(command, stderr=subprocess.STDOUT, timeout=10).decode()
        result[name] = output
    if result['zig'].strip() != LOCK['zig']:
        raise ValueError('Zig differs from boot/dependencies.json')
    if result['qemu'].splitlines()[0] != 'QEMU emulator version ' + LOCK['qemu']:
        raise ValueError('QEMU differs from boot/dependencies.json')
    if 'xorriso version   :  ' + LOCK['xorriso'] not in result['xorriso']:
        raise ValueError('xorriso differs from boot/dependencies.json')
    return result


def stop(process):
    if process.poll() is not None:
        process.wait()
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        process.wait(timeout=3)
        return
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=3)


def run_build(command, directory, name, env):
    log = directory / (name + '.log')
    deadline = time.monotonic() + 300
    with log.open('xb') as stream:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while process.poll() is None:
                if log.stat().st_size > LIMIT:
                    raise RuntimeError(name + ' exceeded output bound')
                if time.monotonic() >= deadline:
                    raise TimeoutError(name + ' exceeded 300 seconds')
                time.sleep(0.1)
            if process.returncode:
                raise RuntimeError(name + ' failed, see ' + str(log))
            if log.stat().st_size > LIMIT:
                raise RuntimeError(name + ' exceeded output bound')
        finally:
            stop(process)


def folder(path):
    result = path.resolve()
    if any(char in str(result) for char in ',\n\r'):
        raise ValueError('candidate path contains QEMU option delimiters')
    return result


def prepare(directory, ram_mib, runtime_sdk=None):
    if type(ram_mib) is not int or ram_mib not in (256, 512):
        raise ValueError('RAM must be 256 or 512 MiB')
    directory = folder(directory)
    directory.mkdir()  # Fresh output only, preserve previous attempts.
    verify()
    tools = versions()
    before = source_hashes()
    env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(directory / 'cache'),
               ZIG_GLOBAL_CACHE_DIR=str(directory / 'global-cache'))
    probe_command = [sys.executable, '-B', str(ROOT / 'tests/desktop_vm/build.py'),
                     str(directory / 'native-c.bin')]
    if runtime_sdk is not None:
        probe_command += ['--runtime-sdk', str(runtime_sdk.resolve())]
    run_build(probe_command, directory, 'probe-build', env)
    return compile_guest(directory, ram_mib, before, tools, env, runtime_sdk is not None)


def guest_seconds(role, installed):
    if role == 'stock-services' and not installed:
        raise ValueError('stock services require the installed profile')
    if role == 'package-seed':
        if not installed:
            raise ValueError('package seed requires the installed profile')
        return 1500
    if installed:
        from desktop_vm import persistent
        if role not in (persistent.INSTALLED + persistent.JOINT + persistent.PACKAGE_CHECK +
                        persistent.SERVICES + ('stock-services',)):
            raise ValueError('installed deadline requires a desktop pool role')
        return 180
    return 60


def compile_guest(directory, ram_mib, before, tools, env, runtime, role=None, *, installed=False):
    command = ['zig', 'build', '-j2', '--prefix', str(directory / 'install'),
               '-Dsmp=false', '-Dnative-c-image=' + str(directory / 'native-c.bin')]
    command += ['-Dnative-' + flag + '=true' for flag in FLAGS
                if not role or flag != 'desktop-vm-probe']
    if installed:
        command.append('-Dnative-desktop-installed-probe=true')
    if role == 'package-seed':
        if not installed or runtime:
            raise ValueError('invalid package seed profile')
        command.append('-Dnative-desktop-package-seed=true')
    if runtime:
        command.append('-Dnative-desktop-runtime-probe=true')
    run_build(command, directory, 'kernel-build', env)
    shutil.copyfile(DEPS / 'firmware/code.fd', directory / 'code.fd')
    shutil.copyfile(DEPS / 'firmware/vars.fd', directory / 'vars-seed.fd')
    if digest(directory / 'code.fd') != LOCK['firmware']['code']['unpacked_sha256'] or \
       digest(directory / 'vars-seed.fd') != LOCK['firmware']['vars']['unpacked_sha256']:
        raise ValueError('firmware differs from dependency lock')
    if source_hashes() != before:
        raise ValueError('source changed during candidate preparation')
    record = {'version': 2, 'ram_mib': ram_mib, 'runtime': runtime, 'role': role,
              'installed_probe': installed, 'sources': before, 'tools': tools,
              'files': {name: digest(directory / name) for name in ARTIFACTS}}
    raw = packed(record)
    (directory / 'candidate.json').write_bytes(raw)
    print('Prepared candidate ' + hashlib.sha256(raw).hexdigest())
    print(directory / 'candidate.json')
    return hashlib.sha256(raw).hexdigest()


def prepare_pool(directory, deps, prefix=None, writer=None, writer_digest=None, *,
                 joint=False, package_pins=None, package_check=False, stock_pair=None):
    if stock_pair is not None and (prefix is not None or writer is not None or writer_digest is not None
                                   or joint or package_pins is not None or package_check):
        raise ValueError('stock pair excludes other installed selections')
    if package_check and (joint or not package_pins or not prefix or writer or writer_digest):
        raise ValueError('package check requires a staged root, pins and fresh engines')
    from desktop_vm import persistent
    verify()
    directory = folder(directory)
    directory.mkdir(mode=0o700)
    before, tools = source_hashes(), versions()
    env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(directory / 'cache'),
               ZIG_GLOBAL_CACHE_DIR=str(directory / 'global-cache'))
    if stock_pair is not None:
        from desktop_vm import stock
        pair = stock.prepare(directory, deps.resolve(), stock_pair)
    elif prefix is None:
        pair = persistent.build_pair(directory, deps.resolve(), run_build, env)
    else:
        from desktop_vm import installed
        pair = installed.build(directory, deps.resolve(), prefix.resolve(), writer,
                               writer_digest, run_build, env, joint=joint,
                               package_pins=package_pins, package_check=package_check)
    roles = persistent.INSTALLED if prefix else persistent.ROLES
    if stock_pair is not None:
        roles = stock.ROLES
    elif package_check:
        roles = persistent.PACKAGE_CHECK
    elif joint:
        roles = persistent.SERVICES if package_pins else persistent.JOINT
    for role in roles:
        pair[role] = compile_guest(directory / role, 512, before, tools, env, False, role,
                                   installed=prefix is not None or stock_pair is not None)
    raw = packed(pair)
    (directory / 'pair.json').write_bytes(raw)
    print('Prepared OpenZFS pair ' + hashlib.sha256(raw).hexdigest())


def boot_pool(directory, expected, *, stock_pair=False):
    from desktop_vm import persistent
    directory = folder(directory)
    manifest = directory / 'pair.json'
    if manifest.stat().st_size > 4096 or digest(manifest) != expected:
        raise ValueError('OpenZFS pair digest changed')
    pair = json.loads(manifest.read_bytes())
    if stock_pair:
        if packed(pair) != manifest.read_bytes():
            raise ValueError('noncanonical stock pair')
        from desktop_vm import stock
        stock.validate(directory, pair)
        roles = stock.ROLES
    elif 'stock-services' in pair or pair.get('installed') == 'stock-pair-v1':
        raise ValueError('stock pair requires explicit stock dispatch')
    elif 'services' in pair or any(role in pair for role in persistent.PACKAGE_CHECK):
        persistent.validate_package_pair(directory, pair)
        roles = persistent.SERVICES if 'services' in pair else persistent.PACKAGE_CHECK
    else:
        if 'package_state' in pair or {'xserver', 'goclient'} & pair.get('installed', {}).keys():
            raise ValueError('four-program session needs its own guest oracle before boot')
        if pair['engine'] != persistent.ENGINE:
            raise ValueError('unexpected OpenZFS engine')
        roles = persistent.INSTALLED if 'installed' in pair else persistent.ROLES
    if 'joint' in pair:
        if 'installed' not in pair or any(k in pair for k in ('cold', 'manager', 'module')):
            raise ValueError('mixed joint desktop roles')
        roles = persistent.JOINT
    for role in roles:
        if (directory / role).is_symlink():
            raise ValueError('candidate role must be local')
        validate(directory / role, pair[role], role, installed='installed' in pair)
    # A failed seed or cold attempt consumes the entire pair.
    with (directory / 'claimed.json').open('xb') as stream:
        stream.write(packed({'pair': expected}))
    previous = pair['pristine']
    for role in roles:
        stage = directory / role
        persistent.media(directory, previous, pristine=role == roles[0])
        boot(stage, pair[role], role=role, installed='installed' in pair)
        stopped = persistent.media(directory, None, pristine=False)
        with (stage / 'export.json').open('xb') as stream:
            stream.write(packed({'before': previous, 'stopped': stopped,
                                 'pair': expected, 'result': digest(stage / 'result.json')}))
        previous = stopped
    if stock_pair:
        print('PASS stock panel and worker exchange, controlled stops and pool export')
    elif roles == persistent.SERVICES:
        print('PASS cold installed desktop exchange, controlled stops and pool export')
    elif roles == persistent.PACKAGE_CHECK:
        print('PASS OpenZFS seed, stopped pool and cold package verification')
    else:
        print('PASS OpenZFS seed, stopped pool and cold sys-init launch')


def _observe_memory(data, complete=False):
    if b'PANIC' in data or b'kernel trap' in data:
        raise RuntimeError('guest reported a panic or kernel trap')
    if len(data) > LIMIT:
        raise RuntimeError('guest serial exceeded output bound')
    pool = None
    touches = {}
    stages = {(1, 1): [], (6, 0): [], **{key: [] for key in CHILDREN}}
    expected = {(1, 1): [101, 102, 103, 104, 105, 107, 109, 110],
                (2, 1): [115, 116], (3, 1): [125, 126], (2, 2): [135, 136],
                (6, 0): [202, 203, 201]}
    generations = {1: 1, 6: 0}
    denied = []
    faults = 0
    released = []
    forks = []
    cows = {}
    cow_pages = set()
    finished = False

    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    def seen(value):
        return any(value in values for values in stages.values())

    for line in data[:data.rfind(b'\n') + 1].splitlines():
        if line.startswith(b'NATIVE VM pool '):
            match = re.fullmatch(rb'NATIVE VM pool pages=(\d+) ranges=(\d+)', line)
            require(match is not None and pool is None, 'invalid pool observation')
            pool = int(match[1])
            require(8064 <= pool < (1 << 20) and int(match[2]) >= 2,
                    'pool lacks validated fragmented capacity')
            if pool > 43520:
                expected[(1, 1)].insert(1, 108)
        elif line.startswith(b'NATIVE VM fork '):
            match = re.fullmatch(rb'NATIVE VM fork slot=([23]) generation=([12]) shared=(\d+) reserved=(\d+)', line)
            require(pool is not None and match is not None and len(forks) < 3, 'invalid dynamic fork')
            slot, generation, resident, reserved = map(int, match.groups())
            key = (slot, generation)
            require(key == CHILDREN[len(forks)] and (resident, reserved) ==
                    ((21, 2047) if not forks else (22, 2046)), 'incorrect child or fork accounting')
            require(seen((104, 105, 107)[len(forks)]), 'fork before parent checkpoint')
            if len(forks) == 1:
                require(seen(115) and seen(105), 'second fork before private writes')
            if len(forks) == 2:
                require((2, 1) in released and seen(125) and seen(202), 'slot recycled before collection')
            forks.append(key)
            generations[slot] = generation
        elif line.startswith(b'NATIVE VM cow '):
            match = re.fullmatch(rb'NATIVE VM cow slot=([123]) generation=([12]) page=([0-9a-f]+)', line)
            require(match is not None and forks, 'invalid COW observation')
            slot, generation = int(match[1]), int(match[2])
            page = int(match[3], 16)
            key = (slot, generation)
            require(generations.get(slot) == generation and key not in released,
                    'COW used a stale process generation')
            require(page in (0x10000000, 0x10001000) or 0x08000000 <= page < 0x08010000,
                    'COW outside private data and stack')
            require(page % 4096 == 0, 'unaligned COW page')
            epoch = len(forks) if slot == 1 else CHILDREN.index(key) + 1
            event = (key, page, epoch)
            require(event not in cow_pages, 'duplicate COW in one fork generation')
            cow_pages.add(event)
            if page in (0x10000000, 0x10001000):
                ident = (key, page)
                cows[ident] = cows.get(ident, 0) + 1
                maximum = len(forks) - (page == 0x10001000) if slot == 1 else 1
                require(cows[ident] <= maximum, 'duplicate private COW')
        elif line.startswith(b'NATIVE VM fault '):
            match = re.fullmatch(rb'NATIVE VM fault slot=([12]) page=([0-9a-f]+)', line)
            require(pool is not None and match is not None, 'invalid demand-zero observation')
            key = (int(match[1]), int(match[2], 16))
            limits = dict(BASE_TOUCHES)
            if pool > 43520:
                limits[(1, 0x1a0ff000)] = 1
            touches[key] = touches.get(key, 0) + 1
            require(key in limits and touches[key] <= limits[key], 'unexpected page touch')
            if key[1] == 0x10001000:
                require(len(forks) == 1 and not seen(202), 'lazy page touched outside first fork')
            if key[0] == 2:
                require(generations.get(2) == 1, 'recycled child lost resident inheritance')
        elif line.startswith(b'NATIVE observation '):
            match = re.fullmatch(rb'NATIVE observation slot=([1236]) generation=(\d+) offset=(\d+) byte=(\d+)', line)
            require(pool is not None and match is not None, 'invalid probe observation')
            slot, generation, offset, value = map(int, match.groups())
            key = (slot, generation)
            require(generations.get(slot) == generation and key in stages and key not in released,
                    'stale observation generation')
            prior = stages[key]
            require(offset == len(prior) * 8 and len(prior) < len(expected[key]) and
                    expected[key][len(prior)] == value, 'unexpected probe stage or failed assertion')
            if value == 101:
                require(touches.get((1, 0x7fff000)) == 1 and touches.get((1, 0x7810000)) == 1,
                        'stack checks lack native faults')
            if value == 108:
                require(touches.get((1, 0x1a0ff000)) == 1, 'large map lacks final-page fault')
            if value == 102:
                require(touches.get((1, 0x10000000)) == 1 and touches.get((1, 0x107ff000)) == 1,
                        'sparse map lacks first and last faults')
            if value == 104:
                require(touches.get((1, 0x10000000)) == 2, 'replacement lacks zero-fill fault')
            if value in (105, 107, 109, 115, 125, 135):
                phase = {105: 1, 107: 2, 109: 3, 115: 1, 125: 2, 135: 3}[value]
                require(len(forks) == phase and cows.get((key, 0x10000000)) == (phase if slot == 1 else 1),
                        'private write lacks generation-bound COW')
                if phase == 1:
                    require(touches.get((slot, 0x10001000)) == 1, 'private lazy write lacks fault')
                else:
                    require(cows.get((key, 0x10001000)) == (phase - 1 if slot == 1 else 1),
                            'resident write lacks COW')
            if value == 202:
                require(seen(107) and seen(125) and seen(115), 'workers not checked before collection')
            if value == 203:
                require(seen(109) and seen(135) and len(forks) == 3, 'recycled process not checked')
            if value == 116:
                require(seen(202), 'first child not released by supervisor')
            if value in (110, 126, 136):
                require(seen(203), 'final isolation checked before all workers parked')
            if value == 201:
                require(len(released) == 4, 'completion before all generations reclaimed')
            prior.append(value)
            if value == 201:
                limits = dict(BASE_TOUCHES)
                if pool is not None and pool > 43520:
                    limits[(1, 0x1a0ff000)] = 1
                require(not finished and pool is not None and touches == limits and faults == 4 and
                        forks == list(CHILDREN) and len(released) == 4 and
                        all(stages[key] == values for key, values in expected.items()),
                        'incomplete VM completion')
                finished = True
        elif line.startswith(b'NATIVE VM denied '):
            match = re.fullmatch(rb'NATIVE VM denied slot=([123]) address=([0-9a-f]+)', line)
            require(match is not None, 'invalid denied fault')
            slot, address = int(match[1]), int(match[2], 16)
            key = (slot, generations.get(slot))
            require(key in expected and address == (0x780ffff if slot == 1 else 0x10002000) and
                    key not in denied and expected[key][-1] in stages[key] and
                    faults == len(denied), 'unexpected guard or protection fault')
            denied.append(key)
        elif line.startswith(b'NATIVE fault '):
            require(re.fullmatch(rb'NATIVE fault vector=14 rip=[0-9a-f]+ error=4', line) is not None and
                    faults < len(denied), 'unexpected user fault')
            faults += 1
        elif line.startswith(b'NATIVE VM release '):
            match = re.fullmatch(rb'NATIVE VM release slot=([123]) free=(\d+)', line)
            require(pool is not None and match is not None, 'invalid release observation')
            slot, free = map(int, match.groups())
            key = (slot, generations.get(slot))
            require(key in denied and key not in released and faults == len(denied),
                    'reclaimed before expected terminal fault')
            require(free == pool if len(released) == 3 else 0 <= free < pool,
                    'reclamation did not return all physical capacity')
            released.append(key)
        elif line.startswith(b'NATIVE VM '):
            raise RuntimeError('unexpected VM observation')
    if complete and not finished:
        raise RuntimeError('missing memory checkpoint')
    return finished


RUNTIME_LAUNCHES = ((2, 3), (3, 2), (4, 1), (5, 1), (7, 1), (8, 1))
HELPER_TOUCHES = (0x10001000, 0x10002000, 0x10004000, 0x10005000)


def observe(data, complete=False):
    if b'PANIC' in data or b'kernel trap' in data or len(data) > LIMIT:
        raise RuntimeError('guest failed or exceeded output bound')
    lines = data[:data.rfind(b'\n') + 1].splitlines(keepends=True)
    prefix = []
    limits = None
    cut = None

    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    for index, line in enumerate(lines):
        if line.startswith(b'NATIVE VM limits '):
            match = re.fullmatch(rb'NATIVE VM limits processes=(\d+) threads=(\d+)\n', line)
            require(match is not None and limits is None and
                    any(row.startswith(b'NATIVE VM pool ') for row in prefix) and
                    not any(b'byte=101' in row for row in prefix),
                    'invalid runtime limits observation')
            limits = tuple(map(int, match.groups()))
            require(limits[0] >= 7 and limits[1] >= 2, 'insufficient runtime admission budget')
            continue
        if b'byte=101' in line:
            require(limits is not None, 'runtime limits missing before application')
        require(line != b'AETHER DESKTOP VM PASS\n', 'completion before memory checkpoint')
        prefix.append(line)
        if line == b'NATIVE observation slot=6 generation=0 offset=16 byte=201\n':
            cut = index + 1
            break
    if cut is None:
        _observe_memory(b''.join(prefix), complete=False)
        if complete:
            raise RuntimeError('missing memory checkpoint')
        return False
    require(limits is not None and _observe_memory(b''.join(prefix), complete=True),
            'memory checkpoint failed')
    pool = int(re.search(rb'NATIVE VM pool pages=(\d+)', data)[1])
    owner = []
    launched = []
    retired = False
    executed = False
    tids = set()
    touches = set()
    helper_checked = False
    terminal = set()
    released = set()
    finished = False
    for raw in lines[cut:]:
        line = raw.rstrip(b'\n')
        if line.startswith(b'NATIVE observation '):
            match = re.fullmatch(rb'NATIVE observation slot=(\d+) generation=(\d+) offset=(\d+) byte=(\d+)', line)
            require(match is not None, 'invalid runtime observation')
            slot, generation, offset, value = map(int, match.groups())
            if slot == 6:
                expected = (207, 208, 209, 210)
                require(generation == 0 and offset == (3 + len(owner)) * 8 and
                        len(owner) < len(expected) and value == expected[len(owner)],
                        'unexpected runtime supervisor stage')
                if value == 208:
                    require(launched == list(RUNTIME_LAUNCHES), 'six applications not admitted')
                if value == 209:
                    require(retired and executed, 'replacement not confirmed before stale-grant check')
                if value == 210:
                    require(released == set(RUNTIME_LAUNCHES) and helper_checked,
                            'runtime completed before all helpers reclaimed')
                owner.append(value)
            else:
                require((slot, generation, offset, value) == (2, 3, 0, 141) and
                        owner == [207, 208, 209] and len(tids) == 3 and
                        touches == set(HELPER_TOUCHES) and not helper_checked,
                        'thread checks incomplete or duplicated')
                helper_checked = True
        elif line.startswith(b'NATIVE VM launch '):
            match = re.fullmatch(rb'NATIVE VM launch slot=(\d+) generation=(\d+)', line)
            require(match is not None and owner == [207] and len(launched) < 6,
                    'launch outside authorized admission stage')
            key = tuple(map(int, match.groups()))
            require(key == RUNTIME_LAUNCHES[len(launched)], 'wrong dynamic launch identity')
            launched.append(key)
        elif line.startswith(b'NATIVE VM exec '):
            require(line == b'NATIVE VM exec slot=2 generation=3' and
                    owner == [207, 208] and retired and not executed,
                    'replacement outside checked image stage')
            executed = True
        elif line.startswith(b'NATIVE VM thread '):
            match = re.fullmatch(rb'NATIVE VM thread slot=2 tid=(\d+)', line)
            require(match is not None and owner == [207, 208, 209] and not helper_checked,
                    'thread outside published helper')
            tid = int(match[1])
            require(tid > 0 and tid not in tids and len(tids) < 3, 'invalid or reused live TID')
            needed = set(HELPER_TOUCHES[:2] if not tids else HELPER_TOUCHES)
            require(needed <= touches, 'thread admitted before its stack and TLS were committed')
            tids.add(tid)
        elif line.startswith(b'NATIVE VM fault '):
            match = re.fullmatch(rb'NATIVE VM fault slot=2 page=([0-9a-f]+)', line)
            require(match is not None and owner == [207, 208, 209] and not helper_checked,
                    'helper fault outside published image')
            page = int(match[1], 16)
            require(page in HELPER_TOUCHES and page not in touches, 'unexpected helper memory fault')
            touches.add(page)
        elif line.startswith(b'NATIVE terminal '):
            match = re.fullmatch(rb'NATIVE terminal slot=(\d+) generation=(\d+) kind=1 detail=0', line)
            require(match is not None and owner == [207, 208, 209], 'unexpected runtime terminal')
            key = tuple(map(int, match.groups()))
            require(key in launched and key not in terminal and (key != (2, 3) or helper_checked),
                    'stale or premature helper terminal')
            terminal.add(key)
        elif line.startswith(b'NATIVE VM release '):
            match = re.fullmatch(rb'NATIVE VM release slot=(\d+) free=(\d+)', line)
            require(match is not None, 'invalid runtime release')
            slot, free = map(int, match.groups())
            require(0 <= free <= pool, 'runtime release outside physical capacity')
            if owner == [207, 208]:
                require(slot == 2 and not retired and not executed and free < pool,
                        'invalid image retirement')
                retired = True
            else:
                require(owner == [207, 208, 209], 'release outside live helpers')
                key = next((key for key in launched if key[0] == slot), None)
                require(key in terminal and key not in released, 'release before valid terminal')
                require(free == pool if len(released) == 5 else free < pool,
                        'runtime frames not fully reclaimed')
                released.add(key)
        elif line.startswith((b'NATIVE VM ', b'NATIVE fault ')):
            raise RuntimeError('unexpected runtime memory or authority event')
        elif line == b'AETHER DESKTOP VM PASS':
            require(not finished and owner == [207, 208, 209, 210] and
                    released == set(RUNTIME_LAUNCHES) and len(tids) == 3 and helper_checked,
                    'incomplete runtime completion')
            finished = True
    if complete and not finished:
        raise RuntimeError('missing VM completion')
    return finished


def observe_runtime(data, complete=False):
    """Require the native file, pressure and musl lifecycle in their live phases."""
    if b'PANIC' in data or b'kernel trap' in data or len(data) > LIMIT:
        raise RuntimeError('guest failed or exceeded output bound')
    lines = data[:data.rfind(b'\n') + 1].splitlines()
    pool = None
    limits = None
    admitted = {}
    launch = False
    phase = 0
    observations = {1: [], 2: [], 6: []}
    pressure = False
    old_terminal = False
    old_released = False
    image_released = False
    image_admitted = False
    executed = False
    tids = set()
    faults = set()
    final_terminal = False
    final_released = False
    finished = False

    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    for line in lines:
        if line.startswith(b'NATIVE VM pool '):
            match = re.fullmatch(rb'NATIVE VM pool pages=(\d+) ranges=(\d+)', line)
            require(match is not None and pool is None, 'invalid runtime pool')
            pool = int(match[1])
            require(pool > 2048 and int(match[2]) > 0, 'insufficient runtime pool')
        elif line.startswith(b'NATIVE VM limits '):
            match = re.fullmatch(rb'NATIVE VM limits processes=(\d+) threads=(\d+)', line)
            require(match is not None and pool is not None and limits is None and not admitted,
                    'invalid runtime limits')
            limits = tuple(map(int, match.groups()))
            require(limits[0] >= 7 and limits[1] >= 3, 'insufficient runtime capacity')
        elif line.startswith(b'NATIVE MEMORY admitted '):
            match = re.fullmatch(rb'NATIVE MEMORY admitted slot=(\d+) generation=1 used=(\d+) remaining=(\d+)', line)
            require(match is not None and limits is not None, 'invalid runtime admission')
            slot, used, free = map(int, match.groups())
            require(0 < used <= pool and 0 <= free <= pool - used, 'invalid admission accounting')
            if not launch:
                require(slot in (1, 2) and slot not in admitted and
                        (slot == 1 or 1 in admitted), 'unexpected initial runtime admission')
                if slot == 2:
                    require(used == 18, 'wrong original image budget')
                admitted[slot] = used
            else:
                require(slot == 2 and phase == 3 and image_released and not image_admitted and
                        used > 18 and free == pool - used, 'invalid replacement admission')
                image_admitted = True
        elif line.startswith(b'NATIVE VM launch '):
            require(line == b'NATIVE VM launch slot=2 generation=1' and
                    set(admitted) == {1, 2} and not launch, 'unexpected runtime launch')
            launch = True
        elif line.startswith(b'NATIVE observation '):
            match = re.fullmatch(rb'NATIVE observation slot=([126]) generation=(\d+) offset=(\d+) byte=(\d+)', line)
            require(match is not None, 'invalid runtime observation')
            slot, generation, offset, value = map(int, match.groups())
            prior = observations[slot]
            require(generation == (0 if slot == 6 else 1) and offset == 8 * len(prior),
                    'stale or duplicate runtime observation')
            if slot == 6:
                require(launch and value == 211 + phase and phase < 5,
                        'unexpected supervisor runtime stage')
                if phase == 0:
                    require(observations[1] == [150, 152], 'filesystem or pressure checkpoint missing')
                elif phase == 1:
                    require(pressure, 'pressure refusal missing')
                elif phase == 2:
                    require(observations[2] == [153] and observations[1] == [150, 152, 154] and
                            old_terminal and old_released, 'failed exec did not preserve and release peers')
                elif phase == 3:
                    require(image_released and image_admitted and executed, 'replacement incomplete')
                else:
                    require(final_terminal and final_released and observations[2] == [153, 151],
                            'musl workload not reclaimed')
                phase += 1
            elif slot == 1:
                require(launch and (value, phase, len(prior)) in
                        ((150, 0, 0), (152, 0, 1), (154, 2, 2)),
                        'unexpected filesystem or pressure witness')
                if value == 154:
                    require(observations[2] == [153], 'old image survival missing')
            else:
                if value == 153:
                    require(phase == 2 and not prior, 'original image survival outside refused exec')
                else:
                    require(value == 151 and phase == 4 and prior == [153] and
                            len(tids) == 7 and faults, 'musl lifecycle incomplete')
            prior.append(value)
        elif line.startswith(b'NATIVE VM pressure '):
            require(line == b'NATIVE VM pressure free=0 deferred=0 copies=0' and
                    phase == 1 and not pressure, 'invalid pressure refusal')
            pressure = True
        elif line.startswith(b'NATIVE VM exec '):
            require(line == b'NATIVE VM exec slot=2 generation=1' and phase == 3 and
                    image_released and image_admitted and not executed,
                    'replacement outside recovery phase')
            executed = True
        elif line.startswith(b'NATIVE VM fault '):
            match = re.fullmatch(rb'NATIVE VM fault slot=2 page=([0-9a-f]+)', line)
            require(match is not None and phase == 4 and observations[2] == [153],
                    'fault outside published musl image')
            page = int(match[1], 16)
            require(page >= 0x10000000 and page % 4096 == 0,
                    'unexpected musl fault address')
            # Reused anonymous mappings may fault at the same address again.
            faults.add(page)
        elif line.startswith(b'NATIVE VM thread '):
            match = re.fullmatch(rb'NATIVE VM thread slot=2 tid=(\d+)', line)
            require(match is not None and phase == 4 and observations[2] == [153] and faults,
                    'thread outside published musl image')
            tid = int(match[1])
            require(tid > 0 and tid not in tids and len(tids) < 7, 'invalid or reused musl TID')
            tids.add(tid)
        elif line.startswith(b'NATIVE terminal '):
            match = re.fullmatch(rb'NATIVE terminal slot=([12]) generation=1 kind=1 detail=0', line)
            require(match is not None, 'unexpected runtime terminal')
            if int(match[1]) == 1:
                require(phase == 2 and observations[1] == [150, 152, 154] and not old_terminal,
                        'premature pressure peer exit')
                old_terminal = True
            else:
                require(phase == 4 and observations[2] == [153, 151] and not final_terminal,
                        'premature musl exit')
                final_terminal = True
        elif line.startswith(b'NATIVE VM release '):
            match = re.fullmatch(rb'NATIVE VM release slot=([12]) free=(\d+)', line)
            require(match is not None, 'invalid runtime release')
            slot, free = map(int, match.groups())
            if slot == 1:
                require(phase == 2 and old_terminal and not old_released and
                        free == pool - admitted[2], 'pressure peer did not return its frames')
                old_released = True
            elif phase == 3:
                require(old_released and not image_released and free == pool,
                        'original image did not return all frames')
                image_released = True
            else:
                require(phase == 4 and final_terminal and not final_released and free == pool,
                        'musl image did not return all frames')
                final_released = True
        elif line.startswith((b'NATIVE VM ', b'NATIVE fault ', b'NATIVE observation ',
                              b'AETHER DESKTOP ')):
            require(line == b'AETHER DESKTOP RUNTIME PASS' and phase == 5 and not finished,
                    'unexpected runtime event or incomplete completion')
            finished = True
    if complete and not finished:
        raise RuntimeError('missing runtime completion')
    return finished


def validate(directory, expected, role=None, *, installed=False):
    directory = folder(directory)
    if re.fullmatch('[0-9a-f]{64}', expected) is None:
        raise ValueError('reviewed digest must be 64 lowercase hexadecimal digits')
    manifest = directory / 'candidate.json'
    if manifest.stat().st_size > 1024 * 1024 or digest(manifest) != expected:
        raise ValueError('candidate digest changed')
    record = json.loads(manifest.read_text())
    if (record.get('version') != 2 or type(record.get('ram_mib')) is not int or
            record['ram_mib'] not in (256, 512) or
            set(record.get('files', {})) != set(ARTIFACTS)):
        raise ValueError('unknown candidate format')
    if record['sources'] != source_hashes() or record['tools'] != versions():
        raise ValueError('candidate source or tools changed')
    for name in ARTIFACTS:
        if digest(directory / name) != record['files'][name]:
            raise ValueError('candidate artifact changed: ' + name)
    if record['files']['code.fd'] != LOCK['firmware']['code']['unpacked_sha256'] or \
       record['files']['vars-seed.fd'] != LOCK['firmware']['vars']['unpacked_sha256']:
        raise ValueError('candidate firmware differs from dependency lock')
    if type(record.get('runtime', False)) is not bool:
        raise ValueError('invalid runtime selection')
    if record.get('role') != role or (role and (record['ram_mib'] != 512 or record['runtime'])):
        raise ValueError('candidate role mismatch')
    if record.get('installed_probe', False) is not installed:
        raise ValueError('candidate installed profile mismatch')
    return record


def boot(directory, expected, *, role=None, installed=False):
    directory = folder(directory)
    record = validate(directory, expected, role, installed=installed)
    seconds = guest_seconds(role, installed)
    observer = observe_runtime if record.get('runtime', False) else observe
    if role:
        from desktop_vm import persistent
        from functools import partial
        observer = partial(persistent.observe, role)
    serial = directory / 'serial.log'
    log = directory / 'qemu.log'
    variables = directory / 'vars.fd'
    for path in (serial, log, variables):
        if path.exists() or path.is_symlink():
            raise ValueError('boot output already exists: ' + str(path))
    # Consume even failed launches. A later reviewed candidate needs fresh output.
    with (directory / 'attempt.json').open('x') as stream:
        started = time.time_ns()
        steady = time.monotonic_ns()
        json.dump({'sha256': expected, 'started_unix_ns': started}, stream)

    # Wall time includes host sleep. Never let a clock gap admit a late
    # package export or advance from a timed-out seed to the cold reader.
    packaged = role in ('package-seed', 'package-cold', 'services', 'stock-services')
    limit = seconds * 10**9

    def expired(wall_ns, monotonic_ns):
        return not (0 <= wall_ns - started < limit and 0 <= monotonic_ns - steady < limit)

    shutil.copyfile(directory / 'vars-seed.fd', variables)
    command = ['qemu-system-x86_64', '-machine', 'pc-q35-11.1', '-accel', 'tcg',
               '-cpu', 'qemu64', '-smp', '1', '-m', str(record['ram_mib']) + 'M',
               '-drive', 'if=pflash,format=raw,readonly=on,file=' + str(directory / 'code.fd'),
               '-drive', 'if=pflash,format=raw,file=' + str(variables),
               '-cdrom', str(directory / 'install/aether.iso'), '-boot', 'd',
               '-object', 'rng-random,id=random,filename=/dev/urandom',
               '-device', 'virtio-rng-pci,rng=random,disable-modern=on,max-bytes=1048576,period=1000',
               '-rtc', 'base=2026-01-01T00:00:00,clock=vm',
               '-nic', 'none', '-vga', 'std', '-serial', 'file:' + str(serial),
               '-monitor', 'none', '-display', 'none', '-no-reboot', '-no-shutdown']
    if role:
        command[command.index('-rtc') + 1] = 'base=2026-10-06T12:34:00,clock=vm'
        command += ['-drive', 'if=none,id=work,format=raw,cache=writeback,file=' +
                    str(directory.parent / 'native-namespace.raw'),
                    '-device', 'virtio-blk-pci,drive=work,disable-modern=on']
    (directory / 'command.json').write_bytes(packed(command))
    outcome = 'failed'
    try:
        with log.open('xb') as stream:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            try:
                deadline = time.monotonic() + seconds
                while True:
                    if serial.exists() and serial.stat().st_size > LIMIT:
                        raise RuntimeError('guest serial exceeded output bound')
                    data = serial.read_bytes() if serial.exists() else b''
                    if packaged and expired(time.time_ns(), time.monotonic_ns()):
                        raise TimeoutError(f'guest exceeded {seconds} seconds')
                    if observer(data):
                        break
                    if log.stat().st_size > LIMIT:
                        raise RuntimeError('QEMU diagnostics exceeded output bound')
                    if process.poll() is not None:
                        raise RuntimeError('QEMU exited before completion')
                    if not packaged and time.monotonic() >= deadline:
                        raise TimeoutError(f'guest exceeded {seconds} seconds')
                    time.sleep(0.1)
            finally:
                stop(process)
        if log.stat().st_size > LIMIT:
            raise RuntimeError('QEMU diagnostics exceeded output bound')
        if serial.stat().st_size > LIMIT:
            raise RuntimeError('guest serial exceeded output bound')
        observer(serial.read_bytes(), complete=True)
        outcome = 'pass'
    finally:
        finished = time.time_ns()
        result = {'outcome': outcome, 'sha256': expected, 'ram_mib': record['ram_mib'],
                  'serial_sha256': digest(serial) if serial.is_file() else None,
                  'finished_unix_ns': finished}
        if packaged:
            end = time.monotonic_ns()
            result.update(elapsed_wall_ns=finished - started, elapsed_monotonic_ns=end - steady)
            if expired(finished, end):
                result['outcome'] = 'failed'
        (directory / 'result.json').write_bytes(packed(result))
    if result['outcome'] != 'pass':
        raise TimeoutError(f'guest exceeded {seconds} seconds')
    print('PASS desktop VM observations, QEMU stopped and reaped')


def read_result(directory, ram_mib):
    directory = folder(directory)
    manifest = directory / 'candidate.json'
    raw = manifest.read_bytes()
    if len(raw) > 1024 * 1024:
        raise ValueError('candidate manifest exceeds bound')
    record = json.loads(raw)
    result = json.loads((directory / 'result.json').read_text())
    attempt = json.loads((directory / 'attempt.json').read_text())
    identity = hashlib.sha256(raw).hexdigest()
    if (record.get('version') != 2 or record.get('ram_mib') != ram_mib or
            result.get('ram_mib') != ram_mib or result.get('outcome') != 'pass' or
            result.get('sha256') != identity or attempt.get('sha256') != identity):
        raise ValueError('comparison requires two successful sealed RAM candidates')
    if set(record.get('files', {})) != set(ARTIFACTS):
        raise ValueError('unknown candidate artifacts')
    for name in ARTIFACTS:
        if digest(directory / name) != record['files'][name]:
            raise ValueError('comparison artifact changed: ' + name)
    serial = directory / 'serial.log'
    if serial.stat().st_size > LIMIT or digest(serial) != result.get('serial_sha256'):
        raise ValueError('comparison serial evidence changed')
    data = serial.read_bytes()
    if type(record.get('runtime', False)) is not bool:
        raise ValueError('invalid runtime selection')
    if record.get('role') is not None:
        raise ValueError('persistent roles require the pool oracle')
    observer = observe_runtime if record.get('runtime', False) else observe
    observer(data, complete=True)
    return record, data


def compare(small, large):
    first, first_data = read_result(small, 256)
    second, second_data = read_result(large, 512)
    if first['sources'] != second['sources'] or first['tools'] != second['tools']:
        raise ValueError('RAM comparison needs matching source and tools')
    for name in ('install/bin/aether', 'native-c.bin', 'code.fd', 'vars-seed.fd'):
        if first['files'][name] != second['files'][name]:
            raise ValueError('RAM comparison needs matching kernel, probe and firmware')
    pools = [int(re.search(rb'NATIVE VM pool pages=(\d+) ranges=\d+\n', data)[1])
             for data in (first_data, second_data)]
    if first.get('runtime', False) != second.get('runtime', False):
        raise ValueError('RAM comparison needs matching runtime modes')
    if not first.get('runtime', False) and pools[1] <= 43520:
        raise ValueError('larger guest did not exceed the former memory ceiling')
    counts = [tuple(map(int, re.search(rb'NATIVE VM limits processes=(\d+) threads=(\d+)', data).groups()))
              for data in (first_data, second_data)]
    if counts[1][0] <= counts[0][0]:
        raise ValueError('larger guest did not increase the process budget')
    if counts[1][1] < counts[0][1]:
        raise ValueError('larger guest reduced the per-application worker budget')
    if pools[1] <= pools[0]:
        raise ValueError('larger guest did not provide more application pages')
    print('PASS RAM capacity increased from ' + str(pools[0]) + ' to ' + str(pools[1]) +
          ' pages and process budget from ' + str(counts[0][0]) + ' to ' + str(counts[1][0]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare', type=Path, metavar='NEW_DIR')
    mode.add_argument('--prepare-pool', type=Path, metavar='NEW_DIR')
    mode.add_argument('--boot-pool', type=Path, metavar='DIR')
    mode.add_argument('--boot-stock-pool', type=Path, metavar='DIR')
    parser.add_argument('--deps', type=Path, help='retained Aether .deps for --prepare-pool')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--package-check', action='store_true', help='cold package verification only')
    selection.add_argument('--stock-pair', type=Path, metavar='INPUTS', help='pinned stock engine and supervisor directory')
    selection.add_argument('--joint', action='store_true', help='cold manager forks the installed module')
    parser.add_argument('--package-pins', nargs=2, metavar=('ORIGINS_SHA256', 'RECEIPT_SHA256'))
    parser.add_argument('--desktop-prefix', type=Path, help='staged /usr/local for installed pool guests')
    parser.add_argument('--writer', type=Path, help='reuse a separately linked desktop writer ELF')
    parser.add_argument('--writer-sha256', help='expected SHA-256 of that writer ELF')
    mode.add_argument('--boot', type=Path, metavar='DIR')
    mode.add_argument('--compare', type=Path, nargs=2, metavar=('SMALL_DIR', 'LARGE_DIR'))
    parser.add_argument('--ram-mib', type=int, choices=(256, 512),
                        help='guest RAM sealed into a new prepared candidate')
    parser.add_argument('--runtime-sdk', type=Path,
                        help='pinned runtime SDK, preparation only')
    parser.add_argument('--sha256', help='independently reviewed candidate.json digest')
    args = parser.parse_args()
    if args.stock_pair and (not args.prepare_pool or args.desktop_prefix or args.writer or args.package_pins):
        parser.error('--stock-pair requires isolated --prepare-pool')
    if bool(args.boot or args.boot_pool or args.boot_stock_pool) != bool(args.sha256):
        parser.error('--sha256 is required only with --boot, --boot-pool or --boot-stock-pool')
    if bool(args.prepare) != (args.ram_mib is not None):
        parser.error('--ram-mib is required only with --prepare')
    if args.runtime_sdk is not None and not args.prepare:
        parser.error('--runtime-sdk is permitted only with --prepare')
    if bool(args.prepare_pool) != bool(args.deps):
        parser.error('--deps is required only with --prepare-pool')
    if args.package_check and (not args.package_pins or args.writer):
        parser.error('--package-check requires --package-pins and fresh engines')
    if args.package_pins and not (args.prepare_pool and (args.joint or args.package_check)
                                  and args.desktop_prefix):
        parser.error('--package-pins requires --joint or --package-check and staged pkg-mgr root')
    if args.joint and not args.desktop_prefix:
        parser.error('--joint requires --desktop-prefix')
    if args.desktop_prefix and not args.prepare_pool:
        parser.error('--desktop-prefix requires --prepare-pool')
    if bool(args.writer) != bool(args.writer_sha256) or (args.writer and not args.desktop_prefix):
        parser.error('supply --writer and --writer-sha256 together with --desktop-prefix')
    if args.prepare_pool:
        prepare_pool(args.prepare_pool, args.deps, args.desktop_prefix, args.writer,
                     args.writer_sha256, joint=args.joint, package_pins=args.package_pins,
                     package_check=args.package_check, stock_pair=args.stock_pair)
    elif args.boot_stock_pool:
        boot_pool(args.boot_stock_pool, args.sha256, stock_pair=True)
    elif args.boot_pool:
        boot_pool(args.boot_pool, args.sha256)
    elif args.prepare:
        if args.runtime_sdk is None:
            prepare(args.prepare, args.ram_mib)
        else:
            prepare(args.prepare, args.ram_mib, args.runtime_sdk)
    elif args.boot:
        boot(args.boot, args.sha256)
    else:
        compare(*args.compare)


if __name__ == '__main__':
    main()
