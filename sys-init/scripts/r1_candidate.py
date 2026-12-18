#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check or rebuild the internal R1 compiler and terminal candidate offline."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from bounded_tools import run_tool

HERE = Path(__file__).resolve().parent
LOCK = HERE / 'r1-combined-lock.json'
OUTPUT = Path('userland/build/r1')
ARTIFACTS = (
    'sdk/sdk.json', 'sdk/stage/usr/lib/libc.a', 'runtime/libaether_runtime.a',
    'support/support.json', 'combined/assets/vt100', 'combined/shell/development-zsh.elf',
    'combined/shell/development-bytecount.elf', 'combined/wc-fit/wc/wc.stripped.elf',
    'combined/cc-fit/cc.stripped.elf', 'combined/cc-fit/runner.stripped.elf',
    'combined/make-fit/make.stripped.elf', 'combined/engine/filesystem.elf',
    'combined/owner/owner.bin', 'combined/owner/boot-data.bin',
    'combined/inputs/artifacts.json', 'combined/iso/envelope.bin',
    'combined/iso/image/bin/aether', 'combined/iso/image/aether.iso',
)


def sha(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'expected a regular file at {path}')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def checked(path, expected):
    if sha(path) != expected:
        raise ValueError(f'input changed at {path}')


def encode(record):
    return (json.dumps(record, sort_keys=True, indent=2) + '\n').encode('ascii')


def inventory(folder, excluded=()):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f'expected a directory at {folder}')
    files = {}
    for directory, dirs, names in folder.walk(on_error=raise_error):
        for name in list(dirs):
            if (directory / name).relative_to(folder).as_posix() in excluded:
                dirs.remove(name)
        for name in names:
            path = directory / name
            files[path.relative_to(folder).as_posix()] = [sha(path), bool(path.stat().st_mode & 0o111)]
    if not files:
        raise ValueError(f'empty tree at {folder}')
    return hashlib.sha256(encode(files)).hexdigest()


def raise_error(error):
    raise error


def source(root):
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}'],
                                       cwd=root, timeout=10, text=True).splitlines()
    return dict(commit=revision[0], tree=revision[1],
                files_sha256=inventory(root, ('.git', '.deps', 'userland/build')))


def host(tools):
    sdk = Path(subprocess.check_output(['/usr/bin/xcrun', '--show-sdk-path'],
                                       text=True, timeout=10).strip())
    resource = tools['clang'].parent.parent / 'lib/clang/21/include'
    helpers = {'python': Path(sys.executable), 'gpg': Path('/opt/homebrew/bin/gpg'),
               'gpgv': Path('/opt/homebrew/bin/gpgv'), 'patch': Path('/usr/bin/patch'),
               'xcrun': Path('/usr/bin/xcrun'), 'sh': Path('/bin/sh'),
               'bash': Path('/bin/bash'), 'dash': Path('/bin/dash'),
               'sdk_settings': sdk / 'SDKSettings.json'}
    return dict(helpers={key: sha(path.resolve(strict=True)) for key, path in helpers.items()},
                clang_headers=inventory(resource), zig_lib=inventory(tools['zig'].parent.parent / 'lib/zig'))


def verify(root, deps, lock):
    for name in ('r1_candidate.py', 'r1_notices.py', 'bounded_tools.py'):
        checked(HERE / name, lock['review_tools'][name])
    if source(root) != lock['source']:
        raise ValueError('candidate revision, file set, mode or content differs')
    for name, expected in lock['inputs'].items():
        path = deps / name
        if path.resolve(strict=True) != path:
            raise ValueError(f'linked dependency at {name}')
        checked(path, expected)
    tool_lock = json.loads((deps / 'source-tools.json').read_bytes())
    pins = json.loads((root / 'sys-init/scripts/r1-zsh-tool-pins.json').read_bytes())
    tools = {name: Path(entry['path']) for name, entry in tool_lock['tools'].items()}
    if set(tools) != set(pins['tools']):
        raise ValueError('tool selection differs')
    for name, path in tools.items():
        checked(path.resolve(strict=True), pins['tools'][name])
    for path, digest in tool_lock['rust_native_libraries'].items():
        checked(Path(path), digest)
    sed = json.loads((root / 'userland/experiments/toybox-reference/host-tools.lock.json').read_bytes())['gsed']
    checked(Path(sed['path']).resolve(strict=True), sed['sha256'])
    if host(tools) != lock['host']:
        raise ValueError('host helper, Zig library, SDK or clang headers differ')
    return tools


def commands(root, deps, tools):
    src, selected = deps / 'source-inputs', deps / 'source384'
    work = root / OUTPUT
    sdk = work / 'sdk'
    tool_lock = deps / 'source-tools.json'
    common = ['--tools-lock', tool_lock, '--musl-archive', src / 'musl-1.2.6.tar.gz']
    auth = ['--sources', src, '--signatures', src, '--candidate-inputs', selected,
            '--gpg', '/opt/homebrew/bin/gpg', '--gpgv', '/opt/homebrew/bin/gpgv']
    yield 'sources', ['sys-init/scripts/check-r1-sources.py', '--purpose', 'candidate', *auth]
    yield 'sdk', ['userland/experiments/native-c/build.py', '--io', '--source-build',
                  *common, '--output', sdk, '--candidate-musl', selected / 'musl_1.2.6-2.debian.tar.xz']
    yield 'runtime', ['userland/experiments/native-service-runtime/build.py', '--sdk', sdk,
                      '--output', work / 'runtime', *common, '--candidate-musl']
    yield 'support', ['scripts/r1_openzfs_support.py', '--work', work / 'support',
                      '--clang', tools['clang'], '--clang-sha256', sha(tools['clang'].resolve(strict=True)),
                      '--sdk', sdk / 'stage/usr', '--openzfs', src / 'openzfs-71a9f.tar.gz',
                      '--zlib', src / 'zlib-1.3.2.tar.gz', '--tirpc', src / 'libtirpc-1.3.6.tar.bz2',
                      '--candidate-musl']
    yield 'combined', ['sys-init/scripts/build-development.py', work / 'combined', '--base', work,
                       '--with-cc', '--with-terminal', '--tools-lock', tool_lock, *auth]


def products(work):
    result = {}
    for name in ARTIFACTS:
        path = work / name
        if path.resolve(strict=True) != path or path.stat().st_size == 0:
            raise ValueError(f'invalid output {name}')
        result[name] = sha(path)
    report = json.loads((work / 'combined/iso/image.json').read_bytes())
    if (report['role'] != 'development-cc-terminal' or report['status'] != 'prepared'
            or report['iso_sha256'] != result[ARTIFACTS[-1]]
            or report['kernel_sha256'] != result[ARTIFACTS[-2]]
            or report['envelope_sha256'] != result[ARTIFACTS[-3]]):
        raise ValueError('wrong image profile or identity')
    return result

def companion(root, deps, lock, tools, directory):
    from r1_notices import ARCHIVES, collect
    archives = {Path(name).name: deps / name for name in lock['inputs'] if Path(name).name in ARCHIVES}
    if set(archives) != set(ARCHIVES) or set(archives) != set(lock['archive_origins']):
        raise ValueError('incomplete source selection')
    collect(root, archives, tools, directory)
    return inventory(directory)


def measurement(root, lock_hash):
    work = root / OUTPUT
    return dict(profile='development-cc-terminal', lock_sha256=lock_hash,
                artifacts=products(work), notices_sha256=inventory(work / 'notices'))


def build(root, deps, lock, lock_hash, tools):
    # A separate pristine checkout per operator. No reuse of prior outputs or caches.
    boot = root / '.deps'
    boot.mkdir(mode=0o700)
    for name, expected in lock['inputs'].items():
        if name == 'manifest.json' or name.startswith(('firmware/', 'limine/')):
            path = boot / name
            path.parent.mkdir(exist_ok=True)
            shutil.copyfile(deps / name, path)
            checked(path, expected)
    work = root / OUTPUT
    work.mkdir(parents=True, mode=0o700)
    env = dict(PATH='/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin',
               LC_ALL='C', TZ='UTC', HOME=str(work), TMPDIR=str(work),
               PYTHONDONTWRITEBYTECODE='1')
    for stage, args in commands(root, deps, tools):
        argv = [sys.executable, '-B', *map(str, args)]
        print(f'Building {stage}', flush=True)
        (work / (stage + '.cmd.json')).write_bytes(encode(argv))
        run_tool(argv, env, work / (stage + '.log'), timeout=90 if stage == 'sources' else 300, cwd=root)
    notice_pin = companion(root, deps, lock, tools, work / 'notices')
    for name in ('manifest.json', *json.loads((deps / 'manifest.json').read_bytes())['files']):
        checked(boot / name, lock['inputs'][name])
    if notice_pin != lock['notices_sha256']:
        raise ValueError('notice set differs')
    checked(LOCK, lock_hash)
    verify(root, deps, lock)
    shutil.copyfile(LOCK, work / LOCK.name)
    result = measurement(root, lock_hash)
    (work / 'candidate-record.json').write_bytes(encode(result))
    print('Internal build complete', result['artifacts'][ARTIFACTS[-1]])


def compare(left, right):
    for name in ARTIFACTS:
        if left['artifacts'][name] != right['artifacts'][name]:
            raise ValueError('first differing product ' + name)
    if left != right:
        raise ValueError('different profile, inputs or notices')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=['check', 'build', 'compare'])
    parser.add_argument('root', type=Path, help='clean checkout of the locked system commit')
    parser.add_argument('--inputs', type=Path, required=True, help='offline dependencies directory')
    parser.add_argument('--other', type=Path, help='second independently built checkout for comparison')
    parser.add_argument('--lock-sha256', required=True, help='reviewed digest from the owning issue')
    args = parser.parse_args()
    if (args.action == 'compare') != (args.other is not None):
        parser.error('only compare requires --other')
    checked(LOCK, args.lock_sha256)
    lock = json.loads(LOCK.read_bytes())
    root = args.root.resolve(strict=True)
    deps = args.inputs.resolve(strict=True)
    tools = verify(root, deps, lock)
    if args.action == 'compare':
        other = args.other.resolve(strict=True)
        if root.samefile(other) or (root / OUTPUT).samefile(other / OUTPUT):
            raise ValueError('comparison requires separate roots')
        verify(other, deps, lock)
        results = []
        for folder in (root, other):
            checked(folder / OUTPUT / LOCK.name, args.lock_sha256)
            current = measurement(folder, args.lock_sha256)
            if ((folder / OUTPUT / 'candidate-record.json').read_bytes() != encode(current)
                    or current['notices_sha256'] != lock['notices_sha256']):
                raise ValueError('changed build or companion')
            results.append(current)
        compare(*results)
        if any((root / OUTPUT / name).samefile(other / OUTPUT / name) for name in ARTIFACTS):
            raise ValueError('shared product between builds')
        print('Matched', len(ARTIFACTS), 'products and companion notices. Distribution blocked.')
    else:
        if (root / '.deps').exists() or (root / 'userland/build').exists():
            raise ValueError('use a fresh checkout without dependencies or build outputs')
        if args.action == 'build':
            build(root, deps, lock, args.lock_sha256, tools)
        else:
            print('Internal candidate inputs match. Distribution blocked.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit('Candidate check stopped. ' + ascii(str(error)))
