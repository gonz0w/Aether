# SPDX-License-Identifier: BSD-2-Clause
"""Provision the real desktop programs in a private OpenZFS test pool."""
import hashlib
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import zlib

from .build import LLVM, ROOT

CHUNK = 512 * 1024
LIMIT = 5 * 1024 * 1024
PATHS = {'manager': 'bin/fvwm3', 'module': 'libexec/fvwm3/1.1.6/FvwmMFL'}
VOLUME = ROOT / 'user/storage/openzfs-volume'


def programs(prefix):
    files = {}
    for role, path in PATHS.items():
        selected = prefix / path
        if (selected.is_symlink() or not selected.is_file() or
                not selected.resolve().is_relative_to(prefix.resolve()) or
                not 0 < selected.stat().st_size <= LIMIT):
            raise ValueError('invalid installed ' + role)
        raw = selected.read_bytes()
        if not raw.startswith(b'\x7fELF\x02\x01\x01') or len(raw) > LIMIT:
            raise ValueError('expected a bounded ELF64 ' + role)
        files[role] = raw
    if files['module'] == files['manager']:
        raise ValueError('distinct installed applications required')
    return files


def encode(work, files):
    """Only the seed engine receives compressed chunks. No host mounting."""
    header = [f'#define DESKTOP_CHUNK {CHUNK}',
              'struct desktop_chunk { const unsigned char *bytes; size_t size; };',
              'struct desktop_file { const unsigned char *name; size_t name_size, size;',
              '    const struct desktop_chunk *chunks; size_t count; };']
    assembly = ['.section .rodata.desktop,"a",@progbits']
    table = []
    for role, data in files.items():
        path = PATHS.get(role) or {'xserver': 'Xvfb', 'goclient': 'go-command-client'}[role]
        name = Path(path).name
        chunks = []
        for offset in range(0, len(data), CHUNK):
            symbol = f'desktop_{role}_{offset}'
            packed = zlib.compress(data[offset:offset + CHUNK], 9)
            part = work / symbol
            part.write_bytes(packed)
            escaped = str(part.resolve()).replace('\\', '\\\\').replace('"', '\\"')
            assembly += ['.global ' + symbol, symbol + ':', f'.incbin "{escaped}"']
            header.append(f'extern const unsigned char {symbol}[];')
            chunks.append(f'    {{{symbol}, {len(packed)}}},')
        header += [f'static const struct desktop_chunk {role}_chunks[] = {{', *chunks, '};']
        table.append('    {(const unsigned char *)"%s", %d, %d, %s_chunks, %d},'
                     % (name, len(name), len(data), role, len(chunks)))
    header += ['static const struct desktop_file desktop_files[] = {', *table, '};']
    (work / 'desktop_chunks.h').write_text('\n'.join(header) + '\n')
    (work / 'images.s').write_text('\n'.join(assembly) + '\n')


def provider(work):
    # Like the installer, keep a serialized source alive until TXG retirement.
    # Only this isolated seed build uses a larger bound and 128 KiB records.
    raw = (VOLUME / 'zpl-write.c').read_text()
    start = raw.index('    /* Own a stable copy before assignment')
    end = raw.index('    dmu_tx_t *tx =', start)
    mutation = (VOLUME / 'zpl-mutate.c').read_text()
    old = 'DMU_OT_PLAIN_FILE_CONTENTS, 0, DMU_OT_SA'
    if raw[:start].count('length > 4096') != 1 or mutation.count(old) != 1:
        raise ValueError('seed write provider changed')
    (work / 'zpl-write.c').write_text(
        raw[:start].replace('length > 4096', f'length > {CHUNK}') +
        '    const void *staged = buffer;\n' + raw[end:])
    (work / 'zpl-mutate.c').write_text(mutation.replace(old, old.replace(', 0,', ', 131072,')))
    shutil.copyfile(VOLUME / 'zpl-directories.c', work / 'zpl-directories.c')
    source = work / 'zpl-metadata.c'
    source.write_text((VOLUME / source.name).read_text() + '\n' +
                      Path(__file__).with_name('installed_seed.c').read_text())
    return source


def seed_engine(work, files, deps, run_build, env):
    from . import seed_engine as linker
    encode(work, files)
    obj = work / 'images.o'
    run_build([str(LLVM / 'clang'), '--target=x86_64-unknown-none', '-c',
               str(work / 'images.s'), '-o', str(obj)], work, 'pack', env)
    engine = work / 'filesystem.elf'
    linker.build(deps, provider(work), [obj], engine, run_build, env)
    return engine.read_bytes()


def validate_writer(engine, digest, files):
    if (not 0 < len(engine) <= 8 * 1024**2 or
            hashlib.sha256(engine).hexdigest() != digest):
        raise ValueError('wrong writer identity or size')
    for data in files.values():
        for offset in range(0, len(data), CHUNK):
            if zlib.compress(data[offset:offset + CHUNK], 9) not in engine:
                raise ValueError('writer lacks a selected executable chunk')


def build(directory, deps, prefix, writer_path, writer_digest, run_build, env, *,
          joint=False, package_pins=None, package_check=False):
    if package_check and (joint or not package_pins):
        raise ValueError('package check requires pins and excludes joint launch')
    if package_pins and not (joint or package_check):
        raise ValueError('packaged services require joint dispatch')
    state = {}
    if package_pins:
        if writer_path is not None or writer_digest is not None:
            raise ValueError('package selection requires matched seed and cold builds')
        from . import package_tree
        snapshot = runpy.run_path(str(package_tree.SNAPSHOT))
        tree, files = snapshot['capture'](prefix, *package_pins)
        state['package_state'] = dict(sha256=snapshot['identity'](tree), files=len(tree),
                                      origins=package_pins[0], receipt=package_pins[1])
    else:
        files = programs(prefix)
    from . import persistent as pool
    identities = {role: dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                  for role, raw in files.items()}
    engine = (deps / 'fs-launch-af07-2026-10-25-v3/filesystem.elf').read_bytes()
    if hashlib.sha256(engine).hexdigest() != pool.ENGINE:
        raise ValueError('cold AF07 engine changed')
    seed = directory / ('package-seed' if package_pins else 'seed')
    seed.mkdir()
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        work = Path(temp)
        if package_pins:
            writer = package_tree.link(work / 'writer', tree, deps, run_build, env,
                                       cold=False, package_seed=True)
            writer_digest = hashlib.sha256(writer).hexdigest()
            shutil.copyfile(work / 'writer/filesystem.json', seed / 'engine.json')
            engine = package_tree.link(work / 'reader', tree, deps, run_build, env, cold=True)
            shutil.copyfile(work / 'reader/filesystem.json', directory / 'reader.json')
        elif writer_path is None:
            writer = seed_engine(work, files, deps, run_build, env)
            writer_digest = hashlib.sha256(writer).hexdigest()
            shutil.copyfile(work / 'filesystem.json', seed / 'engine.json')
        else:
            if (writer_path.is_symlink() or not writer_path.is_file() or
                    writer_path.stat().st_size > 8 * 1024**2):
                raise ValueError('bounded regular writer file required')
            writer = writer_path.read_bytes()
        if not package_pins:
            validate_writer(writer, writer_digest, files)
        (work / 'program.h').write_text(
            '#define DESKTOP_INSTALLED 1\n' +
            ''.join(f'#define {role.upper()}_BYTES {len(raw)}\n'
                    for role, raw in files.items()))
        pool.supervisor(work, seed, run_build, env)
        boot = (work / 'seed.bin').read_bytes()
        if not 0 < len(boot) <= 49152:
            raise ValueError('writer supervisor exceeds budget')
        (seed / 'native-c.bin').write_bytes(pool.payload(writer, boot))
        if package_check:
            cold = directory / 'package-cold'
            cold.mkdir()
            with (work / 'program.h').open('a') as header:
                header.write('#define DESKTOP_PACKAGE_COLD 1\n')
            pool.supervisor(work, cold, run_build, env)
            check = (work / 'seed.bin').read_bytes()
            if not 0 < len(check) <= 49152 or check == boot:
                raise ValueError('invalid cold package supervisor')
            state['supervisors'] = {role: hashlib.sha256(raw).hexdigest()
                                    for role, raw in zip(pool.PACKAGE_CHECK, (boot, check))}
            (cold / 'native-c.bin').write_bytes(pool.payload(engine, check))
        else:
            flags = []
            for role, data in files.items():
                # Measure cold Owners against these same captured inputs.
                image = work / (role + '.elf')
                image.write_bytes(data)
                flags += ['--desktop-' + role, str(image)]
            for role in ('joint',) if joint else files:
                cold = directory / ('services' if package_pins else role)
                cold.mkdir()
                owner = work / (role + '.bin')
                run_build([sys.executable, '-B', str(ROOT / 'sys-init/scripts/measure-desktop-owner.py'),
                           *flags, '--desktop-entry', role, '--output', str(owner)], cold, 'owner', env)
                raw = owner.read_bytes()
                payload = pool.payload(engine, raw)
                if not 0 < len(raw) <= 65536 or any(
                        hashlib.sha256(data).digest() not in raw or data in payload
                        for data in files.values()):
                    raise ValueError('invalid cold image custody')
                if package_pins:
                    state['supervisors'] = {'package-seed': hashlib.sha256(boot).hexdigest(),
                                            'services': hashlib.sha256(raw).hexdigest()}
                (cold / 'native-c.bin').write_bytes(payload)
    fixture = deps / 'native-current' / pool.FIXTURE.relative_to(pool.CURRENT)
    initial = pool.prepare_native_fixture(directory, archive=fixture)
    return dict(engine=hashlib.sha256(engine).hexdigest(), installed=identities, writer=writer_digest, **state,
                pristine=initial['sha256'])
