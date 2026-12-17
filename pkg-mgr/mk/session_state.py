# SPDX-License-Identifier: BSD-2-Clause
"""Register and verify one selected ABI24 runtime in a private package root."""
import hashlib
import itertools
from pathlib import Path
import re
import stat

REPO = Path(__file__).resolve().parents[1]
NAME = 'aether-session-runtime'
VERSION = '0.1+abi24'
SDK_RECORD = '80c4d2b88770fbd960a8789fe2259edc2d4d0d30be2a3e19dc8cff299700d56e'
SDK_DESCRIPTOR = 'f26817a7371bf61a6dca40c8d51ad4267e4f25a75bcf77a1776629a60cb9a6dc'
SDK_TARGET = '1b9c2fedc9cebba0785c4f4ec5157abaf580e886eae3cb8f809375a70062ab8e'
METADATA = Path('usr/local/share/pkg-mgr') / NAME
ARTIFACT = Path('usr/local/lib') / NAME / 'parent-runtime.o'
RECIPE_PATH = 'mk/session_package.py'
VERIFY_IDS = itertools.count(1)


def digest(path):
    path = Path(path)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or path.absolute() != path.resolve(strict=True)):
        raise ValueError('expected an unlinked regular input')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def checked_work(work):
    work = Path(work)
    if (not work.is_absolute() or work != work.resolve(strict=True)
            or REPO / 'work' not in work.parents or not work.is_dir()):
        raise ValueError('work must be a physical directory below pkg-mgr/work')
    return work


def sdk_identity(root):
    if digest(root / 'state/packages/aether-musl-sdk.tsv') != SDK_RECORD:
        raise ValueError('SDK record differs from the selected identity')


def binding(stage):
    return ('format=sdk-static-binding-v1\n'
            'sdk_package=aether-musl-sdk\n'
            f'sdk_record_sha256={SDK_RECORD}\n'
            f'input_receipt_path={METADATA}/inputs.json\n'
            f'input_receipt_sha256={digest(stage / METADATA / "inputs.json")}\n'
            f'artifact_path={ARTIFACT}\n'
            f'artifact_sha256={digest(stage / ARTIFACT)}\n').encode('ascii')


def init_sdk(work, bundle, run):
    """Import the independently selected SDK into a fresh 0700 private root."""
    work = checked_work(work)
    root = work / 'root'
    root.mkdir(mode=0o700)
    run('sdk-init-root', ['/usr/bin/make', '-s', '-f', 'mk/pkg.mk', f'ROOT={root}', 'init-root'])
    run('sdk-init-state', ['/bin/sh', 'mk/state.sh', 'init', root])
    run('sdk-import', ['/bin/sh', 'mk/binary.sh', 'sdk-import', root,
                       Path(bundle), SDK_DESCRIPTOR, SDK_TARGET])
    sdk_identity(root)
    run('sdk-verify', ['/bin/sh', 'mk/state.sh', 'verify', root])
    return root


def verify(root, pin, run):
    """Validate registered bytes and SDK binding before consuming the stage."""
    root = Path(root)
    checked_work(root.parent)
    if root != root.parent / 'root' or root != root.resolve(strict=True):
        raise ValueError('expected the selected private root')
    sdk_identity(root)
    if (not re.fullmatch('[0-9a-f]{64}', pin)
            or digest(root / 'state/packages' / (NAME + '.tsv')) != pin):
        raise ValueError('runtime record differs from the selected identity')
    label = f'state-verify-{next(VERIFY_IDS)}'
    run(label, ['/bin/sh', 'mk/state.sh', 'verify', root])
    dependencies = run(label + '-deps', ['/bin/sh', 'mk/state.sh', 'deps', root, NAME])
    if dependencies != b'aether-musl-sdk\n':
        raise ValueError('runtime dependency differs from the selected SDK')
    stage = root / 'stage' / NAME
    path = stage / METADATA / 'sdk-binding.kv'
    digest(path)
    if path.read_bytes() != binding(stage):
        raise ValueError('runtime has a stale or malformed SDK binding')
    # Detect drift across the helper calls on these caller-quiesced roots.
    sdk_identity(root)
    if digest(root / 'state/packages' / (NAME + '.tsv')) != pin:
        raise ValueError('runtime record changed during verification')


def register(work, run):
    """Register the already built stage with explicit advisory provenance."""
    work = checked_work(work)
    root = work / 'root'
    sdk_identity(root)
    stage = root / 'stage' / NAME
    record = root / 'state/packages' / (NAME + '.tsv')
    if record.exists() or record.is_symlink():
        raise ValueError('runtime package already registered')
    evidence = work / 'state-evidence'
    evidence.mkdir(mode=0o700)
    material = work / 'candidate.tar.gz'
    source_hash = digest(material)
    meta = stage / METADATA
    data = binding(stage)
    with (meta / 'sdk-binding.kv').open('xb') as output:
        output.write(data)
    manifest = evidence / 'manifest.tsv'
    run('state-manifest', ['/bin/sh', 'mk/verify-metadata.sh', 'manifest', stage, manifest])
    source = evidence / 'source.kv'
    sbom = evidence / 'advisory.spdx'
    reference = lambda path: str(path.relative_to(REPO))
    source.write_text('record_type=source\n'
                      f'source_uri=file:{reference(material)}\n'
                      'source_kind=local-file\nsource_hash_alg=sha256\n'
                      f'source_hash={source_hash}\nsource_size={material.stat().st_size}\n'
                      'verification_result=defer\nresult_label=source-authenticity-not-proven\n')
    sbom.write_text('SPDXVersion: SPDX-2.3\nDataLicense: CC0-1.0\n'
                    'SPDXID: SPDXRef-DOCUMENT\nDocumentName: session-runtime-advisory\n'
                    'DocumentNamespace: https://aether.invalid/session-runtime/advisory\n'
                    'Creator: Tool: aether-session-package\nCreated: 1970-01-01T00:00:00Z\n\n'
                    f'PackageName: {NAME}\nSPDXID: SPDXRef-Package-session-runtime\n'
                    f'PackageVersion: {VERSION}\nPackageDownloadLocation: NOASSERTION\n'
                    'FilesAnalyzed: false\nPackageLicenseConcluded: NOASSERTION\n'
                    'PackageLicenseDeclared: NOASSERTION\nPackageCopyrightText: NOASSERTION\n'
                    'Relationship: SPDXRef-DOCUMENT DESCRIBES SPDXRef-Package-session-runtime\n')
    entries = dict(record_type='build', repo_origin='file:aether-session-runtime-capture',
                   namespace='bounded-session', package_name=NAME, version=VERSION,
                   recipe_path=RECIPE_PATH, recipe_revision='sha256:' + digest(REPO / RECIPE_PATH),
                   source_hash_alg='sha256', source_hash=source_hash,
                   manifest_ref=reference(manifest), materials_ref=reference(source),
                   material_path=reference(material), sbom_ref=reference(sbom),
                   builder_label='local-session-package', phase_label='register',
                   command_label='session-package', provenance_confidence='advisory',
                   verification_result='warn', result_label='reproducible-build-success-not-proven')
    build_input = evidence / 'input.kv'
    build_input.write_text(''.join(f'{key}={value}\n' for key, value in entries.items()))
    build = evidence / 'build.kv'
    run('state-build-record', ['/bin/sh', 'mk/verify-metadata.sh', 'build-record', build_input, build])
    dependencies = evidence / 'dependencies'
    dependencies.write_bytes(b'aether-musl-sdk\n')
    run('state-register', ['/bin/sh', 'mk/state.sh', 'register', root, manifest, build, dependencies])
    pin = digest(record)
    verify(root, pin, run)
    return pin
