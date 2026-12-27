#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Opt-in development host trial. See docs/ORIGINS-CHOICES.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys

import origins_wc as wc
from origins_wc import require

EXPERIMENTS = wc.PKG.parent / 'userland/experiments'
sys.path.insert(0, str(EXPERIMENTS / 'command-runner'))
from process import run

SDK = '80de91c4b35b7f778885595ac35b283842da8089a161a61f96cec41727878d46'
STOP = b'BLOCKED: native wc startup, providers and link are unbound'
PROFILE = Path(__file__).with_name('wc-headers.sb')
TABLE = b"""#include "generated/config.h"
#define NEWTOY(name,...) APPLET(name)
#define OLDTOY(name,...) APPLET(name)
#include "generated/newtoys.h"
"""
# Fixed development reference from the reviewed #586 generation, not release pins.
HEADERS = {
    'config.h': 'b87a68d325b525ed6b1c2f5d27212a2b63f6057c9a4bb4a5d3e621e96507ad4d',
    'flags.h': '42ea4946da84d15e8699d587b87f34d6f8da79b1090d8aa46916c2f285f450f6',
    'globals.h': '98bf6f4c5d504e0ca000a909b619db6f988de891be0adbb0165f4064568e010f',
    'help.h': '810ef6b0ff17840e0e5cd2b8ebae6bd7f34e3d8f708854abc93f241445ad0a4f',
    'newtoys.h': 'db666e6d67311d788cb09a5619885e4cb021da1c5cb11f1e7b50fe6932a7cde9',
    'tags.h': '54ed6cafb93333f20949bbe690f57abe7809f9337f868d71f07a32411573eb3a',
}
CONFIG = 'c30abf82f6f3d694c8335b2447d1c641ee10e12f80d014b0b87a8687a69120f5'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sdk_inputs(sdk):
    raw = wc.pinned(sdk / 'sdk.json', 65536, SDK)
    usr = sdk / 'stage/usr'
    wc.physical(usr)
    members = json.loads(raw)['members']
    paths = list(usr.rglob('*'))
    require(not any(p.is_symlink() for p in paths)
            and {str(p.relative_to(usr)) for p in paths if not p.is_dir()} == set(members),
            'SDK inventory mismatch')
    for name, digest in members.items():
        wc.pinned(usr / name, 4 << 20, digest)
    return usr


def tools():
    locks = json.loads((EXPERIMENTS / 'musl-reference/tools.lock.json').read_bytes())['tools']
    sed = json.loads((EXPERIMENTS / 'toybox-reference/host-tools.lock.json').read_bytes())['gsed']
    selected = dict(clang=locks['clang'], lld=locks['lld'], sed=sed)
    for name, item in selected.items():
        require(sha(Path(item['path']).read_bytes()) == item['sha256'], 'changed ' + name)
    paths = {name: item['path'] for name, item in selected.items()}
    paths.update(shell='/bin/sh', bash='/bin/bash', sandbox='/usr/bin/sandbox-exec')
    for name, pin in [('shell', 'd09e51b2e41734a435d4f0a884c346aca9b2971a04430a5ff88cbe6aec362d98'),
                      ('bash', '2bb88392d66c4bbc62ee33bcfef8c22ad671a0be5cd6331c263a2f05166ef7b7'),
                      ('sandbox', '7455283df45ef13eaffae9ca3f0063aebf235b1e621e8c95b3609db2e3d7e493')]:
        require(sha(Path(paths[name]).read_bytes()) == pin, 'changed ' + name)
    return paths


def wrapper(path, command, body):
    with path.open('x') as stream:
        stream.write('#!/bin/sh\nset -eu\ncc() { exec ' + shlex.join(command) + ' "$@"; }\n' + body)
    path.chmod(0o700)
    return str(path)


def completed(clean, code, stderr, phase):
    require(clean, 'incomplete process group: ' + phase)
    if phase == 'build':
        require(code == 2 and stderr.rstrip().split(b'\n')[-1] == STOP, 'missing exact pre-link stop')
    else:
        require(code == 0, 'failed ' + phase)


def dispatch(data):
    require(data.strip() == b'APPLET(wc)', 'expected standalone wc only')


def headers(gen):
    wc.private(gen)
    require(HEADERS and {p.name for p in gen.glob('*.h')} == set(HEADERS), 'header inventory')
    for name, digest in HEADERS.items():
        wc.pinned(gen / name, 1 << 20, digest)
    return HEADERS


def generate(origins, archive, sdk, out):
    require(re.fullmatch(r'/[a-zA-Z0-9_./-]+', str(out)), 'unsafe generated command path')
    profile = wc.pinned(PROFILE, 1024, '6c743eeb25a177b3761ceda3b205b93b02aa2a72b314bff603edc810ec4cd04a')
    paths = tools()
    usr = sdk_inputs(sdk)
    host = subprocess.check_output(['/usr/bin/xcrun', '--show-sdk-path'], timeout=15,
                                   env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, text=True).strip()
    require(Path(host).is_absolute() and Path(host).is_dir(), 'missing host SDK')
    receipt = wc.extract(origins, archive, out)
    work = Path(json.loads(receipt)['wrkdir'])
    src = work / 'source'
    tmp = out / 'tmp'
    tmp.mkdir(mode=0o700)
    recipe = out / wc.RECIPE
    common = [paths['clang'], '--no-default-config']
    hostcc = wrapper(out / 'host-cc', common + ['--target=arm64-apple-macos', '-isysroot', host],
                     """case "$*" in
  'scripts/kconfig.c -o generated/unstripped/kconfig'|'scripts/mkflags.c -o generated/unstripped/mkflags') cc "$@" ;;
  *) exit 64 ;;
esac
""")
    lib = usr / 'lib'
    link = ['--ld-path=' + paths['lld'], '-nostdlib', '-static', '-L' + str(lib),
            str(lib / 'crt1.o'), str(lib / 'crti.o')]
    target = common + ['--target=x86_64-linux-musl', '--sysroot=' + str(usr.parent),
                       '-nostdinc', '-isystem', str(usr / 'include')]
    # Only preprocessing and the upstream optional-library probes may use CC.
    cc = wrapper(out / 'target-cc', target, """case " $* " in
  *' -E '*|' --version ') cc "$@" ;;
  *' -xc - -l'*' -o /dev/null ') cc """ + shlex.join(link) + ' "$@" ' +
                 shlex.join([str(lib / 'libc.a'), str(lib / 'crtn.o')]) + """ ;;
  *) exit 64 ;;
esac
""")
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', TZ='UTC', TMPDIR=str(tmp), HOME=str(tmp),
               WRKDIR=str(work), ORIGINS_PACKAGE_DIR=str(recipe), BASH_FOR_BUILD=paths['bash'],
               SED=paths['sed'], HOSTCC=hostcc, CC=cc, CPUS='1', CFLAGS='-O2', LDFLAGS='-static',
               OPTIMIZE='-Os', LDOPTIMIZE='-Wl,--gc-sections', NOBUILD='1')
    sandbox = [paths['sandbox'], '-D', 'SOURCE=' + str(src), '-D', 'TMP=' + str(tmp),
               '-D', 'SDK=' + str(sdk), '-f', str(PROFILE)]

    def invoke(label, argv, data=None):
        result = run(sandbox + argv, cwd=src, env=env, work=out, label=label,
                     timeout=180, file_limit=4 << 20, input=data)
        completed(result.record['complete'], result.returncode, result.stderr, label)
        return result.stdout

    phase = [paths['shell'], str(recipe / 'phases.sh.in')]
    invoke('configure', phase + ['configure'])
    config = (src / '.config').read_bytes()
    invoke('build', phase + ['build'])
    require((src / '.config').read_bytes() == config, 'configuration changed')
    dispatch(invoke('table', [cc, '-I.', '-E', '-P', '-x', 'c', '-'], TABLE))
    require(tools() == paths and sdk_inputs(sdk) == usr, 'tool or SDK drift')
    return src, dict(extraction_sha256=sha(receipt), config_sha256=sha(config),
                     sdk_sha256=SDK, host_sdk=host, profile_sha256=sha(profile),
                     tools={k: sha(Path(v).read_bytes()) for k, v in paths.items()},
                     wrappers={k: sha((out / k).read_bytes()) for k in ('host-cc', 'target-cc')})


def output_hash(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 4 << 20,
            'invalid output ' + path.name)
    return sha(path.read_bytes())


def verify(src, info):
    gen = src / 'generated'
    pins = headers(gen)
    require(output_hash(src / '.config') == info['config_sha256'], 'config drift')
    # Upstream kconfig emits a local timestamp as its first comment.
    comment, _, body = (src / '.config').read_bytes().partition(b'\n')
    require(comment.startswith(b'# ') and sha(body) == CONFIG, 'unexpected standalone config')
    helpers = gen / 'unstripped'
    wc.private(helpers)
    wc.private(helpers / 'obj')
    require({p.name for p in helpers.iterdir()} == {'kconfig', 'mkflags', 'obj'}
            and not any((helpers / 'obj').iterdir())
            and not os.path.lexists(src / 'toybox') and not os.path.lexists(src / 'wc'),
            'unexpected build output')
    binaries = {name: output_hash(helpers / name) for name in ('kconfig', 'mkflags')}
    return dict(info, schema='pkg-mgr-wc-headers-v1', status='headers-only',
                headers=pins, generators=binaries, applets=['wc'], source_authority='not-enrolled')


def publish(out, src, info):
    result = wc.encode(verify(src, info))
    pending = out / 'headers.pending'
    with pending.open('xb') as stream:
        stream.write(result)
    pending.rename(out / 'headers.json')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('origins', 'archive', 'sdk', 'out'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--approved-host-trial', required=True, action='store_true',
                        help='confirm separate authorization for this run of held source')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        src, info = generate(args.origins, args.archive, args.sdk, args.out)
        sys.stdout.buffer.write(publish(args.out, src, info))
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError) as error:
        sys.exit(f'wc header trial failed: {error}. Retain the attempt for inspection.')
