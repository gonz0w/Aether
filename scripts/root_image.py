# SPDX-License-Identifier: BSD-2-Clause
"""Private, single-engine root-pool image using the R1 compile recipe."""
import json
import os
from pathlib import Path
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / 'user/storage/service-runtime'


def select(recipe, pool, leaf, *, install=False, settings=False, installed=False):
    """Specialize the two frontend objects, provider, label and link."""
    actions = recipe['actions']
    flags = recipe['flags']
    defines = ['-DAETHER_ROOT_POOL=1']
    if settings:
        if not install:
            raise ValueError('First-boot settings require an installation')
        defines.append('-DAETHER_ROOT_SETTINGS=1')
    if installed:
        if not (pool and leaf and settings):
            raise ValueError('Installed service requires exported identities and settings')
        defines.extend(['-DAETHER_INSTALLED_SERVICE=1', '-DAETHER_ROOT_INSTALL=1'])
        flags[1].append('-I@work')
    elif install:
        # Leave the fixed ELF admission and backing ceilings intact. Only
        # optimize the installer's two large OpenZFS source groups for size.
        for group in (2, 7):
            flags[group][flags[group].index('-O2')] = '-Os'
        defines.append('-DAETHER_ROOT_INSTALL=1')
        flags[1].extend(['-I@work', '-I@support/zlib-1.3.2'])
    if pool:
        defines += [f'-DAETHER_ROOT_GUID={pool}ULL', f'-DAETHER_ROOT_LEAF={leaf}ULL']
    for group in (0, 1, 8, 9):
        flags[group].extend(defines)
    for group in (1, 8):
        flags[group].remove('-DAETHER_POOL_NAMESPACE=1')
    volume = '@root/user/storage/openzfs-volume/'
    actions[1][1] = volume + 'root-pool.c'
    actions[178][1] = volume + 'pool-label.c'
    if installed:
        # Keep the native Rust service, normal writer and both import/export.
        actions[179][1] = volume + 'root-provider.c'
        return
    actions[0][1] = '@work/launch/root-engine.c'
    actions[179][1] = '@work/launch/root-provider.c' if install else volume + 'zpl-mutate.c'
    actions[182][1].remove('@work/home-engine-rust/filesystem-home.o')
    link = actions[-1][1]
    link.remove('@work/home-engine-rust/rustc/launch-home-owner.o')
    if pool:
        link.remove('--undefined=spa_export')
    else:
        link.remove('--undefined=spa_import')
        obj = '@work/launch/zpl-roots.o'
        actions.insert(-1, [9, volume + 'zpl-roots.c', obj])
        link.insert(link.index('@work/launch/home-import.o'), obj)


def image(work, tools, engine, role, pool, leaf, digest, installation=None):
    cold = role == 'root-read'
    for name in ('zig', 'xorriso'):
        if digest(Path(tools[name]['path'])) != tools[name]['sha256']:
            raise ValueError('root image tool mismatch: ' + name)
    settings = installation is not None and 'first_boot_sha256' in installation
    env = os.environ.copy()
    if settings:
        config = work / 'first-boot.bin'
        if digest(config) != installation['first_boot_sha256']:
            raise ValueError('First-boot record changed before supervisor build')
        env['AETHER_FIRST_BOOT_FILE'] = str(config.resolve())
    # Cold launch preparation uses statically linked copy and compare routines.
    # Sys-init's two-page map keeps their resolved GOT in the immutable image.
    linker = (ROOT / 'sys-init/prototypes/native-supervisor/init-large.ld'
              if settings and cold else SERVICE / 'activation-linker.ld')
    raw = work / 'supervisor.raw'
    subprocess.run([tools['rustc']['path'], '--edition=2024', '--target=x86_64-unknown-none',
                    '-Clinker=' + tools['lld']['path'], '-Copt-level=z', '-Clto=fat', '-Ccodegen-units=1', '-Cpanic=abort',
                    '-Crelocation-model=static', '-Clink-arg=-T' + str(linker),
                    '-Clink-arg=--oformat=binary', *(['--cfg', 'root_read'] if cold else []),
                    *(['--cfg', 'root_install'] if installation else []),
                    *(['--cfg', 'root_settings'] if settings else []),
                    SERVICE / 'root-supervisor.rs', '-o', raw], check=True, cwd=ROOT, timeout=30, env=env)
    supervisor = raw.read_bytes()
    if not 0 < len(supervisor) <= 8192:
        raise ValueError('root supervisor exceeds the activation budget')
    zig = tools['zig']['path']
    cache = ['--cache-dir', ROOT / '.zig-cache', '--global-cache-dir', ROOT / '.zig-cache/global']
    subprocess.run([zig, 'test', '--test-filter', 'root engine admission', '--dep', 'engine',
                    '-Mroot=kernel/native_root_fit.zig', f'-Mengine={engine}', *cache],
                   cwd=ROOT, timeout=90, check=True)
    envelope = work / 'root.bin'
    payload = engine.read_bytes()
    magic = b'AENRT002' if cold else b'AENRT001'
    if installation:
        magic = b'AENBI002' if cold else b'AENBI001'
    envelope.write_bytes(struct.pack('<8sII', magic, len(payload), len(supervisor))
                         + os.urandom(32) + payload + supervisor)
    options = ('memory memory-large image-large backing service-memory threads thread-pair '
               'thread-reuse thread-origin service-workers clock entropy rtc service-block '
               'service-cleanup-trace service-channel service-channel-wait service-activation '
               'service-zpl-budget storage-root').split()
    if installation:
        options.append('storage-install')
    if cold:
        options.append('storage-root-readonly')
    subprocess.run([zig, 'build', '-p', work, *cache, '-Dsmp=false', f'-Dnative-c-image={envelope}',
                    *[f'-Dnative-{key}=true' for key in options]], cwd=ROOT, timeout=180, check=True,
                   env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
    record = dict(role=role, pool_guid=pool, leaf_guid=leaf, iso_sha256=digest(work / 'aether.iso'),
                  engine_sha256=digest(engine), supervisor_bytes=len(supervisor),
                  supervisor_sha256=digest(raw), envelope_sha256=digest(envelope))
    if installation:
        record['installation'] = installation
    (work / 'root.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record))
