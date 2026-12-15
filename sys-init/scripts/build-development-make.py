#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build vanilla GNU Make in fresh scratch for the closed version probe."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shlex
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'pkg-mgr'))
from development_bundle import MAKE_SOURCE, MAKE_LICENSE

F = ROOT / 'userland/experiments/filesystem-service'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(work, sdk, archive, lock):
    work = work.resolve()
    if not work.is_relative_to(ROOT / 'userland/build') or re.search(r'[^a-zA-Z0-9._/-]', str(work)):
        raise ValueError('use fresh build scratch with a simple path')
    sdk = sdk.resolve(strict=True)
    if not archive.is_file() or archive.is_symlink() or archive.stat().st_size != 2348200 or sha(archive) != MAKE_SOURCE:
        raise ValueError('unexpected GNU Make archive')
    tools = {}
    pins = json.loads(Path(__file__).with_name('r1-zsh-tool-pins.json').read_bytes())['tools']
    for name, row in json.loads(lock.read_bytes())['tools'].items():
        path = Path(row['path'])
        if row['sha256'] != pins[name] or sha(path) != pins[name]:
            raise ValueError('unexpected tool ' + name)
        tools[name] = path
    sed = json.loads((F.parent / 'toybox-reference/host-tools.lock.json').read_bytes())['gsed']
    if sha(Path(sed['path'])) != sed['sha256']:
        raise ValueError('unexpected sed')
    usr = sdk / 'stage/usr'
    record = json.loads((sdk / 'sdk.json').read_bytes())
    members = {str(p.relative_to(usr)): sha(p) for p in sorted(usr.rglob('*')) if p.is_file()}
    manifest = ''.join(f'{v}  {k}\n' for k, v in members.items()).encode()
    if members != record['members'] or hashlib.sha256(manifest).hexdigest() != record['sdk_stage_sha256']:
        raise ValueError('guarded SDK differs from receipt')

    work.mkdir(mode=0o700)
    spec = importlib.util.spec_from_file_location('r1_source', F / 'r1-zsh-source.py')
    r1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r1)
    r1.BUILD, r1.SDK, r1.TOOLS = work, sdk, tools
    r1.LLVM, r1.LLD = tools['clang'].parent, tools['lld']
    # Extract the checked copy so the input cannot change between checks and use.
    local = work / 'make-4.4.1.tar.gz'
    with archive.open('rb') as source:
        local.write_bytes(source.read(2348201))
    if sha(local) != MAKE_SOURCE:
        raise ValueError('source changed')
    r1.extract(local, work / 'unpacked')
    src = work / 'unpacked/make-4.4.1'
    if sha(src / 'COPYING') != MAKE_LICENSE:
        raise ValueError('unexpected GNU Make notice')
    lib = usr / 'lib'
    native = r1._package_providers('development-make', sdk / 'musl-1.2.6', work,
                                   lib, usr / 'include', tool=True, mawk=False,
                                   query=True, package_import=True, development=True, make_entry=True)
    flags = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
             '-nostdinc', '-isystem', usr / 'include', '-Oz', '-ffreestanding',
             '-fno-builtin', '-fstack-protector-strong', '-ffunction-sections',
             '-fdata-sections', '-fstack-usage', '-ffile-prefix-map=' + str(work) + '=/build/aether']
    link = ['-nostdlib', '-static', '--ld-path=' + str(tools['lld']),
            '-Wl,' + ','.join(['--no-undefined', '--gc-sections', '-z', 'noexecstack', *native['wraps']]),
            lib / 'crt1.o', lib / 'crti.o']
    end = [*native['objects'], lib / 'libc.a', lib / 'crtn.o']
    binaries = work / 'bin'
    binaries.mkdir()
    (binaries / 'sed').symlink_to(sed['path'])
    driver = binaries / 'target-cc'
    command = shlex.join(list(map(str, flags)))
    driver.write_text('#!/bin/dash\nset -eu\nfor arg do\ncase "$arg" in\n'
                      '-c|-E|-S|--version|-v|-V|-qversion|-version) exec ' + command +
                      ' "$@" ;;\nesac\ndone\nexec ' + command + ' ' +
                      shlex.join(list(map(str, link))) + ' "$@" ' + shlex.join(list(map(str, end))) + '\n')
    driver.chmod(0o700)
    env = dict(PATH=str(binaries) + ':/usr/bin:/bin', LC_ALL='C', HOME=str(work),
               CONFIG_SITE='/dev/null', CONFIG_SHELL='/bin/dash', MAKE='false',
               CC=str(driver), CXX='false', CFLAGS='-Oz', CPPFLAGS='', LDFLAGS='',
               **{key.upper(): str(tools[key]) for key in ('ar', 'ranlib', 'nm', 'lld')})
    env['LD'] = env.pop('LLD')
    config = ['/bin/dash', './configure', '--prefix=/usr', '--build=aarch64-apple-darwin',
              '--host=x86_64-linux-musl', '--disable-nls', '--without-guile', '--disable-load',
              '--disable-dependency-tracking']
    r1.run(config, src, env)
    status = (src / 'config.status').read_bytes()
    if not status or not (src / 'src/config.h').read_bytes():
        raise ValueError('missing GNU Make configuration')
    r1.run(['/bin/dash', './build.sh'], src, env)
    if (src / 'config.status').read_bytes() != status:
        raise ValueError('configuration changed')
    binary, stripped = src / 'make', work / 'make.stripped.elf'
    r1.run([tools['objcopy'], '--strip-all', binary, stripped], work, env)
    if (r1.run([tools['nm'], '-u', '--extern-only', binary], work, env).strip()
            or b'no relocations' not in r1.run([tools['readelf'], '-r', stripped], work, env)
            or re.search(rb'^\s*[0-9a-f]+:\s+syscall\b',
                         r1.run([tools['objdump'], '-d', '--no-show-raw-insn', stripped], work, env), re.M)):
        raise ValueError('unexpected target binding')
    (work / 'COPYING').write_bytes((src / 'COPYING').read_bytes())
    receipt = dict(profile='development-make', version='4.4.1', source_sha256=MAKE_SOURCE,
                   tools_sha256=sha(lock), sdk_receipt_sha256=sha(sdk / 'sdk.json'),
                   sdk_stage_sha256=record['sdk_stage_sha256'], configure=config,
                   recipe_sha256=sha(Path(__file__)), driver_sha256=sha(driver),
                   license_sha256=sha(work / 'COPYING'), elf_sha256=sha(stripped),
                   elf_bytes=stripped.stat().st_size, full_sha256=sha(binary), patches=[])
    (work / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('work', 'sdk', 'archive', 'tools-lock'):
        parser.add_argument('--' + option, required=True, type=Path)
    args = parser.parse_args()
    build(args.work, args.sdk, args.archive, args.tools_lock)
