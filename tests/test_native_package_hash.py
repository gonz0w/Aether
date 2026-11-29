# SPDX-License-Identifier: BSD-2-Clause
"""Focused actual kernel hash-profile producer and process checks; no guest."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import test_native_zsh_file_exec as file_exec
import test_native_zsh_external as external
import test_zsh_owner_capacity as capacity
import test_native_app as app

ROOT = Path(__file__).resolve().parents[1]


def admission_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    source = app.NativeApp('runTest').actual_source().removesuffix(app.CASES)
    source = source.replace('memory_cap:u64=0,', 'tty_signal_owner_generation:?u64=null,memory_cap:u64=0,')
    source += '\n' + file_exec.block(native, 'fn hashRootValid(')
    return source + r'''
fn hashSetup()void{
 reset();states[6].generation=11;
 @memcpy(states[6].backing[0][0..8],"AENAP002");
 // Exercise actual positive channel transfers, not hand-written history bits.
 check(transfer(0,11,false,1)==1 and transfer(6,11,true,1)==1,"REPLY_USED_DRAINED");
 check(transfer(6,10,false,1)==1 and transfer(0,10,true,1)==1,"REQUEST_USED_DRAINED");
 active=6;
}
fn hashFrame()Frame{var f=launchFrame();f.rsi=0xc002;return f;}
fn oldPlan()bool{return App.preflight(&channels,6,.{.slot=0,.admitted=true,.terminal=false,.request=states[0].channel_cap,.reply=states[0].channel_reply_cap},channels[0].cap(0),channels[1].cap(1),channels[11].cap(0),channels[10].cap(1))!=null;}
pub fn main()void{
 hashSetup();check(!oldPlan(),"OLD_PREFLIGHT_REJECTS_HISTORY");
 if(!@import("build_options").native_package_hash){deny(hashFrame(),-13);std.debug.print("HASH_ADMISSION_LEGACY_PASS\n",.{});return;}
 if(!@import("build_options").native_zsh_terminfo){deny(hashFrame(),-13);std.debug.print("HASH_ADMISSION_CUSTODY_DENIED\n",.{});return;}
 const namespace_before=[_]C.Channel{channels[10],channels[11]};
 _=appLaunchOperation(&hashFrame());
 check(response==@as(i64,@intCast(handle(1))) and states[1].admitted,"ADMIT_USED_NAMESPACE");
 check(hashRootValid(),"ACTUAL_ROOT_BINDING_VALID");
 check(states[1].app_binding.epoch==states[0].channel_cap and states[1].tty_signal_owner_generation==11,"ACTUAL_ENGINE_OWNER_BINDING");
 check(std.meta.eql(namespace_before,[_]C.Channel{channels[10],channels[11]}),"NAMESPACE_RETAINED_UNCHANGED");
 check(channels[0].owners[0]==1 and channels[1].owners[1]==1,"ONLY_PROCESS_ENDPOINTS_TRANSFERRED");
 for(0..21)|case|{
  hashSetup();var f=hashFrame();
  switch(case){
   0=>channels[0].read_started=true,
   1=>channels[1].write_started=true,
   2=>{_=channels[10].stream.push(1);},
   3=>{_=channels[11].stream.push(1);},
   4=>states[0].terminal=true,
   5=>{put(288,handle(0)-0x100);},
   6=>channels[11].owners[1]=5,
   7=>channels[10].generation+=1,
   8=>channels[11].stream.reader_closed=true,
   9=>channels[10].stream.sealed=true,
   10=>channels[0].owners[1]=5,
   11=>{_=channels[1].stream.push(1);},
   12=>{put(296,channels[10].cap(1));put(304,channels[11].cap(0));},
   13=>{f.r9=channels[0].cap(1);},
   14=>active=5,
   15=>channels[0].write_started=true,
   16=>channels[1].read_started=true,
   17=>channels[0].stream.sealed=true,
   18=>channels[1].generation+=1,
   19=>states[6].admitted=false,
   20=>states[6].terminal=true,
   else=>unreachable,
  }
  deny(f,-13);
 }
 for(0..4)|case|{
  hashSetup();var f=hashFrame();
  switch(case){0=>put(312,1),1=>states[6].backing[0][0]='X',2=>f.rsi=0xc003,3=>f.rdx=2,else=>unreachable,}
  deny(f,if(case<2)-22 else -13);
 }
 hashSetup();const before=channels;const destination=states[1];
 _=launchOperation(&.{.rax=0x23002,.rdi=0xa001,.rsi=0xc002,.rdx=1,.r10=0x1000,.r8=channels[0].cap(0),.r9=channels[1].cap(1)});
 check(response==-13 and std.meta.eql(before,channels) and std.meta.eql(destination,states[1]),"GENERIC_FILE_EXEC_DENIAL_PRESERVED");
 std.debug.print("HASH_ADMISSION_PASS\n",.{});
}
'''


def process_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    source = file_exec.checker_source(native).removesuffix(file_exec.CASES)
    source = source.replace('var third_bytes:[49153]u8', 'var third_bytes:[98305]u8')
    source = source.replace('var raw_file:[49152]u8', 'var raw_file:[98304]u8')
    source = source.replace('const expected_limit:usize=if(expect_package_bytecount)49152 else 4096;',
                            'const expected_limit:usize=98304;')
    source = source.replace('const file_address:usize=if(expect_package_bytecount)0x904000 else 0x3000;',
                            'const file_address:usize=0x910000;')
    source = source.replace('fn resetState(s:*State)void{', 'fn resetState(s:*State)void{s.app_binding=.{};s.image_commit=.{};s.tty_signal_owner_generation=null;')
    source += '\n'.join(file_exec.block(native, 'fn ' + name + '(') for name in
                       ('copyPreflight', 'copyOperation', 'freezeOperation'))
    return source + r'''
const session_lifecycle=true;
fn af09Bind(_:usize,_:usize)void{unreachable;}
fn rotate()void{}
fn setup()void{
 reset();args_mapped=272;file_mapped=98304;loaded_len=0;
 for(&channels,0..)|*c,i|{c.identity=i;check(c.createSession(6)>0,"CREATE");}
 const request=channels[10].cap(0);const reply=channels[11].cap(1);
 check(channels[10].transfer(6,request,0) and channels[11].transfer(6,reply,0),"ENGINE_CHANNELS");
 states[0].admitted=true;states[0].channel_cap=request;states[0].channel_reply_cap=reply;
 states[6].admitted=true;states[6].generation=11;
 app_raw=@splat(0);@memcpy(app_raw[0..8],"AENAP002");
 std.mem.writeInt(u64,app_raw[8..16],320,.little);app_raw[16]=4;app_raw[24]=4;
 std.mem.writeInt(u64,app_raw[288..296],100,.little);
 std.mem.writeInt(u64,app_raw[296..304],channels[11].cap(0),.little);
 std.mem.writeInt(u64,app_raw[304..312],channels[10].cap(1),.little);
 channels[11].read_started=true;channels[10].write_started=true;
 _=appLaunchOperation(&.{.rax=0x2300a,.rdi=0xa001,.rsi=0xc002,.rdx=1,.r10=0x6000,.r8=channels[0].cap(0),.r9=channels[1].cap(1)});
 check(response==1 and hashRootValid(),"REAL_ROOT_ADMISSION_BEFORE_DESCENDANTS");
 states[1].frozen=true;states[1].freeze_sequence=5;
 states[1].count=1;states[1].pages[0]=.{.address=0x200000,.flags=5};
 raw_args=@splat(0);raw_args[0]=1;
 raw_file=@splat(0);@memcpy(raw_file[0..8],"\x7fELF\x02\x01\x01\x00");
 put16(16,2);put16(18,62);put32(20,1);put64(24,0x200180);put64(32,64);put16(52,64);put16(54,56);put16(56,4);
 ph(0,1,5,0,0x200000,98304,98304);ph(1,6,4,64,0x200040,224,224);
 ph(2,7,4,320,0x200140,1,1);ph(3,0x6474e551,6,0,0,0,0);raw_file[98303]=0xbc;
 third_bytes=@splat(0xa5);
}
fn copyFrame(from:usize,to:usize)Frame{
 return .{.rax=0x23006,.rdi=0xa001,.rsi=from,.rdx=to,.r10=states[from].freeze_sequence,.r8=channels[(to-1)*2].cap(0),.r9=channels[(to-1)*2+1].cap(1)};
}
fn copyChild(from:usize,to:usize)void{
 states[from].frozen=true;
 states[from].backing[0][0]=@intCast(from*17);
 _=copyOperation(&copyFrame(from,to));
 check(response==to and states[to].admitted and !states[from].frozen,"REAL_PARENT_COPY");
 check(states[to].backing[0][0]==from*17,"ACTUAL_PARENT_BYTES");
 check(states[to].parent_pid==states[from].generation*7+from+1,"EXACT_PARENT_PID");
 check(states[to].app_binding.valid(to,states[to].generation,true,false,states[to].app_binding.clock),"FRESH_CHILD_BINDING");
 check(hashProcessValid(to,true),"AUTHENTICATED_DESCENDANT");
}
pub fn main()void{
 setup();copyChild(1,2);copyChild(2,3);copyChild(3,4);
 check(hashParentSlot(4)==3,"NESTED_PARENT");
 const tree_before=mutations;
 active=1;_=copyOperation(&copyFrame(1,2));check(response==-13 and mutations==tree_before,"APP_CANNOT_COPY");
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910000,.r10=5,.r8=0x1000,.r9=512});
 check(response==-13 and mutations==tree_before,"APP_CANNOT_EXEC");
 active=6;
 var wrong=copyFrame(1,5);_=copyOperation(&wrong);
 check(response==-95 and mutations==tree_before,"SLOT5_DENIED");
 for(0..7)|case|{
  setup();copyChild(1,2);
  switch(case){
   0=>states[1].generation+=1,
   1=>states[6].generation+=1,
   2=>states[2].parent_pid=100,
   3=>states[2].app_binding.epoch+=1,
   4=>channels[2].owners[0]=4,
   5=>states[0].terminal=true,
   6=>states[1].terminal=true,
   else=>unreachable,
  }
  check(!hashProcessValid(2,true),"STALE_FOREIGN_TREE_REJECTED");
  states[2].frozen=true;const before=mutations;_=copyOperation(&copyFrame(2,3));
  check(response==-95 and mutations==before and !states[3].admitted,"WRONG_PARENT_NO_COPY");
 }
 setup();copyChild(1,2);states[2].frozen=true;const before=mutations;
 var stale=copyFrame(2,3);stale.r10+=1;_=copyOperation(&stale);
 check(response==-9 and mutations==before and !states[3].admitted,"STALE_FREEZE_NO_COPY");
 setup();copyChild(1,2);active=2;states[2].frozen=false;_=freezeOperation(&.{.rax=0x23003});
 check(response==-11 and states[2].frozen,"DESCENDANT_SELF_FREEZE");
 active=6;
 const sequence=states[2].freeze_sequence;
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910000,.r10=sequence,.r8=0x1000,.r9=98304});
 check(response==0 and loaded_len==98304 and loaded_tail==0xbc,"FULL_96K_SNAPSHOT");
 check(states[2].image_commit.pending and std.mem.allEqual(u8,third_bytes[0..98304],0) and third_bytes[98304]==0xa5,"PENDING_AND_CLEARED");
 _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=sequence});
 check(response==0 and !states[2].frozen,"TOOL_PUBLICATION");
 active=2;_=freezeOperation(&.{.rax=0x23003});check(response==-95 and !states[2].frozen,"TOOL_FREEZE_DENIED");
 active=6;states[2].frozen=true;const committed=mutations;_=copyOperation(&copyFrame(2,3));
 check(response==-95 and mutations==committed,"TOOL_COPY_DENIED");
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910000,.r10=sequence,.r8=0x1000,.r9=512});
 check(response==-13 and mutations==committed,"TOOL_SECOND_EXEC_DENIED");
 setup();copyChild(1,2);states[2].frozen=true;const intact=mutations;
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910001,.r10=5,.r8=0x1000,.r9=512});
 check(response==-14 and mutations==intact,"WRONG_SNAPSHOT_ADDRESS");
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x910000,.r10=5,.r8=0x1000,.r9=98305});
 check(response==-22 and mutations==intact,"ONE_OVER_SNAPSHOT");
 std.debug.print("HASH_PROCESS_MODEL_PASS\n",.{});
}
'''


def nested_sigchld_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    source = process_source()
    source = source.replace(file_exec.block(source, 'pub fn main('), '')
    return source + file_exec.block(native, 'fn notifyParent(') + r'''
pub fn main()void{
 setup();copyChild(1,2);copyChild(2,3);copyChild(3,4);
 var before:[7]u32=undefined;
 for(&states,0..)|*state,slot|{
  state.signal_actions.records[16]=.{.entry=0x200010,.restorer=0x200020};
  before[slot]=@as(u32,1)<<@intCast(slot);
  state.signal_actions.pending=before[slot];
 }
 active=3;
 notifyParent(&states[3]);
 for(states,0..)|state,slot|{
  const expected=before[slot]|(if(slot==2)@as(u32,1)<<16 else 0);
  check(state.signal_actions.pending==expected,"NESTED_SIGCHLD_EXACT_PARENT_ONLY");
 }
 for(&states,0..)|*state,slot|state.signal_actions.pending=before[slot];
 states[2].generation+=1;
 notifyParent(&states[3]);
 for(states,0..)|state,slot|
  check(state.signal_actions.pending==before[slot],"NESTED_SIGCHLD_STALE_PARENT_DENIED");
 std.debug.print("HASH_NESTED_SIGCHLD_PASS\n",.{});
}
'''


def mapping_source():
    native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
    bodies = '\n'.join(file_exec.block(native, 'fn ' + name + '(') for name in
                        ('queryEnabled', 'mawkEnabled', 'addPage', 'byte', 'mapOwnerStack', 'ownerDataStartup', 'mapHashOwner'))
    return capacity.MAPPING + 'const FsHash=@import("hash").hash;const FsMawk=@import("hash").mawk;\n' + bodies + r'''
pub fn main()void{
 const s=&states[6];
 for(0..31)|i|addPage(s,0x400000+i*4096,5);
 mapOwnerStack(s);ownerDataStartup(&s.context().frame);
 const raw=@embedFile("payload.bin");
 mapHashOwner(s,raw);
 check(s.count==126 and s.count<=128,"TOTAL_OWNER_PAGES");
 check(s.context().frame.rdi==32 and s.context().frame.rsp==0x801ff8 and
       s.context().frame.r10==0x900000 and s.context().frame.r11==32768,"HASH_ABI32");
 const bases=[_]usize{0x900000,0x909000,0x910000,0xa00000};
 const counts=[_]usize{8,1,24,59};
 var index:usize=34;
 for(bases,counts,0..)|base,pages,region|{
  for(0..pages)|page|{
   const address=base+page*4096;
   const flags:u64=(if(region==3)@as(u64,5)else 7)|nx;
   check(pte(s,address)==backingFrame(s,index)|flags,"OWNER_EXACT_PTE");
   check(byte(s,address,region!=3)!=null,"OWNER_MAPPING_ACCESS");
   if(region==3)check(byte(s,address,true)==null,"REFERENCE_READONLY");
   for(0..4096)|offset|{
    const expected:u8=if(region==3 and page*4096+offset<raw.len)raw[page*4096+offset]else 0;
    check(s.backing[index][offset]==expected,"REFERENCE_COPY_OR_MUTABLE_ZERO");
   }
   for(states[0..6])|*peer|check(pte(peer,address)==0,"PEER_ISOLATION");
   index+=1;
  }
  check(pte(s,base-4096)==0 and pte(s,base+pages*4096)==0,"REGION_GUARDS");
 }
 check(s.memory_cap==0 and s.pt_count<=32,"NO_DYNAMIC_OWNER_GRANT");
 std.debug.print("HASH_MAPPING_PASS\n",.{});
}
'''


class HashProducer(unittest.TestCase):
    def test_actual_admission_after_used_namespace_and_legacy_denial(self):
        for hash_selected, retained in ((True, True), (False, True), (True, False)):
            with self.subTest(hash_selected=hash_selected, retained=retained), tempfile.TemporaryDirectory(prefix='aether-hash-admission-') as directory:
                root = Path(directory)
                shutil.copytree(ROOT / 'kernel', root / 'kernel')
                (root / 'admission.zig').write_text(admission_source())
                (root / 'kernel/facade.zig').write_text(
                    'pub const App=@import("native_app.zig");pub const C=@import("native_channel.zig");'
                    'pub const launch=@import("native_launch.zig");pub const elf=@import("native_elf.zig");'
                    'pub const memory=@import("native_memory.zig");pub const E=@import("arch/x86_64/native_execution.zig");'
                    'pub const Frame=@import("arch/x86_64/context.zig").Frame;pub const FsRoles=@import("arch/x86_64/native_fs_roles.zig");'
                    'pub const Sustained=@import("native_sustained.zig");pub const Clock=@import("native_clock.zig");pub const Af09=@import("native_af09_drain.zig");')
                options = {**external.OPTIONS, **file_exec.OPTIONS, 'native_zsh_file_exec': True,
                           'native_package_hash': hash_selected, 'native_clock': True,
                           'native_zsh_terminfo': retained,
                           'native_clock_ticks': False, 'native_memory': True,
                           'native_service_channel_wait': False, 'native_skip_zero': False,
                           'native_copy_signals': False, 'native_exec_copy': False,
                           'native_freeze_skip_park': False, 'native_freeze_ignore_token': False}
                (root / 'options.zig').write_text(''.join(
                    f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
                result = subprocess.run(
                    ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                     '--dep', 'kernel', '--dep', 'build_options', f'-Mroot={root}/admission.zig',
                     f'-Mkernel={root}/kernel/facade.zig', f'-Mbuild_options={root}/options.zig'],
                    capture_output=True, text=True, timeout=60, cwd=ROOT)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                marker = ('HASH_ADMISSION_PASS' if retained else 'HASH_ADMISSION_CUSTODY_DENIED') if hash_selected else 'HASH_ADMISSION_LEGACY_PASS'
                self.assertIn(marker, result.stderr)

    def test_actual_owner_mapping(self):
        import struct
        raw = bytearray(237831)
        raw[:8] = b'AEPH0001'
        struct.pack_into('<III', raw, 8, 1, 4, len(raw))
        offset = 128
        for i, length in enumerate((41089, 98304, 98304, 6)):
            struct.pack_into('<III', raw, 32 + 24 * i, i + 1, offset, length)
            offset += length
        raw[-6:] = b'abcdef'
        with tempfile.TemporaryDirectory(prefix='aether-hash-map-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'mapping.zig').write_text(mapping_source())
            (root / 'kernel/mapping-facade.zig').write_text(
                'pub const hash=@import("native_fs_package_hash.zig");'
                'pub const mawk=@import("native_fs_package_awk.zig");')
            (root / 'payload.bin').write_bytes(raw)
            (root / 'options.zig').write_text(
                'pub const stack=true;pub const native_zsh_external=true;pub const native_package_hash=true;')
            command = ['zig', 'run', '--cache-dir', str(root / 'cache'),
                       '--global-cache-dir', str(root / 'global'), '--dep', 'roles',
                       '--dep', 'hash', '--dep', 'build_options', f'-Mroot={root}/mapping.zig',
                       f'-Mroles={root}/kernel/arch/x86_64/native_fs_roles.zig',
                       f'-Mhash={root}/kernel/mapping-facade.zig',
                       f'-Mbuild_options={root}/options.zig']
            result = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('HASH_MAPPING_PASS', result.stderr)


    def test_contract_and_actual_process_path(self):
        contract = json.loads((ROOT / 'docs/native-fs-package-hash-v1.json').read_text())
        self.assertEqual(contract['owner']['maximum_fixed_pages'], 126)
        with tempfile.TemporaryDirectory(prefix='aether-hash-kernel-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'kernel/facade.zig').write_text(file_exec.FACADE)
            (root / 'process.zig').write_text(process_source())
            options = {**external.OPTIONS, **file_exec.OPTIONS, 'native_zsh_file_exec': True,
                       'native_package_hash': True, 'native_package_bytecount': False}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            result = subprocess.run(
                ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                 '--dep', 'kernel', '--dep', 'build_options', f'-Mroot={root}/process.zig',
                 f'-Mkernel={root}/kernel/facade.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('HASH_PROCESS_MODEL_PASS', result.stderr)


    def test_actual_nested_sigchld_exact_parent_and_stale_generation(self):
        with tempfile.TemporaryDirectory(prefix='aether-hash-sigchld-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'kernel/facade.zig').write_text(file_exec.FACADE)
            (root / 'notify.zig').write_text(nested_sigchld_source())
            options = {**external.OPTIONS, **file_exec.OPTIONS, 'native_zsh_file_exec': True,
                       'native_package_hash': True, 'native_package_bytecount': False}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            result = subprocess.run(
                ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                 '--dep', 'kernel', '--dep', 'build_options', f'-Mroot={root}/notify.zig',
                 f'-Mkernel={root}/kernel/facade.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('HASH_NESTED_SIGCHLD_PASS', result.stderr)


if __name__ == '__main__':
    unittest.main()
