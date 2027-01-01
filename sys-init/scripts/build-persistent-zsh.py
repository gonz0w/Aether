#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build one offline persistent serial Zsh ISO from the selected sealed inputs."""

import argparse
import hashlib
import json
import rescue_set as suite
import rescue_tr as tr_module
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import struct
import subprocess
import sys

from bounded_tools import run_tool
import hash_leaf_payload
import mawk_leaf_payload
import package_import_payload
import package_query_payload
import serial_boot

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = 'aether-persistent-zsh-image-v1'
MAX_MEMBER = 16 * 1024 * 1024
SOURCE_ARTIFACT_LOCK = Path(__file__).with_name('r1-zsh-artifacts.json')
# The accepted #170 seal manifests identify all inputs and notices for each role.
PROFILES = {
    'seed': {
        'app': 'b080dfebc25ec679b38f370b00b2bd8ad289cee48fa701d7b01c6ee09236f843',
        'engine': '4274a6fbfb804827406e45d00fca2f841047c3d05d59370c27dad69cbe8a1a99',
        'envelope': '84e5232e2547958897d1b6639c43ac3df5da099cbc003b39c5d2660b5a90681e',
        'magic': b'AENFS006',
        'owner_limit': 81920,
    },
    'note': {
        'app': '8a37bf1f30cb3d3c627e1ef972b58ea65ac22dae553dda1a6e79ad2494cbe376',
        'engine': 'c7b28c36df45d3598fb6eaf7e2aebc6c2875d489aea0e3e7cc3a67eb1731e623',
        'envelope': 'dd531b981dbc484a97668dd0d955295c760a161f9900005a1a38182dc3b989dd',
        'magic': b'AENFS007',
        'owner_limit': 90112,
    },
}
DEVELOPMENT = ('development', 'development-make', 'development-disk', 'development-choices', 'development-cc')
PROFILES['development-choices'] = dict(magic=b'AENFS019', owner_limit=package_import_payload.OWNER_CODE_CAP)
PROFILES['development-disk'] = dict(magic=b'AENFS016', owner_limit=package_import_payload.OWNER_CODE_CAP)
PROFILES['development-cc'] = dict(magic=b'AENFS018', owner_limit=168 * 1024)
PROFILES['development-make'] = dict(magic=b'AENFS017', owner_limit=package_import_payload.OWNER_CODE_CAP)
PROFILES['development'] = dict(magic=b'AENFS014', owner_limit=package_import_payload.OWNER_CODE_CAP)
for package_role in ("package-seed", "package-cold"):
    PROFILES[package_role] = dict(magic=b"AENFS008", owner_limit=124 * 1024)
for hash_role in ('hash-seed', 'hash-cold'):
    PROFILES[hash_role] = dict(magic=b'AENFS009', owner_limit=124 * 1024)
for query_role in package_query_payload.ROLES:
    PROFILES[query_role] = dict(magic=b'AENFS011', owner_limit=124 * 1024)
for import_role in package_import_payload.ROLES:
    PROFILES[import_role] = dict(magic=b'AENFS012', owner_limit=package_import_payload.OWNER_CODE_CAP)
for mawk_role in ('mawk-seed', 'mawk-cold'):
    PROFILES[mawk_role] = dict(magic=b'AENFS010', owner_limit=124 * 1024)

BOOT_PINS = {
    'limine/BOOTX64.EFI': '17cf42c781afd2d631ca4a06a4f9f6e82af61fc03938180cd1b1d004ecdc7ad2',
    'limine/limine-uefi-cd.bin': 'f2177e5c9fe4fbcbe0ea1e74f14b49c3f7b0fbbc3c50d8d4c2d278ca280de6d6',
    'limine/LICENSE': 'f174b8ff78f6f8982a1fc992668f8486eb8cf598f6938923c22e9bb50f8338a8',
    'firmware/code.fd': '33090cc07675baa5190d9f1e84bf5176b33bcbfa9bacac522961150cdb6dbb2a',
    'firmware/vars.fd': '5d2ac383371b408398accee7ec27c8c09ea5b74a0de0ceea6513388b15be5d1e',
}
KERNEL_FLAGS = (
    'native-memory', 'native-memory-large', 'native-image-large', 'native-backing',
    'native-service-memory', 'native-threads', 'native-thread-pair', 'native-thread-reuse',
    'native-thread-origin', 'native-service-workers', 'native-clock', 'native-entropy',
    'native-rtc', 'native-service-block', 'native-service-cleanup-trace',
    'native-service-channel', 'native-service-channel-wait', 'native-service-activation',
    'native-service-zpl-budget', 'native-process-freeze', 'native-process-copy',
    'native-process-exec', 'native-signal-actions', 'native-signal-public',
    'native-copy-signals', 'native-runner-local', 'native-parent-identity',
    'native-pipeline-capacity', 'native-session-lifecycle', 'native-fs-session',
    'native-fs-session-init', 'native-fs-owner-data', 'native-fs-owner-stack',
    'native-fs-application-profile', 'native-zsh-terminfo', 'native-tty-mode-probe',
    'native-tty-signal-probe', 'native-signal-mask-delivery', 'native-zsh-external',
    'native-signal-suspend', 'native-zsh-file-exec', 'native-zsh-operator',
    'native-zsh-home-redirection',
)
KERNEL_SOURCES = (
    'build.zig', 'rust-toolchain.toml', 'LICENSE', 'boot/limine.conf', 'boot/dependencies.json',
    'scripts/deps.py', 'scripts/image.py', 'scripts/user.py', 'scripts/display.py',
    'scripts/lifecycle.py', 'scripts/smp_supervisor.py', 'user/protection/main.rs',
    'user/protection/linker.ld', 'user/display/main.rs', 'user/lifecycle/main.rs',
    'user/smp_supervisor/main.rs', 'sys-init/scripts/bounded_tools.py',
    'sys-init/scripts/build-persistent-zsh.py',
    'sys-init/scripts/hash_leaf_payload.py', 'pkg-mgr/mk/verify-metadata.sh',
    'sys-init/scripts/package_import_payload.py', 'pkg-mgr/mk/binary.sh',
    'pkg-mgr/mk/state.sh', 'pkg-mgr/mk/check-root.sh', 'pkg-mgr/mk/file-mode.sh',
    'sys-init/scripts/package_query_payload.py', 'sys-init/scripts/mawk_leaf_payload.py', 'pkg-mgr/mk/state-schema.awk',
    'pkg-mgr/mk/state-views.awk', 'pkg-mgr/fixtures/native-bytecount-state/check.sh',
    'pkg-mgr/fixtures/native-bytecount-state/package.tsv',
    'pkg-mgr/fixtures/native-bytecount-state/database.tsv',
)


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, '[ERROR] ' + ascii(message) + '\n')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_member(root, name, maximum=MAX_MEMBER, minimum=1):
    path = root / name
    if path.resolve(strict=True) != path:
        raise ValueError(f'input has a symlink component: {path}')
    before = path.stat()
    if not stat.S_ISREG(before.st_mode) or not minimum <= before.st_size <= maximum:
        raise ValueError(f'input is not a bounded regular file: {path}')
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        raw = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    if len(raw) != before.st_size or any(
        len({getattr(info, key) for info in (before, opened, after, path.stat())}) != 1
        for key in fields
    ):
        raise ValueError(f'input changed during read: {path}')
    return raw


def read_seal(root, expected, selected):
    manifest = read_member(root, 'SHA256SUMS', 65536)
    if digest(manifest) != expected:
        raise ValueError(f'seal does not match the selected role: {root}')
    payloads = {}
    members = set()
    for line in manifest.decode('ascii').splitlines():
        checksum, name = line.split('  ', 1)
        if name in members or not re.fullmatch(r'[A-Za-z0-9._/-]+', name):
            raise ValueError(f'invalid seal member: {name}')
        path = Path(name)
        if path.is_absolute() or '..' in path.parts or path.as_posix() != name:
            raise ValueError(f'invalid seal path: {name}')
        members.add(name)
        raw = read_member(root, name)
        if digest(raw) != checksum:
            raise ValueError(f'seal member changed: {root / name}')
        if name in selected:
            payloads[name] = raw
    actual = {path.relative_to(root).as_posix() for path in root.rglob('*')
              if path.is_symlink() or not path.is_dir()}
    if actual != members | {'SHA256SUMS'} or set(payloads) != selected:
        raise ValueError(f'seal membership does not match: {root}')
    return payloads


def envelope(role, app_root, engine_root):
    profile = PROFILES[role]
    app = read_seal(app_root, profile['app'], {'zsh.elf', 'helper.elf', 'owner.bin'})
    engine = read_seal(engine_root, profile['engine'], {'filesystem.elf'})['filesystem.elf']
    return pack_envelope(role, engine, app, profile['envelope'])


def source_envelope(role, inputs, *, lock_sha256=None, import_pins=None, report=None, removal=None):
    imports = role in package_import_payload.ROLES
    local_lock = role in DEVELOPMENT or imports or role.startswith('query-')
    lock_path = inputs / 'artifacts.json' if local_lock else SOURCE_ARTIFACT_LOCK
    lock_bytes = read_member(lock_path.parent, lock_path.name, 65536)
    if local_lock and (not re.fullmatch('[0-9a-f]{64}', lock_sha256 or '') or digest(lock_bytes) != lock_sha256):
        raise ValueError('source artifact lock differs from its reviewed pin')
    lock = json.loads(lock_bytes)
    if lock.get('schema') != 'aether-r1-source-zsh-v1':
        raise ValueError('invalid R1 source artifact lock')
    role_lock = lock['roles'][role]
    if removal is None and role_lock.get('mode') == 'native-package-removal-v1':
        raise ValueError('removal source requires explicit selection')
    if removal is not None and (role != 'import' or role_lock.get('mode') != 'native-package-removal-v1'
            or role_lock.get('removal_request_sha256') != digest(removal)):
        raise ValueError('removal source mode or request differs')
    names = {'zsh.elf', 'helper.elf', 'owner.bin', 'filesystem.elf'}
    rescue_set = role_lock.get('mode') in suite.MODES
    if rescue_set:
        names.add('rescue.bin')
    if role in DEVELOPMENT:
        names.add('boot-data.bin')
    if role == 'development-choices':
        names.add('make-choices.bin')
    if role.startswith('hash-'):
        names.update(('verify-metadata.sh', 'dirname.elf', 'sha256sum.elf'))
    if role.startswith('mawk-'):
        names.update(('check.sh', 'mawk.elf', 'state-schema.awk', 'state-views.awk',
                      'package.tsv', 'database'))
    if role.startswith('query-'):
        names.update(package_query_payload.NAMES)
    if imports:
        names.update(package_import_payload.NAMES)
    if removal is not None:
        names.add('removal-request.bin')
    if set(role_lock['members']) != names:
        raise ValueError('incomplete R1 source artifact lock')
    payloads = {}
    for name in sorted(names):
        if imports and name in package_import_payload.NAMES:
            member = package_import_payload.NAMES.index(name) + 1
            raw = read_member(inputs, name, maximum=package_import_payload.cap_for(member),
                              minimum=0 if name in ('world', 'dependencies.tsv') else 1)
        else:
            raw = read_member(inputs, name, minimum=0 if role.startswith('query-') and name == 'world' else 1)
        if digest(raw) != role_lock['members'][name]:
            raise ValueError(f'source-built {role} input differs: {name}')
        payloads[name] = raw
    mode = role_lock.get('mode')
    rescue_tools = mode == 'development-rescue-tools'
    tr = mode == tr_module.MODE
    tr_module.check_selection(payloads, tr)
    suite.check_selection(payloads, rescue_set)
    if rescue_set:
        suite.validate(payloads['rescue.bin'], mode if mode in suite.NAMED_MODES else mode == suite.PATH_MODE)
    if (mode == suite.DIRS_MODE) != (digest(payloads['filesystem.elf']) == suite.DIRS_ENGINE):
        raise ValueError('directory rescue filesystem mismatch')
    if (mode == suite.BACKUP_MODE) != (digest(payloads['filesystem.elf']) == suite.BACKUP_ENGINE):
        raise ValueError('backup rescue filesystem mismatch')
    if (mode == suite.SELECT_MODE) != (digest(payloads['filesystem.elf']) == suite.SELECT_ENGINE):
        raise ValueError('selective rescue filesystem mismatch')
    if suite.check_move_engine(mode, digest(payloads['filesystem.elf']), digest(lock_bytes)) and report is not None:
        report['power_recovery'] = True
    if (mode == suite.MOVE_MODE) != (suite.MOVE_BANNER in payloads['owner.bin']):
        raise ValueError('move rescue Owner mismatch')
    if (mode in (suite.SELECT_MODE, suite.MOVE_MODE)) != (suite.SELECT_BANNER in payloads['owner.bin']):
        raise ValueError('selective rescue Owner mismatch')
    if (mode in (suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE)) != (suite.BACKUP_BANNER in payloads['owner.bin']):
        raise ValueError('backup rescue Owner mismatch')
    if (mode in (suite.DIRS_MODE, suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE)) != (suite.DIRS_BANNER in payloads['owner.bin']):
        raise ValueError('directory rescue Owner and selection differ')
    if (mode in (suite.TRANSFORM_MODE, suite.DIRS_MODE, suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE)) != (suite.TRANSFORM_BANNER in payloads['owner.bin']):
        raise ValueError('transform rescue Owner and selection differ')
    if (mode in (suite.INSPECT_MODE, suite.TRANSFORM_MODE, suite.DIRS_MODE, suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE)) != (suite.INSPECT_BANNER in payloads['owner.bin']):
        raise ValueError('inspection rescue Owner and selection differ')
    if (mode in suite.NAMED_MODES) != (suite.NAME_BANNER in payloads['owner.bin']):
        raise ValueError('named rescue Owner and selection differ')
    if (mode in (suite.PATH_MODE, *suite.NAMED_MODES)) != (suite.PATH_BANNER in payloads['owner.bin']):
        raise ValueError('pathname rescue Owner and selection differ')
    storage = mode in (suite.STORAGE_MODE, suite.PATH_MODE, *suite.NAMED_MODES)
    if storage != (suite.STORAGE_BANNER in payloads['owner.bin']):
        raise ValueError('storage rescue Owner and selection differ')
    diskless = mode == suite.MODE or tr or rescue_tools or mode == 'development-rescue-diskless'
    if rescue_tools != (b'AETHER RESCUE TOOLS v=1\n' in payloads['owner.bin']):
        raise ValueError('rescue tools Owner and selection differ')
    shell_pin = '5f25994cb1c5aa33551d81b173eb55a6d8d6967f7dda329f030bbf83e1d782ac'
    if any(rescue_tools != (digest(payloads.get(name, b'')) == shell_pin)
           for name in ('zsh.elf', 'helper.elf')):
        raise ValueError('rescue tools shell and selection differ')
    if rescue_tools:
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        from development_bundle import HEADER, RESCUE_ELF, development_rows
        reference = payloads['boot-data.bin']
        rows = development_rows(reference, False)
        start = sum(HEADER.size + sum(row[1:]) for row in rows[:2]) + HEADER.size
        if (bytes.fromhex(digest(reference)) not in payloads['owner.bin']
                or digest(reference[start:start + rows[2][1]]) != RESCUE_ELF):
            raise ValueError('rescue tools reference mismatch')
    if diskless != (b'AETHER DISKLESS RESCUE v=1\n' in payloads['owner.bin']):
        raise ValueError('diskless rescue Owner and selection differ')
    rescue = storage or diskless or mode == 'development-rescue'
    if (rescue and (role != 'development' or 'serial_boot' in role_lock)) or any(
            (b'PS1=AETHER-RESCUE> ' in payloads.get(name, b'')) != rescue
            for name in ('owner.bin', 'zsh.elf', 'helper.elf')):
        raise ValueError('rescue Owner, shell and selection differ')
    if rescue and report is not None:
        report.update(role=mode)
    terminal = mode in ('development-terminal', 'development-cc-terminal')
    if terminal != (b'AETHER TTY SESSION v=1\n' in payloads['owner.bin']) or (
            terminal and (mode != role + '-terminal' or 'serial_boot' in role_lock)):
        raise ValueError('terminal Owner and development selection differ')
    if mode == 'development-cc-terminal':
        # Only the four compiler frames, without an optional source suffix.
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        from development_bundle import HEADER, development_rows
        reference = payloads['boot-data.bin']
        if bytes.fromhex(digest(reference)) not in payloads['owner.bin']:
            raise ValueError('terminal Owner and compiler reference differ')
        rows = development_rows(reference, True, cc=True)
        if len(reference) != sum(HEADER.size + sum(row[1:]) for row in rows):
            raise ValueError('terminal compiler requires the plain compiler reference')
    if terminal and report is not None:
        report.update(role=mode)
    restart = role_lock.get('mode') == 'development-engine-restart'
    if restart != (b'AETHER FS RESTART v=1\n' in payloads['owner.bin']) or (restart and role != 'development'):
        raise ValueError('engine restart Owner and development selection differ')
    if restart and report is not None:
        report.update(role='development-engine-restart')
    loss = role_lock.get('mode') == 'development-engine-loss'
    if loss != (b'AETHER FS STOP\n' in payloads['owner.bin']) or (loss and role != 'development'):
        raise ValueError('engine loss Owner and development selection differ')
    if loss and report is not None:
        report.update(role='development-engine-loss')
    configured = 'serial_boot' in role_lock
    if configured != (serial_boot.START in payloads['owner.bin']):
        raise ValueError('serial plan and linked Owner differ')
    if configured:
        plan = role_lock['serial_boot']
        retries = serial_boot.validate(plan, role_lock['members'])
        if role != 'development' or loss or restart != bool(retries):
            raise ValueError('serial boot policy and linked role differ')
        if report is not None:
            report['serial_boot'] = plan['schema']
    linked = (payloads['owner.bin'], payloads['filesystem.elf'])
    if imports and removal is None and any(b'AERM0001' in binary for binary in linked):
        raise ValueError('removal binaries require explicit selection')
    if removal is not None:
        import removal_request
        if (payloads.pop('removal-request.bin') != removal
                or any(removal not in binary or bytes.fromhex(digest(removal)) not in binary
                       for binary in linked)
                or digest(payloads['package.tsv']) != removal_request.RECORD
                or import_pins != (removal_request.DESCRIPTOR, removal_request.TARGET)):
            raise ValueError('removal request or reviewed package differs from linked inputs')
        if report is not None:
            report.update(role='removal', mode='native-package-removal-v1',
                          removal_request_sha256=digest(removal), removal_from=removal[-2], removal_to=removal[-1])
    if role == 'development-choices':
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        import development_choices
        table = development_choices.validate_pins(payloads.pop('make-choices.bin'),
                                                   role_lock['members']['make-choices.bin'])
        if table not in payloads['owner.bin']:
            raise ValueError('Make pins differ from linked Owner')
        if report is not None:
            report['make_choices'] = {name: table[i:i+32].hex()
                                      for i, name in zip(range(0, 256, 64), development_choices.NAMES, strict=True)}
    engine = payloads.pop('filesystem.elf')
    if role.startswith('hash-'):
        script = payloads.pop('verify-metadata.sh')
        if script != read_member(ROOT / 'pkg-mgr/mk', 'verify-metadata.sh'):
            raise ValueError('hash consumer differs from the unchanged package script')
        payloads['boot-data.bin'] = hash_leaf_payload.pack(
            script, payloads.pop('dirname.elf'), payloads.pop('sha256sum.elf'))
    if role.startswith('mawk-'):
        for name, directory, canonical in (
                ('check.sh', ROOT / 'pkg-mgr/fixtures/native-bytecount-state', 'check.sh'),
                ('state-schema.awk', ROOT / 'pkg-mgr/mk', 'state-schema.awk'),
                ('state-views.awk', ROOT / 'pkg-mgr/mk', 'state-views.awk'),
                ('package.tsv', ROOT / 'pkg-mgr/fixtures/native-bytecount-state', 'package.tsv'),
                ('database', ROOT / 'pkg-mgr/fixtures/native-bytecount-state', 'database.tsv')):
            if payloads[name] != read_member(directory, canonical):
                raise ValueError(f'mawk consumer differs from the selected package fixture: {name}')
        payloads['boot-data.bin'] = mawk_leaf_payload.pack(
            *(payloads.pop(name) for name in ('check.sh', 'mawk.elf', 'state-schema.awk',
                                             'state-views.awk', 'package.tsv', 'database')))
    if role.startswith('query-'):
        payloads['boot-data.bin'], _ = package_query_payload.pack(
            role, tuple(payloads.pop(name) for name in package_query_payload.NAMES))
    if imports:
        if import_pins is None:
            raise ValueError('import input set requires independent descriptor and target pins')
        payloads['boot-data.bin'], _ = package_import_payload.pack(
            role, tuple(payloads.pop(name) for name in package_import_payload.NAMES), pins=import_pins)
    if not re.fullmatch('[0-9a-f]{64}', role_lock['envelope']):
        raise ValueError('missing artifact envelope SHA-256')
    return pack_envelope(role, engine, payloads, role_lock['envelope'], rescue_tr=tr, rescue_set=rescue_set), digest(lock_bytes)


def pack_envelope(role, engine, app, expected, *, rescue_tr=False, rescue_set=False):
    raw = compose_envelope(role, engine, app, rescue_tr=rescue_tr, rescue_set=rescue_set)
    if not (role in DEVELOPMENT and expected is None) and digest(raw) != expected:
        raise ValueError(f'composed envelope does not match the accepted {role} bytes')
    return raw


def compose_envelope(role, engine, app, *, rescue_tr=False, rescue_set=False):
    if rescue_set:
        if role != 'development' or rescue_tr:
            raise ValueError('rescue set requires exclusive base development')
        suite.check_selection(app, True)
    if rescue_tr and role != 'development':
        raise ValueError('rescue tr requires base development')
    if rescue_tr:
        tr_module.check_selection(app, True)
        tr_module.validate(app['boot-data.bin'])
    profile = PROFILES[role]
    imports = role in DEVELOPMENT or role in package_import_payload.ROLES
    has_reference = imports or role.startswith(('hash-', 'mawk-', 'query-'))
    shell, helper, owner = (app[name] for name in ('zsh.elf', 'helper.elf', 'owner.bin'))
    if (not 0 < len(engine) <= 8388608 or not 0 < len(shell) <= 1572864
            or not 0 < len(helper) <= 1572864 or not 0 < len(owner) <= profile['owner_limit']
            or (shell == helper) != has_reference):
        raise ValueError(f'payload sizes or roles do not match {role}')
    nested = (struct.pack('<8sIIIIQ', b'AENMX012' if imports else b'AENMX011', len(shell), len(shell), len(helper),
                          len(owner), 0)
              + bytes(range(160 if imports else 80)) + shell + shell + helper + owner)
    if has_reference:
        data = app['boot-data.bin']
        header, maximum = ((mawk_leaf_payload.HEADER_BYTES, mawk_leaf_payload.PAYLOAD_BYTES_MAX)
                           if role.startswith('mawk-') else (128, 237831))
        if role.startswith('query-'):
            header, maximum = package_query_payload.HEADER, 72 * 4096
        if imports:
            header, maximum = package_import_payload.HEADER, 72 * 4096
        if rescue_set:
            header = maximum = len(suite.reference())
        elif rescue_tr:
            header = tr_module.HEADER.size
            maximum = header + tr_module.LIMIT
        elif role in DEVELOPMENT:
            sys.path.insert(0, str(ROOT / 'pkg-mgr'))
            from development_bundle import ZPIPE_LIMIT, development_rows
            embedded = role in ('development-make', 'development-cc')
            development_rows(data, embedded, cc=role == 'development-cc')
            header, maximum = 192, ZPIPE_LIMIT if role == 'development-cc' else (768 if embedded else 344) * 1024
        minimum = header if imports or role.startswith('query-') else header + 1
        if (not minimum <= len(data) <= maximum
                or role in DEVELOPMENT and not (rescue_set or rescue_tr) and data[:8] != b'AEDEV001'
                or role in package_import_payload.ROLES and (data[:8] != b'AEPQ0002'
                    or struct.unpack_from('<I', data, 12)[0] != package_import_payload.ROLES.index(role) + 1)
                or role.startswith('query-') and (data[:8] != b'AEPQ0001'
                    or struct.unpack_from('<I', data, 12)[0] != package_query_payload.ROLES.index(role) + 1)
                or role.startswith('mawk-') and data[:8] != b'AEPA0001'):
            raise ValueError('boot reference shape exceeds its selected closed bound')
        raw = struct.pack('<8sIIII32sQ', profile['magic'], len(engine), len(nested),
                          len(data), 0, bytes(range(32)), 0) + engine + nested + data
    else:
        raw = struct.pack('<8sII', profile['magic'], len(engine), len(nested)) + bytes(range(32))
        raw += engine + nested
    return raw


def boot_pins():
    root = ROOT / '.deps'
    manifest = json.loads(read_member(root, 'manifest.json', 65536))
    if (manifest['files'] != BOOT_PINS
            or manifest['lock'] != identity(ROOT / 'boot/dependencies.json')):
        raise ValueError('boot dependency manifest does not match the selected boot inputs')
    for name, expected in BOOT_PINS.items():
        if digest(read_member(root, name)) != expected:
            raise ValueError(f'boot dependency changed: {root / name}')
    return dict(BOOT_PINS)


def kernel_sources():
    paths = [ROOT / name for name in KERNEL_SOURCES]
    paths.extend(sorted(path for path in (ROOT / 'kernel').rglob('*') if path.is_file()))
    return {path.relative_to(ROOT).as_posix(): identity(path) for path in paths}


def tool_pins(args):
    paths = {name: getattr(args, name).resolve(strict=True)
             for name in ('zig', 'rustc', 'xorriso')}
    paths['python3'] = Path(sys.executable).resolve(strict=True)
    for path in paths.values():
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f'tool is not executable: {path}')
    # The pinned macOS rust-lld needs its adjacent Rust LLVM dylib in its search path.
    if sys.platform == 'darwin':
        paths['rust_llvm'] = paths['rustc'].parent.parent / 'lib/libLLVM.dylib'
    return {name: {'path': str(path), 'sha256': identity(path)} for name, path in paths.items()}


def check_source_geometry(role, work, zig, environment, *, installed=False, rescue_tr=False, rescue_set=False, paths=False):
    if installed and role != 'development':
        raise ValueError('installed geometry requires the original three-row service')
    imports = role in DEVELOPMENT or role in package_import_payload.ROLES
    view = work / 'kernel-view'
    view.mkdir()
    for name in ('native_fs_session.zig', 'native_fs_package_hash.zig', 'native_fs_package_awk.zig', 'native_fs_package_query.zig',
                 'native_fs_package_import.zig', 'native_make_choices.zig', 'native_elf.zig', 'native_launch.zig', 'arch'):
        (view / name).symlink_to(ROOT / 'kernel' / name)
    (view / 'facade.zig').write_text(
        'pub const session=@import("native_fs_session.zig");\n'
        'pub const elf=@import("native_elf.zig");\n'
        'pub const launch=@import("native_launch.zig");\n'
        + ('pub const hash=@import("native_fs_package_hash.zig");\n' if role.startswith('hash-') else '')
        + ('pub const mawk=@import("native_fs_package_awk.zig");\n' if role.startswith('mawk-') else '')
        + ('pub const query=@import("native_fs_package_query.zig");\n' if role.startswith('query-') else '')
        + ('pub const package=@import("native_fs_package_import.zig");\n'
           'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");\n' if imports else ''))
    path_kind = {suite.MOVE_MODE: 'Move', suite.SELECT_MODE: 'Select', suite.BACKUP_MODE: 'Backup', suite.DIRS_MODE: 'Dirs', suite.TRANSFORM_MODE: 'Transform', suite.INSPECT_MODE: 'Inspect',
                 suite.NAME_MODE: 'Names', True: 'Paths'}.get(paths)
    parser = ('parseInstalledApplication' if installed else
              'parseChoiceApplication' if role == 'development-choices' else
              'parseDiskApplication' if role == 'development-disk' else
              'parseCcApplication' if role == 'development-cc' else
              'parseMakeApplication' if role == 'development-make' else
              f'parseRescue{path_kind}Application' if path_kind else
              'parseRescueSetApplication' if rescue_set else
              'parseRescueTrApplication' if rescue_tr else
              'parseDevelopmentApplication' if role in DEVELOPMENT else 'parseImportApplication' if imports else
              'parseQueryApplication' if role.startswith('query-') else
              'parseMawkApplication' if role.startswith('mawk-') else
              'parseHashApplication' if role.startswith('hash-') else
              'parseBytecountApplication' if role.startswith('package-') else
              'parseOperatorNoteApplication' if role == 'note' else 'parseHomeRedirectionApplication')
    check = work / 'check-source-image.zig'
    check.write_text('''
const std = @import("std");
const kernel = @import("kernel");
pub fn main() !void {
    const raw = @embedFile("envelope.bin");
    const bundle = try kernel.session.PARSER(raw);
    const engine = try kernel.elf.parseWithLimits(bundle.engine, kernel.elf.large_limits);
    const engine_pages = try kernel.launch.backingPages(&engine);
    if (engine_pages > 8192) return error.EngineBacking;
    var pages: [3]usize = undefined;
    for (bundle.session.images, 0..) |bytes, index| {
        const app = try kernel.elf.parseApplication(bytes);
        pages[index] = try kernel.launch.backingPages(&app);
        if (pages[index] > 640) return error.ApplicationBacking;
    }
    std.debug.print("engine_pages={d} app_pages={any} owner_bytes={d}\\n",
        .{ engine_pages, pages, bundle.session.supervisor.len });
}
'''.replace('PARSER', parser).replace('    std.debug.print(', '''    const reference = try kernel.package.parse(bundle.boot_reference);
    var cached_pages: usize = 0;
    var file_bytes: usize = 0;
    for (reference.members, 0..) |member, index| {
        const installed = index == 16 or (DEVELOPMENT and (index == 17 or index == 18));
        if (index == 0 or index == 4 or installed) {
            if (reference.cold() and ((reference.phase == 8) == installed)) {
                const count = (member.length + 4095) / 4096;
                cached_pages = if (installed) @max(cached_pages, count) else cached_pages + count;
            }
            if (member.offset != 0) {
                const tool = try kernel.elf.parseApplication(reference.raw[member.offset..][0..member.length]);
                try kernel.launch.layout(&tool);
                if (try kernel.launch.backingPages(&tool) > 640) return error.ImportToolBacking;
            }
        } else if (reference.cold() and reference.phase != 8 and index < 11) {
            file_bytes += member.length;
        }
    }
    if (file_bytes > 24 * 4096) return error.ImportFileBacking;
    const owner_pages = (bundle.session.supervisor.len + 4095) / 4096;
    if (owner_pages + 8 + 1 + kernel.import_roles.owner_stack_pages + reference.pages() + cached_pages + (file_bytes + 4095) / 4096 > kernel.import_roles.owner_pages)
        return error.ImportOwnerBacking;
    std.debug.print(''' if imports else '''    const reference = try kernel.query.parse(bundle.boot_reference);
    var cached_pages: usize = 0;
    var file_bytes: usize = 0;
    for (reference.members, 0..) |member, index| {
        if (index == 0 or index == 4) {
            if (reference.cold()) cached_pages += (member.length + 4095) / 4096;
            if (member.offset != 0) {
                const tool = try kernel.elf.parseApplication(reference.raw[member.offset..][0..member.length]);
                try kernel.launch.layout(&tool);
                if (try kernel.launch.backingPages(&tool) > 640) return error.QueryToolBacking;
            }
        } else file_bytes += member.length;
    }
    if (file_bytes > 16 * 4096) return error.QueryFileBacking;
    const owner_pages = (bundle.session.supervisor.len + 4095) / 4096;
    if (owner_pages + 8 + 1 + 3 + reference.pages() + cached_pages +
        (if (reference.cold()) (file_bytes + 4095) / 4096 else 0) > 192)
        return error.QueryOwnerBacking;
    std.debug.print(''' if role.startswith('query-') else '''    const reference = try kernel.mawk.parse(bundle.boot_reference);
    const image = try kernel.elf.parseApplication(reference.objects[1]);
    try kernel.launch.layout(&image);
    if (try kernel.launch.backingPages(&image) > 640) return error.ToolBacking;
    const owner_pages = (bundle.session.supervisor.len + 4095) / 4096;
    const snapshot_pages = (kernel.mawk.snapshot_bytes + 4095) / 4096;
    if (owner_pages + 8 + 1 + snapshot_pages + 3 + reference.pages() > 192)
        return error.MawkOwnerBacking;
    std.debug.print(''' if role.startswith('mawk-') else '''    const reference = try kernel.hash.parse(bundle.boot_reference);
    for (reference.objects[1..3]) |tool| {
        const image = try kernel.elf.parseApplication(tool);
        try kernel.launch.layout(&image);
        if (try kernel.launch.backingPages(&image) > 640) return error.ToolBacking;
    }
    const owner_pages = (bundle.session.supervisor.len + 4095) / 4096;
    if (owner_pages + 8 + 1 + 24 + 3 + reference.pages() > 128)
        return error.HashOwnerBacking;
    std.debug.print(''' if role.startswith('hash-') else '    std.debug.print('))
    if imports:
        code = check.read_text().replace('DEVELOPMENT', str(role in DEVELOPMENT).lower())
        if role in ('development-make', 'development-cc'):
            parser = 'parseCcDevelopment' if role == 'development-cc' else 'parseMakeDevelopment'
            code = (code.replace('kernel.package.parse(', 'kernel.package.' + parser + '(')
                    .replace('reference.members, 0..', 'reference.development_members, 16..')
                    .replace('index == 18', 'index == 18 or index == 19')
                    .replace('kernel.import_roles.owner_pages', 'kernel.import_roles.make_owner_pages'))
            if role == 'development-cc':
                code = code.replace('kernel.import_roles.make_owner_pages', 'kernel.import_roles.cc_owner_pages')
                code = code.replace('    var cached_pages:', '''    const runner = reference.runner;
    const tool_image = try kernel.elf.parseApplication(reference.raw[runner.offset..][0..runner.length]);
    try kernel.launch.layout(&tool_image);
    if (try kernel.launch.backingPages(&tool_image) > 640) return error.RunnerBacking;
    var cached_pages:''')
        elif role in ('development-disk', 'development-choices'):
            parser, pages = (('parseChoiceDevelopment', 86) if role == 'development-choices'
                             else ('parseDiskDevelopment', 82))
            code = (code.replace('kernel.package.parse(', f'kernel.package.{parser}(')
                    .replace('var cached_pages: usize = 0;', 'var cached_pages: usize = 80;')
                    .replace('reference.pages() + cached_pages', f'reference.pages() + {pages} + cached_pages')
                    .replace('kernel.import_roles.owner_pages', 'kernel.import_roles.make_owner_pages'))
        elif role == 'development':
            parser = f'parseRescue{path_kind}' if path_kind else 'parseRescueSet' if rescue_set else 'parseRescueTr' if rescue_tr else 'parseDevelopment'
            code = code.replace('kernel.package.parse(', f'kernel.package.{parser}(')
        if rescue_set:
            code = code.replace('    const engine =', '''    const tools = try kernel.package.rescueSetArchive(@embedFile("rescue.bin"));
    for (tools) |bytes| {
        const tool = try kernel.elf.parseApplication(bytes);
        try kernel.launch.layout(&tool);
        if (try kernel.launch.backingPages(&tool) > 640) return error.RescueToolBacking;
    }
    const engine =''')
        if paths:
            code = code.replace('rescueSetArchive', f'rescue{path_kind}Archive')
        check.write_text(code)
    output = run_tool(
        [zig, 'run', '-OReleaseSafe', '--cache-dir', str(work / 'cache'),
         '--global-cache-dir', str(work / 'global'), '--dep', 'kernel',
         '-Mroot=' + str(check), '-Mkernel=' + str(view / 'facade.zig')],
        environment, work / 'source-geometry.log', timeout=60, cwd=work)
    shutil.rmtree(view)
    return output.decode('ascii').strip()


def build(args, work, report):
    imports = args.role in package_import_payload.ROLES
    removal = None
    if getattr(args, 'removal_request', None) is not None:
        import removal_request
        removal = removal_request.read(args.removal_request, args.removal_request_sha256)
    packed = work / 'envelope.bin'
    if args.source_inputs is None:
        raw = envelope(args.role, args.app_seal.resolve(strict=True),
                       args.engine_seal.resolve(strict=True))
        report.update(app_seal_sha256=PROFILES[args.role]['app'],
                      engine_seal_sha256=PROFILES[args.role]['engine'])
    else:
        raw, lock_sha = source_envelope(args.role, args.source_inputs.resolve(strict=True),
                                       lock_sha256=getattr(args, 'source_artifact_lock_sha256', None),
                                       import_pins=(args.import_descriptor_sha256, args.import_target_sha256)
                                       if imports else None, report=report, removal=removal)
        report['source_artifact_lock_sha256'] = lock_sha
    paths = report['role'] if report['role'] in suite.NAMED_MODES else report['role'] == suite.PATH_MODE
    if report['role'] in suite.MODES:
        archive = read_member(args.source_inputs.resolve(strict=True), 'rescue.bin', suite.archive_pin(paths)[1])
        suite.validate(archive, paths)
        held = work / 'rescue.bin'
        held.write_bytes(archive)
        report.update(rescue_archive_sha256=digest(archive), rescue_archive_bytes=len(archive))
    packed.write_bytes(raw)
    if args.role.startswith('hash-'):
        engine_bytes, session_bytes = struct.unpack_from('<II', raw, 8)
        data = raw[64 + engine_bytes + session_bytes:]
        dirname_bytes = struct.unpack_from('<I', data, 64)[0]
        sha_bytes = struct.unpack_from('<I', data, 88)[0]
        report['hash_leaf'] = dict(
            reference_sha256=digest(data), dirname_bytes=dirname_bytes,
            sha256sum_bytes=sha_bytes,
            seed_mutations=hash_leaf_payload.seed_mutations(dirname_bytes, sha_bytes))
    if args.role.startswith('mawk-'):
        engine_bytes, session_bytes = struct.unpack_from('<II', raw, 8)
        data = raw[64 + engine_bytes + session_bytes:]
        tool_bytes = struct.unpack_from('<I', data, 64)[0]
        report['mawk_leaf'] = dict(reference_sha256=digest(data), tool_bytes=tool_bytes,
                                  seed_mutations=mawk_leaf_payload.seed_mutations(tool_bytes))
    if args.role.startswith('query-'):
        engine_bytes, session_bytes = struct.unpack_from('<II', raw, 8)
        data = raw[64 + engine_bytes + session_bytes:]
        canonical = bytearray(data[:package_query_payload.HEADER])
        struct.pack_into('<I', canonical, 12, 0)
        struct.pack_into('<I', canonical, 20, 0)
        for index in range(10):
            struct.pack_into('<I', canonical, 64 + index * 64 + 12, 0)
        phase = package_query_payload.ROLES.index(args.role) + 1
        effects = (6 if phase == 1 else 0) + sum(
            1 + (struct.unpack_from('<I', data, 64 + index * 64 + 8)[0] + 4095) // 4096
            for index in range(10) if phase == (1 if index < 4 else 2))
        report['package_query'] = dict(reference_sha256=digest(data), input_set_sha256=digest(canonical),
                                       phase=phase, seed_mutations=effects,
                                       tool_bytes=[struct.unpack_from('<I', data, 64 + index * 64 + 8)[0]
                                                   for index in (0, 4)])
    if imports:
        engine_bytes, session_bytes = struct.unpack_from('<II', raw, 8)
        report['package_import'] = package_import_payload.describe(raw[64 + engine_bytes + session_bytes:])
    report.update(
        envelope_sha256=identity(packed),
        boot_inputs=boot_pins(),
        kernel_sources=kernel_sources(),
        tools=tool_pins(args),
        firmware_code_sha256=BOOT_PINS['firmware/code.fd'],
        firmware_vars_sha256=BOOT_PINS['firmware/vars.fd'],
    )
    tools = report['tools']
    tool_bin = work / 'tools'
    tool_bin.mkdir()
    for name in ('python3', 'xorriso'):
        (tool_bin / name).symlink_to(tools[name]['path'])
    rustc = tool_bin / 'rustc'
    if 'rust_llvm' in tools:
        libraries = shlex.quote(str(Path(tools['rust_llvm']['path']).parent))
        compiler = shlex.quote(tools['rustc']['path'])
        rustc.write_text('#!/bin/sh\n'
                         f'export DYLD_LIBRARY_PATH={libraries}\n'
                         f'exec {compiler} "$@"\n', encoding='utf-8')
        rustc.chmod(0o700)
        report['rust_wrapper_sha256'] = identity(rustc)
    else:
        rustc.symlink_to(tools['rustc']['path'])
    temporary = work / 'tmp'
    temporary.mkdir()
    environment = dict(PATH=f'{tool_bin}:/usr/bin:/bin', LC_ALL='C', TMPDIR=str(temporary),
                       PYTHONDONTWRITEBYTECODE='1')
    zig = tools['zig']['path']
    report['zig_version'] = run_tool([zig, 'version'], environment, work / 'zig-version.log',
                                     timeout=10, limit=4096, cwd=ROOT).decode('ascii').strip()
    if report['zig_version'] != '0.16.0':
        raise ValueError('Zig version must be 0.16.0')
    if args.source_inputs is not None:
        environment.update(AETHER_R1_SOURCE_IMAGE='1', TZ='UTC')
        report['source_geometry'] = check_source_geometry(
            args.role, work, zig, environment, rescue_tr=report['role'] == tr_module.MODE,
            rescue_set=report['role'] in suite.MODES, paths=paths)
    command = [zig, 'build', '-p', str(work / 'image'),
               '--cache-dir', str(work / 'cache'), '--global-cache-dir', str(work / 'global'),
               '-Dsmp=false', f'-Dnative-c-image={packed}']
    command.extend(f'-D{flag}=true' for flag in KERNEL_FLAGS)
    if args.role == 'note' or args.role.startswith('package-'):
        command.append('-Dnative-zsh-operator-note=true')
    if args.role.startswith('package-'):
        command.append('-Dnative-package-bytecount=true')
    if imports or args.role.startswith(('hash-', 'mawk-', 'query-')):
        command.append('-Dnative-package-hash=true')
    if args.role.startswith('mawk-'):
        command.append('-Dnative-package-mawk=true')
    if imports or args.role.startswith('query-'):
        command.append('-Dnative-package-query=true')
    if imports or args.role in DEVELOPMENT:
        command.append('-Dnative-package-import=true')
    if args.role in DEVELOPMENT:
        command.extend(('-Dnative-package-hash=true', '-Dnative-package-query=true', '-Dnative-development=true'))
    if report['role'] in ('development-terminal', 'development-cc-terminal'):
        command.append('-Dnative-development-terminal=true')
    if report['role'] in suite.MODES:
        command.append('-Dnative-rescue-set=' + str(held))
    if report['role'] == tr_module.MODE:
        command.append('-Dnative-rescue-tr=true')
    if paths:
        command.append('-Dnative-rescue-paths=true')
        if paths == suite.MOVE_MODE:
            command.append('-Dnative-rescue-move=true')
        if paths in (suite.SELECT_MODE, suite.MOVE_MODE):
            command.append('-Dnative-rescue-select=true')
        if paths in (suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE):
            command.append('-Dnative-rescue-backup=true')
        if paths in (suite.DIRS_MODE, suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE):
            command.append('-Dnative-rescue-dirs=true')
        if paths in (suite.TRANSFORM_MODE, suite.DIRS_MODE, suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE):
            command.append('-Dnative-rescue-transform=true')
        if paths in (suite.INSPECT_MODE, suite.TRANSFORM_MODE, suite.DIRS_MODE, suite.BACKUP_MODE, suite.SELECT_MODE, suite.MOVE_MODE):
            command.append('-Dnative-rescue-inspect=true')
        if paths in suite.NAMED_MODES:
            command.append('-Dnative-rescue-names=true')
    if paths or report['role'] == suite.STORAGE_MODE:
        command.append('-Dnative-rescue-storage=true')
    if report['role'] in (*suite.MODES, tr_module.MODE, 'development-rescue-tools'):
        command.append('-Dnative-rescue-tools=true')
    if report['role'] in (suite.MODE, tr_module.MODE, 'development-rescue-diskless', 'development-rescue-tools'):
        command.append('-Dnative-rescue-diskless=true')
    if report['role'] == 'development-engine-restart':
        command.append('-Dnative-development-restart=true')
    if args.role in ('development-make', 'development-disk', 'development-choices', 'development-cc'):
        command.append('-Dnative-development-make=true')
    if args.role == 'development-cc':
        command.append('-Dnative-development-cc=true')
    if args.role == 'development-disk':
        command.append('-Dnative-development-disk=true')
    if args.role == 'development-choices':
        command.append('-Dnative-development-choices=' + ''.join(report['make_choices'].values()))
    report['command'] = command
    run_tool(command, environment, work / 'build.log', timeout=180, cwd=ROOT)
    report['build_child_reaped'] = True
    report['build_output_drained'] = True
    if (kernel_sources() != report['kernel_sources'] or boot_pins() != report['boot_inputs']
            or tool_pins(args) != tools or identity(packed) != report['envelope_sha256']):
        raise ValueError('kernel sources or build inputs changed during image preparation')
    artifact_lock = (args.source_inputs.resolve(strict=True) / 'artifacts.json'
                     if args.role in DEVELOPMENT or imports or args.role.startswith('query-') else SOURCE_ARTIFACT_LOCK)
    if removal is not None:
        import removal_request
        if removal_request.read(args.removal_request, args.removal_request_sha256) != removal:
            raise ValueError('removal request changed during image build')
    if args.source_inputs is not None and identity(artifact_lock) != report['source_artifact_lock_sha256']:
        raise ValueError('source artifact lock changed during image preparation')
    if 'serial_boot' in report:
        raw_lock = read_member(artifact_lock.parent, artifact_lock.name, 8192)
        if digest(raw_lock) != report['source_artifact_lock_sha256']:
            raise ValueError('serial boot lock changed during assembly')
        (work / serial_boot.LOCK).write_bytes(raw_lock)
    iso, kernel = work / 'image/aether.iso', work / 'image/bin/aether'
    if not iso.is_file() or not kernel.is_file():
        raise ValueError('build did not produce the required kernel and ISO')
    if report['role'] in suite.MODES:
        if identity(held) != suite.archive_pin(paths)[0] or kernel.read_bytes().count(archive) != 1:
            raise ValueError('kernel must embed exactly one immutable rescue archive')
    for path in ('cache', 'global', 'tools', 'tmp'):
        shutil.rmtree(work / path)
    report.update(status='prepared', iso_sha256=identity(iso), kernel_sha256=identity(kernel),
                  intermediate_cleanup='complete')


def main():
    parser = Usage(description=__doc__)
    parser.add_argument('--version', action='version', version=SCHEMA)
    parser.add_argument('role', choices=PROFILES)
    parser.add_argument('work', type=Path, help='new output directory')
    for name in ('zig', 'rustc', 'xorriso'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    for name in ('app-seal', 'engine-seal', 'source-inputs'):
        parser.add_argument(f'--{name}', type=Path)
    parser.add_argument('--source-artifact-lock-sha256')
    parser.add_argument('--import-descriptor-sha256')
    parser.add_argument('--import-target-sha256')
    parser.add_argument('--removal-request', type=Path)
    parser.add_argument('--removal-request-sha256')
    args = parser.parse_args()
    if args.removal_request is not None or args.removal_request_sha256 is not None:
        if args.role != 'import' or args.removal_request is None or args.removal_request_sha256 is None:
            parser.error('removal requires both request inputs and the import role')
        import removal_request
        try:
            removal_request.read(args.removal_request, args.removal_request_sha256)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    imports = args.role in package_import_payload.ROLES
    if (args.role in DEVELOPMENT or imports or args.role.startswith('query-')) and not re.fullmatch('[0-9a-f]{64}', args.source_artifact_lock_sha256 or ''):
        parser.error('query and import roles require the reviewed --source-artifact-lock-sha256')
    pins = (args.import_descriptor_sha256, args.import_target_sha256)
    if imports and not all(re.fullmatch('[0-9a-f]{64}', pin or '') for pin in pins):
        parser.error('import roles require independent descriptor and target SHA-256 pins')
    if not imports and any(pin is not None for pin in pins):
        parser.error('bundle pins are only accepted for import roles')
    if (args.role in DEVELOPMENT or imports or args.role.startswith(('package-', 'hash-', 'mawk-', 'query-'))) and args.source_inputs is None:
        parser.error('the selected role requires --source-inputs')
    if args.source_inputs is None:
        if args.app_seal is None or args.engine_seal is None:
            parser.error('supply both seals, or use --source-inputs')
    elif args.app_seal is not None or args.engine_seal is not None:
        parser.error('source inputs cannot be combined with seals')
    try:
        work = args.work.parent.resolve(strict=True) / args.work.name
        work.mkdir(mode=0o700)
    except OSError as error:
        print('[BLOCKED]', ascii(str(error)), file=sys.stderr)
        return 2
    report = dict(schema=SCHEMA, role=args.role, status='blocked')
    code = 0
    try:
        build(args, work, report)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        code = 1 if 'command' in report else 2
        report.update(status='failed' if code == 1 else 'blocked', error=str(error))
        print('[ERROR]' if code == 1 else '[BLOCKED]', ascii(str(error)), file=sys.stderr)
    except KeyboardInterrupt:
        code = 1
        report.update(status='failed', error='build interrupted')
        print('[ERROR] Build interrupted.', file=sys.stderr)
    (work / 'image.json').write_text(json.dumps(report, indent=2) + '\n', encoding='ascii')
    print(json.dumps(dict(status=report['status'], role=report['role'], receipt=str(work / 'image.json'))))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
