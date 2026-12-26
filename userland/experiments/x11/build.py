# SPDX-License-Identifier: BSD-2-Clause
"""Cross-build offline X11 libraries with the Aether musl development SDK."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import tarfile
import tempfile
import sys

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "build"
PROTO = "xorgproto-2026.1"
XAU = "libXau-1.0.12"
XCB = "libxcb-1.17.0"
XCBPROTO = "xcb-proto-1.17.0"
BINDINGS = "xproto bigreq xc_misc render randr xkb".split()
CORE = "xcb_conn xcb_out xcb_in xcb_ext xcb_xid xcb_list xcb_util xcb_auth".split()
PINS = {
    XCB: "599ebf9996710fea71622e6e184f3a8ad5b43d0e5fa8c4e407123c88a59a6d55",
    XCBPROTO: "2c1bacd2110f4799f74de6ebb714b94cf6f80fb112316b1219480fd22562148c",
    PROTO: "f9bfe4a9ed8c8ab9d2a3b0d49797f046052dadd06b7a8b45dbffaffb137e8290",
    XAU: "74d0e4dfa3d39ad8939e99bda37f5967aba528211076828464d2777d477fc0fb",
}
SDK_PIN = "f6bc6d6da3b051e1e4617e60ae256cbd35d193b608631ac29f7c42dbe73b13dc"
SOURCES = "AuDispose AuFileName AuGetAddr AuGetBest AuLock AuRead AuUnlock AuWrite".split()
HEADERS = "Xarch Xfuncproto Xfuncs Xos Xosdefs".split()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def unix_client(text):
    # _xcb_open_unix passes sizeof(addr). The desktop adapter checks every
    # byte after the pathname terminator before sending an Owner request.
    anchor = "static int _xcb_open_unix(char *protocol, const char *file)\n{\n    int fd;\n    struct sockaddr_un addr;"
    check(text.count(anchor) == 1, "unexpected XCB Unix address declaration")
    return text.replace(anchor, anchor[:-1] + " = {0};")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    check(path.is_file() and digest(path) == expected, f"missing or mismatched input {path}")


def sdk_tools(sdk):
    manifest = sdk / "SHA256SUMS"
    verify(manifest, SDK_PIN)
    entries = {name: sha for sha, name in (line.split("  ", 1)
               for line in manifest.read_text().splitlines())}
    for name, sha in entries.items():
        if name.startswith("stage/usr/") or name in ("tools.lock.json", "COPYRIGHT.musl"):
            verify(sdk / name, sha)
    include = sdk / "stage/usr/include"
    for path in include.rglob("*"):
        check(not path.is_symlink() and (path.is_dir() or str(path.relative_to(sdk)) in entries),
              f"untracked header {path}")
    lock = json.loads((sdk / "tools.lock.json").read_text())["tools"]
    result = {}
    for key in ("clang", "lld", "ar", "readelf", "nm", "objdump"):
        tool = Path(lock[key]["path"])
        verify(tool, lock[key]["sha256"])
        result[key] = str(tool)
    return result


def stage_sources(inputs, work, stage):
    # Only named regular members are read. Never invoke upstream shell scripts.
    for package, pin in PINS.items():
        path = inputs / (package + ".tar.xz")
        verify(path, pin)
        with tarfile.open(path, "r:xz") as archive:
            if package in (XCB, XCBPROTO):
                for member in archive.getmembers():
                    relative = Path(member.name).relative_to(package)
                    check(".." not in relative.parts, "parent archive member")
                    wanted = (package == XCB and str(relative) in
                              ["src/" + n + ".c" for n in CORE] +
                              ["src/" + n for n in ("xcb.h", "xcbext.h", "xcbint.h", "c_client.py")] + ["COPYING"]) or (
                              package == XCBPROTO and (relative.parts[:1] in [("xcbgen",), ("src",)] or str(relative) == "COPYING"))
                    if wanted and member.isfile():
                        target = work / package / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(archive.extractfile(member).read())
                continue
            files = (["include/X11/" + name + ".h" for name in HEADERS] +
                     ["COPYING-x11proto"]) if package == PROTO else (
                     [name + ".c" for name in SOURCES] + ["include/X11/Xauth.h", "COPYING"])
            for name in files:
                member = archive.getmember(package + "/" + name)
                check(member.isfile(), f"unexpected archive member {name}")
                target = (work if name.endswith(".c") else stage) / name
                target.write_bytes(archive.extractfile(member).read())


def build(inputs, sdk):
    tools = sdk_tools(sdk)
    check(not BUILD.is_symlink(), "refuse symlinked build directory")
    BUILD.mkdir(exist_ok=True)
    output = BUILD / "x11"
    check(not output.exists() and not output.is_symlink(), "refuse existing x11 output")
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="x11-") as directory:
        work = Path(directory)
        stage = work / "stage"
        (stage / "include/X11").mkdir(parents=True)
        (stage / "lib").mkdir()
        (work / "empty").mkdir()
        stage_sources(inputs, work, stage)
        (stage / "COPYRIGHT.musl").write_bytes((sdk / "COPYRIGHT.musl").read_bytes())

        def run(args):
            return subprocess.run(args, cwd=work, check=True, env={"LC_ALL": "C", "TMPDIR": directory},
                                  stdout=subprocess.PIPE, text=True, timeout=180).stdout

        cc = [tools["clang"], "--no-default-config", "--target=x86_64-linux-musl",
              "--sysroot=" + str(work / "empty"), "-nostdinc", "-isystem",
              str(sdk / "stage/usr/include"), "-I", str(stage / "include"),
              "-std=c11", "-Os", "-fno-builtin", "-fstack-protector-strong",
              "-D_GNU_SOURCE", "-DHAVE_UNISTD_H", "-DHAVE_EXPLICIT_BZERO", "-DHAVE_PATHCONF",
              "-Werror=implicit-function-declaration", "-Werror=incompatible-pointer-types"]
        for name in SOURCES:
            run(cc + ["-c", name + ".c", "-o", name + ".o"])
        archive = stage / "lib/libXau.a"
        run([tools["ar"], "rcsD", archive, *[name + ".o" for name in SOURCES]])
        run(cc + ["-Wall", "-Wextra", "-Werror", "-c", HERE / "authority.c", "-o", "authority.o"])
        lib = sdk / "stage/usr/lib"
        image = stage / "authority.elf"
        run([tools["lld"], "-static", "-z", "noexecstack", "--no-undefined",
             lib / "crt1.o", lib / "crti.o", "authority.o", archive, lib / "libc.a",
             lib / "crtn.o", "-o", image])
        # As in native-c/build.py, LLD preserves musl's hidden weak _DYNAMIC
        # as a local zero-valued entry. It may never require a runtime fixup.

        def verify_static(image):
            check(not run([tools["nm"], "-u", "--extern-only", image]).strip(), "external import")
            for line in run([tools["readelf"], "-s", image]).splitlines():
                fields = line.split()
                if len(fields) >= 7 and fields[6] == "UND":
                    check((fields[0] == "0:" and len(fields) == 7) or
                          (fields[1] == "0000000000000000" and
                           fields[4:] == ["LOCAL", "HIDDEN", "UND", "_DYNAMIC"]),
                          f"unexpected undefined symbol {line}")
            check("There are no relocations" in run([tools["readelf"], "-r", image]),
                  "unexpected runtime relocation")
            segments = run([tools["readelf"], "-l", image])
            check("INTERP" not in segments and "DYNAMIC" not in segments, "dynamic dependency")
            code = run([tools["objdump"], "-d", image])
            check(re.search(r"\bint\s+\$0x81\b", code) and not re.search(r"\bsyscall\b", code),
                  "unexpected syscall transport")

        verify_static(image)
        symbols = run([tools["nm"], "--defined-only", image]).splitlines()
        for name in ("XauReadAuth", "XauDisposeAuth", "explicit_bzero"):
            check(any(line.endswith(" " + name) for line in symbols), f"missing {name}")
        for path, count in ((archive, len(SOURCES)), (image, 1)):
            headers = run([tools["readelf"], "-h", path])
            check(headers.count("Advanced Micro Devices X86-64") == count, "wrong target")
            print(path.name, path.stat().st_size, digest(path))
        # Generate protocol bindings with the pinned Python source and XML inputs.
        source = work / XCB / "src"
        util = source / "xcb_util.c"
        util.write_text(unix_client(util.read_text()))
        (stage / "include/xcb").mkdir()
        for name in ("xcb.h", "xcbext.h"):
            (stage / "include/xcb" / name).write_bytes((source / name).read_bytes())
        (source / "config.h").write_text(
            "#define XCB_QUEUE_BUFFER_SIZE 16384\n#define USE_POLL 1\n"
            "#define PACKAGE_STRING \"libxcb 1.17.0\"\n"
            "#define HAVE_SENDMSG 0\n#define HAVE_GETADDRINFO 1\n")
        for name in BINDINGS:
            run([sys.executable, "-I", "-S", "-B", source / "c_client.py", "-c", "libxcb 1.17.0",
                 "-l", "X Version 11", "-s", "3", "-p", work / XCBPROTO,
                 work / XCBPROTO / "src" / (name + ".xml")])
            (stage / "include/xcb" / (name + ".h")).write_bytes((work / (name + ".h")).read_bytes())
        xcc = cc + ["-ffile-prefix-map=" + str(work) + "=/x11", "-DHAVE_CONFIG_H", "-I", str(source), "-I", str(work)]
        for name in CORE:
            run(xcc + ["-c", source / (name + ".c"), "-o", name + ".o"])
        for name in BINDINGS:
            run(xcc + ["-c", name + ".c", "-o", name + ".o"])
        archives = []
        for name, members in (("xcb", CORE + BINDINGS[:3]), ("xcb-render", ["render"]),
                              ("xcb-randr", ["randr"]), ("xcb-xkb", ["xkb"])):
            target = stage / "lib" / ("lib" + name + ".a")
            run([tools["ar"], "rcsD", target, *[n + ".o" for n in members]])
            check(run([tools["readelf"], "-h", target]).count("Advanced Micro Devices X86-64") == len(members), "wrong XCB target")
            archives.append(target)
            print(target.name, target.stat().st_size, digest(target))
        for package in (XCB, XCBPROTO):
            (stage / ("COPYING-" + package)).write_bytes((work / package / "COPYING").read_bytes())
        run(cc + ["-Wall", "-Wextra", "-Werror", "-c", HERE / "xcb-link.c", "-o", "xcb-link.o"])
        client = stage / "xcb-link.elf"
        run([tools["lld"], "-static", "-z", "noexecstack", "--no-undefined",
             lib / "crt1.o", lib / "crti.o", "xcb-link.o", *reversed(archives), archive,
             lib / "libc.a", lib / "crtn.o", "-o", client])
        verify_static(client)
        symbols = run([tools["nm"], "--defined-only", client]).splitlines()
        for name in ("xcb_connect_to_fd", "xcb_randr_query_version", "xcb_xkb_use_extension",
                     "recv", "writev", "poll", "pthread_mutex_lock", "pthread_cond_wait"):
            check(any(line.endswith(" " + name) for line in symbols), f"missing XCB symbol {name}")
        imports = run([tools["nm"], "-u", archives[0]])
        for name in ("recv", "writev", "poll", "fcntl", "close", "shutdown"):
            check(re.search(r"\b" + name + r"$", imports, re.M), f"missing core import {name}")
        check(not re.search(r"\b(recvmsg|sendmsg)$", imports, re.M), "unexpected XCB FD passing")
        (stage / "xcb-undefined.txt").write_text(imports)
        print(client.name, client.stat().st_size, digest(client))
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--sdk", required=True, type=Path)
    args = parser.parse_args()
    build(args.inputs.resolve(), args.sdk.resolve())
