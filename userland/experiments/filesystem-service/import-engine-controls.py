#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Compile the selected import engine roles and check held-token publication."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool

FEATURES = ('namespace', 'lifetimes', 'mixed', 'wait', 'bulk', 'runtime',
            'activation', 'names', 'directories', 'metadata', 'directory_contexts',
            'home', 'home_wire', 'home_native', 'home_activation', 'package_hash',
            'package_query', 'package_import')
CRATES = (('filesystem_metadata', 'metadata-lib.rs', ()),
          ('filesystem_policy', 'owner.rs', ('filesystem_metadata',)),
          ('filesystem_bridge', 'bridge.rs', ('filesystem_policy', 'filesystem_metadata')),
          ('filesystem_service', 'service.rs', ('filesystem_policy',)),
          ('filesystem_activation', 'activation.rs', ('filesystem_policy', 'filesystem_service')))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools-lock', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    pins = json.loads(args.tools_lock.read_text())
    tools = pins['tools']
    for name in ('rustc', 'clippy-driver'):
        if sha(Path(tools[name]['path'])) != tools[name]['sha256']:
            parser.error(name + ' changed')
    for name, expected in pins['rust_native_libraries'].items():
        if sha(Path(name)) != expected:
            parser.error('native Rust dependency changed')
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    names = ('import-engine-policy.rs', 'owner.rs', 'namespace-policy.rs',
             'namespace-bridge.rs', 'bridge.rs', 'names-service.rs',
             'metadata-service.rs', 'query-directory-policy.rs', 'native-query.rs',
             'native-home.rs', 'home-native-result.rs', 'launch-home-owner.rs',
             'service.rs', 'home_engine_build.py', 'import-diagnostic.rs',
             'channel.rs', 'home-activation.rs')
    frozen = {str(SOURCE / name): sha(SOURCE / name) for name in names}
    report = dict(scope='Focused host controls and target compilation; no pool, image or guest',
                  sources=frozen, commands=[])
    deadline = time.monotonic() + 180
    environment = {'PATH': '/usr/bin:/bin', 'TMPDIR': '/private/tmp', 'LC_ALL': 'C',
                   'AETHER_PACKAGE_IMPORT_ELF_SHA256': 'a' * 64,
                   'AETHER_PACKAGE_IMPORT_LICENSE_SHA256': 'b' * 64}
    for i, n in ((1, 270000), (5, 277840), (12, 1000), (13, 1000),
                 (14, 1000), (15, 200), (17, 27648)):
        environment[f'AETHER_PACKAGE_IMPORT_BYTES_{i}'] = str(n)
    # Sizing placeholders select compiler branches only. Final engine builds
    # must use all actual pinned member lengths and independent bundle pins.
    report['compile_inputs'] = dict(environment)

    def save():
        (evidence / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(argv, label):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('180-second import engine control aggregate')
        row = dict(label=label, argv=list(map(str, argv)))
        report['commands'].append(row)
        save()
        child_env = dict(environment)
        if str(argv[0]) in [tools[name]['path'] for name in ('rustc', 'clippy-driver')]:
            child_env['DYLD_LIBRARY_PATH'] = str(Path(tools['rustc']['path']).parent.parent / 'lib')
        output = run_tool(row['argv'], child_env, evidence / (label + '.log'),
                          timeout=min(30, remaining), limit=65536, cwd=ROOT)
        row.update(passed=True, output_sha256=hashlib.sha256(output).hexdigest())
        save()
        return output

    try:
        with tempfile.TemporaryDirectory(prefix='import-engine-controls-', dir=ROOT / 'userland/build') as temp:
            work = Path(temp)
            for phase in range(1, 9):
                environment['AETHER_PACKAGE_IMPORT_PHASE'] = str(phase)
                environment['AETHER_PACKAGE_HASH_SEED_MUTATIONS'] = str(
                    77 if phase == 1 else 69 if phase == 2 else 64 if phase == 3 else
                    80 if phase == 4 else 2 if phase == 8 else 0)
                flags = ['--edition=2021', '-Dwarnings', '-Dunsafe_op_in_unsafe_fn']
                selected = FEATURES + (('package_import_later',) if phase != 1 else ()) + (
                    ('package_hash_cold',) if phase in (5, 6, 7) else ())
                flags += [arg for feature in selected for arg in ('--cfg', 'fs_' + feature)]
                native_flags = [*flags, '--target=x86_64-unknown-none', '-Copt-level=2',
                                '-Cpanic=abort', '-Ccodegen-units=1', '-Cno-redzone=yes']
                folder = work / str(phase)
                folder.mkdir()

                def deps(names):
                    return ['-Ldependency=' + str(folder), *[arg for name in names for arg in
                        ('--extern', f'{name}={folder}/lib{name}.rlib')]]

                for name, filename, imports in CRATES:
                    safe = ['-Funsafe-code'] if name in ('filesystem_policy', 'filesystem_service', 'filesystem_activation') else []
                    run([tools['rustc']['path'], *native_flags, *safe, *deps(imports),
                         '--crate-type=rlib', '--crate-name', name, SOURCE / filename,
                         '-o', folder / ('lib' + name + '.rlib')], f'phase{phase}-{name}')
                for filename in ('native-home.rs', 'launch-home-owner.rs'):
                    imports = () if filename.startswith('launch-') else tuple(n for n, _, _ in CRATES)
                    run([tools['rustc']['path'], *native_flags, *deps(imports),
                         '--crate-type=lib', '--emit=obj', SOURCE / filename,
                         '-o', folder / (filename + '.o')], f'phase{phase}-{filename}')
                if phase in (1, 2, 3, 4, 5, 6, 7, 8):
                    host = folder / 'host'
                    host.mkdir()
                    host_crates = (CRATES[0], CRATES[1], CRATES[3])
                    for name, filename, imports in host_crates:
                        imports_flags = [arg for dep in imports for arg in ('--extern', f'{dep}={host}/lib{dep}.rlib')]
                        run([tools['rustc']['path'], *flags, '-Ldependency=' + str(host),
                             *imports_flags, '--crate-type=rlib', '--crate-name', name,
                             SOURCE / filename, '-o', host / ('lib' + name + '.rlib')], f'phase{phase}-host-' + name)
                        if name in ('filesystem_policy', 'filesystem_service'):
                            tests = host / (name + '-tests')
                            run([tools['rustc']['path'], *flags, '-Ldependency=' + str(host),
                                 *imports_flags, '--test', '--crate-name', name, SOURCE / filename,
                                 '-o', tests], f'phase{phase}-' + name + '-controls-build')
                            case = 'package_query_policy::tests::import_' if name == 'filesystem_policy' else 'import_'
                            print(run([tests, case, '--nocapture'], f'phase{phase}-' + name + '-controls').decode(), end='')
                    tests = host / 'result-tests'
                    run([tools['rustc']['path'], *flags, '--test',
                         SOURCE / 'home-native-result.rs', '-o', tests], f'phase{phase}-result-controls-build')
                    print(run([tests, 'import_request_tests::', '--nocapture'], f'phase{phase}-result-controls').decode(), end='')
                    # The actual changed bridge gets the project's normal
                    # warnings-as-errors Clippy pass for the mutating role.
                    if phase == 4:
                        run([tools['clippy-driver']['path'], *native_flags,
                         *deps(('filesystem_policy', 'filesystem_metadata')),
                         '--crate-type=rlib', '--crate-name', 'filesystem_bridge',
                             SOURCE / 'bridge.rs', '-o', folder / 'clippy-bridge.rlib'], 'phase4-clippy-bridge')
        if any(sha(Path(path)) != expected for path, expected in frozen.items()):
            raise ValueError('engine sources changed during controls')
        report.update(status='passed-focused-host-and-target', temporary_tree_removed=True)
        save()
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        save()
        raise


if __name__ == '__main__':
    main()
