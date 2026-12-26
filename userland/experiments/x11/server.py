# SPDX-License-Identifier: BSD-2-Clause
"""Compile the software Xvfb server and report actual static-link gaps."""
import argparse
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


def installed_inputs(path, pin, display_service=False):
    recipe.verify(path, pin)
    manifest = json.loads(path.read_text())
    recipe.check(manifest.get('launch_abi') == 'aether-installed-af-unix-v1', 'installed descriptor ABI required')
    root = Path(manifest['root'])
    recipe.check(root.is_absolute(), 'installed input root must be absolute')
    files = manifest['files']
    if display_service:
        recipe.check(root == HERE.parents[2], 'display sources must belong to this checkout')
        for source in ('devices.c', 'devices-input.h', 'display-producer.h'):
            recipe.check(str((HERE / source).relative_to(root)) in files, 'unbound display source ' + source)
    descriptor = manifest['descriptor']
    recipe.check(descriptor in files, 'descriptor archive pin missing')
    for name, digest in files.items():
        recipe.check(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe installed path')
        recipe.verify(root / name, digest)
    return root, manifest


def installed_trace(server):
    for unit, anchor, call in (
        ('os/connection.c', 'newconn = _XSERVTransGetConnectionNumber(new_trans_conn);',
         'extern void aether_accept(void); aether_accept();'),
        ('dix/dispatch.c', 'lconnSetupPrefix = &connSetupPrefix;',
         'extern void aether_setup(unsigned); aether_setup(8 + 4 * lconnSetupPrefix->length);'),
        ('os/io.c', 'written += len;',
         'extern void aether_written(unsigned); aether_written(len);'),
        ('os/io.c', 'oci->bufcnt += result;',
         'extern void aether_input(void); aether_input();'),
        ('dix/dispatch.c', 'currentClient = client;',
         'extern void aether_request(unsigned, unsigned); aether_request(client->majorOp, client->req_len);'),
    ):
        path = server / unit
        text = path.read_text()
        recipe.check(text.count(anchor) == 1, 'unexpected X.Org trace site ' + anchor)
        text = text.replace(anchor, anchor + ' ' + call)
        path.write_text(text)


def installed_log(text):
    # Preserve AbortServer cleanup. Only classify known fatal format strings,
    # never rendered arguments, pointers or the diskless diagnostic hash.
    abort = 'void\nAbortServer(void)\n{'
    fatal = 'FatalError(const char *f, ...)\n{'
    recipe.check(text.count(abort) == text.count(fatal) == text.count('exit(1);') == 1
                 and text.index(abort) < text.index('exit(1);') < text.index(fatal),
                 'unexpected X.Org abort path')
    return (text.replace(abort, 'static int aether_status = 1;\n' + abort)
            .replace('exit(1);', 'exit(aether_status);')
            .replace(fatal, fatal + '\n    extern int aether_fatal_status(const char *);'
                     '\n    aether_status = aether_fatal_status(f);'))


def inspect_runtime_tls(image):
    data = image.read_bytes()
    offset = struct.unpack_from('<Q', data, 32)[0]
    count = struct.unpack_from('<H', data, 56)[0]
    tls = [struct.unpack_from('<II6Q', data, offset + i * 56) for i in range(count)]
    tls = [h for h in tls if h[0] == 7]
    recipe.check(len(tls) == 1 and 0 < tls[0][5] <= tls[0][6] <= 16, 'runtime TLS exceeds static startup budget')


def isolate_core_keys(text):
    # In 21.1.26 the shared core event's sequenceNumber holds the repeat
    # flag until WriteEventsToClient stamps the recipient's sequence.
    # Keep that stamp and the XKB filter's edits private to this delivery.
    write = '    WriteEventsToClient(client, count, pEvents);'
    recipe.check(text.count(write) == 1, 'unexpected core event delivery')
    return text.replace(write, '''    if (count == 1 && (type == KeyPress || type == KeyRelease)) {
        xEvent key = *pEvents;
        WriteEventsToClient(client, 1, &key);
    }
    else {
        WriteEventsToClient(client, count, pEvents);
    }''')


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
        if runtime_manifest:
            adapter, manifest = adapter_inputs(runtime_manifest, manifest_sha)
            keymap = recipe.BUILD / 'keymap/aether-us.xkm'
            recipe.verify(keymap, '65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768')
            (work / 'embedded-keymap.h').write_text('static const unsigned char aether_keymap[]={' + ','.join(map(str,keymap.read_bytes())) + '};\n')

        if installed_manifest:
            keymap = recipe.BUILD / 'keymap/aether-us.xkm'
            recipe.verify(keymap, '65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768')
            (work / 'embedded-keymap.h').write_text('static const unsigned char aether_keymap[]={' + ','.join(map(str,keymap.read_bytes())) + '};\n')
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
            # The private owner admits exactly one X0 listener. Use Xorg's
            # no-lock-file implementation without impersonating uid 0.
            utils = server / 'os/utils.c'
            text = utils.read_text()
            lock = '#define LOCK_SERVER\n'
            recipe.check(text.count(lock) == 1, 'unexpected X server lock selection')
            utils.write_text(text.replace(lock, '/* Private owner serializes X0. */\n'))
            # Only virtual core devices. Retain the upstream dynamic growth
            # and failure paths, but avoid reserving 512 event lists at boot.
            queue = server / 'mi/mieq.c'
            text = queue.read_text()
            size = '#define QUEUE_INITIAL_SIZE                 512'
            recipe.check(text.count(size) == 1, 'unexpected X server event queue')
            queue.write_text(text.replace(size, '#define QUEUE_INITIAL_SIZE 16'))
            # The master pointer stores three INT32s per valuator per sample.
            motion = server / 'dix/getevents.c'
            text = motion.read_text()
            history = '#define MOTION_HISTORY_SIZE 256'
            recipe.check(text.count(history) == 1, 'unexpected pointer history')
            text = text.replace(history, '#define MOTION_HISTORY_SIZE 16')
            # Keep the per-call buffers, barrier producer, and paired scroll
            # producer consistent. Each pointer fill emits at most raw + four
            # barriers + device. A scroll pair needs room for two such fills.
            batch = 'GetMaximumEventsNum(void)'
            start = text.index(batch)
            end = text.index('\n}', start)
            recipe.check(text[start:end].count('return 100;') == 1, 'unexpected X event batch')
            text = text[:start] + text[start:end].replace('return 100;', 'return 24;') + text[end:]
            pair = 'num_events + 4 < max_events'
            recipe.check(text.count(pair) == 1, 'unexpected X scroll pair bound')
            motion.write_text(text.replace(pair, 'num_events + 12 <= max_events'))
            barriers = server / 'Xi/xibarriers.c'
            text = barriers.read_text()
            limit = 'const int MAX_BARRIER_EVENTS = 64;'
            recipe.check(text.count(limit) == 1, 'unexpected X barrier bound')
            barriers.write_text(text.replace(limit, 'const int MAX_BARRIER_EVENTS = 4;'))
            units.remove('dix/stubmain.c')
            units.remove('@io')
            units += ['@installed'] if installed_manifest else ['@runtime', '@storage']
            cc += ['-DAETHER_DESKTOP_RUNTIME', '-DAESP_XTRANS_RUNTIME', '-I', str(work)]
            for unit, start, stage_id in [('os/log.c','FatalError(',120), ('hw/vfb/InitOutput.c','vfbScreenInit(',112), ('hw/vfb/InitOutput.c','InitOutput(',111), ('dix/dispatch.c','Dispatch(void)',113)]:
                path=server / unit
                text=path.read_text()
                at=text.index('\n'+start)
                brace=text.index('{',at)
                text=text[:brace+1]+'\n    extern void aether_stage(unsigned); aether_stage('+str(stage_id)+');'+text[brace+1:]
                if stage_id == 120 and installed_manifest:
                    text = installed_log(text)
                elif stage_id == 120:
                    brace=text.index(';',text.index('aether_stage(120)'))
                    text=text[:brace+1]+'\n    unsigned hash=0; for(unsigned i=0;i<64 && f[i];++i) hash=hash*33+(unsigned char)f[i]; aether_stage(32768+(hash&32767));'+text[brace+1:]
                path.write_text(text)
        if installed_manifest:
            installed_trace(server)
            # The authenticated Owner owns the display namespace. Xtrans must
            # not try to create or inspect a host-like temporary directory.
            transport = generated / 'X11/Xtrans/Xtranssock.c'
            text = transport.read_text()
            recipe.check(text.count('trans_mkdir(UNIX_DIR, mode)') == 2, 'unexpected Xtrans directory calls')
            transport.write_text(text.replace('trans_mkdir(UNIX_DIR, mode)', '0'))
        if devices or display_service:
            # Skip the disconnect scratch buffer only when the corresponding
            # upstream loop cannot reach a single matching device.
            for unit, kind in [('touch', 'touch'), ('gestures', 'gesture')]:
                path = server / ('dix/' + unit + '.c')
                text = path.read_text()
                needle = kind.capitalize() + 'ListenerGone(XID resource)\n{'
                recipe.check(text.count(needle) == 1, 'unexpected X listener cleanup')
                guard = """
    DeviceIntPtr candidate;
    for (candidate = inputInfo.devices; candidate; candidate = candidate->next)
        if (candidate->%s)
            break;
    if (!candidate)
        return;
""" % kind
                path.write_text(text.replace(needle, needle + guard))
            path=server / 'hw/vfb/InitInput.c'
            text=path.read_text()
            needle='    (void) mieqInit();'
            recipe.check(text.count(needle)==1,'unexpected DDX input initialization')
            path.write_text(text.replace(needle,needle+'\n    extern void aether_devices_init(DeviceIntPtr,DeviceIntPtr); aether_devices_init(p,k);'))
            units.append('@devices')
            if not installed_manifest:
                units.append('@devicesstart')
        if display_service:
            cc += ['-DAETHER_DISPLAY_SERVICE']
        if modules or display_service:
            events = server / 'dix/events.c'
            events.write_text(isolate_core_keys(events.read_text()))
            if modules:
                cc += ['-DAETHER_FIVE_WORKER_SERVER']
        objects = []
        replacements = {'@installed': HERE / 'installed.c', '@devices': HERE / 'devices.c', '@devicesstart': HERE / 'runtime-start.S', '@runtime': HERE / 'runtime.c', '@storage': HERE / 'runtime-storage.c', '@io': HERE / 'server-io.c', '@keymap': HERE / 'precompiled-keymap.c',
                        '@sha1': work / 'libmd-1.1.0/src/sha1.c'}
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
            run(link)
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
                RECEIPT['runtime'] = json.loads((runtime / 'build.json').read_text())
            inspect_transport(image, tools['objdump'], run)
            print('linked server', image.stat().st_size, recipe.digest(image))

        for name in PINS:
            notice = work / name / ('COPYING-x11proto' if name == recipe.PROTO else 'COPYING')
            (stage / ('COPYING-' + name)).write_bytes(notice.read_bytes())
        (stage / 'dix-config.h').write_text(CONFIG)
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
