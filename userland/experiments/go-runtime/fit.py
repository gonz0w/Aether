# SPDX-License-Identifier: BSD-2-Clause
"""Build and check one freestanding amd64 Go application. Never execute the ELF."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PIN = "76812b213b1b2302c978d28fa52fa92d541704b9e7d9d5db8002c50e4018c4c5"
PH = struct.Struct("<II6Q")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def bind_tls(raw, address, entry=0x201000):
    """Extend the pinned linker's PHDR in header padding. No LOAD bytes move."""
    data = bytearray(raw)
    check(struct.unpack_from("<QQQ", data, 24) == (entry, 64, 344), "unexpected ELF layout")
    check(struct.unpack_from("<4H", data, 54) == (56, 5, 64, 16), "unexpected header counts")
    headers = [PH.unpack_from(data, 64 + i * PH.size) for i in range(5)]
    check([h[0] for h in headers] == [6, 1, 1, 1, 0x6474e551], "unexpected segments")
    check(headers[0][5:7] == (280, 280), "unexpected PHDR extent")
    _, flags, offset, base, _, size, _, _ = headers[3]
    check(flags == 6 and base <= address <= base + size - 16 and address % 8 == 0,
          "TLS is not initialized writable data")
    pos = offset + address - base
    check(struct.unpack_from("<QQ", data, pos) == (0, 0x414554484552), "bad TLS initializer")
    # The section table immediately follows the old program headers.
    end = 344 + 16 * 64
    check(data[end:end + 56] == bytes(56), "occupied header padding")
    data[400:end + 56] = data[344:end]
    struct.pack_into("<Q", data, 40, 400)
    struct.pack_into("<H", data, 56, 6)
    struct.pack_into("<QQ", data, 64 + 32, 336, 336)
    PH.pack_into(data, 344, 7, 4, pos, address, address, 16, 16, 8)
    return data


def inspect_code(symbols, code, bounded=False):
    text = set(re.findall(r"^TEXT (\S+)\(SB\)", code, re.M))
    allowed = {
        "_aether_start", "go:textfipsstart", "go:textfipsend", "main.main", "main.exercise",
        "main.producer", "main.collector", "main.makeNode",
        "main.commandExchange", "main.sendRequest", "main.receive", "main.helperExercise", "main.buildCommand", "main.frame", "main.progress",
    }
    allowed.update("runtime." + name for name in (
        "newobject", "allocate", "makeslice", "growslice", "slicebytetostring", "stringtoslicebyte",
        "panicunsafestringlen", "panicunsafestringnilptr", "panicunsafeslicelen", "panicunsafeslicenilptr", "memequal", "memequal8", "concatbyte2", "mallocgc", "sweep", "GC", "scan", "mallocgcSmallScanNoHeaderSC2",
        "newproc", "Sleep", "Run", "start", "Gosched", "ClockControls",
        "memequal64", "memequal128", "panicBounds", "panicdivide", "trampoline",
        "read1.abi0", "yield.abi0", "write1.abi0", "exit.abi0", "readClock.abi0", "waitClock.abi0",
        "swap.abi0", "stackPointer.abi0", "trampolinePC.abi0", "globals.abi0"))
    if bounded:
        allowed.difference_update(("main.sendRequest", "main.receive"))
        allowed.update("main." + name for name in (
            "reader", "watchdog", "(*stream).send", "(*stream).read", "(*exchange).run",
            "(*document).classify", "(*document).decode", "scalar"))
    check(text == allowed, f"unexpected executable closure: {text ^ allowed}")
    check(not re.search(r"SYSCALL|SYSENTER|morestack", code), "unexpected runtime dependency")
    check(re.findall(r"\bINT (\S+)", code) == ["$0x81"] * 7 + ["$0x3"] * 2, "unexpected traps")
    for instruction in ("CMPQ SP, $0x800c000", "LEAQ runtime.tlsInit+8(SB), SI",
                        "MOVL $0x1002, DI", "MOVL $0x1009e, AX", "MOVL $0x21001, AX",
                        "MOVL $0x100e7, AX", "MOVL $0x21000, AX", "MOVL $0x1fffe, AX", "MOVQ FS:0xfffffff8, R14",
                        "MOVQ R12, runtime.grant(SB)", "MOVL $0x28013, AX", "MOVL $0x28014, AX",
                        "CALL runtime.mallocgcSmallScanNoHeaderSC2(SB)", "CALL runtime.GC(SB)",
                        "CALL main.exercise(SB)", "CALL runtime.swap.abi0(SB)"):
        check(instruction in code, "missing " + instruction)
    check(code.count("CALL runtime.newproc(SB)") == (4 if bounded else 2), "missing compiler goroutine starts")
    # This is a closed, nonrecursive program. Even summing all frame
    # reservations and saved BPs/return addresses fits a single 8 KiB stack.
    frames = re.findall(r"\bSUBQ \$(0x[0-9a-f]+), SP", code)
    check(frames and sum(int(n, 16) for n in frames) + len(text) * 16 < 8192, "stack bound")
    check(re.search(r"\s32768 B runtime.stacks$", symbols, re.M), "missing four stacks")
    start = re.search(r"^\s*([0-9a-f]+)\s+\d+ T _aether_start$", symbols, re.M)
    check(start is not None, "missing entry")
    check(re.search(r"\s65536 B runtime.slots$", symbols, re.M), "missing bounded BSS")
    match = re.search(r"^\s*([0-9a-f]+)\s+16 D runtime.tlsInit$", symbols, re.M)
    check(match is not None, "missing TLS")
    return int(match[1], 16), int(start[1], 16)


def build(stage, receipt, command_profile=False, ordinary=False, bounded=False):
    check(not bounded or not (ordinary or command_profile), "mixed worker profiles")
    check(not (command_profile and ordinary), "ordinary runner cannot select command authority")
    go = stage / "go/bin/go"
    env = dict(PATH=os.environ["PATH"], HOME=str(stage), GOROOT=str(stage / "go"),
               GOOS="linux", GOARCH="amd64", GOAMD64="v1", CGO_ENABLED="0", GOENV="off",
               GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off", GOWORK="off",
               GOCACHE=str(stage / "cache"), ZIG_GLOBAL_CACHE_DIR=str(stage / "zig-global"),
               ZIG_LOCAL_CACHE_DIR=str(stage / "zig-local"))

    def run(*args):
        result = subprocess.run(args, cwd=stage, env=env, capture_output=True, text=True, timeout=180)
        receipt["checks"].append([list(map(str, args)), result.returncode])
        output = result.stdout + result.stderr
        check(result.returncode == 0, output[:4096])
        return output

    check(run(go, "env", "GOVERSION").strip() == "go1.27.2", "wrong compiler")
    sources = HERE / "freestanding"
    for name in ("runtime.go", "stream.go", "command.s", "native.go", "heap.go", "bytes.go", "sched.go", "sched.s", "entry.s"):
        shutil.copyfile(sources / "runtime" / name, stage / name)
    shutil.copyfile(HERE / "sys_aether_amd64.s", stage / "sys.s")
    shutil.copyfile(sources / "main.go", stage / "main.go")
    for name in ("command.go", "exercise.go", "helper.go", "helper_exercise.go"):
        shutil.copyfile(sources / name, stage / name)
    if bounded:
        port = HERE / "fvwmcommand"
        query, = [line[1:] for line in (port / "readonly.patch").read_text().splitlines()
                  if line.startswith("+const filesQuery = ")]
        (stage / "command.go").write_text((port / "bounded/native.go").read_text() + "\n" + query + "\n")
        shutil.copyfile(port / "bounded/exchange.go", stage / "exchange.go")
    if ordinary:
        for name in ("entry.s", "sys.s"):
            shutil.copyfile(HERE / "ordinary" / name, stage / name)
    if command_profile and command_profile not in ("installed", "fvwmcommand"):
        for origin, target in (("client.go", "main.go"), ("entry.s", "entry.s"), ("sys.s", "sys.s"), ("stream.go", "stream.go")):
            shutil.copyfile(HERE / "mfl" / (("standalone" if command_profile in ("terminal", "dual-terminal") else command_profile) + "/client.go" if command_profile in ("live", "standalone", "terminal", "dual-terminal") and origin == "client.go" else origin), stage / target)
    if command_profile in ("installed", "fvwmcommand"):
        for origin, target in (("client.go", "main.go"), ("entry.s", "entry.s"), ("sys.s", "sys.s"), ("stream.go", "stream.go")):
            shutil.copyfile(HERE / "installed" / origin, stage / target)
    if command_profile == "fvwmcommand":
        from fvwmcommand.target.port import assemble
        assemble(stage, HERE, faults=receipt.get("command_faults", False))
    if command_profile == "terminal":
        (stage / "main.go").write_text(terminal_source((stage / "main.go").read_text()))
    if command_profile == "dual-terminal":
        (stage / "main.go").write_text(dual_terminal_source((stage / "main.go").read_text()))
    assembly = ["sys", "entry", "sched"] + ([] if command_profile else ["command"])
    trim = ["-trimpath", str(stage) + "=>aether"]
    asm = [go, "tool", "asm", "-p", "runtime", *trim, "-I", "go/pkg/include"]
    run(*asm, "-gensymabis", "-o", "symabis", *[n + ".s" for n in assembly])
    run(go, "tool", "compile", *trim, "-p", "runtime", "-+", "-symabis", "symabis",
        "-o", "runtime.a", "-wb=false", "runtime.go", "native.go", "stream.go", "heap.go", "bytes.go", "sched.go")
    for name in assembly:
        run(*asm, "-o", name + ".o", name + ".s")
    run(go, "tool", "pack", "r", "runtime.a", *[n + ".o" for n in (assembly if command_profile else ["entry", "sys", "sched", "command"])])
    imports = "packagefile runtime=runtime.a\n"
    (stage / "imports").write_text(imports + "importmap aether/runtime=runtime\n")
    (stage / "linkimports").write_text(imports)
    run(go, "tool", "compile", *trim, "-p", "main", "-importcfg", "imports", "-o", "main.a", "-wb=false", *(["main.go"] if command_profile else ["main.go", "exercise.go", "helper.go", "helper_exercise.go", "command.go"]), *(["exchange.go"] if bounded else []))
    run(go, "tool", "link", "-importcfg", "linkimports", "-E", "_aether_start", "-T", "0x201000",
        "-B", "none", "-buildid=", "-w", "-o", "raw", "main.a")
    inspector = (lambda symbols, code: inspect_code(symbols, code, True)) if bounded else inspect_code
    if ordinary:
        import ordinary_build
        inspector = ordinary_build.inspect_code
    if command_profile:
        import importlib.util
        spec = importlib.util.spec_from_file_location("mfl_inspect", HERE / "mfl/codecheck.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        inspector = (lambda symbols, code: module.code(symbols, code, ("main.windowEvent", "main.windowPair", "main.receiveBanner"))) if command_profile in ("standalone", "terminal", "dual-terminal") else (lambda symbols, code: module.code(symbols, code, ("main.windowEvent",))) if command_profile == "live" else module.code
    if command_profile in ("installed", "fvwmcommand"):
        from installed.build import inspect_code as installed_inspect
        inspector = installed_inspect
    if command_profile == "fvwmcommand":
        from fvwmcommand.target.port import inspect_code as inspector
    symbols = run(go, "tool", "nm", "-size", "raw")
    tls, entry = inspector(symbols, run(go, "tool", "objdump", "raw"))
    image = bind_tls((stage / "raw").read_bytes(), tls, entry)
    (stage / "aether.elf").write_bytes(image)
    receipt["sha256"] = hashlib.sha256(image).hexdigest()
    receipt["tls"] = hex(tls)
    inspector(run(go, "tool", "nm", "-size", "aether.elf"), run(go, "tool", "objdump", "aether.elf"))
    receipt["loader"] = run("zig", "test", "--dep", "native_elf", "-Mroot=" + str(HERE / ("ordinary/admission.zig" if ordinary else "admission.zig")),
                            "-Mnative_elf=" + str(ROOT / "kernel/native_elf.zig"))
    check("Go: " in receipt["loader"], "no admission result")

    if command_profile or bounded:
        receipt.setdefault("host", "separate host controls")
        return bytes(image)

    # Compile the program and allocator again with only the two I/O calls replaced.
    host = stage / "host"
    (host / "runtime").mkdir(parents=True)
    (host / "go.mod").write_text("module aether\n\ngo 1.27.2\n")
    for name in ("main.go", "main_test.go", "command.go", "command_test.go", "helper.go", "helper_test.go", "runtime/runtime.go", "runtime/heap.go", "runtime/heap_test.go"):
        shutil.copyfile(sources / name, host / name)
    shutil.copyfile(sources / "runtime/host.go.in", host / "runtime/host.go")
    env.update(GOOS="darwin", GOARCH="arm64")
    receipt["host"] = run(go, "-C", "host", "test", "-p", "2", "-v", "./...")
    check(all("--- PASS: " + name in receipt["host"] for name in ("TestProgram", "TestTracing", "TestSpans", "TestFrames", "TestCommandExchange")),
          "host test did not run")
    return bytes(image)


def main(archive, bounded=False):
    output = HERE / "build"
    output.mkdir(exist_ok=True)
    result = {"checks": [], "compiler_archive": PIN}
    with tempfile.NamedTemporaryFile(mode="w", dir=output, suffix=".json", delete=False) as receipt:
        print(receipt.name, flush=True)
        try:
            with tempfile.TemporaryDirectory(dir=output) as work:
                stage = Path(work)
                with open(archive, "rb") as source:
                    check(hashlib.file_digest(source, "sha256").hexdigest() == PIN, "wrong SDK archive")
                    source.seek(0)
                    with tarfile.open(fileobj=source, mode="r:gz") as sdk:
                        sdk.extractall(stage, filter="data")
                image = build(stage, result, bounded=bounded)
            print(result["loader"], result["host"], result["sha256"])
            return image
        except Exception as error:
            result["failure"] = str(error)
            raise
        finally:
            json.dump(result, receipt, indent=2)


if __name__ == "__main__":
    main(sys.argv[1])


def terminal_source(source):
    """Select one managed terminal without changing the recovery fixture source."""
    start = source.index("func windowPair() int32 {")
    stop = source.index("//go:nosplit\nfunc receiveBanner", start)
    return source[:start] + """func windowPair() int32 {
    id, name := windowEvent()
    if id == 0 || name != 1 { return 80 }
    return 0
}

""" + source[stop:]


def dual_terminal_source(source):
    """Observe the two independently managed terminal titles."""
    return source.replace('Aether Status', 'Aether Terminal 2')
