# SPDX-License-Identifier: BSD-2-Clause
"""Build the installed X server's descriptor client from the local system sources."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
UNITS = """client facade routing table write pipe replace session redirect native context
startup libc fork-frame fork-stage exec desktop native-trap startup-native libc-bindings
fork-native exec-native desktop-native desktop-io desktop-socket""".split()


def build(sdk, output, *, terminal=False):
    runtime = runpy.run_path(str(HERE.parent / 'native-service-runtime/build.py'))
    seal, _, _, _ = runtime['sealed_sdk'](sdk)
    tools = json.loads((sdk / 'tools.lock.json').read_text())['tools']
    for tool in ('clang', 'ar'):
        if runtime['sha'](Path(tools[tool]['path'])) != tools[tool]['sha256']:
            raise ValueError('tool identity changed ' + tool)
    cc = [tools['clang']['path'], '--no-default-config', '--target=x86_64-unknown-none',
          '-std=c17', '-Oz', '-ffreestanding', '-fno-builtin', '-Wall', '-Wextra', '-Werror',
          '-ffunction-sections', '-fdata-sections', '-fstack-protector-strong',
          '-nostdinc', '-isystem', sdk / 'stage/usr/include', '-DAEFD_FORK_BINDINGS',
          '-DAEFD_EXEC_BINDINGS', '-DAEFD_DESKTOP',
          '-DAEFD_XCB_TERMINAL' if terminal else '-DAEFD_XVFB']
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        objects = []
        for unit in UNITS:
            source = HERE / ('fd-' + unit + '.c')
            obj = Path(tmp) / (source.stem + '.o')
            subprocess.run([*cc, '-c', source, '-o', obj], check=True, timeout=30)
            objects.append(obj)
        archive = Path(tmp) / 'descriptor.a'
        subprocess.run([tools['ar']['path'], 'rcsD', archive, *objects], check=True, timeout=30)
        data = archive.read_bytes()
        with output.open('xb') as stream:
            stream.write(data)
        print(json.dumps(dict(sdk=seal, sha256=hashlib.sha256(data).hexdigest())))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--terminal', action='store_true')
    args = parser.parse_args()
    build(args.sdk.resolve(strict=True), args.output, terminal=args.terminal)
