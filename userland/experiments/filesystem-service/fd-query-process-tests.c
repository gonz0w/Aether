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
    memcpy(raw+16,"AEFSH002",8);put32(raw,24,29);put32(raw,28,7);
    put32(raw,32,5);put32(raw,36,15);put32(raw,40,9);put32(raw,44,1);
    memcpy(raw+48,AEFD_MAP_MAGIC,8);aefd_put(raw+48,1,55);aefd_put(raw+48,2,16);
    for(unsigned selector=3;selector<AEFD_SOURCE_COUNT;++selector) {
        unsigned object=(selector-3)/2,generation=object+1;
        raw[112+selector*4]=AEFD_BIND_PIPE;raw[113+selector*4]=(unsigned char)selector;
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
    unsigned char arguments[512],before[512];
    memset(arguments,0xa5,sizeof arguments);
    assert(aefd_hash_arguments(arguments,"/pm/bin/awk",args,env));
    assert(aefd_query_arguments_valid(arguments));
    assert(arguments[0]==2&&arguments[2]==6&&arguments[6]==1);
    memcpy(before,arguments,sizeof before);
    char oversized[161];memset(oversized,'q',160);oversized[160]=0;args[1]=oversized;
    assert(!aefd_hash_arguments(arguments,"/pm/bin/awk",args,env));
    assert(!memcmp(arguments,before,sizeof before));args[1]=program;
    env[4]="ROOT=/";assert(!aefd_hash_arguments(arguments,"/pm/bin/awk",args,env));env[4]="ROOT=/pkg";
    for(unsigned field=0;field<512;++field) {
        unsigned char bad[512];memcpy(bad,arguments,sizeof bad);
        if(field==8||field==76||field==127||field==511) {
            bad[field]=1;assert(!aefd_query_arguments_valid(bad));
        }
    }
    unsigned char raw[AEFD_STARTUP_BYTES];startup(raw);
    struct aefd_startup_auxv observed={UINT64_C(0x40000f06),71,72};
    struct aefd_zsh_snapshot decoded;
    assert(aefd_zsh_snapshot_decode(raw,sizeof raw,observed,111,9,&decoded));
    assert(!aefd_zsh_snapshot_decode(raw,336,observed,111,9,&decoded));
    unsigned char request[AEFD_ZSH_EXEC_BYTES];uint64_t sequence=0;
    assert(aefd_zsh_exec_encode(request,sizeof request,raw,observed,111,9,41,"/pm/bin/awk",arguments));
    assert(aefd_zsh_exec_decode(request,sizeof request,observed,111,9,55,&decoded,&sequence)&&sequence==41);
    request[AEFD_ZSH_ARGUMENT_OFFSET+76]=1;
    assert(!aefd_zsh_exec_decode(request,sizeof request,observed,111,9,55,&decoded,&sequence));
    assert(aefd_zsh_fork_encode(request,AEFD_ZSH_FORK_BYTES,raw,observed,111,9,42));
    assert(aefd_zsh_fork_decode(request,AEFD_ZSH_FORK_BYTES,observed,111,9,55,&decoded,&sequence)&&sequence==42);
    unsigned char receipt[32];int64_t value=0;
    assert(aefd_zsh_receipt_encode(receipt,"AEZFR001",42,111));
    assert(aefd_zsh_receipt_decode(receipt,"AEZFR001",42,&value)&&value==111);
    raw[AEFD_HISTORY_OFFSET+12]=16;
    assert(!aefd_zsh_snapshot_decode(raw,sizeof raw,observed,111,9,&decoded));
    puts("QUERY_PROCESS_CODEC_PASS");
}
