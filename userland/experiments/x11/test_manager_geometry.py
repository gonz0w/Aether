# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the exported manager helper with the pinned FVWM gravity bodies."""
from pathlib import Path
import subprocess
import tempfile
import shutil
HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[5] / 'fvwm3'
COMMIT = '9c6308ca287bd5ef2a51d6386579af9f67e91ae8'
raw = subprocess.check_output(['git', '-C', SOURCE, 'show', COMMIT + ':libs/gravity.c'], text=True, timeout=180)

def function(name):
    start = raw.index('\nvoid ' + name + '(') + 1
    brace = raw.index('{', start)
    end = brace + 1
    depth = 1
    while depth:
        depth += (raw[end] == '{') - (raw[end] == '}')
        end += 1
    return raw[start:end]
helper = (HERE / 'manager-glue.c').read_text()
helper = helper[helper.index('int aether_fvwm_geometry('):]
preamble = '''
#include <assert.h>
#include <string.h>
#define ForgetGravity 0
#define StaticGravity 10
typedef struct {int x,y,width,height;} rectangle;
struct _gravity_offset { int x,y; };
extern void gravity_resize(int,rectangle *,int,int) __attribute__((weak));
'''
test = '''
int main(void) {
 int out[4]={123,456,789,101};
 assert(!aether_fvwm_geometry(1,30,40,80,60,6,20,out));
 assert(out[0]==30 && out[1]==40 && out[2]==86 && out[3]==80);
 assert(!aether_fvwm_geometry(5,30,40,80,60,6,20,out));
 assert(out[0]==27 && out[1]==30 && out[2]==86 && out[3]==80);
 assert(!aether_fvwm_geometry(9,30,40,80,60,6,20,out));
 assert(out[0]==24 && out[1]==20 && out[2]==86 && out[3]==80);
 int before[4];memcpy(before,out,sizeof out);
 assert(aether_fvwm_geometry(11,30,40,80,60,6,20,out)==-1);
 assert(!memcmp(out,before,sizeof out));
 assert(aether_fvwm_geometry(1,30,40,80,60,-80,20,out)==-1);
 assert(aether_fvwm_geometry(1,30,40,80,60,6,20,0)==-1);
}
'''
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root / 'test.c').write_text(preamble + function('gravity_get_offsets') + function('gravity_resize') + helper + test)
    subprocess.run([shutil.which('clang'), '-std=c11', '-Wall', '-Wextra', '-Werror', root / 'test.c', '-o', root / 'test'], check=True, timeout=180)
    subprocess.run([root / 'test'], check=True, timeout=180)
print('actual FVWM gravity helper and refusal controls passed')
