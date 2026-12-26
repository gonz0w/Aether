/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
extern int desktop_command(uint32_t,const char *);
static unsigned request,offset,mode;
static char output[2048];
static size_t used;
static const char *inputs[]={
"{\"version\":1,\"id\":\"r\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n",
"{\"version\":1,\"id\":\"q\",\"method\":\"query\",\"resource\":\"connection\"}\n",
"{\"version\":1,\"id\":\"d\",\"method\":\"action\",\"resource\":\"settings\",\"operation\":\"preview\",\"generation\":\"00000000000000000000000000000000\",\"provider\":\"00000000000000000000000000000000\",\"values\":{\"transparency\":false}}\n",
"{\"version\":1,\"id\":\"m\",\"id\":\"dupe\",\"method\":\"query\",\"resource\":\"connection\"}\n"};
int desktop_exchange(unsigned char frame[32]){
 if(mode==1)return -1;
 if(mode==2){memset(frame,0,32);frame[1]=31;return 0;}
 if(frame[0]==16){
  assert(request<4);unsigned n=(unsigned)strlen(inputs[request]+offset);if(n>7)n=7;
  memset(frame,0,32);frame[1]=(unsigned char)n;memcpy(frame+2,inputs[request]+offset,n);
  offset+=n;if(!inputs[request][offset]){request++;offset=0;}
  return 0;
 }
 assert(frame[0]==17 && frame[1]>0 && frame[1]<=30);
 assert(used+frame[1]<sizeof output);memcpy(output+used,frame+2,frame[1]);used+=frame[1];output[used]=0;
 memset(frame,0,32);return 0;
}
int main(void){
 assert(desktop_command(0x1234,"Aether Terminal")==0);
 assert(request==4 && strstr(output,"\"code\":\"read_only\""));
 assert(strstr(output,"{\"window_name\":{\"window\":\"0x1234\",\"name\":\"Aether Terminal\"}}\n"));
 puts(output);
 assert(desktop_command(0,"Aether Terminal")<0);
 assert(desktop_command(1,"bad\nname")<0);
 mode=1;assert(desktop_command(1,"Aether Terminal")<0);
 mode=2;assert(desktop_command(1,"Aether Terminal")<0);
 return 0;
}
