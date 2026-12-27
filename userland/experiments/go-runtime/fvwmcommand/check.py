# SPDX-License-Identifier: BSD-2-Clause
"""Offline host controls and negative loader check for #416. Never boot an ELF."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from responder import check, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parent))
import fit

DESKTOP = "1713b24d9823d2b412b92d6dcb8b96f3977ed19c"
MODULE = "40f229b395b9733abba06355282edfd50bfb6d43"
VERSION = "1.1.6-" + DESKTOP[:8]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(repo, archive, work, bounded=False):
    env = dict(PATH=os.environ["PATH"], HOME=str(work), TMPDIR=str(work),
               GOENV="off", GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off",
               GOWORK="off", CGO_ENABLED="0", GOTELEMETRY="off", GOCACHE=str(work / "cache"),
               GOROOT=str(work / "go"), GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
               ZIG_LOCAL_CACHE_DIR=str(work / "local"), ZIG_GLOBAL_CACHE_DIR=str(work / "global"))

    def run(*args, cwd=work, extra=None, **kwargs):
        return subprocess.run(args, cwd=cwd, env=env | (extra or {}), timeout=180,
                              check=True, **kwargs)

    ref = DESKTOP + ":bin/FvwmPrompt"
    tree = run("git", "-C", repo, "rev-parse", ref, stdout=subprocess.PIPE, text=True)
    require(tree.stdout.strip() == MODULE, "Desktop module identity mismatch")
    module = work / "module"
    module.mkdir()
    with tempfile.TemporaryFile(dir=work) as stream:
        run("git", "-C", repo, "archive", ref, "cmd/fvwmcommand", "transport",
            "go.mod", "go.sum", "vendor", stdout=stream)
        stream.seek(0)
        with tarfile.open(fileobj=stream) as sources:
            sources.extractall(module, filter="data")
    patch = HERE / "readonly.patch"
    print("Desktop", DESKTOP, "module", MODULE, "patch", sha(patch))
    run("git", "apply", "--no-index", "--unidiff-zero", patch, cwd=module)
    with archive.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == fit.PIN, "wrong Go SDK")
        stream.seek(0)
        with tarfile.open(fileobj=stream) as sdk:
            sdk.extractall(work, filter="data")
    go = work / "go/bin/go"
    run(go, "version")
    flags = ["-p", "2", "-mod=vendor", "-trimpath", "-buildvcs=false"]
    run(go, "test", *flags, "-run", "^TestQuery", "-v", "./transport", cwd=module)
    command = "./cmd/fvwmcommand"
    stamp = "-X main.version=" + VERSION
    client = work / "FvwmCommand"
    if bounded:
        target = module / "cmd/fvwmcommand"
        request = target / "request.go"
        src = request.read_text()
        require(src.count("transport.Query(") == 1, "unexpected client call")
        request.write_text(src.replace("transport.Query(", "boundedQuery("))
        for name in ("exchange.go", "exchange_test.go", "host.go.in"):
            src = (HERE / "bounded" / name).read_text()
            (target / name.removesuffix(".in")).write_text(src.replace("//go:nosplit", ""))
        run(go, "test", *flags, "-run", "^TestBounded", "-v", command, cwd=module)
    # Keep host socket names short. The guest endpoint stays literal in argv.
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="mfl-") as private:
        path = Path(private) / "f"
        run(go, "build", *flags, "-ldflags", stamp + " -X main.endpoint=" + str(path),
            "-o", client, command, cwd=module)
        check(client, path, VERSION)

    if bounded:
        return

    # The stock backend is a size measurement only. No Linux ELF is run.
    backend = dict(GOARCH="amd64", GOAMD64="v1", GOOS="linux")
    image = work / "readonly.elf"
    run(go, "build", *flags, "-ldflags", "-s -w -B none -buildid= -T 0x201000 " + stamp,
        "-o", image, command, cwd=module, extra=backend)
    headers = image.read_bytes()[:4096]
    require(headers[:6] == b"\x7fELF\x02\x01", "not ELF64")
    count = int.from_bytes(headers[56:58], "little")
    require(int.from_bytes(headers[32:40], "little") == 64 and 0 < count <= 16,
            "unexpected program headers")
    loads = [fit.PH.unpack_from(headers, 64 + i * fit.PH.size) for i in range(count)]
    pages = 16 + sum((addr % 4096 + size + 4095) // 4096
                     for kind, _, _, addr, _, _, size, _ in loads if kind == 1)
    print("stock comparison", sha(image), image.stat().st_size, "bytes", pages, "pages")
    # Keep the installed Rust toolchain separate from the temporary Go environment.
    owner = ROOT / "sys-init/prototypes/native-filesystem-session"
    rust = dict(os.environ, FVWM_COMMAND_RECORD=str(work / "command.bin"))
    subprocess.run([sys.executable, "-B", "sys-init/scripts/check-desktop-exec.py"],
                   cwd=ROOT, env=rust, check=True, timeout=180)
    subprocess.run(["rustc", "+1.98.0", "--edition=2024", "--cfg", "native_desktop_visible",
                    "--test", owner / "desktop_socket.rs", "-o", work / "sockets"],
                   env=rust, check=True, timeout=60)
    run(work / "sockets")
    for name, dependency in (("launch", "native_launch"), ("fit", "native_elf")):
        run("zig", "test", "--dep", dependency, "-Mroot=" + str(HERE / (name + ".zig")),
            "-M" + dependency + "=" + str(ROOT / "kernel" / (dependency + ".zig")))
    print("Host checks complete. Native build and guest acceptance remain blocked.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("desktop", type=Path)
    parser.add_argument("sdk", type=Path)
    parser.add_argument("--bounded", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fvwmcommand-") as temp:
        build(args.desktop.resolve(), args.sdk.resolve(), Path(temp).resolve(), args.bounded)
