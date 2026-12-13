#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check the query process ledger, four-pipe transport and packed C frames."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / 'sys-init/prototypes/native-filesystem-session'
FILES = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools-lock', required=True, type=Path)
    parser.add_argument('--evidence', required=True, type=Path)
    parser.add_argument('--legacy', action='store_true')
    parser.add_argument('--lifetime-only', action='store_true',
                        help='check the four-pipe publication and last child/wait boundaries')
    args = parser.parse_args()
    if args.legacy and args.lifetime_only:
        parser.error('--legacy and --lifetime-only select different control groups')
    tools = json.loads(args.tools_lock.read_text())['tools']
    for name in ('rustc', 'clang'):
        if hashlib.sha256(Path(tools[name]['path']).read_bytes()).hexdigest() != tools[name]['sha256']:
            parser.error(name + ' identity changed')
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True)
    report = {'scope': 'host process, wire and actual package entry controls',
              'commands': [], 'native_run': False,
              'entry_sources': {str(FILES / name): hashlib.sha256((FILES / name).read_bytes()).hexdigest()
                                for name in ('fd-zsh-external.c', 'fd-package-entry-tests.c',
                                             'query-process-controls.py', 'fd-hash-env.c',
                                             'fd-query-process-tests.c')}}
    deadline = time.monotonic() + 180

    def save():
        (evidence / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

    with tempfile.TemporaryDirectory(prefix='query-process-', dir=ROOT / 'userland/build') as tmp:
        work = Path(tmp)
        environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work)}

        def run(argv, label):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError('query process control aggregate deadline')
            row = {'argv': list(map(str, argv)), 'label': label}
            report['commands'].append(row)
            save()
            output = run_tool(row['argv'], environment, evidence / (label + '.log'),
                              timeout=min(30, remaining), limit=65536, cwd=ROOT)
            row['passed'] = True
            row['output_sha256'] = hashlib.sha256(output).hexdigest()
            save()
            return output

        try:
            for query in ([False, True] if args.legacy else [True]):
                kind = 'query' if query else 'hash'
                cfg = ['--cfg', 'native_package_hash']
                if query:
                    cfg += ['--cfg', 'native_package_query']
                for name, source, deps in (
                    ('abi29_dispatch_core', 'lib.rs', ()),
                    ('fd_startup', 'fd_startup.rs', ('abi29_dispatch_core',)),
                    ('fork_streams', 'fork_streams.rs', ('fd_startup',)),
                ):
                    command = [tools['rustc']['path'], '--edition=2024', '-Dwarnings', *cfg,
                               '-Ldependency=' + str(work), '--crate-type=rlib', '--crate-name', name]
                    for dep in deps:
                        command += ['--extern', dep + '=' + str(work / ('lib' + dep + '.rlib'))]
                    run([*command, SOURCE / source, '-o', work / ('lib' + name + '.rlib')], kind + '-' + name)
                if args.lifetime_only:
                    continue
                command = [tools['rustc']['path'], '--edition=2024', '-Dwarnings', *cfg,
                           '-Ldependency=' + str(work), '--test']
                for dep in ('abi29_dispatch_core', 'fd_startup', 'fork_streams'):
                    command += ['--extern', dep + '=' + str(work / ('lib' + dep + '.rlib'))]
                source = 'query_process_tests.rs' if query else 'hash_frames_tests.rs'
                run([*command, SOURCE / source, '-o', work / 'rust-check'], kind + '-tests-build')
                print(run([work / 'rust-check'], kind + '-tests').decode(), end='')
            if not args.lifetime_only:
                command = [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra', '-Werror',
                           '-DAEFD_PACKAGE_HASH', '-DAEFD_PACKAGE_QUERY', '-DAEFD_ZSH_PROCESS_BINDINGS',
                           '-DAEFD_ZSH_FILESYSTEM_BINDINGS', '-ffunction-sections', '-fdata-sections',
                           '-Wl,-dead_strip']
                units = ('fd-query-process-tests', 'fd-zsh-process', 'fd-native', 'fd-hash-env')
                for profile in ('query', 'import'):
                    flags = ['-DAEFD_PACKAGE_IMPORT'] if profile == 'import' else []
                    binary = work / (profile + '-c-check')
                    run([*command, *flags, *(FILES / (unit + '.c') for unit in units), '-o', binary],
                        profile + '-c-build')
                    print(run([binary], profile + '-c-tests').decode(), end='')
            bridge = work / 'libquery_lifetime_owner.a'
            run([tools['rustc']['path'], '--edition=2024', '-Dwarnings',
                 '-Dunsafe_op_in_unsafe_fn', '--crate-type=staticlib',
                 '--crate-name=query_lifetime_owner', '-Cpanic=abort',
                 '--cfg', 'native_package_hash', '--cfg', 'native_package_query',
                 '-Ldependency=' + str(work), '--extern',
                 'fork_streams=' + str(work / 'libfork_streams.rlib'),
                 FILES / 'fd-query-lifetime-owner.rs', '-o', bridge],
                'query-lifetime-owner')
            units = ('fd-query-lifetime-tests', 'fd-fork-stage', 'fd-zsh-process',
                     'fd-hash-env', 'fd-native', 'fd-context', 'fd-session',
                     'fd-client', 'fd-table', 'fd-facade', 'fd-routing',
                     'fd-write', 'fd-pipe', 'fd-replace', 'fd-libc-bindings')
            command = [tools['clang']['path'], '-std=c17', '-Wall', '-Wextra',
                       '-Werror', '-Wno-varargs', '-DAEFD_PACKAGE_HASH',
                       '-DAEFD_PACKAGE_QUERY', '-DAEFD_ZSH_PROCESS_BINDINGS',
                       '-DAEFD_ZSH_FILESYSTEM_BINDINGS', '-DAEFD_EXTERNAL_STARTUP',
                       '-DAEFD_LIBC_HOST_TEST', '-ffunction-sections',
                       '-fdata-sections', '-Wl,-dead_strip',
                       *(FILES / (unit + '.c') for unit in units), bridge,
                       '-o', work / 'lifetime-check']
            # The checked native paths never call the discarded open varargs
            # bodies. The development host's mode_t promotion differs from musl.
            run(command, 'query-lifetime-build')
            print(run([work / 'lifetime-check'], 'query-lifetime-tests').decode(), end='')
            helper_command = [*command[:-2], '-DAEFD_ZSH_HELPER_ENTRY',
                              '-o', work / 'helper-check']
            run(helper_command, 'query-helper-lifetime-build')
            print(run([work / 'helper-check'], 'query-helper-lifetime-tests').decode(), end='')

            if not args.lifetime_only:
                sdk = run(['/usr/bin/xcrun', '--show-sdk-path'], 'entry-host-sdk').decode().strip().splitlines()[-1]
                for profile in ('hash', 'mawk', 'query', 'import'):
                    flags = ['-DAEFD_PACKAGE_HASH']
                    if profile in ('query', 'import'):
                        flags.append('-DAEFD_PACKAGE_QUERY')
                    if profile == 'import':
                        flags.append('-DAEFD_PACKAGE_IMPORT')
                    if profile == 'mawk':
                        flags.append('-DAEFD_PACKAGE_MAWK')
                    binary = work / ('entry-' + profile)
                    run([tools['clang']['path'], '--no-default-config', '-std=c17',
                         '-O2', '-Wall', '-Wextra', '-Werror', '-isysroot', sdk, *flags,
                         '-DAEFD_ZSH_PROCESS_BINDINGS', '-DAEFD_EXTERNAL_STARTUP',
                         '-DO_LARGEFILE=0', '-DAEFD_TERMINAL_CANONICAL_BINDINGS', '-ffunction-sections',
                         '-fdata-sections', '-Wl,-dead_strip',
                         FILES / 'fd-package-entry-tests.c', '-o', binary],
                        'entry-' + profile + '-build')
                    print(run([binary], 'entry-' + profile).decode(), end='')

            report['status'] = 'passed'
        except Exception as error:
            report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
            save()
            raise
    report['owned_temporary_tree_removed'] = True
    save()


if __name__ == '__main__':
    main()
