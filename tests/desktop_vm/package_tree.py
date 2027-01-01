# SPDX-License-Identifier: BSD-2-Clause
"""Generate matched OpenZFS seed and cold tables from a sealed pkg-mgr capture."""
import hashlib
from pathlib import Path
import re
import runpy


from .build import ROOT, LLVM
from . import installed, seed_engine

# Keep output and the decoder workspace within the existing 512 KiB buffer.
CHUNK = 320 * 1024
SNAPSHOT = ROOT / 'pkg-mgr/tools/desktop-snapshot.py'
_snapshot = runpy.run_path(str(SNAPSHOT))
PACKAGE = _snapshot['pkg']
# Complete corrected stock reconstruction including canonical advisory state and notices.
STOCK_IDENTITY = 'c044d8d0b6dc0dab7fbad3b7fca84a2bfae4fb9b9a47ddc4a4669628684c9afe'
PROGRAMS = PACKAGE['PROGRAMS']


def encode(work, files, cold):
    _encode(work, files, cold, PACKAGE['program_paths'](files))


def encode_stock(work, files, cold):
    """Prepare a host table only for the pinned capture_stock result."""
    if _snapshot['identity'](files) != STOCK_IDENTITY:
        raise ValueError('wrong stock package tree')
    _encode(work, files, cold, _snapshot['STOCK_PATHS'])


def _encode(work, files, cold, programs):
    if any(path not in files for path in programs.values()):
        raise ValueError('incomplete package launch selection')
    dirs = {str(p) for name in files for p in Path(name).parents if p != Path('.')}
    receipt = 'var/db/pkg-mgr/desktop-evidence/result.json'
    paths = sorted(dirs) + sorted(files.keys() - {receipt}) + [receipt]
    if len(paths) > 512 or len(paths) != len(set(paths)) or receipt not in files:
        raise ValueError('invalid installed package tree')
    indices = {path: i for i, path in enumerate(paths, 1)}
    indices['.'] = 0
    header = [f'#define DESKTOP_CHUNK {CHUNK}', f'#define DESKTOP_BUFFER {installed.CHUNK}', f'#define DESKTOP_COUNT {len(paths)}',
              'struct desktop_chunk { const unsigned char *bytes; size_t size; };']
    if cold:
        header.append('#define DESKTOP_COLD 1')
    assembly = ['.section .rodata.desktop,"a",@progbits']
    rows = []
    symbols = {}
    if not cold:
        from compression import zstd
        if zstd.zstd_version != '1.5.7':
            raise ValueError('desktop writer requires the reviewed zstd 1.5.7')
    for i, name in enumerate(paths, 1):
        path = Path(name)
        if not re.fullmatch('[A-Za-z0-9._+-]{1,255}', path.name) or path.name in ('.', '..'):
            raise ValueError('unsafe package component')
        parent = indices[str(path.parent)]
        if parent >= i or (parent == 0 and name not in ('usr', 'var')):
            raise ValueError('invalid package parent')
        chunks = []
        pointer = 'NULL'
        if name in dirs:
            mode = 0o40700
            children = [p for p in paths if Path(p).parent == path]
            size = 2 + len(children)
            links = 2 + sum(p in dirs for p in children)
            digest = '0'
        else:
            mode, data = files[name]
            if mode not in (0o600, 0o644, 0o755):
                raise ValueError('invalid package mode')
            mode |= 0o100000
            size, links = len(data), 1
            digest = ','.join(map(str, hashlib.sha256(data).digest()))
            if not cold and size:
                for pos in range(0, size, CHUNK):
                    body = data[pos:pos + CHUNK]
                    if body not in symbols:
                        symbol = f'desktop_{i}_{pos}'
                        packed = zstd.compress(body, level=19)
                        part = work / symbol
                        part.write_bytes(packed)
                        escaped = str(part.resolve()).replace('\\', '\\\\').replace('"', '\\"')
                        assembly += ['.global ' + symbol, symbol + ':', f'.incbin "{escaped}"']
                        header.append(f'extern const unsigned char {symbol}[];')
                        symbols[body] = (symbol, len(packed))
                    symbol, length = symbols[body]
                    chunks.append(f'{{{symbol},{length}}}')
                pointer = f'chunks_{i}'
                header.append('static const struct desktop_chunk ' + pointer + '[] = {' +
                              ','.join(chunks) + '};')
        rows.append(f'{{"{path.name}",{parent},{mode},{size},{links},{{{digest}}},{pointer},{len(chunks)}}}')
    header += ['static const struct package_node desktop_tree[] = {', ',\n'.join(rows), '};',
               'static const unsigned launch_indices[] = {' +
               ','.join(str(indices[n]) for n in programs.values()) + '};']
    (work / 'desktop_tree.h').write_text('\n'.join(header) + '\n')
    if not cold:
        (work / 'images.s').write_text('\n'.join(assembly) + '\n')


def visible_create(text):
    """Specialize the private writer only. Keep the original empty-create ABI."""
    start = text.index('static int hash_create_mode(')
    end = text.index('int aether_zpl_create(', start)
    body = text[start:end]
    signature = body[:body.index('{')]
    changes = (
        ('hash_create_mode(', 'desktop_create_data('),
        ('uint64_t permissions)', 'uint64_t permissions, const void *data, size_t bytes)'),
        ('if (!out || !created)', 'if (!out || !created || bytes > DESKTOP_INITIAL_MAX || (bytes && !data))'),
        ('    dmu_tx_hold_sa_create(tx,', '''    if (bytes)
        dmu_tx_hold_write(tx, DMU_NEW_OBJECT, 0, bytes);
    dmu_tx_hold_sa_create(tx,'''),
        ('size = 0, links = 1', 'size = bytes, links = 1'),
        ('    error = mutation_finish(view, tx, error, out);', '''    if (!error && bytes) {
        dmu_write(view->os, created->object, 0, bytes, data, tx, DMU_READ_NO_PREFETCH);
        created->size = bytes;
        out->bytes_staged = bytes;
    }
    error = mutation_finish(view, tx, error, out);'''),
    )
    for old, new in changes:
        if body.count(old) != 1:
            raise ValueError('visible seed create contract changed: ' + old)
        body = body.replace(old, new)
    wrapper = signature + '''{
    return desktop_create_data(view, directory, directory_generation, name, length,
                               uid, gid, seconds, nanos, created, out, permissions, NULL, 0);
}

'''
    return text[:start] + '#define DESKTOP_INITIAL_MAX 131072U\n' + body + wrapper + text[end:]


def provider(work, cold, *, visible_writer=False):
    volume = installed.VOLUME
    source = installed.provider(work)
    if cold:
        # Cold import uses ordinary bounds and has no seed payload or writes.
        for name in ('zpl-write.c', 'zpl-mutate.c'):
            (work / name).write_bytes((volume / name).read_bytes())
    else:
        # Match the existing package import ACL when creating public files.
        mutation = work / 'zpl-mutate.c'
        text = mutation.read_text()
        # VERIFY0 embeds __FILE__ in the ELF. Name the generated translation
        # input consistently while retaining the original diagnostic line.
        start = text.index('        uint32_t common =', text.index('static int hash_create_mode('))
        end = text.index('        sa_bulk_attr_t attrs[16];', start)
        text = (text[:start] + '        zfs_ace_hdr_t acl[3];\n'
                '        VERIFY0(import_acl_prepare(mode, acl));\n' + text[end:])
        if visible_writer:
            text = '#line 1 "/build/aether/desktop-seed/zpl-mutate.c"\n' + visible_create(text)
        mutation.write_text(text)
    raw = (volume / 'zpl-read.c').read_text()
    if raw.count('int aether_zpl_lookup(') != 1:
        raise ValueError('OpenZFS lookup contract changed')
    (work / 'zpl-read.c').write_text(raw.replace('int aether_zpl_lookup(', 'static int desktop_lookup('))
    (work / 'zpl-import-acl.inc').write_bytes((volume / 'zpl-import-acl.inc').read_bytes())
    text = (volume / source.name).read_text()
    mutation = work / 'zpl-mutate.c'
    mutation.write_text(mutation.read_text().replace('#ifdef AETHER_FS_PACKAGE_IMPORT\n#include "zpl-import-acl.inc"\n#endif',
                                                     '#include "zpl-import-acl.inc"'))
    checks = (volume / 'zpl-import.inc').read_text().split('int aether_zpl_import_mode(')[0]
    source.write_text(text + '\n' + checks + '\n' +
                      Path(__file__).with_name('package_tree.c').read_text())
    return source


def link(work, files, deps, run_build, env, *, cold, package_seed=False):
    if cold and package_seed:
        raise ValueError('cold reader cannot select package seed diagnostics')
    work.mkdir()
    encode(work, files, cold)
    visible_writer = package_seed and 'terminal' in PACKAGE['program_paths'](files)
    return _link(work, deps, run_build, env, cold, package_seed, visible_writer)


def stock_seed_supervisor(work, files, run_build, env):
    """Cross-link the four stock lookup checks from the exact table inputs."""
    from . import persistent
    if _snapshot['identity'](files) != STOCK_IDENTITY:
        raise ValueError('wrong stock package tree')
    work.mkdir(mode=0o700)
    sizes = ''.join(f'#define {role.upper()}_BYTES {len(files[path][1])}\n'
                    for role, path in _snapshot['STOCK_PATHS'].items())
    (work / 'program.h').write_text('#define DESKTOP_INSTALLED 1\n#define DESKTOP_STOCK_SEED 1\n' + sizes)
    persistent.supervisor(work, work, run_build, env)
    code = (work / 'seed.bin').read_bytes()
    if not 0 < len(code) <= 49152:
        raise ValueError('stock seed supervisor exceeds budget')
    return code


def link_stock_pair(directory, root, deps, run_build, env):
    """Cross-link both engines from a single captured stage, without creating media."""
    files, programs = _snapshot['capture_stock'](root)
    directory.mkdir(mode=0o700)
    engines = []
    for cold in (False, True):
        work = directory / ('reader' if cold else 'writer')
        work.mkdir()
        encode_stock(work, files, cold)
        engine = _link(work, deps, run_build, env, cold, not cold, False)
        if cold and (engine == engines[0] or any(image in engine for image in programs.values())):
            raise ValueError('invalid stock cold engine')
        engines.append(engine)
    return tuple(engines)


def _link(work, deps, run_build, env, cold, package_seed, visible_writer):
    objects = []
    if not cold:
        objects.append(work / 'images.o')
        run_build([str(LLVM / 'clang'), '--target=x86_64-unknown-none', '-c',
                   str(work / 'images.s'), '-o', str(objects[0])], work, 'pack', env)
    output = work / 'filesystem.elf'
    source = provider(work, cold, visible_writer=visible_writer)
    seed_engine.build(deps, source, objects, output, run_build, env,
                      package_seed=package_seed, package_tree=True)
    engine = output.read_bytes()
    if not cold:
        for part in work.glob('desktop_*_[0-9]*'):
            if part.read_bytes() not in engine:
                raise ValueError('missing installed chunk ' + part.name)
    return engine
