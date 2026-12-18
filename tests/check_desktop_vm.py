#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Prepare a desktop VM candidate, then boot its reviewed digest once.

The prepare step builds only. The boot step consumes the candidate before
launching diskless, offline QEMU. Keep candidate.json and logs as evidence.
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
# The fixed probe emits eight-byte records after each checked stage. Kernel
# diagnostics independently bind demand-zero handling and final reclamation.
OBSERVATIONS = [b'NATIVE observation slot=1 generation=1 offset=' + str(i * 8).encode() +
                b' byte=' + str(101 + i).encode() for i in range(4)]
OBSERVATIONS += [b'NATIVE observation slot=6 generation=0 offset=0 byte=201']
MARKERS = (b'NATIVE VM fault slot=1 page=7fff000',
           b'NATIVE VM fault slot=1 page=7810000', *OBSERVATIONS[:4],
           b'NATIVE VM denied slot=1 address=780ffff',
           b'NATIVE fault vector=14 rip=', b'NATIVE VM release slot=1 free=8064',
           OBSERVATIONS[4], b'AETHER DESKTOP VM PASS')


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
    names += ['tests/check_desktop_vm.py']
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


def prepare(directory):
    directory = folder(directory)
    directory.mkdir()  # Fresh output only, preserve previous attempts.
    verify()
    tools = versions()
    before = source_hashes()
    env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(directory / 'cache'),
               ZIG_GLOBAL_CACHE_DIR=str(directory / 'global-cache'))
    run_build([sys.executable, '-B', str(ROOT / 'tests/desktop_vm/build.py'),
               str(directory / 'native-c.bin')], directory, 'probe-build', env)
    command = ['zig', 'build', '-j2', '--prefix', str(directory / 'install'),
               '-Dsmp=false', '-Dnative-c-image=' + str(directory / 'native-c.bin')]
    command += ['-Dnative-' + flag + '=true' for flag in FLAGS]
    run_build(command, directory, 'kernel-build', env)
    shutil.copyfile(DEPS / 'firmware/code.fd', directory / 'code.fd')
    shutil.copyfile(DEPS / 'firmware/vars.fd', directory / 'vars-seed.fd')
    if digest(directory / 'code.fd') != LOCK['firmware']['code']['unpacked_sha256'] or \
       digest(directory / 'vars-seed.fd') != LOCK['firmware']['vars']['unpacked_sha256']:
        raise ValueError('firmware differs from dependency lock')
    if source_hashes() != before:
        raise ValueError('source changed during candidate preparation')
    record = {'version': 1, 'sources': before, 'tools': tools,
              'files': {name: digest(directory / name) for name in ARTIFACTS}}
    raw = packed(record)
    (directory / 'candidate.json').write_bytes(raw)
    print('Prepared candidate ' + hashlib.sha256(raw).hexdigest())
    print(directory / 'candidate.json')


def observe(data, complete=False):
    if b'PANIC' in data or b'kernel trap' in data:
        raise RuntimeError('guest reported a panic or kernel trap')
    if len(data) > LIMIT:
        raise RuntimeError('guest serial exceeded output bound')
    lines = data[:data.rfind(b'\n') + 1]
    observed = re.findall(rb'NATIVE observation [^\n]*', lines)
    if observed != OBSERVATIONS[:len(observed)]:
        raise RuntimeError('unexpected probe stage or failed assertion')
    vm = re.findall(rb'NATIVE VM [^\n]*', lines)
    expected_vm = [marker for marker in MARKERS if marker.startswith(b'NATIVE VM ')]
    if vm != expected_vm[:len(vm)]:
        raise RuntimeError('unexpected VM fault or reclamation observation')
    faults = re.findall(rb'NATIVE fault [^\n]*', lines)
    if len(faults) > 1 or any(re.fullmatch(rb'NATIVE fault vector=14 rip=[0-9a-f]+ error=4',
                                        fault) is None for fault in faults):
        raise RuntimeError('unexpected user fault')
    position = 0
    for marker in MARKERS:
        index = data.find(marker, position)
        if index < 0:
            if complete:
                raise RuntimeError('missing ordered observation ' + marker.decode())
            return False
        if data.count(marker) != 1:
            raise RuntimeError('duplicate observation ' + marker.decode())
        position = index + len(marker)
    return True


def boot(directory, expected):
    directory = folder(directory)
    if re.fullmatch('[0-9a-f]{64}', expected) is None:
        raise ValueError('reviewed digest must be 64 lowercase hexadecimal digits')
    manifest = directory / 'candidate.json'
    if manifest.stat().st_size > 1024 * 1024 or digest(manifest) != expected:
        raise ValueError('candidate digest changed')
    record = json.loads(manifest.read_text())
    if record.get('version') != 1 or set(record.get('files', {})) != set(ARTIFACTS):
        raise ValueError('unknown candidate format')
    if record['sources'] != source_hashes() or record['tools'] != versions():
        raise ValueError('candidate source or tools changed')
    for name in ARTIFACTS:
        if digest(directory / name) != record['files'][name]:
            raise ValueError('candidate artifact changed: ' + name)
    if record['files']['code.fd'] != LOCK['firmware']['code']['unpacked_sha256'] or \
       record['files']['vars-seed.fd'] != LOCK['firmware']['vars']['unpacked_sha256']:
        raise ValueError('candidate firmware differs from dependency lock')
    serial = directory / 'serial.log'
    log = directory / 'qemu.log'
    variables = directory / 'vars.fd'
    for path in (serial, log, variables):
        if path.exists() or path.is_symlink():
            raise ValueError('boot output already exists: ' + str(path))
    # Consume even failed launches. A later reviewed candidate needs fresh output.
    with (directory / 'attempt.json').open('x') as stream:
        json.dump({'sha256': expected, 'started_unix_ns': time.time_ns()}, stream)
    shutil.copyfile(directory / 'vars-seed.fd', variables)
    command = ['qemu-system-x86_64', '-machine', 'pc-q35-11.1', '-accel', 'tcg',
               '-cpu', 'qemu64', '-smp', '1', '-m', '256M',
               '-drive', 'if=pflash,format=raw,readonly=on,file=' + str(directory / 'code.fd'),
               '-drive', 'if=pflash,format=raw,file=' + str(variables),
               '-cdrom', str(directory / 'install/aether.iso'), '-boot', 'd',
               '-object', 'rng-random,id=random,filename=/dev/urandom',
               '-device', 'virtio-rng-pci,rng=random,disable-modern=on,max-bytes=1048576,period=1000',
               '-rtc', 'base=2026-01-01T00:00:00,clock=vm',
               '-nic', 'none', '-vga', 'std', '-serial', 'file:' + str(serial),
               '-monitor', 'none', '-display', 'none', '-no-reboot', '-no-shutdown']
    (directory / 'command.json').write_bytes(packed(command))
    outcome = 'failed'
    try:
        with log.open('xb') as stream:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            try:
                deadline = time.monotonic() + 60
                while True:
                    if serial.exists() and serial.stat().st_size > LIMIT:
                        raise RuntimeError('guest serial exceeded output bound')
                    data = serial.read_bytes() if serial.exists() else b''
                    if observe(data):
                        break
                    if log.stat().st_size > LIMIT:
                        raise RuntimeError('QEMU diagnostics exceeded output bound')
                    if process.poll() is not None:
                        raise RuntimeError('QEMU exited before completion')
                    if time.monotonic() >= deadline:
                        raise TimeoutError('guest exceeded 60 seconds')
                    time.sleep(0.1)
            finally:
                stop(process)
        if log.stat().st_size > LIMIT:
            raise RuntimeError('QEMU diagnostics exceeded output bound')
        if serial.stat().st_size > LIMIT:
            raise RuntimeError('guest serial exceeded output bound')
        observe(serial.read_bytes(), complete=True)
        outcome = 'pass'
    finally:
        (directory / 'result.json').write_bytes(packed({'outcome': outcome,
            'sha256': expected, 'finished_unix_ns': time.time_ns()}))
    print('PASS desktop VM observations, QEMU stopped and reaped')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare', type=Path, metavar='NEW_DIR')
    mode.add_argument('--boot', type=Path, metavar='DIR')
    parser.add_argument('--sha256', help='independently reviewed candidate.json digest')
    args = parser.parse_args()
    if bool(args.boot) != bool(args.sha256):
        parser.error('--sha256 is required only with --boot')
    if args.prepare:
        prepare(args.prepare)
    else:
        boot(args.boot, args.sha256)


if __name__ == '__main__':
    main()
