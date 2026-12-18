#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Cross-link the ABI31 desktop Owner and check its existing memory limits."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import time

from owner_measure import measure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        help='write the checked Owner code to a new file')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    owner = root / 'sys-init/prototypes/native-filesystem-session'
    config = runpy.run_path(str(root / 'sys-init/scripts/check-desktop-owner.py'))
    cfg = [item for flag in config['PROFILE'] for item in ('--cfg', flag)]
    llvm = Path('/opt/homebrew/Cellar/llvm@21/21.1.8/bin')
    tools = {name: {'path': llvm / ('llvm-' + name)} for name in ('nm', 'readelf')}
    scratch = root / '.desktop-scratch/measure'
    scratch.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 300

    env = dict(os.environ)

    def run(label, command):
        left = deadline - time.monotonic()
        if left <= 0:
            raise SystemExit('desktop Owner measurement timed out')
        result = subprocess.run(command, cwd=root, stdout=subprocess.PIPE,
                                env=env if Path(command[0]).name == "rustc" else None,
                                timeout=min(180, left), check=True)
        if sum(p.stat().st_size for p in work.iterdir() if p.is_file()) > 96 * 1024**2:
            raise SystemExit('desktop Owner scratch exceeded 96 MiB at ' + label)
        return result.stdout

    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        work = Path(directory)
        rust = Path(run('compiler', ['rustup', 'which', '--toolchain', '1.98.0',
                                     'rustc']).decode().strip())
        env['DYLD_LIBRARY_PATH'] = str(rust.parent.parent / 'lib')
        deps = ['-Ldependency=' + str(work)]
        for name, source in config['crates'](root) + [
                ('owner_entry', owner / 'owner_entry.rs'),
                ('owner_region', owner / 'owner_region.rs')]:
            obj = work / f'lib{name}.rlib'
            run(name, [rust, '--edition=2024', '-Dwarnings', *cfg,
                       '--target=x86_64-unknown-none', '-Cpanic=abort',
                       '-Copt-level=z', '-Cjump-tables=no', '-Ccodegen-units=1',
                       '-Crelocation-model=static', '--crate-type=lib',
                       '--crate-name=' + name, *deps, source, '-o', obj])
            deps += ['--extern', name + '=' + str(obj)]
        result = measure(root, work, rust, tools, run, deps, [],
                         guarded_stack=True, extra_cfg=cfg, desktop_stack=True)
        result['scope'] = 'Desktop Owner with native controls, cross-linked only.'
        print(json.dumps({k: result[k] for k in (
            'raw_sha256', 'code_bytes', 'code_budget', 'runtime_bytes', 'stack',
            'native_executed')}, sort_keys=True))
        if not (result['code_fits'] and result['resident_fits'] and
                result['stack']['status'] == 'pass'):
            raise SystemExit('desktop Owner exceeds ABI31 limits')
        if args.output:
            with args.output.open('xb') as output:
                output.write((work / 'owner.bin').read_bytes())


if __name__ == '__main__':
    main()
