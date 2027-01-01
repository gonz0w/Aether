#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused actual-source FILE, metadata, status flag and creation controls."""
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
    parser.add_argument('--musl-source', type=Path,
                        help='pinned musl1.2.6 tree for actual stdio write/retry controls')
    args = parser.parse_args()
    tools = json.loads(args.tools_lock.read_text())['tools']
    tool = tools['clang']
    clang = Path(tool['path'])
    if sha(clang) != tool['sha256']:
        parser.error('compiler identity changed')
    rustc = Path(tools['rustc']['path'])
    if sha(rustc) != tools['rustc']['sha256']:
        parser.error('Rust compiler identity changed')
    evidence = args.evidence.resolve()
    evidence.mkdir()
    sources = [F / name for name in ('query-file-controls.py', 'fd-query-file-tests.c',
        'fd-query-flags-tests.c', 'fd-client.c', 'fd-protocol.h', 'fd-facade.c',
        'fd-table.c', 'fd-bindings.h', 'fd-write.c', 'fd-libc.c', 'fd-query-native.h',
        'fd-query-native.inc', 'fd-query-creation-tests.c', 'fd-hash-native.c',
        'fd-query-metadata-tests.c', 'fd-import-metadata-owner.rs',
        'import-namespace.rs', 'query-store.rs', 'fd-import-stdio-tests.c',
        'fd-zsh-external.c', 'fd-zsh-external.h', 'fd-context.c', 'fd-context.h',
        'fd-session.c')]
    musl = args.musl_source / 'src/stdio/__stdio_write.c' if args.musl_source else None
    if musl:
        if sha(musl) != '9a3f5c2e4b226552afe7b527569a5eeb08d66df59d5bf14bb9fbda01f2d8cdcd':
            parser.error('musl stdio write source changed')
        sources.append(musl)
    pins = {str(p): sha(p) for p in sources}
    commands = []
    deadline = time.monotonic() + 180
    def checkpoint(status):
        (evidence / 'result.json').write_text(json.dumps(dict(status=status,
            sources=pins, commands=commands, compiler=tool,
            rust_compiler=tools['rustc'], guest_executed=False), indent=2) + '\n')

    with tempfile.TemporaryDirectory(prefix='query-file-', dir=ROOT / 'userland/build') as folder:
        work = Path(folder)
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work)}

        def run(argv, label):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('query FILE control deadline')
            argv = list(map(str, argv))
            row = dict(label=label, command=argv, passed=False)
            commands.append(row)
            checkpoint('running')
            try:
                output = run_tool(argv, env, evidence / (label + '.log'),
                                  timeout=min(30, remaining), limit=65536, cwd=ROOT)
            except (subprocess.SubprocessError, OSError, RuntimeError):
                checkpoint('failed')
                raise
            row.update(passed=True, output_sha256=hashlib.sha256(output).hexdigest())
            checkpoint('running')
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
        def extract(text, signature):
            start = text.index(signature)
            opening = text.index('{', start)
            depth, end = 1, opening + 1
            while depth:
                depth += (text[end] == '{') - (text[end] == '}')
                end += 1
            return text[start:end] + '\n'

        # Observe real import Namespace nodes and encode their metadata through
        # the actual import_meta body. Native/backend leaves are not exercised.
        imported = extract((F / 'query-store.rs').read_text(), '    fn import_meta(')
        (work / 'query-import-metadata-function.inc').write_text('impl Source {\n' + imported + '}\n')
        env['AEFD_METADATA_FUNCTION'] = str(work / 'query-import-metadata-function.inc')
        bridge = work / 'libimport_metadata.a'
        run([rustc, '--edition=2024', '-Dwarnings', '-Dunsafe_op_in_unsafe_fn',
             '--crate-type=staticlib', '-Cpanic=abort', '-L', work,
             F / 'fd-import-metadata-owner.rs', '-o', bridge], 'metadata-owner-build')
        native = (F / 'fd-hash-native.c').read_text()
        metadata_bodies = ''.join(extract(native, signature) for signature in
                                  ('static int64_t exchange(', 'static int metadata('))
        (work / 'query-metadata-functions.inc').write_text(metadata_bodies)
        for profile in ('inspect', 'import', 'query', 'hash'):
            selected = ['-DAEFD_PACKAGE_IMPORT'] if profile == 'import' else []
            if profile == 'inspect':
                selected = ['-DAEFD_PACKAGE_IMPORT', '-DAEFD_RESCUE_INSPECT', '-DAEFD_ZSH_HELPER_ENTRY']
            metadata_flags = [flag for flag in flags
                              if profile != 'hash' or flag != '-DAEFD_PACKAGE_QUERY']
            binary = work / (profile + '-metadata')
            run([*metadata_flags, *selected, F / 'fd-query-metadata-tests.c',
                 F / 'fd-client.c', bridge, '-o', binary], profile + '-metadata-build')
            print(run([binary], profile + '-metadata').decode(), end='')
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
        if musl:
            external = (F / 'fd-zsh-external.c').read_text()
            adapter = ''.join(extract(external, signature) for signature in
                              ('static long libc_result(', 'static int outside_context('))
            # Conditional alternatives repeat an opening brace in this body;
            # its existing following section is the exact extraction boundary.
            start = external.index('long aether_zsh_vector_write(')
            end = external.index('\n#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS', start)
            adapter += external[start:end] + '\n'
            (work / 'query-stdio-adapter-functions.inc').write_text(adapter)
            stdio = musl.read_text()
            call = 'syscall(SYS_writev, f->fd, iov, iovcnt)'
            assert stdio.count(call) == 1
            stdio = extract(stdio, 'size_t __stdio_write(').replace('__stdio_write(', 'aefd_test_stdio_write(')
            stdio = stdio.replace(call, 'aether_zsh_vector_write(f->fd, iov, iovcnt)')
            (work / 'query-musl-write-function.inc').write_text(stdio)
            for profile in ('import', 'query', 'hash'):
                selected = ['-DAEFD_PACKAGE_IMPORT'] if profile == 'import' else []
                stdio_flags = [flag for flag in flags
                               if profile != 'hash' or flag != '-DAEFD_PACKAGE_QUERY']
                binary = work / (profile + '-stdio')
                run([*stdio_flags, *selected, '-Wno-sign-compare',
                     *(F / name for name in ('fd-import-stdio-tests.c', 'fd-context.c',
                                             'fd-session.c', 'fd-write.c', 'fd-client.c')),
                     '-o', binary], profile + '-stdio-build')
                print(run([binary], profile + '-stdio').decode(), end='')
    if any(sha(Path(p)) != pin for p, pin in pins.items()):
        raise ValueError('query FILE control source changed')
    (evidence / 'result.json').write_text(json.dumps(dict(status='passed',
        scope='Actual FILE codec/table/write, metadata, F_GETFL, creation and selected stdio source controls with host leaves',
        sources=pins, commands=commands, compiler=tool,
        fcntl_body_sha256=hashlib.sha256(body.encode()).hexdigest(),
        creation_body_sha256=creation_pins,
        metadata_body_sha256=hashlib.sha256(metadata_bodies.encode()).hexdigest(),
        import_metadata_body_sha256=hashlib.sha256(imported.encode()).hexdigest(),
        rust_compiler=tools['rustc'],
        stdio_controls='passed' if musl else 'not selected; requires --musl-source',
        stdio_adapter_body_sha256=hashlib.sha256(adapter.encode()).hexdigest() if musl else None,
        stdio_write_body_sha256=hashlib.sha256(stdio.encode()).hexdigest() if musl else None,
        creation_mode_width='32-bit target musl signature emulation; not a host ABI check',
        guest_executed=False), indent=2) + '\n')
    print('FILE, metadata, status flag and creation controls passed')


if __name__ == '__main__':
    main()
