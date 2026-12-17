#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build the sealed scripted bytecount input set from the offline SDK."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import package_import_payload as payload
from bounded_tools import run_tool

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / 'pkg-mgr'
SDK_PIN = '80de91c4b35b7f778885595ac35b283842da8089a161a61f96cec41727878d46'
TOOLS_PIN = '6490e9ae4127b38683613aed20d7510efd185c477b34ebb39eb0ca41301d2550'
SOURCE_PIN = '257dc3ebecc91aa28d2f6819d27507591331e9256e436c9bcbb1a0f2c740a57e'
TEMPLATE_PIN = '9c0fa56523b0805a3283d89451ffcd686b6afcca75103fa9da3e05e2c9a3b484'
BYTECOUNT_PIN = '186e9a58ec814d85a70b6decbf2086f6dcab93bba80c75e6dc0390710e318d93'
MAWK_PIN = '1ae17257045412660d22a03992c54e6ca211404271335e0e1cf5687135a8d2f1'
TOYBOX_PIN = '3ddb5640bff7fdc6b84365743e6cf628b408641ce7ce1e9810d98d5ade4b1918'
LICENSE_PIN = '904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked(path, pin, maximum=4 * 1024 * 1024):
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected regular input: ' + str(path))
    with path.open('rb') as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum or sha(data) != pin:
        raise ValueError('input pin mismatch: ' + str(path))
    return data


def record(executable, license_data):
    """Use the existing evidence schema with fingerprints for this payload."""
    template = checked(PKG / 'fixtures/native-bytecount-state/package.tsv', TEMPLATE_PIN).decode().splitlines()
    rows = [row.split('\t') for row in template]
    files = [('usr/local/bin/bytecount', executable, '0755'),
             ('usr/local/share/licenses/bytecount/LICENSE', license_data, '0644')]
    manifest = ''.join(f'{sha(data)}\t{len(data)}\t{path}\n' for path, data, _ in files)
    evidence = [row for row in rows if row[0] == 'evidence']
    for row in evidence:
        if row[1] == 'manifest_hash':
            row[2] = 'sha256:' + sha(manifest.encode())
        if row[1] == 'builder_label':
            row[2] = 'scripted-bytecount-offline'
    build = ''.join(f'{row[1]}={row[2]}\n' for row in evidence).encode()
    text = 'format\tpkg-state-v2\npackage\tbytecount\t0.1\nbuild-record\t' + sha(build) + '\n'
    text += ''.join('\t'.join(row) + '\n' for row in evidence)
    text += ''.join(f'file\t{sha(data)}\t{len(data)}\t{path}\t{mode}\n'
                    for path, data, mode in files)
    return text.encode()


def stage(directory, executable, license_data, mawk, toybox):
    if (len(executable) != 27632 or sha(executable) != BYTECOUNT_PIN or
            sha(license_data) != LICENSE_PIN or sha(mawk) != MAWK_PIN or sha(toybox) != TOYBOX_PIN):
        raise ValueError('sealed payload or utility mismatch')
    members = {name: (PKG / 'mk' / name).read_bytes()
               for name in (payload.NAMES[i - 1] for i in payload.SCRIPT_IDS)}
    modes = b'0755\tusr/local/bin/bytecount\n0644\tusr/local/share/licenses/bytecount/LICENSE\n'
    target = ('format=aether-native-target-v1\ntarget=x86_64-aether\nruntime=aether-native-v1\n'
              f'source_sha256={SOURCE_PIN}\ntools_sha256={TOOLS_PIN}\nmodes=recorded-0000-0777\n').encode()
    package = record(executable, license_data)
    descriptor = ('format=local-native-directory-v1\n'
                  f'record_sha256={sha(package)}\ntarget_sha256={sha(target)}\n'
                  f'modes_sha256={sha(modes)}\ndependencies_sha256={sha(b"")}\n'
                  'authenticity=not-proven\nservice_activation=unsupported\n').encode()
    members.update({'mawk.elf': mawk, 'toybox.elf': toybox, '.pkg-mgr-root': b'pkg-mgr-fixture-v1\n',
                    'world': b'', 'input': b'abcdef', 'bytecount.elf': executable, 'LICENSE': license_data,
                    'package.tsv': package, 'modes.tsv': modes, 'target.kv': target,
                    'artifact.kv': descriptor, 'dependencies.tsv': b''})
    pins = (sha(descriptor), sha(target))
    ordered = tuple(members[name] for name in payload.NAMES)
    packed = {role: payload.pack(role, ordered, pins=pins) for role in payload.ROLES}
    directory.mkdir(mode=0o700)
    for name, data in members.items():
        (directory / name).write_bytes(data)
        (directory / name).chmod(0o600)
    return dict(descriptor_sha256=pins[0], target_sha256=pins[1], record_sha256=sha(package),
                members={name: dict(bytes=len(data), sha256=sha(data)) for name, data in members.items()},
                roles={role: dict(reference_bytes=len(raw), seed_mutations=effects)
                       for role, (raw, effects) in packed.items()})


def build(args):
    checked(args.sdk / 'sdk.json', SDK_PIN)
    lock = json.loads(checked(args.tools_lock, TOOLS_PIN))
    tools = {}
    for name in ('clang', 'lld', 'objcopy', 'objdump'):
        entry = lock['tools'][name]
        path = Path(entry['path'])
        # Installed tools may be symlinks selected by the pinned lock.
        if sha(path.read_bytes()) != entry['sha256']:
            raise ValueError('tool changed: ' + name)
        tools[name] = path
    source = ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c'
    checked(source, SOURCE_PIN)
    license_data = checked(PKG / 'recipes/bytecount/LICENSE', LICENSE_PIN)
    mawk, toybox = checked(args.mawk, MAWK_PIN), checked(args.toybox, TOYBOX_PIN)
    if args.work.exists() or args.work.is_symlink() or args.out_dir.exists() or args.out_dir.is_symlink():
        raise ValueError('work and output must be fresh')
    if args.work == args.out_dir or args.work in args.out_dir.parents or args.out_dir in args.work.parents:
        raise ValueError('work and output must be separate')
    args.work.mkdir(mode=0o700)
    deadline = time.monotonic() + 300
    commands = []
    def bounded(command, cwd, environment):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('input build exceeded the 300-second budget')
        commands.append(dict(command=list(map(str, command)), cwd=str(cwd)))
        (args.work / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        return run_tool(list(map(str, command)), environment,
                        args.work / f'tool-{len(commands):03d}.log',
                        timeout=min(180, remaining), cwd=cwd)
    spec = importlib.util.spec_from_file_location('r1_import_source',
            ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py')
    r1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r1)
    r1.SDK, r1.BUILD, r1.TOOLS = args.sdk, args.work, tools
    r1.LLVM, r1.LLD = tools['clang'].parent, tools['lld']
    r1.run = bounded
    lib, inc = args.sdk / 'stage/usr/lib', args.sdk / 'stage/usr/include'
    bound = r1.build_query_providers('import-bytecount', args.sdk / 'musl-1.2.6', args.work,
                                     lib, inc, package_import=True)
    directory = bound['directory']
    obj = directory / 'bytecount.o'
    r1.compile_provider('bytecount', source, obj, bound['flags'])
    env = {'PATH': f'{r1.LLVM}:/usr/bin:/bin', 'LC_ALL': 'C'}
    r1.run([r1.LLD, '-static', '--no-undefined', '--gc-sections', '-z', 'noexecstack',
            *bound['wraps'], lib / 'crt1.o', lib / 'crti.o', obj, *bound['objects'],
            lib / 'libc.a', lib / 'crtn.o', '-o', 'full.elf'], directory, env)
    r1.run([tools['objcopy'], '--strip-all', 'full.elf', 'bytecount.elf'], directory, env)
    executable = checked(directory / 'bytecount.elf', BYTECOUNT_PIN)
    result = stage(args.out_dir, executable, license_data, mawk, toybox)
    # Admit and verify the exact metadata with the real package engine.
    bundle = args.work / 'bundle'
    bundle.mkdir()
    for name in ('package.tsv', 'artifact.kv', 'target.kv', 'modes.tsv', 'dependencies.tsv'):
        shutil.copyfile(args.out_dir / name, bundle / name)
    (bundle / 'files').mkdir()
    for data in (executable, license_data):
        (bundle / 'files' / sha(data)).write_bytes(data)
    private = args.work / 'root'
    private.mkdir(mode=0o700)
    (private / '.pkg-mgr-root').write_bytes(b'pkg-mgr-fixture-v1\n')
    environment = dict(os.environ, LC_ALL='C', TMPDIR=str(args.work))
    def check(name, command):
        raw = bounded(command, PKG, environment)
        (args.work / (name + '.log')).write_bytes(raw)
        return raw
    check('state-init', ['sh', 'mk/state.sh', 'init', private])
    check('native-import', ['sh', 'mk/binary.sh', 'native-import', private, bundle,
                           result['descriptor_sha256'], result['target_sha256']])
    check('verify', ['sh', 'mk/state.sh', 'verify', private])
    check('preflight', [sys.executable, '-I', '-B', 'mk/removal-preflight.py', private, result['record_sha256']])
    result.update(sdk_receipt_sha256=SDK_PIN, tools_lock_sha256=TOOLS_PIN,
                  source_sha256=SOURCE_PIN, builder_sha256=sha(Path(__file__).read_bytes()))
    (args.work / 'inputs.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps({key: result[key] for key in ('descriptor_sha256', 'target_sha256', 'record_sha256')}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('sdk', 'tools-lock', 'mawk', 'toybox', 'work', 'out-dir'):
        parser.add_argument('--' + flag, type=Path, required=True)
    args = parser.parse_args()
    # Reject a symlink supplied as a path before obtaining a physical name.
    for key, value in vars(args).items():
        if value.is_symlink():
            parser.error('symlink argument: ' + key)
        physical = value.resolve()
        if physical != value.absolute():
            parser.error('arguments must use physical paths: ' + key)
        setattr(args, key, physical)
    try:
        build(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'import input build failed: {error}\n')


if __name__ == '__main__':
    main()
