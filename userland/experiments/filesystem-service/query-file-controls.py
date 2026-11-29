#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused actual-source query FILE transport and status flag controls."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
F = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools-lock', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    tool = json.loads(args.tools_lock.read_text())['tools']['clang']
    clang = Path(tool['path'])
    if sha(clang) != tool['sha256']:
        parser.error('compiler identity changed')
    evidence = args.evidence.resolve()
    evidence.mkdir()
    sources = [F / name for name in ('query-file-controls.py', 'fd-query-file-tests.c',
        'fd-query-flags-tests.c', 'fd-client.c', 'fd-protocol.h', 'fd-facade.c',
        'fd-table.c', 'fd-bindings.h', 'fd-write.c', 'fd-libc.c', 'fd-query-native.h',
        'fd-query-native.inc', 'fd-query-creation-tests.c')]
    pins = {str(p): sha(p) for p in sources}
    commands = []
    deadline = time.monotonic() + 180
    with tempfile.TemporaryDirectory(prefix='query-file-', dir=ROOT / 'userland/build') as folder:
        work = Path(folder)
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work)}

        def run(argv, label):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('query FILE control deadline')
            argv = list(map(str, argv))
            output = run_tool(argv, env, evidence / (label + '.log'),
                              timeout=min(30, remaining), limit=65536, cwd=ROOT)
            commands.append(dict(label=label, command=argv, output_sha256=hashlib.sha256(output).hexdigest()))
            return output

        sdk = run(['/usr/bin/xcrun', '--show-sdk-path'], 'host-sdk').decode().strip().splitlines()[-1]
        flags = [clang, '--no-default-config', '-std=c17', '-Wall', '-Wextra', '-Werror',
            '-O1', '-isysroot', sdk, '-fsanitize=undefined', '-fno-sanitize-recover=all',
            '-ffunction-sections', '-fdata-sections', '-Wl,-dead_strip',
            '-DAEFD_PACKAGE_QUERY', '-DAEFD_PACKAGE_HASH', '-DAEFD_ZSH_PROCESS_BINDINGS',
            '-DAEFD_EXTERNAL_STARTUP', '-I' + str(F), '-I' + str(work)]
        binary = work / 'file'
        run([*flags, *(F / name for name in ('fd-query-file-tests.c', 'fd-client.c',
            'fd-facade.c', 'fd-table.c', 'fd-write.c')), '-o', binary], 'file-build')
        run([binary], 'file')
        text = (F / 'fd-libc.c').read_text()
        start = text.index('int64_t aefd_libc_fcntl(')
        opening = text.index('{', start)
        depth, end = 1, opening + 1
        while depth:
            depth += (text[end] == '{') - (text[end] == '}')
            end += 1
        body = text[start:end] + '\n'
        (work / 'query-fcntl-function.inc').write_text(body)
        binary = work / 'flags'
        run([*flags, F / 'fd-query-flags-tests.c', '-o', binary], 'flags-build')
        run([binary], 'flags')
        # Compile the actual creation bodies with controlled native leaves.
        creation = (F / 'fd-query-native.inc').read_text()
        mask = 'static mode_t query_mask = 0077;'
        assert creation.count(mask) == 1
        bodies = [mask + '\n']
        creation_pins = {}
        for signature in ('mode_t umask(', 'static int64_t query_directory(',
                          'int aefd_query_openat(', 'static int query_path_operation(',
                          'int mkdirat('):
            start = creation.index(signature)
            opening = creation.index('{', start)
            depth, end = 1, opening + 1
            while depth:
                depth += (creation[end] == '{') - (creation[end] == '}')
                end += 1
            actual = creation[start:end] + '\n'
            bodies.append(actual)
            creation_pins[signature] = hashlib.sha256(actual.encode()).hexdigest()
        (work / 'query-creation-functions.inc').write_text(''.join(bodies))
        for profile in ('query', 'import'):
            selected = ['-DAEFD_PACKAGE_IMPORT'] if profile == 'import' else []
            binary = work / (profile + '-creation')
            run([*flags, *selected, '-DO_LARGEFILE=0', F / 'fd-query-creation-tests.c',
                 '-o', binary], profile + '-creation-build')
            print(run([binary], profile + '-creation').decode(), end='')
    if any(sha(Path(p)) != pin for p, pin in pins.items()):
        raise ValueError('query FILE control source changed')
    (evidence / 'result.json').write_text(json.dumps(dict(status='passed',
        scope='Actual FILE codec/table/write, F_GETFL and creation source controls with host leaves',
        sources=pins, commands=commands, compiler=tool,
        fcntl_body_sha256=hashlib.sha256(body.encode()).hexdigest(),
        creation_body_sha256=creation_pins,
        creation_mode_width='32-bit target musl signature emulation; not a host ABI check',
        guest_executed=False), indent=2) + '\n')
    print('query FILE and status flag controls passed')


if __name__ == '__main__':
    main()
