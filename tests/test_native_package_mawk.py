# SPDX-License-Identifier: BSD-2-Clause
"""Actual selected mawk mapping and filesystem-exec bodies over host storage."""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

import test_native_package_hash as hash_trial
import test_fs_application_profile as application
import test_native_zsh_external as external
import test_native_zsh_file_exec as file_exec

ROOT = Path(__file__).resolve().parents[1]


def mapping_source():
    source = hash_trial.mapping_source()
    replacements = {
        'pages:[128]Page': 'pages:[192]Page',
        'backing:[128][4096]u8': 'backing:[192][4096]u8',
        '/@sizeOf(State)*128+i': '/@sizeOf(State)*192+i',
        's.count==126 and s.count<=128': 's.count==183 and s.count<=192',
        'const counts=[_]usize{8,1,24,59}': 'const counts=[_]usize{8,1,68,72}',
        'HASH_MAPPING_PASS': 'MAWK_MAPPING_PASS',
    }
    for before, after in replacements.items():
        assert source.count(before) == 1, before
        source = source.replace(before, after)
    return source


def binding_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    declarations = '\n'.join(line for line in native.splitlines() if line.startswith(
        ('var service_records:', 'var small_records:', 'var application_records:')))
    binding = '\n'.join(file_exec.block(native, 'fn ' + name + '(')
                        for name in ('importEnabled', 'bindRecords', 'bindPayload', 'resetState'))
    scaffold = application.BINDING_SCAFFOLD.replace('[11520]', '[11584]')
    scaffold = scaffold.replace('@import("memory")', '@import("kernel").memory')
    scaffold = scaffold.replace('@import("roles")', '@import("kernel").roles')
    # Use the production partition constructor, not a fixture quota table.
    scaffold = scaffold.replace('const Partition=struct{first:usize,count:usize,fn alias(p:@This())usize{return @intFromPtr(&payload_storage[p.first]);}};',
        'const Partition=@import("kernel").backing.Partition;')
    return scaffold + application.af09_prelude(native).replace('@import("af09")', '@import("kernel").af09') + declarations + binding


def exec_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    source = hash_trial.process_source().rsplit('pub fn main()void{', 1)[0]
    replacements = {
        'var raw_args:[272]u8': 'var raw_args:[400]u8',
        'var third_bytes:[98305]u8': 'var third_bytes:[278529]u8',
        'var raw_file:[98304]u8': 'var raw_file:[278528]u8',
        'const expected_limit:usize=98304;': 'const expected_limit:usize=278528;',
        'args_mapped=272;file_mapped=98304;': 'args_mapped=400;file_mapped=278528;',
    }
    for before, after in replacements.items():
        assert source.count(before) == 1, before
        source = source.replace(before, after)
    before = 'fn launchStack(_: *State,_:*const launch.Arguments,_:*const elf.Image)void{}'
    assert source.count(before) == 1
    source = source.replace(before, file_exec.block(native, 'fn launchStack('))
    return source + r'''
var stack_bytes:[16384]u8=@splat(0xa5);
fn copy(_: *State,address:usize,value:[]const u8)void{
 check(address>=0x800c000 and address-0x800c000+value.len<=stack_bytes.len,"STACK_COPY_RANGE");
 @memcpy(stack_bytes[address-0x800c000..][0..value.len],value);
}
fn word(s:*State,address:usize,value:u64)void{
 var raw:[8]u8=undefined;std.mem.writeInt(u64,&raw,value,.little);copy(s,address,&raw);
}
fn prepareImage(length:usize)void{
 raw_file=@splat(0);@memcpy(raw_file[0..8],"\x7fELF\x02\x01\x01\x00");
 put16(16,2);put16(18,62);put32(20,1);put64(24,0x200180);put64(32,64);put16(52,64);put16(54,56);put16(56,4);
 ph(0,1,5,0,0x200000,length,length);ph(1,6,4,64,0x200040,4*56,4*56);
 ph(2,7,4,400,0x200190,4,4);ph(3,0x6474e551,6,0,0,0,0);
 raw_file[384]=0x5a;raw_file[length-1]=0xbc;
}
fn prepare(length:usize)void{
 setup();copyChild(1,2);states[2].frozen=true;active=6;
 prepareImage(length);raw_args=@splat(0);raw_args[0]=8;raw_args[8]=4;
 const argv=[_][]const u8{"awk","-v","mode=record","-v","expected=bytecount","-f","mk/state-schema.awk","/pkg/package.tsv"};
 const env=[_][]const u8{"PATH=/pkg/bin","LC_ALL=C","HOME=/pkg","PWD=/pkg"};
 for(argv,0..)|value,i|@memcpy(raw_args[16+i*32..][0..value.len],value);
 for(env,0..)|value,i|@memcpy(raw_args[272+i*32..][0..value.len],value);
 stack_bytes=@splat(0xa5);@memset(stack_bytes[0x2080..0x20a0],0x5a);
}
fn frame(length:usize)Frame{
 return .{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910000,.r10=states[2].freeze_sequence,.r8=0x1000,.r9=length};
}
fn rejected(f:Frame,expected:i64)void{
 const before=states[2];const count=mutations;
 _=fileExecOperation(&f);
 check(response==expected and std.meta.eql(before,states[2]) and mutations==count,"PRE_EFFECT_REJECTION");
 check(std.mem.allEqual(u8,third_bytes[0..278528],0) and third_bytes[278528]==0xa5,"FAILURE_SCRATCH_CLEAR_AND_BOUND");
}
pub fn main()void{
 for([_]usize{512,278528})|length|{
  prepare(length);_=fileExecOperation(&frame(length));
  check(response==0 and loaded_len==length and loaded_entry==0x200180,"FULL_PACKAGE_SNAPSHOT");
  check(states[2].image_commit.pending and states[2].image_commit.image==0xc004,"PENDING_COMMIT");
  check(std.mem.allEqual(u8,third_bytes[0..278528],0) and third_bytes[278528]==0xa5,"SUCCESS_SCRATCH_CLEAR_AND_BOUND");
  check(std.mem.readInt(u64,stack_bytes[0..8],.little)==8,"STACK_ARGC");
  check(std.mem.readInt(u64,stack_bytes[8..16],.little)==0x800e240,"PACKAGE_ARGV_BANK");
  check(std.mem.readInt(u64,stack_bytes[80..88],.little)==0x800e340,"PACKAGE_ENV_BANK");
  check(std.mem.eql(u8,stack_bytes[0x2240..0x23c0],raw_args[16..400]),"COMPLETE_COUNTED_STRINGS");
  check(std.mem.allEqual(u8,stack_bytes[0x2100..0x2200],0xa5),"LEGACY_BANK_UNTOUCHED");
  check(std.mem.allEqual(u8,stack_bytes[0x2080..0x20a0],0x5a),"ENTROPY_PRESERVED");
  check(std.mem.allEqual(u8,stack_bytes[0x2200..0x2240],0xa5),"RETAINED_NAMESPACE_STARTUP_OMISSION");
 }
 for(0..8)|case|{
  prepare(512);var f=frame(512);
  switch(case){
   0=>raw_args[0]=9,
   1=>raw_args[8]=5,
   2=>raw_args[16]=0,
   3=>raw_args[47]='x',
   4=>args_mapped=399,
   5=>f.r8=std.math.maxInt(u64)-100,
   6=>f.rdx=0x910001,
   7=>f.r9=278529,
   else=>unreachable,
  }
  rejected(f,if(case<4 or case==7)-22 else -14);
 }
 std.debug.print("MAWK_FILESYSTEM_EXEC_PASS\n",.{});
}
'''


class MawkKernel(unittest.TestCase):
    def test_actual_boot_record_binding_and_reset_match_selected_partition(self):
        cases = r"""
pub fn main()void{
 for(&states,0..) |*s,i|{
  backing_partitions[i]=Partition.filesystemPackageMawk(i,states.len) catch unreachable;
  const expected=backing_partitions[i].count;
  bindRecords(s);bindPayload(s,@intFromPtr(&payload_storage[backing_partitions[i].first]));
  check(s.pages.len==expected and s.backing.len==expected,"MAWK_BOOT_BINDING");
  s.pages[expected-1].address=0x55;
  resetState(s);
  check(s.pages.len==expected and s.backing.len==expected,"MAWK_RESET_BINDING");
  check(s.pages[expected-1].address==0,"MAWK_RESET_LAST_RECORD");
 }
 check(states[0].pages.len==8192 and states[1].pages.len==640 and states[6].pages.len==FsRoles.mawk_owner_pages,"MAWK_ROLE_CAPS");
 std.debug.print("MAWK_BOOT_BINDING_PASS\n",.{});
}
"""
        # resetState restores the actual alias address, which is not dereferenced
        # by this record test; initial payload uses host-owned aligned storage.
        with tempfile.TemporaryDirectory(prefix='aether-mawk-binding-') as directory:
            root = Path(directory)
            (root / 'main.zig').write_text(binding_source() + cases)
            (root / 'kernel').symlink_to(ROOT / 'kernel', target_is_directory=True)
            (root / 'facade.zig').write_text(
                'pub const roles=@import("kernel/arch/x86_64/native_fs_roles.zig");'
                'pub const memory=@import("kernel/native_memory.zig");'
                'pub const backing=@import("kernel/arch/x86_64/backing_pool.zig");'
                'pub const af09=@import("kernel/native_af09_drain.zig");')
            (root / 'options.zig').write_text(
                'pub const native_package_mawk=true;pub const native_service_workers_skip_rebind=false;')
            command = ['zig', 'run', '-OReleaseSafe', '--cache-dir', str(root / 'cache'),
                       '--global-cache-dir', str(root / 'global'), '--dep', 'kernel', '--dep', 'build_options',
                       f'-Mroot={root}/main.zig',
                       f'-Mkernel={root}/facade.zig',
                       f'-Mbuild_options={root}/options.zig']
            result = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('MAWK_BOOT_BINDING_PASS', result.stderr)

    def test_actual_owner_mapping(self):
        lengths = (512, 272 * 1024, 3101, 1757, 4096, 4096)
        raw = bytearray(192 + sum(lengths))
        raw[:8] = b'AEPA0001'
        struct.pack_into('<III', raw, 8, 1, 6, len(raw))
        offset = 192
        for i, length in enumerate(lengths):
            struct.pack_into('<III', raw, 32 + 24 * i, i + 1, offset, length)
            offset += length
        with tempfile.TemporaryDirectory(prefix='aether-mawk-map-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'mapping.zig').write_text(mapping_source())
            (root / 'kernel/mapping-facade.zig').write_text(
                'pub const hash=@import("native_fs_package_hash.zig");'
                'pub const mawk=@import("native_fs_package_awk.zig");')
            (root / 'payload.bin').write_bytes(raw)
            (root / 'options.zig').write_text(
                'pub const stack=true;pub const native_zsh_external=true;'
                'pub const native_package_hash=true;pub const native_package_mawk=true;')
            command = ['zig', 'run', '--cache-dir', str(root / 'cache'),
                       '--global-cache-dir', str(root / 'global'), '--dep', 'roles',
                       '--dep', 'hash', '--dep', 'build_options', f'-Mroot={root}/mapping.zig',
                       f'-Mroles={root}/kernel/arch/x86_64/native_fs_roles.zig',
                       f'-Mhash={root}/kernel/mapping-facade.zig',
                       f'-Mbuild_options={root}/options.zig']
            result = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('MAWK_MAPPING_PASS', result.stderr)

    def test_actual_exec_arguments_snapshot_stack_and_pre_effect_refusal(self):
        with tempfile.TemporaryDirectory(prefix='aether-mawk-exec-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'kernel/facade.zig').write_text(file_exec.FACADE)
            (root / 'exec.zig').write_text(exec_source())
            options = {**external.OPTIONS, **file_exec.OPTIONS, 'native_zsh_file_exec': True,
                       'native_package_hash': True, 'native_package_mawk': True,
                       'native_package_bytecount': False, 'native_memory': True}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            command = ['zig', 'run', '--cache-dir', str(root / 'cache'),
                       '--global-cache-dir', str(root / 'global'), '--dep', 'kernel',
                       '--dep', 'build_options', f'-Mroot={root}/exec.zig',
                       f'-Mkernel={root}/kernel/facade.zig', f'-Mbuild_options={root}/options.zig']
            result = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('MAWK_FILESYSTEM_EXEC_PASS', result.stderr)


if __name__ == '__main__':
    unittest.main()
