# SPDX-License-Identifier: BSD-2-Clause
"""Build native software rendering and bitmap-font dependencies offline."""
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
PINS = {
    'pixman-0.46.4': 'a098c33924754ad43f981b740f6d576c70f9ed1006e12221b1845431ebce1239',
    'libXfont2-2.0.10': 'cef1f4ad9cd69f439bb1ac484bdc8f9d7f8e70215b92d8ca86b96e31513e5f9c',
    'libfontenc-1.1.10': 'daa186a49e3cc2b6fc585ca09971351e6f010f618abc6a164eda82e42e4aa4d6',
    'zlib-1.4': '4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c',
    recipe.PROTO: recipe.PINS[recipe.PROTO],
}
RECEIPT = {'checks': []}


def sources(inputs, work):
    for name, pin in PINS.items():
        recipe.verify(inputs / (name + '.tar.xz'), pin)
    for name in PINS:
        with tarfile.open(inputs / (name + '.tar.xz'), 'r:xz') as archive:
            archive.extractall(work, filter='data')


def build(inputs, sdk, size_profile=False):
    tools = recipe.sdk_tools(sdk)
    recipe.check(not recipe.BUILD.is_symlink(), 'symlinked build directory')
    recipe.BUILD.mkdir(exist_ok=True)
    output = recipe.BUILD / ('xvfb-deps-size' if size_profile else 'xvfb-deps')
    recipe.check(not output.exists() and not output.is_symlink(), 'occupied dependency output')
    with tempfile.TemporaryDirectory(dir=recipe.BUILD, prefix='xvfb-deps-') as directory:
        work = Path(directory)
        sources(inputs, work)
        stage = work / 'stage'
        stage.mkdir()
        (work / 'empty').mkdir()
        pix = work / 'pixman-0.46.4/pixman'
        font = work / 'libXfont2-2.0.10'
        enc = work / 'libfontenc-1.1.10'
        zlib = work / 'zlib-1.4'
        proto = work / recipe.PROTO / 'include'
        (pix / 'pixman-config.h').write_text(('#define TLS\n' if size_profile else '#define TLS __thread\n') + '#define PACKAGE "pixman"\n#define HAVE_STDINT_H 1\n#define HAVE_BUILTIN_CLZ 1\n#define HAVE_FENV_H 1\n#define HAVE_MMAP 1\n')
        version = (pix / 'pixman-version.h.in').read_text()
        for key, value in [('MAJOR', '0'), ('MINOR', '46'), ('MICRO', '4')]:
            version = version.replace('@PIXMAN_VERSION_' + key + '@', value)
        (pix / 'pixman-version.h').write_text(version)
        configuration = '#define _GNU_SOURCE 1\n#define HAVE_STDINT_H 1\n#define HAVE_INTTYPES_H 1\n#define HAVE_STRINGS_H 1\n#define HAVE_UNISTD_H 1\n#define HAVE_SYS_TYPES_H 1\n#define HAVE_SYS_STAT_H 1\n#define HAVE_FCNTL_H 1\n#define HAVE_REALLOCARRAY 1\n#define HAVE_REALPATH 1\n#define HAVE_STRLCPY 1\n#define HAVE_STRLCAT 1\n#define XFONT_BITMAP 1\n#define XFONT_BDFFORMAT 1\n#define XFONT_PCFFORMAT 1\n#define XFONT_BUILTINS 1\n#define XFONT_FONTFILE 1\n#define X_GZIP_FONT_COMPRESSION 1\n#define FONT_ENCODINGS_DIRECTORY "/usr/share/fonts/encodings/encodings.dir"\n'
        (font / 'config.h').write_text(configuration)
        (enc / 'config.h').write_text(configuration)

        def run(args):
            result = subprocess.run(args, cwd=work, env={'LC_ALL': 'C', 'TMPDIR': directory}, capture_output=True, text=True, timeout=180)
            recipe.check(len(result.stdout) + len(result.stderr) <= 4 * 1024 * 1024, 'excess output')
            RECEIPT['checks'].append({'command': [str(x).replace(str(work), '/xvfb-deps') for x in args], 'status': result.returncode})
            recipe.check(result.returncode == 0, result.stdout + result.stderr)
            return result.stdout

        cc = [tools['clang'], '--no-default-config', '--target=x86_64-linux-musl', '--sysroot=' + str(work / 'empty'), '-nostdinc', '-isystem', str(sdk / 'stage/usr/include'), '-std=gnu11', '-Os', '-fno-builtin', '-fstack-protector-strong', '-D_GNU_SOURCE', '-DHAVE_CONFIG_H', '-DHAVE_UNISTD_H', '-Werror=implicit-function-declaration', '-Werror=incompatible-pointer-types', '-ffile-prefix-map=' + str(work) + '=/xvfb-deps']
        if size_profile:
            cc += ['-Oz', '-ffunction-sections', '-fdata-sections', '-fno-asynchronous-unwind-tables', '-fno-unwind-tables']
        for path in (proto, pix, font / 'include', font, enc / 'include', enc, zlib):
            cc += ['-I', str(path)]
        pixfiles = re.search(r'pixman_files = files\((.*?)\n\)', (pix / 'meson.build').read_text(), re.S).group(1)
        pixfiles = re.findall(r"'([^']+\.c)'", pixfiles)
        fontfiles = ['src/stubs/atom.c', 'src/stubs/libxfontstubs.c']
        fontfiles += ['src/util/' + n + '.c' for n in 'fontaccel fontnames fontutil fontxlfd format miscutil patcache private utilbitmap'.split()]
        fontfiles += ['src/fontfile/' + n + '.c' for n in 'bitsource bufio decompress defaults dirfile fileio filewr fontdir fontfile fontscale gunzip register renderers catalogue'.split()]
        fontfiles += ['src/bitmap/' + n + '.c' for n in 'bitmap bitmapfunc bitmaputil bitscale fontink bdfread bdfutils pcfread pcfwrite'.split()]
        fontfiles += ['src/builtins/' + n + '.c' for n in 'dir file fonts fpe render'.split()]
        groups = [('pixman-1', pix, pixfiles), ('z', zlib, [n + '.c' for n in 'adler32 compress crc32 deflate gzclose gzlib gzread gzwrite inflate infback inftrees inffast trees uncompr zutil'.split()]), ('fontenc', enc, ['src/encparse.c', 'src/fontenc.c']), ('Xfont2', font, fontfiles)]
        archives = []
        for name, root, files in groups:
            objects = []
            for index, file in enumerate(files):
                obj = work / (name + '-' + str(index) + '.o')
                run(cc + ['-c', str(root / file), '-o', str(obj)])
                recipe.check('Advanced Micro Devices X86-64' in run([tools['readelf'], '-h', obj]), 'wrong target')
                objects.append(obj)
            archive = stage / ('lib' + name + '.a')
            run([tools['ar'], 'rcsD', archive, *objects])
            archives.append(archive)
            (stage / (name + '-undefined.txt')).write_text(run([tools['nm'], '-u', archive]))
        run(cc + ['-Wall', '-Wextra', '-Werror', '-c', HERE / 'dependency-link.c', '-o', work / 'consumer.o'])
        image = stage / 'dependency-link.elf'
        lib = sdk / 'stage/usr/lib'
        run([tools['lld'], '-static', '-z', 'noexecstack', '--no-undefined', lib / 'crt1.o', lib / 'crti.o', work / 'consumer.o', '--start-group', *archives, lib / 'libc.a', '--end-group', lib / 'crtn.o', '-o', image])
        recipe.check(not run([tools['nm'], '-u', '--extern-only', image]).strip(), 'unresolved imports')
        recipe.check('There are no relocations' in run([tools['readelf'], '-r', image]), 'runtime relocations')
        for line in run([tools['readelf'], '-s', image]).splitlines():
            fields = line.split()
            if len(fields) >= 7 and fields[6] == 'UND':
                recipe.check((fields[0] == '0:' and len(fields) == 7) or (fields[1] == '0000000000000000' and fields[4:] == ['LOCAL', 'HIDDEN', 'UND', '_DYNAMIC']), 'unexpected undefined symbol ' + line)
        symbols = run([tools['nm'], '--defined-only', image])
        text = [int(line.split()[0], 16) for line in symbols.splitlines() if len(line.split()) == 3 and line.split()[1] in ('T', 't')]
        native = False
        for base in range(min(text), max(text) + 16384, 16384):
            code = run([tools['objdump'], '-d', '--start-address=' + str(base), '--stop-address=' + str(base + 16384), image])
            native |= re.search(r'\bint\s+\$0x81\b', code) is not None
            recipe.check(not re.search(r'\bsyscall\b', code), 'Linux syscall instruction')
        recipe.check(native, 'missing native transport')
        for symbol in ('pixman_image_create_bits', 'FontEncFind', 'xfont2_init', 'compress', 'inflate', 'pcfReadFont'):
            recipe.check(re.search(r' T ' + symbol + r'$', run([tools['nm'], '--defined-only', image]), re.M), 'missing consumer symbol ' + symbol)
        shutil.copyfile(sdk / 'COPYRIGHT.musl', stage / 'COPYRIGHT.musl')
        (stage / 'font-config.h').write_text(configuration)
        (stage / 'pixman-config.h').write_text((pix / 'pixman-config.h').read_text())
        for name in PINS:
            root = work / name
            notice = root / ('LICENSE' if name.startswith('zlib-') else 'COPYING-x11proto' if name == recipe.PROTO else 'COPYING')
            shutil.copyfile(notice, stage / ('COPYING-' + name))
        for root, target in ((pix, 'pixman'), (font / 'include', 'Xfont2'), (enc / 'include', 'fontenc')):
            destination = stage / 'include' / target
            destination.mkdir(parents=True)
            for header in root.rglob('*.h'):
                if root == pix and header.name not in ('pixman.h', 'pixman-version.h'): continue
                out = destination / header.relative_to(root)
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(header, out)
        for header in ('zlib.h', 'zconf.h'):
            destination = stage / 'include' / header
            shutil.copyfile(zlib / header, destination)
        RECEIPT['outputs'] = {str(p.relative_to(stage)): {'bytes': p.stat().st_size, 'sha256': recipe.digest(p)} for p in sorted(stage.rglob('*')) if p.is_file()}
        print(json.dumps({p.name: RECEIPT['outputs'][p.name] for p in archives}, indent=2))
        stage.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--sdk', required=True, type=Path)
    parser.add_argument('--size-profile', action='store_true', help='isolate the native server size experiment')
    args = parser.parse_args()
    recipe.check(not recipe.BUILD.is_symlink(), 'symlinked build directory')
    recipe.BUILD.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', prefix='deps-', suffix='.json', dir=recipe.BUILD, delete=False) as receipt:
        print('receipt', receipt.name, flush=True)
        try:
            build(args.inputs.resolve(), args.sdk.resolve(), args.size_profile)
        except Exception as error:
            RECEIPT['failure'] = str(error)
            raise
        finally:
            json.dump(RECEIPT, receipt, indent=2)
