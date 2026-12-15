#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Compile focused development grant, mutation, failure and handoff controls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parents[2]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--toolchain', required=True, type=Path)
    parser.add_argument('--development-make', action='store_true', help='select the closed Make engine profile')
    args = parser.parse_args()
    work = args.work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build'):
        parser.error('work must be inside userland/build')
    work.mkdir(mode=0o700)
    tools = json.loads(args.toolchain.read_text())['tools']
    for name in ('rustc', 'clang'):
        with Path(tools[name]['path']).open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != tools[name]['sha256']:
                raise ValueError('changed compiler ' + name)
    profile = runpy.run_path(str(SOURCE / 'home_engine_build.py'))['select_profile'](
        False, False, False, False, False, 0, development=True, development_make=args.development_make)
    flags = ['--edition=2021', *[v for name in profile for v in ('--cfg', name)]]
    mutations = 96 if args.development_make else 80
    env = dict(os.environ, AETHER_PACKAGE_IMPORT_PHASE='4', AETHER_PACKAGE_HASH_SEED_MUTATIONS=str(mutations),
               DYLD_LIBRARY_PATH=str(Path(tools['rustc']['path']).parent.parent / 'lib'))

    def run(label, command):
        selected_env = dict(env)
        if str(command[0]) != tools['rustc']['path']:
            selected_env.pop('DYLD_LIBRARY_PATH', None)
        return run_tool(list(map(str, command)), selected_env, work / (label + '.log'), timeout=60, cwd=work)

    rustc = tools['rustc']['path']
    run('metadata', [rustc, *flags, '--crate-name=filesystem_metadata', '--crate-type=lib',
                     SOURCE / 'metadata-lib.rs', '-o', work / 'libfilesystem_metadata.rlib'])
    run('policy-build', [rustc, *flags, '--extern=filesystem_metadata=' + str(work / 'libfilesystem_metadata.rlib'),
                         '--test', SOURCE / 'owner.rs', '-o', work / 'policy-tests'])
    print(run('policy', [work / 'policy-tests', 'development_']).decode(), end='')
    run('result-build', [rustc, *flags, '--test', SOURCE / 'home-native-result.rs', '-o', work / 'result-tests'])
    print(run('result', [work / 'result-tests']).decode(), end='')
    defines = ['AETHER_FS_DEVELOPMENT=1', 'AETHER_FS_PACKAGE_HASH=1', 'AETHER_FS_PACKAGE_QUERY=1',
               'AETHER_FS_PACKAGE_IMPORT=1', 'AETHER_PACKAGE_IMPORT_PHASE=4', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS=' + str(mutations)]
    if args.development_make:
        defines.append('AETHER_FS_DEVELOPMENT_MAKE=1')
    includes = [SOURCE, ROOT / 'user/storage/service-runtime', ROOT / 'user/storage/openzfs-volume']
    run('c-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                    *['-D' + value for value in defines], *['-I' + str(path) for path in includes],
                    SOURCE / 'development-result-tests.c', '-o', work / 'c-tests'])
    run('c-result', [work / 'c-tests'])
    run('argv-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                       '-DAEFD_DEVELOPMENT', '-DAEFD_PACKAGE_QUERY', '-DAEFD_PACKAGE_IMPORT',
                       *(['-DAEFD_DEVELOPMENT_MAKE'] if args.development_make else []),
                       SOURCE / 'fd-hash-env.c', SOURCE / 'fd-development-env-tests.c',
                       '-o', work / 'argv-tests'])
    run('argv', [work / 'argv-tests'])
    if args.development_make:
        run('entry-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                            '-DAEFD_ZSH_PROCESS_BINDINGS', '-DAEFD_ZSH_HELPER_ENTRY',
                            '-DAEFD_PACKAGE_HASH', '-DAEFD_PACKAGE_IMPORT', '-DAEFD_PACKAGE_QUERY',
                            '-DAEFD_DEVELOPMENT', '-DAEFD_MAKE_ENTRY',
                            SOURCE / 'fd-make-entry-tests.c', '-o', work / 'entry-tests'])
        run('entry', [work / 'entry-tests'])
    def deny(label, command, diagnostic):
        try:
            run(label, command)
        except subprocess.CalledProcessError:
            if diagnostic not in (work / (label + '.log')).read_text():
                raise ValueError('unexpected rejection for ' + label)
        else:
            raise ValueError('accepted forbidden engine profile ' + label)

    c_command = [tools['clang']['path'], '-std=c17', '-fsyntax-only',
                 *['-I' + str(path) for path in includes], SOURCE / 'development-result-tests.c']
    for label, bad, diagnostic in (
        ('c-deny-default-96', [value for value in defines if not value.startswith(('AETHER_FS_DEVELOPMENT_MAKE=', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS='))]
            + ['AETHER_PACKAGE_HASH_SEED_MUTATIONS=96'], 'unchanged mutation bound'),
        ('c-deny-orphan-make', ['AETHER_FS_DEVELOPMENT_MAKE=1'], 'complete closed development selection'),
        ('c-deny-make-80', [value for value in defines if not value.startswith(('AETHER_FS_DEVELOPMENT_MAKE=', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS='))]
            + ['AETHER_FS_DEVELOPMENT_MAKE=1', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS=80'], 'exact mutation bound'),
    ):
        deny(label, [*c_command, *['-D' + value for value in bad]], diagnostic)
    deny('rust-deny-orphan-make', [rustc, '--edition=2021', '--cfg', 'fs_development_make',
         '--crate-type=lib', SOURCE / 'home-native-result.rs', '-o', work / 'denied.rlib'],
         'complete closed development selection')
    print('Development engine controls passed, including the C handoff and mixed-profile denials.')


if __name__ == '__main__':
    main()
