# SPDX-License-Identifier: BSD-2-Clause
"""Actual engine policy and ACL host controls for bounded rescue directories.

The backend in Rust is an effect-counting fixture. Native transactions and cold
persistence require the separate reviewed QEMU workflow.
"""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'userland/experiments/filesystem-service'


def tool(name):
    record = json.loads((ROOT / '.deps/source-tools.json').read_bytes())['tools'][name]
    path = Path(record['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest() != record['sha256']:
        raise ValueError('changed pinned tool ' + name)
    return path


def run(arguments):
    result = subprocess.run(list(map(str, arguments)), cwd=ROOT, timeout=90,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise AssertionError(result.stdout.decode(errors='replace'))
    return result.stdout


class RescueDirectoryEngine(unittest.TestCase):
    def test_engine_directory_scope_modes_and_compatibility(self):
        rust = tool('rustc')
        builder = runpy.run_path(str(SOURCE / 'home_engine_build.py'))
        profile = builder['select_profile'](False, False, False, False, False, 0,
                                            development=True)
        with tempfile.TemporaryDirectory(prefix='rescue-directory-', dir=ROOT / 'userland/build') as folder:
            work = Path(folder)
            flags = [rust, '--edition=2024', '-Dwarnings', '-Dunsafe_op_in_unsafe_fn']
            metadata = work / 'libfilesystem_metadata.rlib'
            run([*flags, '--crate-type=rlib', '--crate-name', 'filesystem_metadata',
                 SOURCE / 'metadata-lib.rs', '-o', metadata])
            for label, extras in [('move', ['native_rescue_dirs', 'native_rescue_backup', 'native_rescue_select', 'native_rescue_move']),
                                  ('select', ['native_rescue_dirs', 'native_rescue_backup', 'native_rescue_select']),
                                  ('backup', ['native_rescue_dirs', 'native_rescue_backup']),
                                  ('dirs', ['native_rescue_dirs']), ('base', []),
                                  ('compiler', ['fs_development_make', 'fs_development_cc'])]:
                binary = work / label
                command = [*flags, '--test', SOURCE / 'owner.rs', '--extern',
                           'filesystem_metadata=' + str(metadata), '-o', binary]
                for selection in (*profile, *extras):
                    command += ['--cfg', selection]
                run(command)
                output = run([binary, 'package_query_policy::development_tests'])
                self.assertIn(b'0 failed', output)
                self.assertRegex(output, rb'test result: ok\. [1-9][0-9]* passed; 0 failed')

    def test_actual_acl_directory_modes_and_rejection_controls(self):
        with tempfile.TemporaryDirectory(prefix='rescue-directory-', dir=ROOT / 'userland/build') as folder:
            for profile in ('base', 'dirs'):
                binary = Path(folder) / profile
                sdk = run(['/usr/bin/xcrun', '--show-sdk-path']).decode().strip()
                command = [tool('clang'), '--no-default-config', '-isysroot', sdk, '-std=c17',
                           '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
                           '-fno-sanitize-recover=all', '-I',
                           ROOT / 'user/storage/openzfs-volume',
                           ROOT / 'tests/fixtures/rescue_directory_acl.c', '-o', binary]
                if profile == 'dirs':
                    command.append('-DAETHER_RESCUE_DIRS')
                run(command)
                run([binary])


if __name__ == '__main__':
    unittest.main()
