# SPDX-License-Identifier: BSD-2-Clause
"""Stage pinned local desktop artifacts through pkg-mgr's private state boundary."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess

PKG = Path(__file__).resolve().parents[1]
MANAGER_ARGV = 'usr/local/share/fvwm3/aether-visible-manager.argv'
DECORATIONS = 'usr/local/share/fvwm3/aether-decorations.fvwm'
VISIBLE_ARGV_V1 = (b'/usr/local/bin/fvwm3\n-d\n:0\n-c\n'
                   b'ModulePath /usr/local/libexec/fvwm3/1.1.6\n-c\n'
                   b'Style * TileCascadePlacement, ClickToFocus\n')
VISIBLE_ARGV_V2 = (VISIBLE_ARGV_V1 +
                   b'-c\nRead /usr/local/share/fvwm3/aether-decorations.fvwm\n')
SLATE_PINS = {
    'installed/aether-slate-manager.argv': '77b3385079ceec9a9e2b2e9562597bbc62fcaf11f3694f258d5578f26fde1bfd',
    'installed/aether-decorations.fvwm': '428410f40b3e999109386ee14a99e93e8f273718fa4a1206d7adfbd81b5dfac3',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def regular(path):
    path = path.absolute()
    for parent in [path, *path.parents]:
        require(not parent.is_symlink(), f"symlink input {parent}")
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"non-private regular input {path}")
    require(info.st_size <= 128 * 1024 * 1024, 'input exceeds 128 MiB')
    return path.read_bytes()


def sha(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def relative(value):
    require(isinstance(value, str) and re.fullmatch('[A-Za-z0-9._+/-]+', value), 'invalid relative path')
    require(not value.startswith('/') and all(x not in ('', '.', '..') for x in value.split('/')), 'unsafe relative path')
    return PurePosixPath(value)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._+-]*', value), 'invalid package identity')
    return value


def load(path, expected):
    require(sha(expected), 'invalid trusted digest')
    data = regular(path)
    require(len(data) <= 4 * 1024 * 1024, 'JSON input exceeds 4 MiB')
    require(digest(data) == expected, f"digest mismatch {path}")
    def unique(items):
        result = {}
        for key, value in items:
            require(key not in result, 'duplicate JSON key')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=unique), data


def manager_launch_inputs(packages, owners, receipt):
    """Select one exact manager-owned launch input set for installed sessions."""
    if 'usr/libexec/aether/aether-display' not in owners:
        require(MANAGER_ARGV not in owners and DECORATIONS not in owners,
                'unexpected manager launch input')
        return {}
    manager = owners.get('usr/local/bin/fvwm3')
    require(manager is not None and owners.get(MANAGER_ARGV) == manager,
            'missing manager launch input')
    items = {item['path']: item for item in packages[manager]['files']}
    item = items[MANAGER_ARGV]
    slate = item['input'] == 'installed/aether-slate-manager.argv'
    expected = {MANAGER_ARGV: 'installed/aether-slate-manager.argv' if slate
                else 'installed/aether-visible-manager.argv'}
    if slate:
        expected[DECORATIONS] = 'installed/aether-decorations.fvwm'
    else:
        require(DECORATIONS not in owners, 'unpaired manager decorations')
    for path, source in expected.items():
        require(owners.get(path) == manager and path in items and
                items[path]['input'] == source and items[path]['mode'] == '0644',
                'invalid manager launch input')
        pin = SLATE_PINS[source] if slate else digest(VISIBLE_ARGV_V1)
        require(receipt['files'][source] == pin, 'manager launch input pin mismatch')
    launch_sources = {'installed/aether-visible-manager.argv', *SLATE_PINS}
    actual = {(item['input'], item['path']) for package in packages.values()
              for item in package['files'] if item['input'] in launch_sources}
    require(actual == {(source, path) for path, source in expected.items()},
            'unexpected manager launch input')
    return {source: path for path, source in expected.items()}


def visible_manager_arguments(files):
    """Use the verified package's literal v1 or Slate v2 launch record."""
    mode, argv = files[MANAGER_ARGV]
    slate = DECORATIONS in files
    require(mode == 0o644 and argv == (VISIBLE_ARGV_V2 if slate else VISIBLE_ARGV_V1),
            'invalid packaged manager arguments')
    if slate:
        mode, data = files[DECORATIONS]
        require(mode == 0o644 and digest(data) == SLATE_PINS['installed/aether-decorations.fvwm'],
                'invalid packaged manager decorations')
    return argv


def plan(manifest, receipt):
    require(manifest.get('schema') == 'aether-desktop-development-v1', 'manifest schema')
    require(receipt.get('schema') == 'aether-desktop-payloads-v1', 'receipt schema')
    packages = manifest.get('packages')
    require(isinstance(packages, list) and 0 < len(packages) <= 64, 'package count')
    selected, owners, inputs = {}, {}, set()
    for package in packages:
        require(isinstance(package, dict), 'package object')
        name = identifier(package.get('name'))
        identifier(package.get('version'))
        require(name not in selected, 'duplicate package')
        dependencies = package.get('depends')
        require(isinstance(dependencies, list) and len(dependencies) == len(set(dependencies)), 'dependencies')
        for dependency in dependencies:
            identifier(dependency)
        require(name not in dependencies, 'self dependency')
        files = package.get('files')
        require(isinstance(files, list) and 0 < len(files) <= 4096, 'file count')
        for item in files:
            relative(item['input'])
            path = str(relative(item['path']))
            require(item.get('mode') in ('0644', '0755'), 'unsupported mode')
            require(path not in owners, 'conflicting path ownership')
            owners[path] = name
            inputs.add(item['input'])
        selected[name] = package
    for path in owners:
        require(all(str(parent) not in owners for parent in PurePosixPath(path).parents if str(parent) != '.'), 'file-directory conflict')
    require(isinstance(receipt.get('files'), dict) and set(receipt['files']) == inputs, 'payload omissions or extras')
    require(all(sha(h) for h in receipt['files'].values()), 'payload digest format')
    ordered, visiting = [], set()
    def visit(name):
        require(name in selected, 'missing dependency')
        require(name not in visiting, 'dependency cycle')
        if name in ordered:
            return
        visiting.add(name)
        for dependency in selected[name]['depends']:
            visit(dependency)
        visiting.remove(name)
        ordered.append(name)
    for name in selected:
        visit(name)
    if manifest.get('launch_abi') == 'aether-installed-af-unix-v1':
        manager_launch_inputs(selected, owners, receipt)
    return selected, ordered, owners


def run(*args):
    env = {key: os.environ[key] for key in ('PATH', 'HOME', 'TMPDIR') if key in os.environ}
    env['LC_ALL'] = 'C'
    result = subprocess.run([str(x) for x in args], cwd=PKG, capture_output=True, text=True, timeout=180,
                            env=env)
    require(len(result.stdout) + len(result.stderr) <= 4 * 1024 * 1024, 'excess command output')
    require(result.returncode == 0, result.stdout + result.stderr)
    return result.stdout


def stage(manifest_path, manifest_sha, receipt_path, receipt_sha, bundle, root):
    manifest, manifest_bytes = load(manifest_path, manifest_sha)
    receipt, receipt_bytes = load(receipt_path, receipt_sha)
    require(receipt.get('manifest_sha256') == manifest_sha, 'receipt binds different manifest')
    packages, ordered, expected_owners = plan(manifest, receipt)
    bundle = bundle.absolute()
    payloads = {}
    for name, expected in receipt['files'].items():
        data = regular(bundle / str(relative(name)))
        require(digest(data) == expected, f"payload mismatch {name}")
        payloads[name] = data
        require(sum(map(len, payloads.values())) <= 128 * 1024 * 1024, 'bundle exceeds 128 MiB')
    root = root.absolute()
    require(not root.exists() and not root.is_symlink(), 'output root must be fresh')
    require(root.parent.is_dir(), 'output parent missing')
    for parent in root.parents:
        require(not parent.is_symlink(), 'output parent symlink')
    root.mkdir(mode=0o700)
    try:
        run('make', '-s', '-f', 'mk/pkg.mk', 'ROOT=' + str(root), 'init-root')
        run('sh', PKG / 'mk/state.sh', 'init', root)
        evidence = root / 'desktop-evidence'
        evidence.mkdir()
        (evidence / 'origins.json').write_bytes(manifest_bytes)
        (evidence / 'payloads.json').write_bytes(receipt_bytes)
        recipe_hash = digest(Path(__file__).read_bytes())
        for name in ordered:
            package = packages[name]
            directory = root / 'stage' / name
            directory.mkdir(parents=True)
            for item in package['files']:
                target = directory / item['path']
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payloads[item['input']])
                target.chmod(int(item['mode'], 8))
            package_evidence = evidence / name
            package_evidence.mkdir()
            file_manifest = package_evidence / 'manifest.tsv'
            run('sh', PKG / 'mk/verify-metadata.sh', 'manifest', directory, file_manifest)
            # Existing state schema labels are deliberately advisory. The source
            # hash identifies the local prebuilt inventory, never upstream code.
            fields = dict(record_type='build', repo_origin='local-prebuilt', namespace='origins-development',
                          package_name=name, version=package['version'], recipe_path='tools/desktop-development.py',
                          recipe_revision=recipe_hash, source_hash_alg='sha256', source_hash=receipt_sha,
                          manifest_hash='sha256:' + digest(file_manifest.read_bytes()),
                          materials_ref='desktop-evidence/payloads.json', material_path='local-prebuilt-bundle',
                          sbom_ref='not-generated', builder_label='host-development-stager', phase_label='stage-only',
                          command_label='desktop-development', provenance_confidence='advisory', verification_result='warn',
                          result_label='reproducible-build-success-not-proven')
            build = package_evidence / 'build.kv'
            build.write_text(''.join(f'{key}={value}\n' for key, value in fields.items()))
            dependencies = package_evidence / 'dependencies'
            dependencies.write_text(''.join(x + '\n' for x in sorted(package['depends'])))
            run('sh', PKG / 'mk/state.sh', 'register', root, file_manifest, build, dependencies)
            actual = run('sh', PKG / 'mk/state.sh', 'deps', root, name).splitlines()
            require(actual == sorted(package['depends']), 'registered dependency mismatch')
        run('sh', PKG / 'mk/state.sh', 'verify', root)
        actual = run('sh', PKG / 'mk/state.sh', 'owners', root)
        require(actual.splitlines() == sorted(f'{path}\t{name}' for path, name in expected_owners.items()), 'registered ownership mismatch')
        report = dict(schema='aether-desktop-staging-v1', manifest_sha256=manifest_sha,
                      payload_receipt_sha256=receipt_sha, packages=ordered, files=len(expected_owners),
                      scope='private staged files and advisory records only')
        (evidence / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
        return report
    except BaseException:
        # This invocation exclusively created the fresh root and owns its output.
        shutil.rmtree(root)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--payload-receipt', type=Path, required=True)
    parser.add_argument('--payload-sha256', required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(stage(args.manifest, args.manifest_sha256, args.payload_receipt,
                           args.payload_sha256, args.bundle, args.root), indent=2))


# Installed ABI paths deliberately exclude the private diskless executables.
PROGRAMS = {
    'manager': 'usr/local/bin/fvwm3',
    'module': 'usr/local/libexec/fvwm3/1.1.6/FvwmMFL',
    'xserver': 'usr/libexec/aether/Xvfb',
    'goclient': 'usr/libexec/aether/go-command-client',
}

VISIBLE_PROGRAMS = {
    'display': 'usr/libexec/aether/aether-display',
    'terminal': 'usr/local/bin/aether-terminal',
}


def program_paths(paths):
    """Both visible executables are required together in the pinned selection."""
    extra = set(VISIBLE_PROGRAMS.values())
    if extra.intersection(paths):
        require(extra.issubset(paths), 'incomplete visible desktop')
        require(PROGRAMS['goclient'] not in paths, 'obsolete command probe in visible desktop')
        return PROGRAMS | {'goclient': 'usr/local/bin/FvwmCommand'} | VISIBLE_PROGRAMS
    return PROGRAMS


def installed_programs(root, manifest_sha, receipt_sha):
    """Capture verified package bytes once for both seed and cold Owner."""
    evidence = root / 'desktop-evidence'
    manifest, _ = load(evidence / 'origins.json', manifest_sha)
    receipt, _ = load(evidence / 'payloads.json', receipt_sha)
    require(receipt.get('manifest_sha256') == manifest_sha, 'wrong Origins selection')
    require(manifest.get('launch_abi') == 'aether-installed-af-unix-v1',
            'installed desktop ABI required')
    packages, _, owners = plan(manifest, receipt)
    paths = program_paths(owners)
    require(set(paths.values()) <= owners.keys(), 'missing installed desktop program')
    manager_launch_inputs(packages, owners, receipt)
    run('sh', PKG / 'mk/state.sh', 'verify', root)
    actual = run('sh', PKG / 'mk/state.sh', 'owners', root)
    require(actual.splitlines() == sorted(f'{p}\t{n}' for p, n in owners.items()),
            'installed ownership mismatch')
    result = {}
    for role, path in paths.items():
        name = owners[path]
        item = next(f for f in packages[name]['files'] if f['path'] == path)
        selected = root / 'stage' / name / path
        require(item['mode'] == '0755' and selected.stat().st_mode & 0o7777 == 0o755,
                'not executable ' + role)
        require(0 < selected.stat().st_size <= 5 * 1024**2, 'image budget ' + role)
        data = regular(selected)
        require(data.startswith(b'\x7fELF\x02\x01\x01') and data[18:20] == b'\x3e\0'
                and len(data) <= 5 * 1024**2 and digest(data) == receipt['files'][item['input']],
                'wrong installed bytes ' + role)
        require(data not in result.values(), 'duplicate desktop executable')
        result[role] = data
    return result
