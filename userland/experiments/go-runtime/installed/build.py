# SPDX-License-Identifier: BSD-2-Clause
"""Build the installed command client using the pinned compiler, without execution."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import fit

def inspect_code(symbols, code, fvwm=False):
    names = set(re.findall(r'^TEXT (\S+)\(SB\)', code, re.M))
    allowed = {'_aether_start', 'go:textfipsstart', 'go:textfipsend'}
    allowed.update('main.' + n for n in ('main','word','put','move','exchange','send','line','validate'))
    allowed.update('runtime.'+n for n in ('allocate','mallocgc','newobject','makeslice','slicebytetostring','stringtoslicebyte','memmove','memequal','memequal8','memequal64','memequal128','memequal_varlen','panicBounds','panicdivide','GC','scan','sweep','panicunsafestringlen','panicunsafestringnilptr','panicunsafeslicelen','panicunsafeslicenilptr','read1.abi0','write1.abi0','yield.abi0','exit.abi0','call.abi0','globals.abi0','stackPointer.abi0'))
    if fvwm:
        allowed -= {"main.exchange", "main.send", "main.line"}
        allowed.update("main." + n for n in (
            "startupArgs", "rpc", "(*document).classify", "(*document).decode", "scalar",
            "(*exchange).run", "(*stream).send", "(*stream).read", "query",
            "run", "parse", "requestOnce", "output", "render", "statusError",
            "withinDeadline", "before", "now"))
    fit.check(names <= allowed, 'unexpected installed code '+str(names-allowed))
    fit.check({'main.main','main.rpc' if fvwm else 'main.exchange','main.validate','runtime.call.abi0'} <= names, 'missing installed control')
    fit.check(not re.search(r'SYSCALL|SYSENTER|morestack|runtime.newproc|runtime.readClock',code),'unexpected dependency')
    fit.check(len(re.findall(r'\bINT \$0x81',code)) == 6,'unexpected trap count')
    body=code.split('TEXT runtime.call.abi0(SB)',1)[1].split('TEXT ',1)[0]
    instructions=[line.strip() for line in re.findall(r'0x[0-9a-f]+\s+[0-9a-f]+\s+([^\n]+)',body)]
    trap=instructions.index('INT $0x81')
    fit.check(instructions[trap-2:trap] == ['XORQ R8, R8','XORQ R9, R9'], 'reserved syscall operands')
    frames = re.findall(r'\bSUBQ \$(0x[0-9a-f]+), SP',code)
    fit.check(sum(int(n,16) for n in frames)+len(names)*16 <8192,'installed stack bound')
    tls = re.search(r'^\s*([0-9a-f]+)\s+16 D runtime.tlsInit$',symbols,re.M)
    entry = re.search(r'^\s*([0-9a-f]+)\s+\d+ T _aether_start$',symbols,re.M)
    fit.check(tls is not None and entry is not None,'missing TLS/entry')
    return int(tls[1],16),int(entry[1],16)

def build(archive, output):
    output.parent.mkdir(parents=True,exist_ok=True)
    metadata = output.with_suffix('.json')
    fit.check(output != metadata and not any(p.exists() or p.is_symlink()
              for p in (output, metadata)), 'fresh output and receipt required')
    receipt={'profile':'aether-installed-af-unix-v1','compiler_archive':fit.PIN,'checks':[],'guest':'not-run'}
    try:
        with tempfile.TemporaryDirectory(dir=output.parent) as temp:
            stage=Path(temp)
            with archive.open('rb') as source:
                fit.check(hashlib.file_digest(source,'sha256').hexdigest()==fit.PIN,'wrong compiler archive')
                source.seek(0)
                with tarfile.open(fileobj=source,mode='r:gz') as bundle:bundle.extractall(stage,filter='data')
            image=fit.build(stage,receipt,command_profile='installed')
            suite=stage/'host'
            (suite/'runtime').mkdir(parents=True)
            (suite/'go.mod').write_text('module aether\n\ngo 1.27.2\n')
            # The host linker applies a 792-byte nosplit chain limit including
            # its own GC barriers. Only the freestanding target uses nosplit.
            client = (HERE / 'client.go').read_text().replace('//go:nosplit\n', '')
            (suite / 'client.go').write_text(client)
            shutil.copyfile(HERE / 'client_test.go', suite / 'client_test.go')
            shutil.copyfile(HERE/'host.go.in',suite/'runtime/host.go')
            env=dict(os.environ,GOROOT=str(stage/'go'),GOOS='darwin',GOARCH='arm64',GOTOOLCHAIN='local',GOCACHE=str(stage/'host-cache'),GOENV='off',GOPROXY='off',GOSUMDB='off',GOWORK='off',CGO_ENABLED='0')
            result=subprocess.run([stage/'go/bin/go','-C',suite,'test','-p','2','-v','./...'],env=env,text=True,capture_output=True,timeout=180)
            receipt['host']=result.stdout+result.stderr
            fit.check(result.returncode==0,receipt['host'])
            with output.open('xb') as stream:
                stream.write(image)
            output.chmod(0o755)
            receipt['bytes']=len(image)
            receipt['sources']={str(p.relative_to(HERE.parent)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [HERE.parent/'fit.py',*sorted(HERE.glob('*.*')), *sorted((HERE.parent/'freestanding/runtime').glob('*.*'))]}
    except Exception as error:
        receipt['failure']=str(error)
        raise
    finally:
        with metadata.open('x') as stream:
            stream.write(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({k:receipt[k] for k in ('profile','bytes','sha256','loader')}))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    build(args.archive,args.output)
