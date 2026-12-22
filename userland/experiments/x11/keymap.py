# SPDX-License-Identifier: BSD-2-Clause
"""Build the fixed US XKM map with a temporary, source-pinned host compiler."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "build"
PINS = {
    "xkbcomp-1.4.7": "0a288114e5f44e31987042c79aecff1ffad53a8154b8ec971c24a69a80f81f77",
    "libxkbfile-1.2.0": "7f71884e5faf56fb0e823f3848599cf9b5a9afce51c90982baeb64f635233ebf",
    "xkeyboard-config-2.44": "54d2c33eeebb031d48fa590c543e54c9bcbd0f00386ebc6489b2f47a0da4342a",
}
OUTPUT_PIN = "65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768"
KEYMAP = '''xkb_keymap {
 xkb_keycodes { include "evdev+aliases(qwerty)" };
 xkb_types { include "complete" };
 xkb_compatibility { include "complete" };
 xkb_symbols { include "pc+us+inet(evdev)" };
 xkb_geometry { include "pc(pc105)" };
};
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources(inputs, work):
    for name, pin in PINS.items():
        path = inputs / (name + ".tar.xz")
        if not path.is_file() or digest(path) != pin:
            raise ValueError("missing or changed source " + name)
    for name in PINS:
        with tarfile.open(inputs / (name + ".tar.xz")) as archive:
            archive.extractall(work, filter="data")


def check_xkm(data):
    # XKM is native-endian. Both the host generator and Aether are little-endian.
    # XkmFileInfo is 8 bytes, followed by eight-byte section records.
    if len(data) < 12 or data[:4] != b"\x0fmkx":
        raise ValueError("bad XKM magic")
    typ, minimum, maximum, count, present, pad = struct.unpack_from("<4B2H", data, 4)
    if typ != 22 or minimum != 8 or maximum != 255 or count != 7 or pad or present != 0x7f:
        raise ValueError("bad XKM header")
    if len(data) < 12 + count * 8:
        raise ValueError("truncated XKM table")
    sections = set()
    intervals = []
    for i in range(count):
        header = data[12 + i * 8:20 + i * 8]
        section, form, size, offset = struct.unpack("<4H", header)
        if section > 6 or section in sections or form != 1 or offset < 12 + count * 8 or size < 8 or offset + size > len(data):
            raise ValueError("bad XKM section")
        if data[offset:offset + 8] != header:
            raise ValueError("mismatched XKM section header")
        sections.add(section)
        intervals.append((offset, offset + size))
    end = 12 + count * 8
    for start, stop in sorted(intervals):
        if start != end:
            raise ValueError("overlap or gap in XKM sections")
        end = stop
    if end != len(data):
        raise ValueError("trailing XKM bytes")
    return sorted(sections)


def corruptions(data):
    yield data[:11]
    yield data[:16]
    yield bytes([0]) + data[1:]
    changed = bytearray(data)
    changed[8] &= ~1
    yield changed
    changed = bytearray(data)
    changed[12:14] = bytes([7, 0])
    yield changed
    changed = bytearray(data)
    offset = struct.unpack_from("<H", changed, 18)[0]
    changed[offset] ^= 1
    yield changed
    yield data[:-1]
    yield data + b"trailing"


def refusal_checks(data):
    for bad in corruptions(data):
        try:
            check_xkm(bad)
        except ValueError:
            continue
        raise ValueError("accepted corrupt XKM")
    return 8


def build(inputs, xlib, proto):
    if BUILD.is_symlink():
        raise ValueError("symlinked output")
    BUILD.mkdir(exist_ok=True)
    output = BUILD / "keymap"
    if output.exists() or output.is_symlink():
        raise ValueError("occupied keymap output")
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", prefix="keymap-", dir=BUILD, delete=False) as receipt:
        record = {"checks": [], "pins": PINS,
                  "sources": {name: digest(HERE / name) for name in ("keymap.py", "keymap-check.c")}}
        print(receipt.name, flush=True)
        try:
            with tempfile.TemporaryDirectory(prefix="keymap-", dir=BUILD) as directory:
                work = Path(directory)
                sources(inputs, work)
                env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": directory}
                def run(args):
                    r = subprocess.run([str(a) for a in args], cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                    record["checks"].append({"command": [str(a).replace(directory, "/keymap") for a in args], "status": r.returncode})
                    if len(r.stdout) + len(r.stderr) > 4 * 1024 * 1024 or r.returncode:
                        raise ValueError(f"status {r.returncode} " + (r.stdout + r.stderr).decode(errors="replace")[-12000:])
                    return r.stdout
                lib = work / "libxkbfile-1.2.0"
                comp = work / "xkbcomp-1.4.7"
                config = work / "xkeyboard-config-2.44"
                (work / "config.h").write_text('#define HAVE_REALLOCF 1\n#define HAVE_STRNDUP 1\n#define HAVE_STRDUP 1\n#define HAVE_STRCASECMP 1\n#define HAVE_ASPRINTF 1\n#define HAVE_UNLOCKED_STDIO 1\n#define PACKAGE_VERSION "1.4.7"\n')
                cc = ["/usr/bin/clang", "-Os", "-ftrivial-auto-var-init=zero", "-DHAVE_CONFIG_H", "-I" + directory, "-I" + str(lib / "include"), "-I" + str(lib / "include/X11/extensions"), "-I" + str(xlib / "include"), "-I" + str(proto / "include"), '-DDFLT_XKB_CONFIG_ROOT=""', "-ffile-prefix-map=" + directory + "=/keymap"]
                # The tarball ships its generated parser. No build generators run.
                objects = []
                for root in (lib / "src", comp):
                    for source in sorted(root.glob("*.c")):
                        obj = work / (root.parent.name + "-" + source.stem + ".o")
                        run(cc + ["-c", source, "-o", obj])
                        objects.append(obj)
                tool = work / "xkbcomp"
                run(["/usr/bin/clang", *objects, "-L" + str(xlib / "lib"), "-lX11", "-o", tool])
                record["host"] = {"compiler": run(["/usr/bin/clang", "--version"]).decode(), "xkbcomp": run([tool, "-version"]).decode(),
                    "Xlib": digest(xlib / "lib/libX11.6.dylib"),
                    "headers": {str(root.parent.name + "/" + str(path.relative_to(root))): digest(path)
                                for root in (xlib / "include", proto / "include")
                                for path in sorted(root.rglob("*.h"))}}
                text = work / "aether-us.xkb"
                text.write_text(KEYMAP)
                image = work / "aether-us.xkm"
                run([tool, "-w", "0", "-I", "-I" + str(config), "-xkm", text, image])
                record["sections"] = check_xkm(image.read_bytes())
                record["bad_xkm_refusals"] = refusal_checks(image.read_bytes())
                if digest(image) != OUTPUT_PIN:
                    raise ValueError("changed generated keymap")
                record["output_before_pin"] = digest(image)
                repeated = work / "repeat.xkm"
                run([tool, "-w", "0", "-I", "-I" + str(config), "-xkm", text, repeated])
                if image.read_bytes() != repeated.read_bytes():
                    raise ValueError("nondeterministic XKM serialization")
                # Independently load and serialize it through libxkbfile.
                loaded = work / "loaded.xkb"
                run([tool, "-w", "0", "-xkb", image, loaded])
                run([tool, "-w", "0", "-I", "-I" + str(config), "-xkm", loaded, work / "roundtrip.xkm"])
                record["roundtrip_sections"] = check_xkm((work / "roundtrip.xkm").read_bytes())
                verifier = work / "keymap-check"
                libobjects = [o for o in objects if o.name.startswith("libxkbfile-")]
                run(cc + [HERE / "keymap-check.c", *libobjects,
                          "-L" + str(xlib / "lib"), "-lX11", "-o", verifier])
                run([verifier, image])
                run([verifier, work / "roundtrip.xkm"])
                record["semantic_checks"] = ["a", "A", "q", "Return", "space"]
                stage = work / "stage"
                stage.mkdir()
                shutil.copyfile(image, stage / image.name)
                (stage / "aether-us.xkb").write_text(KEYMAP)
                for name in PINS:
                    shutil.copyfile(work / name / "COPYING", stage / ("COPYING-" + name))
                record["output"] = {"bytes": image.stat().st_size, "sha256": digest(image)}
                stage.rename(output)
                print(json.dumps(record["output"]))
        except Exception as error:
            record["failure"] = str(error)
            raise
        finally:
            json.dump(record, receipt, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--xlib", type=Path, default=Path("/opt/homebrew/opt/libx11"))
    parser.add_argument("--proto", type=Path, default=Path("/opt/homebrew/opt/xorgproto"))
    args = parser.parse_args()
    build(args.inputs.resolve(), args.xlib.resolve(), args.proto.resolve())
