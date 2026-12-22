# SPDX-License-Identifier: BSD-2-Clause
"""Inspect the actual linked development manager without executing target code."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

import build


def main(image, sdk, output, full_loop=False):
    tools = build.sdk_tools(sdk)

    def run(tool, *args):
        return subprocess.check_output([tools[tool], *args, image],
                                       text=True, timeout=180)

    elf = run("readelf", "-h", "-l", "-d", "-r", "-W")
    build.check("Type:                              EXEC" in elf, "not EXEC")
    build.check("INTERP" not in elf and "DYNAMIC" not in elf, "dynamic image")
    build.check("There are no relocations" in elf, "runtime relocations")
    tls = re.findall(r"^\s*TLS\s+(.*)$", elf, re.M)
    build.check(len(tls) == 1, "expected one TLS segment")
    build.check(int(tls[0].split()[4], 16) == (4 if full_loop else 8), "TLS exceeds marker")
    imports = run("nm", "-u", "--extern-only").strip()
    build.check(not imports, "external imports")
    edges = {
        "_aesp_start": {"_start"},
        "_start": {"_start_c"},
        "_start_c": {"main", "__libc_start_main"},
        "main": {"__wrap_XOpenDisplay"},
        "__wrap_XOpenDisplay": {"aether_desktop_main", "_exit"},
        "_exit": {"_Exit"},
        "__wrap_poll": {"poll"},
        "_xcb_in_read_block": {"recv", "__wrap_poll"},
        "_xcb_out_send": {"_xcb_conn_wait"},
        "_xcb_conn_wait": {"writev", "__wrap_poll"},
    }
    if full_loop:
        del edges['__wrap_XOpenDisplay']
        edges['main'] = {'XOpenDisplay', 'HandleEvents'}
        edges['XOpenDisplay'] = {'_XConnectXCB'}
        edges['_XConnectXCB'] = {'__wrap_xcb_connect'}
        edges['__wrap_clock_gettime'] = set()
        edges['executeModuleDesperate'] = {'aether_module_launch', 'module_create'}
    sources = [*edges, "__init_tls", "__set_thread_area", "_Exit"]
    code = run("objdump", "-d", "--no-show-raw-insn",
               "--disassemble-symbols=" + ",".join(sources))
    bodies = dict(re.findall(r"^\w+ <([^>]+)>:\n(.*?)(?=^\w+ <|\Z)",
                             code, re.M | re.S))
    for caller, targets in edges.items():
        for target in targets:
            build.check("<" + target + ">" in bodies.get(caller, ""),
                        f"missing actual edge {caller} -> {target}")
    for name in ("__init_tls", "__set_thread_area", "_Exit"):
        build.check("int\t$0x81" in bodies.get(name, ""),
                    f"missing native interrupt in {name}")
    stream = subprocess.Popen([tools["objdump"], "-d", "--no-show-raw-insn", image],
                              stdout=subprocess.PIPE, text=True)
    digest = hashlib.sha256()
    native = 0
    failures = []
    for line in stream.stdout:
        digest.update(line.encode())
        native += bool(re.search(r"\bint\s+\$0x81\b", line))
        if re.search(r"\b(syscall|sysenter)\b", line):
            failures.append(line.strip())
    build.check(stream.wait(timeout=180) == 0, "disassembly failed")
    build.check(native and not failures, "non-native syscall instruction")
    receipt = {"image_sha256": build.digest(image), "bytes": image.stat().st_size,
               "tls_bytes": int(tls[0].split()[4], 16), "native_int_sites": native,
               "disassembly_sha256": digest.hexdigest(),
               "actual_edges": {k: sorted(v) for k, v in edges.items()},
               "linux_syscall_sites": failures, "guest_executed": False}
    output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps(receipt))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--sdk", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--full-loop", action="store_true")
    args = parser.parse_args()
    main(args.image.resolve(), args.sdk.resolve(), args.output.resolve(), args.full_loop)
