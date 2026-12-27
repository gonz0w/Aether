# SPDX-License-Identifier: BSD-2-Clause
"""Host checks using pinned, unchanged FvwmMFL local request dispatch statements."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

DESKTOP = '0de2c525a108e2b24cd3cf9560930f1efab27d88'
MFL_TREE = '3c562eb352acd6f9dd37100552dde39f2409ea09'
QUERY = '{"version":1,"id":"one","method":"query","resource":"files"}'
ADMIT = {"version":1,"id":"readonly","method":"set_mode","mode":"read-only"}
ACTION = '{"version":1,"id":"denial","method":"action","resource":"settings","operation":"preview","generation":"00000000000000000000000000000000","provider":"00000000000000000000000000000000","values":{"transparency":false}}'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def prepare(repo, output):
    """Compile only from git object bytes, with no dependency downloads."""
    repo, output = Path(repo).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    def git(*args):
        return subprocess.check_output(['git','-C',repo,*args], timeout=30, env=dict(os.environ,GIT_NO_REPLACE_OBJECTS='1',GIT_NO_LAZY_FETCH='1'))
    require(git('rev-parse',DESKTOP+':modules/FvwmMFL').decode().strip()==MFL_TREE,
            'unexpected FvwmMFL source identity')
    files = ['modules/FvwmMFL/FvwmMFL.c','modules/FvwmMFL/request.c',
             'modules/FvwmMFL/request.h','modules/FvwmMFL/stream.h',
             'libs/Module.h','libs/defaults.h','libs/queue.h','libs/cJSON.c',
             'libs/cJSON.h','libs/module_query.h','libs/module_monitor.h',
             'libs/json_print_policy.h','libs/module_monitor.c','libs/background_plan.c','libs/background_plan.h']
    receipt = {'desktop':DESKTOP,'module_tree':MFL_TREE,'sources':{}}
    with tempfile.TemporaryDirectory(dir=output) as temp:
        root=Path(temp)
        for name in files:
            data=git('show',DESKTOP+':'+name)
            receipt['sources'][name]=hashlib.sha256(data).hexdigest()
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        source=(root/files[0]).read_text()
        def section(start, end):
            require(source.count(start)==1,'ambiguous source span '+start)
            at=source.index(start)
            return source[at:source.index(end,at)]
        table=section('struct event_flag {','\n\nstatic void fvwm_read')
        add=section('static bool\nrequest_add_strings(', '\nstatic cJSON *\nclient_local_result')
        local=section('static cJSON *\nclient_local_result(', '\n/* Cancellation retires')
        listing=section('static cJSON *client_files_list(void)', '\nstatic bool client_files_request(')
        prefix=section('static bool\nclient_request(', '\n\tif (request.kind == MFL_REQUEST_FILES_REGISTER)')
        prefix=prefix.replace('client_request(', 'selected_request(',1)
        files_branch=section('\tif (request.kind == MFL_REQUEST_FILES_LIST)', '\n\tif (mfl_request_is_files(request.kind))')
        tail=section('\tif (request.kind == MFL_REQUEST_READ_ONLY)\n\t\tc->read_only = true;', '\n\tif (fc.next_request == UINT64_MAX)')
        macros='\n'.join(x for x in (root/'libs/Module.h').read_text().splitlines()
                         if re.match(r'#define (?:M_|MX_)',x))
        stream='\n'.join(x for x in (root/'modules/FvwmMFL/stream.h').read_text().splitlines()
                         if x.startswith('#define MFL_') and not x.startswith('#define MFL_REQUEST_JSON_MAX'))
        code='''/* GPL-2.0-or-later. Unchanged selected statements from pinned FvwmMFL.c. */
#include "config.h"
#include "modules/FvwmMFL/request.h"
#include "libs/defaults.h"
#include "libs/queue.h"
#include <string.h>
'''+macros+'\n'+stream+'''
struct client { bool closing,read_only,provider_watch,operation_watch;
char files_provider[33],provider_filter[33],operation_filter[33];
unsigned long flags_m,flags_mx; struct mfl_pending_request pending[MFL_REQUEST_LIMIT],files_response;
TAILQ_ENTRY(client) entry; };
static TAILQ_HEAD(clients,client) clientq;
static struct client connection;
static cJSON *response;
static bool client_reply(struct client *c,const char *id,const char *error,cJSON *result) {
(void)c;response=mfl_request_reply(id,error,result);return response!=NULL;
}
'''+table+add+local+listing+prefix+files_branch+tail+'''
return client_reply(c,request.id,"unsupported",NULL);
}
void mfl_reset(void) {
memset(&connection,0,sizeof connection); TAILQ_INIT(&clientq);
TAILQ_INSERT_TAIL(&clientq,&connection,entry);
}
int mfl_dispatch(const char *text,char *out,size_t size) {
if(!text||!out||size>4096||size<2||!selected_request(&connection,text)) return -1;
int ok=cJSON_PrintPreallocated(response,out,(int)size,0);
cJSON_Delete(response);response=NULL;
return ok?(int)strlen(out):-1;
}
'''
        monitor=(root/'libs/module_monitor.c').read_text()
        begin=monitor.index('bool module_parse_decimal_integers(')
        end=monitor.index('\nbool module_monitor_format(',begin)
        code='\n#include <errno.h>\n#include <limits.h>\n#include <stdlib.h>\n'+code+monitor[begin:end]
        (root/'selected.c').write_text(code)
        (root/'config.h').write_text('#define HAVE_STDINT_H 1\n#define HAVE_INTTYPES_H 1\n')
        args=['clang','-std=c11','-O1','-dynamiclib','-DFVWM_MFL_STREAM_H',
              '-DMFL_REQUEST_JSON_MAX=4088','-I'+str(root),str(root/'selected.c'),
              str(root/'modules/FvwmMFL/request.c'),str(root/'libs/cJSON.c'),
              str(root/'libs/background_plan.c'),'-o',str(output/'dispatch.dylib')]
        result=subprocess.run(args,capture_output=True,text=True,timeout=180)
        receipt['compile_status']=result.returncode
        receipt['diagnostics']=(result.stdout+result.stderr)[-8000:]
        (output/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
        require(result.returncode==0,receipt['diagnostics'])
    return output/'dispatch.dylib'


def line(conn):
    data=bytearray()
    while len(data)<4096:
        byte=conn.recv(1)
        require(byte,'peer closed early')
        if byte==b'\n':
            return bytes(data)
        data.extend(byte)
    raise ValueError('line exceeds bound')


def check(client, path, version, library=None):
    library=library or os.environ['FVWMMFL_REAL_LIBRARY']
    module=ctypes.CDLL(str(library))
    module.mfl_dispatch.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_size_t]
    module.mfl_dispatch.restype=ctypes.c_int
    def dispatch(text):
        out=ctypes.create_string_buffer(4096)
        require(module.mfl_dispatch(text,out,len(out))>0,'real dispatcher failed')
        return bytes(out.value)
    def send(conn,data):
        wire=data+b'\n'
        conn.sendall(wire[:13])
        conn.sendall(wire[13:])
    env={'FVWMMFL_SOCKET':'/tmp/X0','FVWMMFL_SOCKET_PATH':'/tmp','DISPLAY':':0'}
    argv=[str(client),'-f','/tmp/f','--request',QUERY]
    result=subprocess.run([client,'--version'],env=env,capture_output=True,timeout=3)
    require((result.returncode,result.stdout,result.stderr)==
            (0,f'FvwmCommand {version}\n'.encode(),b''),'version')
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen(1)
        server.settimeout(3)
        # This separate connection exercises an action after real admission.
        module.mfl_reset()
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(3)
            probe.connect(str(path))
            conn,_=server.accept()
            with conn:
                conn.settimeout(3)
                for text in (json.dumps(ADMIT).encode(),ACTION.encode()):
                    probe.sendall(b'request '+text+b'\n')
                    frame=line(conn)
                    send(conn,dispatch(frame[8:]))
                    response=json.loads(line(probe))['reply']
                    if text==ACTION.encode():
                        require(response=={'version':1,'id':'denial','status':'error',
                                           'error':{'code':'read_only'}},'real action denial')
                    else:
                        require(response['id']=='readonly' and response['result']['read_only'],
                                'real admission')
                probe.shutdown(socket.SHUT_WR)
                require(conn.recv(1)==b'','fixture connection EOF')
        print('real FvwmMFL admission and read-only action denial on separate connection')
        for case in ('success','wrong-id','early-close','timeout','reinvocation'):
            module.mfl_reset()
            start=time.monotonic()
            with subprocess.Popen(argv,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
                try:
                    conn,_=server.accept()
                    with conn:
                        conn.settimeout(8)
                        conn.sendall(b'{"connection_profile":{}}\n')
                        first=line(conn)
                        require(first.startswith(b'request ') and json.loads(first[8:])==ADMIT,
                                (case,'admission frame'))
                        send(conn,dispatch(first[8:]))
                        request=line(conn)
                        require(request==b'request '+QUERY.encode(),(case,'query frame'))
                        response=dispatch(request[8:])
                        parsed=json.loads(response)
                        expected={'reply':{'version':1,'id':'one','status':'ok','result':
                                  {'providers':[],'version':1,'query_only':False,
                                   'file_mutation':False,'provider_limit':8}}}
                        require(parsed==expected,(case,parsed))
                        if case=='wrong-id':
                            parsed['reply']['id']='other'
                            send(conn,json.dumps(parsed,separators=(',',':')).encode())
                        elif case=='early-close':
                            conn.shutdown(socket.SHUT_WR)
                        elif case!='timeout':
                            conn.sendall(b'{"echo":{"message":"unsolicited"}}\n')
                            send(conn,response)
                        require(conn.recv(1)==b'',(case,'expected EOF'))
                    out,err=child.communicate(timeout=2)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
            elapsed=time.monotonic()-start
            success=case in ('success','reinvocation')
            formatted=(json.dumps(expected,indent=4,sort_keys=True)+'\n').encode()
            require(child.returncode==int(not success) and out==(formatted if success else b''),
                    (case,child.returncode,out,err))
            if success:
                require(not err,(case,err))
            else:
                reason={'wrong-id':b'mismatched request reply','early-close':b'disconnected',
                        'timeout':b'deadline exceeded'}[case]
                require(reason in err,(case,err))
            if case=='timeout':
                require(5.9<=elapsed<8,(case,elapsed))
            print('real FvwmMFL',case,child.returncode,len(out),'stdout bytes, EOF and reap',round(elapsed,3))
    Path(path).unlink()
