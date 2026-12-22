/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <string.h>
#include <assert.h>
int mfl_dispatch(const char *,char *,size_t);
int main(void){
 const char *inputs[]={"{\"version\":1,\"id\":\"r\",\"method\":\"set_mode\",\"mode\":\"read-only\"}","{\"version\":1,\"id\":\"q\",\"method\":\"query\",\"resource\":\"connection\"}","{\"version\":1,\"id\":\"d\",\"method\":\"action\",\"resource\":\"settings\",\"operation\":\"preview\",\"generation\":\"00000000000000000000000000000000\",\"provider\":\"00000000000000000000000000000000\",\"values\":{\"transparency\":false}}","{\"version\":1,\"id\":\"m\",\"id\":\"dupe\",\"method\":\"query\",\"resource\":\"connection\"}"};
 char output[512];
 const char *checks[]={"\"read_only\":true","\"id\":\"q\"","\"code\":\"read_only\"","\"code\":\"invalid_request\""};
 for(int i=0;i<4;i++){assert(mfl_dispatch(inputs[i],output,sizeof output)>0);assert(strstr(output,checks[i]));puts(output);}
 assert(mfl_dispatch(inputs[0],output,1)==-1);
 return 0;
}
