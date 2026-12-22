# SPDX-License-Identifier: BSD-2-Clause
"""Build the Go peer and the native full-module I/O object offline."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import fit
spec = importlib.util.spec_from_file_location('sdk', HERE.parent / 'sdk.py')
sdk_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sdk_module)

def build(sdk, overlay, out, terminal=False, dual_terminal=False):
    tools = sdk_module.sdk_tools(sdk)
    out.mkdir(exist_ok=False, parents=True)
    records = []
    def run(args, **kwargs):
        p = subprocess.run(list(map(str,args)), capture_output=True, text=True, timeout=180, **kwargs)
        records.append({'command':list(map(str,args)), 'status':p.returncode})
        if p.returncode:
            (out / 'failure.log').write_text((p.stdout+p.stderr)[-8192:])
            raise ValueError('command failed, see failure.log')
        return p.stdout+p.stderr
    try:
        run([tools['clang'],'--no-default-config','--target=x86_64-linux-musl','-nostdinc','-isystem',sdk/'stage/usr/include','-isystem',overlay/'sysroot/usr/include','-Os','-ffunction-sections','-fdata-sections','-std=c11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-c',HERE/'module-io.c','-o',out/'module-io.o'])
        run(['/usr/bin/clang','-std=c11','-D_DARWIN_C_SOURCE','-Wall','-Wextra','-Werror',HERE/'test_module_io.c','-o',out/'io-test'])
        (out/'io-host.log').write_text(run([out/'io-test'])+'descriptor, framing, admission and readiness controls passed\n')
        archive=fit.ROOT / '.deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz'
        with archive.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=fit.PIN: raise ValueError('Go pin')
        with tempfile.TemporaryDirectory(dir=out) as directory:
            stage=Path(directory)
            with tarfile.open(archive) as archive: archive.extractall(stage,filter='data')
            receipt={'checks':[]}
            (out/'go.elf').write_bytes(fit.build(stage,receipt,'dual-terminal' if dual_terminal else 'terminal' if terminal else 'standalone'))
            (out/'go-receipt.json').write_text(json.dumps(receipt,indent=2))
            suite=stage/'suite';(suite/'runtime').mkdir(parents=True)
            (suite/'go.mod').write_text('module aether\n\ngo 1.27.2\n')
            for name in ('client.go','client_test.go'):shutil.copyfile(HERE/name,suite/name)
            if terminal:
                (suite/'client.go').write_text(fit.terminal_source((suite/'client.go').read_text()))
                tests=(suite/'client_test.go').read_text()
                tests=tests[:tests.index('func TestWindowPair(')]
                tests += (HERE/'terminal_test.go.in').read_text()
                (suite/'client_test.go').write_text(tests)
            if dual_terminal:
                (suite/'client.go').write_text(fit.dual_terminal_source((suite/'client.go').read_text()))
                (suite/'client_test.go').write_text((suite/'client_test.go').read_text().replace('Aether Status', 'Aether Terminal 2'))
            shutil.copyfile(HERE/'host.go.in',suite/'runtime/host.go')
            env=dict(os.environ,GOROOT=str(stage/'go'),GOOS='darwin',GOARCH='arm64',GOTOOLCHAIN='local',GOCACHE=str(stage/'host-cache'),GOENV='off',GOPROXY='off',GOSUMDB='off',GOWORK='off',CGO_ENABLED='0')
            (out/'host.log').write_text(run([stage/'go/bin/go','-C',suite,'test','-p','2','-v','./...'],env=env))
    finally:
        (out/'receipt.json').write_text(json.dumps(records,indent=2))

if __name__=='__main__':
    args=sys.argv[1:]
    dual_terminal='--dual-terminal' in args
    if dual_terminal: args.remove('--dual-terminal')
    terminal='--terminal' in args
    if terminal: args.remove('--terminal')
    build(*map(lambda p:Path(p).resolve(),args),terminal=terminal,dual_terminal=dual_terminal)
