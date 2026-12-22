# SPDX-License-Identifier: BSD-2-Clause
"""Build the pinned local FvwmMFL command dispatcher against the Aether SDK."""
import hashlib,json,subprocess,sys,re,shutil,importlib.util
from pathlib import Path
HERE=Path(__file__).resolve().parent

def selected(root):
 pins=json.loads((HERE/'sources.json').read_text())
 for name,pin in pins['files'].items():
  if hashlib.sha256((root/name).read_bytes()).hexdigest()!=pin:raise ValueError('mismatched source '+name)
 s=(root/'modules/FvwmMFL/FvwmMFL.c').read_text()
 def section(a,b):
  if s.count(a)!=1:raise ValueError('ambiguous source span '+a)
  start=s.index(a);return s[start:s.index(b,start)]
 table=section('struct event_flag {','\n\n\nstatic void fvwm_read')
 add=section('static bool\nrequest_add_strings(', '\nstatic cJSON *\nclient_local_result')
 local=section('static cJSON *\nclient_local_result(', '\n/* Cancellation retires')
 prefix=section('static bool\nclient_request(', '\n\tif (request.kind == MFL_REQUEST_FILES_REGISTER)')
 prefix=prefix.replace('client_request(', 'selected_request(',1)
 tail=section('\tif (request.kind == MFL_REQUEST_READ_ONLY)\n\t\tc->read_only = true;', '\n\tif (fc.next_request == UINT64_MAX)')
 macros='\n'.join(line for line in (root/'libs/Module.h').read_text().splitlines() if re.match(r'#define (?:M_|MX_)',line))
 stream='\n'.join(line for line in (root/'modules/FvwmMFL/stream.h').read_text().splitlines() if line.startswith('#define MFL_'))
 return '''/* GPL-2.0-or-later. Selected unchanged statements from pinned FvwmMFL.c. */
#include "config.h"
#include "modules/FvwmMFL/request.h"
#include "libs/defaults.h"
#include <string.h>
''' + macros+'\n'+stream+'\n'+'''struct client {bool read_only,provider_watch,operation_watch; char provider_filter[33],operation_filter[33]; unsigned long flags_m,flags_mx;struct mfl_pending_request pending[MFL_REQUEST_LIMIT];};
void *mfl_allocate(size_t);void mfl_free(void *);int mfl_storage_empty(void);
static struct client connection;
static cJSON *response;
static bool client_reply(struct client *c,const char *id,const char *error,cJSON *result) {
 (void)c;response=mfl_request_reply(id,error,result);return response!=NULL;
}
''' + table+add+local+prefix+'''
 if(request.kind==MFL_REQUEST_CAPABILITIES) return client_reply(c,request.id,"unsupported",NULL);
''' +tail+'''
 return client_reply(c,request.id,"unsupported",NULL);
}
__attribute__((visibility("default"))) int mfl_dispatch(const char *text,char *out,size_t size) {
 cJSON_Hooks hooks={mfl_allocate,mfl_free};cJSON_InitHooks(&hooks);
 if(!text || !out || size>512 || size<2 || !selected_request(&connection,text))return -1;
 int ok=cJSON_PrintPreallocated(response,out,(int)size,0);
 cJSON_Delete(response);response=NULL;
 return ok && mfl_storage_empty()?(int)strlen(out):-1;
}
'''

def build(root,sdk,out):
 root=root.resolve();sdk=sdk.resolve()
 spec=importlib.util.spec_from_file_location('mfl_sdk',HERE/'sdk.py')
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 module.sdk_tools(sdk)
 out.mkdir(exist_ok=False)
 code=selected(root)
 (out/'selected.c').write_text(code)
 (out/'config.h').write_text('#define HAVE_STDINT_H 1\n#define HAVE_INTTYPES_H 1\n')
 tools=json.loads((sdk/'tools.lock.json').read_text())['tools']
 records=[]
 def run(args):
  p=subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=180)
  if len(p.stdout)+len(p.stderr)>4*1024*1024:raise ValueError("excess tool output")
  records.append({'command':list(map(str,args)),'status':p.returncode})
  if p.returncode:raise ValueError((p.stdout+p.stderr)[-5000:])
  return p.stdout
 try:
  cc=[tools['clang']['path'],'--no-default-config','--target=x86_64-linux-musl','-nostdinc','-I',sdk/'stage/usr/include','-I',out,'-I',root,'-Os','-fno-builtin','-ffunction-sections','-fdata-sections','-DFVWM_MFL_STREAM_H','-DMFL_REQUEST_JSON_MAX=4088']
  objects=[]
  for name,source in [('selected',out/'selected.c'),('request',root/'modules/FvwmMFL/request.c'),('cJSON',root/'libs/cJSON.c'),('background',root/'libs/background_plan.c'),('storage',HERE/'storage.c'),('peer',HERE/'peer.c')]:
   obj=out/(name+'.o');run(cc+['-c',source,'-o',obj]);objects.append(obj)
  lib=sdk/'stage/usr/lib'
  run([tools['lld']['path'],'-static','--gc-sections','-z','noexecstack','--no-undefined',lib/'crt1.o',lib/'crti.o',*objects,lib/'libc.a',lib/'crtn.o','-o',out/'peer.elf'])
  if run([tools['nm']['path'],'-u','--extern-only',out/'peer.elf']).strip():raise ValueError('unresolved imports')
  shutil.copyfile(root/'COPYING',out/'COPYING.desktop');shutil.copyfile(sdk/'COPYRIGHT.musl',out/'COPYRIGHT.musl')
  return out/'peer.elf'
 finally:(out/'receipt.json').write_text(json.dumps(records,indent=2))
if __name__=='__main__':print(build(*map(Path,sys.argv[1:])))
