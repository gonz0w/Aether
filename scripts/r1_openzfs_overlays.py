# SPDX-License-Identifier: BSD-2-Clause
"""Render the OpenZFS source adaptations selected by the R1 Zsh engine."""
import hashlib
import json
from pathlib import Path
import runpy
import sys

import fs_launch
import openzfs_elapsed as elapsed
import openzfs_failure as failure
import openzfs_fs_bulk as bulk
import openzfs_namespace as namespace
import openzfs_pool as pool
import openzfs_volume as volume

ROOT = Path(__file__).resolve().parents[1]
ELAPSED = ROOT / 'user/storage/openzfs-elapsed'
VOLUME = ROOT / 'user/storage/openzfs-volume'
OVERLAYS = VOLUME / 'r1-source-overlays'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def import_linear_abd(text):
    """Keep ordinary import I/O buffers through 128 KiB linear."""
    original = ('boolean_t\nabd_size_alloc_linear(size_t size)\n{\n'
                '\treturn (size < ABD_SCATTER_MIN_SIZE);\n}')
    require(text.count(original) == 1, 'import ABD size predicate context changed')
    selected = original.replace('size < ABD_SCATTER_MIN_SIZE', 'size <= 128U * 1024U')
    return text.replace(original, selected, 1)


def import_memory_arc(text):
    """Bind import-only observations to completed ARC initialization."""
    init = elapsed.function(text, 'arc_init')
    fini = elapsed.function(text, 'arc_fini')
    begin = ('#if defined(AETHER_FS_PACKAGE_IMPORT) && AETHER_PACKAGE_IMPORT_PHASE == 4\n'
             'static unsigned aether_import_arc_ready;\n#endif\n')
    ready = ('\n#if defined(AETHER_FS_PACKAGE_IMPORT) && AETHER_PACKAGE_IMPORT_PHASE == 4\n'
             '    __atomic_store_n(&aether_import_arc_ready, 1U, __ATOMIC_RELEASE);\n#endif\n')
    clear = ('\n#if defined(AETHER_FS_PACKAGE_IMPORT) && AETHER_PACKAGE_IMPORT_PHASE == 4\n'
             '    __atomic_store_n(&aether_import_arc_ready, 0U, __ATOMIC_RELEASE);\n#endif\n')
    text = text.replace(init, begin + init[:-1] + ready + '}', 1)
    opening = fini.index('{') + 1
    text = text.replace(fini, fini[:opening] + clear + fini[opening:], 1)
    return text + '\n#include "import-memory.inc"\n'


def install_provider(write, lifetime):
    """Specialize only the sealed engine. Preserve the pinned 4 KiB provider."""
    require(lifetime.count('expected > 4096') == 2, 'installer retirement checks changed')
    source = (VOLUME / 'zpl-write.c').read_text()
    start = source.index('    /* Own a stable copy before assignment')
    end = source.index('    dmu_tx_t *tx =', start)
    require(source.count('length > 4096') == 1, 'installer write bound changed')
    write('launch/zpl-write.c', source[:start].replace('length > 4096', 'length > 131072')
          + '    /* Serialized installer owns the decoded chunk until retirement. */\n'
          + '    const void *staged = buffer;\n' + source[end:])
    source = (VOLUME / 'zpl-mutate.c').read_text()
    allocation = 'DMU_OT_PLAIN_FILE_CONTENTS, 0, DMU_OT_SA'
    require(source.count(allocation) == 1, 'installer block geometry changed')
    write('launch/zpl-mutate.c', source.replace(allocation, 'DMU_OT_PLAIN_FILE_CONTENTS, 131072, DMU_OT_SA'))
    for name in ('zpl-directories.c', 'zpl-metadata.c', 'root-provider.c'):
        write('launch/' + name, (VOLUME / name).read_text())
    return lifetime.replace('expected > 4096', 'expected > 131072')


def render(upstream, sdk, work, *, linear_import_buffers=False, root_pool=False, install=False, installed=False):
    """Use pinned upstream and tracked adapters to render a fresh engine tree."""
    sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
    from bounded_tools import run_tool

    staging = work / 'initial-overlays'
    staging.mkdir()
    specs = json.loads((OVERLAYS / 'inputs.json').read_text())
    originals = {}
    environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
    for name, row in specs.items():
        source = upstream / row['source']
        raw = source.read_bytes()
        require(digest(raw) == row['sha256'], 'upstream source differs: ' + name)
        if 'patch' in row:
            destination = staging / name
            run_tool(['/usr/bin/patch', '-s', '-o', str(destination),
                      str(source), str(OVERLAYS / row['patch'])], environment,
                     staging / (name + '.log'), timeout=10, cwd=staging)
            raw = destination.read_bytes()
        require(digest(raw) == row['adapted_sha256'], 'adapted source differs: ' + name)
        originals[name] = raw.decode()

    generated = {}

    def write(name, content):
        require(name not in generated, 'duplicate generated engine source')
        data = content.encode() if isinstance(content, str) else content
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        generated[name] = digest(data)

    write('base/port/abd_os.c', import_linear_abd(originals['abd'])
          if linear_import_buffers else originals['abd'])
    write('base/port/backtrace-native.c', originals['backtrace'])
    write('base/port/native-diagnostics.h',
          '/* SPDX-License-Identifier: BSD-2-Clause */\n'
          '#define AETHER_NATIVE_PROFILE 1\n#undef HAVE_BACKTRACE\n'
          '#undef HAVE_LIBUNWIND\n#undef HAVE_LIBUNWIND_ELF\n')
    write('base/port/resources/resources.h', (ELAPSED / 'resources.h').read_bytes())
    write('base/port/resources/sys/zfs_context.h',
          '/* SPDX-License-Identifier: BSD-2-Clause */\n'
          '#include_next <sys/zfs_context.h>\n#include <resources.h>\n'
          '#undef boot_ncpus\n#define boot_ncpus (aether_zfs_assigned_cpus())\n')
    text = failure.instrument(originals['time'], 'time')[0]
    require(text.count('#include_next <sys/time.h>') == 1, 'time include context')
    write('base/port/allocation/sys/time.h',
          text.replace('#include_next <sys/time.h>', '#include "sdk-time.h"'))
    write('base/port/allocation/sys/sdk-time.h', (sdk / 'include/sys/time.h').read_bytes())
    write('base/port/allocation/umem.h', elapsed.patch_alloc_header(originals['umem'])[0])

    text = originals['kernel']
    for patch in (elapsed.patch_kernel, elapsed.patch_entropy, elapsed.patch_alloc_kernel,
                  elapsed.patch_resources, elapsed.patch_startup):
        text = patch(text)[0]
    text = volume.patch_kernel(text, physical=False, open_trace=False, write=False)[0]
    write('base/port/kernel.c', failure.instrument(text, 'kernel')[0])
    write('base/port/thread_pool.c',
          failure.instrument(elapsed.patch_tpool(originals['thread-pool'])[0], 'tpool')[0])
    write('base/port/allocation/assert-native.c', failure.instrument(originals['assert'], 'assertion')[0])
    taskq = originals['taskq']
    cpu = 'sysconf(_SC_NPROCESSORS_ONLN)'
    require(taskq.count(cpu) == 1, 'taskq assigned CPU context')
    write('base/port/resources/taskq.c', taskq.replace(cpu, 'aether_zfs_assigned_cpus()'))
    arc = (upstream / 'lib/libzpool/arc_os.c').read_text()
    write('base/port/resources/arc_os.c', failure.instrument(elapsed.patch_arc_adapter(arc)[0], 'arc')[0])
    write('base/port/resources/arc.c',
          import_memory_arc(elapsed.patch_arc_initializer((upstream / 'module/zfs/arc.c').read_text())[0]))
    write('base/port/resources/import-memory.inc', (VOLUME / 'import-memory.inc').read_bytes())
    write('base/port/resources/resources.c', failure.instrument((ELAPSED / 'resources.c').read_text(), 'resources')[0])
    write('base/port/startup-provider.c', failure.instrument((ELAPSED / 'startup.c').read_text(), 'startup')[0])
    write('base/port/vdev_file.c', volume.patch_vdev(pool.patch_pool_vdev(originals['vdev']), write=False))
    write('base/port/pool-vdev-hooks.inc', bulk.bulk_lifetime_hooks((VOLUME / 'pool-vdev-hooks.inc').read_text()))
    lifetime = bulk.bulk_lifetime_record((VOLUME / 'pool-lifetime.inc').read_text())
    if install:
        require(root_pool and linear_import_buffers, 'installer needs exclusive root and linear buffers')
        lifetime = install_provider(write, lifetime)
    write('base/port/pool-bulk-lifetime.inc', lifetime)
    spa = volume.patch_pool_workers((upstream / 'module/zfs/spa.c').read_text())[0]
    write('base/port/spa-active.c', spa + '\n#define AETHER_POOL_DIAGNOSTICS 1\n'
          '#define AETHER_POOL_NAMESPACE 1\n#define AETHER_POOL_ZPL_WRITE 1\n'
          '#include "spa-pool.inc"\n#include "spa-import.inc"\n')
    for name, path, patch in (
        ('txg', 'txg.c', pool.patch_pool_txg),
        ('labels', 'vdev_label.c', pool.patch_pool_labels),
        ('graph', 'zio.c', pool.patch_pool_graph),
    ):
        write('base/port/pool-' + name + '.c', patch((upstream / 'module/zfs' / path).read_text()))
    labels = pool.pool_label_bodies((upstream / 'lib/libzutil/zutil_import.c').read_text())
    if root_pool:
        # Root intake checks every label. Keep only the upstream offset helper.
        labels, found, _ = labels.partition('static int\nzpool_read_label_slow(')
        require(found, 'missing original label reader')
    write('base/port/pool-label-original.inc', labels)
    write('base/port/zpl-quota-original.c',
          namespace.accounting_source((upstream / 'module/zfs/zfs_quota.c').read_text()))
    frontend = ROOT / 'userland/experiments/filesystem-service/home_native_source.py'
    home = runpy.run_path(str(frontend))
    if installed:
        require(root_pool and linear_import_buffers and not install, 'invalid installed provider')
        text, _ = home['render'](ROOT / 'user/storage/service-runtime/filesystem-engine.c')
        anchor = '    out->phases |= AETHER_FS_BLOCK;'
        text = home['replace_once'](text, anchor, """    struct aether_volume volume;
    if (aether_volume_bind(grant, &volume) || volume.sectors != 520192 || volume.rights != 7) {
        error = EACCES;
        goto failed;
    }
    /* As in root-engine.inc, select one ARC sublist before kernel_init. */
    extern unsigned int zfs_multilist_num_sublists;
    zfs_multilist_num_sublists = 1;
""" + anchor)
        write('launch/home-c/home-filesystem-engine.c', text)
        return generated
    if root_pool:
        # Reuse the hash-pinned startup, grant and shutdown helpers.
        path = 'user/storage/service-runtime/filesystem-engine.c'
        source = (ROOT / path).read_bytes()
        require(digest(source) == home['ORIGINALS'][path], 'root engine lifecycle changed')
        helpers, entry, _ = source.decode().partition('int aether_fs_engine_run(')
        require(entry, 'missing engine entry')
        write('launch/root-engine.c', helpers + '#include "root-engine.inc"\n')
        return generated
    render_home = home['render']
    for source in (ROOT / 'user/storage/service-runtime/filesystem-engine.c', VOLUME / 'filesystem-import.c'):
        text, _ = render_home(source)
        write('launch/home-c/home-' + source.name, text)
    write('launch/namespace-home-label.inc', fs_launch.labels((VOLUME / 'namespace-label.inc').read_text()))
    label = (VOLUME / 'pool-label.c').read_text()
    require(label.count('#include "namespace-label.inc"') == 1, 'home label context')
    write('launch/pool-home-label.c', label.replace('#include "namespace-label.inc"',
                                                 '#include "namespace-home-label.inc"'))
    return generated
