/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-zsh-process.h"
#include "fd-hash-env.h"
#include <assert.h>
#include <stdio.h>
static void put32(unsigned char *raw,unsigned at,uint32_t value)
{
    for(unsigned i=0;i<4;++i) raw[at+i]=(unsigned char)(value>>(8*i));
}
static void startup(unsigned char raw[AEFD_STARTUP_BYTES])
{
    memset(raw,0,AEFD_STARTUP_BYTES);
    memcpy(raw,AEFD_STARTUP_MAGIC,8);put32(raw,8,1);put32(raw,12,AEFD_STARTUP_BYTES);
    memcpy(raw+16,"AEFSH002",8);put32(raw,24,29);put32(raw,28,AEFD_PID_STRIDE);
    put32(raw,32,AEFD_PEER_COUNT);put32(raw,36,AEFD_PROCESS_GENERATIONS);
    put32(raw,40,AEFD_PID_STRIDE+2);put32(raw,44,1);
    memcpy(raw+48,AEFD_MAP_MAGIC,8);aefd_put(raw+48,1,55);aefd_put(raw+48,2,16);
    for(unsigned selector=3;selector<AEFD_SOURCE_COUNT;++selector) {
        unsigned object=(selector-3)/2,generation=object+1, fd=selector-3;
        raw[112+fd*4]=AEFD_BIND_PIPE;raw[113+fd*4]=(unsigned char)selector;
        put32(raw,176+selector*16,UINT32_C(0x79000000)|(object<<16)|(generation<<8)|((selector-3)%2+1));
        put32(raw,180+selector*16,selector);put32(raw,184+selector*16,selector%2?1:2);
        put32(raw,188+selector*16,16);put32(raw,AEFD_HISTORY_OFFSET+object*4,generation);
    }
    put32(raw,AEFD_FACTORY_OFFSET,UINT32_C(0x76050001));
    for(unsigned i=0;i<4;++i) put32(raw,AEFD_CREDENTIAL_OFFSET+i*4,1000);
    put32(raw,AEFD_ROLE_OFFSET,1);
}
int main(void)
{
    char program[152];memset(program,'x',151);program[151]=0;
    char *args[]={"awk",program,NULL};
    char *env[]={"PATH=/pm/bin","LC_ALL=C","HOME=/pm","PWD=/pm","ROOT=/pkg","TMPDIR=/tmp",NULL};
    unsigned char arguments[AEFD_TOOL_ARG_BYTES],before[AEFD_TOOL_ARG_BYTES];
    memset(arguments,0xa5,sizeof arguments);
    assert(aefd_hash_arguments(arguments,"/pm/bin/awk",args,env));
    assert(aefd_query_arguments_valid(arguments));
    assert(arguments[0]==2&&arguments[2]==6&&arguments[6]==1);
    memcpy(before,arguments,sizeof before);
    char oversized[161];memset(oversized,'q',160);oversized[160]=0;args[1]=oversized;
    assert(!aefd_hash_arguments(arguments,"/pm/bin/awk",args,env));
    assert(!memcmp(arguments,before,sizeof before));args[1]=program;
#ifndef AEFD_PACKAGE_IMPORT
    env[4]="ROOT=/";assert(!aefd_hash_arguments(arguments,"/pm/bin/awk",args,env));env[4]="ROOT=/pkg";
#endif
    for(unsigned field=0;field<sizeof arguments;++field) {
        unsigned char bad[AEFD_TOOL_ARG_BYTES];memcpy(bad,arguments,sizeof bad);
        if(field==8||field==56+AEFD_TOOL_ENV_COUNT*2||field==127||field==sizeof arguments-1) {
            bad[field]=1;assert(!aefd_query_arguments_valid(bad));
        }
    }
    unsigned char raw[AEFD_STARTUP_BYTES];startup(raw);
    struct aefd_startup_auxv observed={UINT64_C(0x40000000) |
        (uint64_t)AEFD_PROCESS_GENERATIONS << 8 | (AEFD_PEER_COUNT + 1),71,72};
    const long pid = AEFD_MAX_CHILD_PID;
    const long parent = AEFD_PID_STRIDE + 2;
    struct aefd_zsh_snapshot decoded;
    assert(aefd_zsh_snapshot_decode(raw,sizeof raw,observed,pid,parent,&decoded));
    put32(raw,36,AEFD_PROCESS_GENERATIONS+1);
    struct aefd_startup_auxv future=observed;
    future.memory=UINT64_C(0x40000000) | (uint64_t)(AEFD_PROCESS_GENERATIONS+1) << 8 | (AEFD_PEER_COUNT+1);
    assert(!aefd_zsh_snapshot_decode(raw,sizeof raw,future,pid+AEFD_PID_STRIDE,parent,&decoded));
    put32(raw,36,AEFD_PROCESS_GENERATIONS);
    assert(!aefd_zsh_snapshot_decode(raw,336,observed,pid,parent,&decoded));
    unsigned char request[AEFD_ZSH_EXEC_BYTES];uint64_t sequence=0;
    assert(aefd_zsh_exec_encode(request,sizeof request,raw,observed,pid,parent,41,"/pm/bin/awk",arguments));
    assert(aefd_zsh_exec_decode(request,sizeof request,observed,pid,parent,55,&decoded,&sequence)&&sequence==41);
    request[AEFD_ZSH_ARGUMENT_OFFSET+56+AEFD_TOOL_ENV_COUNT*2]=1;
    assert(!aefd_zsh_exec_decode(request,sizeof request,observed,pid,parent,55,&decoded,&sequence));
    assert(aefd_zsh_fork_encode(request,AEFD_ZSH_FORK_BYTES,raw,observed,pid,parent,42));
    assert(aefd_zsh_fork_decode(request,AEFD_ZSH_FORK_BYTES,observed,pid,parent,55,&decoded,&sequence)&&sequence==42);
    unsigned char receipt[32];int64_t value=0;
    assert(aefd_zsh_receipt_encode(receipt,"AEZFR001",42,pid));
    assert(aefd_zsh_receipt_decode(receipt,"AEZFR001",42,&value)&&value==pid);
    raw[AEFD_HISTORY_OFFSET+12]=AEFD_PIPE_GENERATIONS+1;
    assert(!aefd_zsh_snapshot_decode(raw,sizeof raw,observed,pid,parent,&decoded));
#ifdef AEFD_PACKAGE_IMPORT
    char digest[] = "DIGEST=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    char *wide_env[] = {"PATH=/pm/bin","LC_ALL=C","HOME=/pm","PWD=/pm",
                        "ROOT=/pkg","TMPDIR=/tmp","KEY=source_sha256",digest,NULL};
    char *wide_args[] = {"awk",program,program,program,program,program,NULL};
    assert(aefd_hash_arguments(arguments,"/pm/bin/awk",wide_args,wide_env));
    assert(aefd_query_arguments_valid(arguments));
    assert((arguments[4] | (unsigned)arguments[5] << 8) > 836U);
    memcpy(before,arguments,sizeof before);
    char *over_args[] = {"awk",program,program,program,program,program,program,program,NULL};
    assert(!aefd_hash_arguments(arguments,"/pm/bin/awk",over_args,wide_env));
    assert(!memcmp(arguments,before,sizeof before));
    char installed[] = "/pkg/stage/bytecount/usr/local/bin/bytecount";
    char *bytecount[] = {installed,"--decimal",NULL};
    assert(aefd_hash_arguments(arguments,installed,bytecount,env));
    assert(aefd_query_arguments_valid(arguments) && arguments[0] == 2 && !arguments[1]);
    unsigned first = arguments[16] | (unsigned)arguments[17] << 8;
    unsigned second = arguments[18] | (unsigned)arguments[19] << 8;
    assert(!strcmp((char *)arguments + 128 + first, installed));
    assert(!strcmp((char *)arguments + 128 + second, "--decimal"));
    memcpy(before, arguments, sizeof before);
    char *omitted[] = {installed,NULL};
    char *wrong[] = {installed,"--hex",NULL};
    char *extra[] = {installed,"--decimal","extra",NULL};
    char *substituted[] = {"bytecount","--decimal",NULL};
    char **denied[] = {omitted,wrong,extra,substituted};
    for (unsigned i = 0; i < sizeof denied / sizeof *denied; ++i) {
        assert(!aefd_hash_arguments(arguments,installed,denied[i],env));
        assert(!memcmp(arguments,before,sizeof before));
    }
    assert(!aefd_hash_arguments(arguments,"/pkg/stage/other/usr/local/bin/bytecount",bytecount,env));
    assert(!memcmp(arguments,before,sizeof before));
    startup(raw);
    assert(aefd_zsh_exec_encode(request,sizeof request,raw,observed,pid,parent,43,installed,arguments));
    assert(aefd_zsh_exec_decode(request,sizeof request,observed,pid,parent,55,&decoded,&sequence));
    assert(!aether_fs_session_child_pid((long)AEFD_MAX_CHILD_PID+1));
#endif
    puts("QUERY_PROCESS_CODEC_PASS");
}
