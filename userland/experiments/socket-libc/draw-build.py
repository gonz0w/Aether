# SPDX-License-Identifier: BSD-2-Clause
"""Build the real drawing client, desktop owner and Xtrans adapter offline."""
import argparse
import importlib.util
from pathlib import Path
import tempfile
import shutil
import json
import os
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('socket_check',HERE/'check.py')
recipe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)
ROOT=HERE.parents[2]
WRAPS='socket bind listen accept close poll ioctl shutdown getsockname getpeername setsockopt stat lstat mkdir unlink access'.split()
EXTENSION_PINS = {
    'lib/libxcb-randr.a': '8493d7771f7de8a54dd33b0f5ab39be189f8a4ca45af306486f87debca8da9ab',
    'lib/libxcb-xkb.a': '2d825bb28b0c0eef1fc74339808b0e5a09d66dee212cb28ecb0cbf13f2be589c',
    'include/xcb/randr.h': '910646163feeb1695d6f2e0b5bc49fe9fe9d80f815064c2fb10059a56b6b6bfc',
    'include/xcb/xkb.h': '91583e0ccc11c7e017cfb48d2b9faa7a6cad556491934087c9f055306da8d55d',
    'include/xcb/render.h': 'e5f76a9183896af58921da80be3dbe6ac33ff549009f41e125fdadf57f418126',
}

def extension_inputs(xcb, work):
    for name, expected in EXTENSION_PINS.items():
        path = xcb / name
        if not path.is_file() or recipe.digest(path) != expected:
            raise ValueError('missing or changed X11 extension input ' + name)
    for name in EXTENSION_PINS:
        if name.startswith('include/'):
            shutil.copyfile(xcb / name, work / name)

def build(sdk,xcb,output):
    tools=recipe.sdk_tools(sdk)
    if output.exists() or output.is_symlink(): raise ValueError('occupied output')
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=output) as directory:
        work=Path(directory)
        include=recipe.xcb_inputs(xcb,work)
        extension_inputs(xcb,work)
        (work/'empty').mkdir()
        cc=[tools['clang'],'--no-default-config','--target=x86_64-linux-musl','--sysroot='+str(work/'empty'),'-nostdinc','-isystem',str(sdk/'stage/usr/include'),'-I',str(include),'-std=c11','-D_GNU_SOURCE','-Os','-Wall','-Wextra','-Werror','-ffreestanding']
        objects=[]
        for name in ['socket-libc.c','wire.c','native.c','native-start.S','xcb-draw.c','xcb-storage.c','xtrans-io.c']:
            obj=work/(name+'.o')
            recipe.run(cc+['-c',HERE/name,'-o',obj],env={'LC_ALL':'C','TMPDIR':str(work)})
            if name=='xtrans-io.c': shutil.copyfile(obj,output/'xtrans-io.o')
            else: objects.append(obj)
        lib=sdk/'stage/usr/lib'
        recipe.run([tools['lld'],'-static','-z','noexecstack','--no-undefined','-e','_aesp_start',lib/'crt1.o',lib/'crti.o',*objects,xcb/'lib/libxcb-randr.a',xcb/'lib/libxcb-xkb.a',xcb/'lib/libxcb.a',xcb/'lib/libXau.a',lib/'libc.a',lib/'crtn.o',*['--wrap='+n for n in ['malloc','calloc','realloc','free','poll']],'-o',output/'draw-client.elf'])
        if recipe.run([tools['nm'],'-u','--extern-only',output/'draw-client.elf']).strip(): raise ValueError('unresolved client import')
        for name in ['xcb_get_image','xcb_get_image_reply','xcb_poly_fill_rectangle','xcb_create_gc','xcb_disconnect','xcb_randr_query_version','xcb_randr_query_version_reply','xcb_xkb_use_extension','xcb_xkb_use_extension_reply']:
            symbols=recipe.run([tools['nm'],'--defined-only',output/'draw-client.elf'])
            if not any(line.endswith(' '+name) for line in symbols.splitlines()): raise ValueError('missing '+name)
        shutil.copyfile(output/'draw-client.elf',work/'client.elf')
        print(recipe.run(['zig','test','--dep','native_elf','-Mroot='+str(HERE/'admission.zig'),'-Mnative_elf='+str(ROOT/'kernel/native_elf.zig')],cwd=work,env=dict(os.environ,ZIG_GLOBAL_CACHE_DIR=str(work/'zig-global'),ZIG_LOCAL_CACHE_DIR=str(work/'zig-local'))))
        recipe.run(['rustc','+1.98.0','--edition=2024','--target=x86_64-unknown-none','--cfg','socket_pair','--cfg','desktop_xvfb','-C','opt-level=s','-C','panic=abort','-C','relocation-model=static','-C','lto=fat','-C','codegen-units=1','-C','link-arg=-T'+str(ROOT/'user/native-connections/large-linker.ld'),'-C','link-arg=--oformat=binary',ROOT/'user/native-connections/supervisor.rs','-o',output/'desktop-owner.raw'])
        if (output/'desktop-owner.raw').stat().st_size>16384:raise ValueError('owner over ABI17 cap')
        (output/'wraps.json').write_text(json.dumps(WRAPS)+'\n')
        print(json.dumps({p.name:{'bytes':p.stat().st_size,'sha256':recipe.digest(p)} for p in sorted(output.iterdir()) if p.is_file()},indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sdk',type=Path,required=True);p.add_argument('--xcb',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();build(a.sdk.resolve(),a.xcb.resolve(),a.output.absolute())
