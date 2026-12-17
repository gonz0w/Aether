# SPDX-License-Identifier: BSD-2-Clause
"""Compile and consume the selected ABI24 session package using explicit inputs."""
import hashlib
import json
from pathlib import Path
import stat

PROFILE = 'AENMX009/ABI24'
RECIPE_SHA256 = '3a74885c27b99fb9ab3d2b0f2f7056e0aa19283fe4303ab5423403188a16858f'
SEAL_SHA256 = '2c15d39bdf109497796b19f3006d7276812b156b36b17ed95c71d9e39e3e6eef'
ELF_SHA256 = {
    'parent': 'd4f0ecc84ad549f353de9d47dccc75bb38ee04f8d1d9f07366cb20204e4a335b',
    'helper': 'e0e0e368bb3be266b060ea3af7586d45922991a598b22b99fbf6016ce22599ed',
}
RUNTIME = {
    'parent-runtime-compile': 'parent-runtime.o',
    'helper-runtime-compile': 'helper-runtime.o',
    'memory-compile': 'memory.o',
    'fork-compile': 'public-fork/fork.o',
    '_Fork-compile': 'public-fork/_Fork.o',
    'rebind-compile': 'public-fork/rebind.o',
    'waitpid-compile': 'public-fork/waitpid.o',
    'wait3-compile': 'public-fork/wait3.o',
    'wait4-compile': 'public-fork/wait4.o',
}
APPLICATION = ('parent-application-compile', 'helper-application-compile',
               'serial-session-helper-body-compile')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def directory(path, *, empty=False):
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError('expected a canonical absolute directory')
    if empty and any(path.iterdir()):
        raise ValueError('output directory is occupied')
    return path


def inventory(root):
    result = {}
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('expected unlinked regular input: ' + str(path))
        result[path.relative_to(root).as_posix()] = sha(path)
    return result


def inputs(source, sdk):
    source, sdk = directory(source), directory(sdk)
    if source == sdk or source in sdk.parents or sdk in source.parents:
        raise ValueError('source and SDK must be separate')
    if sha(source / 'SHA256SUMS') != SEAL_SHA256:
        raise ValueError('source manifest mismatch')
    if sha(source / 'recipe.json') != RECIPE_SHA256:
        raise ValueError('recipe mismatch')
    selected = {}
    for line in (source / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        if name in selected or name.startswith('/') or any(p in ('', '.', '..') for p in name.split('/')):
            raise ValueError('invalid source manifest member')
        selected[name] = digest
    source_files = {k: v for k, v in inventory(source).items() if k != 'SHA256SUMS'}
    sdk_files = inventory(sdk)
    expected_sdk = {k.removeprefix('sdk/stage/usr/'): v for k, v in selected.items()
                    if k.startswith('sdk/stage/usr/')}
    expected_source = {k: v for k, v in selected.items() if not k.startswith('sdk/stage/usr/')}
    if source_files != expected_source or sdk_files != expected_sdk:
        raise ValueError('source or SDK inventory mismatch')
    recipe = json.loads((source / 'recipe.json').read_bytes())
    if recipe['schema'] != 'aether-session-offline-rebuild-v1' or recipe['profile'] != PROFILE:
        raise ValueError('unsupported session recipe profile')
    # Only these tools are called by the selected compile/link commands. The
    # historical recipe also lists tools such as Make that no command invokes.
    tools = {}
    for name in ('clang', 'lld'):
        tool = recipe['tools'][name]
        path = Path(tool['path'])
        if not path.is_absolute() or sha(path.resolve(strict=True)) != tool['sha256']:
            raise ValueError('selected tool mismatch: ' + name)
        tools[name] = dict(path=str(path), resolved_path=str(path.resolve()), sha256=tool['sha256'])
    return recipe, dict(profile=PROFILE, recipe_sha256=RECIPE_SHA256,
                        seal_sha256=SEAL_SHA256, sources=source_files,
                        sdk=sdk_files, tools=tools)


def disjoint(paths):
    for i, left in enumerate(paths):
        for right in paths[i + 1:]:
            if left == right or left in right.parents or right in left.parents:
                raise ValueError('input and output directories overlap')


def command(step, source, sdk, runtime, output):
    def expand(arg):
        for name in RUNTIME.values():
            if arg == '@output/' + name:
                return str(runtime / name)
        return (arg.replace('@bundle/sdk/stage/usr', str(sdk))
                .replace('@bundle', str(source)).replace('@output', str(output)))
    return [expand(arg) for arg in step['argv']]


def build(source, sdk, objects, run):
    source, sdk = directory(source), directory(sdk)
    objects = directory(objects, empty=True)
    disjoint((source, sdk, objects))
    recipe, selected = inputs(source, sdk)
    (objects / 'public-fork').mkdir()
    commands = []
    for step in recipe['commands']:
        if step['name'] in RUNTIME:
            argv = command(step, source, sdk, objects, objects)
            run('runtime-' + step['name'], argv)
            commands.append(dict(name=step['name'], argv=argv))
    files = inventory(objects)
    if set(files) != set(RUNTIME.values()) or len(commands) != len(RUNTIME):
        raise ValueError('runtime object inventory mismatch')
    if inputs(source, sdk)[1] != selected:
        raise ValueError('inputs changed during runtime build')
    return dict(schema='aether-session-package-build-v1', inputs=selected,
                objects=files, commands=commands)


def link(source, sdk, objects, output, build_receipt, run):
    source, sdk, objects = directory(source), directory(sdk), directory(objects)
    output = directory(output, empty=True)
    disjoint((source, sdk, objects, output))
    recipe, selected = inputs(source, sdk)
    files = inventory(objects)
    if (build_receipt.get('schema') != 'aether-session-package-build-v1'
            or build_receipt.get('inputs') != selected
            or set(files) != set(RUNTIME.values())
            or build_receipt.get('objects') != files):
        raise ValueError('stale or incomplete runtime package receipt')
    commands, components = [], {}
    for step in recipe['commands']:
        name = step['name']
        if name not in APPLICATION and not name.endswith('-link'):
            continue
        argv = command(step, source, sdk, objects, output)
        if name.endswith('-link'):
            variant = name.removesuffix('-link')
            linked = [Path(arg) for arg in argv if arg.endswith(('.o', '.a'))]
            # Recipe pin fixes order and roles, including application and dash.
            if len(linked) != len(set(linked)) or any(not p.is_file() or p.is_symlink() for p in linked):
                raise ValueError('missing or duplicate link component')
            if inventory(objects) != files:
                raise ValueError('runtime package changed before link')
            components[variant] = [dict(path=str(p), sha256=sha(p)) for p in linked]
        run('consumer-' + name, argv)
        commands.append(dict(name=name, argv=argv))
    elfs = {variant: sha(output / (variant + '.elf')) for variant in ELF_SHA256}
    if elfs != ELF_SHA256:
        raise ValueError('consumer ELF differs from selected ABI24 artifact')
    if inputs(source, sdk)[1] != selected or inventory(objects) != files:
        raise ValueError('inputs changed during consumer link')
    return dict(schema='aether-session-package-consumer-v1', inputs=selected,
                objects=files, components=components, commands=commands, elfs=elfs)
