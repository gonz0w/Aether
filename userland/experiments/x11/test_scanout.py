# SPDX-License-Identifier: BSD-2-Clause
"""Run the real presentation body against a host-owned framebuffer substitute."""
from pathlib import Path
import shutil
import subprocess
import tempfile

here=Path(__file__).resolve().parent
source=(here/'devices.c').read_text()
body=source[source.index('static void present(void)'):source.index('static void block(')]
body=body.replace('(volatile uint32_t *)(uintptr_t)0x02000000','frame.pixels')
preamble='''
#include <assert.h>
#include <stdint.h>
#include <string.h>
static struct { uint32_t before[4],pixels[800*600],after[4]; } frame;
static uint32_t source[240][324];
struct pix { struct { unsigned width,height,depth,bitsPerPixel; } drawable; struct {void *ptr;}devPrivate; int devKind; };
typedef struct pix *PixmapPtr;
struct screen;typedef struct screen *ScreenPtr;
struct screen { PixmapPtr (*GetScreenPixmap)(ScreenPtr); };
static struct pix pix;
static PixmapPtr get(ScreenPtr unused){ (void)unused;return &pix; }
static struct screen screen={get};
static struct {int numScreens;ScreenPtr screens[1];}screenInfo={1,{&screen}};
static int presented,cleared,stages;
static void aether_stage(unsigned n){ assert(n==115);stages++; }
'''
tests='''
int main(void) {
 memset(&frame,0x5a,sizeof frame);pix=(struct pix){{320,240,24,32},{source},sizeof source[0]};
 source[200][240]=0xabcdef;
 present();assert(!stages);
 assert(frame.pixels[(60+400)*800+80+480]==0xabcdef);
 for(unsigned y=10;y<14;y++)for(unsigned x=10;x<14;x++)source[y][x]=0xffffff;
 present();assert(stages==1);present();assert(stages==1);
 for(unsigned y=0;y<600;y++)for(unsigned x=0;x<800;x++) {
   uint32_t want=0x211e19;
   if(x>=80 && x<720 && y>=60 && y<540)want=source[(y-60)/2][(x-80)/2]&0xffffff;
   assert(frame.pixels[y*800+x]==want);
 }
 for(unsigned i=0;i<4;i++)assert(frame.before[i]==0x5a5a5a5a && frame.after[i]==0x5a5a5a5a);
 pix.drawable.depth=8;source[0][0]=0xffff;present();assert(frame.pixels[60*800+80]==0);
}
'''
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory);(root/'scanout.c').write_text(preamble+body+tests)
    subprocess.run([shutil.which('clang'),'-std=c11','-Wall','-Wextra','-Werror',root/'scanout.c','-o',root/'scanout'],check=True,timeout=180)
    subprocess.run([root/'scanout'],check=True,timeout=180)
print('scaled scanout, exact application oracle, format refusal and bounds passed')
