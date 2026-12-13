#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused actual OpenZFS import bodies with controlled leaf calls; no guest."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
BACKEND = ROOT / 'user/storage/openzfs-volume'
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def function(text, name):
    start = text.index('static int ' + name + '(')
    opening = text.index('{', start)
    end, depth = opening + 1, 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end] + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools-lock', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    lock = json.loads(args.tools_lock.read_text())
    lock = lock.get('tools', lock)
    clang = Path(lock['clang']['path'])
    if digest(clang) != lock['clang']['sha256']:
        parser.error('pinned clang changed')
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    sources = [Path(__file__), HERE / 'import-backend-controls.c',
               HERE / 'package-mawk-c-controls.c',
               HERE / 'import-lifecycle-controls.c', HERE / 'home-native-lifecycle-tests.c',
               HERE / 'home_native_source.py', HERE / 'home-native.h',
               *sorted((HERE / 'home-native-host').rglob('*.h')),
               *(BACKEND / name for name in ('zpl-mutate.c', 'zpl-mutate.h',
                  'zpl-import.inc', 'zpl-import-acl.inc', 'zpl-metadata.c'))]
    report = dict(scope='Actual new backend and existing transaction/load helpers; controlled OpenZFS leaves; no native or real pool',
                  source_sha256={str(p.relative_to(ROOT)): digest(p) for p in sources}, commands=[])
    deadline = time.monotonic() + 180

    def save():
        (evidence / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, name):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('180-second control aggregate expired')
        row = dict(argv=list(map(str, argv)), label=name)
        report['commands'].append(row)
        save()
        out = run_tool(row['argv'], {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                                    'TMPDIR': '/private/tmp'},
                       evidence / (name + '.log'), timeout=min(30, remaining),
                       limit=65536, cwd=ROOT)
        row.update(passed=True, output_sha256=hashlib.sha256(out).hexdigest())
        save()
        return out

    try:
        sdk = run(['/usr/bin/xcrun', '--show-sdk-path'], 'host-sdk').decode().splitlines()[-1]
        with tempfile.TemporaryDirectory(prefix='import-backend-', dir=ROOT / 'userland/build') as temp:
            work = Path(temp)
            text = (BACKEND / 'zpl-mutate.c').read_text()
            functions = ''.join(function(text, name) for name in (
                'mutation_name', 'mutation_input', 'mutation_load', 'mutation_absent',
                'mutation_begin', 'mutation_bind', 'mutation_finish', 'mutation_parent'))
            # void release is the same actual implementation with one lexical extraction.
            release = text.replace('static void mutation_release(', 'static int mutation_release(', 1)
            functions = function(release, 'mutation_release').replace(
                'static int mutation_release(', 'static void mutation_release(', 1) + functions
            start = text.index('struct mutation_node {')
            functions = text[start:text.index('};', start) + 2] + '\n' + functions
            (work / 'import-common-functions.inc').write_text(functions)
            (work / 'import-metadata-function.inc').write_text(function(
                (BACKEND / 'zpl-metadata.c').read_text(), 'hash_private_acl'))
            for selected in (False, True):
                name = 'import' if selected else 'legacy'
                output = work / name
                flags = ['-DAETHER_FS_PACKAGE_HASH']
                if selected:
                    flags += ['-DAETHER_FS_PACKAGE_QUERY', '-DAETHER_FS_PACKAGE_IMPORT',
                              '-DAETHER_ZPL_ORDERED_WRITE']
                run([clang, '--no-default-config', '-std=c17', '-Wall', '-Wextra', '-Werror',
                     '-Wno-unused-function', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                     '-isysroot', sdk, *flags, '-I' + str(work), '-I' + str(BACKEND),
                     HERE / 'import-backend-controls.c', '-o', output], name + '-build')
                print(run([output], name + '-check').decode(), end='')
            start = text.index('int aether_zpl_create_hash_executable(')
            end = text.index('\n#endif\n\nint aether_zpl_rename(', start)
            (work / 'mawk-create-function.inc').write_text(text[start:end])
            for phase in (0, 1, 2):
                flags = ['-DAETHER_FS_PACKAGE_HASH']
                if phase:
                    flags += ['-DAETHER_FS_PACKAGE_QUERY', '-DAETHER_FS_PACKAGE_IMPORT',
                              '-DAETHER_PACKAGE_IMPORT_PHASE=' + str(phase)]
                output = work / ('seed-' + str(phase))
                run([clang, '--no-default-config', '-std=c17', '-D_DEFAULT_SOURCE',
                     '-Wall', '-Wextra', '-Werror', '-isysroot', sdk, *flags,
                     '-I' + str(work), '-I' + str(BACKEND),
                     HERE / 'package-mawk-c-controls.c', '-o', output], 'seed-build-' + str(phase))
                run([output], 'seed-check-' + str(phase))
            generator = runpy.run_path(str(HERE / 'home_native_source.py'))
            generator['generate'](work)
            includes = (HERE / 'home-native-host', HERE,
                        ROOT / 'user/storage/service-runtime', BACKEND,
                        ROOT / 'user/storage/openzfs-elapsed',
                        ROOT / 'userland/experiments/native-service-runtime',
                        ROOT / 'userland/experiments/native-utc')
            limits = work / 'import-request-limits.c'
            limits.write_text('#include "home-native.h"\n'
                              '_Static_assert(AETHER_FS_HOME_REQUEST_LIMIT == EXPECTED_REQUESTS, "request ceiling");\n')
            for phase, expected in enumerate((256, 256, 256, 8192, 512, 512, 2048, 256), 1):
                run([clang, '--no-default-config', '-std=c17', '-D_DEFAULT_SOURCE',
                     '-Wall', '-Wextra', '-Werror', '-isysroot', sdk,
                     '-DAETHER_FS_PACKAGE_HASH', '-DAETHER_FS_PACKAGE_QUERY',
                     '-DAETHER_FS_PACKAGE_IMPORT', '-DAETHER_PACKAGE_IMPORT_PHASE=' + str(phase),
                     '-DAETHER_PACKAGE_HASH_SEED_MUTATIONS=80', '-DEXPECTED_REQUESTS=' + str(expected),
                     *('-I' + str(p) for p in includes), '-fsyntax-only', limits], 'request-limit-phase-' + str(phase))
            output = work / 'import-lifecycle'
            run([clang, '--no-default-config', '-std=c17', '-D_DEFAULT_SOURCE',
                 '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
                 '-fno-sanitize-recover=all', '-isysroot', sdk,
                 '-DAETHER_FS_PACKAGE_HASH', '-DAETHER_FS_PACKAGE_QUERY',
                 '-DAETHER_FS_PACKAGE_IMPORT', '-DAETHER_PACKAGE_IMPORT_PHASE=4',
                 '-DAETHER_PACKAGE_HASH_SEED_MUTATIONS=80',
                 '-DAETHER_FS_HOST_BLOCK_CLOSE=home_host_block_close',
                 '-include', HERE / 'home-native-host/home-native-host.h',
                 *('-I' + str(p) for p in includes),
                 work / 'home-filesystem-engine.c', work / 'home-filesystem-import.c',
                 HERE / 'import-lifecycle-controls.c', '-o', output], 'lifecycle-build')
            for case in range(9):
                print(run([output, str(case)], 'lifecycle-check-' + str(case)).decode(), end='')
        if any(digest(p) != report['source_sha256'][str(p.relative_to(ROOT))] for p in sources):
            raise ValueError('sources changed during controls')
        report.update(status='passed-host-actual-bodies-only', temporary_tree_removed=True)
        save()
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        save()
        raise


if __name__ == '__main__':
    main()
