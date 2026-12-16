#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Cross-build one independently selected GNU Make preview into private scratch."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

import development_bundle as bundle
from origins_make import PKG, SDK, TOOLS, read, read_member, sha, source

sys.path.insert(0, str(PKG / 'tests'))
import origins_choices as choices

ROOT = PKG.parent
PROVIDERS = ROOT / 'userland/experiments/filesystem-service/r1-zsh-source.py'
FIXED = ['--disable-nls', '--without-guile', '--disable-load', '--disable-dependency-tracking']
SCRIPT = '21f5b940e68da33ce933cfe11a7778ef40c42a23b331a855931e9495aecee618'
CORRECTED = 'e96802576fa4ab509c800437e05675d367257ee209446cf93a2d4509ce8b0db1'
MUSL_TREE = '62e07e6a944ece7942d4e3a4b01e7126dae0ef9784bac543084fc52474c0f765'
MANUAL = '6cfb2259badbd3c770e1943e9a9950742fd6e9405596d69aadee325faf83726d'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def selection(args):
    # Re-run inspection here. An inspection report alone is never build input.
    plan = choices.inspect('base/make', args.packages, args.preview, args.preview_sha256,
                           args.base_sha256, args.selection_sha256)
    require(plan['source_sha256'] == bundle.MAKE_SOURCE and plan['fixed'] == FIXED,
            'unsupported Make source or configure settings')
    return plan


def bootstrap_script(src, package, patches):
    """Accept only the exact single-line hunk at its upstream location, never a patch command."""
    script = src / 'build.sh'
    original = read(script, 65536)
    require(sha(original) == SCRIPT, 'unexpected bootstrap preimage')
    if not patches:
        return SCRIPT
    patch, = patches
    require(patch['file'] == 'files/grep-status.patch' and patch['license'] == 'GPL-3.0-or-later',
            'unsupported correction')
    raw = choices.checked(package / patch['file'], patch['sha256'], 4096)
    lines = original.splitlines(keepends=True)
    hunk = raw.splitlines(keepends=True)
    require(len(hunk) == 13 and hunk[:4] == [
        b'--- a/build.sh\n', b'+++ b/build.sh\n', b'@@ -91 +91,9 @@\n', b'-' + lines[90]]
        and all(row.startswith(b'+') for row in hunk[4:]), 'unexpected correction hunk')
    lines[90:91] = [row[1:] for row in hunk[4:]]
    changed = b''.join(lines)
    require(sha(changed) == CORRECTED, 'unexpected corrected script')
    script.write_bytes(changed)
    return CORRECTED


def sdk_hash(path):
    # musl deliberately ships empty architecture headers. Check their pins too.
    raw = read_member(path.parent, path.name, 4 * 1024 * 1024, minimum=0)
    require(path.stat().st_nlink == 1, 'linked SDK file')
    return sha(raw)


def toolchain(lock, sdk):
    raw = read(lock, 65536)
    require(sha(raw) == TOOLS, 'unexpected tool lock')
    tools = {}
    for name, item in json.loads(raw)['tools'].items():
        path = Path(item['path'])
        require(sha(path.read_bytes()) == item['sha256'], 'changed tool ' + name)
        tools[name] = path
    sed = json.loads((PROVIDERS.parent.parent / 'toybox-reference/host-tools.lock.json')
                     .read_bytes())['gsed']
    tools['sed'] = Path(sed['path'])
    require(sha(tools['sed'].read_bytes()) == sed['sha256'], 'changed sed')
    raw = read(sdk / 'sdk.json', 65536)
    require(sha(raw) == SDK['sdk_receipt_sha256'], 'unexpected SDK receipt')
    usr = sdk / 'stage/usr'
    members = json.loads(raw)['members']
    require(usr.resolve(strict=True) == usr and not any(p.is_symlink() for p in usr.rglob('*'))
            and {str(p.relative_to(usr)) for p in usr.rglob('*') if p.is_file()} == set(members)
            and all(sdk_hash(usr / name) == pin for name, pin in members.items()),
            'changed SDK stage')
    # Provider compilation also reads files outside the installed include tree.
    musl = sdk / 'musl-1.2.6'
    require(musl.resolve(strict=True) == musl, 'linked provider tree')
    rows = []
    for path in sorted(musl.rglob('*')):
        require(not path.is_symlink(), 'linked provider input')
        if path.is_file():
            rows.append(f'{sdk_hash(path)}  {path.relative_to(musl)}\n')
    require(sha(''.join(rows).encode()) == MUSL_TREE, 'changed SDK provider sources')
    return tools


def environment(work, sdk, tools, r1):
    """Use the development Make ABI without modifying the sealed image recipe."""
    usr = sdk / 'stage/usr'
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
    (binaries / 'sed').symlink_to(tools['sed'])
    driver = binaries / 'target-cc'
    command = shlex.join(list(map(str, flags)))
    driver.write_text('#!/bin/dash\nset -eu\nfor arg do\ncase "$arg" in\n'
                      '-c|-E|-S|--version|-v|-V|-qversion|-version) exec ' + command +
                      ' "$@" ;;\nesac\ndone\nexec ' + command + ' ' +
                      shlex.join(list(map(str, link))) + ' "$@" ' + shlex.join(list(map(str, end))) + '\n')
    driver.chmod(0o700)
    return dict(PATH=str(binaries) + ':/usr/bin:/bin', LC_ALL='C', HOME=str(work),
                CONFIG_SITE='/dev/null', CONFIG_SHELL='/bin/dash', MAKE='false',
                CC=str(driver), CXX='false', CFLAGS='-Oz', CPPFLAGS='', LDFLAGS='',
                LD=str(tools['lld']), AR=str(tools['ar']), RANLIB=str(tools['ranlib']),
                NM=str(tools['nm']))


def configuration(src, env, script):
    names = ('build.cfg', 'config.status', 'src/config.h', 'build.sh')
    inputs = {name: read(src / name, 1024 * 1024) for name in names}
    cfg = inputs['build.cfg'].decode('ascii').splitlines()
    for key, value in [('CC', env['CC']), ('AR', env['AR']), ('prefix', '/usr')]:
        require([line for line in cfg if line.startswith(key + '=')] == [f"{key}='{value}'"],
                'unexpected build.cfg ' + key)
    defines = inputs['src/config.h'].splitlines()
    require(b'#define vfork fork' in defines and b'#define HAVE_WORKING_FORK 1' in defines
            and b'#define USE_POSIX_SPAWN 1' not in defines, 'unexpected Make process configuration')
    for name in (b'ENABLE_NLS', b'HAVE_GUILE', b'MAKE_LOAD'):
        require(b'/* #undef ' + name + b' */' in defines, 'unexpected Make features')
    require(sha(inputs['build.sh']) == script, 'bootstrap script changed')
    return {name: sha(raw) for name, raw in inputs.items()}


def compile_make(r1, work, src, tools, sdk, script):
    env = environment(work, sdk, tools, r1)
    config = ['/bin/dash', './configure', '--prefix=/usr', '--build=aarch64-apple-darwin',
              '--host=x86_64-linux-musl', *FIXED]
    r1.run(config, src, env)
    generated = configuration(src, env, script)
    r1.run(['/bin/dash', './build.sh'], src, env)
    require(generated == configuration(src, env, script), 'bootstrap changed configuration')
    binary, stripped = src / 'make', work / 'make.stripped.elf'
    r1.run([tools['objcopy'], '--strip-all', binary, stripped], work, env)
    require(not r1.run([tools['nm'], '-u', '--extern-only', binary], work, env).strip()
            and b'no relocations' in r1.run([tools['readelf'], '-r', stripped], work, env)
            and not re.search(rb'^\s*[0-9a-f]+:\s+syscall\b',
                              r1.run([tools['objdump'], '-d', '--no-show-raw-insn', stripped], work, env),
                              re.M), 'unexpected target binding')
    return dict(configure=config, generated=generated, provider_profile='development-make-recipes',
                driver_sha256=sha(read(Path(env['CC']), 65536)),
                libgnu_sha256=sha(read(src / 'lib/libgnu.a', 4 * 1024 * 1024)))


def stage(work, src, plan, build):
    binary = read(work / 'make.stripped.elf', 320 * 1024)
    bundle._validate(binary, TOOLS, 320 * 1024)
    notice = read(src / 'COPYING', 35151)
    require(sha(notice) == bundle.MAKE_LICENSE, 'changed Make notice')
    files = [('bin/make', binary, 0o755), ('share/licenses/make/copying.txt', notice, 0o644)]
    if plan['environment']['ORIGINS_DOCS'] == 'yes':
        manual = read(src / 'doc/make.1', 65536)
        require(sha(manual) == MANUAL, 'changed Make manual')
        files.append(('share/man/man1/make.1', manual, 0o644))
    pending = work / 'pending'
    pending.mkdir(mode=0o700)
    manifest = []
    for name, data, mode in files:
        path = pending / 'usr' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(data)
        path.chmod(mode)
        require(read(path, len(data)) == data and path.stat().st_mode & 0o7777 == mode,
                'stage verification failed')
        manifest.append(dict(path='usr/' + name, sha256=sha(data), size=len(data), mode=oct(mode)))
    receipt = dict(schema='make-choice-stage-v1', status='private-stage-only', inspection=plan,
                   target='x86_64-aether', musl_tree_sha256=MUSL_TREE, tools_sha256=TOOLS,
                   **SDK, **build, files=manifest,
                   recipe_sha256=sha(Path(__file__).read_bytes()), providers_sha256=sha(PROVIDERS.read_bytes()))
    (pending / 'receipt.json').write_bytes(choices.source.canonical(receipt))
    require(not os.path.lexists(work / 'stage'), 'occupied stage')
    pending.rename(work / 'stage')


def build(args):
    work = args.work
    require(work.resolve() == work and work.is_relative_to(ROOT / 'userland/build')
            and re.fullmatch(r'[A-Za-z0-9._/-]+', str(work)) and not os.path.lexists(work)
            and work.parent.stat().st_uid == os.getuid() and work.parent.stat().st_mode & 0o777 == 0o700,
            'use fresh work below a private physical userland/build directory')
    require(args.sdk.resolve(strict=True) == args.sdk and re.fullmatch(r'[A-Za-z0-9._/-]+', str(args.sdk)),
            'use a physical SDK with a simple absolute path')
    plan = selection(args)
    package = args.packages / 'base/make/4.4.1'
    tools = toolchain(args.tools_lock, args.sdk)
    record = package / 'source.kv'
    archive = source(record, args.record_sha256, args.archive, work)
    spec = importlib.util.spec_from_file_location('r1_source', PROVIDERS)
    r1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r1)
    r1.BUILD, r1.SDK, r1.TOOLS = work, args.sdk, tools
    r1.LLVM, r1.LLD = tools['clang'].parent, tools['lld']
    r1.extract(archive, work / 'unpacked')
    src = work / 'unpacked/make-4.4.1'
    script = bootstrap_script(src, package, plan['patches'])
    evidence = compile_make(r1, work, src, tools, args.sdk, script)
    evidence['record_sha256'] = args.record_sha256
    require(toolchain(args.tools_lock, args.sdk) == tools, 'toolchain changed during bootstrap')
    stage(work, src, plan, evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        epilog='Use an offline write-confined build host. See docs/ORIGINS-CHOICES.md. No registration.')
    parser.add_argument('--version', action='version', version='pkg-origins-make-build 1.0 (host development)')
    for name in ('packages', 'preview', 'archive', 'sdk', 'tools-lock', 'work'):
        parser.add_argument('--' + name, required=True, type=Path)
    for name in ('preview-sha256', 'base-sha256', 'selection-sha256', 'record-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/bin:/bin', LC_ALL='C', HOME=str(args.work.parent),
                      TMPDIR=str(args.work.parent), AETHER_MAKE_RECIPES='1')
    build(args)
    print('Verified private GNU Make stage. See stage/receipt.json under --work.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f'Make build stopped. Keep diagnostics and retry in fresh scratch. {error}')
