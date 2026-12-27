# SPDX-License-Identifier: BSD-2-Clause
"""Execute actual channel syscall/copy bodies; no host timing claim."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from test_native_cleanup import block, af09_prelude, af09_command

SCAFFOLD = r'''
const std = @import("std");
const C = @import("channel");
const Page = struct { address: usize = 0, flags: u64 = 0 };
const Frame = struct {rax:u64=0,rdi:u64=0,rsi:u64=0,rdx:u64=0,r10:u64=0,r8:u64=0,r9:u64=0};
const Context=struct {frame:Frame=.{}};
const State = struct {
 pages:[3]Page=@splat(.{}),count:usize=3,backing:[][4096]u8=undefined,
 channel_page_hint:usize=0,admitted:bool=true,terminal:bool=false,execution:Context=.{},child:Context=.{},
 channel_wait:C.Wait=.{},on_child:bool=false,
 fn context(s:*State)*Context {return if(s.on_child) &s.child else &s.execution;}
};
var states:[2]State=@splat(.{});
var backing:[2][3][4096]u8=@splat(@splat(@splat(0xa5)));
var probes:usize=0;
var channels:[1]C.Channel=@splat(.{});
var active:usize=0;
var response:i64=99;
var lookups:usize=0;
var published:usize=0;
var returned:Frame=.{};
var import_channel_phase:u32=0;var import_profile=true;var rotations:usize=0;var scheduled=false;var committed=false;
fn importEnabled() bool {return import_profile;}
fn supervisorSlot() usize {return 1;}
fn channelCount() usize {return channels.len;}
fn channelInterrupted(_: *State) bool {return false;}
fn traceStorageChannelWait(_:usize,_:[]const u8,_:i64) void {}
fn rotate() void {check(committed and response>0 and published>0,"CHANNEL_HANDOFF_COMMITTED");rotations+=1;if(scheduled)active=1-active;}
const visible_peer=false;
const visible_epoch:u64=1;
const visible_host=false;
var peer_fragments:u64=0;
fn resumeFrame(_:bool)*const Frame{unreachable;}
fn select() *const Frame {return &returned;}
fn result(s: *State, value:i64) void {commitResult(s,value);response=value;committed=true;}
fn require(ok:bool) void {if(!ok) @panic("CHANNEL_STREAM");}
fn publishSustained() void {published+=1;}
fn check(ok:bool, comptime message:[]const u8) void {if(!ok) @panic(message);}
fn reset() void {
 states=@splat(.{});backing=@splat(@splat(@splat(0xa5)));
 states[0].backing=&backing[0];states[1].backing=&backing[1];
 active=0;import_channel_phase=0;import_profile=true;rotations=0;scheduled=false;committed=false;
 channels=@splat(.{});lookups=0;probes=0;published=0;response=99;
 // Virtual neighbors use noncontiguous/reversed backing records.
 states[0].pages=.{.{.address=0x2000,.flags=7},.{.address=0x9000,.flags=7},.{.address=0x1000,.flags=7}};
 states[1].pages=states[0].pages;
 _=channels[0].create(0);
}
fn invoke(reading:bool,address:usize,length:usize) void {
 const f=Frame{.rax=if(reading) 0x24001 else 0x24002,.rdi=channels[0].cap(if(reading) 0 else 1),.rsi=address,.rdx=length};
 committed=false;_=transfer(&f);
}
fn fill(count:usize) void {for(0..count) |i| require(channels[0].stream.push(@intCast(i))==0);}
fn put(address:usize,value:u8) void {
 const index:usize=if(address<0x2000) 2 else 0;
 states[0].backing[index][address%4096]=value;
}
fn get(address:usize) u8 {const index:usize=if(address<0x2000) 2 else 0;return states[0].backing[index][address%4096];}
'''
# The duplex composition uses the same extracted copy body as the existing cases.
# It exercises held channels without claiming socket, FD, deadline or guest support.
DUPLEX_CASES = r'''
fn duplexSetup() void {
 reset();
 for(&states,0..) |*s,i| {s.backing=&backing[i];s.pages=states[0].pages;}
 channels=@splat(.{});
 for(&channels,0..) |*c,i| {
  c.identity=i;check(c.create(1)>=0,"DUPLEX_CREATE");
  const client:usize=if(i<2) 0 else 2;
  check(c.transfer(1,c.cap(if(i%2==0) 1 else 0),client),"DUPLEX_TRANSFER");
 }
}
fn duplexCall(caller:usize,cap:u64,op:u64,length:usize) void {
 active=caller;committed=false;
 const f=Frame{.rax=op,.rdi=cap,.rsi=if(op==0x24003) 0 else 0x1000,.rdx=length};
 _=transfer(&f);
}
fn duplexExchange(index:usize,writer:usize,reader:usize,seed:u8) void {
 const wc=channels[index].cap(1);const rc=channels[index].cap(0);
 var written:usize=0;var received:usize=0;var pressured=false;var short=false;
 while(received<79) {
  while(written<79) {
   const n=@min(16,79-written);
   for(0..n) |i| backing[writer][2][i]=seed+@as(u8,@intCast(written+i));
   duplexCall(writer,wc,0x24002,n);
   if(response == -11) {pressured=true;break;}
   check(response>0 and response<=n,"DUPLEX_WRITE_PROGRESS");
   written+=@intCast(response);
  }
  duplexCall(reader,rc,0x24001,7);
  check(response>0 and response<=7,"DUPLEX_READ_PROGRESS");
  short=short or response<7;
  const n:usize=@intCast(response);
  for(0..n) |i| check(backing[reader][2][i]==seed+@as(u8,@intCast(received+i)),"DUPLEX_BYTES");
  received+=n;
 }
 check(written==79 and pressured and short and channels[index].stream.count==0,"DUPLEX_COMPLETE");
}
test "duplex channel copies preserve framing pressure and session isolation" {
 duplexSetup();
 const before=channels;
 for([_]usize{0,2}) |caller| {
  const foreign:usize=if(caller==0) 2 else 0;
  for(foreign..foreign+2) |index| {
   for(0..2) |end| {
    duplexCall(caller,channels[index].cap(end),if(end==0) 0x24001 else 0x24002,16);
    check(response == -13 and std.meta.eql(before,channels),"DUPLEX_FOREIGN_DENIED");
   }
  }
 }
 duplexExchange(0,0,1,0);
 duplexExchange(1,1,0,100);
 // The second independently held pair remains usable after both denials.
 duplexExchange(2,2,1,10);
 duplexExchange(3,1,2,110);
}
test "duplex waits close drain and replacement retain endpoint lifetimes" {
 duplexSetup();
 const reader=channels[0].cap(0);const writer=channels[0].cap(1);
 var wait:C.Wait=.{};
 check(wait.begin(&channels[0],1,reader,false)==null,"DUPLEX_WAIT_REGISTER");
 duplexCall(0,writer,0x24002,7);check(response==7,"DUPLEX_WAIT_WRITE");
 check(wait.poll(&channels[0],1,false)==0,"DUPLEX_WAIT_AFTER_WRITE");
 check(wait.poll(&channels[0],1,false)==null,"DUPLEX_WAIT_ONCE");
 check(wait.begin(&channels[0],1,reader,false)==0 and wait.endpoint==0,"DUPLEX_WAIT_READY_FIRST");
 duplexCall(0,writer,0x24003,0);check(response==0,"DUPLEX_WRITER_CLOSE");
 duplexCall(1,reader,0x24001,16);check(response==7,"DUPLEX_SEALED_DRAIN");
 duplexCall(1,reader,0x24001,16);check(response==0,"DUPLEX_EOF");
 duplexCall(0,channels[1].cap(0),0x24003,0);check(response==0,"DUPLEX_READER_CLOSE");
 duplexCall(1,channels[1].cap(1),0x24002,16);check(response == -32,"DUPLEX_BROKEN_PIPE");
 for(&channels) |*c| {
  for(0..3) |owner| c.closeOwner(owner);
  check(c.owners[0]==null and c.owners[1]==null,"DUPLEX_NO_HOLDERS");
  check(std.meta.eql(c.stream,(C.Channel{}).stream),"DUPLEX_ZEROED");
 }
 check(channels[0].create(1)>=0,"DUPLEX_RECREATE");
 check(channels[0].transfer(1,channels[0].cap(1),0),"DUPLEX_RETRANSFER");
 duplexCall(1,reader,0x24001,16);check(response == -13,"DUPLEX_STALE_READER");
 duplexCall(0,writer,0x24002,16);check(response == -13,"DUPLEX_STALE_WRITER");
 duplexExchange(0,0,1,20);
 channels[0].closeOwner(0);channels[0].closeOwner(1);
 check(std.meta.eql(channels[0].stream,(C.Channel{}).stream),"DUPLEX_SECOND_CLEANUP");
}
'''
CASES = r'''
test "all chunk/page boundaries and noncontiguous backing use one lookup per page" {
 for([_]bool{false,true}) |reading| for(0..16) |edge| for(1..17) |length| {
  reset();const address=0x2000-edge;
  if(reading) fill(length) else for(0..length) |i| put(address+i,@intCast(i));
  invoke(reading,address,length);
  check(response==length,"CHANNEL_COUNT");
  check(lookups==(if(edge==0 or length<=edge) @as(usize,1) else 2),"CHANNEL_LOOKUP_BOUND");
  for(0..length) |i| {
   const value=if(reading) get(address+i) else channels[0].stream.pop();
   check(value==i,"CHANNEL_BYTES");
  }
  check(get(address-1)==0xa5 and get(address+length)==0xa5,"CHANNEL_GUARDS");
 };
}
test "entire requested chunk validates before any short empty closed or full result" {
 for([_]bool{false,true}) |reading| for(0..4) |mode| for([_]u64{0,1,3,4}) |flags| {
  reset();states[0].pages[0].flags=flags;
  if(mode==0) fill(3);
  if(mode==1) channels[0].stream.sealed=true;
  if(mode==2) channels[0].stream.reader_closed=true;
  if(mode==3) fill(32);
  const stream=channels[0].stream;const before=states[0].backing[0..3].*;
  invoke(reading,0x1ff8,16);
  check(response==-14,"CHANNEL_PREFLIGHT");
  check(std.meta.eql(stream,channels[0].stream),"CHANNEL_QUEUE_UNCHANGED");
  check(std.meta.eql(before,states[0].backing[0..3].*),"CHANNEL_BUFFER_UNCHANGED");
  check(published==0,"CHANNEL_NO_PUBLICATION");
 };
 reset();states[0].pages[0].address=0;fill(3);invoke(true,0x1ff8,16);
 check(response==-14 and channels[0].stream.count==3,"CHANNEL_HOLE");
 reset();states[0].pages[0].flags=5;fill(3);invoke(true,0x1ff8,16);
 check(response==-14 and channels[0].stream.count==3,"CHANNEL_READONLY_SECOND");
 reset();states[0].pages[0].flags=5;invoke(false,0x1ff8,16);
 check(response==16,"CHANNEL_READABLE_SOURCE");
}
test "authority reserved direction zero and overflow retain precedence" {
 reset();var f=Frame{.rax=0x24001,.rdi=channels[0].cap(0)+99,.rsi=0,.rdx=16};
 _=transfer(&f);check(response==-13 and lookups==0,"CHANNEL_AUTHORITY");
 f.rdi=channels[0].cap(1);_=transfer(&f);check(response==-9 and lookups==0,"CHANNEL_DIRECTION");
 f.rdi=channels[0].cap(0);f.rdx=257;_=transfer(&f);check(response==-22 and lookups==0,"CHANNEL_LENGTH");
 f.rdx=16;f.r10=1;_=transfer(&f);check(response==-22 and lookups==0,"CHANNEL_RESERVED");
 reset();invoke(true,std.math.maxInt(usize),1);check(response==-14 and lookups==0,"CHANNEL_OVERFLOW");
 reset();invoke(true,std.math.maxInt(usize),0);check(response==0 and lookups==0,"CHANNEL_ZERO");
 reset();invoke(true,0,1);check(response==-14,"CHANNEL_NULL");
 reset();channels[0].closeOwner(0);invoke(true,0x1000,16);check(response==-13 and lookups==0,"CHANNEL_STALE");
}
test "revalidated channel hint bounds repeated authoritative ledger probes" {
 reset();
 for(0..256) |_| {_=channelBuffer(&states[0],0x1080,16,true).?;}
 check(probes<=260,"CHANNEL_HINT_SCAN_BOUND");
 check(states[0].channel_page_hint==2,"CHANNEL_HINT_INDEX");
}
test "channel hint rechecks count flags address and current backing on every hit" {
 for([_]u64{0,1,3,4,5}) |flags| {
  reset();_=channelBuffer(&states[0],0x1080,16,true).?;
  states[0].pages[2].flags=flags;
  check(channelBuffer(&states[0],0x1080,16,true)==null,"CHANNEL_HINT_FLAGS");
 }
 reset();_=channelBuffer(&states[0],0x1080,16,true).?;
 states[0].pages[2].address=0;
 check(channelBuffer(&states[0],0x1080,16,true)==null,"CHANNEL_HINT_ADDRESS");
 reset();_=channelBuffer(&states[0],0x1080,16,true).?;
 states[0].count=2;
 check(channelBuffer(&states[0],0x1080,16,true)==null,"CHANNEL_HINT_COUNT");
 reset();_=channelBuffer(&states[0],0x1080,16,true).?;
 states[0].backing=&backing[1];
 const current=channelBuffer(&states[0],0x1080,16,true).?;
 check(@intFromPtr(current.first.ptr)==@intFromPtr(&backing[1][2][128]),"CHANNEL_CURRENT_BACKING");
 states[0].backing=backing[1][0..2];
 check(channelBuffer(&states[0],0x1080,16,true)==null,"CHANNEL_HINT_BACKING_BOUND");
 reset();_=channelBuffer(&states[0],0x1080,16,true).?;
 const old=states[0].pages[2];states[0].pages[2]=states[0].pages[0];states[0].pages[0]=old;
 const remapped=channelBuffer(&states[0],0x1080,16,true).?;
 check(@intFromPtr(remapped.first.ptr)==@intFromPtr(&backing[0][0][128]),"CHANNEL_HINT_REMAP");
 reset();states[0].channel_page_hint=std.math.maxInt(usize);
 const missed=channelBuffer(&states[0],0x1080,16,true).?;
 check(@intFromPtr(missed.first.ptr)==@intFromPtr(&backing[0][2][128]),"CHANNEL_HINT_MISS_SCAN");
}
test "channel hint belongs to one State and crossing preflight remains complete when warm" {
 reset();_=channelBuffer(&states[0],0x2080,16,true).?;
 var peer=State{.pages=states[0].pages,.backing=&backing[1]};
 _=channelBuffer(&peer,0x1080,16,true).?;
 check(states[0].channel_page_hint==0 and peer.channel_page_hint==2,"CHANNEL_HINT_STATE_OWNER");
 reset();_=channelBuffer(&states[0],0x1080,16,true).?;
 states[0].pages[0].flags=5;fill(3);
 const stream=channels[0].stream;const before=states[0].backing[0..3].*;
 invoke(true,0x1ff8,16);
 check(response==-14,"CHANNEL_WARM_SECOND_PAGE");
 check(std.meta.eql(stream,channels[0].stream),"CHANNEL_WARM_QUEUE_UNCHANGED");
 check(std.meta.eql(before,states[0].backing[0..3].*),"CHANNEL_WARM_BUFFER_UNCHANGED");
}
test "queue short results and closure are unchanged" {
 reset();fill(3);invoke(true,0x1ff8,16);check(response==3 and channels[0].stream.count==0,"CHANNEL_SHORT_READ");
 check(get(0x1ffb)==0xa5,"CHANNEL_SHORT_GUARD");
 reset();fill(30);invoke(false,0x1ff8,16);check(response==2 and channels[0].stream.count==32,"CHANNEL_SHORT_WRITE");
 reset();invoke(true,0x1000,16);check(response==-11,"CHANNEL_EMPTY");
 channels[0].stream.sealed=true;invoke(true,0x1000,16);check(response==0,"CHANNEL_EOF");
 reset();fill(32);invoke(false,0x1000,16);check(response==-11,"CHANNEL_FULL");
 reset();channels[0].stream.reader_closed=true;invoke(false,0x1000,16);check(response==-32,"CHANNEL_EPIPE");
 reset();invoke(false,0x1000,256);check(response==16,"CHANNEL_CAPPED_CHUNK");
}

fn split() void {
 reset();import_channel_phase=4;check(channels[0].transfer(0,channels[0].cap(0),1),"CHANNEL_SPLIT");
}
test "import handoff follows committed full-write and empty-read including short progress" {
 for([_]usize{16,30}) |before| {
  split();fill(before);invoke(false,0x1000,16);
  check(response==32-before and rotations==1,"CHANNEL_HANDOFF_BOUNDARY");
  check(states[0].context().frame.rax==32-before and channels[0].stream.count==32,"CHANNEL_HANDOFF_RESULT");
 }
 for([_]usize{3,16}) |before| {
  split();fill(before);active=1;invoke(true,0x1000,16);
  check(response==before and rotations==1,"CHANNEL_HANDOFF_BOUNDARY");
  check(states[1].context().frame.rax==before and channels[0].stream.count==0,"CHANNEL_HANDOFF_RESULT");
 }
 split();states[0].on_child=true;states[0].execution.frame.rax=77;fill(16);invoke(false,0x1000,16);
 check(rotations==1 and states[0].child.frame.rax==16 and states[0].execution.frame.rax==77,"CHANNEL_HANDOFF_ACTIVE_CONTEXT");
 split();fill(15);invoke(false,0x1000,16);check(response==16 and rotations==0,"CHANNEL_HANDOFF_ONE_FREE");
 split();fill(17);active=1;invoke(true,0x1000,16);check(response==16 and rotations==0,"CHANNEL_HANDOFF_ONE_QUEUED");
}
test "handoff profile liveness zero errors closure and self-pairs remain isolated" {
 for([_]u32{0,1,2,3,5,6,7,8,9}) |phase| {
  split();import_channel_phase=phase;fill(16);invoke(false,0x1000,16);
  check(response==16 and rotations==0,"CHANNEL_HANDOFF_PHASE");
 }
 split();import_profile=false;fill(16);invoke(false,0x1000,16);
 check(response==16 and rotations==0,"CHANNEL_HANDOFF_PROFILE");
 for(0..4) |dead| {
  split();fill(16);if(dead==0)states[1].admitted=false else if(dead==1)states[1].terminal=true else if(dead==2)states[0].admitted=false else states[0].terminal=true;
  invoke(false,0x1000,16);check(response==16 and rotations==0,"CHANNEL_HANDOFF_LIVE");
 }
 reset();import_channel_phase=4;fill(16);invoke(false,0x1000,16);
 check(response==16 and rotations==0,"CHANNEL_HANDOFF_SELF");
 split();fill(3);_=channels[0].close(0,channels[0].cap(1));active=1;invoke(true,0x1000,16);
 check(response==3 and rotations==0,"CHANNEL_HANDOFF_SEALED_DRAIN");
 invoke(true,0x1000,16);check(response==0 and rotations==0,"CHANNEL_HANDOFF_EOF");
 split();_=channels[0].close(1,channels[0].cap(0));invoke(false,0x1000,16);
 check(response==-32 and rotations==0,"CHANNEL_HANDOFF_EPIPE");
 split();fill(32);invoke(false,0x1000,16);check(response==-11 and rotations==0,"CHANNEL_HANDOFF_FULL");
 split();active=1;invoke(true,0x1000,16);check(response==-11 and rotations==0,"CHANNEL_HANDOFF_EMPTY");
 split();fill(32);invoke(false,0x1000,0);check(response==0 and rotations==0,"CHANNEL_HANDOFF_ZERO");
 split();fill(16);invoke(false,0,16);check(response==-14 and rotations==0 and channels[0].stream.count==16,"CHANNEL_HANDOFF_FAULT");
}
const Counts=struct {calls:usize=0,positive:usize=0,eagain:usize=0,waits:usize=0};
fn exchange(phase:u32) Counts {
 split();import_channel_phase=phase;scheduled=true;
 var counts:Counts=.{};var written:usize=0;var read:usize=0;
 const bytes=128*1024;
 while(read<bytes) {
  if(active==0 and written==bytes) {active=1;continue;}
  const caller=active;
  if(caller==0)for(0..16)|i|put(0x1000+i,@truncate(written+i));
  invoke(caller==1,0x1000,16);counts.calls+=1;
  if(response==-11) {counts.eagain+=1;counts.waits+=1;active=1-active;continue;}
  check(response==16 and states[caller].context().frame.rax==16,"CHANNEL_CONTROL_RESULT");counts.positive+=1;
  if(caller==0)written+=16 else {
   for(0..16)|i|check(backing[1][2][i]==@as(u8,@truncate(read+i)),"CHANNEL_CONTROL_BYTES");
   read+=16;
  }
 }
 check(written==bytes and channels[0].stream.count==0,"CHANNEL_CONTROL_COMPLETE");
 return counts;
}
test "controlled128KiB FIFO removes failed probes without changing completed bytes" {
 const previous=exchange(3);const handoff=exchange(4);
 check(previous.positive==16384 and handoff.positive==16384,"CHANNEL_CONTROL_PROGRESS");
 check(previous.eagain==8190 and previous.waits==8190,"CHANNEL_CONTROL_BASELINE");
 check(handoff.eagain==0 and handoff.waits==0 and handoff.calls==16384,"CHANNEL_CONTROL_REDUCTION");
 std.debug.print("CHANNEL_HANDOFF_CONTROL bytes=131072 positive={d} baseline_probes={d} baseline_eagain={d} baseline_waits={d} handoff_probes={d} handoff_eagain={d} handoff_waits={d}\n",.{handoff.positive,previous.calls,previous.eagain,previous.waits,handoff.calls,handoff.eagain,handoff.waits});
}
'''


VISIBLE_CASES = r"""
test "visible fragments retain translations only without a page split" {
 for ([_]usize{0, 2}) |slot| {
  reset();
  fill(16);
  states[0].pages[slot].cow=true;
  states[0].channel_page_hint=slot;
  retained=true;
  invoke(true,0x1ff8,16);
  check(response==16 and !retained and !states[0].pages[slot].cow,"VISIBLE_SPLIT");
  invoke(true,0x1ff8,16);
  check(response == -11 and retained,"VISIBLE_EMPTY");
  states[0].pages[slot].cow=true;
  invoke(true,0x1ff8,16);
  check(response == -11 and !retained,"VISIBLE_EMPTY_SPLIT");
  invoke(false,0x1ff8,16);
  check(response==16 and retained,"VISIBLE_UNCHANGED");
 }
}
"""


class ChannelCopy(unittest.TestCase):
    def test_actual_transfer_boundaries_and_compiling_semantic_omissions(self):
        source = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        helper = block(source, 'const ChannelBuffer = struct') + ';\n' + block(source, 'fn channelBuffer(')
        lookup = block(source, 'fn byte(').replace('    for (s.pages', '    lookups += 1;\n    for (s.pages', 1)
        condition = 'p.address != 0 and p.flags & 5 == 5 and address >= p.address and address - p.address < 4096'
        self.assertIn('if (' + condition + ')', lookup)
        lookup = lookup.replace('if (' + condition + ')', 'if (blk: { probes += 1; break :blk ' + condition + '; })')
        hint = ''
        if 'fn channelByte(' in source:
            hint = block(source, 'fn channelByte(').replace('{\n', '{\n    lookups += 1;\n', 1)
            self.assertIn('const page = s.pages[hint];', hint)
            self.assertIn('if (' + condition + ')', hint)
            hint = hint.replace('const page = s.pages[hint];', 'probes += 1; const page = s.pages[hint];')
            hint = hint.replace('if (' + condition + ')', 'if (blk: { probes += 1; break :blk ' + condition + '; })')
        operation = block(source, 'fn channelOperation(')
        tail = operation[operation.index('    const endpoint = @import("../../native_channel.zig").findEndpoint'):]
        tail = tail.replace('@import("../../native_channel.zig")', 'C')
        owned = block(source, 'fn ownedChannel(').replace('@import("../../native_channel.zig")', 'C')
        handoff = block(source, 'fn channelHandoff(').replace('@import("../../native_channel.zig")', 'C')
        commit = block(source, 'fn result(').replace('fn result(', 'fn commitResult(', 1)
        function = commit + '\n' + handoff + '\nfn transfer(f:*const Frame) *const Frame {const s=&states[active];\n' + tail
        # Closing a channel also references the disabled network profile.
        # Retain its production selector and reject any actual device access.
        close_prelude = next(line for line in source.splitlines() if line.startswith('const firewall = '))
        close_prelude += '\nconst Firewall = @compileError("OFFLINE_FIREWALL_ACCESS");\n'
        variants = [
            ('actual', helper, function, hint, None),
            ('visible', helper, function, hint, None),
            ('no-handoff', helper, function.replace('    channelHandoff(selected, reading, amount);', ''), hint, 'CHANNEL_HANDOFF_BOUNDARY'),
            ('early-handoff', helper, function.replace('    result(s, @intCast(amount));', '    channelHandoff(selected, reading, amount);\n    result(s, @intCast(amount));'), hint, 'CHANNEL_HANDOFF_COMMITTED'),
            ('dead-peer-handoff', helper, function.replace(' or !states[peer].admitted or states[peer].terminal', ''), hint, 'CHANNEL_HANDOFF_LIVE'),
            ('wrong-profile-handoff', helper, function.replace('    if (!importEnabled()) return;', ''), hint, 'CHANNEL_HANDOFF_PROFILE'),
            ('second-write-right', helper.replace('channelByte(s, address + length, write, &remapped)', 'channelByte(s, address + length, false, &remapped)'), function, hint, 'CHANNEL_READONLY_SECOND'),
            ('contiguous-backing', helper.replace('second = next[0 .. count - length];', '_ = next; second = first[length..count];'), function, hint, 'CHANNEL_BYTES'),
            ('early-effect', helper, function.replace('    const buffer = channelBuffer', '    if (reading and selected.stream.count > 0) { const p = byte(s, @intCast(f.rsi), true) orelse unreachable; p.* = @intCast(selected.stream.pop()); }\n    const buffer = channelBuffer'), hint, 'CHANNEL_QUEUE_UNCHANGED'),
            ('repeated-lookup', helper, function.replace('    require(selected.stream.transfer(',
                '    for (0..amount) |i| { _ = byte(s, @intCast(f.rsi + i), reading).?; }\n    require(selected.stream.transfer('), hint, 'CHANNEL_LOOKUP_BOUND'),
            ('unchecked-hit-flags', helper, function, hint.replace('page.flags & 5 == 5', 'true'), 'CHANNEL_HINT_FLAGS'),
            ('unchecked-hit-write', helper, function, hint.replace('if (write and page.flags & 2 == 0) return null;', ''), 'CHANNEL_HINT_FLAGS'),
            ('unchecked-hit-count', helper, function, hint.replace('hint < s.count and hint < s.backing.len', 'hint < s.pages.len and hint < s.backing.len'), 'CHANNEL_HINT_COUNT'),
            ('old-backing-hit', helper, function, hint.replace('return &s.backing[hint][address - page.address];', 'return &backing[0][hint][address - page.address];'), 'CHANNEL_CURRENT_BACKING'),
        ]
        with tempfile.TemporaryDirectory(prefix='aether-channel-copy-') as directory:
            out = Path(directory)
            options = out / 'options.zig'
            options.write_text('pub const native_service_channel_wait=false;')
            for name, view, transfer, hinted, oracle in variants:
                path = out / (name + '.zig')
                scaffold = SCAFFOLD
                cases = CASES
                if name == 'visible':
                    scaffold = scaffold.replace('const visible_peer=false;', 'const visible_peer=true;')
                    scaffold = scaffold.replace('flags: u64 = 0', 'flags: u64 = 0, cow: bool = false')
                    scaffold = scaffold.replace(' fn context(', ' fn ensurePrivate(s:*State,i:usize)void{s.pages[i].cow=false;}\n fn context(')
                    scaffold = scaffold.replace('fn resumeFrame(_:bool)*const Frame{unreachable;}',
                                                'var retained=false; fn resumeFrame(keep:bool)*const Frame{retained=keep;return select();}')
                    cases = VISIBLE_CASES
                if name == 'actual':
                    scaffold = scaffold.replace('states:[2]', 'states:[3]').replace('backing:[2]', 'backing:[3]')
                    scaffold = scaffold.replace('channels:[1]', 'channels:[4]')
                    cases += DUPLEX_CASES
                path.write_text(scaffold + af09_prelude(source) + close_prelude + lookup + '\n' + hinted + '\n' + view + '\n' + owned + '\n' + transfer + cases)
                command = ['zig', 'test', '--cache-dir', str(ROOT / '.zig-cache'), '--global-cache-dir', str(ROOT / '.zig-cache/global'),
                           '--dep', 'channel', '--dep', 'build_options', '-Mroot=' + str(path),
                           '-Mchannel=' + str(ROOT / 'kernel/native_channel.zig'), '-Mbuild_options=' + str(options)]
                if name == 'early-effect':
                    command += ['--test-filter', 'entire requested chunk']
                run = subprocess.run(af09_command(command), capture_output=True, text=True, timeout=120)
                if oracle:
                    self.assertNotEqual(run.returncode, 0, name)
                    self.assertNotRegex(run.stderr, r':\d+:\d+: error:', name + run.stderr)
                    self.assertIn(oracle, run.stderr, name + run.stderr)
                else:
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                    for line in run.stderr.splitlines():
                        if "CHANNEL_HANDOFF_CONTROL bytes=" in line:
                            print(line[line.index("CHANNEL_HANDOFF_CONTROL bytes="):])


if __name__ == '__main__':
    unittest.main()
