# SPDX-License-Identifier: BSD-2-Clause
"""Compose pinned local package records for the development image.

The envelope carries existing native-directory metadata. Its complete digest is
admitted separately by the image owner. These bytes confer no service authority.
"""
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import tarfile

ROOT = Path(__file__).resolve().parent
HEADER = struct.Struct('<8s6I32x')
MAX_BYTES = 49152
MAKE_SOURCE = 'dd16fb1d67bfab79a72f5e8390735c49e3e8e70b4945a15ab1f81ddb78658fb3'
MAKE_LICENSE = 'e79e9c8a0c85d735ff98185918ec94ed7d175efc377012787aebcf3b80f0d90b'
SOURCE_SHA256 = '257dc3ebecc91aa28d2f6819d27507591331e9256e436c9bcbb1a0f2c740a57e'
LICENSE_SHA256 = '904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _validate(binary, tools_sha256, limit):
    if not isinstance(tools_sha256, str) or not re.fullmatch('[0-9a-f]{64}', tools_sha256):
        raise ValueError('expected a reviewed tool receipt SHA-256')
    if (not isinstance(binary, bytes) or not 64 <= len(binary) <= limit
            or binary[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HHI', binary, 16) != (2, 62, 1)):
        raise ValueError('expected bounded ELF64 x86-64 executable bytes')


def pack(binary: bytes, tools_sha256: str) -> bytes:
    """Keep the original bytecount record and envelope byte-for-byte."""
    _validate(binary, tools_sha256, MAX_BYTES)
    recipe = ROOT / 'recipes/bytecount'
    source = (recipe / 'bytecount.c').read_bytes()
    source_record = (recipe / 'source.kv').read_bytes()
    if (len(source) != 2288 or _digest(source) != SOURCE_SHA256
            or source_record.count(b'source_hash=' + SOURCE_SHA256.encode() + b'\n') != 1
            or source_record.count(b'source_size=2288\n') != 1):
        raise ValueError('bytecount differs from the reviewed source record')
    license_bytes = (recipe / 'LICENSE').read_bytes()
    if len(license_bytes) != 1286 or _digest(license_bytes) != LICENSE_SHA256:
        raise ValueError('bytecount license differs from the reviewed recipe')
    template = (ROOT / 'fixtures/native-bytecount-state/package.tsv').read_text()
    evidence = [line.split('\t', 2)[1:] for line in template.splitlines()
                if line.startswith('evidence\t')]
    if len(evidence) != 19 or dict(evidence).get('source_hash') != SOURCE_SHA256:
        raise ValueError('native bytecount record template changed')
    members = _members('bytecount', '0.1', binary, license_bytes, evidence, tools_sha256)
    raw = HEADER.pack(b'AEDEV001', *(len(member) for member in members)) + b''.join(members)
    if len(raw) > MAX_BYTES:
        raise ValueError('development bundle exceeds its 48 KiB intake')
    return raw


WC_SOURCE = '827e4cdfd69f5da973e00e2a59b30b3c9857fb7fae74c362fd0b4f96be7929b0'
WC_CANDIDATE_SOURCE = 'ab0cb7f46e42f59b8e5b4e52f5f0b1608d6b403232b322c9d32d8ff2c2151738'
WC_LICENSE = '948039f91e7e23916019047a035c69214447323c5fc272aefc0fd21e505bf41d'


def pack_pair(bytecount, wc, tools_sha256, fit, *, candidate_wc=False):
    """Frame the two closed applications. Only the development Owner uses this."""
    first = pack(bytecount, tools_sha256)
    if wc == bytecount:
        raise ValueError('development applications must be distinct')
    members = wc_fit_members(wc, tools_sha256, fit, candidate_wc=candidate_wc)
    second = HEADER.pack(b'AEDEVWC1', *map(len, members)) + b''.join(members)
    if len(second) > 100 * 1024:
        raise ValueError('wc bundle exceeds its 100 KiB intake')
    return first + second


PAIR_PATCH = '15a45881354a030f3a9b5b7fe9c28f5a6a54ce20453cc9b51e0bdc2971db2462'
PAIR_PATCH_TOOL = '66cbc7f30b7bd9469e1b7297c8423e78d3e2af7ca81e6a9bfc1bd65e4cbd9ce7'
PAIR_PATCH_SOURCES = {
    'lib/lib.c': ['b01c3ff78efe2b7d3e9501949229e8088bbdf9d5fade3c2abaa7fc25fc316579',
                  '9a70f75a17c3e039252e272252f080d1d2c26e9a4b7db6c663c2585b7e9e8540'],
    'toys/posix/grep.c': ['a4af55f98c96af7a83264ea1921f0f13eadeb1ca511577ab5e71861ef2955fc6',
                          'fe629a74b356333c03d092f828041a700458ae43d1646d0b477c13b995d7ac29'],
}
PAIR_MINICONFIG = '931b6720a2a442a53ce6e3e5ba2739d02a109acbd8b05ab2c3d8fa2f80bd8e19'
PAIR_GPL = '59e059925b76ca8d2052ce840c56b19e1f574bf871af4c6a9a4999a743c0615b'
PAIR_CONFIG = ['CONFIG_CUT=y', 'CONFIG_GREP=y', 'CONFIG_TOYBOX=y',
               'CONFIG_TOYBOX_LSM_NONE=y', 'CONFIG_TOYBOX_HELP=y',
               'CONFIG_TOYBOX_HELP_DASHDASH=y', 'CONFIG_TOYBOX_FORK=y']
PAIR_TABLE = 'APPLET(toybox)\nAPPLET(cut)\nAPPLET(grep)'


# Private boot cache only. No installation or directory package authority.
RESCUE_NAMES = '[ basename cat dirname echo false head ln mkdir mktemp printf pwd rmdir test true wc'.split()
RESCUE_ELF = '515048ae6fb60edf47d2b6f45144a6cc1f805d47794148ded2078be22a7d75cd'


def pack_rescue_tools(bytecount, wc, tools_sha256, wc_fit, binary, fit):
    prefix = pack_pair(bytecount, wc, tools_sha256, wc_fit)
    _validate(binary, tools_sha256, 176 * 1024)
    recipe = ROOT.parent / 'userland/experiments/package-hash-fit'
    candidates = fit.get('candidates', {})
    row = candidates.get('grep-cut', {})
    table = '\n'.join(f'APPLET({name})' for name in ['toybox', ':', *RESCUE_NAMES])
    source = fit.get('source', {})
    if (_digest(binary) != RESCUE_ELF or row.get('stripped', {}).get('sha256') != RESCUE_ELF
            or row['stripped'].get('bytes') != len(binary)
            or source.get('sha256') != WC_SOURCE or source.get('patches') != []
            or fit.get('tools_sha256') != tools_sha256
            or fit.get('builder_sha256') != _digest((recipe / 'build.py').read_bytes())
            or fit.get('miniconfig_sha256') != _digest((recipe / 'miniconfig-rescue-tools').read_bytes())
            or row.get('entry_sha256') != _digest((recipe.parent / 'filesystem-service/fd-zsh-helper-entry.c').read_bytes())
            or row.get('allowlist_sha256') != _digest((recipe / 'rescue-names.h').read_bytes())
            or set(candidates) != {'grep-cut'} or fit.get('rescue_tools') != RESCUE_NAMES
            or row.get('rescue_tools') != RESCUE_NAMES or row.get('effective_table') != table
            or fit.get('selection', {}).get('effective_table') != table
            or row.get('undefined_symbols') != [] or row.get('syscall_instruction_sites') != 0
            or not fit.get('commands') or any(c.get('status') != 'passed' for c in fit['commands'])
            or fit.get('status') != 'linked; command grants and native checks required'):
        raise ValueError('unexpected rescue executable or selection')
    notice = (ROOT / 'recipes/wc/LICENSE').read_bytes()
    gpl = (ROOT / 'recipes/toybox-dev/gpl-2.0.txt').read_bytes()
    if _digest(notice) != WC_LICENSE or _digest(gpl) != PAIR_GPL:
        raise ValueError('rescue notice mismatch')
    members = (binary, notice + gpl, b'rescue-tools-v1', ' '.join(RESCUE_NAMES).encode(),
               bytes.fromhex(WC_SOURCE), bytes.fromhex(RESCUE_ELF))
    reference = prefix + HEADER.pack(b'AEDEVGC1', *map(len, members)) + b''.join(members)
    development_rows(reference, False)
    return reference


def pack_development(bytecount, wc, tools_sha256, wc_fit, pair, pair_fit):
    """Append one fixed two-command package to the unchanged development pair."""
    prefix = pack_pair(bytecount, wc, tools_sha256, wc_fit)
    if pair in (bytecount, wc):
        raise ValueError('development applications must be distinct')
    members = pair_fit_members(pair, tools_sha256, pair_fit)
    if len(members) != 6 or any(not member for member in members):
        raise ValueError('toybox-dev requires six nonempty envelope members')
    third = HEADER.pack(b'AEDEVGC1', *map(len, members)) + b''.join(members)
    if len(third) > 196 * 1024 or len(prefix) + len(third) > 344 * 1024:
        raise ValueError('development packages exceed their approved intake')
    return prefix + third


def visible_pair_fit(fit, work):
    """Bind the visible image to the build inputs independent of scratch and clock."""
    work = work.resolve(strict=True)
    root = str(work)
    if (not work.is_relative_to((ROOT.parent / 'userland/build').resolve())
            or fit.get('provider_profile') != 'development-grep-cut'
            or not fit.get('commands') or fit['commands'][0]['cwd'] != root):
        raise ValueError('wrong visible grep/cut build root or profile')
    config = (work / 'grep-cut/toybox-0.8.14/.config').read_bytes()
    stamp, newline, body = config.partition(b'\n')
    pair = fit['candidates']['grep-cut']
    selection = fit['selection']
    if (not newline or not body
            or not re.fullmatch(rb'# [A-Z][a-z]{2} [A-Z][a-z]{2} [ 0-3]\d \d\d:\d\d:\d\d \d{4}', stamp)
            or selection.get('config_sha256') != _digest(config)
            or pair.get('config_sha256') != _digest(config)):
        raise ValueError('unverified visible grep/cut configuration')

    def mapped(arg):
        logical = '@visible-fit@'
        if logical in arg:
            raise ValueError('ambiguous logical scratch path')
        if arg == '-ffile-prefix-map=' + root + '=/build/aether':
            return '-ffile-prefix-map=' + logical + '=/build/aether'
        for prefix in ('', '-I', '-Map=', '-Mroot=', '-Mkernel='):
            if arg == prefix + root or arg.startswith(prefix + root + '/'):
                return prefix + logical + arg[len(prefix + root):]
        return arg

    commands = [dict(step, cwd=mapped(step['cwd']), argv=list(map(mapped, step['argv'])))
                for step in fit['commands']]
    stable = _digest(body)
    candidates = {**fit['candidates'], 'grep-cut': dict(pair, config_sha256=stable)}
    return dict(fit, candidates=candidates, selection=dict(selection, config_sha256=stable),
                commands=commands, provider_flags=list(map(mapped, fit['provider_flags'])))


def pair_files(binary, tools_sha256, fit, *, corrected):
    """Validate one private build without granting image admission."""
    _validate(binary, tools_sha256, 176 * 1024)
    recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
    source = fit.get('source', {})
    candidates = fit.get('candidates', {})
    pair = candidates.get('grep-cut', {})
    selection = fit.get('selection', {})
    stripped = pair.get('stripped', {})
    expected_patch = dict(sha256=PAIR_PATCH, tool_sha256=PAIR_PATCH_TOOL,
                          before_after=PAIR_PATCH_SOURCES)
    fingerprints = (selection.get('config_sha256'), fit.get('sdk_receipt_sha256'),
                    fit.get('sdk_stage_sha256'))
    geometry = pair.get('geometry', {})
    if (fit.get('provider_profile') != 'development-grep-cut'
            or fit.get('tools_sha256') != tools_sha256
            or fit.get('builder_sha256') != _digest(recipe.read_bytes())
            or source.get('sha256') != WC_SOURCE or source.get('patches') != ([PAIR_PATCH] if corrected else [])
            or (fit.get('line_read_patch') != expected_patch if corrected else 'line_read_patch' in fit)
            or fit.get('miniconfig_sha256') != PAIR_MINICONFIG
            or _digest(recipe.with_name('miniconfig-grep-cut').read_bytes()) != PAIR_MINICONFIG
            or set(candidates) != {'grep-cut'}
            or pair.get('effective_table') != PAIR_TABLE
            or pair.get('active_config') != PAIR_CONFIG
            or selection.get('effective_table') != PAIR_TABLE
            or selection.get('active_config') != PAIR_CONFIG
            or pair.get('config_sha256') != selection.get('config_sha256')
            or any(not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v)
                   for v in fingerprints)
            or pair.get('undefined_symbols') != [] or pair.get('syscall_instruction_sites') != 0
            or stripped.get('bytes') != len(binary) or stripped.get('sha256') != _digest(binary)
            or geometry.get('stack_bytes') != 65536
            or not 1 <= geometry.get('backing_pages', 0) <= 640
            or not 1 <= geometry.get('segments', 0) <= 16
            or not fit.get('commands')
            or any(step.get('status') != 'passed' for step in fit['commands'])
            or fit.get('status') != 'linked; command grants and native checks required'):
        raise ValueError('toybox-dev does not match the selected development build')
    notice = (ROOT / 'recipes/wc/LICENSE').read_bytes()
    gpl = (ROOT / 'recipes/toybox-dev/gpl-2.0.txt').read_bytes()
    if (len(notice) != 666 or _digest(notice) != WC_LICENSE
            or len(gpl) != 17986 or _digest(gpl) != PAIR_GPL):
        raise ValueError('toybox-dev notices differ from the reviewed bytes')
    return ((binary, 'usr/bin/cut', '0555'), (binary, 'usr/bin/grep', '0555'),
             (gpl, 'usr/share/licenses/toybox-dev/gpl-2.0.txt', '0600'),
             (notice, 'usr/share/licenses/toybox-dev/license.txt', '0600'))


def pair_fit_members(binary, tools_sha256, fit):
    """Bind the reviewed read correction and two selectors to one native ELF."""
    files = pair_files(binary, tools_sha256, fit, corrected=True)
    gpl, notice = files[2][0], files[3][0]
    recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
    selection = fit['selection']
    manifest = ''.join(f'{_digest(raw)}\t{len(raw)}\t{path}\n'
                       for raw, path, _ in files).encode('ascii')
    recipe_path = str(recipe.relative_to(ROOT.parent))
    evidence = dict(record_type='build', repo_origin='https://github.com/gonz0w/Aether',
                    namespace='base', package_name='toybox-dev', version='0.8.14',
                    recipe_path=recipe_path, recipe_revision=fit['builder_sha256'],
                    source_hash_alg='sha256', source_hash=WC_SOURCE,
                    manifest_hash='sha256:' + _digest(manifest),
                    materials_ref='userland/experiments/toybox-reference/source.lock.json',
                    material_path='toybox-0.8.14.tar.gz', sbom_ref='unavailable',
                    builder_label='development-grep-cut', phase_label='package',
                    command_label='development-grep-cut', provenance_confidence='advisory',
                    verification_result='warn', result_label='reproducible-build-success-not-proven')
    build = ''.join(f'{key}={value}\n' for key, value in evidence.items()).encode('ascii')
    record = (f'format\tpkg-state-v2\npackage\ttoybox-dev\t0.8.14\nbuild-record\t{_digest(build)}\n'
              + ''.join(f'evidence\t{key}\t{value}\n' for key, value in evidence.items())
              + ''.join(f'file\t{_digest(raw)}\t{len(raw)}\t{path}\t{mode}\n'
                        for raw, path, mode in files)).encode('ascii')
    fit_hash = _digest(json.dumps(fit, sort_keys=True, separators=(',', ':')).encode('ascii'))
    target = (f'format=aether-native-target-v1\ntarget=x86_64-aether\n'
              f'runtime=aether-native-v1\nsource_sha256={WC_SOURCE}\ntools_sha256={tools_sha256}\n'
              f'patch_sha256={PAIR_PATCH}\nminiconfig_sha256={PAIR_MINICONFIG}\n'
              f'config_sha256={selection["config_sha256"]}\n'
              f'sdk_receipt_sha256={fit["sdk_receipt_sha256"]}\n'
              f'sdk_stage_sha256={fit["sdk_stage_sha256"]}\nfit_sha256={fit_hash}\n'
              'modes=recorded-0000-0777\ncommand_cut=usr/bin/cut\nargv0_cut=cut\nargument_cut=-f3\n'
              'command_grep=usr/bin/grep\nargv0_grep=grep\nargument_grep=GENERATE_STDIO_H_FALSE"]=""\n'
              'stdin=checked-home-file\n').encode('ascii')
    modes = ''.join(f'{mode}\t{path}\n' for _, path, mode in files).encode('ascii')
    descriptor = (f'format=local-native-directory-v1\nrecord_sha256={_digest(record)}\n'
                  f'target_sha256={_digest(target)}\nmodes_sha256={_digest(modes)}\n'
                  f'dependencies_sha256={_digest(b"")}\n'
                  f'authenticity=not-proven\nservice_activation=unsupported\n').encode('ascii')
    return binary, notice + gpl, descriptor, record, target, modes


def wc_fit_members(binary, tools_sha256, fit, *, candidate_wc=False):
    """Cross-check the local build result. This does not authenticate a receipt."""
    source = fit.get('source', {})
    expected_source = WC_CANDIDATE_SOURCE if candidate_wc else WC_SOURCE
    candidates = fit.get('candidates', {})
    wc = candidates.get('wc', {})
    stripped = wc.get('stripped', {})
    recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
    if (fit.get('provider_profile') != 'development-wc'
            or fit.get('tools_sha256') != tools_sha256
            or fit.get('builder_sha256') != _digest(recipe.read_bytes())
            or source.get('sha256') != expected_source or source.get('patches') != []
            or set(candidates) != {'wc'} or wc.get('effective_table') != 'APPLET(wc)'
            or wc.get('undefined_symbols') != [] or wc.get('syscall_instruction_sites') != 0
            or stripped.get('bytes') != len(binary) or stripped.get('sha256') != _digest(binary)):
        raise ValueError('wc does not match its standalone development build')
    if candidate_wc:
        lock = json.loads((ROOT.parent / 'userland/experiments/toybox-reference/candidate.lock.json').read_text())
        if source != lock or lock.get('sha256') != WC_CANDIDATE_SOURCE:
            raise ValueError('wc candidate source differs from the approved lock')
    return _wc_members(binary, tools_sha256, (ROOT / 'recipes/wc/LICENSE').read_bytes(),
                       candidate_wc=candidate_wc)


def _wc_members(binary, tools_sha256, notice, *, candidate_wc=False):
    """Measure the standalone target with its own development evidence."""
    _validate(binary, tools_sha256, 1572864)  # Application parser file ceiling.
    if _digest(notice) != WC_LICENSE:
        raise ValueError('wc license differs from the Toybox source')
    recipe = 'userland/experiments/package-hash-fit/build.py'
    version = '0.8.15' if candidate_wc else '0.8.14'
    source_hash = WC_CANDIDATE_SOURCE if candidate_wc else WC_SOURCE
    materials = 'candidate.lock.json' if candidate_wc else 'source.lock.json'
    archive = 'toybox_0.8.15+dfsg.orig.tar.xz' if candidate_wc else 'toybox-0.8.14.tar.gz'
    evidence = dict(record_type='build', repo_origin='https://github.com/gonz0w/Aether',
                    namespace='base', package_name='wc', version=version,
                    recipe_path=recipe, recipe_revision=_digest((ROOT.parent / recipe).read_bytes()),
                    source_hash_alg='sha256', source_hash=source_hash, manifest_hash='pending',
                    materials_ref='userland/experiments/toybox-reference/' + materials,
                    material_path=archive, sbom_ref='unavailable',
                    builder_label='development-wc', phase_label='package',
                    command_label='development-wc', provenance_confidence='advisory',
                    verification_result='warn', result_label='reproducible-build-success-not-proven')
    return _members('wc', version, binary, notice, evidence.items(), tools_sha256)


def _members(name, version, binary, license_bytes, evidence, tools_sha256):
    files = ((binary, f'usr/local/bin/{name}', '0755'),
             (license_bytes, f'usr/local/share/licenses/{name}/LICENSE', '0644'))
    manifest = ''.join(f'{_digest(raw)}\t{len(raw)}\t{path}\n'
                       for raw, path, _ in files).encode('ascii')
    evidence = [(key, 'sha256:' + _digest(manifest) if key == 'manifest_hash' else value)
                for key, value in evidence]
    build = ''.join(f'{key}={value}\n' for key, value in evidence).encode('ascii')
    record = (f'format\tpkg-state-v2\npackage\t{name}\t{version}\nbuild-record\t{_digest(build)}\n'
              + ''.join(f'evidence\t{key}\t{value}\n' for key, value in evidence)
              + ''.join(f'file\t{_digest(raw)}\t{len(raw)}\t{path}\t{mode}\n'
                        for raw, path, mode in files)).encode('ascii')
    modes = ''.join(f'{mode}\t{path}\n' for _, path, mode in files).encode('ascii')
    descriptor, target = native_metadata(record, modes, dict(evidence)['source_hash'], tools_sha256)
    return binary, license_bytes, descriptor, record, target, modes


def native_metadata(record, modes, source_hash, tools_sha256):
    target = (f'format=aether-native-target-v1\ntarget=x86_64-aether\n'
              f'runtime=aether-native-v1\nsource_sha256={source_hash}\n'
              f'tools_sha256={tools_sha256}\nmodes=recorded-0000-0777\n').encode('ascii')
    descriptor = (f'format=local-native-directory-v1\nrecord_sha256={_digest(record)}\n'
                  f'target_sha256={_digest(target)}\nmodes_sha256={_digest(modes)}\n'
                  f'dependencies_sha256={_digest(b"")}\n'
                  f'authenticity=not-proven\nservice_activation=unsupported\n').encode('ascii')
    return descriptor, target


def make_fit_members(binary, notice, tools_sha256, fit, sdk_fit):
    _validate(binary, tools_sha256, 320 * 1024)
    recipe = 'sys-init/scripts/build-development-make.py'
    revision = _digest((ROOT.parent / recipe).read_bytes())
    expected = dict(profile='development-make', version='4.4.1', source_sha256=MAKE_SOURCE,
                    license_sha256=MAKE_LICENSE, tools_sha256=tools_sha256, patches=[],
                    recipe_sha256=revision, elf_sha256=_digest(binary), elf_bytes=len(binary))
    if (any(fit.get(k) != v for k, v in expected.items())
            or len(notice) != 35151 or _digest(notice) != MAKE_LICENSE
            or any(not re.fullmatch('[0-9a-f]{64}', sdk_fit.get(k, ''))
                   or fit.get(k) != sdk_fit[k] for k in ('sdk_receipt_sha256', 'sdk_stage_sha256'))):
        raise ValueError('Make fit does not match the selected build')
    evidence = dict(record_type='build', repo_origin='https://github.com/gonz0w/Aether',
                    namespace='base', package_name='make', version='4.4.1',
                    recipe_path=recipe, recipe_revision=revision,
                    source_hash_alg='sha256', source_hash=MAKE_SOURCE, manifest_hash='pending',
                    materials_ref=recipe, material_path='make-4.4.1.tar.gz', sbom_ref='unavailable',
                    builder_label='development-make', phase_label='package',
                    command_label='development-make', provenance_confidence='advisory',
                    verification_result='warn', result_label='reproducible-build-success-not-proven')
    return _members('make', '4.4.1', binary, notice, evidence.items(), tools_sha256)


CC_SOURCE = 'd63c113bcdd657f51c8ee197a0b0a24203603313e19a52b5f678d40ab7f5df35'
CC_LICENSE = '512d2d21b6b3384ba64781abb0208a1b87740bc31e2df48e2b206ddb7e4d5779'


def cc_frame(compiler, notice, runner, tools_sha256, fit, sdk_fit):
    """Two sealed tools for the compiler image, separate from installable packages."""
    _validate(compiler, tools_sha256, 320 * 1024)
    _validate(runner, tools_sha256, 160 * 1024)
    sdk = sdk_fit['sdk_receipt_sha256']
    expected = dict(profile='development-cc', source_sha256=CC_SOURCE,
                    sdk_receipt_sha256=sdk, sdk_stage_sha256=sdk_fit['sdk_stage_sha256'],
                    tools_sha256=tools_sha256, compiler_sha256=_digest(compiler),
                    runner_sha256=_digest(runner))
    slot = fit.get('slot_offset')
    delta = fit.get('data_delta')
    if (_digest(notice) != CC_LICENSE or not re.fullmatch('[0-9a-f]{64}', sdk)
            or any(fit.get(k) != v for k, v in expected.items())
            or type(slot) is not int or not 64 <= slot <= len(runner) - 65536
            or type(delta) is not int or not 65536 <= delta <= 65535 * 16 or delta % 16):
        raise ValueError('unmatched compiler or runner fit')
    members = (compiler, notice, runner, struct.pack('<II', slot, delta),
               bytes.fromhex(CC_SOURCE), bytes.fromhex(sdk))
    return HEADER.pack(b'AEDEVCC4', *map(len, members)) + b''.join(members)


# Existing recipes/zlib/source.kv pin; #345 reuses its unmodified puff sources.
PUFF_ARCHIVE_SHA256 = 'bb329a0a2cd0274d05519d61c667c062e06990d72e125ee2dfa8de64f0119d16'
PUFF_ARCHIVE_BYTES = 1502830
PUFF_MEMBERS = (('puff.c', 37891), ('puff.h', 1415), ('pufftest.c', 4994))
PUFF_BYTES = 44300
PUFF_SHA256 = 'c88ebc77d60094f6a1bf0f2a80dfb4e87cc12afa86a3b0822331524e6c92a550'


def validate_puff_sources(raw):
    if len(raw) != PUFF_BYTES or _digest(raw) != PUFF_SHA256:
        raise ValueError('puff sources differ from the pinned unmodified bytes')


def _zlib_members(path, directory, selection):
    """Read only the selected regular members without extracting or fetching."""
    with path.open('rb') as source_archive:
        raw = source_archive.read(PUFF_ARCHIVE_BYTES + 1)
    if len(raw) != PUFF_ARCHIVE_BYTES or _digest(raw) != PUFF_ARCHIVE_SHA256:
        raise ValueError('expected the pinned zlib 1.3.2 archive')
    sources = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        members = archive.getmembers()
        for name, size in selection:
            selected = [member for member in members
                        if member.name == 'zlib-1.3.2/' + directory + name]
            if len(selected) != 1 or not selected[0].isreg() or selected[0].size != size:
                raise ValueError('expected exact regular zlib source members')
            with archive.extractfile(selected[0]) as source:
                sources.append(source.read(size + 1))
    return sources


def puff_sources(path):
    result = b''.join(_zlib_members(path, 'contrib/puff/', PUFF_MEMBERS))
    validate_puff_sources(result)
    return result


# Fixed, non-executable alternative to the puff suffix. Keep the same member
# order in the Owner's read-only /src view and the guest copy commands.
ZPIPE_UPSTREAM = (
    ('inflate.c', 52247), ('inftrees.c', 16672), ('inffast.c', 12982), ('adler32.c', 4964),
    ('inftrees.h', 3003), ('inflate.h', 6683), ('inffast.h', 422), ('inffixed.h', 5968),
)
ZPIPE_CONFIG = b'/* Aether port: select the checksum implementation. */\n#include "config.h"\n'
ZPIPE_RECIPE = (('zutil.h', 5537), ('config.h', 122), ('zpipe.c', 2776), ('Makefile', 514), ('LICENSE', 1331))
ZPIPE_MEMBERS = tuple((name, size + (len(ZPIPE_CONFIG) if name == 'adler32.c' else 0))
                      for name, size in ZPIPE_UPSTREAM) + ZPIPE_RECIPE
ZPIPE_BYTES = sum(size for _, size in ZPIPE_MEMBERS)
ZPIPE_SHA256 = '52c355f6e9bcc250f56b51d7233bd14004d0932b4c7575b018fa112c1a34ab8e'
ZPIPE_LIMIT = 1020 * 1024


def validate_zpipe_sources(raw):
    if len(raw) != ZPIPE_BYTES or _digest(raw) != ZPIPE_SHA256:
        raise ValueError('unexpected zpipe source set')


def zpipe_sources(path):
    members = _zlib_members(path, '', ZPIPE_UPSTREAM)
    sources = [ZPIPE_CONFIG + data if name == 'adler32.c' else data
               for (name, _), data in zip(ZPIPE_UPSTREAM, members, strict=True)]
    for name, size in ZPIPE_RECIPE:
        file = ROOT / 'recipes/zpipe-native' / name
        if file.is_symlink() or not file.is_file() or file.stat().st_size != size:
            raise ValueError('unexpected zpipe recipe member ' + name)
        sources.append(file.read_bytes())
    result = b''.join(sources)
    validate_zpipe_sources(result)
    return result


def pack_zpipe(prefix, archive):
    return _pack_sources(prefix, archive, zpipe_sources)


def pack_puff(prefix, archive):
    return _pack_sources(prefix, archive, puff_sources)


def _pack_sources(prefix, archive, read_sources):
    """Append a fixed source suffix after all four unchanged compiler frames."""
    rows = development_rows(prefix, True, cc=True)
    if sum(HEADER.size + sum(row[1:]) for row in rows) != len(prefix):
        raise ValueError('source suffix is already present')
    result = prefix + read_sources(archive)
    development_rows(result, True, cc=True)
    return result


def pack_make(prefix, binary, notice, tools_sha256, fit, sdk_fit, *, cc=False):
    """Extend only the opt-in image. The original packer owns the prefix."""
    members = make_fit_members(binary, notice, tools_sha256, fit, sdk_fit)
    result = prefix + HEADER.pack(b'AEDEVMA1', *map(len, members)) + b''.join(members)
    development_rows(result, True, cc=cc)
    return result


def development_rows(raw, make, *, cc=False):
    """Validate the exact selected row shapes before building the outer image."""
    selection = [(b'AEDEV001', 1286, 48), (b'AEDEVWC1', 666, 100), (b'AEDEVGC1', 18652, 196)]
    if cc:
        if not make:
            raise ValueError('compiler requires Make')
        selection[2] = (b'AEDEVCC4', 26428, 480)
    if make:
        selection.append((b'AEDEVMA1', 35151, 352))
    if len(raw) > (ZPIPE_LIMIT if cc else (768 if make else 344) * 1024):
        raise ValueError('development reference overflow')
    rows = []
    at = 0
    for tag, notice, limit in selection:
        if len(raw) - at < HEADER.size:
            raise ValueError('missing development frame')
        fields = HEADER.unpack_from(raw, at)
        end = at + HEADER.size + sum(fields[1:])
        if (fields[0] != tag or fields[2] != notice or not all(fields[1:])
                or any(raw[at + 32:at + HEADER.size]) or end > len(raw)
                or end - at > limit * 1024
                or not 64 <= fields[1] <= (320 if tag in (b'AEDEVMA1', b'AEDEVCC4') else 176) * 1024):
            raise ValueError('invalid development frame')
        if tag == b'AEDEVCC4':
            if fields[4:] != (8, 32, 32) or not 65536 <= fields[3] <= 160 * 1024:
                raise ValueError('invalid compiler frame')
            start = at + HEADER.size + fields[1]
            runner = start + notice
            slot, delta = struct.unpack_from('<II', raw, end - 72)
            if (_digest(raw[start:runner]) != CC_LICENSE or raw[end - 64:end - 32].hex() != CC_SOURCE
                    or not 64 <= slot <= fields[3] - 65536
                    or not 65536 <= delta <= 65535 * 16 or delta % 16
                    or any(raw[runner + slot:runner + slot + 65536])):
                raise ValueError('invalid compiler source, license or runner slot')
        rows.append(fields)
        at = end
    if cc and len(raw) - at == ZPIPE_BYTES:
        validate_zpipe_sources(raw[at:])
    elif cc and len(raw) > 960 * 1024:
        raise ValueError('development reference overflow')
    elif at != len(raw):
        if not cc:
            raise ValueError('trailing development data')
        validate_puff_sources(raw[at:])
    return tuple(rows)
