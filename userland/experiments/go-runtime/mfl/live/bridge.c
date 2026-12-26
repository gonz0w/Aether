/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdint.h>
#include <string.h>
#include <stddef.h>
extern int desktop_exchange(unsigned char frame[32]);
static int acknowledge(unsigned char frame[32]) {
 if(desktop_exchange(frame))return -1;
 for(unsigned i=0;i<32;i++)if(frame[i])return -1;
 return 0;
}
static int output(const char *text) {
 size_t remaining=strlen(text);
 for(unsigned attempts=0;remaining && attempts<100000;attempts++){
  unsigned n=remaining>30?30:(unsigned)remaining;
  unsigned char frame[32]={17,(unsigned char)n};
  memcpy(frame+2,text,n);
  if(acknowledge(frame))return -1;
  text+=n;remaining-=n;
 }
 if(remaining)return -1;
 unsigned char end[32]={17,1,'\n'};
 return acknowledge(end);
}
int desktop_command(uint32_t xid,const char *name) {
 if(!xid || !name)return -1;
 size_t name_length=strnlen(name,64);
 if(!name_length || name_length>63)return -1;
 for(const unsigned char *p=(const unsigned char *)name;*p;p++)if(*p<32 || *p>126)return -1;
 for(unsigned request=0;request<4;request++){
  char input[256],reply[512];size_t used=0;int complete=0;
  for(unsigned attempts=0;attempts<100000;attempts++){
   unsigned char frame[32]={16};
   if(desktop_exchange(frame)||frame[0]||frame[1]>30)return -1;
   unsigned n=frame[1];
   for(unsigned i=2+n;i<32;i++)if(frame[i])return -1;
   if(!n)continue;
   if(used+n>=sizeof input)return -1;
   memcpy(input+used,frame+2,n);
   for(unsigned i=0;i<n;i++)if(!input[used+i] || input[used+i]=='\r')return -1;
   used+=n;
   if(input[used-1]=='\n'){input[used-1]=0;complete=1;break;}
   for(size_t i=0;i<used;i++)if(input[i]=='\n')return -1;
  }
  if(!complete || mfl_dispatch(input,reply,sizeof reply)<0 || output(reply))return -1;
 }
 unsigned long body[12]={xid,0,0};
 memcpy(body+3,name,name_length+1);
 struct fvwm_msg *message=handle_packet(M_WINDOW_NAME,body,FvwmPacketHeaderSize+3+(name_length+1+sizeof(unsigned long)-1)/sizeof(unsigned long));
 if(!message || !message->msg){fvwm_msg_free(message);return -1;}
 int status=output(message->msg);fvwm_msg_free(message);
 return status;
}
