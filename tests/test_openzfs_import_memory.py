# SPDX-License-Identifier: BSD-2-Clause
"""Import-only atomic ARC observations under the existing stdout budget."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from openzfs_elapsed import function
from r1_openzfs_overlays import import_memory_arc

CLANG = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
INC = ROOT / 'user/storage/openzfs-volume/import-memory.inc'

SCAFFOLD = r'''
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
static unsigned aether_import_arc_ready, reads, count, calls;
static unsigned char rows[32];
static unsigned stop_at = UINT_MAX;
static long output_result = 8;
static int64_t lower=4097;
static uint64_t upper=12289, arc_c=32768, arc_c_min=16384, arc_c_max=65536;
static struct { int arcstat_size; } arc_sums;
static struct { int64_t arcs_esize[2], arcs_size[2]; } mru={{4097,4095},{0}},
    mfu={{4096,4096},{0}}, anon={{0},{8193,8191}};
#define arc_mru (&mru)
#define arc_mfu (&mfu)
#define arc_anon (&anon)
#define ARC_BUFC_DATA 0
#define ARC_BUFC_METADATA 1
static int64_t aggsum_lower_bound(void *p) { (void)p; ++reads; return lower; }
static uint64_t aggsum_upper_bound(void *p) { (void)p; ++reads; return upper; }
static int64_t zfs_refcount_count(int64_t *p) { ++reads; return *p; }
long aether_pool_failure_record_byte(unsigned byte) {
    ++calls;
    if (count==stop_at) return output_result;
    if (count>=32) exit(90);
    rows[count++]=(unsigned char)byte;
    return 8;
}
void aether_pool_failure_site(unsigned byte) {
    (void)aether_pool_failure_record_byte(byte);
}
'''


class ImportMemory(unittest.TestCase):
    def run_c(self, source, cases):
        with tempfile.TemporaryDirectory(prefix='aether-import-memory-') as directory:
            work = Path(directory)
            (work / 'probe.c').write_text(source)
            command = [CLANG, '-std=c17', '-O2', '-Wall', '-Wextra', '-Werror',
                       '-I' + str(INC.parent), str(work / 'probe.c'), '-o', str(work / 'probe')]
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            for case in cases:
                result = subprocess.run([str(work / 'probe'), str(case)],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, (case, result.stdout, result.stderr))

    def test_actual_counters_bounds_failure_gates_and_output_budget(self):
        failure = (INC.parent / 'pool-failure.c').read_text()
        source = '#define AETHER_FS_PACKAGE_IMPORT 1\n#define AETHER_PACKAGE_IMPORT_PHASE 4\n'
        source += SCAFFOLD + '#include "import-memory.inc"\n'
        source += function(failure, 'aether_pool_failure_denial')
        source += function(failure, 'aether_pool_failure_pthread')
        source += r'''
static unsigned get(unsigned at) { return rows[at] | (unsigned)rows[at+1]<<8; }
int main(int argc,char **argv) {
    if(argc!=2) return 91;
    unsigned mode=(unsigned)atoi(argv[1]);
    aether_import_arc_ready=mode!=1;
    if(mode==2) lower=-7;
    if(mode==3) upper=UINT64_MAX;
    if(mode==4) lower=(int64_t)65535*4096;
    if(mode==5) mru.arcs_esize[0]=-1;
    if(mode==6) anon.arcs_size[0]=INT64_MAX;
    if(mode==7) arc_c=UINT64_MAX;
    if(mode==8) { stop_at=14; output_result=-28; }
    if(mode==9) { stop_at=14; output_result=4; }
    if(mode==10) { stop_at=14; output_result=0; }
    if(mode==11) { lower=65534*4096LL;upper=65534*4096ULL; }
    if(mode==12) { upper=65534*4096ULL+1; }
    unsigned stage=mode==13?13:15;
    long error=mode==14?-11:-12;
    unsigned tid=mode==15?0:243;
    aether_pool_failure_denial(stage,error,0,tid);
    if(mode>=13) return count==10 && reads==0?0:92;
    if(mode>=8 && mode<=10) {
        unsigned before=calls;
        aether_pool_import_memory_denial();
        return count==14 && before==15 && calls==before?0:93;
    }
    if(count!=25 || rows[0]!=120 || rows[1]!=15 || rows[10]!=0xdb) return 94;
    if(mode==1) {
        for(unsigned i=11;i<25;++i) if(rows[i]!=255) return 95;
        if(reads) return 96;
    } else {
        if(get(11)!=(mode==2?0:mode==4?65535:mode==11?65534:1)) return 97;
        if(get(13)!=(mode==3 || mode==12?65535:mode==11?65534:4)) return 98;
        if(get(15)!=(mode==5?65535:4)) return 99;
        if(get(17)!=(mode==6?65535:4)) return 100;
        if(get(19)!=(mode==7?65535:8) || get(21)!=4 || get(23)!=16) return 101;
        if(reads!=8) return 102;
    }
    unsigned before=calls;
    aether_pool_import_memory_denial();
    if(calls!=before) return 103;
    aether_pool_failure_pthread(11,243);
    if(count!=32 || rows[25]!=66) return 104;
    return 0;
}
'''
        self.run_c(source, range(16))

    def test_arc_ready_follows_init_and_precedes_fini(self):
        rendered = import_memory_arc('''void arc_init(void) { phase(1); }
void arc_fini(void) { phase(2); }
''')
        rendered = rendered.removesuffix('\n#include "import-memory.inc"\n')
        source = r'''
#define AETHER_FS_PACKAGE_IMPORT 1
#define AETHER_PACKAGE_IMPORT_PHASE 4
#include <stdlib.h>
static void phase(unsigned);
''' + rendered + r'''
static void phase(unsigned stage) {
    if(aether_import_arc_ready) exit(stage);
}
int main(void) {
    arc_init();
    if(aether_import_arc_ready!=1) return 3;
    arc_fini();
    return aether_import_arc_ready?4:0;
}
'''
        self.run_c(source, (0,))

    def test_other_roles_compile_without_arc_or_output_dependencies(self):
        for definitions in ('', '#define AETHER_FS_PACKAGE_IMPORT 1\n'
                             '#define AETHER_PACKAGE_IMPORT_PHASE 3\n'):
            source = definitions + '#include "import-memory.inc"\nint main(void) { return 0; }\n'
            self.run_c(source, (0,))


if __name__ == '__main__':
    unittest.main()
