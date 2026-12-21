# SPDX-License-Identifier: BSD-2-Clause
"""Compile the actual AF07 filesystem client and supervisor loader offline."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'userland/experiments/filesystem-service'
FLAGS = ['--edition=2021', '-Cpanic=abort', '-Copt-level=z',
         '-Ccodegen-units=1', '-Crelocation-model=static']
FEATURES = 'namespace lifetimes mixed wait bulk runtime activation names directories metadata'.split()


def build(work, native=True):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    compiler = subprocess.check_output(
        ['rustup', 'which', '--toolchain', '1.98.0', 'rustc'], text=True,
        timeout=10).strip()
    flags = (FLAGS if native else ['--edition=2021', '-Copt-level=z']) + [
        '--cfg=fs_' + name for name in FEATURES]
    if native:
        flags += ['--target=x86_64-unknown-none']
    modules = [
        ('filesystem_metadata', SOURCE / 'metadata-lib.rs', []),
        ('filesystem_policy', SOURCE / 'owner.rs', ['filesystem_metadata']),
        ('filesystem_service', SOURCE / 'service.rs', ['filesystem_policy']),
        ('filesystem_client', SOURCE / 'client.rs', ['filesystem_service']),
    ]
    for name, source, imports in modules:
        command = [compiler, *flags, '--crate-name=' + name, '--crate-type=rlib',
                   str(source), '-Ldependency=' + str(work)]
        for dependency in imports:
            command += ['--extern', dependency + '=' + str(work / ('lib' + dependency + '.rlib'))]
        subprocess.run(command + ['-o', str(work / ('lib' + name + '.rlib'))],
                       check=True, timeout=90)
    if not native:
        return compiler, flags
    result = work / 'file_loader.a'
    subprocess.run([compiler, *flags, '--crate-name=desktop_file_loader',
                    '--crate-type=staticlib', '-Clto=true',
                    str(Path(__file__).with_name('file_loader.rs')),
                    '-Ldependency=' + str(work),
                    '--extern', 'filesystem_client=' + str(work / 'libfilesystem_client.rlib'),
                    '--extern', 'filesystem_service=' + str(work / 'libfilesystem_service.rlib'),
                    '-o', str(result)], check=True, timeout=90)
    return result


def check(work):
    """Exercise the actual client and loader plus three refusal omissions."""
    work = Path(work)
    compiler, flags = build(work, native=False)
    test = Path(__file__).with_name('file_loader_tests.rs')
    loader = ROOT / 'sys-init/prototypes/native-filesystem-session/desktop_file.rs'
    source = loader.read_text()
    variants = [
        ('actual', source, 0),
        ('no-revoke', source.replace('kernel.revoke(grant)', '0'), 1),
        ('no-seal-validation', source.replace('success(kernel.seal(grant))?;', ''), 1),
        ('no-size-check', source.replace(
            'entry.kind != Kind::File || entry.size == 0 || entry.size > IMAGE_LIMIT',
            'false'), 1),
    ]
    for name, selected, expected in variants:
        directory = work / name
        directory.mkdir()
        module = directory / 'loader.rs'
        module.write_text(selected)
        root = directory / 'tests.rs'
        root.write_text(test.read_text().replace(
            '../../sys-init/prototypes/native-filesystem-session/desktop_file.rs',
            str(module.resolve())))
        executable = directory / 'tests'
        subprocess.run([compiler, *flags, '--test', str(root),
                        '-Ldependency=' + str(work),
                        '--extern', 'filesystem_client=' + str(work / 'libfilesystem_client.rlib'),
                        '--extern', 'filesystem_service=' + str(work / 'libfilesystem_service.rlib'),
                        '-o', str(executable)], check=True, timeout=90)
        result = subprocess.run([str(executable)], capture_output=True, text=True,
                                timeout=30)
        (directory / 'result.log').write_text(result.stdout + result.stderr)
        if result.returncode != (0 if expected == 0 else 101):
            raise RuntimeError(name + ' unexpected outcome')
        print(name + ' passed' if expected == 0 else name + ' rejected')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.check:
        check(args.work.resolve())
    else:
        print(build(args.work.resolve()))
