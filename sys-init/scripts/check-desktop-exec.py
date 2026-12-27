#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused host checks, no guest or native traps.

Usage: python3 sys-init/scripts/check-desktop-exec.py [--record-dir PATH]
Scratch: .desktop-scratch/pipes, 110 MiB maximum, 300 seconds overall.
Owned compiler outputs are removed after completion; optional small launch records
remain with the caller for the joined kernel host check (remove after review).
"""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-dir", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    source = root / "sys-init/prototypes/native-filesystem-session"
    scratch = root / ".desktop-scratch/pipes"
    scratch.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    rustc = shutil.which("rustc")
    if not rustc:
        raise SystemExit("unavailable: rustc")
    env = dict(os.environ, RUSTUP_TOOLCHAIN="1.98.0")

    def run(command, expected=0):
        remaining = 300 - (time.monotonic() - started)
        if remaining <= 0:
            raise SystemExit("failed: overall deadline")
        result = subprocess.run(command, cwd=root, env=env, timeout=min(180, remaining),
                                capture_output=True, text=True)
        print(result.stdout, end="")
        print(result.stderr, end="")
        if result.returncode != expected:
            failure = scratch / f"failure-{time.time_ns()}.log"
            failure.write_text(str(command) + "\n" + result.stdout + result.stderr)
        if result.returncode != expected:
            raise SystemExit(f"failed ({result.returncode}, expected {expected}): {command}")
        size = sum(p.stat().st_size for p in scratch.rglob("*") if p.is_file())
        if size > 110 * 1024 * 1024:
            raise SystemExit("failed: 110 MiB scratch bound")

    run([rustc, "--version"])
    with tempfile.TemporaryDirectory(prefix="check-", dir=scratch) as temp:
        work = Path(temp)
        common = ["--edition=2024", "-Dwarnings", "--cfg", "native_package_hash"]
        deps = []
        for name, filename in [
            ("abi29_dispatch_core", "lib.rs"),
            ("fd_startup", "fd_startup.rs"),
            ("fork_streams", "fork_streams.rs"),
            ("desktop_exec", "desktop_exec.rs"),
        ]:
            output = work / f"lib{name}.rlib"
            run([rustc, *common, *deps, "--crate-type=lib", f"--crate-name={name}",
                 str(source / filename), "-o", str(output)])
            deps += ["--extern", f"{name}={output}", "-L", str(work)]
        run([rustc, *common, *deps, "--test", str(source / "desktop_exec.rs"),
             "-o", str(work / "tests")])
        records = args.record_dir.resolve() if args.record_dir else work / "records"
        records.mkdir(parents=True, exist_ok=True)
        env["DESKTOP_RECORD_DIR"] = str(records)
        run([str(work / "tests"), "--test-threads=1"])
        clang = Path("/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang")
        if not clang.is_file():
            raise SystemExit("unavailable: pinned Clang 21.1.8")
        run([str(clang), "--version"])
        sdk = subprocess.run(["xcrun", "--show-sdk-path"], check=True,
                             capture_output=True, text=True, timeout=10).stdout.strip()
        consumer = root / "userland/experiments/filesystem-service"
        units = ["fd-client", "fd-facade", "fd-routing", "fd-table", "fd-write",
                 "fd-pipe", "fd-replace", "fd-session", "fd-redirect",
                 "fd-native", "fd-context", "fd-startup"]
        run([str(clang), "-std=c17", "-Wall", "-Wextra", "-Werror",
             "-Wpedantic", "-Wconversion", "-Wsign-conversion", "-Wshadow",
             "-Wstrict-prototypes", "-Wmissing-prototypes", "-isysroot", sdk,
             "-I", str(consumer), *[str(consumer / (u + ".c")) for u in units],
             str(source / "desktop_startup_test.c"), "-o", str(work / "startup-test")])
        run([str(work / "startup-test"), str(records / "module-startup.bin")])
        launch = runpy.run_path(str(root / 'pkg-mgr/tools/desktop-development.py'))
        for version in ('V1', 'V2'):
            argv = work / ('visible-' + version + '.argv')
            argv.write_bytes(launch['VISIBLE_ARGV_' + version])
            env['AETHER_VISIBLE_ARGV'] = str(argv)
            binary = work / ('visible-' + version)
            command = [rustc, *common, *deps, '--cfg', 'native_desktop_visible',
                       '--cfg', 'native_desktop_installed', '--cfg', 'native_desktop_services',
                       '--test', str(source / 'desktop_exec.rs'), '-o', str(binary)]
            run(command)
            run([str(binary), '--test-threads=1'])
            if version == 'V2':
                argv.write_bytes(launch['VISIBLE_ARGV_V2'].replace(b'Read ', b'Exec ', 1))
                run(command, expected=1)
        print("PASS: desktop exec host checks; no native execution or runtime selection")


if __name__ == "__main__":
    main()
