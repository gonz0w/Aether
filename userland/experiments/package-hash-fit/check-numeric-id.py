#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check actual Toybox numeric-id source with controlled host identity leaves."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'generated', 'tools-lock', 'work'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    work = args.work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build'):
        parser.error('work must be fresh under userland/build')
    work.mkdir(mode=0o700)
    (work / 'tmp').mkdir()
    environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work / 'tmp')}
    report = dict(scope='actual-source host identity controls; no native evidence', commands=[], cases=[])
    deadline = time.monotonic() + 180

    def save():
        (work / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, cwd, selected_env, expected=0):
        argv = list(map(str, argv))
        label = str(len(report['commands']))
        row = dict(argv=argv, log=label + '.log', expected=expected)
        report['commands'].append(row)
        save()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('numeric-id control aggregate deadline')
        try:
            data = run_tool(argv, selected_env, work / row['log'],
                            timeout=min(30, remaining), limit=65536, cwd=cwd)
            status = 0
        except subprocess.CalledProcessError as error:
            data = (work / row['log']).read_bytes()
            status = error.returncode
        row['status'] = status
        save()
        if status != expected:
            raise ValueError('unexpected control status for ' + label)
        return data

    try:
        source = json.loads((HERE.parent / 'toybox-reference/source.lock.json').read_text())
        tool = json.loads(args.tools_lock.read_text())['tools']['clang']
        if sha(args.archive) != source['sha256'] or sha(Path(tool['path'])) != tool['sha256']:
            raise ValueError('source or compiler identity changed')
        generated = args.generated.resolve(strict=True)
        if '#define CFG_ID 1' not in (generated / 'config.h').read_text():
            raise ValueError('enabled actual id generated config required')
        report.update(source=source, compiler=tool, checker_sha256=sha(Path(__file__)),
                      harness_sha256=sha(HERE / 'id-numeric-control.c'),
                      generated={p.name: sha(p) for p in generated.iterdir() if p.is_file()})
        with tarfile.open(args.archive) as archive:
            archive.extractall(work, filter='data')
        tree = work / ('toybox-' + source['version'])
        (tree / 'generated').symlink_to(generated)
        pristine = work / 'id-pristine.c'
        pristine.write_bytes((tree / 'toys/posix/id.c').read_bytes())
        spec = importlib.util.spec_from_file_location('package_tools', HERE / 'build.py')
        producer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(producer)
        report['patch'] = producer.apply_id_patch(tree, run)
        sdk = run(['/usr/bin/xcrun', '--show-sdk-path'], work, environment).decode().splitlines()[-1]
        common = [tool['path'], '--no-default-config', '--target=arm64-apple-macos',
                  '-isysroot', sdk, '-Oz', '-ffunction-sections', '-fdata-sections',
                  '-funsigned-char', '-fno-strict-aliasing', '-Werror=implicit-function-declaration',
                  '-Wno-pointer-sign', '-Wno-string-plus-int', '-Wno-deprecated-declarations',
                  '-Wno-invalid-source-encoding', '-I' + str(tree), '-DTOYBOX_VERSION="0.8.14"']
        applets = [tree / ('toys/posix/' + name + '.c') for name in
                   ('cat', 'dirname', 'find', 'ls', 'rm', 'sort')]
        applets += [tree / 'toys/lsb/mktemp.c', tree / 'toys/lsb/md5sum.c']
        objects = []
        for number, path in enumerate([tree / 'main.c', *applets, *sorted((tree / 'lib').glob('*.c'))]):
            obj = work / (str(number) + '.o')
            run([*common, '-c', path, '-o', obj], work, environment)
            objects.append(obj)
        double = work / 'identity.o'
        run([*common, '-std=c17', '-Wall', '-Wextra', '-Werror', '-c',
             HERE / 'id-numeric-control.c', '-o', double], work, environment)
        observations = {}
        for variant, path in (('pristine', pristine), ('patched', tree / 'toys/posix/id.c')):
            obj = work / (variant + '.o')
            run([*common, '-c', path, '-o', obj], work, environment)
            binary = work / variant / 'id'
            binary.parent.mkdir()
            run([*common, '-Wl,-dead_strip', *objects, obj, double, '-o', binary], work, environment)
            rows = []
            for database in ('absent', 'io-error', 'present'):
                for options in (['-u'], ['-ru'], ['-un'], ['-u', 'named']):
                    selected = variant + '-' + database + '-' + str(len(rows))
                    log = work / (selected + '.lookups')
                    expected = 0 if database == 'present' or variant == 'patched' and options == ['-u'] else 1
                    data = run([binary, *options], work,
                               dict(environment, AETHER_ID_DATABASE=database, AETHER_ID_LOOKUPS=str(log)),
                               expected=expected)
                    lookups = log.read_text() if log.exists() else ''
                    row = dict(database=database, options=options, status=expected,
                               output=data.decode('ascii'), lookups=lookups)
                    if options == ['-u'] and variant == 'patched':
                        if data != b'2000\n' or lookups:
                            raise ValueError('numeric uid did not use actual effective identity')
                    rows.append(row)
                    report['cases'].append(dict(variant=variant, **row))
                    save()
            observations[variant] = rows
        for row in observations['pristine']:
            if row['options'] == ['-u']:
                if row['lookups'] != 'uid=2000\n':
                    raise ValueError('pristine numeric uid did not reproduce its passwd dependency')
                expected = '2000\n' if row['database'] == 'present' else 'id: bad uid 2000\n'
                if row['output'] != expected:
                    raise ValueError('pristine numeric uid result changed')
        for before, after in zip(observations['pristine'], observations['patched']):
            if before['options'] != ['-u'] and before != after:
                raise ValueError('neighboring identity mode changed')
        report['status'] = 'passed'
        save()
    except Exception as error:
        report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        save()
        raise
    print(json.dumps(dict(status='passed', cases=len(report['cases']))))


if __name__ == '__main__':
    main()
