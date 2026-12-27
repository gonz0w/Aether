# SPDX-License-Identifier: BSD-2-Clause
"""Offline inputs for a personal desktop VM. Preparation never boots QEMU."""
import contextlib
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'sys-init/scripts')]
import check_desktop_vm as vm
from desktop_vm import persistent as pool
from openzfs_namespace import FIXTURE_SHA256

BOOT = ('code.fd', 'vars-seed.fd', 'install/aether.iso')


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def verify_map(kernel, peer):
    """Bound the high-half load span and require one read-only owner copy."""
    data = kernel.read_bytes()
    check(data[:6] == b'\x7fELF\x02\x01', 'invalid kernel')
    offset, = struct.unpack_from('<Q', data, 32)
    size, count = struct.unpack_from('<HH', data, 54)
    base = 0xffffffff80000000
    copies = end = 0
    for index in range(count):
        kind, flags, pos, va, _, length, memory, _ = struct.unpack_from(
            '<II6Q', data, offset + index * size)
        if kind != 1:
            continue
        check(base <= va and length <= memory and pos + length <= len(data),
              'invalid kernel load range')
        end = max(end, va + memory - base)
        hits = data[pos:pos + length].count(peer)
        check(not hits or flags == 4, 'owner must be read-only')
        copies += hits
    check(0 < end <= 64 << 20 and copies == 1, 'kernel or owner does not fit')
    return end


def compiler_flags(magic):
    # Only select profiles from the digest-checked system input.
    if magic == b'AENFS018':
        return ('native-development-make', 'native-development-cc')
    check(magic == b'AENFS014', 'unsupported personal VM system profile')
    return ()


def network_flags(peer_pin, slate):
    if slate:
        check(peer_pin is not None, 'network Slate requires an explicit private peer')
        return ('native-desktop-network', 'native-network-slate')
    return ('native-desktop-network',) if peer_pin is not None else ()


def prepare(args):
    kit = args.directory
    vm.verify()
    before, tools = vm.source_hashes(), vm.versions()
    inputs = {name: vm.digest(getattr(args, name)) for name in ('seed', 'system', 'peer')}
    check(hashlib.sha256(vm.packed(inputs)).hexdigest() == args.sha256,
          'desktop input set differs from the reviewed digest')
    check(vm.digest(args.fixture) == FIXTURE_SHA256, 'unexpected OpenZFS archive')
    peer_pin = getattr(args, 'private_peer_sha256', None)
    network = network_flags(peer_pin, getattr(args, 'network_slate', False))
    if peer_pin is not None:
        from personal_vm_network import verify_peer
        with args.system.open('rb') as system:
            check('native-development-cc' in compiler_flags(system.read(8)),
                  'networking requires the compiler desktop')
        verify_peer({'private_peer': peer_pin}, peer_pin)
    kit.mkdir(mode=0o700)
    seed, cold = kit / 'seed', kit / 'cold'
    seed.mkdir()
    cold.mkdir()
    shutil.copyfile(args.fixture, kit / 'fixture.tar.gz')
    for key, dest in [('seed', seed / 'native-c.bin'), ('system', cold / 'native-c.bin'),
                      ('peer', cold / 'owner.bin')]:
        shutil.copyfile(getattr(args, key), dest)
        check(vm.digest(dest) == inputs[key], 'input changed during copy')
    env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(kit / 'cache'),
               ZIG_GLOBAL_CACHE_DIR=str(kit / 'global-cache'))
    with contextlib.redirect_stdout(sys.stderr):
        writer = vm.compile_guest(seed, 512, before, tools, env, False,
                                  role='package-seed', installed=True)
    flags = (*importlib.import_module('build-persistent-zsh').KERNEL_FLAGS,
             'native-package-import', 'native-package-hash', 'native-package-query',
             'native-development', 'native-development-terminal', 'native-interactive',
             'native-personal-vm')
    with (cold / 'native-c.bin').open('rb') as system:
        flags += compiler_flags(system.read(8))
    flags += network
    vm.run_build(['zig', 'build', '-j2', '--prefix', str(cold / 'install'), '-Dsmp=false',
                  f'-Dnative-c-image={cold / "native-c.bin"}',
                  f'-Dnative-visible-owner={cold / "owner.bin"}',
                  *['-D' + flag + '=true' for flag in flags]], cold, 'kernel-build', env)
    span = verify_map(cold / 'install/bin/aether', (cold / 'owner.bin').read_bytes())
    for name in ('code.fd', 'vars-seed.fd'):
        shutil.copyfile(seed / name, cold / name)
    record = dict(version=2, ram_mib=512, runtime=False, role='visible', installed_probe=False,
                  sources=before, tools=tools, files={k: vm.digest(cold / k) for k in vm.ARTIFACTS})
    (cold / 'candidate.json').write_bytes(vm.packed(record))
    spec = dict(version=1, seed=writer, cold=vm.digest(cold / 'candidate.json'),
                inputs=inputs, mapped=span)
    if peer_pin is not None:
        spec['private_peer'] = peer_pin
    (kit / 'kit.json').write_bytes(vm.packed(spec))
    pin = vm.digest(kit / 'kit.json')
    validate(kit, pin)
    print(pin)


def validate(kit, pin):
    manifest = kit / 'kit.json'
    check(manifest.stat().st_size < 4096 and vm.digest(manifest) == pin, 'wrong kit digest')
    spec = json.loads(manifest.read_bytes())
    check(spec['version'] == 1 and vm.digest(kit / 'fixture.tar.gz') == FIXTURE_SHA256,
          'wrong kit or fixture')
    vm.validate(kit / 'seed', spec['seed'], 'package-seed', installed=True)
    desktop = vm.validate(kit / 'cold', spec['cold'], 'visible')
    boot = {name: desktop['files'][name] for name in BOOT}
    if 'private_peer' in spec:
        boot['private_peer'] = spec['private_peer']
    return spec['seed'], boot
