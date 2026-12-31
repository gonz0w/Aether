# SPDX-License-Identifier: BSD-2-Clause
"""Collect companion notices without changing either installed selection."""
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import tomllib

from build_desktop_network import ROOT, TARGET, worker_commands
from stage_desktop_network import PKG

require = PKG['require']
regular = PKG['regular']
digest = PKG['digest']
LOCK = ROOT / 'userland/experiments/network/Cargo.lock'
LOCK_SHA = 'ea2b7430e43e11991acb05a3dcf967de397fbcf5dc9ca629b380840205045dd3'
RUST_NOTICES = {
    'licenses/Apache-2.0.txt': '074e6e32c86a4c0ef8b3ed25b721ca23aca83df277cd88106ef7177c354615ff',
    'licenses/LLVM-exception.txt': 'e34c58338bd89d43e709e226610d8f32b3e3c47f4ad9a99a8dc1d4ac7842488e',
    'COPYRIGHT-library.html': '68129500b616d5838629e68f55ff3aed5e096dacf60ce9eb41bbe599a563afa6',
    'licenses/MIT.txt': 'b85dcd3e453d05982552c52b5fc9e0bdd6d23c6f8e844b984a88af32570b0cc0',
}


def verify_boot_assets(image, expected):
    """Check the four named boot files on a frozen, independently pinned ISO."""
    image = image.absolute()
    require(digest(regular(image)) == expected, 'unexpected ISO digest')
    lock = json.loads(regular(ROOT / 'sys-init/scripts/r1-combined-lock.json'))['inputs']
    assets = {
        '/boot/LICENSE-Aether.txt': digest(regular(ROOT / 'LICENSE')),
        '/boot/LICENSE-Limine.txt': lock['limine/LICENSE'],
        '/boot/limine-uefi-cd.bin': lock['limine/limine-uefi-cd.bin'],
        '/EFI/BOOT/BOOTX64.EFI': lock['limine/BOOTX64.EFI'],
    }
    version = json.loads(regular(ROOT / 'boot/dependencies.json'))['xorriso']
    tool = subprocess.run(['xorriso', '-version'], capture_output=True, text=True,
                          check=True, timeout=10)
    require(f'xorriso version   :  {version}' in tool.stdout.splitlines(), 'wrong xorriso version')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        command = ['xorriso', '-osirrox', 'on', '-indev', image]
        for name in assets:
            command.extend(['-extract_single', name, root / Path(name).name])
        subprocess.run(command, capture_output=True, check=True, timeout=30)
        for name, pin in assets.items():
            require(digest(regular(root / Path(name).name)) == pin, 'changed boot asset ' + name)
    require(digest(regular(image)) == expected, 'ISO changed during readback')


def locked_crates():
    raw = regular(LOCK)
    require(digest(raw) == LOCK_SHA, 'network dependency lock changed')
    return {p['name'] + '-' + p['version']: p['checksum']
            for p in tomllib.loads(raw.decode())['package'] if 'checksum' in p}


def crate_notice(path, name, checksum):
    raw = regular(path)
    require(digest(raw) == checksum, 'changed archive ' + name)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        def read(filename):
            member = archive.getmember(name + '/' + filename)
            require(member.isfile() and member.size <= 65536, 'invalid crate member')
            return archive.extractfile(member).read()

        meta = tomllib.loads(read('Cargo.toml').decode())['package']
        require(meta['name'] + '-' + meta['version'] == name, 'crate identity')
        license_id = meta['license']
        if license_id == '0BSD':
            return '0BSD', read('LICENSE-0BSD.txt')
        require(license_id in ('MIT OR Apache-2.0', 'MIT/Apache-2.0', 'Unlicense OR MIT'),
                'unreviewed crate terms ' + name)
        return 'MIT', read('LICENSE-MIT')


def companion(cache, rust_docs):
    texts = {}
    for name, checksum in locked_crates().items():
        choice, raw = crate_notice(cache / (name + '.crate'), name, checksum)
        texts[f'{name}.{choice}.txt'] = raw
    for filename, pin in RUST_NOTICES.items():
        raw = regular(rust_docs / filename)
        require(digest(raw) == pin, 'changed Rust 1.98.0 notice ' + filename)
        texts['rust-1.98.0-' + Path(filename).name] = raw
    return texts


def trace_workers(cargo_target, expected):
    """Only report optimized source locations when the simultaneous link matches."""
    library = cargo_target.resolve() / TARGET / 'release'
    observed = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, command in worker_commands(library):
            elf = Path(tmp) / name
            ir = elf.with_suffix('.ll')
            subprocess.run([*command, '-Cdebuginfo=1', f'--emit=link={elf},llvm-ir={ir}'],
                           cwd=ROOT, check=True, timeout=60)
            require(digest(elf.read_bytes()) == expected[name],
                    'traced link changed ' + name)
            files = '\n'.join(line for line in ir.read_text().splitlines() if '!DIFile(' in line)
            crates = sorted(k for k in locked_crates() if re.search('/' + re.escape(k) + r'[/"]', files))
            require('/library/core/' in files, 'missing core locations')
            require(crates == (['byteorder-1.5.1', 'heapless-0.9.4', 'managed-0.8.0', 'smoltcp-0.14.0']
                               if name == 'netstack' else []), 'unexpected worker source locations')
            observed[name] = ['core', *crates]
    return observed
