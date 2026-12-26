# SPDX-License-Identifier: BSD-2-Clause
"""Prepare one isolated ABI17 actual MFL/Go candidate. Boot requires its reviewed digest."""
import argparse,hashlib,json,os,shutil,struct,subprocess,sys,tarfile,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import fit
import build
ROOT=fit.ROOT
OUT=ROOT/'zig-out/go-mfl-414'
sys.path.insert(0,str(ROOT/'scripts'))
import deps,native_smoke

def digest(p):
 with Path(p).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def run(args,cwd=ROOT):
 p=subprocess.run(list(map(str,args)),cwd=cwd,capture_output=True,text=True,timeout=180)
 if len(p.stdout)+len(p.stderr)>4*1024*1024:raise ValueError("excess tool output")
 if p.returncode:raise ValueError((p.stdout+p.stderr)[-6000:])
 return p.stdout+p.stderr

def prepare(source,sdk,archive):
 deps.verify()
 if digest(archive)!=fit.PIN:raise ValueError('wrong Go archive')
 build.selected(source)
 OUT.mkdir(mode=0o700,parents=True,exist_ok=False)
 receipt={'go':{'checks':[]},'source':json.loads((HERE/'sources.json').read_text())}
 try:
  with tempfile.TemporaryDirectory(dir=OUT) as temp:
   stage=Path(temp)
   c=build.build(source,sdk,stage/'c')
   shutil.copyfile(c,OUT/'peer.elf')
   receipt['c']=json.loads((stage/'c/receipt.json').read_text())
   receipt['selected_sha256']=digest(stage/'c/selected.c')
   # Same generated dispatcher on the host. No native binary executes here.
   root=source.resolve()
   cc=['/usr/bin/clang','-Os','-ffunction-sections','-fdata-sections','-I',stage/'c','-I',root,'-DFVWM_MFL_STREAM_H','-DMFL_REQUEST_JSON_MAX=4088','-Wl,-dead_strip',stage/'c/selected.c',root/'modules/FvwmMFL/request.c',root/'libs/cJSON.c',root/'libs/background_plan.c',HERE/'host.c',HERE/'storage.c','-o',stage/'host']
   receipt['host_compile']=run(cc)
   receipt['host']=run([stage/'host'])
   # The Go constants must match actual upstream-generated replies.
   import re
   strings=re.findall(r'^const response\d+ = (".*")$',(HERE/'client.go').read_text(),re.M)
   expected=[json.loads(s).rstrip('\n') for s in strings]
   if receipt['host'].splitlines()!=expected:raise ValueError('Go reply contract diverges from actual dispatcher')
   with tarfile.open(archive) as tools:tools.extractall(stage,filter='data')
   image=fit.build(stage,receipt['go'],True)
   (OUT/'go.elf').write_bytes(image)
  owner=OUT/'owner.raw'
  run(['rustc','+1.98.0','--edition=2024','--target=x86_64-unknown-none','-C','opt-level=s','-C','panic=abort','-C','relocation-model=static','-C','link-arg=-T'+str(ROOT/'user/native-connections/large-linker.ld'),'-C','link-arg=--oformat=binary',HERE/'owner.rs','-o',owner])
  go=(OUT/'go.elf').read_bytes();peer=(OUT/'peer.elf').read_bytes();control=owner.read_bytes()
  (OUT/'native-c.bin').write_bytes(struct.pack('<8s4IQ',b'AENMX002',len(go),len(peer),len(go),len(control),0)+bytes(range(48))+go+peer+go+control)
  for name,dependency in [('admission','native_elf'),('bundle','native_launch')]:
   receipt[name]=run(['zig','test','--dep',dependency,'-Mroot='+str(HERE/(name+'.zig')),'-M'+dependency+'='+str(ROOT/'kernel'/(dependency+'.zig'))],OUT)
  run(['zig','build','-j2','-Dsmp=false','-Dnative-c-image='+str(OUT/'native-c.bin'),'-p',OUT,'--cache-dir',OUT/'local','--global-cache-dir',OUT/'global'])
  run(['xorriso','-osirrox','on','-indev',OUT/'aether.iso','-extract','/boot/native-c.bin',OUT/'embedded.bin'])
  if (OUT/'embedded.bin').read_bytes()!=(OUT/'native-c.bin').read_bytes():raise ValueError('ISO envelope differs')
  build.selected(source)
  print(json.dumps(identity(),sort_keys=True,indent=2));print('Review candidate',candidate())
 except Exception as error:receipt['failure']=str(error);raise
 finally:
  output=HERE.parent/'build';output.mkdir(exist_ok=True)
  with tempfile.NamedTemporaryFile(mode='w',prefix='mfl-',suffix='.json',dir=output,delete=False) as f:json.dump(receipt,f,indent=2);print('receipt',f.name)

def identity():
 files=[OUT/n for n in ('aether.iso','native-c.bin','go.elf','peer.elf','owner.raw')]
 files.extend(p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts)
 files.extend(p for p in (HERE.parent/'freestanding').rglob('*') if p.is_file())
 files.extend([HERE.parent/'fit.py',ROOT/'build.zig',ROOT/'kernel/arch/x86_64/native_c.zig',ROOT/'user/native-connections/large-linker.ld',ROOT/'boot/dependencies.json',ROOT/'.deps/manifest.json',ROOT/'.deps/firmware/code.fd',ROOT/'.deps/firmware/vars.fd'])
 files.extend(ROOT/'scripts'/n for n in ('native_smoke.py','emulator.py','deps.py'))
 result={str(p.relative_to(ROOT)):digest(p) for p in files};result['qemu']=digest(shutil.which('qemu-system-x86_64'));return result

def candidate():return hashlib.sha256(json.dumps(identity(),sort_keys=True).encode()).hexdigest()
def boot(reviewed):
 deps.verify()
 if candidate()!=reviewed:raise ValueError('candidate changed')
 (OUT/'attempt').touch(exist_ok=False)
 native_smoke.run(OUT/'aether.iso',marker=b'AETHER NATIVE CONNECTIONS PASS')
 lines=(OUT/'native-serial.log').read_bytes().splitlines()
 if lines[-2:]!=[b'NATIVE supervisor result=100 reclaimed=6',b'AETHER NATIVE CONNECTIONS PASS']:raise ValueError('bad final result')
 if candidate()!=reviewed:raise ValueError('candidate changed during run')
 print('actual MFL and Go passed',reviewed)
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);a=p.add_mutually_exclusive_group(required=True);a.add_argument('--prepare',nargs=3,type=Path,metavar=('SOURCE','SDK','GO_ARCHIVE'));a.add_argument('--boot');args=p.parse_args()
 if 'AETHER_R1_SOURCE_IMAGE' in os.environ or OUT.is_symlink():raise ValueError('invalid development selection')
 if args.prepare:prepare(*args.prepare)
 else:boot(args.boot)
