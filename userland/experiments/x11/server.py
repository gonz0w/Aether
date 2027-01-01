# SPDX-License-Identifier: BSD-2-Clause
"""Compile the software Xvfb server and report actual static-link gaps."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('x11_recipe', HERE / 'build.py')
recipe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)
RECEIPT = {'checks': []}
PINS = {
    'libmd-1.1.0': '1bd6aa42275313af3141c7cf2e5b964e8b1fd488025caf2f971f43b00776b332',
    'libxkbfile-1.2.0': '7f71884e5faf56fb0e823f3848599cf9b5a9afce51c90982baeb64f635233ebf',
    'libX11-1.8.12': 'fa026f9bb0124f4d6c808f9aef4057aad65e7b35d8ff43951cef0abe06bb9a9a',
    'libXau-1.0.12': recipe.PINS[recipe.XAU],
    'xtrans-1.6.0': 'faafea166bf2451a173d9d593352940ec6404145c5d1da5c213423ce4d359e92',
    'xorg-server-21.1.26': 'c8609f9cdafde14de7ec7cb406dac9507add1d536df8d3c3e3d3d9c1cd864066',
    'pixman-0.46.4': 'a098c33924754ad43f981b740f6d576c70f9ed1006e12221b1845431ebce1239',
    'libXfont2-2.0.10': 'cef1f4ad9cd69f439bb1ac484bdc8f9d7f8e70215b92d8ca86b96e31513e5f9c',
    recipe.PROTO: recipe.PINS[recipe.PROTO],
}
# This closed object configuration enables software rendering and keyboard/RandR
# declarations. No socket, timer, filesystem or display operation is run here.
CONFIG = '''#define HAVE_CBRT 1
#define HAVE_SHA1_IN_LIBMD 1
#define BYTE_ORDER 1234
#define LITTLE_ENDIAN 1234
#define BIG_ENDIAN 4321
#define UNIXCONN 1
#define HAVE_SOCKLEN_T 1
#define HAVE_FNMATCH_H 1
#define HAVE_STRNCASECMP 1
#define HAVE_STRLCPY 1
#define HAVE_STRLCAT 1
#define HAVE_VASPRINTF 1
#define HAVE_GETUID 1
#define XCMISC 1
#define SHAPE 1
#define XTEST 1
#define XVENDORNAME "Aether development"
#define XVENDORNAMESHORT "Aether"
#define PROJECTROOT "/usr"
#define OSNAME "Aether"
#define SYSCONFDIR "/etc"
#define XORG_DATE "2026"
#define XORG_MAN_VERSION "21.1.26"
#define XKB_DFLT_RULES "evdev"
#define XKB_DFLT_MODEL "pc105"
#define XKB_DFLT_LAYOUT "us"
#define XKB_DFLT_VARIANT ""
#define XKB_DFLT_OPTIONS ""
#define XKB_BASE_DIRECTORY "/usr/share/X11/xkb"
#define XKM_OUTPUT_DIR "/tmp"
#define XKB_BIN_DIRECTORY "/usr/bin"
#define COMPILEDDEFAULTFONTPATH "built-ins"
#define _DIX_CONFIG_H_ 1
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


def inspect_transport(image, tool, run):
    data = image.read_bytes()
    offset = struct.unpack_from('<Q', data, 32)[0]
    count = struct.unpack_from('<H', data, 56)[0]
    native = False
    for index in range(count):
        kind, flags, _, address, _, filesz, _, _ = struct.unpack_from('<II6Q', data, offset + index * 56)
        if kind != 1 or flags != 5:
            continue
        for base in range(address, address + filesz, 16384):
            code = run([tool, '-d', '--start-address=' + str(base), '--stop-address=' + str(min(base + 16384, address + filesz)), image])
            recipe.check(not re.search(r'\b(syscall|sysenter)\b', code), 'Linux syscall instruction')
            native |= re.search(r'\bint\s+\$0x81\b', code) is not None
    recipe.check(native, 'missing Aether interrupt transport')


ADAPTER_FILES = frozenset('userland/experiments/socket-libc/' + name for name in (
    'socket-libc.c', 'socket-libc.h', 'wire.c', 'wire.h', 'native.c', 'native-start.S', 'xtrans-io.c')) | {'user/native-memory/adapter.h'}


def adapter_inputs(path, pin):
    recipe.verify(path, pin)
    manifest = json.loads(path.read_text())
    recipe.check(ADAPTER_FILES <= set(manifest['files']), 'incomplete adapter manifest')
    root = Path(manifest['root'])
    recipe.check(root.is_absolute(), 'adapter root must be absolute')
    for name, digest in manifest['files'].items():
        recipe.check(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe adapter path')
        recipe.verify(root / name, digest)
    return root, manifest


INSTALLED_WRAPS = ('sysconf','main','_exit','__aether_io','read','write','close','readv','writev',
    'socket','socketpair','bind','listen','connect','accept','accept4','send','recv',
    'sendto','recvfrom','poll','ppoll','getsockopt','setsockopt','ioctl','stat','lstat',
    'chmod','unlink')


def helper(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def archive_hashes(inputs, pins):
    archives = {}
    for name, pin in pins.items():
        path = inputs / (name + '.tar.xz')
        recipe.verify(path, pin)
        archives[path.name] = pin
    return archives


def link_hashes(command, expected=None):
    hashes = {str(arg): recipe.digest(Path(arg)) for arg in command
              if str(arg).endswith(('.a', '.o'))}
    recipe.check(expected is None or expected == hashes, 'installed link inputs changed')
    return hashes


def installed_outputs(stage):
    for name in ('Xvfb.elf', 'Xvfb.map'):
        path = stage / name
        recipe.check(not path.is_symlink() and path.is_file() and path.stat().st_size,
                     'missing installed output ' + name)


def installed_inputs(path, pin, display_service=False):
    recipe.check(not path.is_symlink() and path.is_file() and path.stat().st_size <= 1048576,
                 'expected regular installed manifest')
    data = path.read_bytes()
    recipe.check(hashlib.sha256(data).hexdigest() == pin, 'installed manifest digest mismatch')
    manifest = json.loads(data)
    recipe.check(manifest.get('launch_abi') == 'aether-installed-af-unix-v1', 'installed descriptor ABI required')
    root = Path(manifest['root'])
    installed = helper('installed')
    recipe.check(root == installed.ROOT, 'installed manifest must name this checkout')
    files = manifest['files']
    if display_service:
        recipe.check(root == HERE.parents[2], 'display sources must belong to this checkout')
        for source in ('devices.c', 'devices-input.h', 'display-producer.h'):
            recipe.check(str((HERE / source).relative_to(root)) in files, 'unbound display source ' + source)
    descriptor = manifest['descriptor']
    recipe.check(descriptor in files and descriptor.endswith('.a'), 'descriptor archive pin missing')
    recipe.check(not Path(descriptor).is_absolute() and '..' not in Path(descriptor).parts,
                 'unsafe installed path')
    selected = installed.selected_files(root / descriptor)
    recipe.check(set(files) == {str(p.relative_to(root)) for p in selected},
                 'incomplete installed input set')
    for name, digest in files.items():
        recipe.check(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe installed path')
        source = root / name
        recipe.check(source.resolve() == source, 'indirect installed input')
        recipe.verify(source, digest)
    return root, manifest


# Installed display overlays are also consumable by Origins and pkg-mgr.
# Only the two reviewed manifests and the separate diskless variant are inputs.
OVERLAYS = {
    'xorg-server': 'fb701a43b3042e5687d7e52e7e331e499db018d685ddd8b4b25326b20c03165b',
    'xtrans': '0bb2b53fca7d0098ad1726fc604f1487a867c54e21fb8593c9194886e4af1e03',
}
LISTENERS = '0d823318620ab92ff810deeb993caac169112e54ecfb30a25c2b9f1e5ee56e2e'
DISKLESS = '77947b8586d04b01826c9bcb36a7c108ddf218bec0d286ea107a9dbc7f460f45'


def patch_inputs(name, pin):
    path = HERE / 'patches' / name
    data = path.read_bytes()
    recipe.check(hashlib.sha256(data).hexdigest() == pin, 'changed patch input ' + name)
    return data


def apply_patches(work, adapter, installed, devices, keys):
    # The object-only probe stays vanilla. Never drop a required runtime patch.
    applied = {}
    if not adapter:
        recipe.check(not (installed or devices or keys), 'device patches require runtime')
        return applied
    for package, pin in OVERLAYS.items():
        if package == 'xtrans' and not installed:
            continue
        series = json.loads(patch_inputs(package + '.json', pin))
        source = package + '-' + series['version']
        recipe.check(source in PINS, 'unexpected overlay version')
        patches = {}
        for row in series['patches']:
            name, digest = row['file'], row['sha256']
            if name == 'installed.patch' and not installed:
                name, digest = 'diskless.patch', DISKLESS
            if name == 'devices.patch' and not devices:
                if installed:
                    continue
                name, digest = 'listeners.patch', LISTENERS
            if name == 'core-keys.patch' and not keys:
                continue
            patches[name] = digest
        data = b''.join(patch_inputs(name, digest) for name, digest in patches.items())
        subprocess.run(['git', 'apply', '--no-index', '--whitespace=nowarn', '-'],
                       cwd=work / source, input=data, check=True, timeout=15)
        applied[source] = list(patches.items())
    return applied


def inspect_runtime_tls(image):
    data = image.read_bytes()
    offset = struct.unpack_from('<Q', data, 32)[0]
    count = struct.unpack_from('<H', data, 56)[0]
    tls = [struct.unpack_from('<II6Q', data, offset + i * 56) for i in range(count)]
    tls = [h for h in tls if h[0] == 7]
    recipe.check(len(tls) == 1 and 0 < tls[0][5] <= tls[0][6] <= 16, 'runtime TLS exceeds static startup budget')


def build(inputs, sdk, runtime_manifest=None, manifest_sha=None, devices=False, modules=False, display_service=False, installed_manifest=None, installed_sha=None):
    recipe.check(not installed_manifest or not (runtime_manifest or devices or modules), 'installed service requires separate runtime selection')
    recipe.check(not modules or (devices and runtime_manifest), 'modules require device runtime')
    recipe.check(not display_service or installed_manifest or (devices and modules), 'display service requires devices and modules')
    RECEIPT['five_worker_server'] = modules
    RECEIPT['display_service'] = display_service
    tools = recipe.sdk_tools(sdk)
    recipe.check(not recipe.BUILD.is_symlink(), 'refuse symlinked build directory')
    recipe.BUILD.mkdir(exist_ok=True)
    installed_output = 'xvfb-installed-display' if display_service else 'xvfb-installed'
    output = recipe.BUILD / (installed_output if installed_manifest else 'xvfb-display' if display_service else 'xvfb-modules' if modules else 'xvfb-devices' if devices else 'xvfb-runtime' if runtime_manifest else 'xvfb-server')
    recipe.check(not output.exists() and not output.is_symlink(), 'refuse existing Xvfb output')
    with tempfile.TemporaryDirectory(dir=recipe.BUILD, prefix='server-') as directory:
        work = Path(directory)
        sources(inputs, work)
        adapter = None
        if installed_manifest:
            adapter, manifest = installed_inputs(installed_manifest, installed_sha, display_service)
            pins = {**recipe.PINS, **PINS, **helper('dependencies').PINS, **helper('keymap').PINS}
            evidence = {'manifest_sha256': installed_sha, 'descriptor': manifest['descriptor'],
                        'files': manifest['files'], 'archives': archive_hashes(inputs, pins),
                        'sdk_sha256': recipe.SDK_PIN, 'tools_sha256': recipe.digest(sdk / 'tools.lock.json')}
            RECEIPT['installed_inputs'] = evidence
        if runtime_manifest:
            adapter, manifest = adapter_inputs(runtime_manifest, manifest_sha)
            keymap = recipe.BUILD / 'keymap/aether-us.xkm'
            recipe.verify(keymap, '65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768')
            (work / 'embedded-keymap.h').write_text('static const unsigned char aether_keymap[]={' + ','.join(map(str,keymap.read_bytes())) + '};\n')

        if installed_manifest:
            keymap = recipe.BUILD / 'keymap/aether-us.xkm'
            recipe.verify(keymap, '65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768')
            (work / 'embedded-keymap.h').write_text('static const unsigned char aether_keymap[]={' + ','.join(map(str,keymap.read_bytes())) + '};\n')
            evidence['keymap_sha256'] = recipe.digest(keymap)
        RECEIPT['patches'] = apply_patches(
            work, bool(adapter), bool(installed_manifest), devices or display_service,
            modules or display_service)
        server = work / 'xorg-server-21.1.26'
        proto = work / recipe.PROTO / 'include'
        fonts = work / 'libXfont2-2.0.10/include'
        pixman = work / 'pixman-0.46.4/pixman'
        generated = work / 'generated'
        generated.mkdir()
        (generated / 'dix-config.h').write_text(CONFIG)
        (generated / 'xkb-config.h').write_text(CONFIG)

        (generated / 'version-config.h').write_text(CONFIG)
        (generated / 'X11/Xtrans').mkdir(parents=True)
        for header in (work / 'xtrans-1.6.0').iterdir():
            if header.suffix in ('.h', '.c'): shutil.copyfile(header, generated / 'X11/Xtrans' / header.name)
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
              '-std=gnu11', '-Oz', '-fno-asynchronous-unwind-tables', '-fno-unwind-tables', '-fno-builtin', '-ffunction-sections', '-fdata-sections', '-fstack-protector-strong', '-D_GNU_SOURCE',
              '-DHAVE_DIX_CONFIG_H', '-DMAXDEVICES=32', '-Werror=implicit-function-declaration',
              '-Werror=incompatible-pointer-types', '-ffile-prefix-map=' + str(work) + '=/xvfb']
        for path in [generated, proto, fonts, pixman, work / 'libxkbfile-1.2.0/include', work / 'libX11-1.8.12/include', work / 'libXau-1.0.12/include', work / 'libmd-1.1.0/include'] + [server / name for name in
                     ('include', 'mi', 'fb', 'render', 'randr', 'dix', 'Xext', 'Xi', 'xkb', 'damageext', 'miext/damage', 'os', 'xfixes', 'miext/sync', 'present', 'damageext')]:
            cc += ['-I', str(path)]
        units = ['hw/vfb/InitInput.c', 'hw/vfb/InitOutput.c', 'mi/miinitext.c', 'dix/stubmain.c', 'Xi/stubs.c', 'damageext/damageext.c', 'os/timingsafe_memcmp.c']
        for folder in ('dix', 'fb', 'mi', 'os', 'render', 'randr', 'Xi', 'Xext', 'xfixes', 'miext/damage', 'miext/sync', 'present', 'xkb'):
            meson = (server / folder / 'meson.build').read_text()
            lists = re.findall(r'(?:srcs_\w+|sources)\s*=\s*\[(.*?)\]', meson, re.S)
            names = re.findall(r"'([^']+\.c)'", lists[0]) if lists else []
            if folder == 'xkb': names += ['ddxKillSrv.c', 'ddxPrivate.c', 'ddxVT.c']
            units += [folder + '/' + name for name in names]
        units.remove('xkb/ddxLoad.c')
        units += ['@keymap', '@sha1', '@io']
        (generated / 'config.h').write_text('#define HAVE_SYS_TYPES_H 1\n#define HAVE_STDINT_H 1\n')
        failures = []
        if adapter:
            units.remove('dix/stubmain.c')
            units.remove('@io')
            units += ['@installed'] if installed_manifest else ['@runtime', '@storage']
            cc += ['-DAETHER_DESKTOP_RUNTIME', '-DAESP_XTRANS_RUNTIME', '-I', str(work)]
        if devices or display_service:
            units.append('@devices')
            if not installed_manifest:
                units.append('@devicesstart')
        if display_service:
            cc += ['-DAETHER_DISPLAY_SERVICE']
        if modules:
            cc += ['-DAETHER_FIVE_WORKER_SERVER']
        objects = []
        replacements = {'@installed': HERE / 'installed.c', '@devices': HERE / 'devices.c', '@devicesstart': HERE / 'runtime-start.S', '@runtime': HERE / 'runtime.c', '@storage': HERE / 'runtime-storage.c', '@io': HERE / 'server-io.c', '@keymap': HERE / 'precompiled-keymap.c',
                        '@sha1': work / 'libmd-1.1.0/src/sha1.c'}
        if installed_manifest:
            generated_files = [work / 'embedded-keymap.h', *sorted(generated.rglob('*'))]
            evidence['generated'] = {str(p.relative_to(work)): recipe.digest(p)
                                     for p in generated_files if p.is_file()}
            evidence['compile_units'] = {u: recipe.digest(replacements.get(u, server / u))
                                         for u in units}
        for unit in units:
            target = stage / (unit.replace('/', '-') + '.o')
            try:
                source = replacements.get(unit, server / unit)
                run(cc + (['-Wall', '-Wextra', '-Werror'] if unit in ('@runtime','@storage') else []) + ['-I', str(generated), '-c', str(source), '-o', str(target)])
            except ValueError as error:
                failures.append({'unit': unit, 'error': str(error)[-8000:]})
                continue
            recipe.check('Advanced Micro Devices X86-64' in run([tools['readelf'], '-h', str(target)]), 'wrong target')
            objects.append(target)
        if adapter and not installed_manifest:
            for name in ('socket-libc.c', 'wire.c', 'native.c', 'native-start.S', 'xtrans-io.c'):
                relative='userland/experiments/socket-libc/'+name
                recipe.check(relative in manifest['files'], 'missing adapter pin')
                obj=stage / ('adapter-'+name+'.o')
                run(cc + ['-c', str(adapter / relative), '-o', obj])
                objects.append(obj)
        RECEIPT['compile_failures'] = failures
        print('compiled', len(objects), 'of', len(units) + (5 if adapter and not installed_manifest else 0), 'units')
        for failure in failures: print(failure['unit'], failure['error'][:300])
        archive = stage / 'libxvfb-server.a'
        run([tools['ar'], 'rcsD', str(archive), *map(str, objects)])
        defined = run([tools['nm'], '--defined-only', str(archive)])
        (stage / 'defined.txt').write_text(defined)
        imports = run([tools['nm'], '-u', str(archive)])
        (stage / 'undefined.txt').write_text(imports)
        if not failures:
            deps = recipe.BUILD / 'xvfb-deps-size'
            lib = sdk / 'stage/usr/lib'
            image = stage / 'Xvfb.elf'
            archives = {
                deps / 'libXfont2.a': '285fa9fe403044179eebfbf8d65b3ce4fa7c470cd90a266e4755e71c0249f7f2',
                deps / 'libfontenc.a': 'ebbcaa8ea00613233b8916aa20c8f91b964db360c08585399883391576e35432',
                deps / 'libz.a': '1453aaac535f8b6c8e629ad5c9615126338f1dfaba223b4577970cc6f9e0dee8',
                deps / 'libpixman-1.a': 'c087028f43817ec292fb1ae66b9ff305d94a12e235002f5f0925ac0bbb32f967',
                recipe.BUILD / 'x11/lib/libXau.a': 'ab2656c3ff397cee7ed169f832baa611f074be4ee236de7c9d34ab8f268d9674',
            }
            for path, pin in archives.items():
                recipe.verify(path, pin)
            link = [tools['lld'], '-static', '-s', '--gc-sections', '--icf=safe',
                    '-Map=' + str(stage / 'Xvfb.map'), '-z', 'noexecstack', '--no-undefined',
                    lib / 'crt1.o', lib / 'crti.o', '--start-group', archive, *archives,
                    lib / 'libc.a', '--end-group', lib / 'crtn.o', '-o', image]
            if installed_manifest:
                runtime_recipe = importlib.util.spec_from_file_location('installed_runtime', HERE.parent / 'native-service-runtime/build.py')
                runtime_module = importlib.util.module_from_spec(runtime_recipe)
                runtime_recipe.loader.exec_module(runtime_module)
                runtime = runtime_module.build(sdk, work / 'native-runtime', desktop=True)
                descriptor = adapter / manifest['descriptor']
                link[link.index(lib / 'libc.a'):link.index(lib / 'libc.a')] = [descriptor, '--whole-archive', runtime / 'libaether_runtime.a', '--no-whole-archive']
                link += ['--wrap=' + name for name in INSTALLED_WRAPS]
            if adapter and not installed_manifest:
                link += ['-e', '_aether_devices_start' if devices else '_aesp_start']
                names=('socket','bind','listen','accept','close','poll','ioctl','shutdown','getsockname','getpeername','setsockopt','stat','lstat','mkdir','unlink','access','__libc_malloc','__libc_malloc_impl','__libc_calloc','__libc_realloc','__libc_free','malloc','calloc','realloc','free','reallocarray','posix_memalign','aligned_alloc','write','writev','clock_gettime','gettimeofday','getrlimit','setrlimit','sysconf')
                link += ['--wrap='+name for name in names]
            if installed_manifest:
                before_link = link_hashes(link)
                evidence['link_inputs'] = {name.replace(str(work), '/xvfb'): digest
                                           for name, digest in before_link.items()}
                expected = json.loads((runtime / 'build.json').read_text())
                recipe.verify(runtime / 'libaether_runtime.a', expected['supplemental_sha256'])
                recipe.verify(descriptor, manifest['files'][manifest['descriptor']])
            run(link)
            if installed_manifest:
                link_hashes(link, before_link)
                installed_outputs(stage)
            recipe.check(not run([tools['nm'], '-u', '--extern-only', image]).strip(), 'server external imports')
            recipe.check('There are no relocations' in run([tools['readelf'], '-r', image]), 'server runtime relocations')
            linked_map = (stage / 'Xvfb.map').read_text()
            for name in ('dix_main', 'InitInput', 'InitOutput', 'vfbScreenInit',
                         'XkbExtensionInit', 'XkbCompileKeymap', 'XkmReadFile',
                         'RRExtensionInit', 'RenderExtensionInit', 'XFixesExtensionInit',
                         '_XSERVTransMakeAllCOTSServerListeners', '__wrap___aether_io' if installed_manifest else '__aether_io',
                         'pixman_image_create_bits', 'xfont2_init'):
                recipe.check(re.search(r'\b' + name + r'$', linked_map, re.M), 'missing linked server symbol ' + name)
            if adapter and not installed_manifest:
                adapter_inputs(runtime_manifest, manifest_sha)
                inspect_runtime_tls(image)
                recipe.check(not re.search(r'\s__libc_malloc_impl$',linked_map,re.M), 'unbounded libc allocator retained')
            if installed_manifest:
                installed_inputs(installed_manifest, installed_sha, display_service)
                recipe.check('__wrap_main' in linked_map and 'aefd_startup_native' in linked_map, 'missing installed startup')
                for symbol in ('__wrap_sysconf', 'aether_fatal_status', 'aether_accept', 'aether_setup',
                               'aether_input', 'aether_request', 'aether_written', 'aether_ipc_mark'):
                    recipe.check(re.search(r'\b' + symbol + r'$', linked_map, re.M),
                                 'missing installed Xvfb hook ' + symbol)
                recipe.check(bool(re.search(r'\baether_devices_init$', linked_map, re.M)) == display_service,
                             'installed display selection mismatch')
                recipe.check('_aether_devices_start' not in linked_map, 'diskless device entry in installed server')
                RECEIPT['launch_abi'] = 'aether-installed-af-unix-v1'
                recipe.sdk_tools(sdk)
                recipe.verify(keymap, evidence['keymap_sha256'])
                archive_hashes(inputs, pins)
                for path, digest in evidence['generated'].items():
                    recipe.verify(work / path, digest)
                for unit, digest in evidence['compile_units'].items():
                    recipe.verify(replacements.get(unit, server / unit), digest)
                RECEIPT['runtime'] = expected
            inspect_transport(image, tools['objdump'], run)
            print('linked server', image.stat().st_size, recipe.digest(image))

        for name in PINS:
            notice = work / name / ('COPYING-x11proto' if name == recipe.PROTO else 'COPYING')
            (stage / ('COPYING-' + name)).write_bytes(notice.read_bytes())
        (stage / 'dix-config.h').write_text(CONFIG)
        if installed_manifest:
            recipe.check(not failures, 'installed compilation incomplete')
            installed_outputs(stage)
        RECEIPT['outputs'] = {p.name: {'bytes': p.stat().st_size, 'sha256': recipe.digest(p)}
                          for p in sorted(stage.iterdir())}
        print('archive', RECEIPT['outputs']['libxvfb-server.a'])
        stage.rename(output)
        recipe.check(not failures, 'server compilation incomplete; see receipt')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--sdk', required=True, type=Path)
    parser.add_argument('--installed-manifest', type=Path)
    parser.add_argument('--installed-sha256')
    parser.add_argument('--runtime-manifest', type=Path)
    parser.add_argument('--manifest-sha256')
    parser.add_argument('--devices', action='store_true')
    parser.add_argument('--modules', action='store_true')
    parser.add_argument('--display-service', action='store_true')
    args = parser.parse_args()
    if args.display_service and not args.installed_manifest and not (args.devices and args.modules): parser.error('display service requires --devices --modules')
    if args.modules and not args.devices: parser.error('modules require --devices')
    if bool(args.installed_manifest) != bool(args.installed_sha256): parser.error('installed manifest and digest required together')
    if args.devices and not args.runtime_manifest: parser.error('devices require runtime adapter manifest')
    if bool(args.runtime_manifest) != bool(args.manifest_sha256): parser.error('runtime manifest and digest required together')
    recipe.check(not recipe.BUILD.is_symlink(), 'refuse symlinked build directory')
    recipe.BUILD.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', prefix='server-', suffix='.json', dir=recipe.BUILD, delete=False) as receipt:
        print('receipt', receipt.name, flush=True)
        try:
            build(args.inputs.resolve(), args.sdk.resolve(), args.runtime_manifest, args.manifest_sha256, args.devices, args.modules, args.display_service, args.installed_manifest, args.installed_sha256)
        except Exception as error:
            RECEIPT['failure'] = str(error)
            raise
        finally:
            json.dump(RECEIPT, receipt, indent=2)
