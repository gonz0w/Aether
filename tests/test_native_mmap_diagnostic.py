# SPDX-License-Identifier: BSD-2-Clause
"""Actual mmap failure path and first import-engine diagnostic; no guest."""
from pathlib import Path
import sys
import tempfile
import time
import unittest

from test_native_cleanup import block, compiler_file_limit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_capture import run_capture

SCAFFOLD = r'''
const std=@import("std");const memory=@import("memory");
const arena=memory.Arena(if(installed_probe) memory.desktop_engine_pages else 8192);
const service_memory=true;const supervised=true;
const Frame=struct{rax:u64=0,rdi:u64=0,rsi:u64=0,rdx:u64=0,rcx:u64=0,r10:u64=0,r8:u64=0,r9:u64=0};
const Execution=struct{frame:Frame=.{},fs:u64=0,clear_tid:usize=0,wait:struct{address:usize=0}=.{}};
const Child=struct{running:bool=false,execution:Execution=.{},stack:usize=0,stack_bytes:usize=0};
const State=struct{
 pages:[8]memory.Page=@splat(.{}),backing:[8][4096]u8=@splat(@splat(0xa5)),
 pts:[32][512]u64=@splat(@splat(0)),pt_index:[32]usize=@splat(0),pt_count:usize=0,
 pd:[512]u64=@splat(0),count:usize=0,admitted:bool=true,terminal:bool=false,memory_cap:u64=7,generation:u64=1,
 execution:Execution=.{},children:[0]Child=.{},memory_protect_denied:bool=false,
 fn records(s:*State)[]memory.Page{return &s.pages;}
 fn payload(s:*State)[][4096]u8{return &s.backing;}
 fn context(s:*State)*Execution{return &s.execution;}
 fn contexts(_: *State)[0]*Execution{return .{};}
};
var states:[2]State=@splat(.{});var active:usize=0;var response:i64=99;
var effects:usize=0;var output:[320]u8=undefined;var output_bytes:usize=0;var output_calls:usize=0;
const serial=struct{fn write(raw:[]const u8)void{
 check(raw.len<=160 and raw.len<=output.len-output_bytes,"OUTPUT_CAP");
 @memcpy(output[output_bytes..][0..raw.len],raw);output_bytes+=raw.len;output_calls+=1;
}};
fn check(ok:bool,comptime marker:[]const u8)void{if(!ok){std.debug.print("{s}\n",.{marker});std.process.exit(91);}}
fn result(s:*State,value:i64)void{response=value;s.execution.frame.rax=@bitCast(value);}
fn select()*const Frame{return &states[active].execution.frame;}
fn supervisorSlot()usize{return 99;}
fn arenaEnd(s:*State)usize{return memory.base+s.pages.len*4096;}
fn contextView(list:*const [0]*Execution)[]const *Execution{return list;}
fn phys(_:anytype)u64{return 0x1000;}
fn backingFrame(_: *State,index:usize)u64{return 0x200000+index*4096;}
fn memoryAlias(_: *State,_:usize,_:bool)void{effects+=1;}
fn flushMemory()void{effects+=1;}
fn reset()void{states=@splat(.{});active=0;response=99;effects=0;output_bytes=0;output_calls=0;import_mmap_reported=false;}
fn frame(bytes:u64)Frame{return .{.rax=0x22001,.rdi=7,.rsi=bytes,.rdx=3};}
fn same(before:[2]State)void{
 var expected=before;
 expected[active].execution.frame.rax=@bitCast(@as(i64,-12));
 check(std.meta.eql(expected,states),"FAILED_COMPLETE_STATE_NONMUTATION");
 check(effects==0,"FAILED_MAPPING_EFFECTS");
}
fn exhausted(bytes:u64,cause:[]const u8,free:usize)void{
 const before=states;const f=frame(bytes);_=memoryOperation(&f);
 check(response==-12,"UNCHANGED_ENOMEM");same(before);
 if((importEnabled() or expect_seed) and active==0){
  var expected:[160]u8=undefined;
  const row=std.fmt.bufPrint(&expected,(if(expect_seed) "NATIVE SEED" else "NATIVE IMPORT") ++ " MMAP v=1 slot=0 bytes={d} backing_free={d} records_free={d} cause={s}\n",.{bytes,free,free,cause}) catch unreachable;
  check(std.mem.eql(u8,output[0..output_bytes],row),"EXACT_FAILURE_CAUSE");
  check(output_calls==1 and import_mmap_reported,"FIRST_FAILURE_LATCH");
 }else check(output_bytes==0 and !import_mmap_reported,"PROFILE_SLOT_GATE");
}
'''

CASES = r'''
test "actual default map refuses quota without mutation and reports once"{
 reset();states[0].pages[0]=.{.address=0x200000,.flags=5};
 exhausted(8*4096,"quota",7);
 states[0].generation+=1;
 const before=states;const count=output_calls;const f=frame(9*4096);_=memoryOperation(&f);same(before);
 check(response==-12 and output_calls==count,"FIRST_FAILURE_ONLY");
}
test "actual default map separates fragmented virtual arena from free slots"{
 reset();for(0..4)|i|states[0].pages[i]=.{.address=memory.base+i*8192,.flags=7,.anonymous=true};
 exhausted(8192,"arena",4);
}
test "actual leaf table reservation refuses before all mapping effects"{
 reset();states[0].pt_count=32;for(&states[0].pt_index,0..)|*entry,i|entry.*=i;
 exhausted(4096,"tables",8);
}
test "other profile slot operations and errno cases stay silent"{
 reset();active=1;exhausted(9*4096,"quota",8);
 reset();var f=frame(0);_=memoryOperation(&f);
 check(response==-22 and output_bytes==0 and !import_mmap_reported,"INVALID_LENGTH_SILENT");
 f=frame(9*4096);f.rdx=7;_=memoryOperation(&f);
 check(response==-13 and output_bytes==0 and !import_mmap_reported,"PERMISSION_SILENT");
 f=frame(9*4096);f.r8=1;_=memoryOperation(&f);
 check(response==-22 and output_bytes==0 and !import_mmap_reported,"RESERVED_SILENT");
 f=frame(9*4096);f.rdi=8;_=memoryOperation(&f);
 check(response==-13 and output_bytes==0 and !import_mmap_reported,"AUTHORITY_SILENT");
 f=frame(8192);f.rax=0x22003;f.rsi=memory.base;_=memoryOperation(&f);
 check(response==-12 and output_bytes==0 and !import_mmap_reported,"UNMAP_SILENT");
 f=frame(0);f.rax=0x22000;f.rdx=0;_=memoryOperation(&f);
 check(response==8 and output_bytes==0 and !import_mmap_reported,"QUERY_SILENT");
 f=frame(4096);_=memoryOperation(&f);
 check(response==memory.base and output_bytes==0 and !import_mmap_reported,"SUCCESS_SILENT");
}
test "largest valid request formats within one bounded row"{
 reset();exhausted(std.math.maxInt(u64)-4095,"quota",8);
 check(output_bytes<=160,"OUTPUT_CAP");
}
'''


class ImportMmapDiagnostic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler_file_limit(cls)
        cls.deadline = time.monotonic() + 300

    def run_case(self, imported, omission=None, *, installed=False, seed=False):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        latch = 'var import_mmap_reported = false;'
        self.assertEqual(native.count(latch), 1)
        actual = '\n'.join(block(native, anchor) for anchor in
                           ('fn importMmapFailure(', 'fn memoryError(', 'fn memoryOperation(', 'fn importEnabled('))
        if omission:
            old, new = omission
            self.assertEqual(actual.count(old), 1)
            actual = actual.replace(old, new)
        with tempfile.TemporaryDirectory(prefix='aether-mmap-diagnostic-') as folder:
            work = Path(folder)
            options = work / 'options.zig'
            options.write_text('pub const native_package_import=' + str(imported).lower() + ';\n' +
                '\n'.join('pub const ' + name + '=false;' for name in
                          ('native_threads_skip_pin', 'native_wait_skip_pin', 'native_memory_deny_protect_once',
                           'native_memory_skip_protect', 'native_memory_skip_zero')))
            source = work / 'actual.zig'
            profiles = (f'const installed_probe={str(installed).lower()};'
                        f'const package_seed={str(seed).lower()};'
                        f'const expect_seed={str(installed and seed).lower()};')
            source.write_text(SCAFFOLD + profiles + latch + actual + CASES)
            command = ['zig', 'test', '--cache-dir', str(ROOT / '.zig-cache'),
                       '--global-cache-dir', str(ROOT / '.zig-cache/global'),
                       '--dep', 'memory', '--dep', 'build_options', '-Mroot=' + str(source),
                       '-Mmemory=' + str(ROOT / 'kernel/native_memory.zig'),
                       '-Mbuild_options=' + str(options)]
            remaining = self.deadline - time.monotonic()
            self.assertGreater(remaining, 0, 'mmap diagnostic aggregate deadline')
            return run_capture(command, cwd=ROOT, timeout=min(60, remaining), limit=4 * 1024 * 1024)

    def test_actual_import_and_unselected_profiles(self):
        for imported in (True, False):
            with self.subTest(imported=imported):
                result = self.run_case(imported)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_installed_writer_only(self):
        for installed, seed in ((True, True), (True, False), (False, True)):
            with self.subTest(installed=installed, seed=seed):
                result = self.run_case(False, installed=installed, seed=seed)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_semantic_omissions_compile_and_fail_the_oracle(self):
        for imported, old, new, marker in (
            (True, 'active != 0', 'active > 1', 'PROFILE_SLOT_GATE'),
            (False, '!importEnabled()', 'false', 'PROFILE_SLOT_GATE'),
            (True, 'err != error.Exhausted', 'err == error.Exhausted and false', 'PERMISSION_SILENT'),
            (True, 'or import_mmap_reported', 'or false', 'FIRST_FAILURE_ONLY'),
            (True, 'if (table_failure)', 'if (!table_failure)', 'EXACT_FAILURE_CAUSE'),
            (True, 'requested > free_records', 'requested < free_records', 'EXACT_FAILURE_CAUSE'),
        ):
            with self.subTest(omission=marker):
                result = self.run_case(imported, (old, new))
                self.assertNotEqual(result.returncode, 0)
                self.assertNotRegex(result.stderr, r':\d+:\d+: error:')
                self.assertIn(marker, result.stderr)


if __name__ == '__main__':
    unittest.main()
