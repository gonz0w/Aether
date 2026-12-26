# SPDX-License-Identifier: BSD-2-Clause
"""Build the ordinary write/exit Go fixture without running its ELF."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile
import tempfile

import fit


def inspect_code(symbols, code):
    names = set(re.findall(r"^TEXT (\S+)\(SB\)", code, re.M))
    allowed = {"_aether_start", "main.main", "runtime.Reserve", "runtime.allocate",
               "runtime.Write", "runtime.Exit", "runtime.panicBounds", "runtime.write1.abi0", "runtime.exit.abi0",
               "go:textfipsstart", "go:textfipsend"}
    fit.check(names <= allowed, f"unexpected ordinary executable closure: {names - allowed}")
    fit.check(not re.search(r"SYSCALL|SYSENTER|morestack|R12|runtime.grant|runtime.newproc", code),
              "ordinary startup depends on ungranted services")
    fit.check(re.findall(r"\bINT (\S+)", code) == ["$0x81"] * 3 + ["$0x3"] * 2,
              "unexpected ordinary traps")
    for instruction in ("CMPQ SP, $0x800c000", "MOVL $0x1009e, AX", "MOVL $0x10001, AX",
                        "MOVL $0x100e7, AX", "CALL main.main(SB)"):
        fit.check(instruction in code, "missing " + instruction)
    frames = re.findall(r"\bSUBQ \$(0x[0-9a-f]+), SP", code)
    fit.check(sum(int(n, 16) for n in frames) + len(names) * 16 < 8192, "ordinary stack bound")
    tls = re.search(r"^\s*([0-9a-f]+)\s+16 D runtime.tlsInit$", symbols, re.M)
    entry = re.search(r"^\s*([0-9a-f]+)\s+\d+ T _aether_start$", symbols, re.M)
    fit.check(tls is not None and entry is not None, "missing ordinary startup symbols")
    return int(tls[1], 16), int(entry[1], 16)


def main(archive, output):
    receipt = {"compiler_archive": fit.PIN, "checks": [], "profile": "ordinary-retained-stdout",
               "guest": "not-run"}
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        with tempfile.TemporaryDirectory(dir=output) as work:
            stage = Path(work)
            with archive.open("rb") as source:
                fit.check(hashlib.file_digest(source, "sha256").hexdigest() == fit.PIN, "wrong SDK archive")
                source.seek(0)
                with tarfile.open(fileobj=source, mode="r:gz") as sdk:
                    sdk.extractall(stage, filter="data")
            image = fit.build(stage, receipt, ordinary=True)
            receipt["bytes"] = len(image)
            receipt["source_sha256"] = {str(p.relative_to(fit.HERE)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [Path(__file__), fit.HERE / "fit.py", *sorted((fit.HERE / "ordinary").iterdir())]}
    except Exception as error:
        receipt["failure"] = str(error)
        raise
    finally:
        (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(receipt["loader"], receipt["sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    main(args.archive, args.output)
