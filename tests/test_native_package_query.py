# SPDX-License-Identifier: BSD-2-Clause
"""Execute selected query loader/lineage bodies with owned host storage."""
from pathlib import Path
import shutil
import subprocess
import struct
import tempfile
import unittest

import test_native_package_hash as hash_trial
import test_native_zsh_external as external
import test_native_zsh_file_exec as file_exec
import test_zsh_owner_capacity as capacity

ROOT = Path(__file__).resolve().parents[1]


def process_source():
    source = hash_trial.process_source().rsplit('pub fn main()void{', 1)[0]
    replacements = {
        'var raw_args:[272]u8': 'var raw_args:[512]u8',
        'var third_bytes:[98305]u8': 'var third_bytes:[278529]u8',
        'var raw_file:[98304]u8': 'var raw_file:[278528]u8',
        'const expected_limit:usize=98304;': 'const expected_limit:usize=278528;',
        'var app_raw:[320]u8': 'var app_raw:[560]u8',
        'fn launchStack(_: *State,_:*const launch.Arguments,_:*const elf.Image)void{}':
            'fn launchStack(_: *State,args:anytype,_:*const elf.Image)void{check(args.argc==2 and args.envc==1,"PACKED_ARGUMENTS_REACH_LOADER");}',
    }
    for before, after in replacements.items():
        assert source.count(before) == 1, before
        source = source.replace(before, after)
    start = source.index(' app_raw=@splat(0);@memcpy(app_raw[0..8],"AENAP002");')
    end = source.index(' channels[11].read_started=true;', start)
    source = source[:start] + r''' queryArgs();app_raw=@splat(0);@memcpy(app_raw[0..8],"AENAP003");
 std.mem.writeInt(u64,app_raw[8..16],560,.little);@memcpy(app_raw[16..528],&raw_args);
 std.mem.writeInt(u64,app_raw[528..536],100,.little);
 std.mem.writeInt(u64,app_raw[536..544],channels[11].cap(0),.little);
 std.mem.writeInt(u64,app_raw[544..552],channels[10].cap(1),.little);
''' + source[end:]
    return source + r'''
fn queryArgs()void{
 raw_args=@splat(0);raw_args[0]=2;raw_args[2]=1;raw_args[4]=166;raw_args[6]=1;
 raw_args[18]=4;raw_args[56]=156;
 @memcpy(raw_args[128..132],"awk\x00");@memset(raw_args[132..283],'a');
 @memcpy(raw_args[284..294],"ROOT=/pkg\x00");args_mapped=512;
 query_cache_lengths=.{98304,512};
}
fn fileFrame()Frame{return .{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910000,.r10=states[2].freeze_sequence,.r8=0x1000,.r9=98304};}
fn shellFrame()Frame{return .{.rax=0x23007,.rdi=0xa001,.rsi=2,.rdx=0xc001,.r10=states[2].freeze_sequence,.r8=0x1000};}
pub fn main()void{
 setup();queryArgs();copyChild(1,2);copyChild(2,3);copyChild(3,4);copyChild(4,5);
 check(hashLastSlot()==5 and hashProcessValid(5,true),"FIFTH_EXISTING_PARTITION_AND_LINEAGE");
 states[4].generation+=1;check(!hashProcessValid(5,true),"STALE_ANCESTOR_DENIES_FIFTH");
 setup();queryArgs();copyChild(1,2);states[2].frozen=true;
 const sequence=states[2].freeze_sequence;
 _=execOperation(&shellFrame());
 check(response==0 and states[2].image_commit.pending and states[2].image_commit.image==0xc001,"SEALED_ZSH_REENTRY");
 check(!hashProcessValid(2,true),"UNPUBLISHED_SHELL_CANNOT_FORK");
 _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=sequence});
 check(response==0 and hashProcessValid(2,true),"PUBLISHED_SHELL_RETAINS_FORK_LINEAGE");
 states[2].frozen=true;states[2].freeze_sequence+=1;
 _=fileExecOperation(&fileFrame());
 check(response==0 and loaded_len==98304 and states[2].image_commit.image==0xc004,"REENTERED_SHELL_EXECUTES_CACHED_TOOL");
 _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=states[2].freeze_sequence});
 check(response==0 and !hashProcessValid(2,true),"TOOL_LOSES_SHELL_AUTHORITY");
 const committed=mutations;states[2].frozen=true;
 _=execOperation(&shellFrame());check(response==-13 and mutations==committed,"TOOL_CANNOT_REGAIN_SHELL");
 for(0..7)|case|{
  setup();queryArgs();copyChild(1,2);states[2].frozen=true;
  var f=shellFrame();
  switch(case){0=>active=2,1=>f.rdi=0,2=>f.rdx=0xc002,3=>f.r10+=1,4=>states[1].generation+=1,5=>raw_args[76]=1,6=>args_mapped=511,else=>unreachable,}
  var before=states[2];const effects=mutations;
  _=execOperation(&f);
  if(active==2)before.execution.frame.rax=@bitCast(response);
  if(!(response<0 and std.meta.eql(before,states[2]) and mutations==effects))std.debug.print("case={d} response={d}\n",.{case,response});
  check(response<0 and std.meta.eql(before,states[2]) and mutations==effects,"SEALED_REENTRY_PRE_EFFECT_REJECTION");
 }
 for(0..5)|case|{
  setup();queryArgs();copyChild(1,2);states[2].frozen=true;
  var f=fileFrame();
  switch(case){0=>f.rdx+=1,1=>f.r9-=1,2=>f.r9+=1,3=>raw_args[18]=1,4=>query_cache_lengths[0]=0,else=>unreachable,}
  const before=states[2];const effects=mutations;
  _=fileExecOperation(&f);
  check(response<0 and std.meta.eql(before,states[2]) and mutations==effects,"EXACT_CACHE_AND_PACKED_VECTOR_REJECTION");
  check(std.mem.allEqual(u8,third_bytes[0..278528],0),"KERNEL_SCRATCH_CLEARED_ON_REJECTION");
 }
 std.debug.print("QUERY_PROCESS_PASS\n",.{});
}
'''


def mapping_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    scaffold = capacity.MAPPING.replace('pages:[128]Page', 'pages:[192]Page')
    scaffold = scaffold.replace('backing:[128][4096]u8', 'backing:[192][4096]u8')
    scaffold = scaffold.replace('/@sizeOf(State)*128+i', '/@sizeOf(State)*192+i')
    bodies = '\n'.join(file_exec.block(native, 'fn ' + name + '(') for name in
                       ('importEnabled', 'queryEnabled', 'addPage', 'byte', 'mapOwnerStack', 'mapQueryOwner'))
    return scaffold + 'const choice_development=false;const cc_development=false;const disk_development=false;const DiskDevice=struct{};const development=false;const make_development=false;var development_wc_length:usize=0;var development_pair_length:usize=0;var make_reference_first:usize=0;var make_reference_length:usize=0;const FsQuery=@import("query");var query_cache_lengths:[2]usize=.{0,0};var import_installed_length:usize=0;var import_channel_phase:u32=0;\n' + bodies + r'''
pub fn main()void{
 const s=&states[6];for(0..31)|i|addPage(s,0x400000+i*4096,5);mapOwnerStack(s);
 const raw=@embedFile("reference.bin");mapQueryOwner(s,raw);
 check(import_channel_phase==0,"QUERY_HAS_NO_IMPORT_HANDOFF_PHASE");
 if(raw[12]==1){
  check(s.count==110 and query_cache_lengths[0]==0 and query_cache_lengths[1]==0,"SEED_ONLY_REFERENCE_PAGES");
  for([_]usize{0x910000,0x954000,0x9a0000})|base|check(byte(s,base,false)==null,"NO_SEED_CACHE_MAPPING");
  std.debug.print("QUERY_MAPPING_PASS\n",.{});return;
 }
 check(s.count==176 and s.count<=192,"QUERY_COLD_OWNER_PAGE_BOUND");
 check(query_cache_lengths[0]==270264 and query_cache_lengths[1]==208088,"EXACT_CACHE_LENGTHS");
 const bases=[_]usize{0x900000,0x909000,0xa00000,0x910000,0x954000,0x9a0000};
 const counts=[_]usize{8,1,1,66,51,15};
 for(bases,counts,0..)|base,pages,region|{
  for(0..pages)|i|{
   const address=base+i*4096;
   check(byte(s,address,false)!=null,"QUERY_REQUIRED_MAPPING");
   check((byte(s,address,true)!=null)==(region!=2),"QUERY_REFERENCE_RO_CACHE_RW");
   for(states[0..6])|*peer|check(pte(peer,address)==0,"QUERY_MAPPING_PEER_ISOLATION");
   if(region!=2)for(0..4096)|j|check(byte(s,address+j,false).?.*==0,"QUERY_CACHES_ZERO_BEFORE_VALIDATION");
  }
 }
 std.debug.print("QUERY_MAPPING_PASS\n",.{});
}
'''


class QueryKernel(unittest.TestCase):
    def check_mapping(self, phase):
        lengths = [270264, 19, 0, 1208, 208088, 9717, 4422, 41089, 3101, 1757]
        raw = bytearray(1024)
        raw[:8] = b'AEPQ0001'
        struct.pack_into('<IIII', raw, 8, 1, phase, 10, len(raw))
        for i, length in enumerate(lengths):
            offset = len(raw) if phase == 1 and i < 4 and length else 0
            struct.pack_into('<IIII', raw, 64 + i * 64, i + 1, 0o700 if i in (0, 4) else 0o600, length, offset)
            if offset:
                raw.extend(bytes(length))
        struct.pack_into('<I', raw, 20, len(raw))
        with tempfile.TemporaryDirectory(prefix='aether-query-mapping-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'mapping.zig').write_text(mapping_source())
            (root / 'reference.bin').write_bytes(raw)
            (root / 'options.zig').write_text('pub const stack=true;pub const native_zsh_external=true;pub const native_package_query=true;')
            result = subprocess.run(
                ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                 '--dep', 'query', '--dep', 'roles', '--dep', 'build_options', f'-Mroot={root}/mapping.zig',
                 f'-Mroles={root}/kernel/arch/x86_64/native_fs_roles.zig',
                 f'-Mquery={root}/kernel/native_fs_package_query.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('QUERY_MAPPING_PASS', result.stderr)

    def test_actual_query_seed_and_cold_mapping(self):
        for phase in (1, 3):
            with self.subTest(phase=phase):
                self.check_mapping(phase)

    def test_actual_query_process_and_exec(self):
        with tempfile.TemporaryDirectory(prefix='aether-query-kernel-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'kernel/facade.zig').write_text(file_exec.FACADE)
            (root / 'process.zig').write_text(process_source())
            options = {**external.OPTIONS, **file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_bytecount': False}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            result = subprocess.run(
                ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                 '--dep', 'kernel', '--dep', 'build_options', f'-Mroot={root}/process.zig',
                 f'-Mkernel={root}/kernel/facade.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('QUERY_PROCESS_PASS', result.stderr)
