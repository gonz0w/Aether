# SPDX-License-Identifier: BSD-2-Clause
"""Collect the reviewed #246 local payloads without running or installing them."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import tarfile

HERE = Path(__file__).resolve().parent
pkg = runpy.run_path(str(HERE.parents[1] / 'tools/desktop-development.py'))


def member(archive, name, digest):
    with archive.open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != digest:
            raise ValueError(f'archive mismatch {archive}')
        source.seek(0)
        with tarfile.open(fileobj=source) as tar:
            info = tar.getmember(name)
            if not info.isfile() or info.size > 1024 * 1024:
                raise ValueError(f'invalid notice {name}')
            return tar.extractfile(info).read()


def command_receipt(path):
    build = json.loads(pkg['regular'](path.with_suffix('.json')))
    if (build.get('profile') != 'aether-installed-fvwmcommand-v1' or
            build.get('sha256') != pkg['digest'](pkg['regular'](path)) or
            build.get('bytes') != path.stat().st_size):
        raise ValueError('FvwmCommand build receipt mismatch')


def collect(args):
    receipt, _ = pkg['load'](args.payload_receipt, args.receipt_sha256)
    manifest, _ = pkg['load'](args.manifest, receipt['manifest_sha256'])
    packages, _, owners = pkg['plan'](manifest, receipt)
    launch = pkg['manager_launch_inputs'](packages, owners, receipt)
    visible = 'display' in pkg['program_paths'](owners)
    if visible != (args.display is not None) or visible != (args.terminal is not None):
        raise ValueError('display and terminal must match the selection')
    if visible:
        command_receipt(args.go)
    archives = {row['archive']: row['sha256'] for row in manifest['inputs']}
    host = manifest['host_compiler']
    direct = {
        'installed/aether-display': args.display,
        'installed/aether-terminal': args.terminal,
        'installed/Xvfb': args.xserver,
        ('installed/FvwmCommand' if visible else 'installed/go-command-client'): args.go,
        'notices/go-command-client/COPYING.desktop': args.licenses / 'aether-desktop/COPYING',
        'installed/fvwm3': args.pair / 'stage' / pkg['PROGRAMS']['manager'],
        'installed/FvwmMFL': args.pair / 'stage' / pkg['PROGRAMS']['module'],
        'notices/aether/cJSON-LICENSE.txt': args.pair / 'cJSON-LICENSE.txt',
        'notices/aether/compiler-rt-LICENSE.TXT': args.pair / 'compiler-rt-LICENSE.TXT',
        'notices/aether/COPYRIGHT.musl': args.sdk / 'COPYRIGHT.musl',
        'notices/aether/LICENSE': HERE.parents[2] / 'LICENSE',
    }
    direct.update({name: args.manifest.parent / name for name in launch})
    payloads = {}
    for name, pin in receipt['files'].items():
        if name.startswith('notices/fvwm/'):
            data = pkg['regular'](args.licenses / name.removeprefix('notices/fvwm/'))
        elif name.startswith('notices/xvfb/'):
            path = name.removeprefix('notices/xvfb/')
            archive = path.split('/')[0] + '.tar.xz'
            data = member(args.x11 / archive, path, archives[archive])
        elif name == 'notices/go-command-client/LICENSE.go':
            data = member(args.compiler, 'go/LICENSE', host['sha256'])
        else:
            data = pkg['regular'](direct[name])
        if pkg['digest'](data) != pin:
            raise ValueError(f'payload mismatch {name}')
        payloads[name] = data
    args.bundle.mkdir(mode=0o700)
    for name, data in payloads.items():
        path = args.bundle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt-sha256', required=True)
    parser.add_argument('--payload-receipt', type=Path, default=HERE / 'installed.json')
    parser.add_argument('--display', type=Path)
    parser.add_argument('--terminal', type=Path)
    for option in ('manifest', 'xserver', 'go', 'pair', 'licenses', 'sdk', 'x11', 'compiler', 'bundle'):
        parser.add_argument('--' + option, required=True, type=Path)
    collect(parser.parse_args())
