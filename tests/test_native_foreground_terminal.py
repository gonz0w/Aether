# SPDX-License-Identifier: BSD-2-Clause
"""Execute the native foreground SIGINT bodies. Host execution only."""
import ast
import hashlib
import os
from pathlib import Path
import resource
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_capture import run_capture


def body(source, name):
    start = source.index('fn ' + name + '(')
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end] + '\n'


CASES = r'''
fn bind()void{
 reset();active=10;states[10].generation=7;states[1].generation=3;
 states[1].app_binding=App.Binding.init(1,3,7,8,9).?;
 states[1].tty_signal_owner_generation=7;
 states[0].channel_cap=9;
 states[2].app_binding=App.Binding.init(2,1,7,8,9).?;
 states[2].parent_pid=3*states.len+2;states[2].ready=true;
 states[2].image_commit=.{.sequence=1,.image=0xc004,.pending=false,.terminal_tool=true};
}
fn invoke(post:u64)i64{
 const f:Frame=.{.rax=0x29003,.rdi=handle(2),.rsi=2,.rdx=post};
 _=ttySignalOperation(&f);return @bitCast(states[10].context().frame.rax);
}
test "actual graphical shell preflight permits startup without a posting right" {
 defer {graphical_roots=.{0,0};handoff=.terminal;valid_binding=true;}
 for ([_]usize{2,3}) |slot| {
  bind();states[slot]=states[2];states[slot].image_commit=.{};
  states[slot].ready=false;
  _=try states[slot].signal_actions.install(2,.ignore);
  var f:Frame=.{.rax=0x29003,.rdi=handle(slot),.rsi=2};
  graphical_roots[slot-2]=handle(slot);
  const before=states[slot];
  for (0..6) |i| {
   f.rdx=@intFromBool(i==1);
   valid_binding=i!=2;
   handoff=if(i==3).retired else .terminal;
   graphical_roots[slot-2]=handle(slot)+@as(u64,if(i==4)256 else 0);
   states[slot].parent_pid=if(i==5)0 else before.parent_pid;
   _=ttySignalOperation(&f);
   try std.testing.expectEqual(@as(i64,if(i==0)0 else -13),@as(i64,@bitCast(states[active].context().frame.rax)));
   states[slot].parent_pid=before.parent_pid;
   try std.testing.expect(std.meta.eql(before,states[slot]));
  }
 }
}
test "actual foreground uses the import profile for later slots and generations" {
 for ([_]usize{2, 7, 8, 9}) |slot| {
  for ([_]u64{1, 16, 48}) |generation| {
   bind();
   const child=&states[slot];
   child.*=states[2];
   child.generation=generation;
   child.app_binding=App.Binding.initImport(slot,generation,7,8,9).?;
   const f:Frame=.{.rax=0x29003,.rdi=handle(slot),.rsi=2,.rdx=1};
   child.app_binding.clock+=1;
   _=ttySignalOperation(&f);
   try std.testing.expectEqual(@as(i64,-13),@as(i64,@bitCast(states[active].context().frame.rax)));
   child.app_binding.clock-=1;
   _=ttySignalOperation(&f);
   try std.testing.expectEqual(@as(u64,3),states[active].context().frame.rax);
   try std.testing.expect(child.terminal and child.terminal_kind==4 and child.status==2);
  }
 }
}
test "actual foreground exec setup resets SIGINT only" {
 bind();const child=&states[2];_=try child.signal_actions.install(2,.ignore);
 installHandler(&states[1]);child.execution.signal_mask=6;
 _=try child.signal_actions.install(3,.ignore);
 resetExecPolicy(child,false);
 try std.testing.expect((try child.signal_actions.action(2))==.ignore);
 try std.testing.expectEqual(@as(u64,6),child.execution.signal_mask);
 resetExecPolicy(child,true);
 try std.testing.expect((try child.signal_actions.action(2))==.default);
 try std.testing.expect((try child.signal_actions.action(3))==.ignore);
 try std.testing.expectEqual(@as(u64,4),child.execution.signal_mask);
}
test "actual foreground default preflight is inert and post retires execution" {
 bind();const before=states;
 try std.testing.expectEqual(@as(i64,3),invoke(0));
 var after=states;after[10].execution.frame.rax=before[10].execution.frame.rax;
 try std.testing.expect(std.meta.eql(before,after));
 try std.testing.expectEqual(@as(i64,3),invoke(1));
 const s=states[2];try std.testing.expect(s.terminal and s.status==2 and s.terminal_kind==4);
 try std.testing.expect(s.memory_cap==0 and s.entropy_grant.selector==0 and s.input.reader_closed);
 try std.testing.expectEqual(@as(usize,1),closed);
 try std.testing.expectEqual(@as(usize,1),stopped);
 try std.testing.expectEqual(@as(usize,1),notified);
 try std.testing.expectEqual(@as(usize,1),published);
 try std.testing.expectEqual(@as(i64,-3),invoke(1));
 try std.testing.expect(!states[1].terminal);
}
test "actual foreground default mask queues once and retires after safe unmask" {
 bind();states[2].execution.signal_mask=2;
 try std.testing.expectEqual(@as(i64,1),invoke(0));
 try std.testing.expectEqual(@as(u32,0),states[2].signal_actions.pending);
 try std.testing.expectEqual(@as(i64,1),invoke(1));
 try std.testing.expectEqual(@as(i64,2),invoke(1));
 try std.testing.expect(!states[2].terminal and states[2].signal_actions.pending==2);
 active=2;const s=&states[2];s.execution.signal_mask=0;
 try std.testing.expect((try deliverPending(s,&s.execution.frame,false))==null);
 selectionBoundary();try std.testing.expect(s.terminal and s.terminal_kind==4 and s.status==2);
}
test "actual foreground ignored signals and handled signals retain their dispositions" {
 bind();_=try states[2].signal_actions.install(2,.ignore);
 try std.testing.expectEqual(@as(i64,0),invoke(1));try std.testing.expect(!states[2].terminal);
 installHandler(&states[2]);try std.testing.expectEqual(@as(i64,1),invoke(1));
 try std.testing.expectEqual(@as(i64,2),invoke(1));try std.testing.expect(!states[2].terminal);
}
test "actual foreground stale and unsupported relationships are rejected without effects" {
 for(0..15)|bad|{
  bind();switch(bad){
   0=>states[1].generation+=1,
   1=>states[1].terminal=true,
   2=>states[0].terminal=true,
   3=>states[0].channel_cap=11,
   4=>states[2].parent_pid+=1,
   5=>states[2].ready=false,
   6=>states[2].image_commit.sequence=0,
   7=>states[2].image_commit.pending=true,
   8=>states[2].image_commit.image=0xc001,
   9=>states[2].tty_signal_owner_generation=0,
   10=>states[2].app_binding=App.Binding.init(2,1,7,8,10).?,
   11=>threaded=true,
   12=>states[10].generation+=1,
   13=>states[2].app_binding=.{} ,
   14=>states[2].image_commit.terminal_tool=false,
   else=>unreachable,
  }
  const before=states;try std.testing.expectEqual(@as(i64,-13),invoke(1));
  var after=states;after[10].execution.frame.rax=before[10].execution.frame.rax;
  try std.testing.expect(std.meta.eql(before,after));
  try std.testing.expect(closed+stopped+notified+published==0);
 }
}
'''


class ForegroundTerminal(unittest.TestCase):
    def test_actual_foreground_operation_and_selection(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        tree = ast.parse((ROOT / 'tests/test_native_tty_signal.py').read_text())
        scaffold = next(ast.literal_eval(n.value) for n in tree.body
                        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'SCAFFOLD' for t in n.targets))
        scaffold = scaffold.replace('const K=@import("kernel");', '''const K=struct{
 pub const Frame=@import("arch/x86_64/context.zig").Frame;
 pub const E=@import("arch/x86_64/native_execution.zig");
 pub const App=@import("native_app.zig");
 pub const Sustained=@import("native_sustained.zig");
 pub const Pending=@import("arch/x86_64/native_pending.zig");
 pub const Signals=@import("arch/x86_64/native_signal.zig");
};''')
        scaffold = scaffold.replace('fn terminalForegroundChild(_:usize)bool{return false;}\n', '').replace('fn finishForegroundChild(_:usize)void{@panic("unexpected foreground termination");}\n', '')
        scaffold = scaffold[:scaffold.index('const visible_host=')] + r"""
const visible_host=true;
const Console=@import("native_desktop_console.zig");
var graphical_roots=[2]u64{0,0};
var graphical_probed=[2]bool{false,false};
var handoff:enum{terminal,retired}=.terminal;
var valid_binding=true;
fn hashProcessValid(_:usize,_:bool)bool{return valid_binding;}
""" + scaffold[scaffold.index('var threaded=false;'):]
        # The import profile has nine application slots and Owner slot 10.
        scaffold = scaffold.replace('states:[7]State','states:[11]State').replace('usize{return 6;}','usize{return 10;}')
        scaffold = scaffold.replace('admitted:bool=true,terminal:bool=false,generation:u64=1,', '''admitted:bool=true,terminal:bool=false,generation:u64=1,ready:bool=false,
 parent_pid:u64=0,channel_cap:u64=0,image_commit:struct{sequence:u64=0,image:u64=0,pending:bool=false,terminal_tool:bool=false}=.{},
 status:u64=0,terminal_kind:u64=0,revision:u64=0,memory_cap:u64=7,
 entropy_grant:struct{selector:u64=7}=.{},stream_closed:[3]bool=@splat(false),input:struct{reader_closed:bool=false}=.{},''')
        scaffold = scaffold.replace('var threaded=false;', '''const channel_profile=true;const io_profile=true;
var closed:usize=0;var stopped:usize=0;var notified:usize=0;var published:usize=0;
const serial=struct{fn write(_:[]const u8)void{}};
fn closeChannels(_:usize)void{closed+=1;}
fn stopContexts(s:*State)void{stopped+=1;s.app_binding=.{};s.tty_signal_owner_generation=null;s.signal_actions=.{};}
fn notifyParent(_: *State)void{notified+=1;}
fn publishSustained()void{published+=1;}
fn hashLastSlot()usize{return 9;}
fn appBindingValid(b:*const App.Binding,slot:usize,generation:u64,admitted:bool,terminal:bool,clock:u64)bool{return b.validImport(slot,generation,admitted,terminal,clock);}
fn rotate()void{active=10;}
var threaded=false;''')
        scaffold = scaffold.replace('states=@splat(.{});active=1;threaded=false;', 'states=@splat(.{});active=1;threaded=false;closed=0;stopped=0;notified=0;published=0;')
        source = scaffold + 'fn processSlot(slot:usize)bool{return slot>0 and slot<10;}\n'
        for name in ('handle', 'lookup', 'hashRootValid', 'hashParentSlot', 'terminalForegroundChild', 'finishForegroundChild', 'ttySignalOperation', 'deliverPending'):
            # deliverPending has an error-set opening before its body.
            chunk = body(native, name) if name != 'deliverPending' else native[native.index('fn deliverPending('):native.index('// Opt-in, BSP-only.', native.index('fn deliverPending('))]
            source += chunk.replace('@import("native_pending.zig")', 'K.Pending').replace('@import("native_signal.zig")', 'K.Signals')
        start = native.index('    if (@hasDecl(@import("build_options"), "native_development_terminal")',native.index('fn select('))
        end = native.index('    const s = &states[active];', start)
        source += 'fn selectionBoundary()void{\n' + native[start:end] + '}\n'
        start=native.index('    if (@hasDecl(@import("build_options"), "native_development_terminal")',native.index('    s.execution = next;',native.index('fn fileExecOperation') if 'fn fileExecOperation' in native else native.index('fn execFileOperation')))
        end=native.index('    launchStack(s, &args, &image);',start)
        source += 'fn resetExecPolicy(s:*State,terminal_tool:bool)void{\n'+native[start:end]+'}\n'

        before = {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('build.zig','kernel/arch/x86_64/native_c.zig','tests/test_native_foreground_terminal.py')}
        old_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
        try:
            resource.setrlimit(resource.RLIMIT_FSIZE, (min(old_limit[0] if old_limit[0] >= 0 else 16777216, 16777216), old_limit[1]))
            with tempfile.TemporaryDirectory(prefix='.foreground-', dir=ROOT/'kernel') as temp:
                folder=Path(temp)
                (folder/'options.zig').write_text('pub const native_development_terminal=true;pub const native_tty_signal_probe=true;pub const native_signal_termination=false;')
                descriptor,filename=tempfile.mkstemp(prefix='.foreground-body-',suffix='.zig',dir=ROOT/'kernel')
                os.close(descriptor)
                actual=Path(filename)
                actual.write_text(source + CASES)
                command=['zig','test','--test-filter','actual','--cache-dir',str(folder/'cache'),'--global-cache-dir',str(folder/'global'),'--dep','build_options','-Mroot='+str(actual),'-Mbuild_options='+str(folder/'options.zig')]
                try:
                    result=run_capture(command,cwd=ROOT,timeout=180)
                finally:
                    actual.unlink()
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn('All 7 tests passed',result.stderr)
                (folder/'options.zig').write_text('pub const native_development_terminal=false;pub const native_tty_signal_probe=true;pub const native_signal_termination=false;')
                descriptor,filename=tempfile.mkstemp(prefix='.foreground-disabled-',suffix='.zig',dir=ROOT/'kernel')
                os.close(descriptor)
                actual=Path(filename)
                disabled='test "actual disabled foreground target remains unauthorized" {bind();const before=states[2];try std.testing.expectEqual(@as(i64,-13),invoke(1));try std.testing.expect(std.meta.eql(before,states[2]));}'
                setup=CASES[:CASES.index('test "actual')]
                actual.write_text(source+setup+disabled)
                command[command.index(next(x for x in command if x.startswith('-Mroot='))) ]='-Mroot='+str(actual)
                try:
                    result=run_capture(command,cwd=ROOT,timeout=180)
                finally:
                    actual.unlink()
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn('All 1 tests passed',result.stderr)

        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE,old_limit)
            self.assertEqual(before,{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in before})

    def test_actual_visible_exchange_schedules_host_shells(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        source = r"""
const std=@import("std");
const Frame=struct{rax:u64=0,rdx:u64=0,r8:u64=0};
const State=struct{frame:Frame=.{},fn context(self:*@This())*@This(){return self;}};
const Console=struct{const operation=0x28018;const slave=0x2801b;};
const role_page=0x2801c;
var states:[4]State=@splat(.{});
var active:usize=0;
const idle=false;
var handoff:enum{peer,file,terminal,restartable,retired}=.peer;
var visible_epoch:u64=1;
var graphical_roots=[2]u64{0xb0000103,0xb0000104};
var rotations:usize=0;
var serviced:[2]usize=.{0,0};
fn supervisorSlot()usize{return 0;}
fn require(ok:bool)void{std.debug.assert(ok);}
fn restoreVisibleRoot()void{}
fn visibleOwner(_: *const Frame)bool{return active==0;}
fn rotate()void{
 // Observe the committed reply at the scheduling boundary.
 require(handoff==.terminal);
 require(states[0].frame.rax==3 and states[0].frame.rdx==17 and states[0].frame.r8==23);
 active=2+rotations%2;rotations+=1;
}
fn select()*const Frame{if(active>=2)serviced[active-2]+=1;return &states[active].frame;}
ACTUAL

test "actual PTY rendezvous services both shells without host timer ticks" {
 rotations=0;serviced=.{0,0};
 for(0..12)|_|{
  active=0;handoff=.peer;states[0].frame=.{.rax=Console.slave};
  _=exchangeVisible(3,17,23);
 }
 try std.testing.expectEqual(@as(usize,12),rotations);
 try std.testing.expectEqual([2]usize{6,6},serviced);
}
test "actual upload and retirement replies retain their current scheduling" {
 for([_]u64{4,0,1,0},0..)|code,index|{
  visible_epoch=if(index==3) 2 else 1;
  active=0;rotations=0;handoff=.peer;
  graphical_roots=if(code==1).{0,0} else .{0xb0000103,0xb0000104};
  states[0].frame=.{.rax=switch(code){4=>Console.operation,1=>role_page,else=>Console.slave}};
  const returned=exchangeVisible(code,17,23);
  try std.testing.expectEqual(@as(usize,0),rotations);
  try std.testing.expect(returned==&states[0].frame);
  try std.testing.expectEqual(code,returned.rax);
  try std.testing.expectEqual(@as(u64,17),returned.rdx);
  try std.testing.expectEqual(@as(u64,23),returned.r8);
  try std.testing.expect(if(code==4) handoff==.file else if(index==1) handoff==.restartable else handoff==.retired);
 }
}
""".replace('ACTUAL', body(native, 'exchangeVisible'))
        with tempfile.TemporaryDirectory(prefix='visible-exchange-') as temp:
            folder=Path(temp)
            actual=folder/'exchange.zig'
            actual.write_text(source)
            result=run_capture(['zig','test',str(actual),'--cache-dir',str(folder/'cache'),
                                '--global-cache-dir',str(folder/'global')],cwd=ROOT,timeout=90)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('All 2 tests passed',result.stderr)

    def test_closed_build_selection(self):
        tree=ast.parse((ROOT/'scripts/fs_session.py').read_text())
        value=next(n.value for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='FLAGS' for t in n.targets))
        flags=ast.literal_eval(value.func.value).split()+"native-fs-session-init native-fs-owner-data native-fs-owner-stack native-fs-application-profile native-zsh-terminfo native-tty-mode-probe native-tty-signal-probe native-signal-mask-delivery native-zsh-external native-signal-suspend native-zsh-file-exec native-zsh-operator native-zsh-home-redirection native-package-import native-package-hash native-package-query native-development".split()
        with tempfile.TemporaryDirectory(prefix='foreground-gate-') as temp:
            folder=Path(temp)
            image=folder/'dummy';image.write_bytes(b'0')
            base={'smp':'false','native-c-image':str(image),**dict.fromkeys(flags,'true'),'native-development-terminal':'true'}
            combined={**base,'native-development-make':'true','native-development-cc':'true'}
            cases=[({},True),(base,True),(combined,True),
                   ({**combined,'native-development-make':'false'},False),
                   ({**combined,'native-development-disk':'true'},False),
                   ({**combined,'native-development-restart':'true'},False),
                   ({**combined,'release-artifact':'true'},False),
                   ({**base,'native-development':'false'},False),({**base,'native-development-make':'true'},False),({**base,'native-development-restart':'true'},False),({**base,'release-artifact':'true'},False),({**base,'native-zsh-terminfo':'false'},False),({**base,'native-tty-signal-probe':'false'},False),({**base,'native-signal-suspend':'false'},False)]
            deadline=time.monotonic()+180
            for options,good in cases:
                command=['zig','build','--help','--cache-dir',str(folder/'cache'),'--global-cache-dir',str(folder/'global'),*['-D'+k+'='+v for k,v in options.items()]]
                result=run_capture(command,cwd=ROOT,timeout=max(1,deadline-time.monotonic()))
                self.assertEqual(result.returncode==0,good,result.stdout+result.stderr)
