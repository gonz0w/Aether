# SPDX-License-Identifier: BSD-2-Clause
"""Compile exact pinned MFL event conversion and local dispatch for the manager."""
import hashlib,importlib.util,json,subprocess,sys,tempfile,tarfile,shutil,os
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('mfl_base_build',HERE.parent/'build.py');original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
sys.path.insert(0,str(HERE.parent.parent));import fit
EVENT='fvwmmfl_event_flag_matches'
def generated(root):
 code=original.selected(root)
 # Replace only the existing Aether wrapper's allocator hooks for the manager.
 for old,new in [('void *mfl_allocate(size_t);void mfl_free(void *);int mfl_storage_empty(void);',''),(' cJSON_Hooks hooks={mfl_allocate,mfl_free};cJSON_InitHooks(&hooks);',' cJSON_InitHooks(NULL);'),('return ok && mfl_storage_empty()?(int)strlen(out):-1;','return ok?(int)strlen(out):-1;')]:
  if code.count(old)!=1:raise ValueError('Aether wrapper changed')
  code=code.replace(old,new)
 s=(root/'modules/FvwmMFL/FvwmMFL.c').read_text()
 def section(a,b):
  if s.count(a)!=1:raise ValueError('ambiguous upstream event span')
  start=s.index(a);return s[start:s.index(b,start)]
 event=(root/'modules/FvwmMFL/event_flags.h').read_bytes()
 pin=json.loads((HERE/'source.json').read_text())
 if hashlib.sha256(event).hexdigest()!=pin['event_flags_sha256']:raise ValueError('changed event flags')
 es=event.decode();matcher=es[es.index('static inline bool'):es.index('\n/* The extension marker')]
 helpers=section('static void\nfm_to_json(', '\nstatic void\nHandleTerminate')
 prolog=section('static struct fvwm_msg *\nhandle_packet(', '\n\tcase MX_ENTER_WINDOW:')
 case=section('\tcase M_WINDOW_NAME:', '\n\tcase M_NEW_DESK:')
 flag=section('static inline const char *\nflag_to_event(', '\n#define EFLAGSET')
 module=(root/'libs/Module.h').read_text();typedef=module[module.index('typedef struct'):module.index('} FvwmPacket;')+len('} FvwmPacket;')]
 lines=module.splitlines();at=next(i for i,x in enumerate(lines) if x.startswith('#define FvwmPacketHeaderSize'));parts=[lines[at]]
 while parts[-1].endswith('\\'):at+=1;parts.append(lines[at])
 header='\n'.join(parts)
 structs=section('struct fvwm_msg {','\nstruct event_flag')
 support='''\n#include <stdlib.h>\n#include <stdio.h>\nstatic int debug;\nstatic const char *flag_to_event(unsigned long);\nstatic void *mfl_fxcalloc(size_t n,size_t z){void *p=calloc(n,z);if(!p)abort();return p;}\n#define fxcalloc mfl_fxcalloc\n'''
 return code+support+typedef+'\n'+header+'\n'+matcher+structs+helpers+prolog+case+'\n default:goto out;\n }\nout:fvwm_msg_free(fm);return NULL;\n}\n'+flag+(HERE/'bridge.c').read_text()
def build(root,sdk,out,archive=None):
 root=root.resolve();sdk=sdk.resolve();out.mkdir(exist_ok=False)
 spec=importlib.util.spec_from_file_location('mfl_sdk',HERE.parent/'sdk.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);tools=module.sdk_tools(sdk)
 records=[]
 def run(args):
  p=subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=180)
  records.append({'command':list(map(str,args)),'status':p.returncode})
  if p.returncode:raise ValueError((p.stdout+p.stderr)[-5000:])
  return p.stdout
 try:
  with tempfile.TemporaryDirectory(dir=out) as directory:
   stage=Path(directory);(stage/'selected.c').write_text(generated(root));(stage/'config.h').write_text('#define HAVE_STDINT_H 1\n#define HAVE_INTTYPES_H 1\n')
   cc=[tools['clang'],'--no-default-config','--target=x86_64-linux-musl','-nostdinc','-I',sdk/'stage/usr/include','-I',stage,'-I',root,'-Os','-fno-builtin','-ffunction-sections','-fdata-sections','-DFVWM_MFL_STREAM_H','-DMFL_REQUEST_JSON_MAX=4088']
   objects=[]
   for i,source in enumerate([stage/'selected.c',root/'modules/FvwmMFL/request.c',root/'libs/cJSON.c',root/'libs/background_plan.c']):
    obj=stage/(str(i)+'.o');run(cc+['-c',source,'-o',obj]);objects.append(obj)
   run([tools['lld'],'-r','--gc-sections','--undefined=desktop_command',*objects,'-o',out/'mfl.o'])
   (out/'undefined.txt').write_text(run([tools['nm'],'-u',out/'mfl.o']))
   (out/'selected.c').write_text(generated(root))
   host=stage/'host'
   run(['/usr/bin/clang','-Os','-ffunction-sections','-fdata-sections','-I',stage,'-I',root,'-DFVWM_MFL_STREAM_H','-DMFL_REQUEST_JSON_MAX=4088','-Wl,-dead_strip',stage/'selected.c',root/'modules/FvwmMFL/request.c',root/'libs/cJSON.c',root/'libs/background_plan.c',HERE/'host.c','-o',host])
   (out/'host.log').write_text(run([host]))
   archive=archive or fit.ROOT/'.deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz'
   with archive.open('rb') as stream:
    if hashlib.file_digest(stream,'sha256').hexdigest()!=fit.PIN:raise ValueError('wrong Go archive')
   with tarfile.open(archive) as tools:tools.extractall(stage,filter='data')
   result={'checks':[]}
   image=fit.build(stage,result,'live');(out/'go.elf').write_bytes(image)
   (out/'go-receipt.json').write_text(json.dumps(result,indent=2))
   suite=stage/'suite';(suite/'runtime').mkdir(parents=True)
   (suite/'go.mod').write_text('module aether\n\ngo 1.27.2\n')
   for name in ('client.go','client_test.go'):shutil.copyfile(HERE/name,suite/name)
   shutil.copyfile(HERE/'host.go.in',suite/'runtime/host.go')
   env=dict(os.environ,GOROOT=str(stage/'go'),GOOS='darwin',GOARCH='arm64',GOCACHE=str(stage/'host-cache'),GOENV='off',GOTOOLCHAIN='local',GOPROXY='off',GOSUMDB='off',GOWORK='off',CGO_ENABLED='0')
   test=subprocess.run([str(stage/'go/bin/go'),'-C',str(suite),'test','-p','2','-v','./...'],env=env,capture_output=True,text=True,timeout=180)
   (out/'go-host.log').write_text(test.stdout+test.stderr)
   if test.returncode or '--- PASS: TestLiveWindow' not in test.stdout:raise ValueError('Go live parser tests failed')
  return out/'mfl.o'
 finally:(out/'receipt.json').write_text(json.dumps(records,indent=2))
if __name__=='__main__':print(build(*map(Path,sys.argv[1:])))
