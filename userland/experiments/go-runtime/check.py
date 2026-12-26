#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Assemble Aether runtime entry points and test their ABI with a safe host trap."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_disassembly(disassembly):
    bodies = dict(re.findall(r'^TEXT ([^ ]+)\(SB\)[^\n]*\n(.*?)(?=^TEXT|\Z)',
                             disassembly, re.M | re.S))
    require(set(bodies) == {'runtime.write1', 'runtime.exit'}, 'unexpected runtime entry points')
    write, exit_body = bodies['runtime.write1'], bodies['runtime.exit']
    for name, body, operation in (('write1', write, '0x21001'), ('exit', exit_body, '0x100e7')):
        require(body.count('INT $0x81') == 1, name + ' must contain one native interrupt')
        require(body.count('MOVL $' + operation + ', AX') == 1, name + ' operation mismatch')
        require('SYSCALL' not in body and 'CALL ' not in body, name + ' has an unexpected call')
    require('MOVL AX, 0x20(SP)' in write, 'write result offset mismatch')
    require('MOVQ 0x8(SP), DI' in write and 'MOVQ 0x10(SP), SI' in write,
            'write argument offsets mismatch')
    require('MOVL 0x18(SP), DX' in write, 'write length offset mismatch')
    require('MOVL 0x8(SP), DI' in exit_body, 'exit argument offset mismatch')
    require('UD2' in exit_body and 'JMP ' in exit_body and 'RET' not in exit_body,
            'exit terminal fallback mismatch')


def main():
    output = HERE / 'build'
    output.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix='go-runtime-result-', suffix='.json', dir=output, delete=False) as unique:
        receipt_path = Path(unique.name)
    receipt = {'result': 'failed', 'sources': {p.name: digest(p) for p in sorted(HERE.iterdir()) if p.is_file()},
               'checks': [], 'qualification': 'host ABI and object inspection only'}
    env = dict(os.environ, GOTOOLCHAIN='local', GOENV='off', GOPROXY='off',
               GOSUMDB='off', GOWORK='off', CGO_ENABLED='0', GOFLAGS='', GOEXPERIMENT='')
    go = shutil.which('go')
    if go is None:
        raise RuntimeError('local go executable is required')
    receipt['go_sha256'] = digest(Path(go).resolve())
    with tempfile.TemporaryDirectory(prefix='go-runtime-', dir=output) as temporary:
        stage = Path(temporary)
        env['GOCACHE'] = str(stage / 'cache')

        def run(args):
            result = subprocess.run(args, cwd=stage, env=env, capture_output=True, text=True, timeout=180)
            receipt['checks'].append({'command': [str(x) for x in args], 'code': result.returncode,
                                      'stdout': result.stdout, 'stderr': result.stderr})
            if result.returncode != 0:
                raise RuntimeError(result.stdout + result.stderr)
            return result.stdout

        try:
            version = run([go, 'env', 'GOVERSION']).strip()
            if version != 'go1.27.0':
                raise RuntimeError('this diagnostic is pinned to installed go1.27.0')
            goroot = Path(run([go, 'env', 'GOROOT']).strip())
            host = run([go, 'env', 'GOHOSTOS']).strip()
            if host not in ('darwin', 'linux'):
                raise RuntimeError('host ABI execution requires darwin or linux')
            receipt['host'] = {'os': host, 'machine': platform.machine()}
            env.update(GOOS=host, GOARCH='amd64', GOAMD64='v1')
            source = HERE / 'sys_aether_amd64.s'
            run([go, 'tool', 'asm', '-p', 'runtime', '-I', goroot / 'pkg/include',
                 '-o', stage / 'native.o', source])
            disassembly = run([go, 'tool', 'objdump', stage / 'native.o'])
            verify_disassembly(disassembly)
            # Preserve the source bytes and enable its explicit target tag in the host package.
            shutil.copyfile(source, stage / 'sys_amd64.s')
            shutil.copyfile(HERE / 'host_trap_amd64.s.in', stage / 'trap_amd64.s')
            shutil.copyfile(HERE / 'abi_test.go.in', stage / 'abi_test.go')
            (stage / 'go.mod').write_text('module runtimeprobe\n\ngo 1.27.0\n')
            result = run([go, 'test', '-p', '2', '-tags=aether',
                          '-asmflags=-D=AETHER_HOST_TEST', '-v', '.'])
            require(re.search(r'^--- PASS: TestWriteABI', result, re.M), 'write ABI test missing')
            require(re.search(r'^--- PASS: TestExitABI', result, re.M), 'exit ABI test missing')
            receipt['result'] = 'pass'
        except Exception as failure:
            receipt['failure'] = str(failure)
            raise
        finally:
            # Compact diagnostics survive any failed check, while generated binaries and caches do not.
            receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'result': receipt['result'], 'receipt': str(receipt_path)}))


if __name__ == '__main__':
    main()
