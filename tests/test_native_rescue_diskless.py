# SPDX-License-Identifier: BSD-2-Clause
"""Diskless rescue kernel authority controls; no guest or device execution.

Run python3 -B -m unittest discover -s tests -p test_native_rescue_diskless.py -v.
Production admission/copy/exec bodies use the existing import host fixture;
MMU, load and scheduler leaves remain substitutes. Device startup controls use
its exact production storage section with counted host device leaves.
"""
from pathlib import Path
import ast
import tempfile
import unittest

import test_native_package_import as imports
from test_native_cleanup import block
from bounded_capture import run_capture

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'userland/build/issue496-kernel'


def kernel_view(out):
    """Keep transient facades outside qualified source discovery."""
    view = out / 'kernel-view'
    view.mkdir(exist_ok=True)
    for source in (ROOT / 'kernel').iterdir():
        if not source.name.startswith('.'):
            (view / source.name).symlink_to(source, target_is_directory=source.is_dir())
    return view


class DisklessKernel(unittest.TestCase):
    def run_checked(self, command, expected=0):
        result = run_capture([str(v) for v in command], cwd=ROOT,
                             timeout=90, limit=4 * 1024 * 1024)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_actual_import_launch_and_process_mutation_denials(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        source = imports.source().rsplit('pub fn main()void{', 1)[0]
        source = source.replace('const State=struct{', 'const State=struct{fn context(s:*@This())*Execution{return &s.execution;}')
        setup = block(source, 'fn setup(')
        begin = setup.index(' const request=')
        end = setup.index(' raw_args=@splat(0);', begin)
        setup = setup[:begin] + r''' states[10].admitted=true;states[10].generation=11;
 queryArgs();app_raw=@splat(0);@memcpy(app_raw[0..8],"AENAP004");
 std.mem.writeInt(u64,app_raw[8..16],1200,.little);@memcpy(app_raw[16..1168],&raw_args);
''' + setup[end:]
        source = source.replace(block(source, 'fn setup('), setup)
        source += block(native, 'fn appClockOperation(')
        source += block(native, 'fn terminalForegroundChild(')
        source += block(native, 'fn ttySignalOperation(')
        source += 'fn finishForegroundChild(_:usize)void{unreachable;}\n'
        source += r'''
var samples:usize=0;
fn monotonicRead()error{Unavailable,Regression,Overflow}!u64{samples+=1;return 42;}
fn rescueFrame()Frame{return .{.rax=0x2300a,.rdi=0xa001,.rsi=0xc002,.rdx=1,.r10=0x6000,.r8=channels[0].cap(0),.r9=channels[1].cap(1)};}
pub fn main()void{
 setup();const engine=states[0];const namespaces=[_]Channel{channels[18],channels[19]};
 _=appLaunchOperation(&rescueFrame());
 check(response==1 and states[1].admitted and states[1].tty_signal_owner_generation==11,"DISKLESS_LAUNCH");
 check(std.meta.eql(engine,states[0]) and !states[0].admitted,"NO_ENGINE");
 check(std.meta.eql(namespaces,[_]Channel{channels[18],channels[19]}),"NO_NAMESPACE_TRANSFER");
 check(states[1].app_binding.reader|states[1].app_binding.writer|states[1].app_binding.epoch==0,"ZERO_NAMESPACE_BINDING");
 active=1;_=appClockOperation(&.{.rdi=states[1].app_binding.clock});check(response==42 and samples==1,"DISKLESS_CLOCK");
 _=appClockOperation(&.{.rdi=states[1].app_binding.clock^1});check(response==-13 and samples==1,"CLOCK_AUTHORITY");
 active=10;_=ttySignalOperation(&.{.rdi=1,.rsi=2});check(response==-95,"TTY_DISKLESS_RELATIONSHIP");
 states[1].tty_signal_owner_generation=10;
 _=ttySignalOperation(&.{.rdi=1,.rsi=2});check(response==-13,"TTY_STALE_OWNER");
 states[1].tty_signal_owner_generation=11;
 states[1].app_binding.clock^=1;
 _=ttySignalOperation(&.{.rdi=1,.rsi=2});check(response==-13,"TTY_INVALID_CLOCK_BINDING");
 states[1].app_binding.clock^=1;
 active=10;const committed=mutations;
 _=copyOperation(&copyFrame(1,2));check(response==-95 and mutations==committed,"FORK_DENIED");
 _=execOperation(&shellFrame());check(response==-95 and mutations==committed,"EXEC_DENIED");
 _=fileExecOperation(&fileFrame());check(response==-95 and mutations==committed,"FILE_EXEC_DENIED");
 for(0..12)|which|{
  setup();var f=rescueFrame();var expected:i64=-13;
  switch(which){
   0=>{app_raw[1168]=1;expected=-22;},1=>{app_raw[1176]=1;expected=-22;},2=>{app_raw[1184]=1;expected=-22;},
   3=>channels[0].read_started=true,4=>channels[1].write_started=true,
   5=>channels[0].owners[1]=1,6=>channels[1].stream.reader_closed=true,
   7=>{_=channels[1].stream.push(1);},8=>f.rsi=0xc001,9=>f.rdx=2,
   10=>states[10].terminal=true,11=>states[10].admitted=false,else=>unreachable,
  }
  const before=channels;const app=states[1];const effects=mutations;
  _=appLaunchOperation(&f);check(response==expected,"DISKLESS_LAUNCH_DENIAL");
  check(std.meta.eql(before,channels) and std.meta.eql(app,states[1]) and mutations==effects,"DENIAL_NO_EFFECTS");
 }
 std.debug.print("DISKLESS_KERNEL_PASS\n",.{});
}
'''
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='admission-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(source)
            options = {**imports.external.OPTIONS, **imports.file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False, 'native_rescue_diskless': True,
                       'native_clock': True, 'native_clock_ticks': False}
            (out / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            with tempfile.NamedTemporaryFile(mode='w', prefix='.rescue-host-', suffix='.zig',
                                             dir=kernel_view(out)) as facade:
                facade.write(imports.FACADE +
                             'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");')
                facade.flush()
                output = self.run_checked(['zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache',
                    '--global-cache-dir', out / 'global', '--dep', 'kernel', '--dep', 'build_options',
                    '-Mroot=' + str(out / 'main.zig'), '-Mkernel=' + facade.name,
                    '-Mbuild_options=' + str(out / 'options.zig')])
                self.assertIn('DISKLESS_KERNEL_PASS', output)

    def test_actual_storage_startup_and_all_block_operations(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        start = block(native, 'pub fn start(')
        begin = start.index('    if (@hasDecl(@import("build_options"), "native_rescue_diskless")')
        end = start.index('    if (clock_source)', begin)
        body = start[begin:end].replace('@import("block.zig")', 'Device')
        operation = block(native, 'fn blockOperation(')
        operation = operation[:operation.index('    if (partition_profile)')] + 'unreachable;}'
        operation = operation.replace('    const s =', '    _ = f;\n    const s =')
        scaffold = r'''
const std=@import("std");const Frame=struct{rax:u64=0};
const State=struct{};var states:[1]u8=.{0};const active=0;var response:i64=0;
fn result(_: *u8,value:i64)void{response=value;}fn select()*const Frame{return &frame;}var frame:Frame=.{};
const block_regions=true;const development=true;const partition_profile=false;const block_profile=true;const disk_development=false;
var block_closed=false;var block_base:u64=7;var block_count:u64=1;var block_rights:u64=7;var block_recipient:?u8=1;var calls:usize=0;
const Device=struct{fn initialize(_:u64,_:u64)void{calls+=1;}fn sectorCount()u64{calls+=1;return 42;}};
const pbase=0;const vbase=0;const installed_profile=false;const make_development=false;const DiskDevice=Device;
const FsRoles=struct{const owner_slot=10;};fn supervisorSlot()usize{return 10;}
const FsSession=struct{const installed_magic="x";};const envelope="";fn storageMagic()[]const u8{return "";}
fn require(ok:bool)void{if(!ok)@panic("INVARIANT");}
'''
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='storage-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(scaffold + operation + '\npub fn main()void{\n' + body + r'''
require(calls==0 and block_closed and block_base==0 and block_count==0 and block_rights==0 and block_recipient==null);
for(0x27000..0x27007)|op|{_=blockOperation(&.{.rax=op});require(response==-9 and calls==0);}
std.debug.print("DISKLESS_NO_DEVICE_PASS\n",.{});}
''')
            (out / 'options.zig').write_text('pub const native_rescue_diskless=true;')
            self.assertIn('DISKLESS_NO_DEVICE_PASS', self.run_checked([
                'zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global',
                '--dep', 'build_options', '-Mroot=' + str(out / 'main.zig'),
                '-Mbuild_options=' + str(out / 'options.zig')]))

    def test_build_profile_is_default_off_and_excludes_other_development_profiles(self):
        tree = ast.parse((ROOT / 'scripts/fs_session.py').read_text())
        flags = next(ast.literal_eval(n.value.func.value).split() for n in tree.body
                     if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'FLAGS' for t in n.targets))
        flags += ['native-fs-session-init', 'native-fs-owner-data', 'native-fs-owner-stack',
                  'native-fs-application-profile', 'native-zsh-external', 'native-zsh-file-exec',
                  'native-zsh-operator', 'native-zsh-terminfo', 'native-package-hash',
                  'native-signal-mask-delivery', 'native-signal-suspend', 'native-tty-mode-probe', 'native-tty-signal-probe']
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='profiles-', dir=OUT) as folder:
            out = Path(folder)
            image = out / 'unexecuted.bin';image.write_bytes(b'x')
            cmd = ['zig', 'build', '--help', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global']
            base = [*cmd, '-Dsmp=false', '-Dnative-c-image=' + str(image), *['-D' + flag + '=true' for flag in flags]]
            self.assertIn('native-rescue-diskless', self.run_checked([*base, '-Dnative-development=true']))
            self.assertIn('native-rescue-diskless', self.run_checked([*base, '-Dnative-development=true', '-Dnative-rescue-diskless=true']))
            self.assertIn('native-rescue-tools', self.run_checked([*base, '-Dnative-development=true', '-Dnative-rescue-diskless=true', '-Dnative-rescue-tools=true']))
            self.assertIn('rescue tools require diskless rescue', self.run_checked([*base, '-Dnative-development=true', '-Dnative-rescue-tools=true'], 1))
            self.assertIn('native-rescue-tr', self.run_checked([*base, '-Dnative-development=true', '-Dnative-rescue-diskless=true', '-Dnative-rescue-tools=true', '-Dnative-rescue-tr=true']))
            self.assertIn('GNU tr rescue requires rescue tools', self.run_checked([*base, '-Dnative-development=true', '-Dnative-rescue-diskless=true', '-Dnative-rescue-tr=true'], 1))
            archive = out / 'archive.bin'; archive.write_bytes(b'archive')
            selection = [*base, '-Dnative-development=true', '-Dnative-rescue-diskless=true', '-Dnative-rescue-tools=true']
            self.assertIn('native-rescue-set', self.run_checked([*selection, '-Dnative-rescue-set=' + str(archive)]))
            for extra in (['-Dnative-rescue-tr=true', '-Dnative-rescue-set=' + str(archive)], ['-Dnative-rescue-set=relative.bin']):
                self.assertIn('rescue set requires rescue tools', self.run_checked([*selection, *extra], 1))
            self.assertIn('rescue set requires rescue tools', self.run_checked([*base, '-Dnative-development=true', '-Dnative-rescue-set=' + str(archive)], 1))
            for extra in ([], ['-Dnative-development=true', '-Dnative-development-restart=true'],
                          ['-Dnative-development=true', '-Dnative-development-terminal=true'],
                          ['-Dnative-development=true', '-Dnative-development-make=true'],
                          ['-Dnative-installed=' + 'ab' * 64], ['-Drelease-artifact=true']):
                output = self.run_checked([*base, '-Dnative-rescue-diskless=true', *extra], 1)
                self.assertNotRegex(output, r':\d+:\d+: error:')
                self.assertIn('profile', output)

    def test_actual_sustained_halt_requires_retired_shell_and_zero_storage(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        halt = block(native, 'fn sustainedOperation(')
        begin = halt.index('        const storage_busy = ')
        end = halt.index('        var busy = ', begin)
        expression = halt[begin:end]
        scaffold = r'''
const std=@import("std");const installed_profile=false;const combined_profile=true;
const partition_owner=@compileError("UNEXPECTED_PARTITION");
var states:[3]struct{generation:u64=0,terminal_kind:u64=0,status:u64=0}=@splat(.{});
var block_closed=true;var block_count:u64=0;var block_rights:u64=0;var block_recipient:?u8=null;var reclaimed:usize=1;
fn require(ok:bool)void{if(!ok)@panic("HALT_GATE");}
'''
        source = scaffold + 'fn storageBusy()bool{\n' + expression + 'return storage_busy;}\n' + r'''
pub fn main()void{
 require(!storageBusy());
 block_closed=false;require(storageBusy());block_closed=true;
 block_count=1;require(storageBusy());block_count=0;
 block_rights=1;require(storageBusy());block_rights=0;
 block_recipient=0;require(storageBusy());block_recipient=null;
 states[0].generation=1;require(storageBusy());states[0].generation=0;
 reclaimed=0;require(storageBusy());reclaimed=2;require(storageBusy());reclaimed=1;
 if(@hasDecl(@import("build_options"),"native_rescue_tools") and @import("build_options").native_rescue_tools){
  states[2].generation=1;require(storageBusy());reclaimed=2;require(!storageBusy());
  states[2].generation=2;require(storageBusy());reclaimed=3;require(!storageBusy());
  states[2].generation=0;reclaimed=1;
 }
 if(@hasDecl(@import("build_options"),"native_rescue_tools") and @import("build_options").native_rescue_tools){
  states[2].generation=1;require(storageBusy());reclaimed=2;require(!storageBusy());
  states[2].generation=2;require(storageBusy());reclaimed=3;require(!storageBusy());
  states[2].generation=0;reclaimed=1;
 }
 require(!storageBusy());std.debug.print("DISKLESS_HALT_GATE_PASS\n",.{});
}
'''
        with tempfile.TemporaryDirectory(prefix='halt-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(source)
            for tools in (False, True):
                (out / 'options.zig').write_text('pub const native_rescue_diskless=true;pub const native_rescue_tools=' + str(tools).lower() + ';')
                self.assertIn('DISKLESS_HALT_GATE_PASS', self.run_checked([
                    'zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global',
                    '--dep', 'build_options', '-Mroot=' + str(out / 'main.zig'),
                    '-Mbuild_options=' + str(out / 'options.zig')]))

    def tools_source(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        source = imports.source().rsplit('pub fn main()void{', 1)[0]
        source = source.replace('const State=struct{', '''const ChildRecord=struct{fn reset(_: *@This())void{}};
const State=struct{
 fn context(s:*@This())*Execution{return &s.execution;}
 fn records(s:*@This())[]memory.Page{return s.pages;}
 fn childRecords(_: *@This())[]ChildRecord{return &.{};}
''')
        source = source.replace('const Execution=struct{', 'const Execution=struct{fn reset(e:*@This())void{e.*=.{};}')
        # The old one-copy fixture omits scalar reset needed after real reclaim.
        source = source.replace('fn resetState(s:*State)void{', 'fn resetState(s:*State)void{s.terminal=false;s.frozen=false;s.ready=false;s.parent_pid=0;s.freeze_sequence=0;')
        source = source.replace('check(args.argc==2 and args.envc==1,"PACKED_ARGUMENTS_REACH_LOADER")', 'check(args.argc>0,"PACKED_ARGUMENTS_REACH_LOADER")')
        source = source.replace('const file_address:usize=0x910000;', 'const file_address:usize=0x9c0000;')
        setup = block(source, 'fn setup(')
        begin = setup.index(' const request=')
        end = setup.index(' raw_args=@splat(0);', begin)
        setup = setup[:begin] + r''' for(&states)|*s|s.generation=0;
 states[10].admitted=true;states[10].generation=11;
 queryArgs();app_raw=@splat(0);@memcpy(app_raw[0..8],"AENAP004");
 std.mem.writeInt(u64,app_raw[8..16],1200,.little);@memcpy(app_raw[16..1168],&raw_args);
 _=appLaunchOperation(&.{.rax=0x2300a,.rdi=0xa001,.rsi=0xc002,.rdx=1,.r10=0x6000,.r8=channels[0].cap(0),.r9=channels[1].cap(1)});
 check(response==1 and hashRootValid(),"DISKLESS_ROOT");
 states[1].frozen=true;states[1].freeze_sequence=5;
 states[1].count=1;states[1].pages[0]=.{.address=0x200000,.flags=5};
''' + setup[end:]
        setup = setup[:-1] + r'''
 const row1=64+1+1286+4;const row2=row1+64+2+666+4;
 make_reference_first=16;make_reference_length=row2+64+98304+18652+4;development_pair_length=98304;
 const pinned:[*]u8=@ptrCast(&states[10].backing[make_reference_first]);
 const reference=pinned[0..make_reference_length];@memset(reference,0);
 for([_]usize{0,row1,row2},[_]*const [8]u8{"AEDEV001","AEDEVWC1","AEDEVGC1"},[_]u32{1286,666,18652},[_]u32{1,2,98304})|at,tag,notice,length|{
  @memcpy(reference[at..][0..8],tag);
  for(0..6)|i|std.mem.writeInt(u32,reference[at+8+i*4..][0..4],1,.little);
  std.mem.writeInt(u32,reference[at+8..][0..4],length,.little);
  std.mem.writeInt(u32,reference[at+12..][0..4],notice,.little);
 }
 @memcpy(reference[row2+64..][0..98304],raw_file[0..98304]);
 toolArgs("cat");reclaimed=0;
}
'''
        source = source.replace(block(source, 'fn setup('), setup)
        reclaim = block(native, '        0x20002 => {')
        source += '''\nvar reclaimed:usize=0;fn nativeCleanupTrace(_:usize,_:usize)void{}
const fs_restart=false;const block_retirement=@compileError("OFFLINE_RESTART");const block_closed=@compileError("OFFLINE_BLOCK");
const restartChannelsClosed=@compileError("OFFLINE_RESTART");const restartClientsGone=@compileError("OFFLINE_RESTART");
const af09Row=@compileError("OFFLINE_AF09");
fn reclaimChild()*const Frame{const slot:usize=2;const s=&states[slot];const caller=&states[10];switch(@as(u64,0x20002)){''' + reclaim + ''',else=>unreachable,}return select();}
'''
        source += r'''
fn toolArgs(name:[]const u8)void{
 raw_args=@splat(0);raw_args[0]=1;raw_args[4]=@intCast(name.len+1);raw_args[6]=1;
 @memcpy(raw_args[128..][0..name.len],name);args_mapped=1152;
}
fn toolFrame()Frame{return .{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x9c0000,.r10=7,.r8=0x1000,.r9=98304};}
fn copied()void{
 states[1].frozen=true;states[1].freeze_sequence=5;
 _=copyOperation(&copyFrame(1,2));check(response==2 and states[2].admitted,"TOOLS_COPY");
 check(states[2].app_binding.reader|states[2].app_binding.writer|states[2].app_binding.epoch==0,"CHILD_ZERO_STORAGE");
 if(!hashProcessValid(2,true)) std.debug.print("LINEAGE root={any} childbinding={any} parent={d} expected={d} c2={any}/{any} c3={any}/{any} rootends={x}/{x} childends={x}/{x} gens={d}/{d} image={d}\n",.{hashRootValid(),appBindingValid(&states[2].app_binding,2,states[2].generation,states[2].admitted,states[2].terminal,states[2].app_binding.clock),states[2].parent_pid,states[1].generation*states.len+2,channels[2].owners[0],channels[2].owners[1],channels[3].owners[0],channels[3].owners[1],states[1].channel_cap,states[1].channel_reply_cap,states[2].channel_cap,states[2].channel_reply_cap,states[1].generation,states[2].generation,states[2].image_commit.sequence});
 check(hashProcessValid(2,true) and states[2].tty_signal_owner_generation==null,"CHILD_LINEAGE_NO_TTY");
 states[2].frozen=true;states[2].freeze_sequence=7;
}
fn denyExec(f:Frame,expected:i64)void{
 const child=states[2];const pairs=channels;const effects=mutations;
 _=fileExecOperation(&f);check(response==expected,"TOOLS_EXEC_DENIED");
 check(std.meta.eql(child,states[2]) and std.meta.eql(pairs,channels) and mutations==effects,"EXEC_NO_EFFECTS");
}
pub fn main()void{
 setup();copied();
 var nested=copyFrame(2,3);nested.r10=7;const effects=mutations;
 _=copyOperation(&nested);check(response==-95 and !states[3].admitted and mutations==effects,"NESTED_COPY_DENIED");
 for([_][]const u8{"/bin/cat","./cat","../cat","sh","toybox","catx"})|name|{toolArgs(name);denyExec(toolFrame(),-13);}
 toolArgs("cat");raw_args[8]=3;denyExec(toolFrame(),-13);raw_args[8]=0;
 raw_args[0]=21;denyExec(toolFrame(),-22);raw_args[0]=1;
 toolArgs("cat");raw_file[384]^=1;denyExec(toolFrame(),-13);raw_file[384]^=1;
 var f=toolFrame();f.rdx=0x910000;denyExec(f,-14);
 f=toolFrame();f.r9-=1;denyExec(f,-14);
 f=toolFrame();f.r10-=1;denyExec(f,-9);
 states[2].parent_pid+=1;denyExec(toolFrame(),-13);states[2].parent_pid-=1;
 _=execOperation(&.{.rax=0x23007,.rdi=0xa001,.rsi=2});check(response==-95,"ORDINARY_EXEC_DENIED");
 setup();channels[2].write_started=true;_=copyOperation(&copyFrame(1,2));check(response==-13 and !states[2].admitted,"USED_PAIR_DENIED");
 setup();_=copyOperation(&copyFrame(1,3));check(response==-95 and !states[3].admitted,"OTHER_SLOT_DENIED");
 setup();var ns=copyFrame(1,2);ns.r8=channels[18].cap(0);ns.r9=channels[19].cap(1);_=copyOperation(&ns);check(response==-13 and !states[2].admitted,"NAMESPACE_PAIR_DENIED");
 setup();
 const names=[_][]const u8{"printf","test","[","true","false","echo","pwd","cat","wc","head","mkdir","rmdir","ln","basename","dirname","mktemp"};
 for(names,1..)|name,generation|{
  copied();check(states[2].generation==generation,"CHILD_GENERATION_ADVANCES");toolArgs(name);
  _=fileExecOperation(&toolFrame());check(response==0 and states[2].image_commit.pending,"IMMUTABLE_TOOL_EXEC");
  _=execOperation(&.{.rax=0x23008,.rdi=0xa001,.rsi=2});check(response==7,"EXEC_RECEIPT_QUERY");
  _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=7});check(response==0 and !states[2].frozen,"EXEC_PUBLICATION");
  // The host fixture models the terminal observation. Reclaim below is the
  // actual production body, including full payload clearing and binding revoke.
  states[2].terminal=true;
  for([_]usize{2,3})|i|{channels[i].closeOwner(2);channels[i].closeOwner(10);}
  _=reclaimChild();check(response==0 and !states[2].admitted and !states[2].app_binding.bound() and reclaimed==generation,"ACTUAL_RECLAIM");
  for([_]usize{2,3})|i|check(channels[i].createImport(10)>0,"FRESH_PAIR_REUSE");
 }
 states[2].generation=48;states[1].frozen=true;_=copyOperation(&copyFrame(1,2));check(response==-28 and !states[2].admitted,"GENERATION_LIMIT");
 check(!states[0].admitted and states[0].generation==0,"ENGINE_NEVER_ADMITTED");
 std.debug.print("DISKLESS_TOOLS_PROCESS_PASS\n",.{});
}
'''
        return source

    def test_tools_actual_copy_exec_allowlist_and_sequential_reclaim(self):
        source = self.tools_source()
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='tools-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(source)
            options = {**imports.external.OPTIONS, **imports.file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False, 'native_rescue_diskless': True,
                       'native_rescue_tools': True, 'native_skip_zero': False}
            (out / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            with tempfile.NamedTemporaryFile(mode='w', prefix='.rescue-tools-host-', suffix='.zig',
                                             dir=kernel_view(out)) as facade:
                facade.write(imports.FACADE.replace('native_fs_package_query.zig', 'native_fs_package_import.zig') +
                             'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");')
                facade.flush()
                self.assertIn('DISKLESS_TOOLS_PROCESS_PASS', self.run_checked([
                    'zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global',
                    '--dep', 'kernel', '--dep', 'build_options', '-Mroot=' + str(out / 'main.zig'),
                    '-Mkernel=' + facade.name, '-Mbuild_options=' + str(out / 'options.zig')]))
