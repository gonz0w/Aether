/* SPDX-License-Identifier: BSD-2-Clause */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
typedef union {max_align_t alignment; size_t length;} slot;
static slot region[32768/sizeof(slot)];
static size_t used,live;
void *mfl_allocate(size_t n){
 size_t count=(n+sizeof(slot)-1)/sizeof(slot);
 if(n>sizeof(region)||count+1>sizeof(region)/sizeof(slot)-used)return NULL;
 slot *p=region+used;used+=1+count;p->length=n?n:1;live++;
 return p+1;
}
void mfl_free(void *value){
 if(!value)return;
 slot *p=(slot *)value-1;
 if(p<region || p>=region+used || !p->length || !live)abort();
 p->length=0;
 if(!--live)used=0;
}
int mfl_storage_empty(void){return live==0 && used==0;}
