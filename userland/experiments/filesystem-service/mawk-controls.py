#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused flat mawk custody/engine host controls; no build image or guest."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
F = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools-lock', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--group', action='append', choices=('hash', 'custody', 'policy', 'bootstrap', 'c', 'builder', 'query'))
    args = parser.parse_args()
    groups = set(args.group or ('hash','custody','policy','bootstrap','c','builder'))
    tools = json.loads(args.tools_lock.read_text())['tools']
    rustc = Path(tools['rustc']['path'])
    if hashlib.sha256(rustc.read_bytes()).hexdigest() != tools['rustc']['sha256']:
        parser.error('rustc identity changed')
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True)
    started = time.monotonic()
    outcomes = []
    commands = []
    sources = [Path(__file__).resolve(), ROOT/'sys-init/scripts/bounded_tools.py',
        ROOT/'sys-init/prototypes/native-filesystem-session/hash_assets.rs',
        ROOT/'user/storage/openzfs-volume/zpl-mutate.c', ROOT/'user/storage/openzfs-volume/zpl-mutate.h']
    sources += [F/name for name in ('hash-paths.rs','hash-readonly.rs','file-descriptions.rs',
        'hash-readonly-tests.rs','mawk-readonly-tests.rs','owner.rs','package-hash-policy.rs',
        'package-mawk-policy-tests.rs','native-hash.rs','package-mawk-bootstrap-tests.rs',
        'home-native-result.rs','namespace-bridge.rs','home-native.h','package-mawk-c-controls.c',
        'home_engine_build.py','home_engine_build_tests.py')]
    if 'query' in groups:
        sources += [F/name for name in ('package-query-policy.rs', 'query-directory-policy.rs',
            'query-directory-service.rs', 'native-query.rs', 'query-directory-controls.c',
            'query-home-result-tests.c')]
        sources += [ROOT/'user/storage/openzfs-volume/zpl-query.inc',
            ROOT/'sys-init/scripts/package_query_payload.py']
    identities = {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    with tempfile.TemporaryDirectory(prefix='mawk-controls-', dir=ROOT / 'userland/build') as tmp:
        work = Path(tmp)
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work)}
        env.update({f'AETHER_PACKAGE_MAWK_{name}_BYTES': str(n) for name, n in zip(
            ('DRIVER', 'TOOL', 'SCHEMA', 'VIEW', 'RECORD', 'DATABASE'), (221,270264,3101,1757,1208,270))})
        env.update(AETHER_PACKAGE_HASH_SEED_MUTATIONS='78', AETHER_PACKAGE_HASH_DIRNAME_BYTES='25', AETHER_PACKAGE_HASH_SHA256SUM_BYTES='31')
        def run(argv, label):
            remaining = 180 - (time.monotonic() - started)
            if remaining <= 0:
                raise RuntimeError('focused controls aggregate deadline')
            output = run_tool(list(map(str, argv)), env, evidence / (label + '.log'),
                              timeout=min(30, remaining), limit=64*1024, cwd=ROOT)
            outcomes.append(label)
            commands.append(dict(label=label, command=list(map(str,argv)),
                                 output_sha256=hashlib.sha256(output).hexdigest()))
            return output
        def rust(source, name, cfg, deps=(), test=None):
            output = work / (name if test is not None else 'lib'+name+'.rlib')
            argv = [rustc, '--edition=2024', '-Dwarnings', '-Dunsafe_op_in_unsafe_fn',
                    '-Ldependency='+str(work)]
            argv += ['--test'] if test is not None else ['--crate-type=rlib','--crate-name='+name]
            for selection in cfg:
                argv += ['--cfg', selection]
            for dep in deps:
                argv += ['--extern', dep+'='+str(work/('lib'+dep+'.rlib'))]
            run([*argv, source, '-o', output], name+'-build')
            if test is not None:
                text = run([output, *([test] if test else [])], name).decode()
                print(text, end='')
        shared = {r[0]:r for r in json.loads((ROOT/'sys-init/scripts/r1-zsh-owner-profiles.json').read_text())['shared']}
        for name in ('filesystem_metadata','filesystem_policy','filesystem_service','filesystem_client'):
            _, source, _, cfg, deps = shared[name]
            rust(ROOT/source, name, (*cfg, 'fs_package_hash', 'fs_package_hash_cold') if name=='filesystem_client' else cfg, deps)
        for kind, extra in [('hash',()),('mawk',('fs_package_mawk',))]:
            if ('hash' if kind=='hash' else 'custody') not in groups:
                continue
            rust(F/'hash-readonly.rs', kind+'-custody', ('fs_package_hash','fs_in_place',*extra),
                 ('filesystem_client','filesystem_service'), test='')
        builder = runpy.run_path(str(F/'home_engine_build.py'))
        for role in ('seed','cold'):
            if 'policy' not in groups and not (role=='cold' and 'bootstrap' in groups):
                continue
            cfg = builder['HASH_SEED_PROFILE'] + (('fs_package_hash_cold',) if role=='cold' else ()) + ('fs_package_mawk',)
            if 'policy' in groups:
                rust(F/'owner.rs', 'mawk-policy-'+role, cfg, ('filesystem_metadata',), test='package_hash_policy::mawk_tests')
            if role == 'cold' and 'bootstrap' in groups:
                rust(F/'owner.rs', 'filesystem_policy', cfg, ('filesystem_metadata',))
                rust(F/'bridge.rs', 'filesystem_bridge', cfg, ('filesystem_metadata','filesystem_policy'))
                rust(F/'package-mawk-bootstrap-tests.rs', 'mawk-bootstrap', cfg,
                     ('filesystem_metadata','filesystem_policy','filesystem_bridge'), test='')
        if 'query' in groups:
            env.update(AETHER_PACKAGE_QUERY_AWK_BYTES='270264', AETHER_PACKAGE_QUERY_TOYBOX_BYTES='208088')
            for role in ('seed1', 'seed2', 'cold'):
                cfg = builder['select_profile'](False, False, False, False, False, 0, query_role=role)
                env['AETHER_PACKAGE_HASH_SEED_MUTATIONS'] = '78' if role == 'seed1' else '75'
                rust(F/'owner.rs', 'query-policy-'+role, cfg, ('filesystem_metadata',), test='query_')
        if 'c' in groups or 'query' in groups:
            clang=Path(tools['clang']['path'])
            if hashlib.sha256(clang.read_bytes()).hexdigest()!=tools['clang']['sha256']:
                raise ValueError('clang identity changed')
            source=(ROOT/'user/storage/openzfs-volume/zpl-mutate.c').read_text()
            start=source.index('int aether_zpl_create_hash_executable(')
            opening=source.index('{',start); end=opening+1; depth=1
            while depth:
                depth+=(source[end]=='{')-(source[end]=='}'); end+=1
            selected=source[start:end]+'\n'
            (work/'mawk-create-function.inc').write_text(selected)
            sdk=subprocess.check_output(['/usr/bin/xcrun','--show-sdk-path'],text=True).strip()
            for profile in (('hash','mawk') if 'c' in groups else ()) + (('query-first','query-second') if 'query' in groups else ()):
                for cold in (False,True):
                    name=profile+('-cold' if cold else '-seed')+'-create'
                    output=work/name
                    flags=['-DAETHER_FS_PACKAGE_HASH']+(['-DAETHER_FS_PACKAGE_MAWK'] if profile=='mawk' else [])+(['-DAETHER_FS_PACKAGE_HASH_COLD'] if cold else [])
                    if profile.startswith('query-'):
                        flags.append('-DAETHER_FS_PACKAGE_QUERY')
                        if profile == 'query-second':
                            flags.append('-DAETHER_FS_PACKAGE_QUERY_SECOND')
                    run([clang,'--no-default-config','-std=c17','-Wall','-Wextra','-Werror',
                         '-Wno-unused-function','-isysroot',sdk,*flags,'-I'+str(work),
                         '-I'+str(ROOT/'user/storage/openzfs-volume'),F/'package-mawk-c-controls.c',
                         '-o',output],name+'-build')
                    run([output],name)
            if 'query' in groups:
                output = work/'query-directory'
                run([clang, '--no-default-config', '-std=c17', '-Wall', '-Wextra', '-Werror',
                    '-isysroot', sdk, '-fsanitize=undefined', '-fno-sanitize-recover=all',
                    F/'query-directory-controls.c', '-o', output], 'query-directory-build')
                run([output], 'query-directory')
                for role, selection in [('second', '-DAETHER_FS_PACKAGE_QUERY_SECOND'),
                                        ('cold', '-DAETHER_FS_PACKAGE_HASH_COLD')]:
                    output = work / ('query-result-' + role)
                    run([clang, '--no-default-config', '-std=c17', '-Wall', '-Wextra', '-Werror',
                        '-isysroot', sdk, '-DAETHER_FS_PACKAGE_HASH', '-DAETHER_FS_PACKAGE_QUERY',
                        '-DAETHER_PACKAGE_HASH_SEED_MUTATIONS=75', selection,
                        '-I' + str(F), '-I' + str(ROOT/'user/storage/service-runtime'),
                        F/'query-home-result-tests.c', '-o', output], 'query-result-'+role+'-build')
                    run([output], 'query-result-' + role)
        if 'builder' in groups or 'query' in groups:
            run([sys.executable, '-m', 'unittest', str(F/'home_engine_build_tests.py')], 'mawk-engine-builder')
    if any(hashlib.sha256(Path(p).read_bytes()).hexdigest()!=digest for p,digest in identities.items()):
        raise ValueError('focused control source changed during checks')
    (evidence/'result.json').write_text(json.dumps(dict(outcome='pass', checks=outcomes,
        sources=identities, commands=commands, groups=sorted(groups),
        toolchain_sha256=hashlib.sha256(args.tools_lock.read_bytes()).hexdigest(),
        guest_executed=False, elapsed_seconds=round(time.monotonic()-started,3)), indent=2)+'\n')


if __name__ == '__main__':
    main()
