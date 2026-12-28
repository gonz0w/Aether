# SPDX-License-Identifier: BSD-2-Clause
"""Build one local aether-display development selection without installation."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
HELP = """Build one aether-display development selection offline.
Usage: python3 -B build.py OUTPUT [--use=-nvdriver|--use=+nvdriver]
OUTPUT must be a new directory under an existing, private build directory.
Default and -nvdriver build the boot framebuffer service.
+nvdriver builds only an offline RTX 3060 display library, not a service.
Options: --help, --version
Example: python3 -B build.py ./display --use=+nvdriver
Requires Rust 1.98.0 with x86_64-unknown-none installed. See README.md.
"""
FRAMEBUFFER = {
    'user/display/desktop.rs': '2ed78137635ae94633af241f639bee08866d3437f3436805d8c33f597e3a2d0c',
    'user/display/scanout.rs': '2998dc4a917e3cb68cade0b8e1544c0d724d0954a965d02014291997b4dae509',
    'user/native-init/sustained-worker.ld': '80508d133c67459491d8e897dddfbda40857b99ab33746a7913a9a24a019d3c9',
}
NVDRIVER = {
    'user/display/nvdriver/lib.rs': 'a53cf456a5c4eff8ae165c4f1b997f2e8c0e843db196ff86f73cae62bc3208db',
    'user/display/nvdriver/gsp.rs': '5c45e33fe2b672d5b84c48110944f343d9db5b5a521822a2a891536f10ce1e7d',
    'user/display/nvdriver/gsp_elf.rs': '79bf61a46043561e430d29a0763c3fab494b8f832d2a223530e938c45ac89666',
    'user/display/nvdriver/ampere.rs': '063636f81471939c72262255118ee8b09d3d8a52279dc11cfcf0a3179a2fdfa8',
    'user/display/nvdriver/boot.rs': '9b4b25fc681677ac9c9924d9991296aa672f296c53f13265bc15e8465dbde57f',
    'user/display/nvdriver/window.rs': '1995d1038f442ae081688b9cc9a0ee6ceb28a66665c854ce7e13521f9f478704',
    'user/display/nvdriver/modes.rs': 'c4bc5dde32de74abdf04b628c6545709d8150b9fba8299a57773c47c6c3f7d98',
    'user/display/nvdriver/LICENSE': '6b7b61a3c3bf7413cef29d3af4002319824736632a35fa21d6e3d5cd5b8c9656',
}
LICENSE = '904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c'
DISPLAY = 'e1f8c6dfaeaa0cb00c3d930635219e9edfcb97224563c8634bba2bd7ee485e87'


def checked(path, pin):
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing regular source or output')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin:
        raise ValueError('unexpected input or framebuffer identity')
    return data


def build(output, nvdriver):
    if output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise ValueError('choose a fresh output under an existing directory')
    # Compile only verified bytes. No unselected source or Rust module discovery.
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        inputs = NVDRIVER if nvdriver else FRAMEBUFFER
        for name, pin in inputs.items():
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(checked(ROOT / name, pin))
        stage = work / 'out'
        stage.mkdir()
        (stage / 'LICENSE').write_bytes(checked(ROOT / 'LICENSE', LICENSE))
        args = ['rustup', 'run', '1.98.0', 'rustc', '--target=x86_64-unknown-none',
                '--edition=2024', '-Copt-level=z',
                '-Cpanic=abort', '-Crelocation-model=static', '-Ccodegen-units=1']
        if nvdriver:
            (stage / 'LICENSE.nvdriver').write_bytes((work / 'user/display/nvdriver/LICENSE').read_bytes())
            artifact = 'libnvdriver_modes.rlib'
            args += ['--crate-type=rlib', '--crate-name=nvdriver_modes', 'user/display/nvdriver/lib.rs']
        else:
            artifact = 'aether-display'
            args += ['-Clto=fat', '-Clink-arg=-Tuser/native-init/sustained-worker.ld',
                     '-Cstrip=symbols', 'user/display/desktop.rs']
        subprocess.run([*args, '-o', 'out/' + artifact], cwd=work, check=True, timeout=60)
        if not nvdriver:
            checked(stage / artifact, DISPLAY)
        stage.rename(output)
    return artifact


def main(args):
    if args == ['--help']:
        print(HELP, end='')
        return 0
    if args == ['--version']:
        print('aether-display development build 1')
        return 0
    if (len(args) not in (1, 2) or args[0].startswith('-')
            or args[1:] not in ([], ['--use=-nvdriver'], ['--use=+nvdriver'])):
        print('Invalid selection. Run build.py --help.', file=sys.stderr)
        return 64
    try:
        artifact = build(Path(args[0]), args[1:] == ['--use=+nvdriver'])
    except ValueError as error:
        print('[BLOCKED] ' + str(error), file=sys.stderr)
        return 2
    except (OSError, subprocess.SubprocessError):
        print('[ERROR] Build failed. Check the output path and local Rust toolchain.', file=sys.stderr)
        return 1
    print(artifact)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
