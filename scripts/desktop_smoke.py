# SPDX-License-Identifier: BSD-2-Clause
"""Prepare a private Xvfb and libxcb trial, or boot one reviewed candidate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from deps import ROOT, verify
import native_smoke

OUT = ROOT / "zig-out/desktop-guest"
MARKER = b"AETHER NATIVE CONNECTIONS PASS"
CLIENT = b"NATIVE terminal slot=1 generation=1 kind=1 detail=0"
SERVER = b"NATIVE terminal slot=0 generation=1 kind=3 detail=143"
RESULT = b"NATIVE supervisor result=100 reclaimed=2"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def bundle(server, client, owner):
    sizes = (len(server), len(client), len(owner))
    for size, limit in zip(sizes, (1536 * 1024, 1024 * 1024, 16384)):
        check(0 < size <= limit, "desktop payload outside slot budget")
    # Two deterministic startup slots. They are not authentication material.
    return (struct.pack("<8s4I", b"AENDSK01", *sizes, 0) + bytes(range(32))
            + server + client + owner)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def identity():
    files = ["build.zig", "tests/desktop_layout.zig", "scripts/desktop_smoke.py",
             "scripts/native_smoke.py", "scripts/emulator.py", "scripts/deps.py",
             "boot/dependencies.json", ".deps/manifest.json",
             ".deps/firmware/code.fd", ".deps/firmware/vars.fd"]
    paths = [ROOT / name for name in files]
    paths.extend(ROOT.glob("kernel/**/*.zig"))
    paths.extend(OUT / name for name in ("aether.iso", "bin/aether", "native-c.bin"))
    hashes = {str(path.relative_to(ROOT)): digest(path) for path in paths}
    hashes["qemu"] = digest(Path(shutil.which("qemu-system-x86_64")))
    return hashes


def candidate():
    return hashlib.sha256(json.dumps(identity(), sort_keys=True).encode()).hexdigest()


def prepare(paths):
    raw = bundle(*(p.read_bytes() for p in paths))
    OUT.mkdir(mode=0o700, parents=True, exist_ok=False)
    envelope = OUT / "native-c.bin"
    envelope.write_bytes(raw)
    subprocess.run(["zig", "test", "--dep", "desktop",
                    "-Mroot=" + str(ROOT / "tests/desktop_layout.zig"),
                    "-Mdesktop=" + str(ROOT / "kernel/native_desktop.zig")],
                   cwd=OUT, check=True, timeout=180)
    subprocess.run(["zig", "build", "-j2", "-Dsmp=false", "-Dnative-x11-probe=true",
                    "-Dnative-socket-clock=true", "-Dnative-c-image=" + str(envelope),
                    "-p", OUT, "--cache-dir", OUT / "local", "--global-cache-dir", OUT / "global"],
                   cwd=ROOT, check=True, timeout=180)
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        embedded = Path(folder) / "native-c.bin"
        subprocess.run(["xorriso", "-osirrox", "on", "-indev", OUT / "aether.iso",
                        "-extract", "/boot/native-c.bin", embedded], check=True, timeout=30)
        check(embedded.read_bytes() == raw == envelope.read_bytes(), "ISO payload mismatch")
    print(json.dumps({str(p): digest(p) for p in paths}, sort_keys=True))
    print(json.dumps(identity(), sort_keys=True))
    print("Review candidate", candidate())


def verify_serial(data):
    lines = data.splitlines()
    events = [line for line in lines if line.startswith(
        (b"NATIVE terminal ", b"NATIVE supervisor result=", b"AETHER NATIVE "))]
    check(b"AETHER PANIC:" not in data and events == [CLIENT, SERVER, RESULT, MARKER],
          "expected successful drawing client, stopped server and two reclaims")


def boot(reviewed):
    check(candidate() == reviewed, "candidate changed")
    (OUT / "attempt").touch(exist_ok=False)
    native_smoke.run(OUT / "aether.iso", marker=MARKER)
    verify_serial((OUT / "native-serial.log").read_bytes())
    check(candidate() == reviewed, "candidate changed during run")
    print("Xvfb drawing and readback passed", reviewed)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--prepare", nargs=3, type=Path, metavar=("SERVER", "CLIENT", "OWNER"))
    g.add_argument("--boot", metavar="REVIEWED_DIGEST")
    args = p.parse_args()
    check("AETHER_R1_SOURCE_IMAGE" not in os.environ, "release image flag present")
    check(not OUT.is_symlink() and not OUT.parent.is_symlink(), "symlinked output")
    verify()
    if args.prepare:
        prepare(args.prepare)
    else:
        boot(args.boot)
