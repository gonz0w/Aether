# SPDX-License-Identifier: BSD-2-Clause
"""Build current selected AF09 Rust objects in place; no engine import or guest."""
from pathlib import Path
import hashlib
import json
import runpy
import time

S = Path(__file__).resolve().parent
R = S.parents[1]
PROFILE = tuple('fs_' + name for name in ('namespace', 'lifetimes', 'mixed', 'wait', 'bulk',
    'runtime', 'activation', 'names', 'directories', 'metadata', 'directory_contexts',
    'home', 'home_wire', 'home_native', 'home_activation', 'home_probe_three'))
DRAIN_PROFILE = (*PROFILE[:-1], 'fs_af09_drain')
TERMINFO_PROFILE = (*PROFILE[:-1], 'fs_home_terminfo_six')
TERMINFO_SEVEN_PROFILE = (*PROFILE[:-1], 'fs_home_terminfo_seven')
TERMINFO_NINE_PROFILE = (*PROFILE[:-1], 'fs_home_terminfo_nine')
COLD_REOPEN_PROFILE = (*PROFILE[:-1], 'fs_home_cold_reopen')
COLD_NOTE_PROFILE = (*PROFILE[:-1], 'fs_home_cold_note')
PACKAGE_SEED_PROFILE = (*PROFILE[:-1], 'fs_package_bytecount')
PACKAGE_COLD_PROFILE = (*PACKAGE_SEED_PROFILE, 'fs_package_bytecount_cold')
HASH_SEED_PROFILE = (*PROFILE[:-1], 'fs_package_hash')
HASH_COLD_PROFILE = (*HASH_SEED_PROFILE, 'fs_package_hash_cold')
IMPORT_ROLES = ('import-seed-first', 'import-seed-tools', 'import-seed-inputs',
                'import', 'import-list', 'import-files', 'import-verify', 'import-run')
IMPORT_REQUEST_LIMITS = (256, 256, 256, 8192, 512, 512, 2048, 256)
DRAIN_CASES = ('file_prefix', 'exec_prefix', 'fork_prefix', 'stream', 'no_ack',
               'partial_ack', 'exit_deadline', 'pending_fragment')
CRATES = (
    ('filesystem_metadata', 'metadata-lib.rs', ()),
    ('filesystem_policy', 'owner.rs', ('filesystem_metadata',)),
    ('filesystem_bridge', 'bridge.rs', ('filesystem_metadata', 'filesystem_policy')),
    ('filesystem_service', 'service.rs', ('filesystem_policy',)),
    ('filesystem_activation', 'activation.rs', ('filesystem_policy', 'filesystem_service')))
LINTS = ('-Dwarnings', '-Dunsafe_op_in_unsafe_fn')
SAFE_CRATES = ('filesystem_policy', 'filesystem_service', 'filesystem_activation')
BASE = ('--edition=2021', '--target=x86_64-unknown-none', *LINTS, '-Cpanic=abort', '-Copt-level=2',
    '-Crelocation-model=static', '-Ccodegen-units=1', '-Cno-redzone=yes')
OLD = frozenset(('aether_fs_service_run', 'aether_fs_namespace_run', 'aether_fs_mixed_run',
    'aether_fs_mixed_wait_run', 'aether_fs_bulk_run', 'aether_fs_runtime_run',
    'aether_fs_activation_run', 'aether_fs_names_run', 'aether_fs_directories_run',
    'aether_fs_metadata_run', 'aether_fs_engine_run', 'aether_fs_engine_import',
    'aether_fs_launch_serve'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def drain_selection(drain_case):
    if not isinstance(drain_case, str) or drain_case not in ('none', *DRAIN_CASES):
        raise ValueError('AF09 drain case must be none or one exact selected case')
    return 0 if drain_case == 'none' else DRAIN_CASES.index(drain_case) + 1


def select_profile(cold_note, cold_reopen, terminfo_nine, terminfo_seven, terminfo_six, case_id, package=None, hash_leaf=None, mawk=False, query_role=None, import_role=None, development=False, development_make=False, development_disk=False, development_cc=False):
    if development:
        return (*HASH_SEED_PROFILE, 'fs_package_query', 'fs_package_import', 'fs_package_import_later', 'fs_development') + (('fs_development_make',) if development_make else ()) + (('fs_development_disk',) if development_disk else ()) + (('fs_development_cc',) if development_cc else ())
    if import_role is not None:
        phase = IMPORT_ROLES.index(import_role) + 1
        return (HASH_COLD_PROFILE if phase in (5, 6, 7) else HASH_SEED_PROFILE) + ('fs_package_query', 'fs_package_import') + (('fs_package_import_later',) if phase != 1 else ())
    if query_role is not None:
        return (HASH_COLD_PROFILE if query_role == 'cold' else HASH_SEED_PROFILE) + ('fs_package_query',) + (('fs_package_query_second',) if query_role == 'seed2' else ())
    if hash_leaf is not None:
        return (HASH_SEED_PROFILE if hash_leaf == 'seed' else HASH_COLD_PROFILE) + (('fs_package_mawk',) if mawk else ())
    if package is not None:
        return PACKAGE_SEED_PROFILE if package == 'seed' else PACKAGE_COLD_PROFILE
    return (COLD_NOTE_PROFILE if cold_note else COLD_REOPEN_PROFILE if cold_reopen
            else TERMINFO_NINE_PROFILE if terminfo_nine else TERMINFO_SEVEN_PROFILE if terminfo_seven
            else TERMINFO_PROFILE if terminfo_six else DRAIN_PROFILE if case_id else PROFILE)


def validate_profile(profile, *, drain_case='none', terminfo_six=False, terminfo_seven=False, terminfo_nine=False, cold_reopen=False, cold_note=False, package=None, hash_leaf=None, mawk=False, query_role=None, import_role=None, development=False, development_make=False, development_disk=False, development_cc=False):
    case_id = drain_selection(drain_case)
    if type(development_cc) is not bool or development_cc and (not development_make or development_disk):
        raise ValueError('development-cc requires embedded development-make')
    if type(development_disk) is not bool or development_disk and not development_make:
        raise ValueError('development-disk requires development-make')
    if type(development_make) is not bool or development_make and not development:
        raise ValueError('development-make requires its explicit development profile')
    if type(development) is not bool or development and (import_role or query_role or hash_leaf or package or mawk or cold_note or cold_reopen or terminfo_nine or terminfo_seven or terminfo_six or case_id):
        raise ValueError('development requires its dedicated profile')
    if type(terminfo_six) is not bool or terminfo_six and case_id:
        raise ValueError('AF09 terminfo-six requires its closed non-drain selection')
    if type(terminfo_seven) is not bool or terminfo_seven and (terminfo_six or case_id):
        raise ValueError('AF09 terminfo-seven requires its closed non-drain selection')
    if type(terminfo_nine) is not bool or terminfo_nine and (terminfo_six or terminfo_seven or cold_reopen or case_id):
        raise ValueError('AF09 terminfo-nine requires its closed exact-nine selection')
    if type(cold_reopen) is not bool or cold_reopen and (terminfo_six or terminfo_seven or terminfo_nine or case_id):
        raise ValueError('AF09 cold-reopen requires its closed non-provisioning selection')
    if type(cold_note) is not bool or cold_note and (cold_reopen or terminfo_six or terminfo_seven or terminfo_nine or case_id):
        raise ValueError('AF09 cold note requires its closed selection')
    if package is not None and (package not in ('seed', 'cold')
                                or cold_note or cold_reopen or terminfo_nine
                                or terminfo_seven or terminfo_six or case_id):
        raise ValueError('bytecount requires one dedicated package role')
    if hash_leaf is not None and (hash_leaf not in ('seed', 'cold') or package is not None
                                or cold_note or cold_reopen or terminfo_nine
                                or terminfo_seven or terminfo_six or case_id):
        raise ValueError('hash leaf requires one dedicated package role')
    if type(mawk) is not bool or mawk and hash_leaf is None:
        raise ValueError('mawk requires the closed hash seed or cold composition')
    if query_role is not None and (query_role not in ('seed1', 'seed2', 'cold') or hash_leaf is not None or package is not None or mawk or cold_note or cold_reopen or terminfo_nine or terminfo_seven or terminfo_six or case_id):
        raise ValueError('queries require one dedicated role')
    if import_role is not None and (import_role not in IMPORT_ROLES or query_role is not None or hash_leaf is not None or package is not None or mawk or cold_note or cold_reopen or terminfo_nine or terminfo_seven or terminfo_six or case_id):
        raise ValueError('native import requires one dedicated role')
    selected = select_profile(cold_note, cold_reopen, terminfo_nine, terminfo_seven, terminfo_six, case_id, package, hash_leaf, mawk, query_role, import_role, development, development_make, development_disk, development_cc)
    if tuple(profile) != selected:
        raise ValueError('AF09 profile must match every explicit selected flag')
    return selected


MAWK_FILES = ('check.sh', 'mawk.elf', 'state-schema.awk', 'state-views.awk', 'package.tsv', 'database')


def mawk_ledger(sizes):
    chunks = [(n + 4095) // 4096 for n in sizes]
    # Full cold lookup/metadata/path/bytes/EOF, two fresh executable snapshots,
    # actual data reads+EOF (one chunk per input), and the prepaid shutdown.
    cold = sum(chunks) + 2 * chunks[1] + 41 + 4
    if cold > 256:
        raise ValueError('mawk immutable files cannot fund the 256-call namespace limit')
    return dict(seed_mutations=7 + sum(chunks), seed_calls=19 + sum(chunks),
                cold_fixed_calls=cold - 4, cold_expected_calls=cold,
                dynamic_data_calls_reserved=256 - (cold - 4), shutdown_calls=7,
                retained_handles=8, peak_handles=9, engine_retained_handles=10,
                engine_peak_handles=11, tool_chunks=chunks[1])


def validate_mawk_inputs(paths):
    if not isinstance(paths, (tuple, list)) or len(paths) != 6:
        raise ValueError('mawk requires six ordered frozen input paths')
    files = [Path(p).resolve() for p in paths]
    if len(set(files)) != 6 or not all(p.is_file() for p in files):
        raise ValueError('mawk requires six distinct regular input files')
    sizes = [p.stat().st_size for p in files]
    if not (0 < sizes[0] <= 512 and 0 < sizes[1] <= 272 * 1024
            and sizes[2:4] == [3101, 1757] and all(0 < n <= 4096 for n in sizes[4:])
            and 192 + sum(sizes) <= 72 * 4096):
        raise ValueError('mawk final frozen inputs exceed the closed profile')
    ledger = mawk_ledger(sizes)
    return files, sizes, ledger['seed_mutations']


QUERY_NAMES = ('awk', 'marker', 'world', 'record', 'toybox', 'state', 'check_root',
               'verify_metadata', 'schema', 'view')


def validate_query_inputs(paths, role):
    if role not in ('seed1', 'seed2', 'cold') or not isinstance(paths, (tuple, list)) or len(paths) != 10:
        raise ValueError('query requires one role and ten ordered inputs')
    files = [Path(p).resolve() for p in paths]
    if len(set(files)) != 10 or not all(p.is_file() for p in files):
        raise ValueError('query inputs must be distinct regular files')
    sizes = [p.stat().st_size for p in files]
    if not (0 < sizes[0] <= 272 * 1024 and 0 < sizes[4] <= 272 * 1024
            and sizes[1:4] == [19, 0, 1208] and sizes[5:] == [9717, 4422, 41089, 3101, 1757]):
        raise ValueError('query inputs exceed the closed manifest')
    if files[1].read_bytes() != b'pkg-mgr-fixture-v1\n':
        raise ValueError('query fixture marker changed')
    payload = runpy.run_path(str(R.parent / 'sys-init/scripts/package_query_payload.py'))
    members = tuple(path.read_bytes() for path in files)
    payload['pack']('query-seed-first', members)
    _, effects = payload['pack']('query-seed-first' if role == 'seed1' else 'query-seed-second', members)
    return files, sizes, effects


def validate_symbols(service, launch):
    rows = [[line.split() for line in text.splitlines() if line.split()]
            for text in (service, launch)]
    for index, names in ((0, ('aether_fs_home_run',)),
                         (1, ('main', 'aether_fs_home_launch_serve'))):
        for name in names:
            wanted = [row for row in rows[index] if row[-1] == name]
            wrong = [row for row in rows[1 - index] if row[-1] == name]
            if len(wanted) != 1 or len(wanted[0]) != 3 or wanted[0][1] != 'T' or wrong:
                raise ValueError('AF09 strong definition/origin: ' + name)
    if any(row[-1] in OLD for group in rows for row in group):
        raise ValueError('AF09 old service/launch symbol')


def validate_visible_manifest(path, *, desktop_network=False):
    data = path.read_bytes()
    tags = [b'manager\0', b'module\0\0', b'xserver\0', b'goclient', b'display\0', b'terminal']
    if desktop_network:
        tags.extend([b'netdrv\0\0', b'netstack', b'netcheck'])
    magic = b'AEDSK005' if desktop_network else b'AEDSK003'
    if len(data) != 16 + len(tags) * 56 or data[:16] != magic + bytes(8):
        raise ValueError('visible manifest selection does not match the profile')
    for i, tag in enumerate(tags):
        row = data[16 + i * 56:16 + (i + 1) * 56]
        if row[:8] != tag or row[48:] != bytes(8) or not 0 < int.from_bytes(row[8:16], 'little') <= 5 * 1024 * 1024:
            raise ValueError('visible manifest role row is invalid')
    return data


def build(work, proc, tools, deadline, record, *, drain_case='none', terminfo_six=False, terminfo_seven=False, terminfo_nine=False, cold_reopen=False, cold_note=False, source_toolchain=None, package=None, package_elf=None, hash_leaf=None, hash_tools=None, mawk_inputs=None, query_role=None, query_inputs=None, import_role=None, import_inputs=None, import_pins=None, removal=None, development=False, development_make=False, installed=False, development_disk=False, development_cc=False, visible_manifest=None, interactive=False, desktop_network=False, desktop_personal=False, rescue_dirs=False, rescue_backup=False, rescue_select=False, rescue_move=False):
    """Return service/launch object Paths; caller owns work and cleanup.

    This follows the existing five-crate native metadata-service object recipe.
    The original volume static library, linked by the complete C engine, remains
    the sole panic/runtime provider. This partial object creates no panic stub or
    alternate native-service entry and does not reuse an older service object.
    """
    case_id = drain_selection(drain_case)
    mawk = mawk_inputs is not None
    selected = select_profile(cold_note, cold_reopen, terminfo_nine, terminfo_seven, terminfo_six, case_id, package, hash_leaf, mawk, query_role, import_role, development, development_make, development_disk, development_cc)
    profile = validate_profile(selected, drain_case=drain_case, terminfo_six=terminfo_six,
                               terminfo_seven=terminfo_seven, terminfo_nine=terminfo_nine, cold_reopen=cold_reopen,
                               cold_note=cold_note, package=package, hash_leaf=hash_leaf, mawk=mawk, query_role=query_role, import_role=import_role, development=development, development_make=development_make, development_disk=development_disk, development_cc=development_cc)
    if type(rescue_dirs) is not bool or rescue_dirs and (not development or development_make or installed
            or visible_manifest is not None or interactive or desktop_network or desktop_personal):
        raise ValueError('directory rescue requires base development')
    if rescue_dirs:
        profile = (*profile, 'native_rescue_dirs')
    if type(rescue_backup) is not bool or rescue_backup and not rescue_dirs:
        raise ValueError('rescue backup requires directory support')
    if rescue_backup:
        profile = (*profile, 'native_rescue_backup')
    if type(rescue_select) is not bool or rescue_select and not rescue_backup:
        raise ValueError('selective recovery requires backup support')
    if rescue_select:
        profile = (*profile, 'native_rescue_select')
    if type(rescue_move) is not bool or rescue_move and not rescue_select:
        raise ValueError('move recovery requires selective recovery support')
    if rescue_move:
        profile = (*profile, 'native_rescue_move')
    if removal is not None:
        if import_role != 'import' or len(removal) != 106 or development or installed:
            raise ValueError('removal requires a dedicated phase 4 engine')
        profile = (*profile, 'fs_package_removal')
        if removal[-2:] == bytes((1, 2)):
            profile = (*profile, 'fs_removal_recovery_controls')
    if type(installed) is not bool or (installed and not development):
        raise ValueError('installed root requires the development service')
    if installed and development_make:
        raise ValueError('installed root excludes development-make')
    if installed:
        profile = (*profile, 'fs_installed_root')
    if type(desktop_personal) is not bool or desktop_personal and not (
            development and development_make and development_cc and interactive
            and not installed and visible_manifest is not None):
        raise ValueError('personal desktop requires visible interactive compiler development')
    if type(desktop_network) is not bool or desktop_network and not (
            development and development_make and development_cc and interactive
            and not installed and visible_manifest is not None):
        raise ValueError('desktop network requires visible interactive compiler development')
    if visible_manifest is not None:
        if (not development or development_make and not (development_cc and interactive)
                or installed or visible_manifest.stat().st_size != (520 if desktop_network else 352)):
            raise ValueError('visible roles require base or interactive compiler development and matched visible pins')
        validate_visible_manifest(visible_manifest, desktop_network=desktop_network)
        profile = (*profile, 'fs_visible_roles')
        if desktop_network:
            profile = (*profile, 'native_desktop_network')
        if desktop_personal:
            profile = (*profile, 'native_desktop_personal')
    if interactive:
        if (not development or visible_manifest is None
                or development_make and not development_cc or installed):
            raise ValueError('interactive lifetime requires the visible development profile')
        profile = (*profile, 'fs_interactive')
    if (package is None) != (package_elf is None):
        raise ValueError('package roles require the matched bytecount ELF')
    if package is not None and source_toolchain is None:
        raise ValueError('package roles require the source toolchain')
    package_bytes = 0
    if package_elf is not None:
        package_elf = package_elf.resolve()
        package_bytes = package_elf.stat().st_size
        if not 40960 < package_bytes <= 45056:
            raise ValueError('bytecount seed must consume exactly eleven write chunks')
    if development:
        if source_toolchain is None:
            raise ValueError('development requires its source toolchain')
        hash_payload = None
    elif import_role is not None:
        if import_inputs is None or import_pins is None or source_toolchain is None or hash_tools is not None or query_inputs is not None:
            raise ValueError('native import requires nineteen inputs and independent pins')
        payload = runpy.run_path(str(R.parent / 'sys-init/scripts/package_import_payload.py'))
        if not isinstance(import_inputs, (tuple, list)) or len(import_inputs) != 19:
            raise ValueError('native import requires nineteen ordered input files')
        hash_payload = [Path(p).resolve() for p in import_inputs]
        if len(set(hash_payload)) != 19 or any(p.is_symlink() or not p.is_file() for p in hash_payload):
            raise ValueError('native import inputs must be distinct ordinary files')
        members = []
        for index, path in enumerate(hash_payload, 1):
            with path.open('rb') as stream:
                data = stream.read(payload['cap_for'](index) + 1)
            if len(data) > payload['cap_for'](index):
                raise ValueError('native import member exceeds bounded intake')
            members.append(data)
        members = tuple(members)
        _, seed_effects = payload['pack'](import_role, members, pins=import_pins)
        sizes = [len(b) for b in members]
        phase = IMPORT_ROLES.index(import_role) + 1
        hash_mutations = seed_effects if phase <= 3 else 80 if phase == 4 else 2 if phase == 8 else 0
    elif import_inputs is not None or import_pins is not None:
        raise ValueError('import inputs and pins require a dedicated import role')
    elif query_role is not None:
        if query_inputs is None or hash_tools is not None or source_toolchain is None:
            raise ValueError('queries require ten fixed inputs and source toolchain')
        hash_payload, sizes, hash_mutations = validate_query_inputs(query_inputs, query_role)
    elif query_inputs is not None:
        raise ValueError('query inputs require a dedicated query role')
    elif mawk:
        if hash_leaf is None or hash_tools is not None or source_toolchain is None:
            raise ValueError('mawk requires its dedicated hash role, six files and source toolchain')
        hash_payload, sizes, hash_mutations = validate_mawk_inputs(mawk_inputs)
    else:
        if (hash_leaf is None) != (hash_tools is None):
            raise ValueError('hash leaf requires both final matched tools')
        hash_payload = None
        if hash_leaf is not None:
            if source_toolchain is None or not isinstance(hash_tools, (list, tuple)) or len(hash_tools) != 2:
                raise ValueError('hash leaf requires the source toolchain and two exact tools')
            hash_payload = [R.parent / 'pkg-mgr/mk/verify-metadata.sh', *[Path(p).resolve() for p in hash_tools]]
            sizes = [p.stat().st_size for p in hash_payload]
            if sizes[0] != 41089 or not all(0 < n <= 98304 for n in sizes[1:]):
                raise ValueError('hash leaf final script/tool sizes exceed the closed profile')
            hash_mutations = 7 + sum((n + 4095) // 4096 for n in sizes) + 1
            if hash_mutations > 67:
                raise ValueError('hash leaf exact seed mutation bound')
    folder = work / 'home-engine-rust'
    folder.mkdir()
    if source_toolchain is None:
        pins_path = R / 'docs/evidence/filesystem-transport-2026-10-19/inputs.json'
        if sha(pins_path) != 'f200c7507b7fc300f9d4303191b0196acfa35dc7f9cffecd51e6a21e7933c82d':
            raise ValueError('AF09 native Rust dependency manifest')
        pins = json.loads(pins_path.read_text())
    else:
        if not (terminfo_nine or cold_note or package is not None or hash_leaf is not None or query_role is not None or import_role is not None or development):
            raise ValueError('source toolchain is limited to the selected R1 profiles')
        pins_path, pins = source_toolchain
    for name in ('rustc', 'clippy-driver', 'lld', 'nm', 'readelf'):
        selected = pins['tools'][name]
        if sha(selected['path']) != selected['sha256']:
            raise ValueError('AF09 native Rust tool: ' + name)
        if name in tools and tools[name] != selected:
            raise ValueError('AF09 supplied native tool differs: ' + name)
        tools[name] = selected
    libraries = pins['rust_native_libraries']
    if not any('libcore-' in name for name in libraries) or not any('libcompiler_builtins-' in name for name in libraries):
        raise ValueError('AF09 native core/compiler-builtins unavailable')
    for path, digest in libraries.items():
        if sha(path) != digest:
            raise ValueError('AF09 native Rust library changed: ' + path)
    # The imported checks enumerate the exact production module graph without
    # copying the source tree or consulting archived per-run directories.
    graph = runpy.run_path(str(S / 'home_probe_clock_checks.py'))
    source_paths = [p for p in graph['EXTRA_SOURCES'] if p.suffix == '.rs']
    source_paths += [S / name for name in ('launch-home-owner.rs', 'home-native-result.rs',
        'home_engine_build.py', 'home_engine_build_tests.py', 'check-metadata-service.py',
        'home_probe_clock_checks.py', 'check-home-wire.py')]
    if removal is not None:
        source_paths.extend((S / 'native-removal.rs', S / 'removal-bridge.rs', R.parent / 'pkg-mgr/removal.rs'))
    if visible_manifest is not None:
        source_paths.extend((S / 'visible-roles.rs', S / 'visible-digest.rs', visible_manifest))
    sources = {str(p): sha(p) for p in source_paths}
    inputs = {**sources, **libraries, str(pins_path): sha(pins_path),
        **{tools[name]['path']: tools[name]['sha256'] for name in ('rustc', 'clippy-driver', 'lld', 'nm', 'readelf')}}
    if package_elf is not None:
        inputs[str(package_elf)] = sha(package_elf)
        policy = S / 'package-bytecount-policy.rs'
        sources[str(policy)] = inputs[str(policy)] = sha(policy)
    if hash_payload is not None:
        for path in hash_payload:
            inputs[str(path)] = sha(path)
        for name in (('import-engine-policy.rs', 'native-query.rs', 'query-directory-policy.rs', 'query-directory-service.rs') if import_role is not None else ('package-query-policy.rs', 'native-query.rs', 'query-directory-policy.rs', 'query-directory-service.rs') if query_role is not None else ('package-hash-policy.rs', 'native-hash.rs')):
            path = S / name
            sources[str(path)] = inputs[str(path)] = sha(path)
    if development:
        for name in ('development-engine-policy.rs', 'native-development.rs', 'query-directory-policy.rs', 'query-directory-service.rs'):
            path = S / name
            sources[str(path)] = inputs[str(path)] = sha(path)
    if development_cc:
        path = S.parents[2] / 'pkg-mgr/development_name.rs'
        sources[str(path)] = inputs[str(path)] = sha(path)
    retained = record.setdefault('inputs', {})
    for path, digest in inputs.items():
        if not Path(path).is_absolute() or path in retained and retained[path] != digest:
            raise ValueError('AF09 inconsistent native Rust input: ' + path)
        retained[path] = digest
    flags = [*BASE, *[arg for name in profile for arg in ('--cfg', name)]]
    if source_toolchain is not None:
        flags.extend((f'--remap-path-prefix={work}=/build/aether/openzfs',
                      f'--remap-path-prefix={R.parent}=/src/aether'))
    record['home_engine_rust'] = dict(profile=list(profile), flags=flags, sources=sources,
        tools={name: dict(tools[name]) for name in ('rustc', 'clippy-driver', 'lld', 'nm', 'readelf')},
        native_libraries=dict(libraries), service_result_bytes=320, launch_state_bytes=384,
        panic_runtime='Original user/storage/openzfs-volume/volume.rs via the complete engine archive; no new stub.',
        inputs_manifest=dict(path=str(pins_path), sha256=sha(pins_path)))
    if terminfo_six:
        record['home_engine_rust']['terminfo_six'] = True
    if terminfo_seven:
        record['home_engine_rust']['terminfo_seven'] = True
    if terminfo_nine:
        record['home_engine_rust']['terminfo_nine'] = True
    if cold_reopen:
        record['home_engine_rust']['cold_reopen'] = True
    if cold_note:
        record['home_engine_rust']['cold_note'] = True
    if case_id:
        record['home_engine_rust'].update(drain_case=drain_case, drain_case_id=case_id)
    env = proc.clean_env(work)
    if visible_manifest is not None:
        env['AETHER_DESKTOP_MANIFEST'] = str(visible_manifest)
    if removal is not None:
        request = folder / 'removal-request.bin'
        request.write_bytes(removal)
        pin = folder / 'removal-request.sha256'
        pin.write_bytes(hashlib.sha256(removal).digest())
        inputs[str(request)] = sha(request)
        inputs[str(pin)] = sha(pin)
        env.update(AETHER_REMOVAL_REQUEST=str(request), AETHER_REMOVAL_PIN=str(pin),
                   AETHER_REMOVAL_RECORD=str(hash_payload[12]), AETHER_REMOVAL_ELF=str(hash_payload[16]),
                   AETHER_REMOVAL_LICENSE=str(hash_payload[17]))
    if package_elf is not None:
        env['AETHER_PACKAGE_BYTECOUNT_BYTES'] = str(package_bytes)
        record['home_engine_rust']['package'] = dict(
            role=package, bytes=package_bytes, sha256=inputs[str(package_elf)])

    if development:
        mutations = 192 if development_cc else 96 if development_make else 80
        package_file_bytes = dict(bytecount=49152, wc=102400, **{'toybox-dev': 200704})
        if development_make:
            package_file_bytes['make'] = 360448
        if development_cc:
            package_file_bytes['local'] = 65600
        env.update(AETHER_PACKAGE_IMPORT_PHASE='4', AETHER_PACKAGE_HASH_SEED_MUTATIONS=str(mutations))
        record['home_engine_rust']['development'] = dict(interactive=interactive, package_file_bytes=package_file_bytes, mutation_limit=mutations, request_limit=16384 if development_cc else 8192, grants=['/pkg', '/home'], grant_rights=31, home_file_bytes=65536 if development_cc else 4096, observed_objects=40 if development_cc else 20)
    if hash_payload is not None:
        if import_role is not None:
            names = payload['NAMES']
            env.update(AETHER_PACKAGE_IMPORT_PHASE=str(phase),
                       AETHER_PACKAGE_IMPORT_ELF_SHA256=sha(hash_payload[16]),
                       AETHER_PACKAGE_IMPORT_LICENSE_SHA256=sha(hash_payload[17]))
            env.update({f'AETHER_PACKAGE_IMPORT_BYTES_{i}': str(n) for i,n in enumerate(sizes,1)})
        elif query_role is not None:
            names = QUERY_NAMES
            env.update(AETHER_PACKAGE_QUERY_AWK_BYTES=str(sizes[0]),
                       AETHER_PACKAGE_QUERY_TOYBOX_BYTES=str(sizes[4]))
        elif mawk:
            names = ('driver', 'tool', 'schema', 'view', 'record', 'database')
            env.update({f'AETHER_PACKAGE_MAWK_{name.upper()}_BYTES': str(n)
                        for name, n in zip(names, sizes)})
        else:
            names = ('script', 'dirname', 'sha256sum')
            env.update(AETHER_PACKAGE_HASH_DIRNAME_BYTES=str(sizes[1]),
                       AETHER_PACKAGE_HASH_SHA256SUM_BYTES=str(sizes[2]))
        env['AETHER_PACKAGE_HASH_SEED_MUTATIONS'] = str(hash_mutations)
        item = dict(role=import_role or query_role or hash_leaf,
            expected_mutations=None if import_role in ('import', 'import-run') else 0 if (query_role or hash_leaf) == 'cold' else hash_mutations, seed_mutations=hash_mutations,
            request_limit=IMPORT_REQUEST_LIMITS[phase - 1] if import_role else 256, files={name: dict(path=str(path), bytes=n, sha256=inputs[str(path)])
                for name,path,n in zip(names,hash_payload,sizes)})
        if mawk:
            item.update(namespace_ledger=mawk_ledger(sizes))
        if import_role is not None:
            item.update(phase=phase, independent_descriptor_sha256=import_pins[0], independent_target_sha256=import_pins[1], mutation_limit=hash_mutations)
            if phase == 8:
                item['allowed_mutation_outcomes'] = [1, 2]
        record['home_engine_rust']['package_import' if import_role else 'package_query' if query_role else 'package_mawk' if mawk else 'package_hash'] = item


    def run(label, argv):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('AF09 native build deadline before ' + label)
        child_env = dict(env)
        if str(argv[0]) in [tools[name]['path'] for name in ('rustc', 'clippy-driver')]:
            child_env['DYLD_LIBRARY_PATH'] = str(Path(tools['rustc']['path']).parent.parent / 'lib')
        result = proc.run(list(map(str, argv)), cwd=work if source_toolchain else R,
                          env=child_env, work=work,
            label=label, timeout=min(180, remaining))
        record.setdefault('rows', []).append(dict(label=label, expected_exit=0, process=result.record,
            stdout=result.stdout.decode(errors='replace')[-7000:], stderr=result.stderr.decode(errors='replace')[-7000:]))
        if result.returncode != 0 or not result.record['complete'] or result.record['cleanup'] != 'complete':
            raise RuntimeError(label)
        return result

    def deps(root, names):
        return ['-Ldependency=' + str(root), *[arg for name in names for arg in
            ('--extern', name + '=' + str(root / ('lib' + name + '.rlib')))]]

    try:
        for stage, compiler in (('rustc', 'rustc'), ('clippy', 'clippy-driver')):
            root = folder / stage
            root.mkdir()
            for name, filename, imports in CRATES:
                safe = ['-Funsafe-code'] if name in SAFE_CRATES else []
                run(stage + '-home-engine-' + name, [tools[compiler]['path'], *flags, *safe,
                    *deps(root, imports), '--crate-name=' + name, '--crate-type=lib', S / filename,
                    '--emit=link=' + str(root / ('lib' + name + '.rlib')) + ',obj=' + str(root / (name + '.o'))])
            run(stage + '-home-engine-entry', [tools[compiler]['path'], *flags,
                *deps(root, [name for name, _, _ in CRATES]), '--crate-name=filesystem_home_entry',
                '--crate-type=lib', '--emit=obj', S / 'native-home.rs', '-o', root / 'entry.o'])
            run(stage + '-home-engine-launch', [tools[compiler]['path'], *flags,
                '--crate-name=filesystem_home_launch', '--crate-type=lib', '--emit=obj',
                S / 'launch-home-owner.rs', '-o', root / 'launch-home-owner.o'])
        root = folder / 'rustc'
        service = folder / 'filesystem-home.o'
        launch = root / 'launch-home-owner.o'
        object_inputs = [root / (name + '.o') for name, _, _ in CRATES] + [root / 'entry.o']
        link_map = folder / 'filesystem-home.map'
        run('home-engine-rust-partial-link', [tools['lld']['path'], '-r', '-Map=' + str(link_map),
            *object_inputs, '-o', service])
        service_symbols = run('home-engine-rust-service-symbols', [tools['nm']['path'], '--defined-only', service]).stdout.decode()
        launch_symbols = run('home-engine-rust-launch-symbols', [tools['nm']['path'], '--defined-only', launch]).stdout.decode()
        validate_symbols(service_symbols, launch_symbols)
        imports = {}
        for name, path in (('service', service), ('launch', launch)):
            symbols = run('home-engine-rust-' + name + '-imports', [tools['nm']['path'], '--undefined-only', path]).stdout.decode()
            imports[name] = [line.split()[-1] for line in symbols.splitlines() if line.split()]
            if any(symbol in OLD for symbol in imports[name]):
                raise ValueError('AF09 old service/launch import')
            elf = run('home-engine-rust-' + name + '-elf', [tools['readelf']['path'], '-h', path]).stdout
            if b'ELF64' not in elf or b'X86-64' not in elf or b'REL (Relocatable file)' not in elf:
                raise ValueError('AF09 native object target/type: ' + name)
        map_text = link_map.read_text()
        if 'entry.o:(.text.aether_fs_home_run)' not in map_text:
            raise ValueError('AF09 actual home entry object origin')
        artifact_rows = {name: dict(path=str(path), sha256=sha(path), bytes=path.stat().st_size)
            for name, path in (('service', service), ('launch', launch))}
        record['home_engine_rust'].update(artifacts=artifact_rows, imports=imports,
            partial_inputs={str(p): sha(p) for p in object_inputs}, link_map_sha256=sha(link_map),
            entry_origin=str(root / 'entry.o'), native_executed=False)
        result = dict(service=service, launch=launch, sources=sources, flags=flags,
            profile=list(profile), dependencies=dict(libraries), artifacts=artifact_rows)
        if terminfo_six:
            result['terminfo_six'] = True
        if terminfo_seven:
            result['terminfo_seven'] = True
        if terminfo_nine:
            result['terminfo_nine'] = True
        if cold_reopen:
            result['cold_reopen'] = True
        if cold_note:
            result['cold_note'] = True
        if case_id:
            result.update(drain_case=drain_case, drain_case_id=case_id)
        return result
    finally:
        for path, digest in inputs.items():
            if sha(path) != digest:
                raise ValueError('AF09 native Rust input changed during build: ' + path)
        record['home_engine_rust']['final_input_verification'] = 'pass'
