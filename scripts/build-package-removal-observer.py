#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Compile a sealed independent readonly package oracle using public SDK inputs.

Without --runtime the output is a provider object. Supplying --runtime also
composes a readonly lifecycle and ISO using the existing AENBD002 profile.
The preserved-data digest is published after SPA eviction and runtime health.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import shlex
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool
RECORD = '9ec88bfcd7032d5d61e608b38c3893007d6401e3d17682774bec44feb4c9dfbf'
BINARY = '186e9a58ec814d85a70b6decbf2086f6dcab93bba80c75e6dc0390710e318d93'
LICENSE = '904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c'
FROZEN_OUTPUTS = Path('sys-init/docs/r1-combined-outputs.json')
FROZEN_OUTPUTS_SHA256 = '2c75752f30058625142fa050b1e6bd08f1841a7be9609750dc2c0d228e7a7620'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pin(value):
    if not re.fullmatch('[0-9a-f]{64}', value) or value == '0'*64:
        raise argparse.ArgumentTypeError('expected nonzero lowercase SHA256')
    return value


def verify_inputs(args, sdk, support, base):
    if not args.frozen_candidate:
        import runpy
        engine = runpy.run_path(str(ROOT/'scripts/r1_openzfs_engine.py'))
        if digest(sdk/'lib/libc.a') != engine['SDK_SHA']:
            raise ValueError('SDK archive pin mismatch')
        if digest(support/'support.json') != engine['SUPPORT_SHA']:
            raise ValueError('support receipt pin mismatch')
        return None
    if not args.development or args.runtime is None:
        raise ValueError('frozen candidate requires development and runtime')
    record = ROOT/FROZEN_OUTPUTS
    if record.is_symlink() or digest(record) != FROZEN_OUTPUTS_SHA256:
        raise ValueError('frozen candidate output record differs')
    expected = json.loads(record.read_bytes())
    root = base.parent.parent
    if (base != root/'combined/engine' or sdk != root/'sdk/stage/usr'
            or support != root/'support'
            or args.runtime.resolve(strict=True) != root/'runtime'):
        raise ValueError('frozen candidate input layout differs')
    if args.operation != expected['artifacts']['combined/iso/image/aether.iso']:
        raise ValueError('frozen candidate operation differs')
    for name, value in expected['artifacts'].items():
        path = root/name
        if path.is_symlink() or not path.is_file() or digest(path) != value:
            raise ValueError('frozen candidate artifact differs '+name)
    return FROZEN_OUTPUTS_SHA256


def build(args):
    # The base supplies generated upstream headers only. No base provider,
    # object, executable or writer implementation is linked into this object.
    support = args.support.resolve(strict=True)
    sdk = args.sdk.resolve(strict=True)
    base = args.base_engine.resolve(strict=True)
    lock = json.loads(args.tools_lock.read_text())
    tools = lock['tools']
    for name in ('clang', 'nm'):
        if digest(Path(tools[name]['path'])) != tools[name]['sha256']:
            raise ValueError('tool pin mismatch '+name)
    candidate_pin = verify_inputs(args, sdk, support, base)
    args.work.mkdir(mode=0o700)
    work = args.work.resolve(strict=True)
    config = support/'include/zfs_config.h'
    receipt = json.loads((support/'support.json').read_text())
    if receipt['config_sha256']['zfs_config.h'] != digest(config):
        raise ValueError('support configuration differs')
    header = '#ifndef AETHER_PACKAGE_REMOVAL_PINS_H\n#define AETHER_PACKAGE_REMOVAL_PINS_H\n'
    header += f'#define REMOVAL_CHECKPOINT {args.checkpoint}U\n'
    header += f'#define REMOVAL_DEVELOPMENT {int(args.development)}\n'
    header += f'#define REMOVAL_TOOLS {int(args.section == "tools")}\n'
    pins = dict(RECORD=RECORD, BINARY=BINARY, LICENSE=LICENSE,
                ZSTD='cc9bfddedd664b9a5334581af786516d149c3fbd2c7e65735985acf17bce5935',
                INTENT=args.intent or '0'*64, OPERATION=args.operation)
    for name, value in pins.items():
        header += 'static const unsigned char REMOVAL_'+name+'[32] = {'
        header += ','.join('0x'+value[i:i+2] for i in range(0,64,2))+'};\n'
    header += '#endif\n'
    (work/'package-removal-pins.h').write_text(header)
    env = {'PATH':'/usr/bin:/bin','LC_ALL':'C','TMPDIR':str(work)}
    started = time.monotonic()
    resource = run_tool([tools['clang']['path'], '-print-resource-dir'], env,
                        work / 'resource.log', timeout=10).decode().strip()
    recipe = json.loads((ROOT/'scripts/r1-openzfs-compile.json').read_text())
    roots = dict(work=base,support=support,sdk=sdk,root=ROOT,
        zfs=support/'zfs-71a9f9578616a90c3c14bb59629fb4d31bfd68d1',clang_resource=Path(resource))
    expand = lambda text: re.sub(r'@([a-z_]+)',lambda m:str(roots[m[1]]),text)
    flags = ['-I',str(support/'include')] + [expand(arg) for arg in recipe['flags'][3]]
    source = ROOT/'user/storage/openzfs-volume/package-removal-readback.c'
    output = work/'observer.o'
    command = [tools['clang']['path'],*flags,'-std=c17','-I'+str(work),
        '-fstack-usage','-c',str(source),'-o',str(output)]
    run_tool(command, env, work / 'compile.log', timeout=180, cwd=ROOT)
    report = dict(schema='aether-package-removal-observer-object-v1',checkpoint=args.checkpoint,
        intent_sha256=args.intent,operation=args.operation,command=command,section=args.section,
        development=args.development,
        source_sha256=digest(source),pins_sha256=digest(work/'package-removal-pins.h'),
        tools_lock_sha256=digest(args.tools_lock),elapsed_seconds=time.monotonic()-started,
        returncode=0, readonly=True, guest_qualified=False)
    if candidate_pin is not None:
        report['frozen_candidate_outputs_sha256'] = candidate_pin
    if args.development:
        report['development_source_sha256'] = digest(ROOT/'user/storage/openzfs-volume/development-removal-readback.inc')
    symbols = run_tool([tools['nm']['path'], str(output)], env, work / 'symbols.txt', timeout=10)
    report.update(object_sha256=digest(output), bytes=output.stat().st_size)
    exported = [line.split()[-1] for line in symbols.decode().splitlines()
                if len(line.split()) == 3 and line.split()[1].upper() == 'T']
    forbidden = ('write', 'mkdir', 'rename', 'remove', 'create', 'unlink', 'own_write')
    if any(any(word in symbol for word in forbidden) for symbol in exported):
        raise ValueError('unexpected mutation API')
    report['status'] = 'pass'
    if args.runtime is not None:
        compose(args, work, base, roots, tools, recipe, expand, env, report, started)
    report['elapsed_seconds'] = time.monotonic() - started
    (work / 'observer.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(status=report['status'], receipt=str(work / 'observer.json'))))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('work','base-engine','support','sdk','tools-lock'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--runtime',type=Path)
    parser.add_argument('--frozen-candidate', action='store_true',
                        help='use only the recorded frozen R1 development inputs')
    parser.add_argument('--development',action='store_true',help='read compiler ALP1 exports at checkpoints 0, 1 and 2')
    parser.add_argument('--checkpoint',type=int,choices=range(14),required=True)
    parser.add_argument('--section', choices=('original', 'tools'), required=True)
    parser.add_argument('--intent',type=pin)
    parser.add_argument('--operation',type=pin,required=True)
    args = parser.parse_args()
    if args.frozen_candidate and (not args.development or args.runtime is None):
        parser.error('frozen candidate requires --development and --runtime')
    if args.development and (args.checkpoint not in (0,1,2) or args.intent is not None):
        parser.error('development requires checkpoint 0, 1 or 2 and no intent')
    if not args.development and bool(args.checkpoint)!=(args.intent is not None):
        parser.error('recovery requires an intent pin, initial readback omits it')
    return build(args)


def compose(args, work, base, roots, tools, recipe, expand, env, report, started):
    import home_reader
    from fs_launch import labels
    runtime = args.runtime.resolve(strict=True)
    if digest(runtime/'libaether_runtime.a') != '661a590b5779605008947559e76c9ff22229b62324aac9f4c937aca30e5fa440':
        raise ValueError('runtime pin mismatch')
    for name in ('lld','rustc','zig','xorriso'):
        if digest(Path(tools[name]['path'])) != tools[name]['sha256']:
            raise ValueError('tool differs '+name)
    roots['runtime']=runtime
    commands=[]
    def run(label, command):
        if time.monotonic()-started>=300:
            raise ValueError('observer build deadline')
        commands.append(dict(label=label,argv=list(map(str,command))))
        return run_tool(command,env,work/(label+'.log'),
            timeout=min(180,300-(time.monotonic()-started)),cwd=ROOT)
    volume=ROOT/'user/storage/openzfs-volume'
    service=ROOT/'user/storage/service-runtime'
    (work/'home-reader-observe.inc').write_text(home_reader.render_observer(
        (service/'engine-observe.inc').read_text()))
    (work/'startup.c').write_text(home_reader.render_startup(
        (service/'engine-startup.c').read_text(),True))
    importer=(volume/'spa-zpl-recover.inc').read_text()
    importer=home_reader.replace(importer,
        'extern int aether_pool_namespace_recover(spa_t *);',
        '#include "package-removal-readback.h"\n'
        'extern unsigned char aether_home_reader_digest[32];\n'
        'extern unsigned aether_home_reader_ready;')
    importer=home_reader.replace(importer,
        '        error = aether_pool_namespace_recover(spa);',
        '        struct aether_package_removal_observation observed = {0};\n'
        '        error = aether_package_removal_readback(spa, &observed);\n'
        '        if (!error) {\n'
        '            memcpy(aether_home_reader_digest, observed.preserved, 32);\n'
        '            aether_home_reader_ready = 1;\n'
        '        }')
    (work/'spa.c').write_text(home_reader.render_spa(
        (base/'base/port/spa-active.c').read_text(),importer))
    (work/'namespace-label.inc').write_text(labels((volume/'namespace-label.inc').read_text()))
    # Quoted includes search next to the original source first. Copy the small
    # unchanged label wrapper so the selected derived include wins explicitly.
    (work/'label.c').write_bytes((volume/'pool-label.c').read_bytes())
    common=['-I'+str(work),'-I'+str(volume),'-I'+str(service),'-I'+str(base/'base/port')]
    for label, index, source in [('startup',0,work/'startup.c'),
                                ('spa',3,work/'spa.c'),('label',9,work/'label.c')]:
        flags=[expand(arg) for arg in recipe['flags'][index]
               if arg not in ('-DENGINE_WRITE_MODE','-DENGINE_ZPL_WRITE')]
        flags=[arg.replace('-DBLOCK_READONLY=0','-DBLOCK_READONLY=1') for arg in flags]
        run(label,[tools['clang']['path'],*common,*flags,'-DAETHER_POOL_NAMESPACE=1',
            '-c',source,'-o',work/(label+'.o')])
    replacements={
        str(base/'base/port/spa-active-selected.o'):str(work/'spa.o'),
        str(base/'launch/pool-home-label.o'):str(work/'label.o'),
        str(base/'launch/home-provider.o'):str(work/'observer.o'),
        str(base/'launch/home-libzpool.o'):str(work/'libzpool.o'),
    }
    linked_inputs={}
    def relink(index,label,output):
        argv=[expand(arg) for arg in recipe['actions'][index][1]]
        drop={str(base/'home-engine-rust/filesystem-home.o'),
              str(base/'base/port/zpl-accounting.o'),str(base/'base/port/zpl-quota.o')}
        argv=[replacements.get(arg,arg) for arg in argv if arg not in drop]
        argv=[('-Map='+str(work/(label+'.map'))) if arg.startswith('-Map=') else arg for arg in argv]
        argv[-1]=str(output)
        for arg in argv:
            path=Path(arg)
            if path.is_file(): linked_inputs[arg]=digest(path)
        run(label,[tools['lld']['path'],*argv])
    relink(182,'partial',work/'libzpool.o')
    relink(245,'combined',work/'engine-linked.o')
    final=[expand(arg) for arg in recipe['actions'][249][1]]
    remove={str(base/'home-engine-rust/rustc/launch-home-owner.o'),
            str(base/'launch/home-engine.o'),str(base/'launch/home-import.o')}
    final=[arg for arg in final if arg not in remove]
    final=[str(work/'engine-linked.o') if arg==str(base/'launch/home-engine-linked.o') else arg for arg in final]
    final=[('-Map='+str(work/'engine.map')) if arg.startswith('-Map=') else arg for arg in final]
    final.insert(0,str(work/'startup.o'))
    final[-1]=str(work/'engine.elf')
    for arg in final:
        if Path(arg).is_file():linked_inputs[arg]=digest(Path(arg))
    run('link',[tools['lld']['path'],*final])
    imports=run('undefined',[tools['nm']['path'],'--undefined-only',work/'engine.elf'])
    if any(row.split()[-1]!='_DYNAMIC' for row in imports.decode().splitlines() if row.split()):
        raise ValueError('unresolved observer symbols')
    controller=(ROOT/'user/storage/session/readback.rs').read_text()
    a=controller.index('        let tags: &[u8] =')
    b=controller.index('        check(call(0x20002, owner, 0, 0, 0).0 == 0);',a)
    controller=controller[:a]+'''        if generation == 1 {
            for offset in 0..256 {
                let value = byte(owner, offset);
                check(offset % 8 == 0 || value == 0);
            }
            check(call(0x20003, owner, 256, 0, 0).0 == -11);
        } else {
            for (stage, tag) in b"BNR".iter().enumerate() {
                check(byte(owner, stage*8) == *tag);
                let total = u16::from_le_bytes([byte(owner, stage*8+6),byte(owner, stage*8+7)]);
                check(total == 8192);
            }
            check(call(0x20003, owner, 24, 0, 0).0 == -11);
        }
'''+controller[b:]
    (work/'controller.rs').write_text(controller)
    run('controller',[tools['rustc']['path'],'--edition=2024','--target=x86_64-unknown-none',
        '-Dwarnings','-C','linker='+tools['lld']['path'],'-C','opt-level=2','-C','panic=abort','-C','relocation-model=static',
        '-C','link-arg=-T'+str(ROOT/'user/protection/linker.ld'),'-C','link-arg=--oformat=binary',
        work/'controller.rs','-o',work/'controller.bin'])
    import struct
    engine=(work/'engine.elf').read_bytes()
    owner=(work/'controller.bin').read_bytes()
    if not 0<len(owner)<=4096 or not 0<len(engine)<=8388608:
        raise ValueError('reader image geometry exceeded')
    (work/'native-c.bin').write_bytes(struct.pack('<8sII',b'AENBD002',len(engine),len(owner))+
        bytes([91])*32+engine+owner)
    flags='native-memory native-memory-large native-image-large native-backing native-service-memory native-threads native-thread-pair native-thread-reuse native-thread-origin native-service-workers native-clock native-entropy native-rtc native-service-block native-service-cleanup-trace'.split()
    tool_bin=work/'tools'
    tool_bin.mkdir()
    (tool_bin/'python3').symlink_to(sys.executable)
    (tool_bin/'xorriso').symlink_to(tools['xorriso']['path'])
    wrapper=tool_bin/'rustc'
    wrapper.write_text('#!/bin/sh\nexec '+shlex.quote(tools['rustc']['path'])+
        ' -C linker='+shlex.quote(tools['lld']['path'])+' \"$@\"\n')
    wrapper.chmod(0o700)
    env.update(PATH=str(tool_bin)+':/usr/bin:/bin',PYTHONDONTWRITEBYTECODE='1')
    run('kernel',[tools['zig']['path'],'build','-p',work,'--cache-dir',work/'cache',
        '--global-cache-dir',ROOT/'.zig-cache/global','-Dsmp=false',
        '-Dnative-c-image='+str(work/'native-c.bin'),*['-D'+flag+'=true' for flag in flags]])
    if any(digest(Path(path))!=expected for path,expected in linked_inputs.items()):
        raise ValueError('observer link input changed')
    report.update(lifecycle='readonly import/disown/eviction and runtime health before publication',
        linked_inputs=linked_inputs,commands=commands,engine_sha256=digest(work/'engine.elf'),
        controller_sha256=digest(work/'controller.bin'),envelope_sha256=digest(work/'native-c.bin'),
        iso_sha256=digest(work/'aether.iso'),
        python=dict(path=sys.executable,sha256=digest(Path(sys.executable))),
        readonly_provider_symbols_sha256=digest(work/'symbols.txt'),
        preserved_projection='32 eight-byte rows, digest at offsets 0,8,...248',
        status='prepared',guest_qualified=False)


if __name__=='__main__':
    raise SystemExit(main())
