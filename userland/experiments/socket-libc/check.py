# SPDX-License-Identifier: BSD-2-Clause
"""Run the isolated libc/Rust pair check and optionally compile for Aether."""
import argparse
import hashlib
import json
import os
import re
import struct
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "build"
SDK_PIN = "f6bc6d6da3b051e1e4617e60ae256cbd35d193b608631ac29f7c42dbe73b13dc"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(args, env=None, cwd=None):
    result = subprocess.run([str(x) for x in args], capture_output=True, timeout=180, env=env, cwd=cwd)
    if len(result.stdout) + len(result.stderr) > 4 * 1024 * 1024:
        raise RuntimeError("output exceeded 4 MiB")
    if result.returncode:
        raise RuntimeError(f"command failed {args}\n{result.stdout.decode()}\n{result.stderr.decode()}")
    return result.stdout.decode() + result.stderr.decode()


def sdk_tools(sdk):
    manifest = sdk / "SHA256SUMS"
    if digest(manifest) != SDK_PIN:
        raise ValueError("unexpected development SDK manifest")
    entries = dict(line.split("  ", 1)[::-1] for line in manifest.read_text().splitlines())
    for name, sha in entries.items():
        if name.startswith("stage/usr/") or name == "tools.lock.json":
            if digest(sdk / name) != sha:
                raise ValueError(f"changed SDK input {name}")
    for path in (sdk / "stage/usr/include").rglob("*"):
        if path.is_symlink() or (path.is_file() and str(path.relative_to(sdk)) not in entries):
            raise ValueError(f"untracked SDK input {path}")
    lock = json.loads((sdk / "tools.lock.json").read_text())["tools"]
    for name in ("clang", "nm", "lld", "readelf", "objdump"):
        if digest(Path(lock[name]["path"])) != lock[name]["sha256"]:
            raise ValueError(f"changed target tool {name}")
    return {name: lock[name]["path"] for name in ("clang", "nm", "lld", "readelf", "objdump")}


XCB_PINS = {
    "lib/libxcb.a": "a7069fcaf6f08f1f711d71230f336ff645ba9bd4a9df8890c68aad8a9ae4b2f3",
    "lib/libXau.a": "ab2656c3ff397cee7ed169f832baa611f074be4ee236de7c9d34ab8f268d9674",
    "include/xcb/xcb.h": "70218365dcfd8b2e9202b145e9bafbaba042872eae046888680bf58c38cf30e6",
    "include/xcb/xproto.h": "6f45223c52dc24621e7b307b26d39e4d7c884dc08900be619361e076fcac40ec",
}


def xcb_inputs(stage, work):
    # Only expose the headers consumed by this pinned transport probe.
    include = work / "include"
    (include / "xcb").mkdir(parents=True)
    for name, expected in XCB_PINS.items():
        path = stage / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f"missing or changed X11 input {name}")
        if name.startswith("include/"):
            shutil.copyfile(path, work / name)
    return include


def check(sdk, envelope_path=None, xcb=None):
    tools = sdk_tools(sdk) if sdk else None
    clang = shutil.which("clang")
    if not clang:
        raise ValueError("host clang required")
    print(run([clang, "--version"]).splitlines()[0])
    print(run(["rustc", "+1.98.0", "--version"]).strip())
    rustc = Path(run(["rustup", "which", "--toolchain", "1.98.0", "rustc"]).strip())
    print("host clang SHA-256", digest(Path(clang)))
    print("rustc SHA-256", digest(rustc))
    if BUILD.is_symlink():
        raise ValueError("symlinked build directory")
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="socket-libc-", dir=BUILD) as work:
        work = Path(work)
        os.environ["ZIG_GLOBAL_CACHE_DIR"] = str(work / "zig-global")
        os.environ["ZIG_LOCAL_CACHE_DIR"] = str(work / "zig-local")
        for source, output in (("socket-libc.c", "libc.o"), ("test.c", "test.o"), ("wire.c", "wire.o")):
            run([clang, "-std=c11", "-Wall", "-Wextra", "-Werror", "-DAESP_HOST_TEST",
                 "-c", HERE / source, "-o", work / output])
        run(["rustc", "+1.98.0", "--edition=2024", HERE / "bridge.rs",
             "-C", f"link-arg={work / 'libc.o'}", "-C", f"link-arg={work / 'test.o'}",
             "-C", f"link-arg={work / 'wire.o'}",
             "-o", work / "test"])
        print(run([work / "test"]).strip())
        run([clang, "-std=c11", "-Wall", "-Wextra", "-Werror", "-DAESP_HOST_TEST",
             HERE / "wire-tests.c", HERE / "wire.c", "-o", work / "wire-test"])
        run([work / "wire-test"])
        print("6 malformed or lost reply controls passed")
        run(["rustc", "+1.98.0", "--edition=2024", "--test", HERE / "dispatch-tests.rs", "-o", work / "dispatch-tests"])
        print(run([work / "dispatch-tests"]).strip())
        run([clang, "-std=c11", "-Wall", "-Wextra", "-Werror",
             HERE / "xcb-storage-test.c", HERE / "xcb-storage.c", "-o", work / "storage-test"])
        run([work / "storage-test"])
        print("bounded XCB storage controls passed")
        if tools:
            run([tools["clang"], "--no-default-config", "--target=x86_64-unknown-none", "-std=c11",
                 "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-fno-stack-protector",
                 "-nostdinc", "-isystem", sdk / "stage/usr/include", "-c",
                 HERE / "socket-libc.c", "-o", work / "native.o"],
                env={"LC_ALL": "C", "TMPDIR": str(work)})
            symbols = run([tools["nm"], "--undefined-only", work / "native.o"])
            if {line.split()[-1] for line in symbols.splitlines()} != {"aesp_runtime", "__errno_location", "memset"}:
                raise ValueError(f"unexpected target imports {symbols}")
            defined = run([tools["nm"], "--defined-only", work / "native.o"])
            if not {"socketpair", "read", "write", "recv", "send", "close", "dup", "fcntl", "writev", "poll", "socket", "bind", "listen", "connect", "accept"}.issubset(
                    {line.split()[-1] for line in defined.splitlines()}):
                raise ValueError("missing real libc entry points")
            print("Aether target libc object compiled, expected three imports")
            print("target object SHA-256", digest(work / "native.o"))
            cc = [tools["clang"], "--no-default-config", "--target=x86_64-linux-musl",
                  "--sysroot=" + str(work / "empty"), "-nostdinc", "-isystem", sdk / "stage/usr/include",
                  "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE", "-ffreestanding"]
            (work / "empty").mkdir()
            objects = []
            sources = ["socket-libc", "wire", "native", "native-client"]
            libraries = []
            options = ["-e", "_aesp_start"]
            if xcb:
                cc += ["-DAESP_XCB", "-I", xcb_inputs(xcb, work)]
                sources += ["xcb-session", "xcb-storage"]
                libraries = [xcb / "lib/libxcb.a", xcb / "lib/libXau.a"]
                options += ["--wrap=" + name for name in ("malloc", "calloc", "realloc", "free", "poll")]
            start = work / "native-start.o"
            run([tools["clang"], "--no-default-config", "--target=x86_64-linux-musl", "-nostdinc",
                 "-c", HERE / "native-start.S", "-o", start], env={"LC_ALL": "C", "TMPDIR": str(work)})
            objects.append(start)
            for name in sources:
                obj = work / (name + ".o")
                run(cc + ["-c", HERE / (name + ".c"), "-o", obj], env={"LC_ALL": "C", "TMPDIR": str(work)})
                objects.append(obj)
            lib = sdk / "stage/usr/lib"
            client = work / "client.elf"
            run([tools["lld"], "-static", "-z", "noexecstack", "--no-undefined", lib / "crt1.o", lib / "crti.o",
                 *options, *objects, *libraries, lib / "libc.a", lib / "crtn.o", "-o", client])
            if run([tools["nm"], "-u", "--extern-only", client]).strip():
                raise ValueError("native client has unresolved imports")
            symbols = run([tools["nm"], "--defined-only", client]).splitlines()
            names = {line.split()[-1] for line in symbols if line.strip()}
            required = {"_aesp_start", "poll", "recv", "writev"}
            if xcb:
                required.update(("xcb_connect_to_fd", "xcb_get_input_focus", "xcb_get_input_focus_reply",
                                 "xcb_disconnect", "__wrap_poll", "__wrap_calloc", "__wrap_realloc"))
            if not required <= names:
                raise ValueError(f"missing session symbols {required - names}")
            code = run([tools["objdump"], "-d", "--no-show-raw-insn", client])
            if re.search(r"\b(syscall|sysenter)\b", code) or not re.search(r"\bint\s+\$0x81\b", code):
                raise ValueError("wrong target transport")
            root = HERE.parents[2]
            print("native client SHA-256", digest(client))
            owner = work / "owner.raw"
            run(["rustc", "+1.98.0", "--edition=2024", "--target=x86_64-unknown-none", "--cfg", "socket_pair",
                 "-C", "opt-level=s", "-C", "panic=abort", "-C", "relocation-model=static", "-C", "lto=fat",
                 "-C", "codegen-units=1", "-C", "link-arg=-T" + str(root / "user/native-connections/large-linker.ld"),
                 "-C", "link-arg=--oformat=binary", root / "user/native-connections/supervisor.rs", "-o", owner])
            print("native owner bytes", owner.stat().st_size, "SHA-256", digest(owner))
            if owner.stat().st_size > 16384: raise ValueError("ABI17 owner exceeds four pages")
            payload = client.read_bytes()
            envelope = struct.pack("<8s6I", b"AENMX002", len(payload), len(payload), len(payload), owner.stat().st_size, 0, 0)
            # Trial entropy is explicit fixture input, not a random source.
            bundle = envelope + bytes(range(48)) + payload * 3 + owner.read_bytes()
            (work / "native-c.bin").write_bytes(bundle)
            for source, dependency in (("admission", "native_elf"), ("layout", "native_launch")):
                print(run(["zig", "test", "--dep", dependency,
                           "-Mroot=" + str(HERE / (source + ".zig")),
                           "-M" + dependency + "=" + str(root / "kernel" / (dependency + ".zig"))], cwd=work))
            if envelope_path:
                if envelope_path.exists() or envelope_path.is_symlink(): raise ValueError("refuse occupied envelope output")
                with envelope_path.open("xb") as stream:
                    stream.write(bundle)
                print("socket envelope bytes", envelope_path.stat().st_size, "SHA-256", digest(envelope_path))
    for path in sorted(HERE.glob("*")):
        if path.is_file():
            print(digest(path), path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--envelope", type=Path, help="retain only the reviewed guest input envelope")
    parser.add_argument("--xcb", type=Path, help="verified Aether X11 build stage for the protocol test")
    args = parser.parse_args()
    if args.xcb and not args.sdk:
        parser.error("--xcb requires --sdk")
    if args.envelope and not args.sdk:
        parser.error("--envelope requires --sdk")
    check(args.sdk.resolve() if args.sdk else None, args.envelope.absolute() if args.envelope else None,
          args.xcb.resolve() if args.xcb else None)
