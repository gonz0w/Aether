# SPDX-License-Identifier: BSD-2-Clause
"""Prepare a diskless development ISO, then boot one separately reviewed candidate."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

import fit

ROOT = fit.ROOT
OUT = ROOT / "zig-out/go-guest-414"
SUPERVISOR = ROOT / "sys-init/prototypes/native-supervisor"
BOUNDED = False
COMMAND_WORKER = "f8800b454f0bad02e51bb1d62833987f04d511a926dd7eed0867a1c68616a7ce"
WORKER = "6f81243ce06da136c8415680fdb85ac756f78c427f28bad3f46003e3bd670100"
sys.path.insert(0, str(ROOT / "scripts"))
import deps
import io_smoke


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def command(*args):
    subprocess.run(args, cwd=ROOT, check=True, timeout=180)


def prepare(archive):
    deps.verify()
    OUT.mkdir(mode=0o700, parents=True, exist_ok=False)
    code = OUT / "supervisor.raw"
    command("rustc", "+1.98.0", "--edition=2024", "--target=x86_64-unknown-none",
            "-C", "opt-level=2", "-C", "panic=abort", "-C", "relocation-model=static",
            "-C", "link-arg=-T" + str(SUPERVISOR / "linker.ld"), "-C", "link-arg=--oformat=binary",
            *(["--cfg", "command_runtime"] if BOUNDED else []),
            SUPERVISOR / "go_io.rs", "-o", code)
    client = code.read_bytes()
    fit.check(0 < len(client) <= 4096, "invalid supervisor size")
    worker = fit.main(archive, bounded=BOUNDED)
    fit.check(hashlib.sha256(worker).hexdigest() == (COMMAND_WORKER if BOUNDED else WORKER), "unreviewed Go image")
    # Two 16-byte development bootstrap slots. This program consumes no entropy.
    envelope = OUT / "supervised.bin"
    header = struct.pack("<8sII", b"AENFD001", len(worker), len(client))
    envelope.write_bytes(header + bytes(range(32)) + worker + client)
    command("zig", "build", "-j2", "-Dsmp=false", "-Dnative-go-clock=true", "-Dnative-c-image=" + str(envelope),
            "-p", OUT, "--cache-dir", OUT / "local", "--global-cache-dir", OUT / "global")
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        embedded = Path(folder) / "native-c.bin"
        command("xorriso", "-osirrox", "on", "-indev", OUT / "aether.iso",
                "-extract", "/boot/native-c.bin", embedded)
        fit.check(embedded.read_bytes() == envelope.read_bytes(), "ISO envelope mismatch")
    print(json.dumps(identity(), sort_keys=True, indent=2))
    print("Review candidate", candidate())


def identity():
    files = [OUT / "aether.iso", OUT / "supervised.bin", OUT / "supervisor.raw",
             SUPERVISOR / "go_io.rs", SUPERVISOR / "linker.ld",
             fit.HERE / "guest.py", fit.HERE / "fit.py", ROOT / "scripts/io_smoke.py",
             ROOT / "scripts/emulator.py", ROOT / "scripts/deps.py",
             ROOT / "boot/dependencies.json", ROOT / ".deps/manifest.json",
             ROOT / ".deps/firmware/code.fd", ROOT / ".deps/firmware/vars.fd"]
    files.extend([ROOT / "build.zig", ROOT / "kernel/native_go_clock.zig",
                  ROOT / "kernel/arch/x86_64/native_c.zig", fit.HERE / "sys_aether_amd64.s"])
    files.extend(p for p in (fit.HERE / "freestanding").rglob("*") if p.is_file())
    if BOUNDED:
        port = fit.HERE / "fvwmcommand"
        files.extend([port / "readonly.patch", port / "bounded/native.go",
                      port / "bounded/exchange.go", fit.HERE / "admission.zig"])
    hashes = {str(path.relative_to(ROOT)): digest(path) for path in files}
    hashes["qemu"] = digest(Path(shutil.which("qemu-system-x86_64")))
    return hashes


def candidate():
    return hashlib.sha256(json.dumps(identity(), sort_keys=True).encode()).hexdigest()


def verify_serial(data):
    lines = data.splitlines()
    result = b"NATIVE supervisor result=100 reclaimed=2"
    marker = b"AETHER NATIVE IO PASS"
    fit.check(b"AETHER PANIC:" not in data and lines.count(result) == lines.count(marker) == 1
              and lines.index(result) < lines.index(marker), "unexpected native result")


def boot(reviewed):
    deps.verify()
    fit.check(candidate() == reviewed, "candidate changed")
    (OUT / "attempt").touch(exist_ok=False)
    # Reuse the existing one-vCPU, no-NIC, 30 s runner and its stop/reap path.
    # Its generic summary describes the libc fixture, not this supervisor.
    with contextlib.redirect_stdout(io.StringIO()):
        io_smoke.run(OUT / "aether.iso")
    verify_serial((OUT / "native-serial.log").read_bytes())
    fit.check(candidate() == reviewed, "candidate changed during run")
    print("Go guest passed both launches and reclaims", reviewed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--prepare", type=Path, metavar="GO_ARCHIVE")
    actions.add_argument("--boot", metavar="REVIEWED_DIGEST")
    parser.add_argument("--bounded", action="store_true")
    args = parser.parse_args()
    if args.bounded:
        BOUNDED = True
        OUT = ROOT / "zig-out/go-command-414"
    fit.check(not OUT.is_symlink() and not OUT.parent.is_symlink(), "symlinked output")
    fit.check("AETHER_R1_SOURCE_IMAGE" not in os.environ, "release image flag present")
    if args.prepare:
        prepare(args.prepare)
    else:
        boot(args.boot)
