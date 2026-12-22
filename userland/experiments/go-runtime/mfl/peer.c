/* SPDX-License-Identifier: BSD-2-Clause */
#include <sys/auxv.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
static long trap(unsigned long op,unsigned long cap,uintptr_t ptr,unsigned long n) {
 register unsigned long r10 __asm__("r10")=0,r8 __asm__("r8")=0,r9 __asm__("r9")=0;
 __asm__ volatile("int $0x81":"+a"(op),"+D"(cap),"+S"(ptr),"+d"(n),"+r"(r10),"+r"(r8),"+r"(r9)::"rcx","r11","memory");
 return op;
}
int mfl_dispatch(const char *,char *,size_t);
long __aether_io(unsigned long a,unsigned long b,unsigned long c,unsigned long d) {(void)a;(void)b;(void)c;(void)d;return -38;}
static _Thread_local volatile int tls_word=17;
int main(void) {
 if(tls_word!=17)return 86;
 unsigned long reader=getauxval(0xa001),writer=getauxval(0xa002);
 if(!reader||!writer) return 80;
 char input[256],output[512];
 for(unsigned round=0;round<4;round++) {
  size_t used=0;
  for(unsigned attempts=0;attempts<100000;attempts++) {
   long n=trap(0x24001,reader,(uintptr_t)(input+used),1);
   if(n==-11){trap(0x1fffe,0,0,0);continue;}
   if(n!=1 || used==sizeof(input)-1)return 81;
   if(input[used++]=='\n')break;
  }
  if(!used||input[used-1]!='\n')return 82;
  input[used-1]=0;
  int size=mfl_dispatch(input,output,sizeof output);
  if(size<0)return 83;
  output[size++]='\n';
  size_t sent=0;
  for(unsigned attempts=0;attempts<100000&&sent<(size_t)size;attempts++){
   long n=trap(0x24002,writer,(uintptr_t)(output+sent),(size_t)size-sent);
   if(n==-11){trap(0x1fffe,0,0,0);continue;}
   if(n<=0||n>size-(long)sent)return 84;
   sent+=(size_t)n;
  }
  if(sent!=(size_t)size)return 85;
 }
 return 0;
}
