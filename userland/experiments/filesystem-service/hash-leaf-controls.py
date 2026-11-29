#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused hash consumer controls; host fixtures are not native qualification."""
import argparse
import ast
import hashlib
import importlib.util
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import tarfile

ROOT = Path(__file__).resolve().parents[3]
F = Path(__file__).resolve().parent
S = ROOT / 'sys-init/prototypes/native-filesystem-session'
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def hash_open_controls(rustc, clang, sdk, work, run):
    """Actual bound open/dup2 routes and production path policy; no Rust suite."""
    policy = work / 'libhash-open-policy.a'
    run([rustc, '--edition=2024', '-Dwarnings', '-Cpanic=abort', '-O',
         '--crate-type=staticlib', F / 'fd-hash-open-policy-tests.rs', '-o', policy],
        'hash-open-policy-build')
    bodies = {}
    def body(source, name):
        text = source.read_text()
        matches = list(re.finditer(r'(?m)^(?:static )?(?:int|int64_t) ' + re.escape(name) + r'\(', text))
        assert len(matches) == 1, (source, name)
        start = matches[0].start()
        opening = text.index('{', start)
        depth, end = 1, opening + 1
        while depth:
            depth += (text[end] == '{') - (text[end] == '}')
            end += 1
        value = text[start:end] + '\n'
        bodies[name] = hashlib.sha256(value.encode()).hexdigest()
        return value
    # Extract unchanged open bodies to exclude unrelated target-only termios/stat
    # layouts from this host test. The selected bodies retain their actual code.
    libc = work / 'hash-open-libc.c'
    libc.write_text('#include "fd-libc.h"\n#include <errno.h>\n' + ''.join(
        body(F / 'fd-libc.c', name) for name in ('aefd_libc_open', 'aefd_libc_fcntl')))
    native = work / 'hash-open-native.c'
    native.write_text('#define _GNU_SOURCE\n#include "fd-hash-native.h"\n'
                      '#include "fd-zsh-external.h"\n#include "fd-libc.h"\n'
                      '#include <errno.h>\n#include <string.h>\n' + ''.join(
                          body(F / 'fd-hash-native.c', name)
                          for name in ('result', 'enter', 'aefd_hash_open')))
    common = [clang, '--no-default-config', '-std=c17', '-O2', '-Wall', '-Wextra', '-Werror',
              '-isysroot', sdk, '-DO_LARGEFILE=0', '-DAEFD_LIBC_HOST_TEST',
              '-DAEFD_EXTERNAL_STARTUP', '-DAEFD_TERMINAL_CANONICAL_BINDINGS',
              '-DAEFD_ZSH_PROCESS_BINDINGS', '-DAEFD_ZSH_FILESYSTEM_BINDINGS',
              '-ffunction-sections', '-fdata-sections', '-Wl,-dead_strip',
              # Host mode_t may be narrower than int. Do not exercise O_CREAT
              # through these host variadic bindings; target musl stays exact.
              '-Wno-varargs']
    common += ['-I' + str(F)]
    units = ('fd-hash-open-tests', 'fd-libc-bindings', 'fd-zsh-external',
             'fd-context', 'fd-session', 'fd-client', 'fd-facade', 'fd-table',
             'fd-routing', 'fd-write', 'fd-pipe', 'fd-replace', 'fd-native')
    for selected in ('hash', 'hash-tool', 'generic'):
        flags = ['-DAEFD_PACKAGE_HASH'] if selected.startswith('hash') else []
        if selected == 'hash-tool':
            flags.append('-DAEFD_ZSH_HELPER_ENTRY')
        output = work / (selected + '-bound-open')
        run([*common, *flags, *(F / (name + '.c') for name in units), libc,
             *([native] if selected.startswith('hash') else []), policy, '-o', output],
            selected + '-bound-open-build')
        print(run([output], selected + '-bound-open').decode(), end='')
    return bodies


def hash_pipe_read_controls(rustc, clang, sdk, work, run):
    """Real C stream frames consumed by the unchanged Rust pipe owner."""
    libraries = {}
    for name, source, deps in (
            ('abi29_dispatch_core', S / 'lib.rs', ()),
            ('fd_startup', S / 'fd_startup.rs', ('abi29_dispatch_core',)),
            ('fork_streams', S / 'fork_streams.rs', ('fd_startup',))):
        output = work / ('lib' + name + '.rlib')
        command = [rustc, '--edition=2024', '-Dwarnings', '-Cpanic=abort', '-O',
                   '--crate-type=rlib', '--crate-name=' + name,
                   '-Ldependency=' + str(work), '--cfg', 'native_package_hash']
        for dep in deps:
            command += ['--extern', dep + '=' + str(libraries[dep])]
        run([*command, source, '-o', output], 'pipe-read-' + name)
        libraries[name] = output
    policy = work / 'libhash-pipe-read.a'
    run([rustc, '--edition=2024', '-Dwarnings', '-Dunsafe_op_in_unsafe_fn',
         '-Cpanic=abort', '-O', '--crate-type=staticlib', '-Ldependency=' + str(work),
         '--extern', 'fork_streams=' + str(libraries['fork_streams']),
         F / 'fd-hash-pipe-read-tests.rs', '-o', policy], 'pipe-read-rust-build')
    for selected in ('hash', 'hash-tool', 'legacy'):
        flags = ['-DAEFD_PACKAGE_HASH'] if selected.startswith('hash') else []
        if selected == 'hash-tool':
            flags.append('-DAEFD_ZSH_HELPER_ENTRY')
        output = work / (selected + '-pipe-read')
        run([clang, '--no-default-config', '-std=c17', '-O2', '-Wall', '-Wextra',
             '-Werror', '-isysroot', sdk, '-DAEFD_TERMINAL_SIGNAL_BINDINGS',
             *flags, '-I' + str(F), '-ffunction-sections', '-fdata-sections',
             '-Wl,-dead_strip', F / 'fd-hash-pipe-read-tests.c', F / 'fd-native.c',
             policy, '-o', output], selected + '-pipe-read-build')
        print(run([output], selected + '-pipe-read').decode(), end='')


def hash_pipe_create_controls(clang, sdk, work, run):
    """Actual C create receipt validation; transport observations are controlled."""
    for selected in ('hash', 'hash-tool', 'legacy'):
        flags = ['-DAEFD_PACKAGE_HASH'] if selected.startswith('hash') else []
        if selected == 'hash-tool':
            flags.append('-DAEFD_ZSH_HELPER_ENTRY')
        output = work / (selected + '-pipe-create')
        run([clang, '--no-default-config', '-std=c17', '-O2', '-Wall', '-Wextra',
             '-Werror', '-isysroot', sdk, *flags, '-I' + str(F),
             '-ffunction-sections', '-fdata-sections', '-Wl,-dead_strip',
             F / 'fd-hash-pipe-create-tests.c', F / 'fd-native.c', '-o', output],
            selected + '-pipe-create-build')
        print(run([output], selected + '-pipe-create').decode(), end='')


def hash_input_controls(clang, sdk, work, run):
    """Pinned upstream input, actual read cap and selected configure expression."""
    builder_source = F / 'r1-zsh-source.py'
    spec = importlib.util.spec_from_file_location('zsh_source_input', builder_source)
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    manifest = json.loads(builder.MANIFEST.read_text())
    pin = next(row for row in manifest['sources'] if row['name'] == 'zsh')
    archive = ROOT / '.deps/source-inputs' / Path(pin['archive']).name
    assert builder.digest(archive) == pin['sha256'], 'Zsh archive pin'
    with tarfile.open(archive) as source:
        members = [m for m in source.getmembers() if m.name.endswith('/Src/input.c')]
        assert len(members) == 1 and members[0].isfile()
        upstream = source.extractfile(members[0]).read().decode()

    def function(text, signature):
        start = text.index(signature)
        opening = text.index('{', start)
        depth, end = 1, opening + 1
        while depth:
            depth += (text[end] == '{') - (text[end] == '}')
            end += 1
        return text[start:end] + '\n'

    (work / 'input-upstream.inc').write_text(
        function(upstream, 'void\nshinbufreset(void)') +
        function(upstream, 'static int\nshingetchar(void)'))
    (work / 'input-libc.inc').write_text(function(
        (F / 'fd-libc.c').read_text(), 'int64_t aefd_libc_io('))
    tree = ast.parse(builder_source.read_text())
    profile_builder = next(node for node in tree.body
                           if isinstance(node, ast.FunctionDef) and node.name == 'build_zsh_profile')
    choices = [keyword.value for node in ast.walk(profile_builder)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and isinstance(node.func.value, ast.Name) and node.func.value.id == 'env'
               and node.func.attr == 'update' for keyword in node.keywords
               if keyword.arg == 'zsh_cv_sys_lseek']
    assert len(choices) == 1, 'one actual configure selection'
    selected = compile(ast.Expression(choices[0]), str(builder_source), 'eval')
    for name, profile, expected in (('hash', {'hash_leaf': True}, 'yes'),
                                    ('legacy', {'hash_leaf': False}, 'no'),
                                    ('legacy-no-key', {}, 'no')):
        value = eval(selected, {'__builtins__': {}}, {'profile': profile})
        assert value in ('yes', 'no')
        if name.startswith('legacy'):
            assert value == expected, 'legacy configure value remains no'
        flags = ['-DUSE_LSEEK'] if value == 'yes' else []
        output = work / (name + '-script-input')
        run([clang, '--no-default-config', '-std=c17', '-O2', '-Wall', '-Wextra',
             '-Werror', '-isysroot', sdk, '-I' + str(F), '-I' + str(work),
             '-DEXPECT_BUFFERED=' + ('1' if expected == 'yes' else '0'), *flags,
             F / 'zsh-hash-input-tests.c', '-o', output], name + '-script-input-build')
        print(run([output, ROOT / 'pkg-mgr/mk/verify-metadata.sh'],
                  name + '-script-input').decode(), end='')
        assert value == expected, 'hash buffered configure value'


def hash_command_controls(clang, sdk, work, run):
    """Compare actual old/new command routines and invocation scratch lifetimes."""
    spec = importlib.util.spec_from_file_location('zsh_source_command', F / 'r1-zsh-source.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    manifest = json.loads(builder.MANIFEST.read_text())
    pin = next(row for row in manifest['sources'] if row['name'] == 'zsh')
    archive = ROOT / '.deps/source-inputs' / Path(pin['archive']).name
    assert builder.digest(archive) == pin['sha256']
    with tarfile.open(archive) as source:
        members = [m for m in source.getmembers() if m.name.endswith('/Src/exec.c')]
        assert len(members) == 1 and members[0].isfile()
        original = source.extractfile(members[0]).read()
    previous = work / 'command-exec-original.c'
    previous.write_bytes(original)
    assert builder.digest(previous) == builder.EXEC_SOURCE_SHA256
    for index, (name, pin) in enumerate((
            ('zsh-execute-stack.patch', 'e33a4811689e89ec98c32e21c54e44cbb9a98f18e41bb61f37ada2a3e104f66e'),
            ('zsh-execute-external.patch', builder.EXEC_EXTERNAL_PATCH_SHA256),
            ('zsh-execute-hash-stack.patch', builder.EXEC_HASH_STACK_PATCH_SHA256),
            ('zsh-execute-hash-wait.patch', builder.EXEC_HASH_WAIT_PATCH_SHA256),
            ('zsh-execute-hash-command.patch', builder.EXEC_HASH_COMMAND_PATCH_SHA256))):
        patch = F / name
        assert builder.digest(patch) == pin
        derived = work / ('command-exec-' + str(index) + '.c')
        run([builder.PATCH, '--batch', '--fuzz=0', '-o', derived, previous, patch],
            'command-patch-' + str(index))
        previous = derived
    old = (work / 'command-exec-3.c').read_text()
    new = previous.read_text()
    assert hashlib.sha256(old.encode()).hexdigest() == builder.EXEC_HASH_WAIT_SOURCE_SHA256
    assert hashlib.sha256(new.encode()).hexdigest() == builder.EXEC_HASH_COMMAND_SOURCE_SHA256

    def function(text, name):
        match = re.search(r'(?m)^' + re.escape(name) + r'\(', text)
        assert match, name
        start = text.rfind('\n', 0, match.start() - 1) + 1
        opening = text.index('{', match.start())
        depth, end = 1, opening + 1
        while depth:
            depth += (text[end] == '{') - (text[end] == '}')
            end += 1
        return text[start:end] + '\n'

    results = []
    frames = {}
    for label, text in (('old', old), ('new', new)):
        directory = work / ('command-' + label)
        directory.mkdir()
        declarations = ''
        names = ('execute_path', 'findcmd', 'hashcmd')
        if label == 'new':
            start = text.index('struct aether_command_scratch {')
            declarations = text[start:text.index('};', start) + 2] + '\n'
            names = ('execute_path', 'aether_findcmd', 'findcmd', 'aether_hashcmd', 'hashcmd')
        (directory / 'command-derived.inc').write_text(
            declarations + ''.join(function(text, name) for name in names))
        output = directory / 'command-test'
        flags = ['-DNEW_COMMAND_SCRATCH'] if label == 'new' else []
        run([clang, '--no-default-config', '-std=c17', '-Oz', '-Wall', '-Wextra',
             '-Werror', '-isysroot', sdk, '-I' + str(directory), '-fno-inline',
             '-fstack-usage', *flags, F / 'zsh-hash-command-tests.c', '-o', output],
            'command-' + label + '-build')
        results.append(run([output], 'command-' + label))
        rows = [row.split('\t') for row in output.with_suffix('.su').read_text().splitlines()]
        frame = {row[0].rsplit(':', 1)[-1]: int(row[1]) for row in rows}
        frames[label] = {name: frame[name] for name in names}
    assert results[0] == results[1], 'old/new command decisions, errno, status and search traces'
    assert max(frames['old'].values()) >= 16384, 'old host frame reproduces array reservation'
    assert max(frames['new'].values()) < 16384, 'scratch did not move to another local frame'
    (work / 'command-frame-result.json').write_text(json.dumps(frames, indent=2) + '\n')
    print('ACTUAL_OLD_NEW_COMMAND_BEHAVIOR_AND_LIFETIMES_PASS')


def hash_wait_controls(clang, sdk, work, run):
    """Derived upstream wait and unchanged receipt matching under host leaves."""
    spec = importlib.util.spec_from_file_location('zsh_source', F / 'r1-zsh-source.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    manifest = json.loads(builder.MANIFEST.read_text())
    zsh_pin = next(row for row in manifest['sources'] if row['name'] == 'zsh')
    archive = ROOT / '.deps/source-inputs' / Path(zsh_pin['archive']).name
    assert builder.digest(archive) == zsh_pin['sha256'], 'Zsh archive pin'
    with tarfile.open(archive) as source:
        def read(name):
            members = [m for m in source.getmembers() if m.name.endswith('/Src/' + name)]
            assert len(members) == 1 and members[0].isfile(), name
            return source.extractfile(members[0]).read().decode()
        jobs, signals, execute = (read(name) for name in ('jobs.c', 'signals.c', 'exec.c'))
    jobs_source = work / 'jobs-original.c'
    jobs_source.write_text(jobs)
    patch = F / 'zsh-jobs-hash-wait.patch'
    assert builder.digest(jobs_source) == builder.JOBS_SOURCE_SHA256
    assert builder.digest(patch) == builder.JOBS_HASH_WAIT_PATCH_SHA256
    derived = work / 'jobs-hash-wait.c'
    run([builder.PATCH, '--batch', '--fuzz=0', '-o', derived, jobs_source, patch],
        'hash-wait-jobs-patch')
    assert builder.digest(derived) == builder.JOBS_HASH_WAIT_SOURCE_SHA256
    previous = work / 'exec-original.c'
    previous.write_text(execute)
    assert builder.digest(previous) == builder.EXEC_SOURCE_SHA256
    for name, patch_pin, result_pin in (
            ('stack', 'e33a4811689e89ec98c32e21c54e44cbb9a98f18e41bb61f37ada2a3e104f66e',
             'a75900e130dde28d0a767acdfa46fb74410447642d74b1ca5a6dc628064adaa0'),
            ('external', builder.EXEC_EXTERNAL_PATCH_SHA256, builder.EXEC_EXTERNAL_SOURCE_SHA256),
            ('hash-stack', builder.EXEC_HASH_STACK_PATCH_SHA256, builder.EXEC_HASH_STACK_SOURCE_SHA256),
            ('hash-wait', builder.EXEC_HASH_WAIT_PATCH_SHA256, builder.EXEC_HASH_WAIT_SOURCE_SHA256)):
        patch = F / ('zsh-execute-' + name + '.patch')
        assert builder.digest(patch) == patch_pin
        output = work / ('exec-' + name + '.c')
        run([builder.PATCH, '--batch', '--fuzz=0', '-o', output, previous, patch],
            'hash-wait-exec-' + name)
        assert builder.digest(output) == result_pin
        previous = output
    assert execute.count('waitforpid(pid, 0)') == 2
    assert previous.read_text().count('aether_waitforsubstitution(pid)') == 2
    def function(text, name):
        match = re.search(r'(?m)^(?:static )?int\n' + name + r'\(', text)
        assert match, name
        opening = text.index('{', match.start())
        depth, end = 1, opening + 1
        while depth:
            depth += (text[end] == '{') - (text[end] == '}')
            end += 1
        return text[match.start():end] + '\n'
    text = derived.read_text()
    (work / 'wait-jobs.inc').write_text(''.join(function(text, name) for name in
        ('waitforpid_impl', 'waitforpid', 'aether_waitforsubstitution')))
    start = signals.index('\tfor (;;) {', signals.index(
        '/* check if child returned was from process substitution */'))
    end = signals.index('\tif (cont)', start)
    (work / 'wait-collect.inc').write_text(signals[start:end])
    output = work / 'hash-substitution-wait'
    run([clang, '--no-default-config', '-std=c17', '-O2', '-Wall', '-Wextra', '-Werror',
         '-isysroot', sdk, '-I' + str(work), F / 'zsh-hash-wait-tests.c', '-o', output],
        'hash-wait-build')
    print(run([output], 'hash-wait').decode(), end='')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rustc', type=Path, required=True)
    parser.add_argument('--tools-lock', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    clang_entry = json.loads(args.tools_lock.read_text())['tools']['clang']
    clang = Path(clang_entry['path'])
    if hashlib.sha256(clang.read_bytes()).hexdigest() != clang_entry['sha256']:
        parser.error('clang differs from pinned tool manifest')
    rustc = args.rustc.resolve(strict=True)
    sdk = subprocess.check_output(['/usr/bin/xcrun', '--show-sdk-path'], text=True).strip()
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True)
    env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
    outcomes = []
    with tempfile.TemporaryDirectory(prefix='hash-consumer-', dir=ROOT / 'userland/build') as tmp:
        work = Path(tmp)
        env['TMPDIR'] = str(work)
        number = 0

        def run(command, label):
            nonlocal number
            number += 1
            output = run_tool(list(map(str, command)), env, evidence / f'{number:02d}-{label}.log',
                              timeout=30, limit=64 * 1024, cwd=ROOT)
            outcomes.append(label)
            return output

        def rust(source, name, *, deps=(), cfg=(), test=False, edition='2024'):
            output = work / (name if test else 'lib' + name + '.rlib')
            command = [rustc, '--edition=' + edition, '-Ldependency=' + str(work)]
            command += ['--test'] if test else ['--crate-type=rlib', '--crate-name=' + name]
            for option in cfg:
                command += ['--cfg', option]
            for dep in deps:
                command += ['--extern', f'{dep}={work / ("lib" + dep + ".rlib")}']
            command += [source, '-o', output]
            run(command, name + '-build')
            if test:
                result = run([output], name)
                print(result.decode(), end='')

        profiles = json.loads((ROOT / 'sys-init/scripts/r1-zsh-owner-profiles.json').read_text())
        shared = {row[0]: row for row in profiles['shared']}
        for name in ('filesystem_metadata', 'filesystem_policy', 'filesystem_service', 'filesystem_client'):
            _, source, edition, cfg, deps = shared[name]
            cfg = cfg + (['fs_package_hash', 'fs_package_hash_cold'] if name == 'filesystem_client' else [])
            rust(ROOT / source, name, deps=deps, cfg=cfg, edition=edition)
        rust(S / 'lib.rs', 'abi29_dispatch_core')
        rust(S / 'fd_startup.rs', 'fd_startup', deps=('abi29_dispatch_core',))
        rust(S / 'fork_streams.rs', 'fork_streams', deps=('fd_startup',), cfg=('native_package_hash',))
        rust(S / 'hash_frames_tests.rs', 'hash-frames', deps=('abi29_dispatch_core', 'fd_startup'), test=True)
        rust(S / 'hash_streams_tests.rs', 'hash-streams', deps=('abi29_dispatch_core', 'fd_startup', 'fork_streams'), test=True)
        rust(F / 'hash-readonly.rs', 'hash-files', deps=('filesystem_client', 'filesystem_service'),
             cfg=('fs_package_hash', 'fs_in_place'), test=True)
        common = [clang, '-std=c17', '-Wall', '-Wextra', '-Werror', '-isysroot', sdk,
                  '-DAEFD_PACKAGE_HASH', '-DAEFD_ZSH_PROCESS_BINDINGS', '-DAEFD_ZSH_FILESYSTEM_BINDINGS',
                  '-ffunction-sections', '-fdata-sections', '-Wl,-dead_strip']
        groups = {
            'hash-env': ('fd-hash-env-tests', 'fd-hash-env'),
            'hash-codec': ('fd-hash-codec-tests', 'fd-zsh-process', 'fd-native'),
            'hash-null': ('fd-hash-null-tests', 'fd-client', 'fd-facade', 'fd-table', 'fd-routing', 'fd-write'),
        }
        for name, units in groups.items():
            output = work / name
            run([*common, *(F / (unit + '.c') for unit in units), '-o', output], name + '-build')
            print(run([output], name).decode(), end='')
        hash_open_controls(rustc, clang, sdk, work, run)
        hash_pipe_read_controls(rustc, clang, sdk, work, run)
        hash_pipe_create_controls(clang, sdk, work, run)
        hash_input_controls(clang, sdk, work, run)
        hash_command_controls(clang, sdk, work, run)
        hash_wait_controls(clang, sdk, work, run)
    (evidence / 'result.json').write_text(json.dumps(dict(scope='host-actual-consumer-functions',
        native_run=False, sdk_rebuilt=False, passed=outcomes), indent=2) + '\n')
    print('HASH_CONSUMER_CONTROLS_PASS')


if __name__ == '__main__':
    main()
