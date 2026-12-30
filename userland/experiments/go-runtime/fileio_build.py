# SPDX-License-Identifier: BSD-2-Clause
"""Build only the ABI 9 Go parent. Never execute or install the image."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

import fit

HERE = fit.HERE
CLIENT = HERE / 'fileio'
NATIVE = CLIENT / 'native'
RUNTIME = HERE / 'freestanding/runtime'
RUNTIME_GO = ['runtime.go', 'native.go', 'heap.go', 'bytes.go', 'sched.go']
SOURCES = [RUNTIME / name for name in RUNTIME_GO + ['sched.s']] + [
    HERE / 'ordinary/sys.s', NATIVE / 'channel.s', CLIENT / 'client.go', CLIENT / 'parent.go',
    NATIVE / 'channel.go.in', NATIVE / 'transport.go.in', NATIVE / 'main.go.in']


def inspect(symbols, code):
    fit.check(not re.search(r'SYSCALL|SYSENTER|morestack|runtime.newobject|runtime.malloc', code),
              'unexpected runtime dependency')
    calls = re.findall(r'\bMOVL \$(0x[0-9a-f]+), AX\s*\n[^\n]*\bINT \$0x81', code)
    fit.check(sorted(calls) == sorted(['0x1009e', '0x100e7', '0x24001', '0x24002', '0x20005', '0x1fffe'])
              and code.count('INT $0x81') == 6, 'unexpected file client traps ' + str(calls))
    tls = re.search(r'^\s*([0-9a-f]+)\s+16 D runtime.tlsInit$', symbols, re.M)
    entry = re.search(r'^\s*([0-9a-f]+)\s+\d+ T _aether_start$', symbols, re.M)
    fit.check(tls and entry, 'missing startup symbols')
    return int(tls[1], 16), int(entry[1], 16)


def build(stage, receipt):
    go = stage / "go/bin/go"
    env = dict(PATH=os.environ["PATH"], HOME=str(stage), GOROOT=str(stage / "go"),
               GOOS="linux", GOARCH="amd64", GOAMD64="v1", CGO_ENABLED="0", GOENV="off", GOMAXPROCS="2",
               GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off", GOWORK="off",
               GOCACHE=str(stage / "cache"), ZIG_GLOBAL_CACHE_DIR=str(stage / "zig-global"),
               ZIG_LOCAL_CACHE_DIR=str(stage / "zig-local"))

    def run(*args):
        result = subprocess.run(args, cwd=stage, env=env, capture_output=True, text=True, timeout=180)
        receipt["checks"].append([list(map(str, args)), result.returncode])
        output = result.stdout + result.stderr
        fit.check(result.returncode == 0, output[:4096])
        return output

    fit.check(run(go, "env", "GOVERSION").strip() == "go1.27.2", "wrong compiler")
    for path in SOURCES:
        (stage / path.name.removesuffix('.in')).write_bytes(path.read_bytes())
    trim = ['-trimpath', str(stage) + '=>aether']
    asm = [go, 'tool', 'asm', '-p', 'runtime', *trim, '-I', 'go/pkg/include']
    assembly = ['channel.s', 'sched.s', 'sys.s']
    run(*asm, '-gensymabis', '-o', 'symabis', *assembly)
    compile_go = [go, 'tool', 'compile', *trim, '-wb=false']
    run(*compile_go, '-p', 'runtime', '-+', '-symabis', 'symabis', '-o', 'runtime.a',
        *RUNTIME_GO, 'channel.go')
    for name in assembly:
        run(*asm, '-o', name + '.o', name)
    run(go, 'tool', 'pack', 'r', 'runtime.a', *[n + '.o' for n in assembly])
    imports = 'packagefile runtime=runtime.a\npackagefile aether/fileio=fileio.a\n'
    (stage / 'imports').write_text(imports + 'importmap aether/runtime=runtime\n')
    (stage / 'linkimports').write_text(imports)
    run(*compile_go, '-p', 'aether/fileio', '-importcfg', 'imports', '-o', 'fileio.a',
        'client.go', 'parent.go', 'transport.go')
    run(*compile_go, '-p', 'main', '-importcfg', 'imports', '-o', 'main.a', 'main.go')
    run(go, 'tool', 'link', '-importcfg', 'linkimports', '-E', '_aether_start', '-T', '0x201000',
        '-B', 'none', '-buildid=', '-w', '-o', 'raw', 'main.a')
    tls, entry = inspect(run(go, 'tool', 'nm', '-size', 'raw'), run(go, 'tool', 'objdump', 'raw'))
    image = fit.bind_tls((stage / 'raw').read_bytes(), tls, entry)
    (stage / 'aether.elf').write_bytes(image)
    receipt['loader'] = run('zig', 'test', '--dep', 'native_elf',
                            '-Mroot=' + str(HERE / 'ordinary/admission.zig'),
                            '-Mnative_elf=' + str(fit.ROOT / 'kernel/native_elf.zig'))
    fit.check('Go: ordinary file=' in receipt['loader'], 'missing admission result')
    return image


def inventory():
    inputs = [*SOURCES, Path(__file__).resolve(), HERE / 'fit.py', HERE / 'ordinary/admission.zig',
              fit.ROOT / 'kernel/native_elf.zig']
    return {str(p.relative_to(fit.ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}


def main(archive, output):
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    receipt = dict(compiler_archive=fit.PIN, checks=[], guest='not-run', profile='abi9-file-parent')
    try:
        receipt['sources'] = inventory()
        with tempfile.TemporaryDirectory(dir=output) as work:
            stage = Path(work).resolve()
            with archive.open('rb') as source:
                fit.check(hashlib.file_digest(source, 'sha256').hexdigest() == fit.PIN, 'wrong SDK archive')
                source.seek(0)
                with tarfile.open(fileobj=source, mode='r:gz') as sdk:
                    sdk.extractall(stage, filter='data')
            image = build(stage, receipt)
        fit.check(inventory() == receipt['sources'], 'source drift')
        receipt.update(bytes=len(image), sha256=hashlib.sha256(image).hexdigest())
        (output / 'parent.elf').write_bytes(image)
    except Exception as error:
        receipt['failure'] = str(error)
        raise
    finally:
        (output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(receipt['loader'], receipt['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    main(args.archive, args.output)
