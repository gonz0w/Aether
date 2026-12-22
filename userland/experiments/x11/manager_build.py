# SPDX-License-Identifier: BSD-2-Clause
"""Build pinned FVWM with the XCB handoff or the native upstream event loop."""
import argparse
import ast
import hashlib
import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tarfile
import tempfile
import zipfile
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT.parents[2] / 'fvwm3'
COMMIT = '9c6308ca287bd5ef2a51d6386579af9f67e91ae8'
WHEELS = {'meson-1.9.1-py3-none-any.whl': 'f824ab770c041a202f532f69e114c971918ed2daff7ea56583d80642564598d0', 'ninja-1.13.0-py3-none-macosx_10_9_universal2.whl': 'fa2a8bfc62e31b08f83127d1613d10821775a0eb334197154c4d6067b7068ff1'}

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def need(ok, message):
    if not ok:
        raise ValueError(message)

def main(session, pin, full_loop=False, module_object=None, module_patcher=None):
    need(digest(session) == pin, 'session changed')
    need(subprocess.check_output(['git', '-C', SOURCE, 'rev-parse', 'HEAD'], text=True).strip() == COMMIT, 'desktop source changed')
    output = ROOT / ('userland/build/fvwm-full-loop' if full_loop else 'userland/build/fvwm-manager')
    output.mkdir(mode=448, exist_ok=False)
    receipt = {'source': COMMIT, 'session': pin, 'full_loop': full_loop, 'checks': []}
    pinned = {session: pin}
    if full_loop:
        need(module_object and module_patcher, 'full loop requires the standalone module')
        for path in (module_object, module_patcher,
                     ROOT / 'userland/experiments/socket-libc/module-link.py',
                     HERE / 'full-loop-glue.c', HERE / 'runtime-storage.c'):
            pinned[path] = digest(path)
        receipt['input_hashes'] = {str(p): h for p, h in pinned.items()}
    try:
        with tempfile.TemporaryDirectory(prefix='wm-', dir=output) as directory:
            work = Path(directory)
            source = work / 'source'
            source.mkdir()
            tools = work / 'bin'
            tools.mkdir()
            raw = subprocess.check_output(['git', '-C', SOURCE, 'archive', COMMIT], timeout=180)
            with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
                archive.extractall(source, filter='data')
            receipt['source_archive_sha256'] = hashlib.sha256(raw).hexdigest()
            entry = source / 'fvwm/fvwm3.c'
            text = entry.read_text()
            for old in ('\treopen_fd(0, "rb", stdin);', '\treopen_fd(1, "wb", stdout);', '\treopen_fd(2, "wb", stderr);', '\t\tmkdir(fvwm_userdir, 0777);'):
                need(text.count(old) == 1, 'unexpected pinned startup')
                text = text.replace(old, '/* Diskless profile has no stdio or writable user directory. */')
            entry.write_text(text)
            if full_loop:
                patcher = ROOT / 'userland/experiments/socket-libc/module-link.py'
                subprocess.run([sys.executable, '-B', patcher, source], check=True, timeout=180)
                if module_patcher:
                    spec = importlib.util.spec_from_file_location('module_patcher', module_patcher)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    mod.patch_source(source)
            (tools / 'git').write_text('#!/bin/sh\nGIT_CEILING_DIRECTORIES="' + str(work) + '" exec /usr/bin/git "$@"\n')
            (tools / 'git').chmod(493)
            wheelroot = SOURCE / 'builddir/port52-native-wm-20261218/wheels'
            for name, hash in WHEELS.items():
                path = wheelroot / name
                need(digest(path) == hash, 'changed host build tool')
                with zipfile.ZipFile(path) as archive:
                    if name.startswith('meson'):
                        for item in archive.infolist():
                            if item.filename.startswith('mesonbuild/') and (not item.is_dir()):
                                target = work / 'python' / item.filename
                                target.parent.mkdir(parents=True, exist_ok=True)
                                target.write_bytes(archive.read(item))
                    else:
                        ninja = tools / 'ninja'
                        ninja.write_bytes(archive.read('ninja-1.13.0.data/scripts/ninja'))
                        ninja.chmod(493)
            (tools / 'meson').write_text('#!/bin/sh\nPYTHONPATH="' + str(work / 'python') + '" exec "' + sys.executable + '" -B -m mesonbuild.mesonmain "$@"\n')
            (tools / 'meson').chmod(493)
            os.environ['PATH'] = str(tools) + ':' + str(Path.home() / 'go/pkg/mod/golang.org/toolchain@v0.0.1-go1.27.4.darwin-arm64/bin') + ':' + os.environ['PATH']
            sys.path.insert(0, str(source / 'tools/maintenance'))
            wm = importlib.import_module('aether_wm')
            actual_run = subprocess.run
            final_objects = []
            module_objects = []

            def bounded_run(*args, **kwargs):
                kwargs.setdefault('timeout', 180)
                try:
                    result = actual_run(*args, **kwargs)
                except Exception:
                    logs = list(work.rglob('meson-log.txt'))
                    if logs:
                        (output / 'failed-build.log').write_text(logs[0].read_text()[-65536:])
                    raise
                command = args[0] if args else kwargs.get('args', [])
                if command and command[0] == 'ninja' and ('-t' not in command) and ('-C' in command) and ('fvwm3' in command or 'modules/FvwmMFL/FvwmMFL' in command):
                    builddir = Path(command[command.index('-C') + 1])
                    def finalize(target):
                        lines = subprocess.check_output(['ninja', '-C', builddir, '-t', 'commands', target], env=kwargs.get('env'), text=True, timeout=180).splitlines()
                        original = shlex.split(lines[-1])
                        need(not any((x in ('&&', ';', '|') for x in original)), 'unsupported link command')
                        selected = list(original)
                        at = selected.index(str(runtime))
                        need(selected[at - 1] == '-Wl,--whole-archive' and selected[at + 1] == '-Wl,--no-whole-archive', 'unexpected runtime link group')
                        del selected[at - 1:at + 2]
                        selected = [arg.replace(',--undefined=aether_runtime_init', '') for arg in selected]
                        # Use the no-FD-passing XCB archive from the pinned #247 build.
                        for name in ('libxcb.a', 'libXau.a'):
                            old = str(clients / 'sysroot/usr/lib' / name)
                            new = ROOT / 'userland/build/x11/lib' / name
                            if target != 'fvwm3' and old not in selected:
                                continue
                            need(selected.count(old) == 1 and new.is_file(), 'missing native XCB input')
                            selected[selected.index(old)] = str(new)
                            receipt.setdefault('native_xcb', {})[name] = digest(new)
                        insert = next((i for i, x in enumerate(selected) if x == '-Wl,--start-group'), 1)
                        # The joined session contains an independently linked copy of the same
                        # pinned FVWM cJSON/background-plan source. Keep only those duplicate
                        # exports private; every libc/socket export remains globally checked.
                        nm = str(Path(selected[0]).with_name('llvm-nm'))
                        objcopy = str(Path(selected[0]).with_name('llvm-objcopy'))

                        def defined(path):
                            data = subprocess.check_output([nm, '--defined-only', '--extern-only', path], text=True, timeout=180)
                            return {line.split()[-1] for line in data.splitlines() if len(line.split()) >= 3}
                        input_object = session if target == 'fvwm3' else module_object
                        duplicates = defined(input_object) & defined(builddir / 'libs/libfvwm3.a')
                        need((full_loop or duplicates) and all((n.startswith('cJSON_') or n == 'background_plan_format' for n in duplicates)), 'unexpected session duplicate')
                        private = work / 'session-private.o'
                        actual_run([objcopy, *['--localize-symbol=' + n for n in sorted(duplicates)], input_object, private], check=True, timeout=180)
                        need(defined(private) == defined(input_object) - duplicates, 'session localization changed other exports')
                        receipt['session_localized'] = {'symbols': sorted(duplicates), 'sha256': digest(private)}
                        selected[insert:insert] = [str(private), *(final_objects if target == 'fvwm3' else module_objects)]
                        wraps = ('XOpenDisplay', 'malloc', 'calloc', 'realloc', 'free', 'reallocarray', 'posix_memalign', 'aligned_alloc', '__libc_malloc', '__libc_malloc_impl', '__libc_calloc', '__libc_realloc', '__libc_free', 'poll')
                        if full_loop:
                            wraps = tuple(n for n in wraps if n != 'XOpenDisplay') + ('clock_gettime', 'gethostname', 'xcb_connect', 'xcb_connect_to_display_with_auth_info')
                        if target != 'fvwm3':
                            wraps = ('malloc', 'calloc', 'realloc', 'free', 'reallocarray', 'posix_memalign', 'aligned_alloc', '__libc_malloc', '__libc_malloc_impl', '__libc_calloc', '__libc_realloc', '__libc_free', 'read', 'write', 'readv', 'writev', 'poll', 'accept', 'accept4', 'close', 'fcntl', 'clock_gettime', 'gettimeofday', 'getpid', 'evutil_make_internal_pipe_', 'evconnlistener_new_bind')
                        selected += ['-Wl,-e,_aesp_start', *['-Wl,--wrap=' + n for n in wraps]]
                        actual_run(selected, cwd=builddir, env=kwargs.get('env'), check=True, timeout=180)
                        receipt.setdefault('final_links', {})[target] = selected
                        receipt['final_link'] = selected
                        shutil.copyfile(builddir / target, output / ('linked-fvwm3.elf' if target == 'fvwm3' else 'linked-FvwmMFL.elf'))
                    finalize('fvwm3')
                    if full_loop and module_object:
                        finalize('modules/FvwmMFL/FvwmMFL')
                return result
            wm.subprocess.run = bounded_run
            original = wm.cross_file

            def cross(build, toolset, sdk, runtime, clients, run, extra=()):
                path = original(build, toolset, sdk, runtime, clients, run, extra)
                cc = [str(toolset['clang']), '--no-default-config', '--target=x86_64-linux-musl', '-nostdinc', '-I', str(sdk / 'stage/usr/include'), '-I', str(clients / 'usr/include'), '-I', str(source), '-I', str(build), '-I', str(build / 'support'), '-D_GNU_SOURCE', '-Oz', '-ffunction-sections', '-fdata-sections', '-fstack-protector-strong']
                for name in (('full-loop-glue.c' if full_loop else 'manager-glue.c'), 'runtime-storage.c'):
                    obj = build / (name + '.o')
                    run(cc + ['-c', HERE / name, '-o', obj])
                    final_objects.append(str(obj))
                    if name == 'runtime-storage.c':
                        module_objects.append(str(obj))
                if full_loop and module_object:
                    obj = build / 'module-start.o'
                    run(cc + ['-c', ROOT / 'userland/experiments/socket-libc/native-start.S', '-o', obj])
                    module_objects.append(str(obj))
                return path
            wm.cross_file = cross
            original_check = wm.deps.check_static

            def check_session(elf, symbols, required):
                if 'aether_desktop_main' in required or (full_loop and ('XOpenDisplay' in required or 'event_base_dispatch' in required)):
                    required = required - {'aether_runtime_init'} | {'_aesp_start', '__aether_io'}
                return original_check(elf, symbols, required)
            wm.deps.check_static = check_session
            if full_loop:
                wm.TARGETS['fvwm3'].discard('aether_runtime_init')
                wm.TARGETS['fvwm3'].update({'_aesp_start', '__aether_io', 'aether_module_launch'})
            else:
                wm.TARGETS['fvwm3'].discard('XOpenDisplay')
                wm.TARGETS['fvwm3'].update({'__wrap_XOpenDisplay', 'aether_desktop_main', 'aether_fvwm_geometry', 'gravity_resize'})
            sdk = ROOT.parent / 'native-current/sdk'
            runtime = ROOT.parent / 'native-utc-v3/runtime/libaether_runtime.a'
            clients = SOURCE / 'builddir/port52-c-package-20261218/native'
            llvm = SOURCE / 'builddir/port52-native-wm-20261218/compiler-rt-21.1.8.src.tar.xz'
            build = work / 'meson'
            build.mkdir()
            receipt['wm'] = wm.build(sdk, runtime, clients, llvm, output, build)
            for path, expected in pinned.items():
                need(digest(path) == expected, 'input changed during build')
    except Exception as error:
        receipt['failure'] = str(error)
        raise
    finally:
        (output / 'receipt.json').write_text(json.dumps(receipt, indent=2))
if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--session', type=Path, required=True)
    p.add_argument('--session-sha256', required=True)
    p.add_argument('--full-loop', action='store_true')
    p.add_argument('--module-object', type=Path)
    p.add_argument('--module-patcher', type=Path)
    a = p.parse_args()
    main(a.session.resolve(), a.session_sha256, a.full_loop, a.module_object, a.module_patcher)
