#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build one R1 OpenZFS engine role from fresh source build outputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
import types

from fs_home_launch import check_frames
import installed_partition
from r1_openzfs_overlays import render
from desktop_selection import network_slate, offline_slate

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'scripts'
FILESYSTEM = ROOT / 'userland/experiments/filesystem-service'
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool

ZFS = 'zfs-71a9f9578616a90c3c14bb59629fb4d31bfd68d1'
SDK_SHA = '2459a32ba53cfc1dd62160d4bb8ea8e1afbac3615f2784c7351ad04f91183719'
RUNTIME_SHA = '661a590b5779605008947559e76c9ff22229b62324aac9f4c937aca30e5fa440'
SUPPORT_SHA = '33213650e4491c2eb89187f97289d56225d3c3828b049886b1047e325395b098'
IMPORT_ROLES = ('import-seed-first', 'import-seed-tools', 'import-seed-inputs',
                'import', 'import-list', 'import-files', 'import-verify', 'import-run')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def need(condition, message):
    if not condition:
        raise ValueError(message)


def recovery_selection(role, selected):
    need(type(selected) is bool and (not selected or role == 'development-rescue-move'),
         'power recovery requires the closed rescue-move role')
    return selected


def recovery_labels(text):
    """Admit only the retained #527 ACTIVE label transaction group."""
    for old, new in (('state != POOL_STATE_EXPORTED ||', 'state != POOL_STATE_ACTIVE ||'),
                     ('txg < 782 ||', 'txg != 810 ||')):
        need(text.count(old) == 1, 'power recovery label context changed')
        text = text.replace(old, new)
    return text


def installed_index(base_install, source, pin, settings, record_pin, work):
    """Reconstruct v2 using pkg-mgr, retaining only sizes and trusted digests."""
    identity, items = base_install.installation(source, pin, settings=settings)
    need(len(items) == 6 and identity['record_sha256'] == record_pin,
         'installed base differs from the reviewed v2 record')
    rows = []
    for raw in items:
        checksum = ','.join(map(str, hashlib.sha256(raw).digest()))
        rows.append(f'    {{{len(raw)}, 0, {{{checksum}}}}},')
    table = 'static const struct base_file base_files[] = {\n' + '\n'.join(rows) + '\n};\n'
    (work / 'base-index.inc').write_text(table, encoding='ascii')
    return identity


VISIBLE_BACKEND = 'db7279e5db84b1c917bc3a65c3c722c304f140c63c4b871d749e786526377aa5'
VISIBLE_ADMISSION = """    if ((long)op < 0 || r8 != 16384)
        return ENOTSUP;
    capacity = 82;"""


def visible_runtime(work, runtime, sdk, tools, run):
    """Specialize only the verified AF09 backend for its fixed 64 MiB grant."""
    original = runtime / 'libaether_runtime.a'
    source = runtime / 'overlays/backend.c'
    old = """    if ((long)op < 0 || (r8 != 8192 && r8 != 128))
        return ENOTSUP;
    capacity = r8 == 8192 ? 82 : 2;"""
    raw = source.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == VISIBLE_BACKEND and raw.count(old.encode()) == 1,
         'AF09 runtime source or memory admission changed')
    local = work / 'visible-runtime'
    local.mkdir()
    backend = local / 'backend.c'
    obj = local / 'backend.o'
    archive = local / original.name
    ar = tools['ar']['path']
    cc = [tools['clang']['path'], '--no-default-config', '--target=x86_64-linux-musl',
          '--sysroot=' + str(local / 'empty-root'), '-std=c17', '-D_GNU_SOURCE', '-O2',
          '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-fno-builtin',
          '-fstack-protector-strong', '-nostdinc', '-DAETHER_LONG_WAITS',
          '-Dhidden=__attribute__((__visibility__("hidden")))']
    for part in ('src/include', 'src/internal', 'arch/x86_64', 'arch/generic'):
        cc.extend(['-isystem', str(runtime / 'musl' / part)])
    cc.extend(['-isystem', str(sdk / 'include'), '-I', str(FILESYSTEM.parent / 'native-service-runtime'),
               '-c', str(backend), '-o', str(obj)])
    archive.write_bytes(original.read_bytes())
    need(sha(archive) == RUNTIME_SHA, 'visible runtime copy differs')
    backend.write_bytes(raw)
    run('visible-original', cc)
    need(obj.read_bytes() == run('visible-member', [ar, 'p', str(archive), obj.name]),
         'AF09 backend rebuild differs from pinned archive')
    backend.write_bytes(raw.replace(old.encode(), VISIBLE_ADMISSION.encode()))
    run('visible-backend', cc)
    run('visible-archive', [ar, 'rcs', str(archive), str(obj)])
    need(obj.read_bytes() == run('visible-selected', [ar, 'p', str(archive), obj.name]),
         'AF09 runtime member replacement failed')
    return local, dict(original=RUNTIME_SHA, source=VISIBLE_BACKEND, backend=sha(backend),
                       object=sha(obj), archive=sha(archive), engine_pages=16384, workers=82)


def visible_inputs(root, package_pins, *, desktop_network=False):
    """Use the authenticated pkg-mgr snapshot and retain only executable pins."""
    network_slate(package_pins, desktop_network)
    offline_slate(package_pins, desktop_network)
    snapshot = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-snapshot.py'))
    files, images = snapshot['capture'](root.absolute(), *package_pins)
    need(list(images) == ['manager', 'module', 'xserver', 'goclient', 'display', 'terminal'],
         'expected the six installed visible roles')
    if desktop_network:
        extra = {}
        for name in ('netdrv', 'netstack', 'netcheck'):
            path = 'usr/libexec/aether/' + name
            need(path in files and files[path][0] == 0o755,
                 'network role missing from authenticated executable package payload')
            image = files[path][1]
            need(image.startswith(b'\x7fELF\x02\x01\x01') and image[18:20] == b'\x3e\0'
                 and image not in images.values() and image not in extra.values(),
                 'invalid network role executable')
            extra[name] = image
        images = dict(images, **extra)
    roles = bytearray((b'AEDSK005' if desktop_network else b'AEDSK003') + bytes(8))
    for name, data in images.items():
        need(0 < len(data) <= 5 * 1024 * 1024, 'visible program exceeds image limit')
        roles.extend(name.encode('ascii').ljust(8, b'\0') + len(data).to_bytes(8, 'little')
                     + hashlib.sha256(data).digest() + bytes(8))
    return bytes(roles), snapshot['identity'](files)


def build(args):
    recovery = recovery_selection(args.role, getattr(args, 'rescue_power_recovery', False))
    work, support, sdk, runtime, lock = (getattr(args, name).resolve() for name in
                                         ('work', 'support', 'sdk', 'runtime', 'toolchain'))
    visible = getattr(args, 'visible_root', None)
    package_pins = getattr(args, 'package_pins', None)
    desktop_network = getattr(args, 'desktop_network', False)
    personal_offline = offline_slate(package_pins, desktop_network)
    desktop_personal = network_slate(package_pins, desktop_network) or personal_offline
    need(not personal_offline or (args.role == 'development-cc' and
         getattr(args, 'interactive', False) and visible is not None),
         'interactive R1 Slate requires visible interactive compiler development')
    need(type(desktop_network) is bool and (not desktop_network or (
        args.role == 'development-cc' and getattr(args, 'interactive', False)
        and visible is not None and package_pins is not None)),
        'desktop network requires visible interactive compiler development')
    need((visible is None) == (package_pins is None) and
         (visible is None or args.role == 'development' or
          args.role == 'development-cc' and getattr(args, 'interactive', False)),
         'visible selection requires base or interactive compiler development, a staged root and both pins')
    if visible is not None:
        role_bytes, tree_sha = visible_inputs(visible, package_pins, desktop_network=desktop_network)
    need(not getattr(args, 'interactive', False) or visible is not None, 'interactive requires visible development inputs')
    root_role = args.role in ('root-create', 'root-read')
    installed = args.role == 'installed'
    backing = getattr(args, 'installed_backing', None)
    gpt_ids = getattr(args, 'installed_gpt', None)
    fixture = getattr(args, 'fixture', None)
    binding = installed_partition.fixture_binding(fixture)
    if fixture is not None:
        need(installed and backing is not None and gpt_ids is not None,
             'fixture requires a bound installed test kernel')
    if backing is not None or gpt_ids is not None:
        need(installed and backing is not None and 0 < backing < 2**64
             and re.fullmatch('[0-9a-f]{96}', gpt_ids or ''),
             'installed kernel requires one backing identity and three GPT IDs in disk byte order')
        import storage_gpt
        gpt_ids = bytes.fromhex(gpt_ids)
        storage_gpt.validate_guids(gpt_ids)
    record_pin = getattr(args, 'install_record_sha256', None)
    install_source = getattr(args, 'install_base', None)
    pin = getattr(args, 'install_lock_sha256', None)
    install = install_source is not None
    need(install == (pin is not None) and (not install or root_role or installed),
         'base installation requires a root role, development build and reviewed lock pin')
    settings_path = getattr(args, 'first_boot_settings', None)
    if installed:
        need(install and settings_path is not None and re.fullmatch('[0-9a-f]{64}', record_pin or ''),
             'installed service requires the pinned base, settings and v2 record pin')
    else:
        need(record_pin is None, 'only the installed service accepts a v2 record pin')
    settings = None
    if settings_path is not None:
        need(install, 'first-boot settings require a pinned base installation')
        import first_boot
        settings = first_boot.read(settings_path)
    pool, leaf = getattr(args, 'pool_guid', 0), getattr(args, 'leaf_guid', 0)
    if args.role == 'root-read' or installed:
        need(0 < pool < 2**64 and 0 < leaf < 2**64 and pool != leaf, 'expected exported pool and leaf GUIDs')
    else:
        need(pool == leaf == 0, 'only root import accepts GUIDs')
    development_cc = args.role == 'development-cc'
    development_make = args.role in ('development-make', 'development-disk', 'development-cc')
    rescue_move = args.role == 'development-rescue-move'
    rescue_select = rescue_move or args.role == 'development-rescue-select'
    rescue_backup = rescue_select or args.role == 'development-rescue-backup'
    rescue_dirs = rescue_backup or args.role == 'development-rescue-dirs'
    development = rescue_dirs or args.role == 'development' or development_make or installed
    package_role = {'package-seed': 'seed', 'package-cold': 'cold'}.get(args.role)
    hash_role = {'hash-seed': 'seed', 'hash-cold': 'cold', 'mawk-seed': 'seed', 'mawk-cold': 'cold'}.get(args.role)
    query_role = {'query-seed-first': 'seed1', 'query-seed-second': 'seed2',
                  'query-list': 'cold', 'query-files': 'cold'}.get(args.role)
    import_role = args.role if args.role in IMPORT_ROLES else None
    import_folder = getattr(args, 'import_inputs', None)
    import_pins = (getattr(args, 'import_descriptor_sha256', None),
                   getattr(args, 'import_target_sha256', None))
    need((import_role is not None) == (import_folder is not None),
         'import roles require --import-inputs DIR')
    need((import_role is not None and all(import_pins)) or
         (import_role is None and import_pins == (None, None)),
         'import roles require both independent descriptor and target SHA-256 pins')
    removal = None
    request = getattr(args, 'removal_request', None)
    seal = getattr(args, 'removal_request_sha256', None)
    if request is not None or seal is not None:
        import removal_request
        need(request is not None and import_role == 'import' and
             import_pins == (removal_request.DESCRIPTOR, removal_request.TARGET),
             'removal requires the pinned scripted import role')
        removal = removal_request.read(request, seal)
    import_files = None
    if import_role is not None:
        payload = runpy.run_path(str(ROOT / 'sys-init/scripts/package_import_payload.py'))
        members = payload['read_inputs'](import_folder)
        payload['pack'](import_role, members, pins=import_pins)
        import_files = tuple(import_folder / name for name in payload['NAMES'])
        if removal is not None:
            need(sha(import_files[12]) == removal_request.RECORD and
                 sha(import_files[16]) == '186e9a58ec814d85a70b6decbf2086f6dcab93bba80c75e6dc0390710e318d93'
                 and sha(import_files[17]) == '904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c',
                 'wrong removal package')
    query_folder = getattr(args, 'query_inputs', None)
    need((query_role is not None) == (query_folder is not None),
         'query roles require --query-inputs DIR')
    query_files = None
    if query_role is not None:
        payload = runpy.run_path(str(ROOT / 'sys-init/scripts/package_query_payload.py'))
        members = payload['read_inputs'](query_folder)
        payload['pack'](args.role, members)
        query_files = tuple(query_folder / name for name in payload['NAMES'])
    mawk = args.role in ('mawk-seed', 'mawk-cold')
    mawk_folder = getattr(args, 'mawk_inputs', None)
    need(mawk == (mawk_folder is not None), 'mawk roles require --mawk-inputs DIR')
    mawk_files = None
    if mawk:
        names = ('check.sh', 'mawk.elf', 'state-schema.awk', 'state-views.awk', 'package.tsv', 'database')
        mawk_folder = mawk_folder.resolve()
        need(mawk_folder.is_dir() and {p.name for p in mawk_folder.iterdir()} == set(names),
             'mawk input directory must contain only its six selected files')
        mawk_files = tuple(mawk_folder / name for name in names)
    hash_tools = (getattr(args,'hash_dirname',None),getattr(args,'hash_sha256sum',None))
    need(((hash_role is None or mawk) and hash_tools == (None,None)) or
         (hash_role is not None and not mawk and all(p is not None for p in hash_tools)),
         'hash engine roles require --hash-dirname and --hash-sha256sum')
    need((args.package_elf is None) == (package_role is None),
         'package engine roles require --package-elf')
    libc_pin, support_pin = SDK_SHA, SUPPORT_SHA
    if getattr(args, 'candidate_musl', False):
        need(development_cc, 'candidate libc requires development-cc')
        candidate = json.loads((ROOT / 'userland/experiments/native-c/candidate-sdk.json').read_bytes())
        libc_pin = candidate['libc_archive_sha256']
        support_pin = '27aa532a94f3c9381d78c844459e58dad95bb8c3e28dab42d32424fb818acbbd'
    need(sha(sdk / 'lib/libc.a') == libc_pin, 'SDK libc differs')
    need(sha(runtime / 'libaether_runtime.a') == RUNTIME_SHA, 'source runtime differs')
    support_receipt = support / 'support.json'
    need(sha(support_receipt) == support_pin, 'source support receipt differs')
    support_pins = json.loads(support_receipt.read_text())
    for name, item in support_pins['objects'].items():
        need(sha(support / name) == item['sha256'], 'support object differs: ' + name)
    for name, expected in support_pins['config_sha256'].items():
        need(sha(support / 'include' / name) == expected, 'support header differs: ' + name)
    for name, expected in support_pins['sdk_link_inputs'].items():
        need(sha(sdk / 'lib' / name) == expected, 'SDK link input differs: ' + name)
    pins = json.loads(lock.read_text())
    tools = pins['tools']
    required_tools = ('clang', 'lld', 'rustc', 'clippy-driver', 'nm', 'readelf')
    if installed:
        required_tools += ('zig', 'objdump', 'objcopy')
    if visible is not None:
        required_tools += ('zig', 'objcopy', 'ar')
    for name in required_tools:
        need(sha(Path(tools[name]['path'])) == tools[name]['sha256'], 'tool differs: ' + name)
    work.mkdir(mode=0o700)
    headers = work / 'runtime-headers'
    headers.mkdir()
    for relative in ('native-service-runtime/runtime.h', 'native-utc/utc.h'):
        source = ROOT / 'userland/experiments' / relative
        (headers / source.name).write_bytes(source.read_bytes())
    logs = work / 'logs'
    logs.mkdir()
    (work / 'tmp').mkdir()
    environment = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(work / 'tmp')}
    started = time.monotonic()

    def run(label, argv):
        remaining = 300 - (time.monotonic() - started)
        need(remaining > 0, 'engine build deadline')
        return run_tool(argv, environment, logs / (label + '.log'),
                        timeout=min(120, remaining), cwd=work)

    visible_manifest = None
    if visible is not None:
        selected_runtime, runtime_record = visible_runtime(work, runtime, sdk, tools, run)
        visible_manifest = work / 'visible-roles.bin'
        visible_manifest.write_bytes(role_bytes)
        digest_source = ROOT / 'sys-init/prototypes/native-filesystem-session/query_digest.zig'
        digest_pin = sha(digest_source)
        debug_object = work / 'visible-digest.debug.o'
        digest_object = work / 'visible-digest.o'
        run('visible-digest', [tools['zig']['path'], 'build-obj', str(digest_source),
            '-target', 'x86_64-freestanding-none', '-mcpu=baseline-sse-sse2',
            '-O', 'ReleaseSmall', '-fno-strip', '-fno-stack-check', '-fno-stack-protector',
            '--cache-dir', str(work / 'zig-cache'), '--global-cache-dir', str(work / 'global-cache'),
            '-femit-bin=' + str(debug_object)])
        # Zig's DWARF line table includes the private global cache path and key.
        # Preserve the symbol table, code, relocations and unwind information.
        run('visible-strip-debug', [tools['objcopy']['path'], '--strip-debug',
                                    str(debug_object), str(digest_object)])
        digest_sha = sha(digest_object)
    resource = run('clang-resource', [tools['clang']['path'], '-print-resource-dir']).decode().strip()
    roots = dict(root=ROOT, work=work, support=support, zfs=support / ZFS, sdk=sdk,
                 runtime=runtime, clang_resource=Path(resource))

    def expand(argument):
        return re.sub(r'@([a-z_]+)', lambda match: str(roots[match[1]]), argument)

    installation = None
    if install:
        sys.path.insert(0, str(ROOT / 'pkg-mgr'))
        import base_install
        try:
            if installed:
                installation = installed_index(base_install, install_source, pin, settings, record_pin, work)
            else:
                installation = base_install.seal(install_source, pin, work, settings=settings)
        except base_install.offline_base.Blocked as error:
            raise ValueError(str(error)) from error
    generated = render(roots['zfs'], sdk, work,
                       linear_import_buffers=install or import_role == 'import',
                       root_pool=root_role or installed, install=install and not installed, installed=installed)
    if recovery:
        label_path = work / 'launch/namespace-home-label.inc'
        label_path.write_text(recovery_labels(label_path.read_text()))
        generated['launch/namespace-home-label.inc'] = sha(label_path)
    recipe = json.loads((HERE / 'r1-openzfs-compile.json').read_text())
    actions = recipe['actions']
    if visible is not None:
        links = [row[1] for row in actions if row[0] == 'ld.lld' and
                 row[1][-2:] == ['-o', '@work/filesystem.elf']]
        need(len(links) == 1, 'expected one final filesystem link')
        member = '@runtime/libaether_runtime.a'
        need(links[0].count(member) == 1, 'expected one pinned AF09 runtime archive')
        links[0][links[0].index(member)] = str(selected_runtime / 'libaether_runtime.a')
        links[0].insert(-2, str(digest_object))
    if root_role or installed:
        import root_image
        root_image.select(recipe, pool, leaf, install=install, settings=settings is not None, installed=installed)
    if args.role == 'note':
        for index, action in recipe['note_overrides'].items():
            actions[int(index)] = action
    missing = [expand(row[1]) for row in actions
               if isinstance(row[0], int) and not Path(expand(row[1])).is_file()]
    need(not missing, 'missing selected sources: ' + ', '.join(missing))

    if not root_role:
        helper = ROOT / 'userland/experiments/command-runner/process.py'
        proc = types.ModuleType('owned')
        exec(compile(helper.read_bytes(), str(helper), 'exec'), proc.__dict__)
        frontend = runpy.run_path(str(FILESYSTEM / 'home_engine_build.py'))['build']
        frontend_record = {}
        frontend(work, proc, dict(tools), started + 300, frontend_record,
                 terminfo_nine=args.role == 'seed', cold_note=args.role == 'note',
                 source_toolchain=(lock, pins), package=package_role, package_elf=args.package_elf,
                 hash_leaf=hash_role, hash_tools=hash_tools if hash_role and not mawk else None, mawk_inputs=mawk_files,
                 query_role=query_role, query_inputs=query_files,
                 import_role=import_role, import_inputs=import_files, removal=removal,
                 import_pins=import_pins if import_role is not None else None,
                 development=development, development_make=development_make, installed=installed,
                 visible_manifest=visible_manifest, interactive=getattr(args, 'interactive', False),
                 desktop_network=desktop_network, desktop_personal=desktop_personal,
                 development_disk=args.role == 'development-disk', development_cc=development_cc,
                 rescue_dirs=rescue_dirs, rescue_backup=rescue_backup, rescue_select=rescue_select, rescue_move=rescue_move)

    normal = [f'-ffile-prefix-map={roots[key]}={value}' for key, value in
              (('work', '/build/aether/openzfs'), ('support', '/build/aether/support'),
               ('sdk', '/build/aether/sdk'), ('runtime', '/build/aether/runtime'),
               ('root', '/src/aether'))]
    for index, row in enumerate(actions):
        if isinstance(row[0], int):
            group, source, target = row
            destination = Path(expand(target))
            destination.parent.mkdir(parents=True, exist_ok=True)
            package_flags = ['-DAETHER_FS_PACKAGE_REMOVAL=1'] if removal is not None else []
            if recovery and source == '@work/launch/pool-home-label.c':
                package_flags.append('-DAETHER_POOL_ACTIVE_LABELS=1')
            if fixture and index == 1:
                need(source == '@root/user/storage/openzfs-volume/root-pool.c', 'wrong fixture source')
                if fixture == 'unavailable':
                    package_flags.append('-DAETHER_ROOT_IMPORT_FIXTURE=1')
                else:
                    package_flags.append('-DAETHER_SETTINGS_FIXTURE=' + ('1' if fixture == 'missing' else '2'))
            if fixture == 'unavailable' and index == 105:
                need(source == '@work/base/port/vdev_file.c', 'wrong root file vdev source')
                package_flags.append('-Dzfs_file_open=aether_root_unavailable')
            if package_role is not None and index in (0, 1):
                package_flags.append('-DAETHER_FS_PACKAGE_BYTECOUNT=1')
                if package_role == 'cold':
                    package_flags.append('-DAETHER_FS_PACKAGE_BYTECOUNT_COLD=1')
            if development:
                package_flags.extend(('-DAETHER_FS_DEVELOPMENT=1', '-DAETHER_FS_PACKAGE_HASH=1', '-DAETHER_FS_PACKAGE_QUERY=1', '-DAETHER_FS_PACKAGE_IMPORT=1', '-DAETHER_PACKAGE_IMPORT_PHASE=4', '-DAETHER_PACKAGE_HASH_SEED_MUTATIONS=' + str(192 if development_cc else 96 if development_make else 80)))
            if rescue_dirs:
                package_flags.append('-DAETHER_RESCUE_DIRS=1')
            if development_make:
                package_flags.append('-DAETHER_FS_DEVELOPMENT_MAKE=1')
            if development_cc:
                package_flags.append('-DAETHER_FS_DEVELOPMENT_CC=1')
            if hash_role is not None or query_role is not None or import_role is not None:
                hash_record = frontend_record['home_engine_rust']['package_import' if import_role else 'package_query' if query_role else 'package_mawk' if mawk else 'package_hash']
                package_flags.extend(('-DAETHER_FS_PACKAGE_HASH=1',
                    '-DAETHER_PACKAGE_HASH_SEED_MUTATIONS=' + str(hash_record['seed_mutations'])))
                if query_role is not None:
                    package_flags.append('-DAETHER_FS_PACKAGE_QUERY=1')
                    if query_role == 'seed2':
                        package_flags.append('-DAETHER_FS_PACKAGE_QUERY_SECOND=1')
                if import_role is not None:
                    package_flags.extend(('-DAETHER_FS_PACKAGE_QUERY=1', '-DAETHER_FS_PACKAGE_IMPORT=1',
                        '-DAETHER_PACKAGE_IMPORT_PHASE=' + str(hash_record['phase'])))
                    if hash_record['phase'] in (5, 6, 7):
                        package_flags.append('-DAETHER_FS_PACKAGE_HASH_COLD=1')
                if mawk:
                    package_flags.append('-DAETHER_FS_PACKAGE_MAWK=1')
                if hash_role == 'cold' or query_role == 'cold':
                    package_flags.append('-DAETHER_FS_PACKAGE_HASH_COLD=1')
            argv = [tools['clang']['path'], *normal, *package_flags, *map(expand, recipe['flags'][group]),
                    '-c', expand(source), '-o', str(destination)]
        else:
            name, flags = row
            tool = 'lld' if name == 'ld.lld' else name
            argv = [tools[tool]['path'], *map(expand, flags)]
            if tool == 'rustc':
                argv[1:1] = [f'--remap-path-prefix={work}=/build/aether/openzfs',
                             f'--remap-path-prefix={ROOT}=/src/aether']
        try:
            run(f'engine-{index:03d}', argv)
        except subprocess.SubprocessError as error:
            raise ValueError(f'engine action {index} failed. See {logs / f"engine-{index:03d}.log"}') from error
    frames = {path.name: path.read_text() for path in (work / 'launch').glob('*.su')}
    check_frames(frames, root_initializer=args.role == 'root-create')
    elf = work / 'filesystem.elf'
    need(0 < elf.stat().st_size <= 8 * 1024 * 1024, 'engine image exceeds role limit')
    result = dict(role=args.role, engine_sha256=sha(elf), bytes=elf.stat().st_size,
                  actions=len(actions), generated=generated,
                  frame_units=sorted(frames))
    if recovery:
        result['recovery'] = dict(profile='rescue-power-recovery-v1', state='ACTIVE', txg=810,
                                  import_flags=0, rewind='never')
    if import_role is not None:
        need(payload['read_inputs'](import_folder) == members, 'import inputs changed during link')
    if removal is not None:
        need(removal_request.read(request, seal) == removal, 'removal request changed')
        result.update(role='removal', mode='native-package-removal-v1', removal_request_sha256=seal,
                      recovery_controls=removal[-2:] == bytes((1, 2)))
    if package_role is not None:
        result['package'] = frontend_record['home_engine_rust']['package']
    if hash_role is not None or query_role is not None or import_role is not None:
        key = 'package_import' if import_role else 'package_query' if query_role else 'package_mawk' if mawk else 'package_hash'
        result[key] = frontend_record['home_engine_rust'][key]
    if visible is not None:
        need(sha(selected_runtime / 'libaether_runtime.a') == runtime_record['archive']
             and sha(runtime / 'libaether_runtime.a') == RUNTIME_SHA
             and sha(digest_source) == digest_pin and sha(digest_object) == digest_sha
             and visible_manifest.read_bytes() == role_bytes, 'visible inputs changed during build')
        result['visible'] = dict(runtime=runtime_record, origins=package_pins[0], receipt=package_pins[1],
            snapshot=tree_sha, manifest=sha(visible_manifest), desktop_network=desktop_network, desktop_personal=desktop_personal, digest_source=digest_pin,
            digest_object=digest_sha, zig=tools['zig']['sha256'],
            objcopy=tools['objcopy']['sha256'])
    if development:
        result['development'] = frontend_record['home_engine_rust']['development']
    if installed:
        result['installed'] = dict(installation, pool_guid=pool, leaf_guid=leaf, dataset='rpool/ROOT/home')
        result.update(binding)
        import installed_session
        try:
            result['session'] = installed_session.build(
                work, install_source.absolute(), settings, result, tools, backing, gpt_ids)
        except base_install.offline_base.Blocked as error:
            raise ValueError(str(error)) from error
    (work / 'engine.json').write_text(json.dumps(result, indent=2) + '\n')
    if root_role:
        root_image.image(work, tools, elf, args.role, pool, leaf, sha, installation)
    print(json.dumps({key: value for key, value in result.items() if key != 'generated'}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate-musl', action='store_true', help='require the corrected compiler SDK')
    parser.add_argument('--rescue-power-recovery', action='store_true',
                        help='admit the reviewed ACTIVE txg 810 rescue copy only')
    parser.add_argument('role', choices=('root-create', 'root-read', 'installed', 'development', 'development-rescue-dirs', 'development-rescue-backup', 'development-rescue-select', 'development-rescue-move', 'development-make', 'development-disk', 'development-cc', 'seed', 'note', 'package-seed', 'package-cold', 'hash-seed', 'hash-cold', 'mawk-seed', 'mawk-cold', 'query-seed-first', 'query-seed-second', 'query-list', 'query-files', *IMPORT_ROLES))
    parser.add_argument('--interactive', action='store_true', help='select the approved interactive lifetime')
    parser.add_argument('--desktop-network', action='store_true', help='select three authenticated desktop network roles')
    parser.add_argument('--visible-root', type=Path, help='verified visible pkg-mgr stage for development')
    parser.add_argument('--package-pins', nargs=2, metavar=('ORIGINS', 'RECEIPT'))
    parser.add_argument('--removal-request', type=Path)
    parser.add_argument('--removal-request-sha256')
    parser.add_argument('--first-boot-settings', type=Path, help='private offline serial settings JSON file')
    installed_partition.fixture_options(parser.add_mutually_exclusive_group())
    parser.add_argument('--install-base', type=Path, help='private build-development.py output')
    parser.add_argument('--install-record-sha256', help='reviewed installed.json v2 digest')
    parser.add_argument('--install-lock-sha256', help='independently reviewed development artifact lock')
    parser.add_argument('--installed-backing', type=int, help='direct backing identity for installed kernel')
    parser.add_argument('--installed-gpt', help='disk, EFI and ZFS GUID bytes in on-disk order as lowercase hex')
    parser.add_argument('--pool-guid', type=int, default=0)
    parser.add_argument('--leaf-guid', type=int, default=0)
    parser.add_argument('--package-elf', type=Path)
    parser.add_argument('--mawk-inputs', type=Path)
    parser.add_argument('--query-inputs', type=Path)
    parser.add_argument('--import-inputs', type=Path)
    parser.add_argument('--import-descriptor-sha256')
    parser.add_argument('--import-target-sha256')
    parser.add_argument('--hash-dirname', type=Path)
    parser.add_argument('--hash-sha256sum', type=Path)
    for name in ('work', 'support', 'sdk', 'runtime', 'toolchain'):
        parser.add_argument('--' + name, type=Path, required=True)
    try:
        build(parser.parse_args())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'OpenZFS source build failed: {error}\n')


if __name__ == '__main__':
    main()
