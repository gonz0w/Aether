#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build the desktop's musl pthread workload offline, without launching it."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'userland/experiments/native-service-runtime'


def build(output_path, sdk_path, *, owner_bootstrap=False):
    output = Path(output_path).resolve()
    sdk = Path(sdk_path).resolve()
    if output.exists():
        raise ValueError('output already exists')
    output.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / 'userland/build').mkdir(exist_ok=True)
    spec = importlib.util.spec_from_file_location('desktop_runtime', RUNTIME / 'build.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    deadline = time.monotonic() + 300
    tools = json.loads((sdk / 'tools.lock.json').read_text())['tools']
    with tempfile.TemporaryDirectory(prefix='desktop-runtime-', dir=ROOT / 'userland/build') as temporary:
        work = Path(temporary)
        runtime = module.build(sdk, work / 'runtime', desktop=True)
        obj = work / 'app.o'

        def run(args):
            subprocess.run(list(map(str, args)), check=True,
                           timeout=max(1, deadline - time.monotonic()))

        run([tools['clang']['path'], '--no-default-config', '--target=x86_64-linux-musl',
             '--sysroot=' + str(work / 'empty-root'), '-std=c17', '-O2',
             '-ffreestanding', '-fno-builtin', '-fstack-protector-strong',
             '-nostdinc', '-isystem', sdk / 'stage/usr/include', '-I', RUNTIME,
             '-Wall', '-Wextra', '-Werror',
             *(['-DAETHER_OWNER_BOOTSTRAP'] if owner_bootstrap else []),
             '-c', Path(__file__).with_name('pthread_app.c'),
             '-o', obj])
        lib = sdk / 'stage/usr/lib'
        run([tools['lld']['path'], '-static', '-z', 'noexecstack', '--no-undefined',
             lib / 'crt1.o', lib / 'crti.o', obj, '--whole-archive',
             runtime / 'libaether_runtime.a', '--no-whole-archive', lib / 'libc.a',
             lib / 'crtn.o', '-o', output])
        receipt = json.loads((runtime / 'build.json').read_text())
        receipt['application_sha256'] = module.sha(output)
        receipt['application_source_sha256'] = module.sha(Path(__file__).with_name('pthread_app.c'))
        receipt['builder_sha256'] = module.sha(Path(__file__))
        receipt['application_bytes'] = output.stat().st_size
        receipt['owner_bootstrap'] = owner_bootstrap
        output.with_suffix('.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--owner-bootstrap', action='store_true')
    args = parser.parse_args()
    print(build(args.output, args.sdk, owner_bootstrap=args.owner_bootstrap))
