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
    parser.add_argument('--development-disk', action='store_true', help='select the read-only Make disk engine without realtime forwarding')
    parser.add_argument('--development-cc', action='store_true', help='select the local compiler and package profile')
    args = parser.parse_args()
    if args.development_cc and args.development_disk:
        parser.error('compiler requires embedded Make')
    args.development_make |= args.development_cc
    args.development_make |= args.development_disk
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
        False, False, False, False, False, 0, development=True, development_make=args.development_make, development_disk=args.development_disk, development_cc=args.development_cc)
    flags = ['--edition=2021', *[v for name in profile for v in ('--cfg', name)]]
    mutations = 192 if args.development_cc else 96 if args.development_make else 80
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
    run('policy-lib', [rustc, *flags, '--crate-name=filesystem_policy', '--crate-type=lib',
                       '--extern=filesystem_metadata=' + str(work / 'libfilesystem_metadata.rlib'),
                       SOURCE / 'owner.rs', '-o', work / 'libfilesystem_policy.rlib'])
    run('service-build', [rustc, *flags, '-Ldependency=' + str(work),
                         '--extern=filesystem_policy=' + str(work / 'libfilesystem_policy.rlib'),
                         '--test', SOURCE / 'service.rs', '-o', work / 'service-tests'])
    print(run('service', [work / 'service-tests', 'development_realtime']).decode(), end='')
    print(run('request-limit', [work / 'service-tests', 'import_wire_actual_server_enforces_selected_complete_request_fence']).decode(), end='')
    print(run('service-truncate', [work / 'service-tests', 'development_truncate']).decode(), end='')
    run('service-lib', [rustc, *flags, '-Ldependency=' + str(work),
                       '--crate-name=filesystem_service', '--crate-type=lib',
                       '--extern=filesystem_policy=' + str(work / 'libfilesystem_policy.rlib'),
                       SOURCE / 'service.rs', '-o', work / 'libfilesystem_service.rlib'])
    run('client-build', [rustc, *flags, '-Ldependency=' + str(work),
                        '--extern=filesystem_service=' + str(work / 'libfilesystem_service.rlib'),
                        '--test', SOURCE / 'client.rs', '-o', work / 'client-tests'])
    print(run('client-truncate', [work / 'client-tests', 'development_truncate']).decode(), end='')
    if args.development_make and not args.development_disk:
        print(run('client', [work / 'client-tests', 'development_realtime']).decode(), end='')
    defines = ['AETHER_FS_DEVELOPMENT=1', 'AETHER_FS_PACKAGE_HASH=1', 'AETHER_FS_PACKAGE_QUERY=1',
               'AETHER_FS_PACKAGE_IMPORT=1', 'AETHER_PACKAGE_IMPORT_PHASE=4', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS=' + str(mutations)]
    if args.development_make:
        defines.append('AETHER_FS_DEVELOPMENT_MAKE=1')
    if args.development_cc:
        defines.append('AETHER_FS_DEVELOPMENT_CC=1')
    includes = [SOURCE, ROOT / 'user/storage/service-runtime', ROOT / 'user/storage/openzfs-volume']
    run('c-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                    *['-D' + value for value in defines], *['-I' + str(path) for path in includes],
                    SOURCE / 'development-result-tests.c', '-o', work / 'c-tests'])
    run('c-result', [work / 'c-tests'])
    callers = {'argv': ['-DAEFD_DEVELOPMENT_MAKE'] if args.development_make else []}
    if args.development_make and not args.development_disk:
        callers['cc-shell'] = ['-DAEFD_DEVELOPMENT_MAKE', '-DAEFD_DEVELOPMENT_CC']
        callers['cc-recipe'] = ['-DAEFD_MAKE_RECIPES', '-DAEFD_DEVELOPMENT_CC']
    for label, flags in callers.items():
        binary = work / (label + '-tests')
        run(label + '-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                               '-DAEFD_DEVELOPMENT', '-DAEFD_PACKAGE_QUERY', '-DAEFD_PACKAGE_IMPORT',
                               *flags, SOURCE / 'fd-hash-env.c', SOURCE / 'fd-development-env-tests.c',
                               '-o', binary])
        run(label, [binary])
    time_flags = ['-DAEFD_DEVELOPMENT', '-DAEFD_PACKAGE_HASH', '-DAEFD_PACKAGE_QUERY',
                  '-DAEFD_PACKAGE_IMPORT', '-DAEFD_EXTERNAL_STARTUP']
    if args.development_make and not args.development_disk:
        time_flags.extend(('-DAEFD_DEVELOPMENT_TIME', '-DAEFD_TIME_PROVIDER_TEST'))
    identity_flags = ['-DAEFD_PACKAGE_HASH', '-DAEFD_PACKAGE_QUERY', '-DAEFD_PACKAGE_IMPORT']
    if args.development_cc:
        identity_flags.append('-DAEFD_DEVELOPMENT_CC')
        run('public-runner-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                                    SOURCE / 'development-public-runner-tests.c',
                                    SOURCE.parent / 'command-runner/runner-parse.c',
                                    '-o', work / 'public-runner-tests'])
        run('public-runner', [work / 'public-runner-tests'])
    run('identity-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                           *identity_flags, SOURCE / 'fd-process-identity-tests.c',
                           '-o', work / 'identity-tests'])
    run('identity', [work / 'identity-tests'])
    if args.development_cc:
        run('helper-identity-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                                      *identity_flags[:-1], '-DAEFD_CC_GENERATIONS',
                                      SOURCE / 'fd-process-identity-tests.c', '-o', work / 'helper-identity-tests'])
        run('helper-identity', [work / 'helper-identity-tests'])
    run('time-build', [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                       *time_flags, SOURCE / 'fd-client.c', SOURCE / 'fd-development-time-tests.c',
                       '-o', work / 'time-tests'])
    print(run('time', [work / 'time-tests']).decode(), end='')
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
    base_defines = [value for value in defines if not value.startswith(('AETHER_FS_DEVELOPMENT_MAKE=', 'AETHER_FS_DEVELOPMENT_CC=', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS='))]
    for label, bad, diagnostic in (
        ('c-deny-default-96', [value for value in defines if not value.startswith(('AETHER_FS_DEVELOPMENT_MAKE=', 'AETHER_FS_DEVELOPMENT_CC=', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS='))]
            + ['AETHER_PACKAGE_HASH_SEED_MUTATIONS=96'], 'unchanged mutation bound'),
        ('c-deny-orphan-make', ['AETHER_FS_DEVELOPMENT_MAKE=1'], 'complete closed development selection'),
        ('c-deny-orphan-cc', ['AETHER_FS_DEVELOPMENT_CC=1'], 'requires embedded Make'),
        ('c-deny-make-192', [*base_defines, 'AETHER_FS_DEVELOPMENT_MAKE=1', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS=192'], 'exact mutation bound'),
        ('c-deny-cc-96', [*base_defines, 'AETHER_FS_DEVELOPMENT_MAKE=1', 'AETHER_FS_DEVELOPMENT_CC=1', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS=96'], 'exact mutation bound'),
        ('c-deny-make-80', [value for value in defines if not value.startswith(('AETHER_FS_DEVELOPMENT_MAKE=', 'AETHER_FS_DEVELOPMENT_CC=', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS='))]
            + ['AETHER_FS_DEVELOPMENT_MAKE=1', 'AETHER_PACKAGE_HASH_SEED_MUTATIONS=80'], 'exact mutation bound'),
    ):
        deny(label, [*c_command, *['-D' + value for value in bad]], diagnostic)
    deny('rust-deny-orphan-make', [rustc, '--edition=2021', '--cfg', 'fs_development_make',
         '--crate-type=lib', SOURCE / 'home-native-result.rs', '-o', work / 'denied.rlib'],
         'complete closed development selection')
    deny('rust-deny-orphan-cc', [rustc, '--edition=2021', '--cfg', 'fs_development_cc',
         '--crate-type=lib', SOURCE / 'home-native-result.rs', '-o', work / 'denied-cc.rlib'],
         'requires embedded Make')
    print('Development engine controls passed, including the C handoff and mixed-profile denials.')


if __name__ == '__main__':
    main()
