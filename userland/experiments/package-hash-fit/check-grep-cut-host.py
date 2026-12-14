# SPDX-License-Identifier: BSD-2-Clause
"""Host reference for the development pair. Run on a fresh, trusted local fit."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from build import HERE, ROOT, LINE_PATCH, LINE_SOURCES, check_grep_cut, check_lines, run_tool, sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fit', type=Path, required=True)
    args = parser.parse_args()
    fit = args.fit.resolve()
    if not fit.is_relative_to(ROOT / 'userland/build'):
        parser.error('use a private development-grep-cut fit under userland/build')
    receipt = json.loads((fit / 'receipt.json').read_text())
    if (receipt.get('provider_profile') != 'development-grep-cut'
            or receipt.get('builder_sha256') != sha(HERE / 'build.py')
            or set(receipt['candidates']) != {'grep-cut'}
            or receipt['source']['patches'] not in ([], [LINE_PATCH])
            or receipt.get('status') != 'linked; command grants and native checks required'):
        parser.error('expected an unchanged, locally built grep/cut fit')
    tree = fit / 'grep-cut/toybox-0.8.14'
    patched = bool(receipt['source']['patches'])
    record = receipt.get('line_read_patch', {})
    if (bool(record) != patched or (patched and
            (record['sha256'] != LINE_PATCH or record['before_after'] !=
             {name: list(pair) for name, pair in LINE_SOURCES.items()}))):
        parser.error('inconsistent line-read patch receipt')
    check_lines(tree, patched)
    if sha(tree / '.config') != receipt['candidates']['grep-cut']['config_sha256']:
        parser.error('generated config changed')
    check_grep_cut((tree / '.config').read_text())
    tool = receipt['tools']['clang']
    if sha(Path(tool['path'])) != tool['sha256']:
        parser.error('compiler changed')
    work = fit / 'host-reference'
    work.mkdir(mode=0o700)
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=str(work))
    results = dict(scope='macOS command controls only', fit=sha(fit / 'receipt.json'),
                   compiler=tool, commands=[], cases=[], blockers=[])
    output = work / 'results.json'

    def save():
        output.write_text(json.dumps(results, indent=2) + '\n')

    def run(argv):
        cmd = list(map(str, argv))
        log = work / ('build-%02d.log' % len(results['commands']))
        results['commands'].append(cmd)
        save()
        return run_tool(cmd, env, log, timeout=90, limit=1024*1024, cwd=work)

    sdk = run(['/usr/bin/xcrun', '--show-sdk-path']).decode().splitlines()[-1]
    common = [tool['path'], '--no-default-config', '--target=arm64-apple-macos',
              '-isysroot', sdk, '-Oz', '-ffunction-sections', '-fdata-sections']
    sources = [tree / 'main.c', tree / 'toys/posix/cut.c', tree / 'toys/posix/grep.c',
               *sorted((tree / 'lib').glob('*.c'))]
    fault = HERE / 'line-fault.c'
    results['inputs'] = {str(p.relative_to(ROOT)): sha(p) for p in
                         [*sources, *sorted((tree / 'generated').glob('*.h')),
                          fault, Path(__file__).resolve()]}
    obj = work / 'fault.o'
    run([*common, '-std=c17', '-Wall', '-Wextra', '-Werror', '-c', fault, '-o', obj])
    binary = work / 'grep'
    run([*common, '-funsigned-char', '-fno-strict-aliasing',
         '-Werror=implicit-function-declaration', '-Wno-pointer-sign',
         '-Wno-string-plus-int', '-Wno-invalid-source-encoding',
         '-Wno-deprecated-declarations', '-I' + str(tree), '-DTOYBOX_VERSION="0.8.14"',
         '-Dgetdelim=checked_getdelim', '-Wl,-dead_strip', *sources, obj, '-o', binary])
    shutil.copy(binary, work / 'cut')
    results['binary_sha256'] = sha(binary)
    row = b'S["GENERATE_STDIO_H_FALSE"]=""\n'
    (work / 'config.status').write_bytes(row + b'S["GENERATE_STDINT_H_FALSE"]="#"\n')
    (work / 'manifest rows').write_bytes(
        b'a' * 64 + b'\t3\tusr/bin/grep\n' + b'b' * 64 + b'\t1\tusr/share/a b\n')

    def check(command, args, status, expected, mode='', diagnostic=False):
        cmd = [str(work / command), *args]
        selected = dict(env, AETHER_LINE_FAULT=mode) if mode else env
        result = subprocess.run(cmd, cwd=work, env=selected, timeout=10,
                                stdin=subprocess.DEVNULL, capture_output=True)
        results['cases'].append(dict(argv=cmd, fault=mode, exit=result.returncode,
                                     stdout=result.stdout.decode(), stderr=result.stderr.decode()))
        save()
        err = result.stderr
        if mode:
            marker = f'line control: {mode}\n'.encode()
            if not err.startswith(marker):
                raise ValueError('missing injection marker')
            err = err[len(marker):]
        if (result.returncode != status or result.stdout != expected
                or bool(err) != (diagnostic or bool(mode))):
            results['blockers'].append([command, args, mode])
        save()

    match = ['GENERATE_STDIO_H_FALSE"]=""', 'config.status']
    miss = ['GENERATE_STDINT_H_FALSE"]=""', 'config.status']
    fields = ['-f3', 'manifest rows']
    check('grep', match, 0, row)
    check('grep', miss, 1, b'')
    check('grep', ['-q', *match], 0, b'')
    check('grep', ['pattern', 'absent'], 2, b'', diagnostic=True)
    check('cut', fields, 0, b'usr/bin/grep\nusr/share/a b\n')
    check('cut', ['-f3', 'absent'], 1, b'', diagnostic=True)
    (work / 'empty').write_bytes(b'')
    check('grep', ['pattern', 'empty'], 1, b'')
    check('cut', ['-f3', 'empty'], 0, b'')
    (work / 'last').write_bytes(b'\nx\ty\tend')
    check('cut', ['-f3', 'last'], 0, b'\nend\n')
    check('grep', ['end', 'last'], 0, b'x\ty\tend\n')
    for mode in ('EIO', 'stream'):
        check('grep', match, 2, row, mode)
        check('grep', miss, 2, b'', mode)
        check('grep', ['-h', 'end', 'config.status', 'last'], 2, b'x\ty\tend\n', mode)
        check('cut', fields, 1, b'usr/bin/grep\n', mode)

    for name, argv in [('grep', match), ('cut', fields)]:
        read, write = os.pipe()
        os.close(read)
        with os.fdopen(write, 'wb') as sink:
            result = subprocess.run([str(work / name), *argv], cwd=work, env=env,
                                    timeout=10, stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.PIPE)
        results['cases'].append(dict(argv=[name, *argv], closed_pipe=True,
                                     exit=result.returncode, stderr=result.stderr.decode()))
        if result.returncode == 0:
            results['blockers'].append([name, 'closed pipe'])
        save()

    # Exercise the actual package helper with only these host applets ahead of PATH.
    mk = ROOT / 'pkg-mgr/mk'
    for script in ('phase.sh', 'check-root.sh', 'verify-metadata.sh'):
        results['inputs'][str((mk / script).relative_to(ROOT))] = sha(mk / script)
    root = work / 'fixture'
    root.mkdir(mode=0o700)
    stage = root / 'stage/sample'
    manifest = root / 'manifests/sample.manifest'
    fixture = dict(env, PATH=str(work) + ':' + env['PATH'], HOME=str(work),
                   ROOT=str(root), PKGNAME='sample', PREFIX='/usr',
                   STAGEDIR=str(stage), DESTDIR=str(stage), MANIFEST=str(manifest),
                   WRKDIR=str(root / 'work/sample'), LOGDIR=str(root / 'logs/sample'),
                   DISTDIR=str(root / 'distfiles'), DISTFILE=str(root / 'distfiles/hello-local.txt'))
    results['callers'] = []

    def caller(argv, mode=''):
        child = dict(fixture, AETHER_LINE_FAULT=mode) if mode else fixture
        result = subprocess.run(argv, cwd=work, env=child, timeout=10,
                                stdin=subprocess.DEVNULL, capture_output=True)
        results['callers'].append(dict(argv=list(map(str, argv)), fault=mode,
                                       exit=result.returncode, stdout=result.stdout.decode(),
                                       stderr=result.stderr.decode()))
        save()
        if mode and f'line control: {mode}\n'.encode() not in result.stderr:
            raise ValueError('caller did not reach injected read')
        return result

    caller(['sh', mk / 'check-root.sh', 'init']).check_returncode()
    stage.mkdir(parents=True)
    manifest.parent.mkdir()
    for path in ('a', 'b'):
        (stage / path).write_text(path)
    for mode in ('', 'EIO', 'stream'):
        manifest.write_bytes(b'previous\n')
        result = caller(['sh', mk / 'phase.sh', 'manifest'], mode)
        published = manifest.read_bytes()
        results['callers'][-1]['published'] = published.decode()
        save()
        if (result.returncode != int(bool(mode))
                or published != (b'previous\n' if mode else b'a\nb\n')
                or list(manifest.parent.glob('*.tmp.*'))):
            results['blockers'].append(['manifest', mode])

    # Model only the header decision. The original conditional falls through
    # on any nonzero status. Explicitly distinguish a miss from a failed read.
    for policy in ('conditional', 'checked'):
        script = 'grep "$1" config.status >/dev/null && exit 0\n'
        if policy == 'checked':
            script += 'rc=$?; test "$rc" = 1 || exit "$rc"\n'
        script += 'echo generate'
        for pattern, mode, status, expected in (
                (match[0], '', 0, b''), (miss[0], '', 0, b'generate\n'),
                (match[0], 'EIO', 2, b''), (miss[0], 'stream', 2, b'')):
            result = caller(['sh', '-c', script, policy, pattern], mode)
            if mode and policy == 'conditional':
                results['callers'][-1]['observed_only'] = True
            elif (result.returncode, result.stdout) != (status, expected):
                results['blockers'].append([policy, pattern, mode])
    save()
    if results['blockers']:
        raise SystemExit('BLOCKED: see results.json for command and caller failures')


if __name__ == '__main__':
    main()
