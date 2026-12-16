# SPDX-License-Identifier: BSD-2-Clause
"""Actual Make-profile mapping and copy bodies, with owned host backing; no guest."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

import test_native_package_import as package_import
import test_native_package_query as query
import test_native_zsh_file_exec as file_exec
import test_native_zsh_external as external

ROOT = Path(__file__).resolve().parents[1]


def reference():
    raw = bytearray()
    for tag, notice, size, limit in zip(
            (b'AEDEV001', b'AEDEVWC1', b'AEDEVGC1', b'AEDEVMA1'),
            (1286, 666, 18652, 35151), (32, 64, 176, 316), (48, 100, 196, 352)):
        lengths = (size * 1024, notice, 1, 1, 1, limit * 1024 - 64 - size * 1024 - notice - 3)
        raw.extend(struct.pack('<8s6I32x', tag, *lengths))
        raw.extend(bytes([len(raw) % 251]) * sum(lengths))
    return raw


def mapping_source():
    source = query.mapping_source().rsplit('pub fn main()void{', 1)[0]
    source = source.replace('[7]', '[11]').replace('[192]', '[320]')
    source = source.replace('*192+', '*320+').replace('return 6;', 'return 10;')
    source = source.replace('const development=false;const make_development=false;',
                            'const development=true;const make_development=true;')
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    return source + '\n' + file_exec.block(native, 'fn clearMakeStaging(') + r'''
pub fn main()void{
 const s=&states[10];for(0..33)|i|addPage(s,0x400000+i*4096,5);mapOwnerStack(s);
 const raw=@embedFile("reference.bin");mapQueryOwner(s,raw);
 check(s.count==299 and s.count<=FsRoles.make_owner_pages,"EXACT_MAKE_OWNER_LEDGER");
 check(query_cache_lengths[0]==0 and query_cache_lengths[1]==0,"NO_QUERY_TOOL_CACHES");
 for([_]usize{0x910000,0x954000,0x9a0000,0x9c0000,0x9ff000,0xac0000,0xaff000,0xb4f000,0xb50000})|address|
  check(byte(s,address,false)==null,"MAKE_GUARDS_AND_OLD_CACHE_ABSENT");
 for(0..174)|i|{
  const address=0xa00000+i*4096;
  check(pte(s,address)==backingFrame(s,make_reference_first+i)|5|nx,"REFERENCE_RO_NX");
  check(byte(s,address,true)==null,"REFERENCE_WRITE_DENIED");
  for(states[0..10])|*peer|check(pte(peer,address)==0,"REFERENCE_PEER_DENIED");
 }
 const pinned:[*]const u8=@ptrCast(&s.backing[make_reference_first]);
 check(make_reference_length==raw.len and std.mem.eql(u8,pinned[0..raw.len],raw),"PINNED_BACKING_REFERENCE_EXACT");
 for(0..79)|i|{
  const address=0xb00000+i*4096;
  check(pte(s,address)&(7|nx)==7|nx,"STAGING_RW_NX");
  for(states[0..10])|*peer|check(pte(peer,address)==0,"STAGING_PEER_DENIED");
  check(byte(s,address,true).?.*==0,"STAGING_ZERO_ENTRY");
  byte(s,address,true).?.*=0xcc;
 }
 clearMakeStaging();
 for(0..79)|i|check(byte(s,0xb00000+i*4096,true).?.*==0,"STAGING_ZERO_EXIT");
 check(std.mem.eql(u8,pinned[0..raw.len],raw),"STAGING_CLEAR_PRESERVES_REFERENCE");
 std.debug.print("MAKE_MAPPING_PASS\n",.{});
}
'''


def process_source():
    source = package_import.source().rsplit('pub fn main()void{', 1)[0]
    source = source.replace('const development=false;const make_development=false;',
                            'const development=true;const make_development=true;')
    source = source.replace('var third_bytes:[278529]u8', 'var third_bytes:[327681]u8')
    source = source.replace('var raw_file:[278528]u8', 'var raw_file:[327680]u8')
    source = source.replace('const file_address:usize=0x910000;', 'const file_address:usize=0xb00000;')
    source = source.replace('const expected_limit:usize=278528;', 'const expected_limit:usize=327680;')
    return source + r'''
fn makeSetup()void{
 setup();queryArgs();copyChild(1,2);states[2].frozen=true;
 ph(0,1,5,0,0x200000,300*1024,300*1024);file_mapped=300*1024;
 // Pin four independent frame records in the exact Owner's private backing.
 var at:usize=0;const owner=&states[10];const pinned:[*]u8=@ptrCast(&owner.backing[0]);
 for([_] []const u8{"AEDEV001","AEDEVWC1","AEDEVGC1","AEDEVMA1"},[_]u32{1286,666,18652,35151},0..)|tag,notice,index|{
  @memset(pinned[at..][0..64],0);@memcpy(pinned[at..][0..8],tag);
  for(0..6)|member|std.mem.writeInt(u32,pinned[at+8+member*4..][0..4],1,.little);
  const size:usize=if(index==3)300*1024 else 512;
  ph(0,1,5,0,0x200000,size,size);
  raw_file[511]=@intCast(index);
  std.mem.writeInt(u32,pinned[at+8..][0..4],@intCast(size),.little);
  std.mem.writeInt(u32,pinned[at+12..][0..4],notice,.little);
  @memcpy(pinned[at+64..][0..size],raw_file[0..size]);at+=64+size+notice+4;
 }
 make_reference_first=0;make_reference_length=at;
}
fn makeFrame()Frame{return .{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0xb00000,.r10=states[2].freeze_sequence,.r8=0x1000,.r9=300*1024};}
fn stageMember(index:usize)usize{
 const pinned:[*]const u8=@ptrCast(&states[10].backing[0]);
 const reference_raw=pinned[0..make_reference_length];
 const selected=FsQuery.parseMakeDevelopment(reference_raw) catch unreachable;
 const member=selected.development_members[index];
 file_mapped=member.length;@memcpy(raw_file[0..file_mapped],reference_raw[member.offset..][0..file_mapped]);
 return member.length;
}
fn makeParent()void{
 makeSetup();raw_args[8]=3;_=fileExecOperation(&makeFrame());
 check(response==0 and states[2].import_find and states[2].image_commit.image==0xc005,"MAKE_ROLE_BINDS_VERIFIED_EXECUTABLE");
 _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=states[2].freeze_sequence});
 check(response==0 and hashProcessValid(2,true),"MAKE_ROLE_PUBLISHED");
 // The harness load records image effects. Give the real copy body one page.
 states[2].count=1;states[2].pages[0]=.{.address=0x200000,.flags=5};
 states[2].freeze_sequence+=1;
}
fn recipeChild()void{
 makeParent();copyChild(2,3);states[3].frozen=true;states[3].freeze_sequence=7;
 check(states[3].import_callback,"MAKE_COPY_RETAINS_PROVENANCE");
 raw_args[8]=0;
}
fn recipeFrame(length:usize)Frame{return .{.rax=0x2300b,.rdi=0xa001,.rsi=3,.rdx=0xb00000,.r10=7,.r8=0x1000,.r9=length};}
fn recipes()void{
 for(0..3)|index|{
  recipeChild();const length=stageMember(index);
  _=fileExecOperation(&recipeFrame(length));
  check(response==0 and loaded_len==512 and states[3].image_commit.image==0xc004 and !states[3].import_callback and !states[3].import_find,"MAKE_RECIPE_COMMITS_ORDINARY_TOOL");
  check(std.mem.allEqual(u8,raw_file[0..file_mapped],0) and std.mem.allEqual(u8,third_bytes[0..327680],0),"RECIPE_STAGING_AND_SCRATCH_CLEARED");
  _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=3,.rdx=7});
  check(response==0 and !hashProcessValid(3,true),"RECIPE_TOOL_LOSES_PROCESS_AUTHORITY");
 }
 for(0..8)|case|{
  recipeChild();var length=stageMember(1);var f=recipeFrame(length);
  switch(case){
   0=>{length=stageMember(3);f.r9=length;},
   1=>raw_args[8]=3,2=>f.r10+=1,3=>states[2].generation+=1,
   4=>raw_file[510]^=1,5=>f.r9-=1,6=>states[3].generation+=1,
   7=>args_mapped-=1,else=>unreachable,
  }
  const before=states[3];const effects=mutations;_=fileExecOperation(&f);
  check(response<0 and std.meta.eql(before,states[3]) and mutations==effects,"MAKE_RECIPE_REFUSAL_PRESERVES_COPIED_PROCESS");
  check(std.mem.allEqual(u8,raw_file[0..file_mapped],0) and std.mem.allEqual(u8,third_bytes[0..327680],0),"RECIPE_REFUSAL_CLEARS_STAGING");
 }
 recipeChild();const effects=mutations;const before=states[3];
 _=copyOperation(&copyFrame(3,4));
 check(response==-95 and mutations==effects and std.meta.eql(before,states[3]) and !states[4].admitted,"MAKE_RECIPE_CANNOT_RECURSIVELY_COPY");
 _=execOperation(&.{.rax=0x23007,.rdi=0xa001,.rsi=3,.rdx=0xc001,.r10=7,.r8=0x1000});
 check(response==-13 and mutations==effects and std.meta.eql(before,states[3]),"MAKE_RECIPE_CANNOT_ENTER_SHELL");
 makeParent();states[2].frozen=true;raw_args[8]=0;const len=stageMember(1);var f=makeFrame();f.r9=len;
 const parent=states[2];const parent_effects=mutations;_=fileExecOperation(&f);
 check(response==-13 and mutations==parent_effects and std.meta.eql(parent,states[2]),"MAKE_PARENT_CANNOT_REPLACE_ITSELF");
}
pub fn main()void{
 makeSetup();_=fileExecOperation(&makeFrame());
 check(response==0 and loaded_len==300*1024 and states[2].image_commit.pending,"PINNED_MAKE_COPY_COMMITS");
 check(std.mem.allEqual(u8,third_bytes[0..327680],0),"MAKE_KERNEL_SCRATCH_ZERO_SUCCESS");
 check(std.mem.allEqual(u8,raw_file[0..file_mapped],0),"MAKE_STAGING_ZERO_SUCCESS");
 for(0..10)|case|{
  makeSetup();var f=makeFrame();
  switch(case){
   0=>active=2,1=>f.rdi=0,2=>f.rdx=0x9c0000,3=>f.rdx=0xb00001,
   4=>f.r9-=1,5=>f.r9=327681,6=>raw_file[300*1024-1]^=1,
   7=>f.r10+=1,8=>states[10].admitted=false,
   9=>states[2].import_callback=true,else=>unreachable,
  }
  const before=states[2];const effects=mutations;
  const stage=raw_file[0];_=fileExecOperation(&f);
  var expected=before;if(case==0)expected.execution.frame.rax=@bitCast(response);
  check(response<0 and std.meta.eql(expected,states[2]) and mutations==effects,"MAKE_REFUSAL_NO_TARGET_EFFECTS");
  check(std.mem.allEqual(u8,third_bytes[0..327680],0),"MAKE_SCRATCH_ZERO_REFUSAL");
  if(case==0 or case==1 or case==8)check(raw_file[0]==stage,"PEER_REFUSAL_CANNOT_CLEAR_OWNER")
  else check(std.mem.allEqual(u8,raw_file[0..file_mapped],0),"OWNER_REFUSAL_CLEARS_STAGING");
 }
 for(0..3)|index|{
  makeSetup();raw_args[8]=3;var f=makeFrame();f.r9=stageMember(index);
  const before=states[2];const effects=mutations;_=fileExecOperation(&f);
  check(response==-13 and mutations==effects and std.meta.eql(before,states[2]),"ORDINARY_TOOL_CANNOT_GAIN_MAKE_ROLE");
 }
 recipes();
 std.debug.print("MAKE_COPY_PASS\n",.{});
}
'''


class DevelopmentMakeKernel(unittest.TestCase):
    def run_program(self, source, *, mapping, disk=False):
        with tempfile.TemporaryDirectory(prefix='aether-make-kernel-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            if mapping:
                source = package_import.mapping_fixture(root, source)
            (root / 'main.zig').write_text(source)
            (root / 'reference.bin').write_bytes(reference()[:344 * 1024] if disk else reference())
            options = {**external.OPTIONS, **file_exec.OPTIONS,
                       'stack': True, 'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False, 'native_development': True,
                       'native_development_make': True, 'native_development_disk': disk}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items())
                + 'pub const native_development_choice_pins:[128]u8=@splat(0);')
            command = ['zig', 'run', '--cache-dir', str(root / 'cache'),
                       '--global-cache-dir', str(root / 'global')]
            if mapping:
                command += ['--dep', 'kernel', '--dep', 'build_options',
                            f'-Mroot={root}/main.zig', f'-Mkernel={root}/kernel/fixture.zig']
            else:
                facade = file_exec.FACADE.replace('native_fs_package_query.zig', 'native_fs_package_import.zig')
                facade += 'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");'
                (root / 'kernel/facade.zig').write_text(facade)
                command += ['--dep', 'kernel', '--dep', 'build_options',
                            f'-Mroot={root}/main.zig', f'-Mkernel={root}/kernel/facade.zig']
            command += [f'-Mbuild_options={root}/options.zig']
            result = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('MAKE_MAPPING_PASS' if mapping else 'MAKE_COPY_PASS', result.stderr)

    def test_actual_mapping_reference_and_staging_cleanup(self):
        self.run_program(mapping_source(), mapping=True)

    def test_disk_mapping_absence_guards_and_authority(self):
        source = mapping_source().replace('const disk_development=false;const DiskDevice=struct{};',
            '''const disk_development=true;
const DiskDevice=struct{fn readPackage(media:[]u8)bool{
 check(media.len==333312,"DISK_TRANSFER_BOUND");return false;
}};''')
        source = source.replace('s.count==299', 's.count==294').replace('0..174', '0..86')
        source = source.replace('0xb4f000', '0xa56000,0xa57000,0xaaa000').replace('0..79', '0..80')
        source = source.replace(' const pinned:', '''
 for(0..82)|i|{
  const address=0xa58000+i*4096;
  check(pte(s,address)&(7|nx)==5|nx,"MEDIA_RO_NX");
  check(byte(s,address,true)==null and byte(s,address,false).?.*==0,"ABSENT_MEDIA_ZERO");
  for(states[0..10])|*peer|check(pte(peer,address)==0,"MEDIA_PEER_DENIED");
 }
 const pinned:''')
        self.run_program(source, mapping=True, disk=True)
        choices = source.replace('choice_development=false', 'choice_development=true')
        choices = choices.replace('333312', '352256').replace('s.count==294', 's.count==298')
        choices = choices.replace('0xaaa000', '0xaae000').replace('for(0..82)', 'for(0..86)')
        self.run_program(choices, mapping=True, disk=True)

    def test_actual_copy_authority_identity_and_all_exit_cleanup(self):
        self.run_program(process_source(), mapping=False)

    def test_disk_profile_keeps_make_role_and_callback_denied(self):
        source = process_source().rsplit('pub fn main()void{', 1)[0]
        source = source.replace('const disk_development=false;', 'const disk_development=true;')
        source += r'''
pub fn main()void{
 for(0..3)|case|{
  makeSetup();switch(case){0=>raw_args[8]=3,1=>states[2].import_callback=true,2=>states[2].import_find=true,else=>unreachable,}
  const before=states[2];const effects=mutations;_=fileExecOperation(&makeFrame());
  check(response==-13 and mutations==effects and std.meta.eql(before,states[2]),"DISK_PROFILE_HAS_NO_MAKE_RECIPE_AUTHORITY");
 }
 std.debug.print("MAKE_COPY_PASS\n",.{});
}
'''
        self.run_program(source, mapping=False, disk=True)
        self.run_program(source.replace('choice_development=false', 'choice_development=true'),
                         mapping=False, disk=True)
