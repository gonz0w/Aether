# SPDX-License-Identifier: BSD-2-Clause
"""Build and verify two offline native images. No launcher or selection writer."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import tempfile

import candidate_runtime
import desktop_checkpoint as frozen

ROOT = frozen.ROOT
SOCKET = ROOT / 'userland/experiments/socket-libc'
BOOT = 'bcc67d340ea17ece4ea3bec9f9aacc27bfbbfad891ee17bf4d5cba2c5251ceb2'
RECEIPT = 'cf7dbe64842acf6ae1791fc210426ba0240a5ec71468312d8e5ed5f58198b1e2'
LIMIT = 768 * 1024 * 1024
require = frozen.peers.require


def inputs(directory):
    receipt = json.loads(frozen.read(directory / 'receipt.json', 65536, RECEIPT))
    files, drawing = [frozen.read(directory / name, 3 * 1024 * 1024,
                                  receipt['envelopes'][name]) for name in ('files.bin', 'drawing.bin')]
    magic, a, b, c, reserved = struct.unpack_from('<8s4I', drawing)
    require(magic == b'AENDSK01' and not reserved and len(drawing) == 56 + a + b + c,
            'invalid frozen drawing envelope')
    server, client, owner = drawing[56:56+a], drawing[56+a:-c], drawing[-c:]
    require(frozen.desktop_smoke.bundle(server, client, owner) == drawing and
            [frozen.digest(x) for x in (server, client, owner)] == list(frozen.DRAWING.values()),
            'drawing identity drift')
    return files, server, owner


def client(work, sdk, xcb):
    draw = runpy.run_path(str(SOCKET / 'draw-build.py'))
    recipe = draw['recipe']
    tools = recipe.sdk_tools(sdk)
    include = recipe.xcb_inputs(xcb, work)
    draw['extension_inputs'](xcb, work)
    runtime = candidate_runtime.build(work / 'runtime')
    cc = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
          '--sysroot=' + str(work / 'empty'), '-nostdinc', '-isystem', sdk / 'stage/usr/include',
          '-I', include, '-I', SOCKET, '-I', ROOT / 'userland/experiments/x11',
          '-std=c11', '-D_GNU_SOURCE', '-Os', '-Wall', '-Wextra', '-Werror', '-ffreestanding']
    sources = [SOCKET / n for n in ('socket-libc.c', 'wire.c', 'native.c', 'native-start.S',
                                    'xcb-storage.c', 'xcb-draw.c')]
    sources += [ROOT / 'tests' / n for n in ('live_seat.c', 'candidate_client.c')]
    objects = []
    for source in sources:
        obj = work / (source.name + '.o')
        rename = ['-Dmain=candidate_draw'] if source.name == 'xcb-draw.c' else []
        usage = ['-fstack-usage'] if source.parent == ROOT / 'tests' else []
        recipe.run([*cc, *rename, *usage, '-c', source, '-o', obj])
        objects.append(obj)
    lib = sdk / 'stage/usr/lib'
    archives = [xcb / 'lib' / name for name in
                ('libxcb-randr.a', 'libxcb-xkb.a', 'libxcb.a', 'libXau.a')]
    output = work / 'client.elf'
    recipe.run([tools['lld'], '-static', '-z', 'noexecstack', '--no-undefined', '--gc-sections',
                '-e', '_aesp_start', lib / 'crt1.o', lib / 'crti.o', *objects, runtime, *archives,
                lib / 'libc.a', lib / 'crtn.o',
                *['--wrap=' + n for n in ('malloc', 'calloc', 'realloc', 'free', 'poll')],
                '-o', output])
    require(not recipe.run([tools['nm'], '-u', '--extern-only', output]).strip(), 'undefined symbols')
    names = {line.split()[-1] for line in recipe.run(
        [tools['nm'], '--defined-only', output]).splitlines() if line.strip()}
    require({'candidate_streams', 'candidate_seat', 'candidate_draw', 'live_seat_inject',
             'xcb_get_image_reply', 'xcb_poll_for_queued_event', 'xcb_randr_query_version_reply',
             'xcb_xkb_use_extension_reply', 'aesp_complete'} <= names, 'missing diagnostic path')
    code = recipe.run([tools['objdump'], '-d', output])
    require(not re.search(r'\b(syscall|sysenter)\b', code), 'unexpected syscall')
    report = json.loads((runtime.parent / 'runtime.json').read_text())
    # Neither probe recurses. The XCB draw begins after the Rust preflight returns.
    frames = []
    for name in ('candidate_client', 'live_seat'):
        for line in (work / (name + '.c.su')).read_text().splitlines():
            _, size, kind = line.split('\t')
            require(kind == 'static', 'dynamic C frame')
            frames.append(int(size))
    require(frames and sum(frames) + report['sum_rust_frames'] <= 32768, 'probe stack budget')
    report['sum_probe_c_frames'] = sum(frames)
    return frozen.read(output, 1024 * 1024), report


def size_check(directory):
    require(sum(p.stat().st_size for p in directory.rglob('*')
                if p.is_file() and not p.is_symlink()) <= LIMIT, 'candidate storage limit')


def boot_tree(work, deps):
    manifest = frozen.read(deps / 'manifest.json', 65536, BOOT)
    for name in ('boot', 'kernel', 'user', 'scripts'):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns('__pycache__'))
    for name in ('LICENSE', 'build.zig', 'rust-toolchain.toml'):
        shutil.copyfile(ROOT / name, work / name)
    directory = work / '.deps'
    directory.mkdir()
    (directory / 'manifest.json').write_bytes(manifest)
    for name, pin in json.loads(manifest)['files'].items():
        target = directory / name
        target.parent.mkdir(exist_ok=True)
        data = frozen.read(deps / name, 16 * 1024 * 1024, pin)
        target.write_bytes(data)


def media(work, output, profile, envelope):
    payload = work / (profile + '.bin')
    payload.write_bytes(envelope)
    dest = work / profile
    flags = {'files': [], 'drawing': ['-Dnative-x11-probe=true', '-Dnative-socket-clock=true']}
    args = ['zig', 'build', '-j1', '-Dsmp=false', *flags[profile],
            '-Dnative-c-image=' + str(payload), '-p', dest, '--cache-dir', work / 'cache',
            '--global-cache-dir', work / 'global']
    subprocess.run(args, check=True, timeout=180, cwd=work,
                   env=dict(os.environ, AETHER_R1_SOURCE_IMAGE='1', RUSTUP_TOOLCHAIN='1.98.0'))
    image = output / (profile + '.iso')
    (dest / 'aether.iso').rename(image)
    subprocess.run(['xorriso', '-osirrox', 'on', '-indev', image, '-extract', '/boot',
                    dest / 'readback'], cwd=work, timeout=30, check=True)
    extracted = dest / 'readback'
    require(frozen.read(extracted / 'native-c.bin', 3 * 1024 * 1024) == envelope,
            'wrong ISO module')
    kernel = frozen.read(dest / 'bin/aether', 64 * 1024 * 1024)
    require(frozen.read(extracted / 'aether', len(kernel)) == kernel, 'wrong ISO kernel')
    size_check(output)
    return dict(image=frozen.peers.digest(image), module=frozen.digest(envelope),
                kernel=frozen.digest(kernel), flags=['-Dsmp=false', *flags[profile]])


def verify(directory, expected):
    receipt = json.loads(frozen.read(directory / 'receipt.json', 65536, expected))
    require(receipt['schema'] == 'r1-native-candidate-v1' and receipt['checkpoint'] == RECEIPT
            and receipt['guest'] == 'not-run' and receipt['qualified'] is False
            and set(receipt['profiles']) == {'files', 'drawing'}, 'wrong candidate')
    for profile, entry in receipt['profiles'].items():
        frozen.read(directory / (profile + '.iso'), 96 * 1024 * 1024, entry['image'])


def build(checkpoint, sdk, xcb, deps, output):
    scratch = ROOT / 'zig-out'
    scratch.mkdir(exist_ok=True)
    require(output.parent.resolve() == scratch.resolve() and output.name.startswith('native-r1-'),
            'use fresh zig-out/native-r1-*')
    output.mkdir(mode=0o700, exist_ok=False)
    output = output.resolve()
    files, server, owner = inputs(checkpoint)
    with tempfile.TemporaryDirectory(dir=output, prefix='stage-') as tmp:
        work = Path(tmp).resolve()
        boot_tree(work, deps)
        binary, runtime = client(work, sdk, xcb)
        drawing = frozen.desktop_smoke.bundle(server, binary, owner)
        (work / 'native-c.bin').write_bytes(drawing)
        check = subprocess.run(['zig', 'test', '--dep', 'desktop',
                                '-Mroot=' + str(ROOT / 'tests/desktop_layout.zig'),
                                '-Mdesktop=' + str(work / 'kernel/native_desktop.zig'),
                                '--cache-dir', 'cache', '--global-cache-dir', 'global'],
                               cwd=work, capture_output=True, check=True, timeout=180)
        pages = re.search(rb'Xvfb 627 pages with heap, client (\d+) pages, owner 11200 bytes',
                          check.stderr)
        require(pages and 0 < int(pages[1]) <= 128 and b'All 1 tests passed.' in check.stderr,
                'drawing exceeds worker limits')
        profiles = {k: media(work, output, k, v) for k, v in [('files', files), ('drawing', drawing)]}
        require(inputs(checkpoint) == (files, server, owner), 'checkpoint changed')
        report = dict(schema='r1-native-candidate-v1', checkpoint=RECEIPT, boot_manifest=BOOT,
                      guest='not-run', qualified=False, profiles=profiles, runtime=runtime,
                      client=dict(bytes=len(binary), sha256=frozen.digest(binary), pages=int(pages[1])))
    data = (json.dumps(report, sort_keys=True, indent=2) + '\n').encode()
    (output / 'receipt.json').write_bytes(data)
    verify(output, frozen.digest(data))
    print('Candidate receipt', frozen.digest(data))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('checkpoint', 'sdk', 'xcb', 'deps', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    build(**vars(parser.parse_args()))
