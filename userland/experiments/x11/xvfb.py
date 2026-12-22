# SPDX-License-Identifier: BSD-2-Clause
"""Compile the first Xvfb server objects using verified Aether target inputs."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('x11_recipe', HERE / 'build.py')
recipe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)
RECEIPT = {'checks': []}
PINS = {
    'xtrans-1.6.0': 'faafea166bf2451a173d9d593352940ec6404145c5d1da5c213423ce4d359e92',
    'xorg-server-21.1.26': 'c8609f9cdafde14de7ec7cb406dac9507add1d536df8d3c3e3d3d9c1cd864066',
    'pixman-0.46.4': 'a098c33924754ad43f981b740f6d576c70f9ed1006e12221b1845431ebce1239',
    'libXfont2-2.0.10': 'cef1f4ad9cd69f439bb1ac484bdc8f9d7f8e70215b92d8ca86b96e31513e5f9c',
    recipe.PROTO: recipe.PINS[recipe.PROTO],
}
# This closed object configuration enables software rendering and keyboard/RandR
# declarations. No socket, timer, filesystem or display operation is run here.
CONFIG = '''#define _DIX_CONFIG_H_ 1
#define _GNU_SOURCE 1
#define _XSERVER64 1
#define X_BYTE_ORDER X_LITTLE_ENDIAN
#define HAVE_CLOCK_GETTIME 1
#define HAVE_POLL 1
#define MONOTONIC_CLOCK 1
#define HAVE_DIX_CONFIG_H 1
#define HAVE_STRNDUP 1
#define HAVE_REALLOCARRAY 1
#define HAVE_STDINT_H 1
#define HAVE_INTTYPES_H 1
#define HAVE_STDLIB_H 1
#define HAVE_STRING_H 1
#define HAVE_UNISTD_H 1
#define HAVE_STRINGS_H 1
#define HAVE_SYS_TYPES_H 1
#define HAVE_SYS_STAT_H 1
#define HAVE_FCNTL_H 1
#define HAVE_GETOPT 1
#define HAVE_GETOPT_H 1
#define HAVE_MEMMOVE 1
#define HAVE_STRCASECMP 1
#define RENDER 1
#define RANDR 1
#define XKB 1
#define XINPUT 1
#define XFIXES 1
#define DAMAGE 1
#define BIGREQS 1
#define COMPILEDDEFAULTFONTPATH "built-ins"
#define VENDOR_RELEASE 12101026
#define VENDOR_NAME "Aether development"
#define XORG_VERSION_CURRENT 12101026
'''


def sources(inputs, work):
    for name, pin in PINS.items():
        archive = inputs / (name + '.tar.xz')
        recipe.verify(archive, pin)
    for name in PINS:
        with tarfile.open(inputs / (name + '.tar.xz'), 'r:xz') as archive:
            archive.extractall(work, filter='data')


def build(inputs, sdk):
    tools = recipe.sdk_tools(sdk)
    recipe.check(not recipe.BUILD.is_symlink(), 'refuse symlinked build directory')
    recipe.BUILD.mkdir(exist_ok=True)
    output = recipe.BUILD / 'xvfb'
    recipe.check(not output.exists() and not output.is_symlink(), 'refuse existing Xvfb output')
    with tempfile.TemporaryDirectory(dir=recipe.BUILD, prefix='xvfb-') as directory:
        work = Path(directory)
        sources(inputs, work)
        server = work / 'xorg-server-21.1.26'
        proto = work / recipe.PROTO / 'include'
        fonts = work / 'libXfont2-2.0.10/include'
        pixman = work / 'pixman-0.46.4/pixman'
        generated = work / 'generated'
        generated.mkdir()
        (generated / 'dix-config.h').write_text(CONFIG)
        (generated / 'version-config.h').write_text(CONFIG)
        (generated / 'X11/Xtrans').mkdir(parents=True)
        for header in (work / 'xtrans-1.6.0').glob('*.h'):
            shutil.copyfile(header, generated / 'X11/Xtrans' / header.name)
        template = (server / 'include/xorg-server.h.in').read_text()
        (generated / 'xorg-server.h').write_text(re.sub(r'^#undef .+$', '', template, flags=re.M))
        version = (pixman / 'pixman-version.h.in').read_text()
        for key, value in [('MAJOR', '0'), ('MINOR', '46'), ('MICRO', '4')]:
            version = version.replace('@PIXMAN_VERSION_' + key + '@', value)
        (generated / 'pixman-version.h').write_text(version)
        stage = work / 'stage'
        stage.mkdir()
        (work / 'empty').mkdir()

        def run(args):
            result = subprocess.run(args, cwd=work, env={'LC_ALL': 'C', 'TMPDIR': directory},
                                    capture_output=True, text=True, timeout=180)
            recipe.check(len(result.stdout) + len(result.stderr) <= 4 * 1024 * 1024, 'excess output')
            RECEIPT['checks'].append({'command': [str(x).replace(str(work), '/xvfb') for x in args],
                                      'status': result.returncode})
            recipe.check(result.returncode == 0, result.stdout + result.stderr)
            return result.stdout

        cc = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
              '--sysroot=' + str(work / 'empty'), '-nostdinc', '-isystem', str(sdk / 'stage/usr/include'),
              '-std=gnu11', '-Os', '-fno-builtin', '-fstack-protector-strong', '-D_GNU_SOURCE',
              '-DHAVE_DIX_CONFIG_H', '-Werror=implicit-function-declaration',
              '-Werror=incompatible-pointer-types', '-ffile-prefix-map=' + str(work) + '=/xvfb']
        for path in [generated, proto, fonts, pixman] + [server / name for name in
                     ('include', 'mi', 'fb', 'render', 'randr', 'dix', 'Xext', 'Xi', 'xkb', 'damageext', 'miext/damage', 'os', 'xfixes')]:
            cc += ['-I', str(path)]
        units = ['hw/vfb/InitInput.c', 'hw/vfb/InitOutput.c', 'mi/miinitext.c', 'dix/main.c', 'dix/dispatch.c', 'os/WaitFor.c', 'os/connection.c', 'os/ospoll.c', 'os/io.c']
        objects = []
        for unit in units:
            target = stage / (Path(unit).stem + '.o')
            run(cc + ['-c', str(server / unit), '-o', str(target)])
            recipe.check('Advanced Micro Devices X86-64' in run([tools['readelf'], '-h', str(target)]), 'wrong target')
            objects.append(target)
        archive = stage / 'libxvfb-start.a'
        run([tools['ar'], 'rcsD', str(archive), *map(str, objects)])
        defined = run([tools['nm'], '--defined-only', str(archive)])
        for symbol in ('InitInput', 'InitOutput', 'dix_main', 'Dispatch', 'WaitForSomething',
                       'ospoll_wait', 'ReadRequestFromClient'):
            recipe.check(re.search(r' T ' + symbol + r'$', defined, re.M), 'missing ' + symbol)
        imports = run([tools['nm'], '-u', str(archive)])
        for symbol in ('_XSERVTransRead', '_XSERVTransWritev', 'xfont2_init_glyph_caching',
                       'pixman_region_contains_point', 'poll'):
            recipe.check(re.search(r' U ' + symbol + r'$', imports, re.M), 'missing import ' + symbol)
        (stage / 'undefined.txt').write_text(imports)
        for name in PINS:
            notice = work / name / ('COPYING-x11proto' if name == recipe.PROTO else 'COPYING')
            (stage / ('COPYING-' + name)).write_bytes(notice.read_bytes())
        (stage / 'dix-config.h').write_text(CONFIG)
        RECEIPT['outputs'] = {p.name: {'bytes': p.stat().st_size, 'sha256': recipe.digest(p)}
                          for p in sorted(stage.iterdir())}
        print(json.dumps(RECEIPT['outputs'], indent=2))
        stage.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--sdk', required=True, type=Path)
    args = parser.parse_args()
    recipe.check(not recipe.BUILD.is_symlink(), 'refuse symlinked build directory')
    recipe.BUILD.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', prefix='xvfb-', suffix='.json', dir=recipe.BUILD, delete=False) as receipt:
        print('receipt', receipt.name, flush=True)
        try:
            build(args.inputs.resolve(), args.sdk.resolve())
        except Exception as error:
            RECEIPT['failure'] = str(error)
            raise
        finally:
            json.dump(RECEIPT, receipt, indent=2)
