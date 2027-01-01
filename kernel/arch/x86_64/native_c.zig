// Bounded opt-in native C experiment. No effect on existing fixture ABIs.
const std = @import("std");
// Diagnostic hooks execute under the existing local IF=0 syscall/IRQ boundary.
// Only object indexes/generations and counters survive a call; no user view does.
const Af09 = @import("../../native_af09_drain.zig");
const af09_mode = Af09.Mode.parse(if (@hasDecl(@import("build_options"), "native_af09_drain")) @import("build_options").native_af09_drain else "none");
const af09_enabled = af09_mode != .none;
var af09: if (af09_enabled) Af09.State else void = if (af09_enabled) .{} else {};
fn af09Row(phase: u8, slot: usize, status: i64, count: u64, aux: u64) void {
    if (!af09_enabled) return;
    af09RowAt(.{ .phase = phase, .slot = slot, .gen = states[slot].generation, .seq = sustained_events.sequence, .tick = total_ticks, .deadline = if (af09.observed) af09.deadline else 0, .status = status, .count = count, .aux = aux });
}
fn af09RowAt(row: Af09.Row) void {
    if (!af09_enabled) return;
    var line: [256]u8 = undefined;
    if (Af09.trace(&af09, &line, af09_mode, row)) |text| serial.write(text);
}
fn af09Fail(slot: usize, failure: i64) void {
    if (!af09_enabled or af09.invalid) return;
    af09.invalid = true;
    af09Row(29, slot, failure, 0, 0);
}
fn af09Object(value: u64, owner: usize) ?Af09.Object {
    if (!af09_enabled) return null;
    const c = ownedChannel(owner, value) orelse return null;
    return .{ .index = @intCast(c.identity), .generation = c.generation };
}
fn af09Matches(c: *const @import("../../native_channel.zig").Channel, object: usize) bool {
    if (!af09_enabled) return false;
    return c.identity == af09.objects[object].index and c.generation == af09.objects[object].generation;
}
fn af09Valid() bool {
    if (!af09_enabled or !af09.bound) return false;
    for ([_]usize{ 0, 1, 2, 6 }) |slot| {
        if (!states[slot].admitted or states[slot].generation != af09.generations[slot]) return false;
    }
    for (af09.objects, 0..) |object, i| {
        if (object.index >= channelCount()) return false;
        const c = &channels[object.index];
        if (c.identity != object.index or c.generation != object.generation) return false;
        // Until settlement, both real endpoints must retain their exact holders.
        const target: usize = if (i < 2) 2 else if (i < 4) 1 else 0;
        const target_end: usize = if (i >= 4) (if (i % 2 == 0) @as(usize, 0) else 1) else if (i % 2 == 0) 1 else 0;
        if (c.owners[target_end] != (if (states[target].terminal) @as(?usize, null) else target) or c.owners[1 - target_end] != 6) return false;
    }
    return true;
}
fn af09Bind(from: usize, child: usize) void {
    if (!af09_enabled) return;
    if (af09.bound or from != 1 or child != 2 or states[6].on_child) {
        af09Fail(child, -1);
        return;
    }
    af09.bound = true;
    for ([_]usize{ 0, 1, 2, 6 }) |slot| af09.generations[slot] = states[slot].generation;
    const slots = [_]usize{ 2, 1, 0 };
    for (slots, 0..) |slot, i| {
        // Process input is its reply reader, output is its request writer.
        af09.objects[2 * i] = af09Object(states[slot].channel_reply_cap, slot) orelse {
            af09Fail(slot, -1);
            return;
        };
        af09.objects[2 * i + 1] = af09Object(states[slot].channel_cap, slot) orelse {
            af09Fail(slot, -1);
            return;
        };
    }
    // Engine input/output directions are reversed relative to process clients.
    const temporary = af09.objects[4];
    af09.objects[4] = af09.objects[5];
    af09.objects[5] = temporary;
    if (!af09Valid()) {
        af09Fail(child, -1);
        return;
    }
    af09.copies += 1;
    af09Row(2, 2, 0, af09.copies, 0);
}
fn af09Blocked(slot: usize) bool {
    if (!af09_enabled) return false;
    return af09.blocked(slot, states[slot].generation);
}
fn af09Hold(slot: usize, hold: Af09.Hold) bool {
    if (!af09_enabled) return false;
    const s = &states[slot];
    if (s.on_child or s.execution.wait.address != 0 or s.channel_wait.endpoint != 0 or
        (slot == 6 and sustained_events.occupied))
    {
        af09Fail(slot, -3);
        return false;
    }
    if (slot == 2) af09.child_hold = hold else if (slot == 0) af09.engine_hold = hold else unreachable;
    af09Row(25, slot, 0, @intFromEnum(hold), 0);
    return true;
}
fn af09Release(slot: usize) void {
    if (!af09_enabled) return;
    const hold = if (slot == 2) af09.child_hold else af09.engine_hold;
    if (hold == .none) return;
    if (states[slot].generation != af09.generations[slot] or states[slot].terminal or !states[slot].admitted) {
        af09Fail(slot, -1);
        af09.cancel(slot, af09.generations[slot]);
        return;
    }
    if (slot == 2) af09.child_hold = .none else af09.engine_hold = .none;
    af09Row(25, slot, 0, @intFromEnum(hold), 1);
}
fn af09Ready(first: bool) void {
    if (!af09_enabled or active != 2 or !af09.bound or !first) return;
    if (!af09Valid() or af09.startup_written != 304 or af09.startup_read != 304 or af09.ready_written != 32) {
        af09Fail(2, -2);
        return;
    }
    af09.child_ready = true;
    if (af09Hold(2, .ready)) af09Row(4, 2, 0, 0, 0);
}
fn ordinaryQuery(caller: *State, target: *State) void {
    result(caller, if (target.terminal) @intCast(target.status + 1) else 0);
    caller.context().frame.rdx = @intFromBool(target.ready);
    caller.context().frame.rcx = target.yields;
    caller.context().frame.r8 = target.terminal_kind;
    if (@import("build_options").native_signal_suspend)
        caller.context().frame.r9 = @intFromBool(target.suspend_mask != null);
}
fn af09Query(slot: usize) bool {
    if (!af09_enabled or !af09.bound or slot != 1 or af09.query_positive or af09.invalid) return false;
    if (!af09Valid()) {
        af09Fail(1, -1);
        return false;
    }
    if (af09.startup_written != 304 or af09.startup_read != 304 or af09.ready_written != 32 or af09.ready_read != 32 or af09.parent_written != 32) {
        af09Fail(6, -2);
        return false;
    }
    const owner = &states[6];
    if (owner.on_child or owner.execution.wait.address != 0 or owner.channel_wait.endpoint != 0 or sustained_events.occupied or af09.query_pending) {
        af09Fail(6, -3);
        return false;
    }
    af09.query_pending = true;
    af09Row(5, 1, 0, 0, 0);
    return true;
}
fn af09Refresh() void {
    if (!af09_enabled or !af09.bound) return;
    // Cancel a retired/replaced generation without releasing any replacement.
    for ([_]usize{ 0, 2, 6 }) |slot| if (states[slot].generation != af09.generations[slot] or !states[slot].admitted or states[slot].terminal) {
        af09.cancel(slot, af09.generations[slot]);
    };
    if (af09.invalid) return;
    if (af09.query_pending) {
        if (!af09Valid()) {
            af09Fail(6, -1);
            return;
        }
        if (af09.child_ready and af09.child_hold == .ready) af09Release(2);
        if (states[1].terminal and states[1].terminal_kind == 1 and states[1].status == 0 and af09.child_ready and af09.late_written == 32 and af09.late_read == 0 and channels[af09.objects[0].index].stream.count == 32) {
            if (states[6].execution.wait.address != 0 or states[6].channel_wait.endpoint != 0 or sustained_events.occupied) {
                af09Fail(6, -3);
                return;
            }
            ordinaryQuery(&states[6], &states[1]);
            af09.query_pending = false;
            af09.query_positive = true;
            af09Row(8, 1, @bitCast(states[6].execution.frame.rax), 0, states[1].terminal_kind);
        }
    }
    if (af09.engine_hold == .ack and af09_mode == .partial_ack and af09.ack_written < 48 and total_ticks >= af09.release_tick) af09Release(0);
    if (af09.deferred_park and total_ticks >= af09.deadline) {
        if (total_ticks != af09.deadline or !af09DeferredValid()) {
            af09Fail(6, -4);
            return;
        }
        // The ordinary Events API preserves its own timeout-before-event rule.
        sustained_events.park(af09.saved_sequence, total_ticks, af09.deadline, !console_closed and serial.inputReady()) catch {
            af09Fail(6, -3);
            return;
        };
        af09.deferred_park = false;
        af09RowAt(.{ .phase = 26, .slot = 6, .gen = states[6].generation, .seq = af09.saved_sequence, .tick = total_ticks, .deadline = af09.deadline, .aux = 1 });
    }
}
fn af09Settled() bool {
    if (!af09_enabled or !af09.bound) return false;
    for ([_]usize{ 0, 6 }) |slot| {
        if (!states[slot].admitted or states[slot].terminal or states[slot].generation != af09.generations[slot]) return false;
    }
    for ([_]usize{ 1, 2 }) |slot| {
        const source = &states[slot];
        if (source.generation != af09.generations[slot] or source.admitted or !source.terminal or source.count != 0) return false;
    }
    if (states[1].terminal_kind != 1 or states[1].status != 0 or states[2].terminal_kind != 3 or states[2].status != 143 or af09.late_written != 32 or af09.late_read != 0) return false;
    for (af09.objects[0..4]) |object| {
        const c = &channels[object.index];
        if (c.generation != object.generation or c.owners[0] != null or c.owners[1] != null or c.stream.count != 0) return false;
    }
    for (af09.objects[4..6], 0..) |object, i| {
        const c = &channels[object.index];
        if (c.generation != object.generation or c.owners[i] != 0 or c.owners[1 - i] != 6) return false;
    }
    return true;
}
fn af09DeferredValid() bool {
    if (!af09_enabled) return false;
    const c = &channels[af09.objects[5].index];
    return af09Settled() and states[6].generation == af09.generations[6] and states[0].generation == af09.generations[0] and states[6].admitted and states[0].admitted and !states[6].terminal and !states[0].terminal and c.generation == af09.objects[5].generation and c.owners[0] == 6 and c.owners[1] == 0 and !sustained_events.occupied and sustained_events.sequence != std.math.maxInt(u64) and af09.saved_sequence < sustained_events.sequence and af09.ack_written == 16 and af09.ack_read == 0 and c.stream.count == 16 and af09.engine_hold == .ack and states[6].execution.wait.address == 0 and states[6].channel_wait.endpoint == 0;
}
fn af09Output(f: *const Frame, offset: usize, count: usize) void {
    if (!af09_enabled or active != 0) return;
    const s = &states[0];
    if (!af09Settled() or s.generation != af09.generations[0] or s.on_child or af09.counter_seen or offset != 0 or count != 8 or f.rdx != 8 or f.r10 | f.r8 | f.r9 != 0 or !af09.observed or total_ticks >= af09.deadline or s.output_count != 8) {
        af09Fail(0, -5);
        return;
    }
    const bytes = s.output[0..8];
    if (bytes[0] != 1 or bytes[1] != 1 or bytes[6] | bytes[7] != 0 or std.mem.readInt(u16, bytes[2..4], .little) != 2 or std.mem.readInt(u16, bytes[4..6], .little) != 3 or af09.engine_requests != 256 or af09.engine_replies != 256) {
        af09Fail(0, -5);
        return;
    }
    af09.counter_seen = true;
    af09Row(16, 0, 8, std.mem.readInt(u16, bytes[2..4], .little), std.mem.readInt(u16, bytes[4..6], .little));
    if (af09_mode == .no_ack or af09_mode == .pending_fragment) {
        if (af09Hold(0, .counter) and af09_mode == .pending_fragment) publishSustained();
    }
}
fn af09Prefix() bool {
    if (!af09_enabled) return false;
    const stream = &channels[af09.objects[0].index].stream;
    if (stream.count != 32) return false;
    var bytes: [32]u8 = undefined;
    for (&bytes, 0..) |*b, i| b.* = stream.bytes[(stream.head + i) % 32];
    if (af09_mode == .stream) return std.mem.readInt(u32, bytes[0..4], .little) == 2 and std.mem.readInt(u32, bytes[4..8], .little) != 0 and (std.mem.readInt(u32, bytes[8..12], .little) == 4 or std.mem.readInt(u32, bytes[8..12], .little) == 6) and std.mem.readInt(u32, bytes[12..16], .little) == 16 and std.mem.eql(u8, bytes[16..32], "AF09-HOME-WRITE\n");
    if (af09_mode == .exec_prefix or af09_mode == .fork_prefix) return std.mem.eql(u8, bytes[0..8], if (af09_mode == .exec_prefix) "AEEXEC02" else "AEFORK02") and std.mem.readInt(u32, bytes[8..12], .little) == 1 and std.mem.readInt(u32, bytes[12..16], .little) == (if (af09_mode == .exec_prefix) @as(u32, 608) else 304) and std.mem.eql(u8, bytes[16..24], "AEFSH001") and std.mem.readInt(u32, bytes[24..28], .little) == 29 and std.mem.readInt(u32, bytes[28..32], .little) == 7;
    return std.mem.eql(u8, bytes[0..8], "AEFW0001") and std.mem.readInt(u64, bytes[8..16], .little) == 11 and std.mem.readInt(u64, bytes[16..24], .little) != 0 and std.mem.readInt(u64, bytes[24..32], .little) != 0;
}
fn af09Transfer(c: *const @import("../../native_channel.zig").Channel, reading: bool, amount: usize, status: i64) void {
    if (!af09_enabled or !af09.engine_bound) return;
    if (active != 0 and active != 6 and !af09.bound) return;
    if (states[active].generation != af09.generations[active]) {
        af09Fail(active, -1);
        return;
    }
    var direction: u64 = 0;
    if (af09Matches(c, 0)) direction = if (reading) 2 else 1;
    if (af09Matches(c, 4)) direction = if (reading) 4 else 3;
    if (af09Matches(c, 5)) direction = if (reading) 6 else 5;
    if (status == -11 and direction != 0) {
        af09Row(24, active, status, 0, direction);
        if (active == 6 and direction == 6 and af09.counter_seen and af09.ack_read == 0) af09.ack_eagain = true;
    }
    if (amount == 0) return;
    if (af09.bound and af09Matches(c, 1)) {
        if (!reading and active == 6) af09.startup_written += amount;
        if (reading and active == 2) {
            af09.startup_read += amount;
            if (af09.startup_read == 304) af09Row(3, 2, 0, 304, 0);
        }
        if (af09.startup_written > 304 or af09.startup_read > 304) af09Fail(2, -2);
    }
    if (af09.bound and af09Matches(c, 3) and !reading and active == 6 and af09.parent_written < 32) {
        af09.parent_written += amount;
        if (af09.parent_written == 32) af09Row(28, 1, 0, 32, 0);
    }
    if (af09.bound and af09Matches(c, 0)) {
        // Wire READY and native READY may arrive in either order at the owner.
        // The child's completed native return stays held while the owner
        // consumes the real wire READY and publishes parent disposition.
        if (reading and active == 6 and af09.ready_read < 32) {
            af09.ready_read += amount;
            if (af09.ready_read == 32) af09Row(27, 2, 0, 32, 0);
            if (af09.ready_read > 32) af09Fail(2, -2);
        } else if (!reading and active == 2 and af09.ready_written < 32) {
            af09.ready_written += amount;
            if (af09.ready_written > 32) af09Fail(2, -2);
        } else if (!reading and active == 2 and af09.child_ready) {
            af09.late_written += amount;
            af09Row(6, 2, 0, af09.late_written, 0);
            if (!af09.query_pending or af09.late_written > 32 or (af09.late_written == 32 and !af09Prefix())) af09Fail(2, -2);
        } else if (reading and active == 6) {
            af09.late_read += amount;
            af09Row(12, 2, 0, af09.late_read, 0);
            af09Fail(2, -2);
        } else af09Fail(2, -2);
    }
    if (af09Matches(c, 4) and !reading and active == 6) {
        af09.engine_requests += amount;
        if (af09.counter_seen) af09Fail(0, -6);
    }
    if (af09Matches(c, 5)) {
        if (!af09.counter_seen) {
            if (!reading and active == 0) af09.engine_replies += amount;
        } else if (!reading and active == 0) {
            af09.ack_written += amount;
            af09Row(17, 0, 0, af09.ack_written, 0);
            if (states[0].on_child or total_ticks >= af09.deadline or af09.ack_written > 64) {
                af09Fail(0, -4);
                return;
            }
            if (af09_mode == .partial_ack or af09_mode == .pending_fragment) {
                if (amount != 16) {
                    af09Fail(0, -2);
                    return;
                }
                if (af09_mode == .pending_fragment) {
                    if (!af09.deferred_park or af09.ack_written != 16 or af09.saved_sequence >= sustained_events.sequence or c.stream.count != 16) {
                        af09Fail(0, -2);
                        return;
                    }
                    af09.release_tick = af09.deadline;
                } else {
                    af09.release_tick = if (af09.ack_written == 16) af09.t0 + 100 else if (af09.ack_written == 32) af09.t0 + 200 else af09.deadline;
                    if (af09.ack_written > 48 or total_ticks >= af09.release_tick) {
                        af09Fail(0, -4);
                        return;
                    }
                }
                _ = af09Hold(0, .ack);
            }
        } else if (reading and active == 6) {
            af09.ack_read += amount;
            af09Row(18, 6, 0, af09.ack_read, 0);
        }
    }
}
fn af09BeforePark(f: *const Frame) bool {
    if (!af09_enabled or !af09.observed) return false;
    af09RowAt(.{ .phase = 10, .slot = 6, .gen = states[6].generation, .seq = f.rsi, .tick = total_ticks, .deadline = f.rdx });
    if (f.rdx != af09.deadline) {
        af09Fail(6, -4);
        return false;
    }
    if (af09_mode != .pending_fragment or !af09.counter_seen or af09.ack_written != 0 or af09.deferred_park) return false;
    if (!af09.ack_eagain or !af09Settled() or total_ticks >= af09.deadline or sustained_events.occupied or f.rsi > sustained_events.sequence or sustained_events.sequence == std.math.maxInt(u64) or states[6].on_child or states[6].execution.wait.address != 0 or states[6].channel_wait.endpoint != 0 or af09.engine_hold != .counter) {
        af09Fail(6, -3);
        return false;
    }
    af09.saved_sequence = f.rsi;
    af09.deferred_park = true;
    af09RowAt(.{ .phase = 26, .slot = 6, .gen = states[6].generation, .seq = f.rsi, .tick = total_ticks, .deadline = f.rdx });
    af09Release(0);
    return true;
}
fn af09BeforeExit(status: u64, kind: u64) bool {
    if (!af09_enabled or active != 0 or kind != 1) return false;
    af09Row(20, 0, @bitCast(status), 0, 0);
    if (af09_mode != .exit_deadline) return false;
    if (!af09.counter_seen or af09.ack_written != 64 or status != 0 or total_ticks >= af09.deadline or states[0].generation != af09.generations[0]) {
        af09Fail(0, -4);
        return false;
    }
    return af09Hold(0, .exit);
}

fn af09EngineAdmitted() void {
    if (!af09_enabled) return;
    if (af09.engine_bound) {
        af09Fail(0, -1);
        return;
    }
    af09.engine_bound = true;
    af09.generations[0] = states[0].generation;
    af09.generations[6] = states[6].generation;
    af09.objects[4] = af09Object(states[0].channel_cap, 0) orelse {
        af09Fail(0, -1);
        return;
    };
    af09.objects[5] = af09Object(states[0].channel_reply_cap, 0) orelse {
        af09Fail(0, -1);
        return;
    };
    af09Row(1, 6, 0, 0, 0);
}
fn af09Closed(c: *const @import("../../native_channel.zig").Channel, before: usize, status: i64) void {
    if (!af09_enabled or !af09.bound) return;
    if (active == 6 and (af09Matches(c, 4) or af09Matches(c, 5))) {
        af09Row(19, 6, status, 0, @intFromBool(af09Matches(c, 5)));
        af09.source_closes |= if (af09Matches(c, 5)) @as(u8, 2) else 1;
        if (af09.source_closes == 3) af09Row(22, 0, 0, @intFromBool(states[0].admitted), @intFromBool(states[0].count != 0));
    }
    if (af09Matches(c, 0) and before > c.stream.count) af09Row(13, 2, status, before - c.stream.count, af09.late_read);
}

fn af09CloseFailed(value: u64, status: i64) void {
    if (!af09_enabled or !af09.bound) return;
    for ([_]usize{ 4, 5 }) |object| {
        const identity = af09.objects[object];
        const c = &channels[identity.index];
        if (c.generation == identity.generation and value == c.cap(if (object == 4) 1 else 0)) {
            af09Closed(c, c.stream.count, status);
            return;
        }
    }
    af09Fail(6, -1);
}
const elf = @import("../../native_elf.zig");
const router_test = @import("builtin").is_test and @hasDecl(@import("build_options"), "native_router_test") and @import("build_options").native_router_test;
const serial = if (router_test) RouterHost else @import("serial.zig");
const Frame = @import("context.zig").Frame;
const Table = [512]u64;
const nx = @as(u64, 1) << 63;
extern const kernel_start: u8;
extern const kernel_end: u8;
extern const text_start: u8;
extern const text_end: u8;
extern const rodata_start: u8;
extern const rodata_end: u8;
extern fn restore_context(u64, *const Frame) callconv(.c) noreturn;
const memory = @import("../../native_memory.zig");
const Page = memory.Page;
const service_memory = @import("build_options").native_service_memory;
const virtio_net = @hasDecl(@import("build_options"), "native_virtio_net") and @import("build_options").native_virtio_net;
const Net = @import("virtio_net.zig");
const DesktopNet = @import("../../native_desktop_network.zig");
const desktop_network = @hasDecl(@import("build_options"), "native_desktop_network") and @import("build_options").native_desktop_network;
const desktop_network_peer = desktop_network and visible_peer;
const Firewall = @import("../../native_firewall.zig");
const firewall = @hasDecl(@import("build_options"), "native_firewall") and @import("build_options").native_firewall;
const firewall_restart = @hasDecl(@import("build_options"), "native_firewall_restart") and @import("build_options").native_firewall_restart;
const socket_link = @hasDecl(@import("build_options"), "native_socket_link") and @import("build_options").native_socket_link;
const ipv4_link = @hasDecl(@import("build_options"), "native_ipv4") and @import("build_options").native_ipv4;
const loopback = @hasDecl(@import("build_options"), "native_loopback") and @import("build_options").native_loopback;
const mktemp_reader = @hasDecl(@import("build_options"), "native_mktemp_reader") and @import("build_options").native_mktemp_reader;
const FsHash = @import("../../native_fs_package_hash.zig");
const FsMawk = @import("../../native_fs_package_awk.zig");
const development = @hasDecl(@import("build_options"), "native_development") and @import("build_options").native_development;
const choice_development = @hasDecl(@import("build_options"), "native_development_choices") and @import("build_options").native_development_choices;
const disk_development = choice_development or (@hasDecl(@import("build_options"), "native_development_disk") and @import("build_options").native_development_disk);
const DiskDevice = @import("block.zig");
const cc_development = @hasDecl(@import("build_options"), "native_development_cc") and @import("build_options").native_development_cc;
const make_development = @hasDecl(@import("build_options"), "native_development_make") and @import("build_options").native_development_make;
const FsQuery = if (importEnabled()) @import("../../native_fs_package_import.zig") else @import("../../native_fs_package_query.zig");
var make_reference_first: usize = 0;
var make_reference_length: usize = 0;
var query_cache_lengths: [2]usize = .{ 0, 0 };
var import_installed_length: usize = 0;
var development_wc_length: usize = 0;
var development_pair_length: usize = 0;
var import_channel_phase: u32 = 0;
const Entropy = @import("../../native_entropy.zig");
const FsSession = @import("../../native_fs_session.zig");
const TtyMode = @import("../../native_tty_mode.zig");
const FsRoles = if (importEnabled()) @import("native_import_roles.zig") else @import("native_fs_roles.zig");
const combined_profile = @hasDecl(@import("build_options"), "native_fs_session") and @import("build_options").native_fs_session;
const combined_init = @hasDecl(@import("build_options"), "native_fs_session_init") and @import("build_options").native_fs_session_init;
const combined_owner_data = @hasDecl(@import("build_options"), "native_fs_owner_data") and @import("build_options").native_fs_owner_data;
const combined_owner_stack = @hasDecl(@import("build_options"), "native_fs_owner_stack") and @import("build_options").native_fs_owner_stack;
const combined_operator_note = @hasDecl(@import("build_options"), "native_zsh_operator_note") and @import("build_options").native_zsh_operator_note;
const visible_peer = @hasDecl(@import("build_options"), "native_visible_peer") and @import("build_options").native_visible_peer;
const visible_host = @hasDecl(@import("build_options"), "native_visible_host") and @import("build_options").native_visible_host;
const interactive = @hasDecl(@import("build_options"), "native_interactive") and @import("build_options").native_interactive;
const rescue_probe = visible_peer and @import("build_options").native_interactive_rescue_probe;
var recovery: Console.Recovery = .{};
var withdrawal_ns: u64 = 0;
const VisibleBoot = @import("../../limine.zig");
const Console = @import("../../native_desktop_console.zig");
const role_page = 0x2801c;
var handoff: Console.Handoff = .fresh;
// Host and peer each advance once, on the same synchronous entry. Slot
// and channel generations, clocks and reclaim counts remain cumulative.
var visible_epoch: u64 = 1;
const DesktopRestart = @import("../../native_desktop_restart.zig");
const desktop_restart_option = @hasDecl(@import("build_options"), "native_desktop_restart") and @import("build_options").native_desktop_restart;
const restart_router_test = router_test and @hasDecl(@import("build_options"), "native_desktop_restart_test") and @import("build_options").native_desktop_restart_test;
const desktop_restart = (visible_peer or restart_router_test) and desktop_restart_option;
var manager_restart_pin: DesktopRestart.Pin = .{};
var restart_stat_traces: u8 = 0;
// One pinned supervisor, no retained pointer. Complete its observation
// only when selected again, after the producers have had their turn.
var restart_observation = false;
fn dispatchObservation(s: *State) void {
    s.context().frame.rdx = sustained_events.sequence;
    s.context().frame.r8 = Console.emptyRequests(channels[0..channelCount()], &states, active);
}

fn resumeObservation(s: *State) void {
    if (!restart_observation or active != supervisorSlot() or s.on_child) return;
    restart_observation = false;
    dispatchObservation(s);
    // The existing FIFO hint proves both endpoint bindings. Sample the
    // same live status as ordinaryQuery only for unrecycled peers.
    if (manager_restart_pin.used) s.context().frame.r8 |= restartLiveHints(s.context().frame.r8);
}

fn restartLiveHints(empty: u64) u64 {
    var live: u64 = 0;
    for ([_]usize{ 1, 3, 5, 7 }) |slot| {
        const bit = @as(u64, 1) << @intCast(slot);
        if (empty & bit == 0 or slot >= workerCount()) continue;
        const peer = &states[slot];
        if (peer.admitted and peer.generation == 1 and peer.ready and !peer.frozen and !peer.terminal and !peer.on_child)
            live |= bit << 16;
    }
    return live;
}

var spend_rows: u8 = 0;
fn traceSpend(report: u64) void {
    const stage = report >> 48;
    const slot = (report >> 44) & 15;
    const kind = (report >> 40) & 15;
    const cost = (report >> 20) & 0xfffff;
    const left = report & 0xfffff;
    if (spend_rows >= 124 or stage > 3 or slot > 7 or slot == 6 or kind > 5 or
        (slot == 0) != (kind == 5) or cost == 0 or cost + left > 1_000_000) return;
    spend_rows += 1;
    var row: [128]u8 = undefined;
    serial.write(std.fmt.bufPrint(&row, "NATIVE spend stage={d} slot={d} kind={d} cost={d} left={d} tick={d}\n", .{
        stage, slot, kind, cost, left, total_ticks,
    }) catch unreachable);
}

var restart_rows: u8 = 0;

// One-shot supervisor diagnostic. Only bounded state labels, ticks and
// status reach the serial stream, never the handoff buffer or handles.
fn traceRestart(report: u64) void {
    const tags = [_][]const u8{ "reserved", "published", "loaded", "module-exec", "greeting", "module-ready", "listener", "manager-ready", "done", "failed" };
    const event = (report >> 20) & 15;
    const deadline = report & 0xffff;
    const phase = (report >> 16) & 15;
    const slot = (report >> 24) & 255;
    const code: i32 = @bitCast(@as(u32, @truncate(report >> 32)));
    if (restart_rows >= 12 or event >= tags.len or phase > 7 or slot > 8 or deadline < 1500 or deadline >= 18000 or code > 0 or code < -4095) return;
    restart_rows += 1;
    var row: [144]u8 = undefined;
    serial.write(std.fmt.bufPrint(&row, "NATIVE handoff {s} tick={d} deadline={d} phase={d} slot={d} code={d}\n", .{
        tags[event], total_ticks, deadline, phase, slot, code,
    }) catch unreachable);
}

var restart_report: DesktopRestart.Report = .{};
var manager_progress: DesktopRestart.ManagerProgress = .{};
var config_epoch: u64 = 0;
var graphical_roots: [2]u64 = .{ 0, 0 };
var graphical_probed: [2]bool = .{ false, false };
var masters: [2]Console.Pty = @splat(.{});
var first_input = [_]bool{ false, false };
var focus_rows: u8 = 0;
var peer_fragments: u64 = 0;

// The visible supervisor reports event classes on its existing yield.
// No client data or arbitrary register values reach serial.
var budget_band: u64 = 11;
var budget_epoch: u64 = 0;
fn traceFocus(report: u64) void {
    const left = report >> 32;
    const flags = report & 0xffffffff;
    if (left <= 1_000_000 and (budget_epoch != visible_epoch or left / 100_000 < budget_band)) {
        budget_epoch = visible_epoch;
        budget_band = left / 100_000;
        var row: [128]u8 = undefined;
        serial.write(std.fmt.bufPrint(&row, "NATIVE desktop budget epoch={d} remaining={d} ticks={d} fragments={d}\n", .{
            visible_epoch, left, total_ticks, peer_fragments,
        }) catch unreachable);
    }
    if (flags == 0 or focus_rows >= 64 or flags & ~@as(u64, 0x077f7fff) != 0) return;
    focus_rows += 1;
    var note: [112]u8 = undefined;
    serial.write(std.fmt.bufPrint(&note, "NATIVE X11 tick={d} wm={x} slot5={x} slot7={x} fragments={d}\n", .{
        total_ticks, (flags & 255) | ((flags >> 16) & 0x700), (flags >> 8) & 127, (flags >> 16) & 127, peer_fragments,
    }) catch unreachable);
}

var startup_traces: [2]Console.StartupTrace = @splat(.{});
var loan: [4096]u8 = @splat(0);
var peer_code: []const u8 = &.{};
var peer_fb: *const VisibleBoot.Framebuffer = undefined;
var serial_region: u64 = 0;
extern fn visible_prepare(u64, u64, [*]const u8, usize, *const VisibleBoot.Framebuffer, u64, *const VisibleBoot.MemoryResponse, u64) void;
extern fn visible_interrupt(*const Frame) *const Frame;
extern fn visible_resume(u64, u64, *[4096]u8) *const Frame;
extern fn visible_exchange(u64, u64, u64) *const Frame;
extern fn visible_rescue_byte() i64;
extern fn visible_clock(*u64) bool;
extern fn visible_attach(*Table) void;
extern fn visible_entropy([*]u8, usize) void;

comptime {
    if (visible_host) {
        if (interactive) @export(&rescueByte, .{ .name = "visible_rescue_byte" });
        @export(&exchangeVisible, .{ .name = "visible_exchange" });
        @export(&readVisibleClock, .{ .name = "visible_clock" });
        @export(&attachVisibleClock, .{ .name = "visible_attach" });
        @export(&drawVisibleEntropy, .{ .name = "visible_entropy" });
    }
}
// The serial owner is suspended in a synchronous handoff. Its read loan
// is valid only until the peer returns, with no concurrent reader.
fn rescueByte() callconv(.c) i64 {
    if (handoff != .peer or idle or active != supervisorSlot() or console_closed or
        console_recipient != null or !visibleOwner(&states[active].context().frame)) return -13;
    const value = serial.readByte() catch return -5;
    return if (value) |b| b else -11;
}
fn readVisibleClock(out: *u64) callconv(.c) bool {
    out.* = @import("clock.zig").read() catch return false;
    return true;
}
fn attachVisibleClock(high: *Table) callconv(.c) void {
    @import("clock.zig").attach(high);
}
fn drawVisibleEntropy(dest: [*]u8, n: usize) callconv(.c) void {
    @import("entropy.zig").draw(dest[0..n]);
}
fn drawEntropy(dest: []u8) void {
    if (visible_peer) return visible_entropy(dest.ptr, dest.len);
    @import("entropy.zig").draw(dest);
}

pub fn prepareVisibleHost(_: u64, _: u64, code: []const u8, fb: *const VisibleBoot.Framebuffer, _: u64, _: *const VisibleBoot.MemoryResponse) void {
    require(visible_host and peer_code.len == 0 and code.len > 0 and code.len <= 65536);
    peer_code = code;
    peer_fb = fb;
}

pub fn prepareVisiblePeer(p: u64, v: u64, code: []const u8, fb: VisibleBoot.Framebuffer, hhdm: u64, map: *const VisibleBoot.MemoryResponse, reserved: u64) void {
    require(visible_peer and desktop_profile and !installed_probe and !vm_probe and reserved != 0);
    physical = p;
    virtual = v;
    serial_region = reserved;
    supervised = true;
    launch_profile = true;
    channel_profile = true;
    file_profile = true;
    coexist_profile = true;
    program_profile = true;
    connections_profile = true;
    connections_large = true;
    session_lifecycle = true;
    pipeline_session = true;
    init_profile = true;
    prepareBacking(hhdm, map);
    captureSeat(fb, hhdm, map);
    mapSupervisor(code, &.{});
}

// Both schedulers use the same private kernel virtual range for different
// physical pages. Restore the recipient root before even inspecting waits.
fn restoreVisibleRoot() void {
    asm volatile ("mov %[p], %%cr3"
        :
        : [p] "r" (phys(&states[active].root)),
        : .{ .memory = true });
}
fn visibleOwner(f: *const Frame) bool {
    const s = &states[active];
    return active == supervisorSlot() and s.admitted and !s.terminal and !s.on_child and f.rdi == 0xa001;
}
fn denyVisible(code: i64) *const Frame {
    result(&states[active], code);
    return select();
}
fn hostOperation(f: *const Frame) *const Frame {
    if (!visibleOwner(f) or f.rdx | f.r10 | f.r8 | f.r9 != 0) return denyVisible(-13);
    switch (f.rax) {
        Console.operation => {
            if (f.rsi != 0 or !hashRootValid() or console_recipient != null or console_closed) return denyVisible(-13);
            if (handoff == .restartable) {
                // Handback precedes host cleanup. Only the original serial
                // root and engine may still be admitted at the next call.
                for (states[2..workerCount()]) |*worker| if (worker.admitted) return denyVisible(-16);
                if (visible_epoch != 1 or lookup(graphical_roots[0]) != null or lookup(graphical_roots[1]) != null)
                    return denyVisible(-13);
                graphical_roots = .{ 0, 0 };
                graphical_probed = .{ false, false };
                visible_epoch = 2;
            } else if (handoff != .fresh) return denyVisible(-13);
        },
        role_page => {
            if (handoff != .file or f.rsi > loan.len) return denyVisible(-13);
            if (!readUserBytes(&states[active], 0x909000, loan[0..f.rsi])) return denyVisible(-14);
        },
        Console.slave => {
            if (handoff != .terminal) return denyVisible(-13);
            if (f.rsi != Console.hangup and !Console.Pty.validReply(f.rsi & ~@as(u64, 3 << 60))) return denyVisible(-22);
        },
        else => unreachable,
    }
    handoff = .peer;
    return visible_resume(f.rax, f.rsi, &loan);
}

fn exchangeVisible(code: u64, first: u64, second: u64) callconv(.c) *const Frame {
    require(handoff == .peer and !idle and active == supervisorSlot());
    restoreVisibleRoot();
    const f = &states[active].context().frame;
    require(visibleOwner(f));
    switch (code) {
        4 => {
            require(f.rax == Console.operation or f.rax == role_page or (desktop_restart_option and visible_host and f.rax == Console.slave));
            handoff = .file;
        },
        3 => {
            require(f.rax == role_page or f.rax == Console.slave);
            handoff = .terminal;
        },
        1 => {
            if ((interactive and f.rax == Console.slave) or (desktop_restart_option and visible_host and (f.rax == Console.slave or f.rax == role_page) and graphical_roots[0] != 0 and graphical_roots[1] != 0)) {
                require(graphical_roots[0] != 0 and graphical_roots[1] != 0);
            } else require((f.rax == role_page or (interactive and f.rax == Console.operation)) and
                graphical_roots[0] == 0 and graphical_roots[1] == 0);
            handoff = .retired;
        },
        0 => {
            require(graphical_roots[0] != 0 and graphical_roots[1] != 0 and
                DesktopRestart.successfulReturn(desktop_restart_option and visible_host, f.rax == Console.slave, f.rax == role_page, second));
            handoff = if (DesktopRestart.canRelaunch(visible_epoch, second)) .restartable else .retired;
        },
        else => unreachable,
    }
    f.rax = code;
    f.rdx = first;
    // Retirement metadata belongs to the scheduler exchange, never serial ABI.
    f.r8 = if (code == 0) 0 else second;
    // Peer ticks rotate only the desktop. Give runnable host shells a turn
    // before the supervisor can enter another synchronous master exchange.
    if (code == 3) rotate();
    return select();
}

// No caller-supplied handle identifies the sender. Only the live seat can
// publish, and only its supervisor can withdraw input or borrow serial RX.
fn recoveryOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (f.rdx | f.r10 | f.r8 | f.r9 != 0) return denyVisible(-22);
    if (f.rax == 0x2801e and active == 8) {
        if (f.rdi | f.rsi != 0 or !s.admitted or s.terminal or s.on_child or seat_lifetime.retired)
            return denyVisible(-13);
        if (recovery.withdrawn) {
            result(s, 0);
            return select();
        }
        if (!recovery.notify(visible_epoch, s.generation, handoff)) return denyVisible(-13);
        serial.write("NATIVE rescue seat pending\n");
        publishSustained();
        result(s, 0);
        rotate();
        return select();
    }
    if (!visibleOwner(f)) return denyVisible(-13);
    if (f.rax == 0x2801e) {
        if (f.rsi == 4) {
            result(s, @min(startup_traces[0].bytes, startup_traces[1].bytes));
            return resumeFrame(true);
        }
        // Latch a chord during image transfer. Complete the first master
        // exchange before allowing a successful handback to the host.
        const rc = recovery.control(handoff, f.rsi);
        if (f.rsi != 0 and rc == 0) {
            withdrawal_ns = monotonicRead() catch return denyVisible(-5);
            var note: [96]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE recovery epoch={d} reason={d} ticks={d}\n", .{ visible_epoch, f.rsi, total_ticks }) catch unreachable);
        }
        result(s, rc);
    } else if (f.rax == 0x2801d and f.rsi == 0) {
        result(s, if (handoff == .terminal and !recovery.withdrawn) visible_rescue_byte() else -11);
    } else if (rescue_probe and f.rax == 0x2801f and f.rsi == 0 and recovery.allowProbe(visible_epoch, handoff)) {
        // No PTY master and no seat can cooperate after this point. Only
        // confirmed forced retirement may release the frozen contexts.
        for ([_]usize{ 5, 7, 8 }) |slot| {
            const target = &states[slot];
            if (!target.admitted or target.terminal or target.frozen or target.generation != visible_epoch)
                return denyVisible(-16);
        }
        recovery.injected = true;
        for ([_]usize{ 5, 7, 8 }) |slot| states[slot].frozen = true;
        serial.write("NATIVE rescue probe epoch=2 frozen=5,7,8\n");
        result(s, 0);
    } else return denyVisible(-13);
    return resumeFrame(true);
}

fn peerOperation(f: *const Frame) *const Frame {
    if (f.rax == Console.master) {
        const caller = &states[active];
        if ((active != 5 and active != 7) or !caller.admitted or caller.terminal or caller.on_child or
            caller.generation != visible_epoch) return denyVisible(-13);
        if (interactive and recovery.withdrawn) {
            // No new PTY exchange may outlive input withdrawal. Leave
            // the caller parked until the owner confirms its stop.
            caller.frozen = true;
            rotate();
            return select();
        }
        if (handoff == .file and states[5].admitted and states[7].admitted and staged.size == 0) {
            if (visible_epoch == 2) {
                for ([_]usize{ 1, 2, 3, 4, 5, 7, 8 }) |slot| {
                    require(states[slot].generation == 2 and lookup(0xb0000100 | (slot + 1)) == null);
                }
                require(!SeatDevices.authorized(8, states[8].generation, true, SeatDevices.token));
            }
            handoff = .terminal;
        }
        if (handoff != .terminal) return denyVisible(-13);
        const index: usize = @intFromBool(active == 7);
        const master = &masters[index];
        const rc = master.request(f.rdi, f.rsi, f.rdx);
        if (rc != 0) return denyVisible(rc);
        var meta = f.rdx | (index << 32);
        inline for (.{ 5, 7 }, 0..) |slot, i| {
            const other = &states[slot];
            if (other.generation == visible_epoch and (!other.admitted or other.terminal)) meta |= @as(u64, 1) << (33 + i);
        }
        return visible_exchange(3, if (master.accepted) f.rsi else 0, meta);
    }
    if (!visibleOwner(f)) return denyVisible(-13);
    if (f.rax == role_page) {
        // The one data loan must stay outside the executable selector range.
        const slate = @hasDecl(@import("build_options"), "native_network_slate") and @import("build_options").native_network_slate;
        const config = DesktopNet.configPage(desktop_network, slate, f.rsi, f.rdx, staged.size != 0, config_epoch == visible_epoch, states[1].admitted);
        const image = staged.size != 0 and !staged.sealed and f.rdx == staged.used and
            f.rsi >= 1 and f.rsi <= (if (desktop_network) @as(u64, 9) else 6) and
            f.rdx < 5 * 1024 * 1024 and f.rdx % 4096 == 0;
        const restart_image = desktop_restart and visible_epoch == 1 and manager_restart_pin.valid and handoff == .terminal and states[1].admitted and !states[1].terminal and
            ((f.rsi == 1 and !manager_restart_pin.used and states[1].image_commit.sequence == 0) or
                (f.rsi == 2 and manager_restart_pin.used and !states[1].image_commit.pending and states[2].admitted and states[2].frozen and states[2].generation == visible_epoch + 1));
        if ((handoff != .file and !restart_image) or (!config and !image) or
            f.r8 != 4096 or f.r9 != 0 or f.r10 > std.math.maxInt(usize) - 4095) return denyVisible(-22);
        const owner = &states[active];
        if (byte(owner, f.r10, true) == null or byte(owner, f.r10 + 4095, true) == null) return denyVisible(-14);
        if (config) config_epoch = visible_epoch;
        // The diagnostic may relay its two pinned images during the live seat.
        return visible_exchange(4, f.rsi, f.rdx);
    }
    if (interactive and f.rsi == 1 and !seat_lifetime.admitted[0] and !seat_lifetime.admitted[1])
        seat_lifetime.revoke();
    if (!seatClean() or !restartChannelsClosed() or f.rdx | f.r10 | f.r8 | f.r9 != 0 or staged.size != 0 or
        frames.free != frames.total or frames.duplicates != 0 or deferred_pages != 0) return denyVisible(-16);
    for (states[0..workerCount()], 0..) |*s, slot| {
        if (slot != active and s.admitted) return denyVisible(-16);
    }
    const roles = [_]usize{ 1, 2, 3, 4, 5, 7, 8 };
    var generations: [roles.len]u64 = undefined;
    for (roles, 0..) |slot, i| generations[i] = states[slot].generation;
    if (interactive and !recovery.withdrawn) return denyVisible(-16);
    var desktop_reclaimed = reclaimed;
    if (desktop_network_peer) {
        const extra = DesktopNet.retired(states[0..workerCount()]) orelse return denyVisible(-16);
        if (extra > reclaimed or !Net.quiescent() or (f.rsi == 0 and extra != 3)) return denyVisible(-16);
        if (f.rsi == 0) {
            const expected = [_]u64{ 45, 42, 41 };
            for (states[9..12], expected) |worker, status| {
                if (worker.generation != 1 or worker.terminal_kind != 1 or worker.status != status) return denyVisible(-16);
            }
            if (!Net.cleaned()) return denyVisible(-16);
        }
        desktop_reclaimed -= extra;
    }
    if (desktop_restart and handoff == .terminal and (manager_restart_pin.used or f.rsi == 1)) {
        if (!manager_restart_pin.retire(f.rsi, visible_epoch, desktop_reclaimed, generations)) return denyVisible(-16);
    } else if (interactive and f.rsi == 1) {
        if (!Console.failedSession(visible_epoch, handoff, desktop_reclaimed, generations)) return denyVisible(-16);
    } else if (!Console.canRetire(f.rsi, handoff, desktop_reclaimed, generations)) return denyVisible(-16);
    // The serial owner must finish reaping under the same stop bound.
    const stamp = if (interactive and handoff == .terminal) withdrawal_ns else 0;
    const metadata: u64 = if (desktop_restart and manager_restart_pin.used) DesktopRestart.consumed else 0;
    handoff = if (f.rsi == 0 and DesktopRestart.canRelaunch(visible_epoch, metadata)) .restartable else .retired;
    return visible_exchange(f.rsi, stamp, if (f.rsi == 0) metadata else 0);
}

pub fn resumeVisiblePeer(op: u64, response: u64, page: *[4096]u8) *const Frame {
    require(visible_peer and !idle);
    restoreVisibleRoot();
    const s = &states[active];
    const f = &s.context().frame;
    switch (op) {
        Console.operation => {
            require(active == supervisorSlot());
            if (handoff == .restartable) {
                require(visible_epoch == 1 and visibleOwner(f) and f.rax == Console.operation and
                    f.rsi == 0 and seatClean() and restartChannelsClosed());
                visible_epoch = 2;
                seat_lifetime = .{};
                recovery = .{};
                withdrawal_ns = 0;
                masters = @splat(.{});
                startup_traces = @splat(.{});
                first_input = .{ false, false };
                @memset(page, 0);
                f.rax = visible_epoch;
                f.rdx = 0;
                f.r8 = 0;
            } else require(handoff == .fresh);
            handoff = .file;
        },
        role_page => {
            require((handoff == .file or (desktop_restart and handoff == .terminal)) and visibleOwner(f) and f.rax == role_page and response <= page.len);
            // The request checked both ends before the synchronous handoff.
            // Rebind each writable fragment under the restored peer root.
            var offset: usize = 0;
            while (offset < page.len) {
                const at = f.r10 + offset;
                const dest: [*]u8 = @ptrCast(byte(s, at, true) orelse unreachable);
                const n = @min(page.len - offset, 4096 - at % 4096);
                @memcpy(dest[0..n], page[offset..][0..n]);
                offset += n;
            }
            @memset(page, 0);
            result(s, if (response == 0) -5 else @intCast(response));
        },
        Console.slave => {
            require(handoff == .terminal and f.rax == Console.master and (active == 5 or active == 7));
            const master = &masters[@intFromBool(active == 7)];
            for (&masters, 0..) |*other, i| {
                if (response & (@as(u64, 1) << @intCast(60 + i)) != 0) other.closed = true;
            }
            const packet = response & ~@as(u64, 3 << 60);
            const count = master.reply(if (master.closed) Console.hangup else packet);
            result(s, count);
            const trace = &startup_traces[@intFromBool(active == 7)];
            if (trace.record(count)) {
                var note: [96]u8 = undefined;
                serial.write(std.fmt.bufPrint(&note, "NATIVE PTY startup slot={d} bytes={d}\n", .{ active, trace.bytes }) catch unreachable);
            }
            f.rdx = if (master.closed) 0 else packet & 0x00ffffffffffffff;
            f.r8 = @intFromBool(master.accepted);
            const seen = &first_input[@intFromBool(active == 7)];
            if (!seen.* and master.accepted and count >= 0) {
                seen.* = true;
                var note: [96]u8 = undefined;
                serial.write(std.fmt.bufPrint(&note, "NATIVE PTY first accepted slot={d} tick={d}\n", .{ active, total_ticks }) catch unreachable);
            }
        },
        else => unreachable,
    }
    return select();
}

const Storage = @import("desktop_storage.zig");
const DesktopMetadata = @import("desktop_metadata.zig");
var storage: if (desktop_profile) Storage.Storage else void = undefined;
const DesktopRoles = @import("desktop_roles.zig");
const Desktop = @import("desktop_frames.zig");
const runtime_probe = @hasDecl(@import("build_options"), "native_desktop_runtime_probe") and @import("build_options").native_desktop_runtime_probe;
const vm_probe = @hasDecl(@import("build_options"), "native_desktop_vm_probe") and @import("build_options").native_desktop_vm_probe;
var frames: if (desktop_profile) Desktop.Frames else void = if (desktop_profile) .{} else {};
// Credits held for anonymous mappings without a physical frame yet.
var deferred_pages: usize = 0;
const desktop_profile = @hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop;
const SeatDevices = @import("../../native_desktop_devices.zig");
const SeatScanout = @import("../../native_desktop_display.zig");
var seat_grant: @import("../../display_grant.zig").Grant = undefined;
var seat_captured = false;
var seat_lifetime: SeatScanout.Lifetime = .{};
var seat_pixels: [if (visible_peer) SeatScanout.pages else 0][4096]u8 align(4096) = @splat(@splat(0));
var seat_scanout_tables: [if (visible_peer) 2 else 0]Table align(4096) = @splat(@splat(0));
var seat_device_table: [if (visible_peer) 512 else 0]u64 align(4096) = @splat(0);
const SeatIO = struct {
    pub fn input(_: *@This(), port: u16) u8 {
        return asm volatile ("inb %[port], %[value]"
            : [value] "={al}" (-> u8),
            : [port] "{dx}" (port),
        );
    }
    pub fn output(_: *@This(), port: u16, value: u8) void {
        serial.out(port, value);
    }
};
pub fn captureSeat(fb: @import("../../limine.zig").Framebuffer, hhdm: u64, map: *const @import("../../limine.zig").MemoryResponse) void {
    require(visible_peer and !seat_captured);
    seat_grant = SeatDevices.capture(fb, hhdm, map) catch @panic("visible framebuffer rejected");
    var io = SeatIO{};
    _ = SeatDevices.initialize(&io) catch @panic("visible input controller rejected");
    seat_captured = true;
}
fn bindSeat(s: *State, slot: usize) void {
    require(visible_peer and seat_captured and (slot == 3 or slot == 8) and s.generation == visible_epoch);
    const peer: usize = if (slot == 3) 0 else 1;
    const first = !seat_lifetime.admitted[0] and !seat_lifetime.admitted[1];
    require(seat_lifetime.admit(peer) and s.pd[SeatScanout.address / memory.leaf_span] == 0);
    if (first) {
        if (visible_epoch == 2) {
            // Drain input accumulated while serial owned the foreground.
            var io = SeatIO{};
            const drain = SeatDevices.initialize(&io) catch @panic("visible input reinitialization rejected");
            // Report only counts and verified command replies, never input bytes.
            var note: [96]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE PS2 disabled={d} enabled={d} keyboard=ack mouse=ack,ack\n", .{
                drain.disabled, drain.enabled,
            }) catch unreachable);
        }
        var selected: [SeatScanout.pages]u64 = undefined;
        for (&selected, 0..) |*frame, i| frame.* = phys(&seat_pixels[i]);
        SeatScanout.mapping(selected, &seat_scanout_tables[0], &seat_scanout_tables[1]) catch @panic("visible scanout rejected");
        std.mem.writeInt(u32, seat_pixels[0][4..8], @intCast(visible_epoch), .little);
    }
    s.pd[SeatScanout.address / memory.leaf_span] = phys(&seat_scanout_tables[peer]) | 7;
    if (slot == 8) {
        SeatDevices.mapping(seat_grant, s.pd[SeatDevices.address / memory.leaf_span] != 0, &seat_device_table) catch @panic("visible seat mapping rejected");
        s.pd[SeatDevices.address / memory.leaf_span] = phys(&seat_device_table) | 7;
        s.context().frame.r13 = SeatDevices.seatToken(s.generation);
    }
}
fn retireSeat(slot: usize) void {
    if (slot != 3 and slot != 8) return;
    seat_lifetime.revoke();
    for ([_]usize{ 3, 8 }) |other| {
        const peer = &states[other];
        peer.pd[SeatScanout.address / memory.leaf_span] = 0;
        if (other != slot and peer.admitted and !peer.terminal) peer.frozen = true;
    }
    states[8].context().frame.r13 = 0;
    states[8].pd[SeatDevices.address / memory.leaf_span] = 0;
    @memset(&seat_device_table, 0);
    for (&seat_scanout_tables) |*table| @memset(table, 0);
    for (&seat_pixels) |*page| @memset(page, 0);
    asm volatile ("mov %[value], %%cr3"
        :
        : [value] "r" (phys(&states[active].root)),
        : .{ .memory = true });
}
fn seatInput(f: *const Frame) *const Frame {
    const s = &states[active];
    if (!SeatDevices.authorized(active, s.generation, s.admitted and !s.terminal and !s.on_child and !seat_lifetime.retired, f.rdi)) {
        result(s, -13);
    } else if (f.rsi | f.rdx | f.r10 | f.r8 | f.r9 != 0) {
        result(s, -22);
    } else {
        if (interactive and recovery.withdrawn) return denyVisible(-11);
        var io = SeatIO{};
        result(s, SeatDevices.read(&io) catch -5);
    }
    return select();
}
pub fn seatClean() bool {
    if (!visible_peer or !seat_captured or !seat_lifetime.retired) return false;
    if (states[3].pd[SeatScanout.address / memory.leaf_span] != 0 or
        states[8].pd[SeatScanout.address / memory.leaf_span] != 0 or
        states[8].pd[SeatDevices.address / memory.leaf_span] != 0) return false;
    for (seat_device_table) |entry| if (entry != 0) return false;
    for (seat_scanout_tables) |table| for (table) |entry| if (entry != 0) return false;
    return true;
}
comptime {
    if (desktop_profile) {
        const opts = @import("build_options");
        if (!opts.native_entropy or !opts.native_threads or !opts.native_service_workers or !opts.native_thread_pair or !opts.native_thread_reuse)
            @compileError("desktop needs runtime entropy and reusable worker records");
        if (opts.native_exec_early or opts.native_exec_token or opts.native_exec_copy or
            opts.native_freeze_ignore_token or opts.native_freeze_skip_park or
            opts.native_copy_share or opts.native_copy_lose_anonymous or opts.native_copy_skip_zero or
            opts.native_memory_no_grant or opts.native_memory_skip_protect or opts.native_memory_skip_zero or
            opts.native_skip_zero or opts.native_backing_skip_alias_ro)
            @compileError("desktop requires intact memory, freeze, copy and exec controls");
    }
}

const combined_application_profile = @hasDecl(@import("build_options"), "native_fs_application_profile") and @import("build_options").native_fs_application_profile;
comptime {
    if (queryEnabled() and (!hashEnabled() or mawkEnabled() or !combined_application_profile or !combined_owner_stack))
        @compileError("native-package-query requires its separate hash-shell application profile");
    if (af09_enabled and (!combined_profile or !combined_init or !combined_owner_stack or combined_application_profile or @import("build_options").native_service_lifetime))
        @compileError("native-af09-drain requires the separate guarded filesystem owner profile");
    if (mawkEnabled() and (!hashEnabled() or !combined_application_profile or !combined_owner_stack))
        @compileError("native-package-mawk requires the selected package hash process and filesystem application profile");
}
fn threadedSlot(slot: usize) bool {
    return @import("build_options").native_threads and (!combined_profile or FsRoles.threaded(slot));
}
fn processSlot(slot: usize) bool {
    if (@hasDecl(State, "desktopDomain") and @import("build_options").native_desktop) return State.desktopDomain(slot);
    return !combined_profile or FsRoles.process(slot);
}

const X11Probe = @import("../../native_desktop.zig");
const x11_probe = @hasDecl(@import("build_options"), "native_x11_probe") and @import("build_options").native_x11_probe;
var x11_stages: if (x11_probe) usize else void = if (x11_probe) 0 else {};
const service_pages = if (visible_host) memory.visible_engine_pages else 8192;
const arena = memory.Arena(if (x11_probe) X11Probe.total_pages else if (installed_probe) memory.desktop_engine_pages else if (service_memory) service_pages else if (@import("build_options").native_memory_large) 2048 else 128);
const launch = @import("../../native_launch.zig");
const App = @import("../../native_app.zig");
const Execution = @import("native_execution.zig").Execution;
const Child = @import("native_execution.zig").Child;
const service_workers = @import("build_options").native_service_workers;
const legacy_child_count = if (@import("build_options").native_thread_pair) 2 else 1;
const ContextList = if (service_workers) struct {
    items: [83]*Execution = undefined,
    count: usize = 0,
} else [1 + legacy_child_count]*Execution;
fn contextView(list: *const ContextList) []const *Execution {
    return if (service_workers) list.items[0..list.count] else list;
}
const external_backing = @import("build_options").native_backing;
const Payload = [arena.page_count][4096]u8;
const user_tables = if (visible_host) arena.max_tables else memory.table_capacity;
const State = struct {
    // Standalone tests also compile individual function bodies against smaller
    // State definitions. Only the native router harness owns these host views.
    const host_router = router_test;

    fn bindHostPayload(state: *State, address: usize) bool {
        if (!router_test or service_memory or address < @import("backing_geometry.zig").base) return false;
        const offset = address - @import("backing_geometry.zig").base;
        require(offset + @sizeOf(Payload) <= RouterHost.ram.len);
        state.backing = @ptrFromInt(@intFromPtr(&RouterHost.ram) + offset);
        return true;
    }

    fn resetHostViews(state: *State) bool {
        if (!router_test or !desktop_profile) return false;
        FaultHost.bind(state, backingOwner(state) - 1);
        return true;
    }

    root: Table align(4096) = @splat(0),
    pdpt: Table align(4096) = @splat(0),
    pd: Table align(4096) = @splat(0),
    pts: if (desktop_profile) []align(4096) Table else [user_tables]Table align(4096) = if (desktop_profile) undefined else @splat(@splat(0)),
    pt_index: [arena.max_tables]usize = @splat(0),
    pt_count: usize = 0,
    kpdp: Table align(4096) = @splat(0),
    kpd: Table align(4096) = @splat(0),
    kpt: [if (desktop_profile) 0 else if (x11_probe) 16 else if (@import("build_options").native_memory_large) 32 else 8]Table align(4096) = @splat(@splat(0)),
    backing: (if (service_memory) []align(4096) [4096]u8 else if (external_backing) *align(4096) Payload else Payload) align(4096) = if (external_backing) undefined else @splat(@splat(0)),
    pages: (if (service_memory) []Page else [arena.page_count]Page) = if (service_memory) undefined else @splat(.{}),
    count: usize = 0,
    memory_cap: u64 = 0,
    development_clock_cap: if (development_clock) u64 else void = if (development_clock) 0 else {},
    entropy_grant: Entropy.Grant = .{},
    channel_cap: u64 = 0,
    channel_reply_cap: u64 = 0,
    channel_wait: @import("../../native_channel.zig").Wait = .{},
    // An index hint only; channel copies revalidate the current ledger/backing.
    channel_page_hint: usize = 0,
    app_binding: App.Binding = .{},
    // Set only by actual ordinary-app admission; no copied lifecycle handle grants it.
    tty_signal_owner_generation: if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) ?u64 else void = if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) null else {},
    memory_protect_denied: bool = false,
    signal_actions: if (@import("build_options").native_signal_actions) @import("native_pending.zig").State else void = if (@import("build_options").native_signal_actions) .{} else {},
    execution: Execution = .{},
    children: if (service_workers) []Child else [legacy_child_count]Child = if (service_workers) undefined else @splat(.{}),
    selected_child: usize = 0,
    on_child: bool = false,
    child_admissions: u32 = 0,
    thread_cap: u64 = 0,
    input: @import("../../byte_stream.zig").Stream = .{},
    errors: [256]u8 = @splat(0),
    errors_count: usize = 0,
    stream_closed: [3]bool = @splat(false),
    output: [if (mktemp_reader) 320 else 256]u8 = @splat(0),
    output_count: usize = 0,
    yields: usize = 0,
    ticks: usize = 0,
    parent_pid: u64 = 0,
    image_commit: if (@import("build_options").native_process_exec) struct {
        sequence: u64 = 0,
        image: u64 = 0,
        pending: bool = false,
        terminal_tool: bool = false,
    } else void = if (@import("build_options").native_process_exec) .{} else {},
    suspend_mask: if (@import("build_options").native_signal_suspend) ?u64 else void = if (@import("build_options").native_signal_suspend) null else {},
    import_find: bool = false,
    import_callback: bool = false,
    freeze_sequence: u64 = 0,
    frozen: bool = false,
    terminal: bool = false,
    admitted: bool = false,
    ready: bool = false,
    revision: u64 = 0,
    generation: u64 = 0,
    status: u64 = 0,
    terminal_kind: u64 = 0,
    fn randomize(s: *State, address: usize) void {
        // Runtime admission is independent of the boot bundle's seed count.
        var seed: [16]u8 = undefined;
        if (router_test) @memset(&seed, 0x5a) else drawEntropy(&seed);
        defer @import("entropy.zig").clear(&seed);
        copy(s, address, &seed);
    }
    fn tracePressure() void {
        if (runtime_probe) {
            var note: [112]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE VM pressure free={d} deferred={d} copies={d}\n", .{ frames.free, deferred_pages, frames.duplicates }) catch unreachable);
        }
    }
    fn traceImage(s: *State, comptime op: []const u8, slot: usize) void {
        if (vm_probe) {
            var note: [96]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE VM " ++ op ++ " slot={d} generation={d}\n", .{ slot, s.generation }) catch unreachable);
        }
    }
    fn runtimeImage(grant: u64) bool {
        return desktop_profile and staged.sealed and staged.matches(grant);
    }
    fn threadBusy(s: *const State) bool {
        if (!s.shared()) return false;
        for (s.children[0..]) |*c| if (c.used) return true;
        return false;
    }
    fn threadPinned(s: *const State, plan: arena.Plan) bool {
        if (!desktop_profile) unreachable;
        return @import("desktop_threads.zig").pinned(s.children, .{ .address = plan.address, .count = plan.count });
    }
    fn threadRange(s: *State, base: usize, length: usize, stack: bool) memory.Error!arena.Plan {
        if (!desktop_profile) unreachable;
        const plan = try @import("desktop_threads.zig").range(s.pages[0..s.count], base, length, stack);
        return .{ .address = plan.address, .count = plan.count };
    }
    fn desktopThread(s: *State) bool {
        return s.shared();
    }
    fn desktopTid(s: *State, ordinal: u32) u32 {
        const tid = @import("desktop_threads.zig").id(active, s.generation, ordinal);
        if (vm_probe) {
            var note: [96]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE VM thread slot={d} tid={d}\n", .{ active, tid }) catch unreachable);
        }
        return tid;
    }
    fn runtimeChannelRange(factory: u64) ?FsRoles.ChannelRange {
        if (!desktop_profile) return FsRoles.channelRange(factory);
        const end = channelCount();
        return switch (factory) {
            0xd001 => .{ .first = 0, .end = end - 2 },
            0xd002 => .{ .first = end - 2, .end = end },
            else => null,
        };
    }

    fn bindDesktopThreads(s: *State, owner: usize) void {
        if (!desktop_profile) unreachable;
        s.children = DesktopMetadata.children(&storage, owner);
    }
    fn scheduleLimit() usize {
        return @max(workerCount(), supervisorSlot() + 1);
    }
    fn desktopDomain(slot: usize) bool {
        if (!desktop_profile) return false;
        return DesktopRoles.process(slot) and slot < workerCount();
    }
    // Preserve the original PIDs. Additional slots use a disjoint range.
    fn pid(s: *const State, slot: usize) u64 {
        if (!desktop_profile) return s.generation * states.len + slot + 1;
        if (slot < 7) return s.generation * 7 + slot + 1;
        return 0x100000 + s.generation * 128 + slot;
    }
    fn largeEngine(owner: usize) bool {
        return installed_probe and owner == 0 and storage.layout.engine_count > Storage.engine_pages;
    }
    fn bindEngine(s: *State, owner: usize) bool {
        if (!installed_probe or !largeEngine(owner)) return false;
        s.pts = storage.layout.engineTables();
        s.pages = storage.layout.engineLedger();
        require(s.pages.len == backing_partitions[owner].count and s.pts.len <= s.pt_index.len);
        return true;
    }
    fn bindTables(s: *State, owner: usize) void {
        if (!desktop_profile) unreachable;
        s.pts = if (owner == 0) &boot_tables[0] else if (owner == FsRoles.owner_slot) &boot_tables[1] else DesktopMetadata.tables(&storage, owner);
    }
    fn shared(s: *const State) bool {
        return desktop_profile and desktopDomain(backingOwner(s));
    }
    fn bindCapacity(s: *State) void {
        if (!desktop_profile) unreachable;
        s.pages = DesktopMetadata.ledger(frames.total, backingOwner(s));
    }
    fn bindWindow(s: *State) void {
        if (!desktop_profile) unreachable;
        const pointer: [*]align(4096) [4096]u8 = @ptrFromInt(storage.alias(backingOwner(s)));
        s.backing = pointer[0..frames.total];
    }
    fn committed(s: *const State) usize {
        return arena.used(if (service_memory) s.pages else &s.pages);
    }
    fn available(s: *const State) usize {
        if (desktop_profile and s.shared()) return frames.free - deferred_pages - frames.duplicates;
        return s.pages.len - s.committed();
    }
    fn claim(s: *State, slot: usize) void {
        if (!desktop_profile or !s.shared()) return;
        require(s.available() != 0);
        frames.claim(&storage, backingOwner(s), slot);
        invalidate(&s.backing[slot]);
        // The RAM extension has never been mapped through the service window.
        @memset(&s.backing[slot], 0);
    }
    fn invalidate(page: *[4096]u8) void {
        if (router_test) {
            FaultHost.invalidations += 1;
            return;
        }
        asm volatile ("invlpg (%[page])"
            :
            : [page] "r" (page),
            : .{ .memory = true });
    }
    fn release(s: *State, slot: usize) void {
        if (!desktop_profile or !s.shared()) return;
        frames.release(&storage, backingOwner(s), slot);
        invalidate(&s.backing[slot]);
    }
    // The non-present entry is a ledger hint only. Authorization always
    // comes from the current generation and the matching page record.
    fn reservePage(s: *State, slot: usize, page: memory.Page, leaf: *u64) void {
        require(s.shared() and s.available() != 0 and page.deferred and leaf.* == 0);
        deferred_pages += 1;
        s.pages[slot] = page;
        leaf.* = (slot + 1) << 12;
    }
    fn cancelPage(s: *State, slot: usize) void {
        require(s.shared() and s.pages[slot].deferred and deferred_pages > 0);
        deferred_pages -= 1;
    }
    fn privateSignalStack(s: *State, request: *const @import("native_signal.zig").Entry) void {
        if (!s.shared()) return;
        const area = @import("native_signal.zig").place(request.cpu.rsp, request.stack_low, request.stack_high) catch return;
        for (s.pages[0..s.count], 0..) |page, i| {
            if (page.cow and page.flags & 7 == 7 and page.address < area.end and page.address + 4096 > area.entry_rsp) s.ensurePrivate(i);
        }
    }
    fn anonLeaf(s: *State, address: usize) *u64 {
        if (!desktop_profile) unreachable;
        if (router_test) return &FaultHost.anon[backingOwner(s) - 1][(address - memory.base) / 4096];
        return DesktopMetadata.leaf(frames.total, backingOwner(s), address);
    }
    fn attachAnon(s: *State, address: usize) void {
        if (!desktop_profile) unreachable;
        if (router_test) return; // FaultHost supplies already-bound leaf storage.
        DesktopMetadata.attach(&storage, backingOwner(s), address, &s.pdpt, &s.pd);
    }
    fn userLeaf(s: *State, page: memory.Page) *u64 {
        if (page.anonymous) return s.anonLeaf(page.address);
        const t = std.mem.indexOfScalar(usize, s.pt_index[0..s.pt_count], page.address / memory.leaf_span) orelse unreachable;
        return &s.pts[t][page.address / 4096 % 512];
    }
    fn publishLeaf(s: *State, slot: usize) void {
        const page = s.pages[slot];
        const flags = if (page.cow) page.flags & ~@as(u64, 2) else page.flags;
        // PROT_NONE occupies its address even when already resident.
        s.userLeaf(page).* = if (flags & 1 == 0) (slot + 1) << 12 else backingFrame(s, slot) | flags;
    }
    fn ensurePrivate(s: *State, slot: usize) void {
        if (!desktop_profile or !s.pages[slot].cow) return;
        const page = &s.pages[slot];
        require(!page.deferred and page.flags & 7 == 7);
        if (frames.count(&storage, backingOwner(s), slot) > 1) {
            // The released duplicate pays for this split. No switch or
            // allocation can intervene while the local alias is absent.
            var saved: [4096]u8 = undefined;
            @memcpy(&saved, &s.backing[slot]);
            s.release(slot);
            s.claim(slot);
            @memcpy(&s.backing[slot], &saved);
        }
        page.cow = false;
        memoryAlias(s, slot, true);
        invalidate(&s.backing[slot]);
        s.publishLeaf(slot);
    }
    fn dropPage(s: *State, slot: usize) void {
        if (!desktop_profile) unreachable;
        if (s.pages[slot].deferred) return s.cancelPage(slot);
        if (frames.count(&storage, backingOwner(s), slot) == 1) {
            s.pages[slot].cow = false;
            memoryAlias(s, slot, true);
            invalidate(&s.backing[slot]);
            @memset(&s.backing[slot], 0);
            require(std.mem.allEqual(u64, std.mem.bytesAsSlice(u64, &s.backing[slot]), 0));
        }
        s.release(slot);
    }
    fn launchDestination(f: *const Frame) ?usize {
        if (visible_peer) {
            if (active != supervisorSlot() or f.rax != 0x23002 or !runtimeImage(f.rsi)) return null;
            const slot: usize = switch (f.rdx) {
                0 => 1,
                3, 4, 5, 7, 8 => @intCast(f.rdx),
                9, 10, 11 => if (desktop_network_peer and visible_epoch == 1) @intCast(f.rdx) else return null,
                else => return null,
            };
            if (slot >= workerCount() or states[slot].generation != visible_epoch - 1 or states[slot].admitted) return null;
            if (slot != 1 and (!states[1].admitted or states[1].terminal or states[1].generation != visible_epoch)) return null;
            return slot;
        }
        if (f.rdx == 0) return desktopDestination();
        // Only the installed Owner may reserve the two service identities.
        // Keep slot 2 free for the manager's first copy and exec.
        if (!installed_probe or active != supervisorSlot() or f.rax != 0x23002 or
            (f.rdx != 3 and f.rdx != 4) or !states[1].admitted or
            states[1].terminal or states[1].generation != 1) return null;
        const slot: usize = @intCast(f.rdx);
        if (slot >= workerCount() or !processSlot(slot) or states[slot].generation != 0) return null;
        return slot;
    }
    fn desktopDestination() ?usize {
        if (visible_peer) return null; // Every visible launch/copy has its fixed destination.
        // The first file-backed session needs the same manager identity as
        // the cached boot path. A fork always has an admitted source, so it
        // cannot consume the reserved slot, even after the manager exits.
        const engine = &states[0];
        if (engine.admitted and engine.ready and !engine.terminal and states[1].generation == 0) {
            for (1..workerCount()) |slot| {
                if (processSlot(slot) and (states[slot].admitted or states[slot].generation != 0)) break;
            } else return 1;
        }
        for (2..workerCount()) |slot| {
            const target = &states[slot];
            if (processSlot(slot) and !target.admitted and target.generation < lifetimeLimit()) return slot;
        }
        return null;
    }
    fn copyDesktop(s: *State, source: *State) void {
        if (!desktop_profile) unreachable;
        // A frozen source and a private child root let us downgrade both
        // translations before either user can run. All credits are preflighted.
        s.count = source.count;
        s.pt_count = source.pt_count;
        for (source.pt_index[0..source.pt_count], 0..) |dir, t| {
            s.pt_index[t] = dir;
            if (dir != memory.vacant_table) s.pd[dir] = phys(&s.pts[t]) | 7;
        }
        var reserved: usize = 0;
        var resident: usize = 0;
        for (source.pages[0..source.count], 0..) |page, i| {
            if (page.address == 0) continue;
            if (page.anonymous) s.attachAnon(page.address);
            if (page.deferred) {
                s.reservePage(i, page, s.userLeaf(page));
                reserved += 1;
            } else {
                frames.share(&storage, backingOwner(source), backingOwner(s), i);
                if (@hasDecl(State, "snapshot")) s.snapshot(source, i);
                source.pages[i].cow = true;
                s.pages[i] = source.pages[i];
                source.publishLeaf(i);
                s.publishLeaf(i);
                resident += 1;
            }
        }
        if (vm_probe) {
            var note: [128]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE VM fork slot={d} generation={d} shared={d} reserved={d}\n", .{ backingOwner(s), s.generation + 1, resident, reserved }) catch unreachable);
        }
    }
    // Caller detached this image and flushed the local translations.
    fn releaseImage(s: *State) void {
        if (!desktop_profile) unreachable;
        require(s.shared());
        for (s.pages[0..s.count], 0..) |page, i| {
            if (page.address == 0) continue;
            if (page.anonymous) s.anonLeaf(page.address).* = 0;
            s.dropPage(i);
        }
        if (vm_probe) {
            var note: [96]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE VM release slot={d} free={d}\n", .{ backingOwner(s), frames.free }) catch unreachable);
        }
    }
    fn anonOperation(s: *State, f: *const Frame) *const Frame {
        if (!desktop_profile) unreachable;
        // Anonymous leaves double as the occupancy map. Reserve a complete
        // run before publication, without a quota-sized stack bitset.
        if (f.rax == 0x22001) {
            const flags = memory.flags(f.rdx) catch |err| return memoryError(s, err);
            const n = memory.length(f.rsi) catch |err| return memoryError(s, err);
            if (n > s.available() or n > s.pages.len - s.committed()) return memoryError(s, error.Exhausted);
            var run: usize = 0;
            for (0..s.pages.len) |i| {
                run = if (s.anonLeaf(memory.base + i * 4096).* == 0) run + 1 else 0;
                if (run != n) continue;
                const plan = arena.Plan{ .address = memory.base + (i + 1 - n) * 4096, .count = n };
                var free = plan.freeSlots(s.records());
                for (0..n) |j| {
                    const slot = free.next().?;
                    const address = plan.address + j * 4096;
                    if (j == 0 or address % memory.leaf_span == 0) s.attachAnon(address);
                    s.count = @max(s.count, slot + 1);
                    s.reservePage(slot, memory.Page.reserve(address, flags), s.anonLeaf(address));
                }
                result(s, @intCast(plan.address));
                return select();
            }
            return memoryError(s, error.Exhausted);
        }
        const n = memory.length(f.rdx) catch |err| return memoryError(s, err);
        const address = f.rsi;
        if (address % 4096 != 0 or address > std.math.maxInt(usize) - n * 4096) return memoryError(s, error.Invalid);
        const stop = address + n * 4096;
        if (address < memory.base or stop > arenaEnd(s)) return memoryError(s, error.Denied);
        const plan = arena.Plan{ .address = address, .count = n };
        plan.checkPins(s.execution.fs, s.execution.clear_tid) catch |err| return memoryError(s, err);
        if (@hasDecl(State, "threadPinned") and s.threadPinned(plan)) return memoryError(s, error.Denied);
        const key = s.execution.wait.address;
        if (key != 0 and address < key + 4 and stop > key) return memoryError(s, error.Denied);
        for (0..n) |j| if (s.anonLeaf(address + j * 4096).* == 0) return memoryError(s, error.Exhausted);
        var slots = plan.rangeSlots(s.records());
        if (f.rax == 0x22002) {
            const flags = memory.flags(f.r10) catch |err| return memoryError(s, err);
            while (slots.next()) |slot| {
                const page = &s.pages[slot];
                page.protect(flags);
                if (page.deferred) continue;
                s.publishLeaf(slot);
                memoryAlias(s, slot, !page.cow and flags & 2 != 0);
            }
        } else {
            for (0..n) |j| s.anonLeaf(address + j * 4096).* = 0;
            flushMemory();
            while (slots.next()) |slot| {
                s.dropPage(slot);
                s.pages[slot] = .{};
            }
        }
        result(s, 0);
        return select();
    }
    fn payload(s: *State) (if (service_memory) []align(4096) [4096]u8 else *align(4096) Payload) {
        return if (external_backing) s.backing else &s.backing;
    }
    fn records(s: *State) (if (service_memory) []Page else *[arena.page_count]Page) {
        return if (service_memory) s.pages else &s.pages;
    }
    fn recordBytes(s: *State) []u8 {
        return if (service_memory) std.mem.sliceAsBytes(s.records()) else std.mem.asBytes(s.records());
    }
    fn payloadBytes(s: *State) []u8 {
        return if (service_memory) std.mem.sliceAsBytes(s.payload()) else std.mem.asBytes(s.payload());
    }
    fn child(s: *State) *@import("native_execution.zig").Child {
        return &s.children[s.selected_child];
    }
    fn childRecords(s: *State) []Child {
        return if (service_workers) s.children else &s.children;
    }
    fn contexts(s: *State) ContextList {
        if (service_workers) {
            var list = ContextList{ .count = 1 + s.children.len };
            std.debug.assert(list.count <= list.items.len);
            list.items[0] = &s.execution;
            for (s.childRecords(), 0..) |*c, i| list.items[i + 1] = &c.execution;
            return list;
        } else {
            var result_contexts: ContextList = undefined;
            result_contexts[0] = &s.execution;
            for (s.childRecords(), 0..) |*c, i| result_contexts[i + 1] = &c.execution;
            return result_contexts;
        }
    }
    fn context(s: *State) *Execution {
        return if (s.on_child) &s.child().execution else &s.execution;
    }
};
const pipeline_capacity = @import("build_options").native_pipeline_capacity;
var boot_tables: if (desktop_profile) [2][user_tables]Table else void align(4096) = if (desktop_profile) @splat(@splat(@splat(0))) else {};
var desktop_kernel_tables: if (desktop_profile) [32]Table else void align(4096) = if (desktop_profile) @splat(@splat(0)) else {};
var states: [if (desktop_profile) DesktopRoles.domain_count else if (combined_profile) FsRoles.domain_count else if (firewall) Firewall.workers + 1 else if (pipeline_capacity) 6 else 4]State = @splat(.{});
var backing_pool: if (external_backing) @import("backing_pool.zig").PoolFor(visible_host) else void = if (external_backing) .{} else {};
var backing_partitions: [if (external_backing) states.len else 0]@import("backing_pool.zig").Partition = undefined;
var service_records: if (service_memory) [service_pages]Page else void = if (service_memory) @splat(.{}) else {};
const small_record_pages = if (visible_host and cc_development) (@import("backing_pool.zig").Partition.visibleDevelopmentCc(FsRoles.owner_slot, FsRoles.domain_count) catch @compileError("invalid visible compiler owner partition")).count else if (cc_development) FsRoles.cc_owner_pages else if (make_development) FsRoles.make_owner_pages else if (importEnabled()) FsRoles.owner_pages else if ((@hasDecl(@import("build_options"), "native_package_query") and @import("build_options").native_package_query) or (@hasDecl(@import("build_options"), "native_package_mawk") and @import("build_options").native_package_mawk)) FsRoles.mawk_owner_pages else 128;
var small_records: if (service_memory) [if (combined_application_profile) 1 else if (combined_profile) 6 else 3][small_record_pages]Page else void = if (service_memory) @splat(@splat(.{})) else {};
var application_records: if (combined_application_profile) [FsRoles.process_count][FsRoles.application_pages]Page else void = if (combined_application_profile) @splat(@splat(.{})) else {};
var service_children: if (service_workers) [82]Child else void = if (service_workers) @splat(.{}) else {};
var small_children: if (service_workers and !combined_profile) [3][2]Child else void = if (service_workers and !combined_profile) @splat(@splat(.{})) else {};
fn bindChildren(state: *State) void {
    if (!service_workers) return;
    const owner = backingOwner(state);
    if (@hasDecl(State, "bindDesktopThreads") and state.shared()) return state.bindDesktopThreads(owner);
    state.children = if (owner == 0) &service_children else if (combined_profile) &.{} else &small_children[owner - 1];
    require(state.children.len == (if (owner == 0) @as(usize, 82) else if (combined_profile) 0 else 2));
}
fn arenaEnd(s: *const State) usize {
    return memory.base + s.pages.len * 4096;
}
fn bindRecords(state: *State) void {
    if (!service_memory) return;
    const owner = backingOwner(state);
    if (@hasDecl(State, "bindEngine") and state.bindEngine(owner)) return;
    if (@hasDecl(State, "bindTables") and @import("build_options").native_desktop) state.bindTables(owner);
    if (@hasDecl(State, "bindCapacity") and state.shared()) return state.bindCapacity();
    state.pages = if (owner == 0) &service_records else if (combined_application_profile and FsRoles.process(owner)) &application_records[owner - 1] else &small_records[if (combined_application_profile) 0 else owner - 1];
    require(state.pages.len == backing_partitions[owner].count);
}
fn bindPayload(state: *State, address: usize) void {
    if (!external_backing) return;
    if (@hasDecl(State, "bindHostPayload") and state.bindHostPayload(address)) return;
    if (service_memory) {
        if (@hasDecl(State, "shared") and state.shared()) {
            state.bindWindow();
            return;
        }
        const pointer: [*]align(4096) [4096]u8 = @ptrFromInt(address);
        state.backing = pointer[0..backing_partitions[backingOwner(state)].count];
    } else state.backing = @ptrFromInt(address);
}
var backing_boot_alias: usize = 0;
var backing_boot_views = false;

fn prepareDesktop(hhdm: usize, ranges: []const @import("../../boot_backing.zig").Entry) void {
    const layout = if (visible_peer) blk: {
        const plan = Storage.planVisible(ranges) catch @panic("visible reservation rejected");
        require(plan.serial.physical == serial_region and plan.graphics.engine_count == 0);
        break :blk plan.graphics;
    } else (if (installed_probe) Storage.planInstalled(ranges) else Storage.planDesktop(ranges)) catch @panic("desktop memory reservation rejected");
    const bytes = @intFromPtr(&kernel_end) - @intFromPtr(&kernel_start);
    require(virtual == @intFromPtr(&kernel_start) and virtual == 0xffffffff80000000 and physical % 4096 == 0 and physical < 1 << 32 and bytes <= (1 << 32) - physical);
    for (ranges) |range| if (range.kind == 0) {
        require(range.base + range.length <= physical or range.base >= physical + bytes);
    };
    backing_pool.initializeTables(physical);
    storage = Storage.build(layout, hhdm, &backing_pool.pdpt) catch @panic("desktop storage mapping rejected");
    DesktopMetadata.bind(&frames, &storage);
    for (states[0..workerCount()], 0..) |*state, owner| {
        if (visible_peer and owner == 0) continue;
        const ServicePart = @import("backing_pool.zig").Partition;
        const part = if (State.largeEngine(owner)) ServicePart{
            .first = (layout.engineAliasBase() - @import("backing_geometry.zig").base) / 4096,
            .count = layout.engine_count,
        } else if (DesktopRoles.process(owner)) ServicePart{ .first = 0, .count = 0 } else ServicePart.filesystemDesktop(owner, FsRoles.domain_count) catch unreachable;
        backing_partitions[owner] = part;
        if (State.largeEngine(owner)) {
            Storage.mapEngine(&layout, hhdm, &backing_pool.pd);
        } else for (0..part.count) |i| {
            const frame = if (owner == 0) layout.engineFrame(i) else layout.supervisorFrame(i);
            const boot: *[4096]u8 = @ptrFromInt(hhdm + frame);
            @memset(boot, 0);
            const slot = part.first + i;
            backing_pool.pts[slot / 512][slot % 512] = frame | 3 | nx;
        }
        bindRecords(state);
        bindChildren(state);
        // Only the supervisor runs its loader before the native CR3 switch.
        bindPayload(state, if (owner == FsRoles.owner_slot) storage.supervisor_boot else part.alias());
    }
    backing_boot_views = true;
    if (vm_probe) {
        var note: [96]u8 = undefined;
        serial.write(std.fmt.bufPrint(&note, "NATIVE VM pool pages={d} ranges={d}\n", .{ frames.total, layout.scatter.count }) catch unreachable);
        serial.write(std.fmt.bufPrint(&note, "NATIVE VM limits processes={d} threads={d}\n", .{ layout.processes, DesktopRoles.threadLimit(layout.processes) }) catch unreachable);
    }
}
fn prepareBacking(hhdm: u64, map: *const @import("../../limine.zig").MemoryResponse) void {
    const planner = @import("../../boot_backing.zig");
    const geometry = @import("backing_geometry.zig");
    require(map.count > 0 and map.count <= planner.entry_limit);
    const source = map.entries orelse @panic("native backing map absent");
    var entries: [planner.entry_limit]planner.Entry = undefined;
    for (source[0..@intCast(map.count)], 0..) |entry, i| entries[i] = .{ .base = entry.base, .length = entry.length, .kind = entry.kind };
    const ranges = entries[0..@intCast(map.count)];
    if (desktop_profile) return prepareDesktop(hhdm, ranges);
    const reservation = if (visible_host) geometry.visible_bytes else geometry.bytes;
    const region = planner.select(ranges, reservation) catch @panic("native backing reservation rejected");
    if (visible_host) serial_region = region.physical;
    backing_boot_alias = planner.bootAlias(hhdm, region) catch @panic("native backing boot alias rejected");
    const plan = (if (visible_host) geometry.Plan.visible(region.physical, backing_boot_alias) else geometry.Plan.init(region.physical, region.bytes, backing_boot_alias)) catch @panic("native backing alias geometry rejected");
    if (router_test) {
        // The checked HHDM and pool window are not mapped on the host.
        require(region.bytes == RouterHost.ram.len);
        backing_boot_alias = @intFromPtr(&RouterHost.ram);
    } else {
        const image_bytes = @intFromPtr(&kernel_end) - @intFromPtr(&kernel_start);
        require(virtual == @intFromPtr(&kernel_start) and virtual == 0xffffffff80000000 and physical % 4096 == 0 and
            physical < 1 << 32 and image_bytes <= (1 << 32) - physical and
            (region.physical + region.bytes <= physical or physical + image_bytes <= region.physical));
    }
    for (&states, 0..) |*state, owner| {
        backing_partitions[owner] = (if (visible_host and cc_development) @import("backing_pool.zig").Partition.visibleDevelopmentCc(owner, states.len) else if (visible_host) @import("backing_pool.zig").Partition.visibleSerial(owner, states.len) else if (cc_development) @import("backing_pool.zig").Partition.filesystemDevelopmentCc(owner, states.len) else if (make_development) @import("backing_pool.zig").Partition.filesystemDevelopmentMake(owner, states.len) else if (importEnabled()) @import("backing_pool.zig").Partition.filesystemPackageImport(owner, states.len) else if (mawkEnabled() or queryEnabled()) @import("backing_pool.zig").Partition.filesystemPackageMawk(owner, states.len) else if (combined_application_profile) @import("backing_pool.zig").Partition.filesystemApplication(owner, states.len) else if (combined_profile) @import("backing_pool.zig").Partition.filesystemSession(owner, states.len) else if (service_memory) @import("backing_pool.zig").Partition.service(owner, states.len) else @import("backing_pool.zig").Partition.init(owner, states.len, arena.page_count)) catch @panic("native backing owner geometry rejected");
        bindRecords(state);
        bindChildren(state);
        bindPayload(state, backing_boot_alias + backing_partitions[owner].first * 4096);
    }
    backing_pool.initialize(plan, physical);
    const bytes: [*]u8 = @ptrFromInt(backing_boot_alias);
    @memset(bytes[0..region.bytes], 0xa5);
    @memset(bytes[0..region.bytes], 0);
    const words: [*]const volatile u64 = @ptrFromInt(backing_boot_alias);
    for (0..region.bytes / 8) |i| require(words[i] == 0);
    backing_boot_views = true;
}
fn nativeBackingViews() void {
    if (!external_backing) return;
    require(backing_boot_views);
    for (states[0..if (desktop_profile) workerCount() else states.len], 0..) |*state, owner| {
        if (visible_peer and owner == 0) continue;
        bindPayload(state, backing_partitions[owner].alias());
    }
    backing_boot_views = false;
}
fn backingOwner(state: *const State) usize {
    for (&states, 0..) |*candidate, owner| if (candidate == state) return owner;
    @panic("native backing owner absent");
}
// Reset per-generation authority, retaining the domain's checked physical owner.
// Called only after reclamation or before unpublished child construction.
fn resetState(state: *State) void {
    if (af09_enabled) af09.cancel(backingOwner(state), state.generation);
    state.app_binding = .{};
    @memset(std.mem.asBytes(state), 0);
    if (external_backing) {
        require(!backing_boot_views);
        if (@hasDecl(State, "resetHostViews") and state.resetHostViews()) return;
        bindPayload(state, backing_partitions[backingOwner(state)].alias());
        if (service_memory) {
            bindRecords(state);
            if (@hasDecl(State, "bindTables") and @import("build_options").native_desktop) @memset(state.pts, @splat(0));
            @memset(state.records(), .{});
            if (service_workers and !@import("build_options").native_service_workers_skip_rebind) {
                bindChildren(state);
                @memset(state.childRecords(), .{});
            }
        }
    }
}
fn backingFrame(state: *const State, index: usize) u64 {
    if (desktop_profile and state.shared()) return frames.frame(backingOwner(state), index);
    if (desktop_profile) {
        const part = backing_partitions[backingOwner(state)];
        require(index < part.count);
        if (State.largeEngine(backingOwner(state))) return storage.layout.engineFrame(index);
        return backing_pool.entry(part.first + index) & 0x000f_ffff_ffff_f000;
    }
    if (!external_backing) return phys(&state.backing[index]);
    return backing_partitions[backingOwner(state)].frame(backing_pool.plan, index) catch @panic("native backing frame outside owner");
}
// Inline backing lives in the kernel image. Host tests have no linker
// kernel_start symbol, so index the same alias tables from the state array.
fn inlineAliasIndex(owner: *const State, index: usize) usize {
    const base = if (router_test) @intFromPtr(&states) else @intFromPtr(&kernel_start);
    return (@intFromPtr(&owner.backing[index]) - base) / 4096;
}
fn setBackingAlias(mapping: *State, owner: *State, index: usize, writable: bool) void {
    if (router_test and writable and owner.terminal and index == 0 and mapping == &states[0]) {
        std.debug.assert(owner.root[0] == 0);
        if (RouterHost.observeDetach) |observe| observe(owner, writable);
    }
    if (external_backing) {
        if (!writable and @import("build_options").native_backing_skip_alias_ro) return;
        if (desktop_profile and owner.shared()) {
            const pte = frames.entry(backingOwner(owner), index);
            require(pte.* & 1 != 0);
            pte.* = if (writable and !owner.pages[index].cow) pte.* | 2 else pte.* & ~@as(u64, 2);
            return;
        }
        const partition = backing_partitions[backingOwner(owner)];
        require(index < partition.count);
        if (@hasDecl(State, "largeEngine") and installed_probe and State.largeEngine(backingOwner(owner))) {
            const pte = storage.layout.engineLeaf(index);
            pte.* = (pte.* & 0x000f_ffff_ffff_f000) | (if (writable) @as(u64, 3) else 1) | nx;
            return;
        }
        backing_pool.writable(partition.first + index, writable);
    } else {
        const n = inlineAliasIndex(owner, index);
        mapping.kpt[n / 512][n % 512] = backingFrame(owner, index) | (if (writable) @as(u64, 3) else 1) | nx;
    }
}
fn backingAliasEntry(mapping: *const State, owner: *const State, index: usize) u64 {
    if (desktop_profile and owner.shared()) return frames.entry(backingOwner(owner), index).*;
    if (external_backing) {
        const partition = backing_partitions[backingOwner(owner)];
        require(index < partition.count);
        if (@hasDecl(State, "largeEngine") and installed_probe and State.largeEngine(backingOwner(owner)))
            return storage.layout.engineLeaf(index).*;
        return backing_pool.entry(partition.first + index);
    }
    const n = inlineAliasIndex(owner, index);
    return mapping.kpt[n / 512][n % 512];
}
var active: usize = 0;
var idle = false;
var idle_ticks: usize = 0;
var idle_stack: [16384]u8 align(16) = undefined;
var idle_frame: Frame = .{};
fn idleEntry() callconv(.c) noreturn {
    if (router_test) unreachable;
    while (true) asm volatile ("hlt");
}
// BSP-owned numeric diagnostics only; no authority or context pointer is retained.
const GoClock = @import("../../native_go_clock.zig");
const go_clock = @hasDecl(@import("build_options"), "native_go_clock") and @import("build_options").native_go_clock;
const socket_clock = @hasDecl(@import("build_options"), "native_socket_clock") and @import("build_options").native_socket_clock;
const development_clock = go_clock or socket_clock;
const clock_source = development_clock or @import("build_options").native_clock;
const worker_clock = service_workers and @import("build_options").native_clock;
var clock_scan_ticks: usize = 0;
var clock_scan_max_contexts: usize = 0;
var clock_scan_max_ns: u64 = 0;
var clock_scan_valid = true;
const installing_base = @hasDecl(@import("build_options"), "native_storage_install") and @import("build_options").native_storage_install;
// 100 Hz. Cover the compiler launcher's 900-second manual session and
// cleanup. Automated boots still have their independent 330/360 s guard.
const installed_probe = @hasDecl(@import("build_options"), "native_desktop_installed_probe") and @import("build_options").native_desktop_installed_probe;
const package_seed = @hasDecl(@import("build_options"), "native_desktop_package_seed") and @import("build_options").native_desktop_package_seed;
const native_tick_limit: usize = if (visible_host or visible_peer) 18000 else if (installed_probe and package_seed) 150000 else if (installed_probe) 18000 else if (cc_development) 93000 else if (installing_base or @hasDecl(@import("build_options"), "native_zsh_operator") and @import("build_options").native_zsh_operator) 30000 else if (@import("build_options").native_service_zpl_budget) 6000 else 3000;
fn nativeTick() void {
    total_ticks = std.math.add(usize, total_ticks, 1) catch @panic("native clock exhausted");
    if (!interactive and (combined_profile or (!lifecycleEnabled() and !storageLifetime()))) {
        if (total_ticks >= native_tick_limit) {
            if (virtio_net) _ = Net.stop();
            var note: [96]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE assertion id=tick-budget ticks={d} limit={d}\n", .{ total_ticks, native_tick_limit }) catch "NATIVE assertion id=tick-budget\n");
        }
        require(total_ticks < native_tick_limit);
    }
    if (af09_enabled) af09Refresh();
    refreshSustained();
    const monotonic = monotonicNow();
    var scanned: usize = 0;
    for (&states, 0..) |*s, slot| if (s.admitted and !s.terminal) {
        const contexts = s.contexts();
        for (contextView(&contexts)) |context| {
            if (worker_clock) scanned += 1;
            completeWait(context, slot, 0, monotonic);
        }
    };
    if (worker_clock) {
        clock_scan_ticks = std.math.add(usize, clock_scan_ticks, 1) catch @panic("native clock scan exhausted");
        clock_scan_max_contexts = @max(clock_scan_max_contexts, scanned);
        const end = monotonicNow();
        if (monotonic != null and end != null and end.? >= monotonic.?) {
            clock_scan_max_ns = @max(clock_scan_max_ns, end.? - monotonic.?);
        } else clock_scan_valid = false;
    }
}
fn monotonicRead() @import("../../native_clock.zig").Error!u64 {
    if (@import("build_options").native_clock_ticks) return std.math.mul(u64, total_ticks, 10_000_000) catch error.Overflow;
    if (visible_peer) {
        var ns: u64 = undefined;
        if (!visible_clock(&ns)) return error.Unavailable;
        return ns;
    }
    return @import("clock.zig").read();
}
fn monotonicNow() ?u64 {
    if (!clock_source) return null;
    return monotonicRead() catch null;
}
// Visible clients poll continuously. Keep errors and lifecycle records on UART.
fn quietRoutineWaits() bool {
    return visible_host or visible_peer or (@hasDecl(@import("build_options"), "native_zsh_terminfo") and @import("build_options").native_zsh_terminfo);
}
fn completeWait(context: *Execution, slot: usize, key: usize, monotonic: ?u64) void {
    const clock_wait = context.wait.monotonic;
    const wait_key = context.wait.address;
    if (context.wait.completeAt(key, total_ticks, monotonic)) |done| {
        if (clock_wait and done.status == -110 and !quietRoutineWaits()) {
            var note: [160]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE CLOCK timeout task={d} now={d} elapsed={d}\n", .{ slot, monotonic.?, done.elapsed }) catch unreachable);
        }
        context.frame.rax = @bitCast(if (go_clock) GoClock.completedStatus(wait_key, done.status) else done.status);
        context.frame.rdx = done.elapsed;
    }
}
fn wakeAddress(s: *State, key: usize) usize {
    const contexts = s.contexts();
    return @import("native_execution.zig").wake(contextView(&contexts), key, total_ticks, monotonicNow(), std.math.maxInt(usize));
}
var supervised = false;
var launch_profile = false;
var channel_profile = false;
var file_profile = false;
var init_profile = false;
var init_large = false;
var init_composed = false;
var coexist_profile = false;
var program_profile = false;
var connections_profile = false;
var connections_large = false;
fn supervisorSlot() usize {
    return if (combined_profile) FsRoles.owner_slot else if (firewall) Firewall.supervisor else if (pipeline_capacity) 5 else if (program_profile) 3 else 2;
}
fn workerCount() usize {
    // Desktop uses an exclusive table bound with the supervisor at six.
    if (desktop_profile) return storage.layout.processes + 2;
    return supervisorSlot();
}
const application_image_bytes = if (desktop_profile) elf.desktop_limits.file_bytes else if (combined_application_profile) elf.application_limits.file_bytes else 1024 * 1024;
var staged: @import("../../desktop_executable.zig").Upload = .{};
var third_bytes: [application_image_bytes]u8 = undefined;
var third_len: usize = 0;
var third_image: elf.Image = undefined;
var observation: @import("../../native_wait.zig").Wait = .{};
const Channels = [if (desktop_profile) DesktopRoles.channel_count else if (combined_profile) FsRoles.channel_count else if (firewall) Firewall.channel_count else if (pipeline_capacity) 10 else 6]@import("../../native_channel.zig").Channel;
var channels: Channels = initChannels();
fn initChannels() Channels {
    var result_channels: Channels = @splat(.{});
    for (&result_channels, 0..) |*channel, index| channel.identity = index;
    return result_channels;
}
fn channelCount() usize {
    if (desktop_profile) return DesktopRoles.limits(storage.layout.processes).channels;
    return if (combined_profile) FsRoles.channel_count else if (firewall) Firewall.channel_count else if (@import("build_options").native_service_channel) 2 else if (pipeline_capacity) 10 else if (connections_profile) (if (@import("build_options").native_coexist_small_pool) @as(usize, 4) else 6) else if (coexist_profile) (if (@import("build_options").native_coexist_small_pool) @as(usize, 2) else 4) else if (file_profile) 2 else 1;
}
var second_bytes: [if (visible_peer) 0 else application_image_bytes]u8 = undefined;
var second_len: usize = 0;
var second_image: elf.Image = undefined;
var io_profile = false;
var connections_console = false;
var pipeline_console = false;
const Sustained = @import("../../native_sustained.zig");
var sustained = false;
const inventory_profile = @hasDecl(@import("build_options"), "native_storage_inventory") and @import("build_options").native_storage_inventory;
var inventory_closed = false;
const claim_profile = @hasDecl(@import("build_options"), "native_storage_claim") and @import("build_options").native_storage_claim;
const Claim = @import("../../native_storage_claim.zig");
var disk_claim: if (claim_profile) Claim.Owner else void = if (claim_profile) .{} else {};
const metadata_profile = @hasDecl(@import("build_options"), "native_storage_gpt") and @import("build_options").native_storage_gpt;
const Metadata = @import("../../native_metadata_claim.zig");
const Partition = @import("../../native_partition.zig");
const installed_profile = @hasDecl(@import("build_options"), "native_installed") and @import("build_options").native_installed;
const partition_profile = installed_profile or (@hasDecl(@import("build_options"), "native_storage_root") and @import("build_options").native_storage_root);
const partition_readonly = @hasDecl(@import("build_options"), "native_storage_root_readonly") and @import("build_options").native_storage_root_readonly;
var partition_owner: if (partition_profile) Partition.Owner else void = if (partition_profile) .{
    .readonly = partition_readonly,
    .installed = if (installed_profile) &@import("build_options").native_installed_pins else null,
} else {};
var metadata_owner: if (metadata_profile) Metadata.Owner else void = if (metadata_profile) .{} else {};
var session_lifecycle = false;

// Lifecycle scheduling is shared; identity and resource profiles remain distinct.
fn lifecycleEnabled() bool {
    return sustained or session_lifecycle;
}
// Separate private storage lifetime; never enables init/SESSION halt semantics.
fn storageLifetime() bool {
    return @import("build_options").native_service_lifetime;
}
fn ownerEventsEnabled() bool {
    return lifecycleEnabled() or storageLifetime();
}
fn storageMagic() []const u8 {
    if (installing_base) return if (partition_readonly) "AENBI002" else "AENBI001";
    if (partition_profile) return if (partition_readonly) "AENRT002" else "AENRT001";
    return if (storageLifetime()) "AENBD005" else if (@import("build_options").native_service_channel_wait) "AENBD004" else "AENBD003";
}
const TickProjectionError = error{Overflow};
fn tickNanoseconds(ticks: usize) TickProjectionError!i64 {
    const ns = std.math.mul(u64, ticks, 10_000_000) catch return error.Overflow;
    if (ns > std.math.maxInt(i64)) return error.Overflow;
    return @intCast(ns);
}
var sustained_events: Sustained.Events = .{};
var pipeline_session = false;
var session_observations: u8 = 0;
var session_report_reclaimed: usize = 0;
fn lifetimeLimit() u64 {
    if (x11_probe) return 1;
    return if (firewall_restart) 2 else if (firewall) 1 else if (cc_development) 96 else if (importEnabled()) 48 else if (sustained) Sustained.generation_limit else if (pipeline_session) 15 else 3;
}
var console_profile = false;
var console_closed = false;
var console_handoff = false;
var console_relay = false;
var block_profile = false;
var block_regions = false;
var block_base: u64 = 7;
var block_count: u64 = 1;
var block_closed = false;
const fs_restart = @hasDecl(@import("build_options"), "native_development_restart") and @import("build_options").native_development_restart;
const FsRestart = @import("../../native_fs_restart.zig");
var block_retirement: FsRestart.Retirement = .{};
// Retirement checks run before new engine channels can be acquired.
fn restartClientsGone() bool {
    for (states[0..workerCount()], 0..) |*worker, slot| {
        if (slot != FsRoles.engine_slot and slot != supervisorSlot() and worker.admitted) return false;
    }
    return true;
}
fn restartChannelsClosed() bool {
    for (channels[0..channelCount()]) |*channel| {
        if (channel.owners[0] != null or channel.owners[1] != null or channel.stream.count != 0) return false;
    }
    return true;
}
var block_rights: u64 = 7;
var block_recipient: ?struct { slot: usize, generation: u64 } = null;
var console_recipient: ?struct { slot: usize, generation: u64 } = null;
var service_bytes: [if (visible_peer) 0 else if (x11_probe) elf.application_limits.file_bytes else if (@import("build_options").native_image_large and !combined_profile) 8 * 1024 * 1024 else application_image_bytes]u8 = undefined;
var service_len: usize = 0;
var service_image: elf.Image = undefined;
var engine_bytes: [if (combined_profile and !visible_peer) 8 * 1024 * 1024 else 0]u8 = undefined;
var engine_len: usize = 0;
var engine_image: elf.Image = undefined;
var engine_entropy: [32]u8 = undefined;
var bootstrap: [if (importEnabled()) (FsRoles.domain_count - 1) * 16 else if (firewall_restart) 160 else if (firewall or pipeline_capacity) 80 else 48]u8 = undefined;
var reclaimed: usize = 0;
var total_ticks: usize = 0;
var physical: u64 = 0;
var virtual: u64 = 0;
fn phys(p: anytype) u64 {
    if (desktop_profile and @intFromPtr(p) >= Storage.metadata_base and @intFromPtr(p) < virtual)
        return storage.metadataFrame(@intFromPtr(p));
    return @intFromPtr(p) - virtual + physical;
}
fn require(ok: bool) void {
    if (!ok) @panic("native C profile rejected");
}
fn mapKernel(s: *State) void {
    if (router_test) {
        if (external_backing and !desktop_profile) backing_pool.attach(&s.root, physical);
        return; // No higher-half kernel image in a host test.
    }
    const kstart = @intFromPtr(&kernel_start);
    const end = @intFromPtr(&kernel_end);
    const tables = if (desktop_profile) &desktop_kernel_tables else &s.kpt;
    require(kstart == 0xffffffff80000000 and virtual == kstart and end - kstart <= tables.len * memory.leaf_span);
    if (external_backing) backing_pool.attach(&s.root, physical);
    if (desktop_profile and s != &states[FsRoles.owner_slot]) {
        s.root[511] = states[FsRoles.owner_slot].root[511];
        if (s.root[511] & 1 == 0) @panic("desktop supervisor kernel mapping absent");
        return;
    }
    s.root[511] = phys(&s.kpdp) | 3;
    s.kpdp[510] = phys(&s.kpd) | 3;
    if (visible_peer) visible_attach(&s.kpdp) else if (clock_source) @import("clock.zig").attach(&s.kpdp);
    for (tables, 0..) |*pt, i| s.kpd[i] = phys(pt) | 3;
    var a = kstart;
    while (a < end) : (a += 4096) {
        const f: u64 = if (a >= @intFromPtr(&text_start) and a < @intFromPtr(&text_end)) 1 else if (a >= @intFromPtr(&rodata_start) and a < @intFromPtr(&rodata_end)) 1 | nx else 3 | nx;
        const n = (a - kstart) / 4096;
        tables[n / 512][n % 512] = a - kstart + physical | f;
    }
}
fn addPage(s: *State, a: usize, flags: u64) void {
    require(s.count < s.pages.len and a % 4096 == 0 and a < 0x80000000);
    for (s.pages[0..s.count]) |p| require(p.address != a);
    const pd_index = a / (2 * 1024 * 1024);
    var found: ?usize = null;
    for (s.pt_index[0..s.pt_count], 0..) |value, i| if (value == pd_index) {
        found = i;
        break;
    };
    const t = found orelse blk: {
        require(s.pt_count < s.pts.len);
        const n = s.pt_count;
        s.pt_count += 1;
        s.pt_index[n] = pd_index;
        s.pd[pd_index] = phys(&s.pts[n]) | 7;
        break :blk n;
    };
    if (@hasDecl(State, "claim")) s.claim(s.count);
    s.pts[t][a / 4096 % 512] = backingFrame(s, s.count) | flags;
    s.pages[s.count] = .{ .address = a, .flags = flags };
    s.count += 1;
}
fn byte(s: *State, address: usize, write: bool) ?*u8 {
    for (s.pages[0..s.count], 0..) |p, i| if (p.address != 0 and p.flags & 5 == 5 and address >= p.address and address - p.address < 4096) {
        if (write and p.flags & 2 == 0) return null;
        if (@hasDecl(State, "ensurePrivate") and write and p.cow) s.ensurePrivate(i);
        return &s.backing[i][address - p.address];
    };
    return null;
}
// Checked inputs copy only into private kernel storage.
// IF=0 binds each checked page to this owner until the copy ends. Partial
// failure changes no caller-visible output or authority; no pointer is retained.
fn readUserBytes(s: *State, address: usize, output: []u8) bool {
    if (output.len == 0) return true;
    if (address > std.math.maxInt(usize) - (output.len - 1)) return false;
    var offset: usize = 0;
    while (offset < output.len) {
        const at = address + offset;
        const source: [*]const u8 = @ptrCast(byte(s, at, false) orelse return false);
        const count = @min(output.len - offset, 4096 - at % 4096);
        // The checked first byte and page boundary bind the complete fragment.
        // The next virtual page requires its own lookup and readable mapping.
        @memcpy(output[offset..][0..count], source[0..count]);
        offset += count;
    }
    return true;
}
// This hint owns no translation or pointer. Every hit checks the current
// authoritative entry and backing extent; a miss scans the unchanged ledger.
// IF=0 keeps that entry/backing stable only through the current channel copy.
fn channelByte(s: *State, address: usize, write: bool, remapped: *bool) ?*u8 {
    if (s.count > s.pages.len) return null;
    const hint = s.channel_page_hint;
    if (hint < s.count and hint < s.backing.len) {
        const page = s.pages[hint];
        if (page.address != 0 and page.flags & 5 == 5 and address >= page.address and address - page.address < 4096) {
            if (write and page.flags & 2 == 0) return null;
            if (@hasDecl(State, "ensurePrivate") and write and page.cow) {
                remapped.* = true;
                s.ensurePrivate(hint);
            }
            return &s.backing[hint][address - page.address];
        }
    }
    for (s.pages[0..s.count], 0..) |p, i| if (p.address != 0 and p.flags & 5 == 5 and address >= p.address and address - p.address < 4096) {
        if (write and p.flags & 2 == 0) return null;
        if (i >= s.backing.len) return null;
        s.channel_page_hint = i;
        if (@hasDecl(State, "ensurePrivate") and write and p.cow) {
            remapped.* = true;
            s.ensurePrivate(i);
        }
        return &s.backing[i][address - p.address];
    };
    return null;
}
const ChannelBuffer = struct { first: []u8, second: []u8, remapped: bool };
// A <=16-byte channel chunk touches at most two pages. Validate both before
// queue effects, preserving requested-count validation even for short transfers.
// IF=0 holds this owner's mappings stable; neither slice leaves this syscall.
fn channelBuffer(s: *State, address: usize, count: usize, write: bool) ?ChannelBuffer {
    std.debug.assert(count > 0 and count <= 16);
    var remapped = false;
    const first: [*]u8 = @ptrCast(channelByte(s, address, write, &remapped) orelse return null);
    const length = @min(count, 4096 - address % 4096);
    var second: []u8 = first[0..0];
    if (length < count) {
        const next: [*]u8 = @ptrCast(channelByte(s, address + length, write, &remapped) orelse return null);
        second = next[0 .. count - length];
    }
    return .{ .first = first[0..length], .second = second, .remapped = remapped };
}
fn copy(s: *State, address: usize, bytes: []const u8) void {
    var offset: usize = 0;
    while (offset < bytes.len) {
        const at = address + offset;
        if (@hasDecl(State, "ensurePrivate") and s.shared()) {
            for (s.pages[0..s.count], 0..) |page, slot| {
                if (page.cow and at >= page.address and at - page.address < 4096) {
                    s.ensurePrivate(slot);
                    break;
                }
            }
        }
        const destination: [*]u8 = @ptrCast(byte(s, at, false) orelse @panic("native copy outside mapping"));
        const count = @min(bytes.len - offset, 4096 - at % 4096);
        // The validated first byte and page boundary bind the whole chunk to
        // one private backing allocation. Inputs never alias this destination.
        @memcpy(destination[0..count], bytes[offset..][0..count]);
        offset += count;
    }
}
fn word(s: *State, address: usize, value: u64) void {
    var b: [8]u8 = undefined;
    std.mem.writeInt(u64, &b, value, .little);
    copy(s, address, &b);
}
fn msr(index: u32, value: u64) void {
    asm volatile ("wrmsr"
        :
        : [lo] "{eax}" (@as(u32, @truncate(value))),
          [hi] "{edx}" (@as(u32, @truncate(value >> 32))),
          [index] "{ecx}" (index),
    );
}
fn select() *const Frame {
    return resumeFrame(false);
}

// A visible peer's status query or FIFO fragment returns to its caller
// without scheduling. Keep the current translations only on those paths
// and only if no writable page split. Wait completions, FS and FP restore
// still run. Faults, switches and cross-kernel exchanges always reload.
fn resumeFrame(same_root: bool) *const Frame {
    refreshWait();
    refreshChannelWaits();
    if (af09_enabled) {
        af09Refresh();
        if (!idle and !states[active].on_child and af09Blocked(active)) rotate();
    }
    if (@hasDecl(@import("build_options"), "native_development_terminal") and @import("build_options").native_development_terminal) {
        if (terminalForegroundChild(active) and states[active].context().signal_mask & 2 == 0 and
            states[active].signal_actions.pending & 2 != 0 and
            (states[active].signal_actions.action(2) catch unreachable) == .default)
        {
            finishForegroundChild(active);
            rotate();
        }
    }
    const s = &states[active];
    if (router_test) {
        RouterHost.root = &s.root;
    } else if (!visible_peer or !same_root or idle) asm volatile ("mov %[p], %%cr3"
        :
        : [p] "r" (phys(&s.root)),
        : .{ .memory = true });
    if (idle) {
        if (router_test) RouterHost.fs = 0 else msr(0xc0000100, 0);
        idle_frame = .{ .rip = @intFromPtr(&idleEntry), .rsp = @intFromPtr(&idle_stack) + idle_stack.len - 8, .cs = 8, .ss = 16, .flags = 0x202 };
        return &idle_frame;
    }
    if (desktop_restart and visible_peer) resumeObservation(s);
    if (router_test) RouterHost.fs = s.context().fs else msr(0xc0000100, s.context().fs);
    if (!@import("build_options").native_skip_fp) {
        if (router_test) RouterHost.fp = s.context().fp else asm volatile ("fxrstor64 (%[p])"
            :
            : [p] "r" (&s.context().fp),
            : .{ .memory = true });
    }
    return &s.context().frame;
}
pub fn start(pbase: u64, vbase: u64, envelope: []const u8, hhdm: u64, map: *const @import("../../limine.zig").MemoryResponse) noreturn {
    const desktop = @hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop;
    // Reject the selected complete composition before reservation or device setup.
    if (installed_profile) require(Partition.payloadMatches(partition_owner.installed.?, envelope));
    if (combined_application_profile) {
        _ = (if (desktop) FsSession.parseDesktop(envelope) else if (installed_profile) FsSession.parseInstalledApplication(envelope) else if (choice_development) FsSession.parseChoiceApplication(envelope) else if (disk_development) FsSession.parseDiskApplication(envelope) else if (cc_development) FsSession.parseCcApplication(envelope) else if (make_development) FsSession.parseMakeApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_move") and @import("build_options").native_rescue_move) FsSession.parseRescueMoveApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_select") and @import("build_options").native_rescue_select) FsSession.parseRescueSelectApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_backup") and @import("build_options").native_rescue_backup) FsSession.parseRescueBackupApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_dirs") and @import("build_options").native_rescue_dirs) FsSession.parseRescueDirsApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_transform") and @import("build_options").native_rescue_transform) FsSession.parseRescueTransformApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_inspect") and @import("build_options").native_rescue_inspect) FsSession.parseRescueInspectApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_names") and @import("build_options").native_rescue_names) FsSession.parseRescueNamesApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_paths") and @import("build_options").native_rescue_paths) FsSession.parseRescuePathsApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set) FsSession.parseRescueSetApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_tr") and @import("build_options").native_rescue_tr) FsSession.parseRescueTrApplication(envelope) else if (development) FsSession.parseDevelopmentApplication(envelope) else if (importEnabled()) FsSession.parseImportApplication(envelope) else if (queryEnabled()) FsSession.parseQueryApplication(envelope) else if (@hasDecl(@import("build_options"), "native_package_mawk") and @import("build_options").native_package_mawk) FsSession.parseMawkApplication(envelope) else if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) FsSession.parseHashApplication(envelope) else if (@hasDecl(@import("build_options"), "native_package_bytecount") and @import("build_options").native_package_bytecount) FsSession.parseBytecountApplication(envelope) else if (combined_operator_note) FsSession.parseOperatorNoteApplication(envelope) else if (@hasDecl(@import("build_options"), "native_zsh_home_redirection") and @import("build_options").native_zsh_home_redirection) FsSession.parseHomeRedirectionApplication(envelope) else if (@hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external) FsSession.parseExternalApplication(envelope) else FsSession.parseApplication(envelope)) catch @panic("invalid filesystem application envelope");
    }
    if (comptime (@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set)) {
        const validate = if (comptime (@hasDecl(@import("build_options"), "native_rescue_move") and @import("build_options").native_rescue_move)) FsQuery.rescueMoveArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_select") and @import("build_options").native_rescue_select)) FsQuery.rescueSelectArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_backup") and @import("build_options").native_rescue_backup)) FsQuery.rescueBackupArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_dirs") and @import("build_options").native_rescue_dirs)) FsQuery.rescueDirsArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_transform") and @import("build_options").native_rescue_transform)) FsQuery.rescueTransformArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_inspect") and @import("build_options").native_rescue_inspect)) FsQuery.rescueInspectArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_names") and @import("build_options").native_rescue_names)) FsQuery.rescueNamesArchive else if (comptime (@hasDecl(@import("build_options"), "native_rescue_paths") and @import("build_options").native_rescue_paths)) FsQuery.rescuePathsArchive else FsQuery.rescueSetArchive;
        _ = validate(@embedFile("native_rescue_set_archive")) catch @panic("invalid rescue set archive");
    }
    require(envelope.len > 40);
    if (loopback or virtio_net) require(std.mem.eql(u8, envelope[0..8], if (firewall_restart) "AENFW002" else if (firewall) "AENFW001" else if (socket_link) "AENPG001" else "AENIN001"));
    if (socket_link) require(!@import("build_options").native_coexist_small_pool and !@import("build_options").native_exec_denial);
    if (mktemp_reader) require(std.mem.eql(u8, envelope[0..8], "AENBD002"));
    const service_block = @import("build_options").native_service_block;
    const service_channel = @import("build_options").native_service_channel;
    const service_magic = if (combined_profile) (if (desktop) FsSession.desktop_magic else if (installed_profile) FsSession.installed_magic else if (choice_development) FsSession.choice_development_magic else if (disk_development) FsSession.disk_development_magic else if (cc_development) FsSession.cc_development_magic else if (make_development) FsSession.make_development_magic else if (development) FsSession.development_magic else if (importEnabled()) FsSession.import_magic else if (queryEnabled()) FsSession.query_magic else if (@hasDecl(@import("build_options"), "native_package_mawk") and @import("build_options").native_package_mawk) FsSession.mawk_magic else if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) FsSession.hash_magic else if (@hasDecl(@import("build_options"), "native_package_bytecount") and @import("build_options").native_package_bytecount) FsSession.bytecount_magic else if (combined_operator_note) FsSession.operator_note_magic else if (combined_application_profile) FsSession.application_magic else if (combined_owner_stack) FsSession.owner_stack_magic else if (combined_owner_data) FsSession.owner_data_magic else if (combined_init) FsSession.init_magic else FsSession.magic) else storageMagic();
    if (service_memory) require(std.mem.eql(u8, envelope[0..8], if (service_channel) service_magic else if (service_block) "AENBD002" else "AENSUP01"));
    const direct_native = std.mem.eql(u8, envelope[0..8], "AENATC01") or
        std.mem.eql(u8, envelope[0..8], "AENSUP01") or
        (service_block and std.mem.eql(u8, envelope[0..8], if (service_channel) service_magic else "AENBD002"));
    if (external_backing) {
        require(direct_native);
        asm volatile ("cli" ::: .{ .memory = true });
    }
    require((combined_profile or std.mem.eql(u8, envelope[0..8], "AENMX004") or std.mem.eql(u8, envelope[0..8], "AENMX005") or std.mem.eql(u8, envelope[0..8], "AENMX006") or std.mem.eql(u8, envelope[0..8], "AENMX007") or std.mem.eql(u8, envelope[0..8], "AENMX008") or std.mem.eql(u8, envelope[0..8], "AENMX009")) == pipeline_capacity);
    if (pipeline_capacity) require(!@import("build_options").native_coexist_small_pool and !@import("build_options").native_exec_denial);
    if (@import("build_options").native_thread_pair) require(@import("build_options").native_threads and @import("build_options").native_memory);
    session_lifecycle = combined_profile or std.mem.eql(u8, envelope[0..8], "AENMX009");
    require(session_lifecycle == @import("build_options").native_session_lifecycle);
    sustained = std.mem.eql(u8, envelope[0..8], "AENSI001");
    require(sustained == @import("build_options").native_init_sustained);
    if (sustained) {
        require(!pipeline_capacity and !@import("build_options").native_memory and !@import("build_options").native_threads and !@import("build_options").native_process_copy and !@import("build_options").native_process_exec and !@import("build_options").native_coexist_small_pool);
        for (&channels) |*channel| channel.sustained = true;
    }
    block_regions = std.mem.eql(u8, envelope[0..8], "AENBD002") or (service_channel and std.mem.eql(u8, envelope[0..8], service_magic));
    if (vm_probe) block_regions = false;
    block_profile = block_regions or std.mem.eql(u8, envelope[0..8], "AENBD001");
    pipeline_session = session_lifecycle or std.mem.eql(u8, envelope[0..8], "AENMX007") or std.mem.eql(u8, envelope[0..8], "AENMX008");
    pipeline_console = session_lifecycle or std.mem.eql(u8, envelope[0..8], "AENMX006") or std.mem.eql(u8, envelope[0..8], "AENMX008");
    connections_console = sustained or std.mem.eql(u8, envelope[0..8], "AENMX003");
    console_relay = std.mem.eql(u8, envelope[0..8], "AENSC003");
    console_handoff = connections_console or console_relay or std.mem.eql(u8, envelope[0..8], "AENSC002");
    console_profile = pipeline_console or console_handoff or std.mem.eql(u8, envelope[0..8], "AENSC001");
    io_profile = std.mem.eql(u8, envelope[0..8], "AENFD001");
    if (go_clock) require(io_profile);
    if (socket_clock) require(std.mem.eql(u8, envelope[0..8], if (x11_probe) X11Probe.magic else "AENMX002"));
    connections_large = x11_probe or pipeline_capacity or connections_console or std.mem.eql(u8, envelope[0..8], "AENMX002");
    connections_profile = connections_large or std.mem.eql(u8, envelope[0..8], "AENMX001");
    program_profile = firewall or connections_profile or std.mem.eql(u8, envelope[0..8], "AENPG001");
    coexist_profile = program_profile or std.mem.eql(u8, envelope[0..8], "AENCO001");
    init_composed = std.mem.eql(u8, envelope[0..8], "AENIN003");
    init_large = init_composed or std.mem.eql(u8, envelope[0..8], "AENIN002");
    init_profile = init_large or console_relay or std.mem.eql(u8, envelope[0..8], "AENIN001");
    file_profile = coexist_profile or init_profile or std.mem.eql(u8, envelope[0..8], "AENFS001");
    channel_profile = service_channel or file_profile or std.mem.eql(u8, envelope[0..8], "AENCH001");
    launch_profile = combined_profile or (!service_channel and channel_profile) or std.mem.eql(u8, envelope[0..8], "AENEX001");
    supervised = block_profile or console_profile or launch_profile or io_profile or std.mem.eql(u8, envelope[0..8], "AENSUP01");
    require(supervised or std.mem.eql(u8, envelope[0..8], "AENATC01"));
    if (@import("build_options").native_image_large or @import("build_options").native_threads)
        require(direct_native);
    if (!launch_profile) require(envelope.len <= service_bytes.len + 4096 + 48);
    const bytes = envelope[40..];
    physical = pbase;
    virtual = vbase;
    if (external_backing) {
        const controls = asm volatile ("mov %%cr4, %[value]"
            : [value] "=r" (-> u64),
        );
        const protection = asm volatile ("mov %%cr0, %[value]"
            : [value] "=r" (-> u64),
        );
        const efer = asm volatile ("rdmsr"
            : [low] "={eax}" (-> u32),
            : [index] "{ecx}" (@as(u32, 0xc0000080)),
            : .{ .edx = true });
        require(controls & ((1 << 12) | (1 << 17) | (1 << 18)) == 0 and protection & (1 << 16) != 0 and efer & (1 << 11) != 0);
        prepareBacking(hhdm, map);
    }
    if (@import("build_options").native_entropy) {
        require(direct_native);
        @import("entropy.zig").initialize(pbase, vbase);
    }
    if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) {
        // Reserve the legacy selector for ABI32, with no device or authority.
        block_closed = true;
        block_base = 0;
        block_count = 0;
        block_rights = 0;
        block_recipient = null;
    }
    // Partition images never attach the ordinary whole-device transport.
    // Only a successful supervisor transfer may start its reserved queue.
    if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) {
        require(block_regions and development);
    } else if (partition_profile) {
        if (installed_profile) {
            require(block_regions and supervisorSlot() == FsRoles.owner_slot and std.mem.eql(u8, envelope[0..8], FsSession.installed_magic));
        } else require(block_regions and supervisorSlot() == 2 and std.mem.eql(u8, envelope[0..8], storageMagic()));
    } else if (disk_development) {
        require(block_regions and make_development and development);
        DiskDevice.initializeWithPackage(pbase, vbase);
    } else if (block_profile) @import("block.zig").initialize(pbase, vbase);
    if (!(@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and !partition_profile and block_regions) {
        block_base = 0;
        block_count = @import("block.zig").sectorCount();
    }
    if (clock_source) @import("clock.zig").initialize(pbase, vbase, hhdm, map) catch @panic("native clock source rejected");
    if (visible_host) visible_prepare(pbase, vbase, peer_code.ptr, peer_code.len, peer_fb, hhdm, map, serial_region);
    @import("protection.zig").tables();
    const cr0 = asm volatile ("mov %%cr0, %[v]"
        : [v] "=r" (-> u64),
    );
    const cr4 = asm volatile ("mov %%cr4, %[v]"
        : [v] "=r" (-> u64),
    );
    require(cr4 & ((1 << 12) | (1 << 17) | (1 << 18)) == 0 and cr0 & (1 << 16) != 0);
    asm volatile ("mov %[v], %%cr0"
        :
        : [v] "r" ((cr0 | 2) & ~@as(u64, 12)),
        : .{ .memory = true });
    asm volatile ("mov %[v], %%cr4"
        :
        : [v] "r" ((cr4 | (1 << 9) | (1 << 10)) & ~@as(u64, 1 << 7)),
        : .{ .memory = true });
    if (supervised) startSupervised(envelope);
    const legacy_image = parseStartup(bytes) catch @panic("invalid native ELF");
    for (states[0..2], 0..) |*s, instance| {
        load(s, bytes, &legacy_image, envelope[8..40], instance);
    }

    // Every active kernel mapping removes writable aliases of both immutable images.
    for (states[0..2]) |*mapping| for (states[0..2]) |*owner| for (owner.pages[0..owner.count], 0..) |page, i| {
        if (page.address != 0 and page.flags & 2 == 0) {
            setBackingAlias(mapping, owner, i, false);
        }
    };
    nativeBackingViews();
    serial.write("NATIVE C: two isolated source-rebuilt musl instances; developer entropy input\n");
    @import("protection.zig").timerStart();
    msr(0xc0000100, 0);
    asm volatile ("fxrstor64 (%[p])"
        :
        : [p] "r" (&states[0].context().fp),
        : .{ .memory = true });
    restore_context(phys(&states[0].root), &states[0].context().frame);
}
fn result(s: *State, value: i64) void {
    s.context().frame.rax = @bitCast(value);
}
pub fn exception(frame: *const Frame) *const Frame {
    if (visible_host and handoff == .peer) {
        if (frame.vector == 32) {
            total_ticks = std.math.add(usize, total_ticks, 1) catch @panic("native clock exhausted");
            if (!interactive) require(total_ticks < native_tick_limit);
        }
        return visible_interrupt(frame);
    }
    // The dedicated idle frame is the only resumable kernel-mode context.
    // Never save its registers over any blocked user frame.
    if (idle and frame.cs == 8 and frame.vector == 32) {
        serial.out(0x20, 0x20);
        idle_ticks = std.math.add(usize, idle_ticks, 1) catch @panic("native idle clock exhausted");
        nativeTick();
        rotate();
        return select();
    }
    if (frame.cs != 0x23) {
        var b: [160]u8 = undefined;
        serial.write(std.fmt.bufPrint(&b, "NATIVE kernel trap vector={d} cs={x} rip={x} error={x}\n", .{ frame.vector, frame.cs, frame.rip, frame.error_code }) catch "trap\n");
        @panic("native kernel trap");
    }
    const s = &states[active];
    s.context().frame = frame.*;
    if (router_test) s.context().fp = RouterHost.fp else asm volatile ("fxsave64 (%[p])"
        :
        : [p] "r" (&s.context().fp),
        : .{ .memory = true });
    if (frame.vector == 32) {
        serial.out(0x20, 0x20);
        s.ticks = std.math.add(usize, s.ticks, 1) catch @panic("native task clock exhausted");
        nativeTick();
        rotate();
        return select();
    }
    if (desktop_profile and frame.vector == 14) {
        const fault = if (router_test) FaultHost.address else asm volatile ("mov %%cr2, %[address]"
            : [address] "=r" (-> usize),
        );
        // select reloads CR3 and resumes at the saved faulting instruction.
        const accepted = desktopPageFault(frame.error_code, fault);
        // The pressure workload writes every application frame. Report
        // physical exhaustion at exec instead of tracing each page.
        if (vm_probe and !(runtime_probe and active == 1 and accepted)) {
            var note: [100]u8 = undefined;
            serial.write(if (accepted and frame.error_code == 7) std.fmt.bufPrint(&note, "NATIVE VM cow slot={d} generation={d} page={x}\n", .{ active, s.generation, fault & ~@as(usize, 4095) }) catch unreachable else if (accepted) std.fmt.bufPrint(&note, "NATIVE VM fault slot={d} page={x}\n", .{ active, fault & ~@as(usize, 4095) }) catch unreachable else std.fmt.bufPrint(&note, "NATIVE VM denied slot={d} address={x}\n", .{ active, fault }) catch unreachable);
        }
        if (accepted) return select();
    }
    if (frame.vector != 129) {
        var b: [128]u8 = undefined;
        if (visible_peer and active == supervisorSlot() and frame.vector == 6 and
            frame.rax == 0x50545946 and frame.rsi <= 1_000_000 and frame.rdx <= 8)
        {
            serial.write(std.fmt.bufPrint(&b, "NATIVE desktop owner error={d} remaining={d} poll_slot={d} ticks={d}\n", .{ @as(i64, @bitCast(frame.rdi)), frame.rsi, frame.rdx, total_ticks }) catch unreachable);
        }
        serial.write(std.fmt.bufPrint(&b, "NATIVE fault vector={d} rip={x} error={x}\n", .{ frame.vector, frame.rip, frame.error_code }) catch "native fault\n");
        return finish(128 + frame.vector, 2);
    }
    if (interactive and frame.rax == 0x2800f and active == supervisorSlot()) {
        if (s.on_child or frame.rdi | frame.rsi | frame.rdx | frame.r10 | frame.r8 | frame.r9 != 0)
            return denyVisible(-13);
        const ns = monotonicRead() catch return denyVisible(-5);
        result(s, std.math.cast(i64, ns) orelse return denyVisible(-75));
        return resumeFrame(visible_peer);
    }
    if (interactive and visible_peer and frame.rax >= 0x2801d and frame.rax <= 0x2801f)
        return recoveryOperation(frame);
    if (visible_host and (frame.rax == Console.operation or frame.rax == role_page or frame.rax == Console.slave))
        return hostOperation(frame);
    if (visible_peer) {
        // Private dispatch observation. Snapshot the same sequence as the
        // ordinary clock observation, with empty request hints in place of
        // ticks. Interrupts stay masked until both fields are captured.
        if (frame.rax == 0x2a000 and frame.rsi == 1) {
            if (active != supervisorSlot() or s.on_child or frame.rdi != 0xe002) return denyVisible(-13);
            if (frame.rdx | frame.r10 | frame.r8 | frame.r9 != 0) return denyVisible(-22);
            result(s, 0);
            dispatchObservation(s);
            return select();
        }
        if (frame.rax == 0x28016) return seatInput(frame);
        if (frame.rax == Console.operation or frame.rax == role_page or frame.rax == Console.master)
            return peerOperation(frame);
        if (frame.rax == 0x24000 and frame.rdi != 0xd001)
            return denyVisible(-13);
    }
    if ((virtio_net or desktop_network_peer) and frame.rax >= 0x2c000 and frame.rax <= 0x2c005) {
        result(s, networkOperation(frame));
        return select();
    }
    if (@import("build_options").native_entropy and frame.rax >= 0x2b000 and frame.rax <= 0x2b001) return entropyOperation(frame);
    if (inventory_profile and (frame.rax == 0x27010 or frame.rax == 0x27011)) {
        result(s, inventoryOperation(frame));
        return select();
    }
    if (metadata_profile and frame.rax >= 0x27020 and frame.rax <= 0x27023) {
        result(s, metadata_owner.call(.{
            .slot = active,
            .generation = s.generation,
            .live = inventory_closed and s.admitted and !s.terminal and !s.on_child,
        }, frame.rax, frame.rdi, frame.rsi, frame.rdx, frame.r10 | frame.r8 | frame.r9, MetadataMemory{ .state = s }, metadataDriver()));
        return select();
    }
    if (claim_profile and frame.rax >= 0x27012 and frame.rax <= 0x27014) {
        const driver = Claim.Driver{ .physical = physical, .virtual = virtual };
        result(s, disk_claim.call(.{
            .slot = active,
            .generation = s.generation,
            .live = inventory_closed and s.admitted and !s.terminal and !s.on_child,
        }, frame.rax, frame.rdi, frame.rsi, frame.rdx, frame.r10 | frame.r8 | frame.r9, driver));
        return select();
    }
    if (block_profile and frame.rax >= 0x27000 and frame.rax <= (if (block_regions) @as(u64, 0x27006) else 0x27004)) return blockOperation(frame);
    if (TtyMode.selectedOperation(console_profile, console_handoff, @import("build_options").native_tty_mode_probe, frame.rax)) return consoleOperation(frame);
    if (ownerEventsEnabled() and frame.rax >= 0x2a000 and frame.rax <= 0x2a002) return sustainedOperation(frame);
    // ABI 8 has no supervisor wait grant. Only the protocol worker may
    // sample ticks, using the same authenticated reader as the IPv4 image.
    if (socket_link and frame.rax >= 0x25000 and frame.rax <= 0x25005) {
        if (active == 1 and frame.rax == 0x25000) return waitOperation(frame);
        result(s, -13);
        return select();
    }
    if (init_profile and frame.rax >= 0x25000 and frame.rax <= 0x25005) return waitOperation(frame);
    // The socket launcher may create, transfer and close channels. It must
    // never inject requests or consume replies before a worker takes over.
    if (socket_link and active == supervisorSlot() and (frame.rax == 0x24001 or frame.rax == 0x24002)) {
        result(s, -13);
        return select();
    }
    if (channel_profile and frame.rax >= 0x24000 and frame.rax <= 0x24004) return channelOperation(frame);
    if (desktop_profile and frame.rax >= 0x2300c and frame.rax <= 0x2300f) return imageOperation(frame);
    if (desktop_profile and frame.rax >= 0x23000 and frame.rax <= 0x2300b and !desktopOperationAllowed(frame)) {
        result(s, -13);
        return select();
    }
    if (desktop_restart and frame.rax == DesktopRestart.operation) return execOperation(frame);
    if (@import("build_options").native_process_exec and connections_profile and frame.rax >= 0x23007 and frame.rax <= 0x23009) return execOperation(frame);
    if (@import("build_options").native_process_copy and connections_profile and frame.rax == 0x23006) return copyOperation(frame);
    if (@import("build_options").native_process_freeze and connections_profile and frame.rax >= 0x23003 and frame.rax <= 0x23005) return freezeOperation(frame);
    if (frame.rax == 0x2300a) return appLaunchOperation(frame);
    if (frame.rax == 0x2300b) return fileExecOperation(frame);
    if (frame.rax == 0x28012) return appClockOperation(frame);
    if (x11_probe and frame.rax == X11Probe.stage_operation) {
        if (active != 0 or !s.admitted or s.terminal or frame.rdi == 0 or frame.rdi > 65535 or
            frame.rsi | frame.rdx | frame.r10 | frame.r8 | frame.r9 != 0 or x11_stages >= X11Probe.stage_limit)
        {
            result(s, -13);
        } else {
            x11_stages += 1;
            var line: [48]u8 = undefined;
            serial.write(std.fmt.bufPrint(&line, "NATIVE desktop stage={d}\n", .{frame.rdi}) catch unreachable);
            result(s, 0);
        }
        return select();
    }
    if (frame.rax == GoClock.read_operation or frame.rax == GoClock.sleep_operation) return developmentClockOperation(frame);
    if (launch_profile and (frame.rax == 0x23000 or (channel_profile and frame.rax == 0x23001) or (file_profile and frame.rax == 0x23002))) return launchOperation(frame);
    if (frame.rax >= 0x22000 and frame.rax <= 0x22003 and @import("build_options").native_memory) return memoryOperation(frame);
    if (io_profile and frame.rax >= 0x21000 and frame.rax <= 0x21002) return streamOperation(frame);
    if (io_profile and (frame.rax == 0x20008 or frame.rax == 0x20009)) return streamControl(frame);
    if (@import("build_options").native_service_channel and frame.rax == 0x20008) return control(frame);
    if (io_profile and frame.rax == 0x10001) {
        result(s, -38);
        return select();
    }
    if (pipeline_session and frame.rax == 0x2000a) return sessionObservation(frame);
    if (supervised and frame.rax >= 0x20000 and frame.rax <= 0x20007) return control(frame);
    if ((threadedSlot(active) or s.shared()) and frame.rax >= 0x28000 and frame.rax <= 0x28011) return threadOperation(frame);
    if (frame.rax == 0x29003) return ttySignalOperation(frame);
    if (frame.rax == 0x29000 or frame.rax == 0x1000f) return signalFrameOperation(frame);
    if (frame.rax == 0x29002) {
        if (@import("build_options").native_tty_signal_probe) {
            result(s, -13);
            return select();
        }
        if (@import("build_options").native_signal_actions) {
            if (connections_profile and !threadedSlot(active)) {
                if (selfSignalOperation(s, frame)) |terminal| return finish(terminal.detail, terminal.kind);
                return select();
            }
        }
        result(s, -38);
        return select();
    }
    if (frame.rax == 0x29001 or (frame.rax == 0x1000d and @import("build_options").native_signal_public)) {
        if (@import("build_options").native_signal_actions) {
            if (connections_profile and !threadedSlot(active)) {
                actionRecordOperation(s, frame);
                return select();
            }
        }
        result(s, -38);
        return select();
    }
    if (frame.rax == 0x10082) {
        if (@import("build_options").native_signal_suspend) {
            if (connections_profile and !threadedSlot(active) and active != supervisorSlot()) {
                suspendOperation(s, frame);
                rotate();
                return select();
            }
        }
        result(s, -38);
        return select();
    }
    switch (frame.rax) {
        0x10000 + 5 => {
            const rc = if (desktop_profile) desktopConsoleStat(active, frame.rdi, frame.rsi) else -38;
            if (desktop_restart and !router_test and active == 1 and manager_restart_pin.used and restart_stat_traces < 3) {
                restart_stat_traces += 1;
                var note: [88]u8 = undefined;
                serial.write(std.fmt.bufPrint(&note, "NATIVE Restart fstat fd={d} result={d}\n", .{ frame.rdi, rc }) catch unreachable);
            }
            result(s, rc);
        },
        0x10000 + 14 => {
            if (!connections_profile or !@import("build_options").native_runner_local) {
                result(s, -38);
            } else if (frame.r10 != 8) {
                result(s, -22);
            } else {
                // Musl's four-argument transport leaves r8/r9 unspecified.
                const prior_mask = s.context().signal_mask;
                changeMask(s, frame.rdi, frame.rsi, frame.rdx);
                if (@import("build_options").native_signal_mask_delivery and !threadedSlot(active)) {
                    if (s.context().frame.rax == 0) _ = deliverPending(s, &s.context().frame, false) catch {
                        s.context().signal_mask = prior_mask;
                        result(s, -5);
                        return select();
                    };
                }
            }
        },
        0x10000 + 110 => {
            // Zero-argument libc call: unused registers have no meaning.
            // In this bounded profile all workers have the fixed direct launcher
            // as parent. Its shutdown cannot leave a running orphan behind.
            if (!connections_profile or (!@import("build_options").native_parent_identity and !@import("build_options").native_process_copy)) {
                result(s, -38);
            } else {
                const parent = supervisorSlot();
                result(s, if (active == parent) 0 else if (@import("build_options").native_process_copy and s.parent_pid != 0) @intCast(s.parent_pid) else @intCast(states[parent].pid(parent)));
            }
        },
        0x10000 + 39 => {
            // Bookkeeping identity only: actual caller slot and nonwrapping lifetime.
            // No PID grants authority; image replacement preserves this identity.
            if (!connections_profile or (!@import("build_options").native_runner_local and !@import("build_options").native_process_copy)) {
                result(s, -38);
            } else {
                result(s, @intCast(s.pid(active)));
            }
        },
        0x1fffe => {
            if (visible_peer and active == supervisorSlot() and !s.on_child and frame.rdi == 0x5831)
                traceFocus(frame.rsi);
            if (desktop_restart and visible_peer and active == supervisorSlot() and !s.on_child) {
                if (frame.rdi == 0x5832) {
                    traceFocus(frame.rsi);
                    restart_observation = true;
                }
                if (frame.rdi == 0x5350) traceSpend(frame.rsi);
            }
            if (desktop_restart and visible_peer and active == supervisorSlot() and !s.on_child and frame.rdi == 0x5254)
                traceRestart(frame.rsi);
            if (desktop_restart and visible_peer and active == 1 and !s.on_child and
                s.admitted and s.ready and !s.frozen and !s.terminal and frame.rdi == 0x4656 and
                manager_progress.accept(manager_restart_pin, visible_epoch, s.generation, s.image_commit.sequence, s.image_commit.pending, frame.rsi))
            {
                var row: [80]u8 = undefined;
                serial.write(std.fmt.bufPrint(&row, "NATIVE FVWM step={d} tick={d}\n", .{ manager_progress.last, total_ticks }) catch unreachable);
            }
            if (desktop_restart and visible_peer and active == supervisorSlot() and !s.on_child and
                visible_epoch == 1 and manager_restart_pin.valid and frame.rdi == 0x5253)
            {
                var row: [160]u8 = undefined;
                if (restart_report.line(frame.rsi, total_ticks, &row)) |line| serial.write(line);
            }
            if (!s.on_child) s.yields = std.math.add(usize, s.yields, 1) catch @panic("native yield counter exhausted");
            result(s, 0);
            rotate();
            return select();
        },
        0x10000 + 158 => { // Native experiment set-FS operation, musl arg translation retained.
            if (frame.rdi != 0x1002 or byte(s, @intCast(frame.rsi), true) == null or
                (s.context().tls_bytes != 0 and (frame.rsi < s.context().tls_base or frame.rsi - s.context().tls_base >= s.context().tls_bytes)))
            {
                result(s, -22);
            } else {
                s.context().fs = frame.rsi;
                result(s, 0);
            }
        },
        0x10000 + 218 => {
            const p: usize = @intCast(frame.rdi);
            if (p > std.math.maxInt(usize) - 4 or byte(s, p, true) == null or byte(s, p + 3, true) == null) {
                result(s, -14);
            } else {
                s.context().clear_tid = p;
                result(s, @intCast(if (s.shared() and s.on_child) s.child().id else if (@import("build_options").native_process_copy and connections_profile and !threadedSlot(active) and !@import("build_options").native_copy_slot_tid)
                    s.pid(active)
                else if (s.on_child and s.child().execution.tls_bytes != 0) s.child().id else active + 1));
            }
        },
        0x10000 + 1 => {
            if (frame.rdi != 1) {
                result(s, -9);
            } else if (@import("build_options").native_no_output) {
                result(s, -13);
            } else if (frame.rdx > 256 or frame.rsi > std.math.maxInt(u64) - frame.rdx) {
                result(s, -14);
            } else {
                const count: usize = @intCast(@min(frame.rdx, 16));
                const output_capacity: usize = if (mktemp_reader and active == 0) 320 else 256;
                var valid = true;
                for (0..count) |i| if (byte(s, @intCast(frame.rsi + i), false) == null) {
                    valid = false;
                };
                if (!valid) {
                    result(s, -14);
                } else if (count > output_capacity - s.output_count) {
                    result(s, -28);
                } else {
                    for (0..count) |i| s.output[s.output_count + i] = byte(s, @intCast(frame.rsi + i), false).?.*;
                    if (@import("build_options").native_service_block and count == 8) {
                        // Uninterpreted numeric observation; output has already
                        // passed the existing authority/pointer/capacity checks.
                        var note: [160]u8 = undefined;
                        serial.write(std.fmt.bufPrint(&note, "NATIVE observation slot={d} generation={d} offset={d} byte={d}\n", .{ active, s.generation, s.output_count, s.output[s.output_count] }) catch unreachable);
                    }
                    const output_offset = s.output_count;
                    s.output_count += count;
                    result(s, @intCast(count));
                    if (af09_enabled) af09Output(frame, output_offset, count);
                }
            }
        },
        0x10000 + 231, 0x10000 + 60 => return finish(frame.rdi, 1),
        else => result(s, -38),
    }
    return select();
}

// Each desktop startup hands the current manager three console streams.
// The epoch stays at one outside the visible restart path. Once the
// client starts a request (including close or replacement), the Owner and
// client table alone know the descriptor mapping. Never infer it from an fd.
fn desktopConsoleStat(slot: usize, fd: u64, address: usize) i64 {
    if (slot != 1) return -38;
    const s = &states[slot];
    if (!s.admitted or s.terminal or !s.ready or s.generation != visible_epoch) return -38;
    // Publication retains the sequence. Only the consumed manager pin
    // permits the replacement to repeat the initial console stat checks.
    const commit = s.image_commit;
    if (commit.sequence != 0 and !(desktop_restart and !s.frozen and commit.sequence == s.freeze_sequence and
        manager_restart_pin.publishedManager(visible_epoch, s.generation, commit.sequence, commit.pending))) return -38;
    const reader = ownedChannel(slot, s.channel_cap) orelse return -38;
    const writer = ownedChannel(slot, s.channel_reply_cap) orelse return -38;
    if (reader == writer or reader.lookup(slot, s.channel_cap) != 0 or writer.lookup(slot, s.channel_reply_cap) != 1 or
        reader.owners[1] != supervisorSlot() or writer.owners[0] != supervisorSlot() or
        reader.stream.sealed or reader.stream.reader_closed or writer.stream.sealed or writer.stream.reader_closed or
        !reader.read_started or reader.stream.count != 0 or writer.write_started) return -38;
    if (fd > 2) return -9;

    // x86_64 musl arch/x86_64/kstat.h. Publish the complete initialized
    // record only after both ends of this at-most-two-page span validate.
    var stat = [_]u8{0} ** 144;
    if (address > std.math.maxInt(usize) - (stat.len - 1) or
        byte(s, address, true) == null or byte(s, address + stat.len - 1, true) == null) return -14;
    std.mem.writeInt(u64, stat[0..8], 3, .little);
    std.mem.writeInt(u64, stat[8..16], 1, .little);
    std.mem.writeInt(u64, stat[16..24], 1, .little);
    std.mem.writeInt(u32, stat[24..28], 0o020600, .little);
    std.mem.writeInt(u32, stat[28..32], 1000, .little);
    std.mem.writeInt(u32, stat[32..36], 1000, .little);
    copy(s, address, &stat);
    return 0;
}

// Synchronous self-upcall only: no asynchronous entry into the command transport.
fn signalFrameOperation(frame: *const Frame) *const Frame {
    const s = &states[active];
    if (!connections_profile or !@import("build_options").native_runner_local or threadedSlot(active)) {
        result(s, -38);
        return select();
    }
    const signals = @import("native_signal.zig");
    const context = s.context();
    // exception() just executed FXSAVE into owner storage. Never use a user
    // payload's mask to decide what FXRSTOR may accept.
    const hardware_mask = std.mem.readInt(u32, context.fp[28..32], .little);
    const mxcsr_mask = if (hardware_mask == 0) @as(u32, 0xffbf) else hardware_mask;
    var candidate: signals.Candidate = undefined;
    if (frame.rax == 0x1000f) {
        signals.readReturnInto(s.pages[0..s.count], s.backing[0..s.count], frame.rsp, mxcsr_mask, &candidate) catch {
            result(s, -22);
            return select();
        };
    } else {
        if (frame.rdx > 31 or frame.r8 | frame.r9 != 0) {
            result(s, -22);
            return select();
        }
        var request: signals.Entry = undefined;
        request.cpu = frame.*;
        request.cpu.rax = 0;
        request.fp = context.fp;
        request.mask = context.signal_mask;
        request.action_mask = frame.r10;
        request.handler = frame.rdi;
        request.restorer = frame.rsi;
        request.signal = @intCast(frame.rdx);
        request.stack_low = 0x08000000;
        request.stack_high = 0x08010000;
        if (@hasDecl(State, "privateSignalStack")) s.privateSignalStack(&request);
        signals.prepareEntryInto(s.pages[0..s.count], s.backing[0..s.count], &request, mxcsr_mask, &candidate) catch {
            result(s, -22);
            return select();
        };
    }
    // IF=0 excludes execution and mapping mutation until the complete validated
    // candidate is published. No other Execution fields are supplied by user data.
    context.frame = candidate.cpu;
    context.fp = candidate.fp;
    context.signal_mask = candidate.mask;
    return select();
}

// Explicit self-post/poll only. IF=0 serializes selection, checked frame copy
// and dequeue; no command-transport or timer return injects a handler here.
fn selfSignalOperation(s: *State, frame: *const Frame) ?@import("native_pending.zig").SignalTerminal {
    const actions = @import("native_pending.zig");
    if (frame.rdi > 31 or frame.rsi | frame.rdx | frame.r10 | frame.r8 | frame.r9 != 0) {
        result(s, -22);
        return null;
    }
    if (frame.rdi != 0) {
        const signal: u8 = @intCast(frame.rdi);
        const action = s.signal_actions.action(signal) catch {
            result(s, -22);
            return null;
        };
        if (action == .default and (actions.defaultEffect(signal) catch unreachable) != .ignore) {
            if (!@import("build_options").native_signal_termination or active == supervisorSlot() or
                (actions.defaultEffect(signal) catch unreachable) != .terminate)
            {
                result(s, -95);
                return null;
            }
        }
        s.signal_actions.post(signal) catch unreachable;
    }
    result(s, 0);
    return deliverPending(s, &s.context().frame, true) catch unreachable;
}

// Legacy automatic callers preserve their result on preparation failure. The
// selected TTY unmask caller instead restores its prior mask and reports EIO.
// Only explicit legacy polls may publish a default terminal.
fn deliverPending(s: *State, frame: *const Frame, explicit: bool) error{DeliveryFailed}!?@import("native_pending.zig").SignalTerminal {
    const actions = @import("native_pending.zig");
    const selected = s.signal_actions.peek(s.context().signal_mask) orelse {
        return null;
    };
    // The default console SIGINT retires at selection after mask restoration.
    if (!explicit and selected.action == .default and selected.signal == 2 and terminalForegroundChild(active)) return null;
    if (!explicit and selected.action != .handler) {
        if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe and selected.signal == 2 and selected.action == .default) return error.DeliveryFailed;
        return null;
    }
    if (selected.action == .default and @import("build_options").native_signal_termination and active != supervisorSlot()) {
        const terminal = actions.defaultTermination(selected.signal) catch {
            if (explicit) result(s, -95);
            return null;
        };
        s.signal_actions.commit(selected.signal) catch unreachable;
        return terminal;
    }
    if (selected.action != .handler) {
        if (explicit) result(s, -95);
        return null;
    }
    const handler = selected.action.handler;
    const signals = @import("native_signal.zig");
    const context = s.context();
    const hardware_mask = std.mem.readInt(u32, context.fp[28..32], .little);
    const request: signals.Entry = .{
        .cpu = frame.*,
        .fp = context.fp,
        .mask = context.signal_mask,
        .action_mask = handler.mask,
        .handler = handler.entry,
        .restorer = handler.restorer,
        .signal = @intCast(selected.signal),
        .stack_low = 0x08000000,
        .stack_high = 0x08010000,
    };
    var candidate: signals.Candidate = undefined;
    if (@hasDecl(State, "privateSignalStack")) s.privateSignalStack(&request);
    signals.prepareEntryInto(s.pages[0..s.count], s.backing[0..s.count], &request, if (hardware_mask == 0) 0xffbf else hardware_mask, &candidate) catch {
        if (!explicit and @hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) return error.DeliveryFailed;
        if (explicit) result(s, -22);
        return null;
    };
    s.signal_actions.commit(selected.signal) catch unreachable;
    context.frame = candidate.cpu;
    context.fp = candidate.fp;
    context.signal_mask = candidate.mask;
    return null;
}

// Opt-in, BSP-only. Trap/selection serialization stays held through frame
// validation, pending dequeue and publication. No user pointer is retained.
fn resumeSuspended(s: *State) void {
    if (!@import("build_options").native_signal_suspend) return;
    const original = s.suspend_mask orelse return;
    const actions = @import("native_pending.zig");
    var selected = s.signal_actions.peek(s.context().signal_mask) orelse return;
    while (selected.action == .ignore or (selected.action == .default and (actions.defaultEffect(selected.signal) catch unreachable) == .ignore)) {
        s.signal_actions.commit(selected.signal) catch unreachable;
        selected = s.signal_actions.peek(s.context().signal_mask) orelse return;
    }
    // This initial handler-only profile preserves unsupported defaults explicitly.
    if (selected.action != .handler) {
        s.context().signal_mask = original;
        s.suspend_mask = null;
        result(s, -95);
        return;
    }
    const handler = selected.action.handler;
    const signals = @import("native_signal.zig");
    const context = s.context();
    var interrupted = context.frame;
    interrupted.rax = @bitCast(@as(i64, -4));
    const request: signals.Entry = .{
        .cpu = interrupted,
        .fp = context.fp,
        .mask = context.signal_mask,
        .action_mask = handler.mask,
        .handler = handler.entry,
        .restorer = handler.restorer,
        .signal = @intCast(selected.signal),
        .stack_low = 0x08000000,
        .stack_high = 0x08010000,
    };
    const mxcsr = std.mem.readInt(u32, context.fp[28..32], .little);
    var candidate: signals.Candidate = undefined;
    if (@hasDecl(State, "privateSignalStack")) s.privateSignalStack(&request);
    signals.prepareSuspendEntryInto(s.pages[0..s.count], s.backing[0..s.count], &request, original, if (mxcsr == 0) 0xffbf else mxcsr, &candidate) catch {
        context.signal_mask = original;
        s.suspend_mask = null;
        result(s, -22);
        return;
    };
    s.signal_actions.commit(selected.signal) catch unreachable;
    context.frame = candidate.cpu;
    context.fp = candidate.fp;
    context.signal_mask = candidate.mask;
    s.suspend_mask = null;
}
fn suspendOperation(s: *State, f: *const Frame) void {
    if (!@import("build_options").native_signal_suspend) return;
    if (f.rsi != 8) {
        result(s, -22);
        return;
    }
    if (f.rdi > std.math.maxInt(u64) - 7) {
        result(s, -14);
        return;
    }
    var raw: [8]u8 = undefined;
    for (&raw, 0..) |*v, i| v.* = (byte(s, f.rdi + i, false) orelse {
        result(s, -14);
        return;
    }).*;
    s.suspend_mask = s.context().signal_mask;
    s.context().signal_mask = std.mem.readInt(u64, &raw, .little) & ~@as(u64, (1 << 8) | (1 << 18));
    resumeSuspended(s);
}
// Only the native copy operation writes this relationship. Its generation is
// revalidated; names and caller-supplied PIDs never select a notification target.
fn notifyParent(child: *const State) void {
    if (!@import("build_options").native_signal_suspend or threadedSlot(active)) return;
    if (child.parent_pid == 0) return;
    for (states[0..workerCount()], 0..) |*parent, slot| {
        if (parent.admitted and !parent.terminal and child.parent_pid == parent.pid(slot)) {
            parent.signal_actions.post(17) catch unreachable;
            return;
        }
    }
}

fn actionRecordOperation(s: *State, f: *const Frame) void {
    const actions = @import("native_pending.zig");
    if (f.rdi > 64 or f.r10 != 8 or (f.rax == 0x29001 and f.r8 | f.r9 != 0)) {
        result(s, -22);
        return;
    }
    const signal: u8 = @intCast(f.rdi);
    const owner = if (@import("build_options").native_signal_actions_shared) &states[0] else s;
    const old = owner.signal_actions.query(signal) catch {
        result(s, -22);
        return;
    };
    var raw: [32]u8 = undefined;
    if (f.rsi != 0) {
        if (f.rsi > std.math.maxInt(usize) - 31) {
            result(s, -14);
            return;
        }
        for (&raw, 0..) |*v, i| v.* = (byte(s, f.rsi + i, false) orelse {
            result(s, -14);
            return;
        }).*;
    }
    if (f.rdx != 0) {
        if (f.rdx > std.math.maxInt(usize) - 31) {
            result(s, -14);
            return;
        }
        for (0..32) |i| if (byte(s, f.rdx + i, true) == null) {
            result(s, -14);
            return;
        };
    }
    if (f.rsi != 0) {
        const next = std.mem.bytesAsValue(actions.Record, &raw).*;
        if (next.entry > 1) {
            for ([_]u64{ next.entry, next.restorer }) |address| {
                var rx = false;
                for (s.pages[0..s.count]) |page| {
                    if (page.address == address & ~@as(u64, 4095) and page.flags & (nx | 7) == 5) rx = true;
                }
                if (!rx) {
                    result(s, -22);
                    return;
                }
            }
        }
        const installed = if (f.rax == 0x1000d)
            owner.signal_actions.installPublicRecord(signal, next)
        else
            owner.signal_actions.installRecord(signal, next);
        _ = installed catch |err| {
            result(s, if (err == error.NotSupported) -95 else -22);
            return;
        };
    }
    // IF=0 serializes all mapping and record changes through publication.
    // Input was snapshotted, so overlapping old-output cannot change next.
    if (f.rdx != 0) for (std.mem.asBytes(&old), 0..) |value, i| {
        byte(s, f.rdx + i, true).?.* = value;
    };
    result(s, 0);
}

// Both caller protocols mutate one context-owned mask. No user pointer is retained.
fn changeMask(s: *State, how: u64, set: u64, old_address: u64) void {
    if (set != 0 and how > 2) {
        result(s, -22);
        return;
    }
    var input: [8]u8 = undefined;
    // Owner executes with IF=0. Snapshot input and validate all output bytes
    // before committing: input/output may overlap or cross a page boundary.
    if (set != 0) {
        if (set > std.math.maxInt(usize) - 7) {
            result(s, -14);
            return;
        }
        if (!readUserBytes(s, set, &input)) {
            result(s, -14);
            return;
        }
    }
    if (old_address != 0) {
        if (old_address > std.math.maxInt(usize) - 7) {
            result(s, -14);
            return;
        }
        // Eight bytes span at most two pages; validate both endpoints before
        // the existing page-fragment write, including overlapping input/output.
        if (byte(s, old_address, true) == null or byte(s, old_address + 7, true) == null) {
            result(s, -14);
            return;
        }
    }
    const old = s.context().signal_mask;
    const next = if (set == 0) old else @import("native_execution.zig").maskAfter(old, how, std.mem.readInt(u64, &input, .little)) catch unreachable;
    if (old_address != 0) word(s, old_address, old);
    s.context().signal_mask = next;
    result(s, 0);
}

fn clearTid(s: *State, context: *Execution) void {
    if (context.clear_tid != 0) {
        for (0..4) |i| (byte(s, context.clear_tid + i, true) orelse @panic("stale clear-tid")).* = 0;
        _ = wakeAddress(s, context.clear_tid);
        context.clear_tid = 0;
    }
}
fn stopContexts(s: *State) void {
    if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) s.tty_signal_owner_generation = null;
    s.app_binding = .{};
    s.channel_wait = .{};
    if (@import("build_options").native_signal_suspend) s.suspend_mask = null;
    s.frozen = false;
    s.execution.wait = .{};
    clearTid(s, &s.execution);
    for (s.childRecords()) |*c| {
        c.execution.wait = .{};
        clearTid(s, &c.execution);
        c.running = false;
    }
    s.on_child = false;
    s.thread_cap = 0;
}

// The independently selected clock has no thread/memory factory or user pointer.
fn developmentClockOperation(f: *const Frame) *const Frame {
    if (@hasDecl(State, "host_router") and State.host_router) @panic("unsupported host fixture operation: developmentClockOperation");
    const s = &states[active];
    if (socket_clock and f.rax != GoClock.read_operation) {
        result(s, -38);
        return select();
    }
    const access = GoClock.authorize(development_clock, active < 2 and active != supervisorSlot(), s.admitted, s.terminal, if (development_clock) s.development_clock_cap else 0, f.rdi);
    if (access != 0) {
        result(s, access);
    } else if (f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0 or
        (f.rax == GoClock.read_operation and f.rsi != 0))
    {
        result(s, -22);
    } else {
        const now = monotonicRead() catch |err| {
            result(s, switch (err) {
                error.Unavailable => -38,
                error.Regression => -5,
                error.Overflow => -75,
            });
            return select();
        };
        if (now > std.math.maxInt(i64)) {
            result(s, -75);
            return select();
        }
        if (f.rax == GoClock.read_operation) {
            result(s, @intCast(now));
        } else {
            const status = GoClock.sleep(&s.context().wait, now, f.rsi);
            result(s, status);
            if (status == 0 and s.context().wait.address != 0) rotate();
        }
    }
    return select();
}

// IF remains clear from pointer validation through TID write and publication.
// The child owns no mappings: all backing and authority stay in this domain.
fn threadOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (!s.admitted or s.terminal or s.thread_cap == 0 or f.rdi != s.thread_cap) {
        result(s, -13);
    } else if (@hasDecl(State, "desktopThread") and s.desktopThread() and (f.rax == 0x28000 or f.rax == 0x28005)) {
        // Only the descriptor with explicit TLS and stack extents is valid here.
        result(s, -95);
    } else if (f.rax == 0x28011) {
        if (!@import("build_options").native_rtc) {
            result(s, -38);
        } else if (f.rsi == 0 or f.rsi % 8 != 0 or f.rdx != 64 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
            result(s, -22);
        } else {
            if (f.rsi > std.math.maxInt(usize) - 63) {
                result(s, -14);
                return select();
            }
            for (0..64) |i| if (byte(s, f.rsi + i, true) == null) {
                result(s, -14);
                return select();
            };
            const rtc_value = @import("rtc.zig").observe() catch |err| {
                result(s, switch (err) {
                    error.Unavailable => -38,
                    error.Busy => -11,
                    error.Regression => -5,
                    error.Overflow => -75,
                });
                return select();
            };
            for (std.mem.asBytes(&rtc_value), 0..) |value, i| byte(s, f.rsi + i, true).?.* = value;
            result(s, 0);
        }
    } else if (f.rax == 0x2800f or f.rax == 0x28010) {
        if (!@import("build_options").native_clock) {
            result(s, -38);
        } else if (f.r8 != 0 or f.r9 != 0 or
            (f.rax == 0x2800f and (f.rsi != 0 or f.rdx != 0 or f.r10 != 0)) or
            (f.rax == 0x28010 and (f.rsi == 0 or f.rsi % 4 != 0 or f.rdx > std.math.maxInt(u32))))
        {
            result(s, -22);
        } else if (f.rax == 0x28010 and (f.rsi > std.math.maxInt(usize) - 4 or
            byte(s, f.rsi, true) == null or byte(s, f.rsi + 3, true) == null))
        {
            result(s, -14);
        } else {
            const now = monotonicRead() catch |err| {
                result(s, switch (err) {
                    error.Unavailable => -38,
                    error.Regression => -5,
                    error.Overflow => -75,
                });
                return select();
            };
            if (f.rax == 0x2800f) {
                result(s, @intCast(now));
            } else {
                var bytes: [4]u8 = undefined;
                for (&bytes, 0..) |*v, i| v.* = byte(s, f.rsi + i, true).?.*;
                const status = s.context().wait.parkAbsolute(f.rsi, std.mem.readInt(u32, &bytes, .little), @intCast(f.rdx), now, f.r10);
                result(s, status);
                s.context().frame.rdx = 0;
                if (status == 0) {
                    if (!quietRoutineWaits()) {
                        var note: [160]u8 = undefined;
                        serial.write(std.fmt.bufPrint(&note, "NATIVE CLOCK park task={d} start={d} deadline={d}\n", .{ active, now, f.r10 }) catch unreachable);
                    }
                    if (@import("build_options").native_clock_skip_wait) {
                        s.context().wait = .{};
                        result(s, -110);
                    } else rotate();
                    return select();
                }
            }
        }
    } else if ((f.rax == 0x2800b or f.rax == 0x2800c or f.rax == 0x2800d or f.rax == 0x2800e) and !@import("build_options").native_thread_pair) {
        result(s, -38);
    } else if (f.rax == 0x2800e) {
        if (f.rsi != 0 or f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
            result(s, -22);
        } else {
            // Boot-local delivered time, not calibrated wall time. IF is clear.
            result(s, tickNanoseconds(total_ticks) catch -75);
        }
    } else if (f.rax == 0x2800d) {
        if (f.rsi == 0 or f.r8 == 0 or f.rsi == f.r8 or f.rsi % 4 != 0 or f.r8 % 4 != 0 or f.rdx > std.math.maxInt(i32) or f.r10 > std.math.maxInt(i32) or f.r9 != 0) {
            result(s, -22);
        } else if (f.rsi > std.math.maxInt(usize) - 4 or f.r8 > std.math.maxInt(usize) - 4 or
            byte(s, f.rsi, true) == null or byte(s, f.rsi + 3, true) == null or
            byte(s, f.r8, true) == null or byte(s, f.r8 + 3, true) == null)
        {
            result(s, -14);
        } else {
            const destination = if (@import("build_options").native_requeue_skip_move) f.rsi else f.r8;
            const contexts = s.contexts();
            result(s, @intCast(@import("native_execution.zig").requeue(contextView(&contexts), f.rsi, destination, total_ticks, monotonicNow(), @intCast(f.rdx), @intCast(f.r10))));
        }
    } else if (f.rax == 0x2800c) {
        if (f.rsi == 0 or f.rsi % 4 != 0 or f.rdx > std.math.maxInt(i32) or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
            result(s, -22);
        } else if (f.rsi > std.math.maxInt(usize) - 4 or byte(s, f.rsi, true) == null or byte(s, f.rsi + 3, true) == null) {
            result(s, -14);
        } else {
            const limit: usize = if (@import("build_options").native_wake_unlimited and f.rdx != 0) std.math.maxInt(usize) else @intCast(f.rdx);
            const contexts = s.contexts();
            result(s, @intCast(@import("native_execution.zig").wake(contextView(&contexts), f.rsi, total_ticks, monotonicNow(), limit)));
        }
    } else if (f.rax == 0x2800a or f.rax == 0x2800b) {
        if (s.on_child and !@import("build_options").native_thread_origin) {
            result(s, -13);
        } else if (f.rsi == 0 or f.rsi > std.math.maxInt(u32) or f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
            result(s, -22);
        } else {
            // Exit stopped execution and handled clear-TID; retire touches no mappings.
            var any = false;
            var found: ?*@import("native_execution.zig").Child = null;
            for (s.childRecords()) |*c| if (c.used) {
                any = true;
                if (c.id == f.rsi) found = c;
            };
            if (found) |c| {
                if (f.rax == 0x2800a) result(s, c.retire(@intCast(f.rsi))) else {
                    result(s, if (c.running) 0 else @as(i64, c.status) + 1);
                    s.context().frame.rdx = @intFromBool(c.execution.wait.address != 0);
                }
            } else result(s, if (any) -9 else -2);
        }
    } else if (f.rax == 0x28009) {
        if (f.r8 != 0 or f.r9 != 0 or (f.rdx != 0 and f.rsi > 2)) {
            result(s, -22);
            return select();
        }
        changeMask(s, f.rsi, f.rdx, f.r10);
    } else if (f.rax == 0x28007) {
        if (f.rsi != 0 or f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
            result(s, -22);
        } else {
            result(s, @intCast(if (s.on_child) s.child().id else if (@hasDecl(State, "desktopTid") and s.desktopThread()) s.pid(active) else active + 1));
        }
    } else if (f.rax == 0x28003 or f.rax == 0x28004 or f.rax == 0x28008) {
        if (f.rsi == 0 or f.rsi % 4 != 0 or f.r8 != 0 or f.r9 != 0 or
            (f.rax == 0x28003 and (f.rdx > std.math.maxInt(u32) or f.r10 == 0 or f.r10 > 100)) or
            (f.rax == 0x28004 and (f.rdx != 0 or f.r10 != 0)) or
            (f.rax == 0x28008 and (f.rdx > std.math.maxInt(u32) or f.r10 != 0)))
        {
            result(s, -22);
            return select();
        }
        if (f.rsi > std.math.maxInt(usize) - 4 or byte(s, f.rsi, true) == null or byte(s, f.rsi + 3, true) == null) {
            result(s, -14);
            return select();
        }
        if (f.rax == 0x28004) {
            result(s, @intCast(wakeAddress(s, f.rsi)));
        } else {
            var bytes: [4]u8 = undefined;
            for (&bytes, 0..) |*v, i| v.* = byte(s, f.rsi + i, true).?.*;
            const value = if (@import("build_options").native_wait_skip_compare) @as(u32, @intCast(f.rdx)) else std.mem.readInt(u32, &bytes, .little);
            const status = if (f.rax == 0x28008)
                s.context().wait.parkIndefinite(f.rsi, value, @intCast(f.rdx), total_ticks)
            else
                s.context().wait.park(f.rsi, value, @intCast(f.rdx), total_ticks, f.r10);
            result(s, status);
            s.context().frame.rdx = 0;
            if (status == 0) rotate();
        }
    } else if (f.rax == 0x28000 or f.rax == 0x28005 or f.rax == 0x28006) {
        if (s.on_child and !@import("build_options").native_thread_origin) {
            result(s, -13);
            return select();
        }
        const app_thread = @hasDecl(State, "desktopThread") and s.desktopThread();
        const available = if (app_thread)
            @import("desktop_threads.zig").available(s.children[0..], s.child_admissions)
        else legacy: {
            if (s.child_admissions >= @import("native_execution.zig").admissionLimit(@import("build_options").native_thread_reuse)) break :legacy null;
            for (s.children, 0..) |c, i| if (!c.used) break :legacy i;
            break :legacy null;
        };
        if (available == null) {
            result(s, -28);
            return select();
        }
        var request = f.*;
        var stack_bytes: u64 = 4096;
        var tls_base: u64 = 0;
        var tls_bytes: u64 = 0;
        var parent_tid: u64 = 0;
        const uses_storage = f.rax == 0x28006;
        var rsp = std.math.add(u64, f.rdx, 4088) catch 0;
        if (f.rax == 0x28005 or uses_storage) {
            if (f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
                result(s, -22);
                return select();
            }
            const descriptor_bytes: usize = if (uses_storage) 96 else 64;
            if (f.rsi > std.math.maxInt(usize) - descriptor_bytes) {
                result(s, -14);
                return select();
            }
            var descriptor: [96]u8 = undefined;
            if (!readUserBytes(s, f.rsi, descriptor[0..descriptor_bytes])) {
                result(s, -14);
                return select();
            }
            if (std.mem.readInt(u32, descriptor[0..4], .little) != 1 or std.mem.readInt(u32, descriptor[4..8], .little) != descriptor_bytes) {
                result(s, -22);
                return select();
            }
            if (uses_storage) {
                tls_base = std.mem.readInt(u64, descriptor[64..72], .little);
                tls_bytes = std.mem.readInt(u64, descriptor[72..80], .little);
                parent_tid = std.mem.readInt(u64, descriptor[80..88], .little);
                if (std.mem.readInt(u64, descriptor[88..96], .little) != 0 or parent_tid == 0 or parent_tid % 4 != 0) {
                    result(s, -22);
                    return select();
                }
            }
            request.rsi = std.mem.readInt(u64, descriptor[8..16], .little);
            request.rdx = std.mem.readInt(u64, descriptor[16..24], .little);
            stack_bytes = std.mem.readInt(u64, descriptor[24..32], .little);
            rsp = std.mem.readInt(u64, descriptor[32..40], .little);
            request.r10 = std.mem.readInt(u64, descriptor[40..48], .little);
            request.r9 = std.mem.readInt(u64, descriptor[48..56], .little);
            request.r8 = std.mem.readInt(u64, descriptor[56..64], .little);
            @import("native_execution.zig").stackRange(request.rdx, stack_bytes, rsp, memory.base, arenaEnd(s)) catch {
                result(s, -22);
                return select();
            };
        }
        const r = &request;
        if (r.rdx % 4096 != 0 or r.r9 % 4 != 0 or r.r9 == 0 or r.r10 == 0) {
            result(s, -22);
            return select();
        }
        if (uses_storage) {
            if (tls_base < memory.base or tls_base > arenaEnd(s) or tls_base % 4096 != 0 or
                tls_bytes == 0 or tls_bytes % 4096 != 0 or tls_bytes > arenaEnd(s) - tls_base or
                r.r10 < tls_base or r.r10 - tls_base >= tls_bytes)
            {
                result(s, -22);
                return select();
            }
        }
        if (app_thread and @import("native_execution.zig").overlaps(r.rdx, stack_bytes, tls_base, tls_bytes)) {
            result(s, -22);
            return select();
        }
        const stack_plan = (if (@hasDecl(State, "threadRange") and app_thread) s.threadRange(r.rdx, stack_bytes, true) else arena.range(s.records(), r.rdx, stack_bytes, 0, 0)) catch {
            result(s, -14);
            return select();
        };
        var stack_slots = stack_plan.rangeSlots(s.records());
        for (0..stack_plan.count) |offset| if (s.pages[if (service_workers) stack_slots.next().? else stack_plan.slot(s.records(), offset)].flags != 7 | nx) {
            result(s, -14);
            return select();
        };
        var entry = false;
        for (s.pages[0..s.count]) |page| {
            if (page.address != 0 and page.flags & (nx | 7) == 5 and r.rsi >= page.address and r.rsi - page.address < 4096) entry = true;
        }
        if (!entry or byte(s, r.r10, true) == null or r.r9 > std.math.maxInt(usize) - 4 or
            byte(s, r.r9, true) == null or byte(s, r.r9 + 3, true) == null)
        {
            result(s, -14);
            return select();
        }
        if (uses_storage) {
            const tls_plan = (if (@hasDecl(State, "threadRange") and app_thread) s.threadRange(tls_base, tls_bytes, false) else arena.range(s.records(), tls_base, tls_bytes, 0, 0)) catch {
                result(s, -14);
                return select();
            };
            var tls_slots = tls_plan.rangeSlots(s.records());
            for (0..tls_plan.count) |offset| if (s.pages[if (service_workers) tls_slots.next().? else tls_plan.slot(s.records(), offset)].flags != 7 | nx) {
                result(s, -14);
                return select();
            };
            if (parent_tid > std.math.maxInt(usize) - 4 or byte(s, parent_tid, true) == null or byte(s, parent_tid + 3, true) == null) {
                result(s, -14);
                return select();
            }
        }
        for (s.children) |other| if (other.running) {
            if (@import("native_execution.zig").overlaps(r.rdx, stack_bytes, other.stack, other.stack_bytes) or
                @import("native_execution.zig").overlaps(r.rdx, stack_bytes, other.execution.tls_base, other.execution.tls_bytes) or
                @import("native_execution.zig").overlaps(tls_base, tls_bytes, other.stack, other.stack_bytes) or
                @import("native_execution.zig").overlaps(tls_base, tls_bytes, other.execution.tls_base, other.execution.tls_bytes))
            {
                result(s, -22);
                return select();
            }
        };
        const c = &s.children[available.?];
        c.* = .{};
        // The free candidate cannot alias the running creator. Under IF=0,
        // capture the actual creator mask before publishing its child.
        if (!@import("build_options").native_mask_skip_inherit) c.execution.signal_mask = s.context().signal_mask;
        c.execution.frame = .{ .rip = r.rsi, .rsp = rsp, .cs = 0x23, .ss = 0x1b, .flags = 0x202, .rdi = r.r8 };
        c.execution.fs = r.r10;
        c.execution.clear_tid = r.r9;
        c.execution.tls_base = tls_base;
        c.execution.tls_bytes = tls_bytes;
        std.mem.writeInt(u16, c.execution.fp[0..2], 0x037f, .little);
        std.mem.writeInt(u32, c.execution.fp[24..28], 0x1f80, .little);
        word(s, c.execution.frame.rsp, 0);
        const ordinal = if (@import("build_options").native_child_same_id) 0 else s.child_admissions;
        const tid = if (@hasDecl(State, "desktopTid") and app_thread) s.desktopTid(ordinal) else @import("native_execution.zig").childIdForProfile(ordinal, active, uses_storage, @import("build_options").native_thread_reuse).?;
        c.id = tid;
        s.child_admissions += 1;
        var tid_bytes: [4]u8 = undefined;
        std.mem.writeInt(u32, &tid_bytes, tid, .little);
        for (tid_bytes, 0..) |v, i| byte(s, (if (uses_storage) parent_tid else r.r9) + i, true).?.* = v;
        c.stack = r.rdx;
        c.stack_bytes = stack_bytes;
        c.used = true;
        c.running = true;
        result(s, tid);
    } else if (f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0 or (f.rax == 0x28002 and f.rsi != 0) or (f.rax == 0x28001 and f.rsi > 255)) {
        result(s, -22);
    } else if (f.rax == 0x28001) {
        if (!s.on_child) {
            result(s, -13);
            return select();
        }
        clearTid(s, &s.child().execution);
        s.child().status = @intCast(f.rsi);
        s.child().running = false;
        s.on_child = false;
        rotate();
    } else {
        result(s, if (s.on_child) -13 else if (!s.children[0].used) -2 else if (s.children[0].running) 0 else @as(i64, s.children[0].status) + 1);
        s.context().frame.rdx = @intFromBool(s.children[0].execution.wait.address != 0);
    }
    return select();
}

// Private v1 boundary observations; no payload, pointer or authority is exposed.
// A completed write of one line observes only the named preceding operation.
fn nativeCleanupTrace(slot: usize, phase: u8) void {
    if (!@import("build_options").native_service_cleanup_trace) return;
    const s = &states[slot];
    var note: [160]u8 = undefined;
    serial.write(std.fmt.bufPrint(&note, "NATIVE CLEANUP v=1 slot={d} generation={d} phase={d} selected={d} pages={d} reclaimed={d}\n", .{ slot, s.generation, phase, active, s.payload().len, reclaimed }) catch unreachable);
}

fn finish(raw_status: u64, kind: u64) *const Frame {
    const status = if (launch_profile and kind == 1) raw_status & 0xff else raw_status;
    if (af09_enabled and af09BeforeExit(status, kind)) {
        rotate();
        return select();
    }
    if (desktop_network_peer and (active == DesktopNet.driver or active == DesktopNet.protocol or active == supervisorSlot())) _ = Net.stop();
    // Loss of the demo's policy owner must quiesce the device before
    // endpoint closure wakes the driver or client. This includes faults.
    if (virtio_net and (active == 0 or active == supervisorSlot() or
        (@import("build_options").native_network_demo and active == 1))) _ = Net.stop();
    if (supervised and active == supervisorSlot()) {
        if (partition_profile) partition_owner.revoke(partitionDriver());
        if (init_profile) closeInit();
        @panic("native supervisor terminated");
    }
    const s = &states[active];
    var note: [100]u8 = undefined;
    serial.write(std.fmt.bufPrint(&note, "NATIVE terminal slot={d} generation={d} kind={d} detail={d}\n", .{ active, s.generation, kind, status }) catch "terminal\n");
    if (installed_probe) {
        // Separate from the terminal record so exit and export timing can
        // be compared without changing the service protocol or its oracle.
        serial.write(std.fmt.bufPrint(&note, "NATIVE desktop exit slot={d} ticks={d}\n", .{ active, total_ticks }) catch unreachable);
    }

    if (channel_profile) closeChannels(active);
    s.status = status;
    s.terminal_kind = kind;
    if (io_profile) {
        s.stream_closed = @splat(true);
        s.input.reader_closed = true;
    }
    s.terminal = true;
    if (visible_peer) retireSeat(active);
    s.revision += 1;
    if (af09_enabled) {
        if (active == 1 and af09.bound) {
            if (kind == 1) af09Row(7, 1, @bitCast(status), 0, 0) else af09Fail(1, -6);
        }
        if (active == 0 and kind == 1) af09Row(21, 0, @bitCast(status), 0, 0);
        af09.cancel(active, s.generation);
    }
    publishSustained();
    if (development_clock) s.development_clock_cap = 0;
    s.memory_cap = 0;
    s.entropy_grant.selector = 0;
    stopContexts(s);
    nativeCleanupTrace(active, 1);
    notifyParent(s);
    if (supervised) {
        const finished_slot = active;
        rotate();
        nativeCleanupTrace(finished_slot, 2);
        return select();
    }
    if (!states[1 - active].terminal) {
        rotate();
        return select();
    }
    if (router_test) @panic("host fixture exhausted runnable tasks");
    var success = true;
    for (states[0..2], 0..) |*state, idx| {
        var b: [128]u8 = undefined;
        serial.write(std.fmt.bufPrint(&b, "NATIVE terminal task={d} status={d} output={d} fs={x} ticks={d}\n", .{ idx, state.status, state.output_count, state.context().fs, state.ticks }) catch "terminal\n");
        success = success and state.status == 0 and state.context().fs != 0 and state.yields == 64 and std.mem.eql(u8, state.output[0..state.output_count], "AETHER MUSL NATIVE PASS\n");
        state.root[0] = 0;
    }
    // Flush both user translations before zeroing and retaining terminal outcome.
    asm volatile ("mov %[v], %%cr3"
        :
        : [v] "r" (phys(&s.root)),
        : .{ .memory = true });
    for (states[0..2]) |*state| {
        // Make kernel-only backing aliases writable again after all user mappings are gone.
        for (0..state.count) |i| {
            setBackingAlias(s, state, i, true);
        }
    }
    asm volatile ("mov %[v], %%cr3"
        :
        : [v] "r" (phys(&s.root)),
        : .{ .memory = true });
    for (states[0..2]) |*state| {
        if (!@import("build_options").native_skip_zero) for (state.payload()) |*page| {
            @memset(page, 0);
        };
        for (state.payload()) |*page| for (page) |value| {
            if (value != 0) @panic("native backing not zeroed");
        };
        state.context().fs = 0;
    }
    msr(0xc0000100, 0);
    require(success);
    if (@import("build_options").native_threads) {
        var idle_note: [64]u8 = undefined;
        serial.write(std.fmt.bufPrint(&idle_note, "NATIVE WAIT idle ticks={d}\n", .{idle_ticks}) catch "idle\n");
    }
    serial.write("AETHER NATIVE C PASS\n");
    serial.halt();
}

fn parseStartup(bytes: []const u8) !elf.Image {
    const image = try elf.parseWithLimits(bytes, if (@import("build_options").native_image_large) elf.large_limits else .{});
    launch.layout(&image) catch @panic("invalid native layout");
    return image;
}

// Cached images and source metadata remain kernel-owned under IF=0. Reject
// capacity/table failures before reset, zeroing, alias edits or publication.
fn imagePreflight(s: *const State, image: *const elf.Image) bool {
    const count = launch.backingPages(image) catch return false;
    if (count > s.pages.len or count > s.backing.len) return false;
    launch.layout(image) catch return false;
    if (combined_application_profile and (FsRoles.process(backingOwner(s)) or (@hasDecl(State, "desktopDomain") and s.shared()))) {
        if (@hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop) {
            // Exec may reuse its own resident frames after detachment.
            if (count > elf.desktop_limits.pages or count > s.available() + s.committed()) return false;
            elf.desktopWindow(image) catch return false;
            return true;
        }
        if (count > elf.application_limits.pages) return false;
        elf.applicationWindow(image) catch return false;
    }
    return true;
}
fn copyPreflight(source: *const State, child: *const State) bool {
    // No child metadata or mappings are published on pool exhaustion.
    if (@hasDecl(State, "shared") and source.shared() and source.committed() > child.available()) return false;
    if (source.pages.len != child.pages.len or source.backing.len != source.pages.len or child.backing.len != child.pages.len or
        source.count > source.pages.len or source.pt_count > source.pts.len or source.pt_count > child.pts.len) return false;
    return true;
}
fn load(s: *State, bytes: []const u8, image: *const elf.Image, entropy: []const u8, instance: usize) void {
    require(imagePreflight(s, image));
    mapKernel(s);
    s.root[0] = phys(&s.pdpt) | 7;
    s.pdpt[0] = phys(&s.pd) | 7;
    // ELF images and the startup stack stay in the first directory.
    for (image.segments[0..image.count]) |segment| {
        require(segment.address + segment.memsz < 0x10000000);
        var a = segment.address & ~@as(usize, 4095);
        const end = (segment.address + segment.memsz + 4095) & ~@as(usize, 4095);
        const flags: u64 = if (segment.flags == 5) 5 else if (segment.flags == 6) 7 | nx else 5 | nx;
        while (a < end) : (a += 4096) addPage(s, a, flags);
        copy(s, segment.address, bytes[segment.offset..][0..segment.filesz]);
    }

    const stack_start: usize = 0x08000000; // Native experiment differs from host proposal.
    for (0..16) |i| addPage(s, stack_start + i * 4096, 7 | nx);
    const data = stack_start + 0xe000;
    copy(s, data, "native-probe\x00check\x00AETHER_PROBE=reference\x00");
    (byte(s, data + 11, true) orelse unreachable).* = @intCast('1' + instance);
    if (@hasDecl(State, "randomize") and s.shared()) {
        s.randomize(data + 128);
    } else copy(s, data + 128, entropy[(if (combined_profile and instance != 0) instance - 1 else instance) * 16 ..][0..16]);
    const rsp = stack_start + 0xc000;
    if (@import("build_options").native_memory and !@import("build_options").native_memory_no_grant)
        s.memory_cap = 0x40000000 | (s.generation << 8) | (instance + 1);
    const words = [_]u64{ 2, data, data + 13, 0, data + 19, 0, 3, image.phdr, 4, 56, 5, image.phnum, 6, 4096, 9, image.entry, 11, 1000, 12, 1000, 13, 1000, 14, 1000, 23, 0, 25, data + 128, 31, data, 0, 0 };
    for (words, 0..) |v, i| word(s, rsp + i * 8, v);
    if (@import("build_options").native_memory) {
        word(s, rsp + (words.len - 2) * 8, 0xa000);
        word(s, rsp + (words.len - 1) * 8, s.memory_cap);
        word(s, rsp + words.len * 8, 0);
        word(s, rsp + (words.len + 1) * 8, 0);
    }
    if (threadedSlot(instance)) {
        s.thread_cap = 0x50000000 | (s.generation << 8) | (instance + 1);
        word(s, rsp + words.len * 8, 0xa001);
        word(s, rsp + (words.len + 1) * 8, s.thread_cap);
        word(s, rsp + (words.len + 2) * 8, 0);
        word(s, rsp + (words.len + 3) * 8, 0);
    }
    if (@import("build_options").native_entropy and (!combined_profile or instance == FsRoles.engine_slot)) {
        s.entropy_grant = .{
            .selector = 0x60000000 | (s.generation << 8) | (instance + 1),
            .refill_tick = if (installed_probe and combined_profile and instance == FsRoles.engine_slot) total_ticks else null,
        };
        word(s, rsp + (words.len + 2) * 8, 0xa002);
        word(s, rsp + (words.len + 3) * 8, s.entropy_grant.selector);
        word(s, rsp + (words.len + 4) * 8, 0);
        word(s, rsp + (words.len + 5) * 8, 0);
    }
    if (@import("build_options").native_service_channel and (!combined_profile or instance == FsRoles.engine_slot)) {
        word(s, rsp + (words.len + 4) * 8, 0xa004);
        word(s, rsp + (words.len + 5) * 8, s.channel_cap);
        word(s, rsp + (words.len + 6) * 8, 0xa005);
        word(s, rsp + (words.len + 7) * 8, s.channel_reply_cap);
        word(s, rsp + (words.len + 8) * 8, 0);
        word(s, rsp + (words.len + 9) * 8, 0);
    }
    // Finalize RELRO and remove writable kernel aliases of immutable user pages.
    const phoff = std.mem.readInt(u64, bytes[32..40], .little);
    for (0..image.phnum) |i| {
        const h = bytes[@intCast(phoff + i * 56)..][0..56];
        if (std.mem.readInt(u32, h[0..4], .little) != 0x6474e552) continue;
        const addr = std.mem.readInt(u64, h[16..24], .little);
        const len = std.mem.readInt(u64, h[40..48], .little);
        for (s.pages[0..s.count]) |*page| if (page.address >= addr & ~@as(u64, 4095) and page.address < addr + len) {
            page.flags = 5 | nx;
        };
    }
    for (s.pages[0..s.count], 0..) |page, i| {
        const d = page.address / (2 * 1024 * 1024);
        for (s.pt_index[0..s.pt_count], 0..) |idx, t| if (idx == d) {
            s.pts[t][page.address / 4096 % 512] = backingFrame(s, i) | page.flags;
        };
        if (page.address != 0 and page.flags & 2 == 0) {
            setBackingAlias(s, s, i, false);
            if (external_backing and backingAliasEntry(s, s, i) & 2 != 0) @panic("native backing immutable alias writable");
        }
    }
    // Supervisor and client receive no heap. The application load window
    // and startup stack are disjoint from this fixed, non-executable span.
    if (x11_probe and instance == 0) {
        require(s.count <= elf.application_limits.pages);
        for (0..X11Probe.heap_pages) |i| addPage(s, X11Probe.heap_base + i * 4096, 7 | nx);
    }
    if (development_clock and instance < 2) s.development_clock_cap = GoClock.token(s.generation, instance);
    s.context().frame = .{ .rip = image.entry, .rsp = rsp, .cs = 0x23, .ss = 0x1b, .flags = 0x202, .r12 = if (development_clock) s.development_clock_cap else 0 };
    std.mem.writeInt(u16, s.context().fp[0..2], 0x037f, .little);
    std.mem.writeInt(u32, s.context().fp[24..28], 0x1f80, .little);
    s.admitted = true;
    if (@import("build_options").native_memory) {
        var budget: [120]u8 = undefined;
        const used = arena.used(s.records());
        serial.write(std.fmt.bufPrint(&budget, "NATIVE MEMORY admitted slot={d} generation={d} used={d} remaining={d}\n", .{ instance, s.generation, used, s.available() }) catch "native memory budget\n");
    }
}

fn rotate() void {
    if (af09_enabled) af09Refresh();
    refreshSustained();
    refreshChannelWaits();
    idle = false;
    const limit: usize = if (supervised) (if (@hasDecl(State, "scheduleLimit")) State.scheduleLimit() else supervisorSlot() + 1) else 2;
    var waiting: ?usize = null;
    for (1..limit + 1) |offset| {
        const candidate = (active + offset) % limit;
        const next = &states[candidate];
        if (!next.admitted or next.terminal or next.frozen) continue;
        if (session_lifecycle and next.channel_wait.endpoint != 0) {
            waiting = candidate;
            continue;
        }
        if (ownerEventsEnabled() and candidate == supervisorSlot() and sustained_events.parked()) {
            waiting = candidate;
            continue;
        }
        if (@import("build_options").native_signal_suspend) {
            resumeSuspended(next);
            if (next.suspend_mask != null) {
                waiting = candidate;
                continue;
            }
        }
        if (@import("native_execution.zig").nextContext(next.childRecords(), if (next.on_child) next.selected_child + 1 else 0, next.execution.wait.address != 0 or storagePrimaryWaiting(next) or (af09_enabled and af09Blocked(candidate)))) |selected| {
            active = candidate;
            next.on_child = selected != 0;
            if (selected != 0) next.selected_child = selected - 1;
            return;
        }
        if (storagePrimaryWaiting(next) or (af09_enabled and af09Blocked(candidate))) waiting = candidate;
        const contexts = next.contexts();
        for (contextView(&contexts)) |context| if (context.wait.address != 0) {
            waiting = candidate;
        };
    }
    if (waiting) |owner| {
        active = owner;
        idle = true;
        return;
    }
    @panic("no native runnable owner");
}

fn aliases(owner: *State, writable: bool) void {
    if (@hasDecl(State, "desktopDomain") and owner.count == 0) return;
    // The external pool is attached to every root once.
    for (states[0..if (@hasDecl(State, "desktopDomain") and @import("build_options").native_desktop) 1 else states.len]) |*mapping| {
        for (owner.pages[0..owner.count], 0..) |page, i| {
            if (page.address == 0 or page.deferred) continue;
            setBackingAlias(mapping, owner, i, writable or page.flags & 2 != 0);
        }
    }
    if (@hasDecl(State, "host_router") and State.host_router) return; // Inspect the entries without loading CR3.
    asm volatile ("mov %[v], %%cr3"
        :
        : [v] "r" (phys(&states[active].root)),
        : .{ .memory = true });
}
fn supervisedEnvelopeValid(envelope: []const u8) bool {
    if (envelope.len < 48) return false;
    const len = std.mem.readInt(u32, envelope[8..12], .little);
    const supervisor_len = std.mem.readInt(u32, envelope[12..16], .little);
    const limit: usize = if (@import("build_options").native_service_activation) 8192 else 4096;
    return len > 0 and len <= service_bytes.len and supervisor_len > 0 and supervisor_len <= limit and envelope.len == 48 + @as(usize, len) + supervisor_len;
}
fn mapOwnerStack(s: *State) void {
    const external = @hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external;
    const import_profile = @hasDecl(@import("build_options"), "native_package_import") and @import("build_options").native_package_import;
    const desktop = @hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop;
    if (desktop) require(combined_application_profile and combined_owner_stack and !external and !import_profile);
    if (external) require(combined_application_profile and combined_owner_stack);
    const pages: usize = if (desktop) FsRoles.desktop_owner_stack_pages else if (import_profile) FsRoles.owner_stack_pages else if (external) FsRoles.zsh_external_owner_stack_pages else if (combined_owner_stack) 2 else 1;
    for (0..pages) |i| {
        if (combined_owner_stack) {
            require(combined_owner_data and s == &states[supervisorSlot()] and s.count < s.backing.len);
            @memset(&s.backing[s.count], 0);
        }
        if (desktop) {
            addPage(s, FsRoles.desktop_owner_stack_base + i * 4096, 7 | nx);
        } else if (import_profile) {
            addPage(s, FsRoles.owner_stack_base + i * 4096, 7 | nx);
        } else if (external) {
            addPage(s, FsRoles.zsh_external_owner_stack_base + i * 4096, 7 | nx);
        } else {
            addPage(s, 0x800000 + i * 4096, 7 | nx);
        }
    }
}
fn mapOwnerData(s: *State) void {
    require(combined_profile and combined_init and combined_owner_data and s == &states[supervisorSlot()]);
    for (0..FsRoles.owner_data_bytes / 4096) |i| {
        require(s.count < s.backing.len);
        @memset(&s.backing[s.count], 0);
        addPage(s, FsRoles.owner_data_base + i * 4096, 7 | nx);
    }
}
fn ownerDataStartup(frame: *Frame) void {
    if (!combined_owner_data) return;
    require(combined_profile and combined_init and frame.rdi == 29);
    frame.rdi = if (combined_owner_stack) 31 else 30;
    if (combined_owner_stack) frame.rsp = 0x802000 - 8;
    frame.r10 = FsRoles.owner_data_base;
    frame.r11 = FsRoles.owner_data_bytes;
    if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) {
        frame.rdi = 32;
        frame.r10 = 0x900000;
        frame.r11 = 32768;
    }
}
fn auditOwnerStack(s: *State, code_pages: usize) void {
    if (!combined_owner_stack) return;
    const external = @hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external;
    const import_profile = @hasDecl(@import("build_options"), "native_package_import") and @import("build_options").native_package_import;
    const desktop = @hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop;
    const pages: usize = if (desktop) FsRoles.desktop_owner_stack_pages else if (import_profile) FsRoles.owner_stack_pages else if (external) FsRoles.zsh_external_owner_stack_pages else 2;
    const base: usize = if (desktop) FsRoles.desktop_owner_stack_base else if (import_profile) FsRoles.owner_stack_base else if (external) FsRoles.zsh_external_owner_stack_base else 0x800000;
    require(s == &states[supervisorSlot()] and s.count == code_pages + pages + 2);
    for (0..pages) |i| {
        const page = s.pages[code_pages + i];
        require(page.address == base + i * 4096 and page.flags == 7 | nx);
        for (s.backing[code_pages + i]) |value| require(value == 0);
    }
    // byte() checks actual mapping membership; no extra authority or mapping.
    require(byte(s, base - 4096, false) == null and byte(s, 0x802000, false) == null);
    require(s.context().frame.rdi == 31 and s.context().frame.rsp == 0x802000 - 8);
}
fn mapBytecountSnapshot(s: *State) void {
    require(combined_application_profile and combined_owner_stack and s == &states[supervisorSlot()]);
    const base = FsRoles.bytecount_snapshot_base;
    const end = base + FsRoles.bytecount_snapshot_bytes;
    require(s.count + FsRoles.bytecount_snapshot_bytes / 4096 <= s.backing.len);
    require(byte(s, base - 4096, false) == null and byte(s, end, false) == null);
    for (0..FsRoles.bytecount_snapshot_bytes / 4096) |i| {
        require(s.count < s.backing.len);
        @memset(&s.backing[s.count], 0);
        addPage(s, base + i * 4096, 7 | nx);
    }
}
fn mapQueryOwner(s: *State, reference: []const u8) void {
    const data = (if (comptime (@hasDecl(@import("build_options"), "native_rescue_move") and @import("build_options").native_rescue_move)) FsQuery.parseRescueMove else if (comptime (@hasDecl(@import("build_options"), "native_rescue_select") and @import("build_options").native_rescue_select)) FsQuery.parseRescueSelect else if (comptime (@hasDecl(@import("build_options"), "native_rescue_backup") and @import("build_options").native_rescue_backup)) FsQuery.parseRescueBackup else if (comptime (@hasDecl(@import("build_options"), "native_rescue_dirs") and @import("build_options").native_rescue_dirs)) FsQuery.parseRescueDirs else if (comptime (@hasDecl(@import("build_options"), "native_rescue_transform") and @import("build_options").native_rescue_transform)) FsQuery.parseRescueTransform else if (comptime (@hasDecl(@import("build_options"), "native_rescue_inspect") and @import("build_options").native_rescue_inspect)) FsQuery.parseRescueInspect else if (comptime (@hasDecl(@import("build_options"), "native_rescue_names") and @import("build_options").native_rescue_names)) FsQuery.parseRescueNames else if (comptime (@hasDecl(@import("build_options"), "native_rescue_paths") and @import("build_options").native_rescue_paths)) FsQuery.parseRescuePaths else if (comptime (@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set)) FsQuery.parseRescueSet else if (comptime (@hasDecl(@import("build_options"), "native_rescue_tr") and @import("build_options").native_rescue_tr)) FsQuery.parseRescueTr else if (choice_development) FsQuery.parseChoiceDevelopment else if (disk_development) FsQuery.parseDiskDevelopment else if (cc_development) FsQuery.parseCcDevelopment else if (make_development) FsQuery.parseMakeDevelopment else if (development) FsQuery.parseDevelopment else FsQuery.parse)(reference) catch @panic("invalid package query reference");
    if (comptime importEnabled()) import_channel_phase = data.phase;
    const query_tools = data.cold() and (!importEnabled() or data.phase != 8);
    const cache_pages = if (query_tools) (data.members[0].length + 4095) / 4096 + (data.members[4].length + 4095) / 4096 else 0;
    var file_bytes: usize = 0;
    if (query_tools) for (data.members, 0..) |member, i| {
        if (i != 0 and i != 4 and (!importEnabled() or i < 11)) file_bytes += member.length;
    };
    require(file_bytes <= (if (importEnabled()) @as(usize, 24) else 16) * 4096);
    const wc_length = if (development) data.members[17].length else 0;
    const pair_length = if (development) data.members[18].length else 0;
    const installed_base: usize = if (make_development) FsQuery.make_cache_base else 0x9c0000;
    const make_length = if (disk_development) FsQuery.make_cache_limit else if (make_development) data.development_members[3].length else 0;
    const installed_pages = if (comptime importEnabled())
        (if (data.phase == 8) (@max(data.members[16].length, wc_length, pair_length, make_length, if (cc_development) data.runner.length else 0) + 4095) / 4096 else 0)
    else
        0;
    const file_pages = (file_bytes + 4095) / 4096;
    const fixed_pages = FsQuery.runtime_bytes / 4096 + 1;
    const disk_pages = if (choice_development) FsQuery.choice_disk_pages else if (disk_development) FsQuery.disk_pages else 0;
    require(s == &states[supervisorSlot()] and s.count + fixed_pages + data.pages() + cache_pages + file_pages + installed_pages + disk_pages <= s.backing.len);
    const bases = [_]usize{ FsQuery.runtime_base, FsQuery.workspace_base, FsQuery.reference_base };
    const counts = [_]usize{ FsQuery.runtime_bytes / 4096, 1, data.pages() };
    for (bases, counts, 0..) |base, pages, region| {
        require(byte(s, base - 4096, false) == null and byte(s, base + pages * 4096, false) == null);
        if ((make_development or (@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools)) and region == 2) {
            // Retain geometry, never a pointer into the boot-only module view.
            make_reference_first = s.count;
            make_reference_length = reference.len;
        }
        for (0..pages) |i| {
            @memset(&s.backing[s.count], 0);
            if (region == 2) {
                const offset = i * 4096;
                const length = @min(4096, reference.len - offset);
                @memcpy(s.backing[s.count][0..length], reference[offset..][0..length]);
            }
            addPage(s, base + i * 4096, (if (region == 2) @as(u64, 5) else 7) | nx);
        }
    }
    if (disk_development) {
        const base = FsQuery.disk_base;
        require(FsQuery.reference_base + (data.pages() + 1) * 4096 <= base);
        require(base + (disk_pages + 1) * 4096 <= 0xac0000);
        require(byte(s, base - 4096, false) == null and byte(s, base + disk_pages * 4096, false) == null);
        const pages: [*]u8 = @ptrCast(&s.backing[s.count]);
        @memset(pages[0 .. disk_pages * 4096], 0);
        const media = pages[0..(if (choice_development) FsQuery.choice_disk_bytes else FsQuery.disk_bytes)];
        if (DiskDevice.readPackage(media)) {
            require(if (choice_development) FsQuery.choiceDiskIndex(media, &@import("build_options").native_development_choice_pins) != null else FsQuery.validDisk(media));
        } else require(std.mem.allEqual(u8, media, 0));
        for (0..disk_pages) |i| addPage(s, base + i * 4096, 5 | nx);
    }
    if (data.cold()) {
        if (comptime importEnabled()) {
            if (development) {
                development_wc_length = wc_length;
                development_pair_length = pair_length;
            }
            import_installed_length = if (data.phase == 8) data.members[16].length else 0;
            if (installed_pages != 0) {
                require(byte(s, installed_base - 4096, false) == null and byte(s, installed_base + installed_pages * 4096, false) == null);
                if (make_development) {
                    require(installed_pages <= FsQuery.make_cache_limit / 4096 and data.pages() <= (if (cc_development) FsQuery.cc_development_maximum_bytes / 4096 else 192));
                    require(byte(s, if (cc_development) FsQuery.reference_base + FsQuery.cc_development_maximum_bytes else 0xac0000, false) == null and byte(s, 0xb50000, false) == null);
                    for (0..64) |i| require(byte(s, 0x9c0000 + i * 4096, false) == null);
                }
                for (0..installed_pages) |i| {
                    @memset(&s.backing[s.count], 0);
                    addPage(s, installed_base + i * 4096, 7 | nx);
                }
            }
        }
        query_cache_lengths = if (query_tools) .{ data.members[0].length, data.members[4].length } else .{ 0, 0 };
        const cache_bases = [_]usize{ FsQuery.cache_bases[0], FsQuery.cache_bases[1], 0x9a0000 };
        const lengths = [_]usize{ query_cache_lengths[0], query_cache_lengths[1], file_bytes };
        for (cache_bases, lengths) |base, length| {
            const pages = (length + 4095) / 4096;
            require(byte(s, base, false) == null and byte(s, base + pages * 4096, false) == null);
            for (0..pages) |i| {
                @memset(&s.backing[s.count], 0);
                addPage(s, base + i * 4096, 7 | nx);
            }
        }
    }
    for (states[0..supervisorSlot()]) |*peer| {
        if (make_development) {
            for (0..(if (cc_development) FsQuery.cc_development_maximum_bytes / 4096 else 192)) |i| require(byte(peer, FsQuery.reference_base + i * 4096, false) == null);
            for (0..80) |i| require(byte(peer, FsQuery.make_cache_base + i * 4096, false) == null);
        }
        for ([_]usize{ FsQuery.runtime_base, FsQuery.workspace_base, FsQuery.reference_base, FsQuery.cache_bases[0], FsQuery.cache_bases[1], 0x9a0000 }) |base|
            require(byte(peer, base, false) == null);
    }
}
fn mapHashOwner(s: *State, reference: []const u8) void {
    const Contract = if (comptime mawkEnabled()) FsMawk else FsHash;
    const data = Contract.parse(reference) catch @panic("invalid hash boot data");
    const fixed_pages = (Contract.runtime_bytes + Contract.workspace_bytes + Contract.snapshot_bytes) / 4096;
    require(combined_application_profile and combined_owner_stack and s == &states[supervisorSlot()]);
    require(s.count + fixed_pages + data.pages() <= s.backing.len);
    const first = s.count;
    const bases = [_]usize{ Contract.runtime_base, Contract.workspace_base, Contract.snapshot_base, Contract.reference_base };
    const counts = [_]usize{ Contract.runtime_bytes / 4096, 1, Contract.snapshot_bytes / 4096, data.pages() };
    for (bases, counts, 0..) |base, pages, region| {
        require(byte(s, base - 4096, false) == null and byte(s, base + pages * 4096, false) == null);
        for (0..pages) |i| {
            @memset(&s.backing[s.count], 0);
            if (region == 3) {
                const offset = i * 4096;
                const length = @min(4096, reference.len - offset);
                @memcpy(s.backing[s.count][0..length], reference[offset..][0..length]);
            }
            addPage(s, base + i * 4096, (if (region == 3) @as(u64, 5) else 7) | nx);
        }
    }
    require(s.count == first + fixed_pages + data.pages());
    for (states[0..supervisorSlot()]) |*peer| {
        for (bases) |base| require(byte(peer, base, false) == null);
    }
}
fn startSupervised(envelope: []const u8) if (router_test) void else noreturn {
    require(envelope.len >= 48);
    var supervisor_code: []const u8 = undefined;
    var hash_reference: []const u8 = &.{};
    if (combined_profile) {
        const bundle = (if (desktop_profile) FsSession.parseDesktop(envelope) else if (installed_profile) FsSession.parseInstalledApplication(envelope) else if (choice_development) FsSession.parseChoiceApplication(envelope) else if (disk_development) FsSession.parseDiskApplication(envelope) else if (cc_development) FsSession.parseCcApplication(envelope) else if (make_development) FsSession.parseMakeApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_move") and @import("build_options").native_rescue_move) FsSession.parseRescueMoveApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_select") and @import("build_options").native_rescue_select) FsSession.parseRescueSelectApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_backup") and @import("build_options").native_rescue_backup) FsSession.parseRescueBackupApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_dirs") and @import("build_options").native_rescue_dirs) FsSession.parseRescueDirsApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_transform") and @import("build_options").native_rescue_transform) FsSession.parseRescueTransformApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_inspect") and @import("build_options").native_rescue_inspect) FsSession.parseRescueInspectApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_names") and @import("build_options").native_rescue_names) FsSession.parseRescueNamesApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_paths") and @import("build_options").native_rescue_paths) FsSession.parseRescuePathsApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set) FsSession.parseRescueSetApplication(envelope) else if (@hasDecl(@import("build_options"), "native_rescue_tr") and @import("build_options").native_rescue_tr) FsSession.parseRescueTrApplication(envelope) else if (development) FsSession.parseDevelopmentApplication(envelope) else if (importEnabled()) FsSession.parseImportApplication(envelope) else if (queryEnabled()) FsSession.parseQueryApplication(envelope) else if (@hasDecl(@import("build_options"), "native_package_mawk") and @import("build_options").native_package_mawk) FsSession.parseMawkApplication(envelope) else if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) FsSession.parseHashApplication(envelope) else if (@hasDecl(@import("build_options"), "native_package_bytecount") and @import("build_options").native_package_bytecount) FsSession.parseBytecountApplication(envelope) else if (combined_operator_note) FsSession.parseOperatorNoteApplication(envelope) else if (@hasDecl(@import("build_options"), "native_zsh_home_redirection") and @import("build_options").native_zsh_home_redirection) FsSession.parseHomeRedirectionApplication(envelope) else if (@hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external) FsSession.parseExternalApplication(envelope) else if (combined_application_profile) FsSession.parseApplication(envelope) else if (combined_owner_stack) FsSession.parseOwnerStack(envelope) else if (combined_owner_data) FsSession.parseOwnerData(envelope) else FsSession.parseProfile(envelope, combined_init)) catch @panic("invalid filesystem SESSION envelope");
        engine_len = bundle.engine.len;
        @memcpy(engine_bytes[0..engine_len], bundle.engine);
        engine_image = parseStartup(engine_bytes[0..engine_len]) catch @panic("invalid filesystem engine ELF");
        @memcpy(&engine_entropy, bundle.engine_entropy);
        service_len = bundle.session.images[0].len;
        second_len = bundle.session.images[1].len;
        third_len = bundle.session.images[2].len;
        @memcpy(service_bytes[0..service_len], bundle.session.images[0]);
        @memcpy(second_bytes[0..second_len], bundle.session.images[1]);
        @memcpy(third_bytes[0..third_len], bundle.session.images[2]);
        service_image = (if (desktop_profile) elf.parseDesktop(service_bytes[0..service_len]) else if (combined_application_profile) elf.parseApplication(service_bytes[0..service_len]) else elf.parse(service_bytes[0..service_len])) catch unreachable;
        second_image = (if (desktop_profile) elf.parseDesktop(second_bytes[0..second_len]) else if (combined_application_profile) elf.parseApplication(second_bytes[0..second_len]) else elf.parse(second_bytes[0..second_len])) catch unreachable;
        third_image = (if (desktop_profile) elf.parseDesktop(third_bytes[0..third_len]) else if (combined_application_profile) elf.parseApplication(third_bytes[0..third_len]) else elf.parse(third_bytes[0..third_len])) catch unreachable;
        @memcpy(bootstrap[0..bundle.session.entropy.len], bundle.session.entropy);
        supervisor_code = bundle.session.supervisor;
        hash_reference = bundle.boot_reference;
    } else if (launch_profile) {
        const bundle = (if (x11_probe) X11Probe.bundle(envelope) else if (firewall_restart) launch.firewallRestartBundle(envelope) else if (firewall) launch.firewallBundle(envelope) else if (pipeline_capacity) launch.pipelineBundle(envelope) else launch.bundle(envelope)) catch @panic("invalid launch envelope");
        service_len = bundle.images[0].len;
        second_len = bundle.images[1].len;
        @memcpy(service_bytes[0..service_len], bundle.images[0]);
        @memcpy(second_bytes[0..second_len], bundle.images[1]);
        service_image = (if (x11_probe) elf.parseApplication(service_bytes[0..service_len]) else elf.parse(service_bytes[0..service_len])) catch @panic("invalid launch ELF");
        second_image = elf.parse(second_bytes[0..second_len]) catch @panic("invalid launch ELF");
        launch.layout(&service_image) catch @panic("invalid launch layout");
        launch.layout(&second_image) catch @panic("invalid launch layout");
        if (program_profile and !x11_probe) {
            third_len = bundle.images[2].len;
            @memcpy(third_bytes[0..third_len], bundle.images[2]);
            third_image = elf.parse(third_bytes[0..third_len]) catch @panic("invalid launch ELF");
            launch.layout(&third_image) catch @panic("invalid launch layout");
        }
        @memcpy(bootstrap[0..bundle.entropy.len], bundle.entropy);
        supervisor_code = bundle.supervisor;
    } else {
        const len = std.mem.readInt(u32, envelope[8..12], .little);
        require(supervisedEnvelopeValid(envelope));
        service_len = len;
        @memcpy(service_bytes[0..len], envelope[48..][0..len]);
        service_image = parseStartup(service_bytes[0..len]) catch @panic("invalid supervised ELF");
        @memcpy(bootstrap[0..32], envelope[16..48]);
        supervisor_code = envelope[48 + @as(usize, len) ..];
    }
    mapSupervisor(supervisor_code, hash_reference);
    if (router_test) return;
    const s = &states[supervisorSlot()];
    serial.write("NATIVE SUPERVISION: sys-init owns launch/retry policy; bounded local grants\n");
    @import("protection.zig").timerStart();
    msr(0xc0000100, 0);
    asm volatile ("fxrstor64 (%[p])"
        :
        : [p] "r" (&s.context().fp),
        : .{ .memory = true });
    restore_context(phys(&s.root), &s.context().frame);
}
fn mapSupervisor(supervisor_code: []const u8, hash_reference: []const u8) void {
    const s = &states[supervisorSlot()];
    // The desktop supervisor owns the shared kernel tables. Other domains
    // attach them on admission in load() or copyOperation(), after reset.
    if (desktop_profile) {
        mapKernel(s);
    } else {
        for (&states) |*state| mapKernel(state);
    }
    s.root[0] = phys(&s.pdpt) | 7;
    s.pdpt[0] = phys(&s.pd) | 7;
    for (0..(supervisor_code.len + 4095) / 4096) |i| addPage(s, 0x400000 + i * 4096, 5);
    mapOwnerStack(s);
    if (!(@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash)) {
        if (combined_owner_data) mapOwnerData(s);
    }
    copy(s, 0x400000, supervisor_code);
    if (init_large and @import("build_options").native_init_large_dirty_tail and supervisor_code.len % 4096 != 0) s.backing[supervisor_code.len / 4096][supervisor_code.len % 4096] = 0xa5;
    s.context().frame = .{ .rip = 0x400000, .rsp = 0x801000 - 8, .cs = 0x23, .ss = 0x1b, .flags = 0x202, .rdi = if (combined_profile) (if (combined_init) 29 else 28) else if (storageLifetime()) 27 else if (@import("build_options").native_service_channel_wait) 26 else if (@import("build_options").native_service_channel) 25 else if (session_lifecycle) 24 else if (sustained) 22 else if (pipeline_session and pipeline_console) 23 else if (pipeline_session) 21 else if (pipeline_console) 20 else if (pipeline_capacity) 19 else if (connections_console) 18 else if (connections_large) 17 else if (init_composed) 16 else if (init_large) 15 else if (block_regions) 14 else if (block_profile) 13 else if (console_relay) 12 else if (console_handoff) 11 else if (console_profile) 10 else if (connections_profile) 9 else if (program_profile) 8 else if (coexist_profile) 7 else if (init_profile) 6 else if (file_profile) 5 else if (channel_profile) 4 else if (launch_profile) 3 else if (io_profile) 2 else 1, .rsi = 0xa001, .rdx = if (block_profile) 0xf101 else if (console_profile and !console_relay and !connections_console and !pipeline_console) 0xf001 else if (launch_profile) 0xc001 else 0, .rcx = if (launch_profile) 0xc002 else 0, .r8 = if (channel_profile) 0xd001 else 0, .r9 = if (storageLifetime()) 0xe002 else if (program_profile) 0xc003 else if (init_profile) 0xe001 else 0 };
    ownerDataStartup(&s.context().frame);
    if (visible_peer) {
        s.context().frame.rdx = 0;
        s.context().frame.rcx = 0;
        s.context().frame.r9 = 0;
    }
    if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) {
        const code_pages = (supervisor_code.len + 4095) / 4096;
        const stack_pages: usize = if (importEnabled()) FsRoles.owner_stack_pages else FsRoles.zsh_external_owner_stack_pages;
        require(s.count == code_pages + stack_pages);
        require(s.context().frame.rdi == 32 and s.context().frame.rsp == 0x802000 - 8);
        if (importEnabled()) {
            require(FsRoles.owner_stack_base + stack_pages * 4096 == FsRoles.owner_stack_top);
            require(byte(s, FsRoles.owner_stack_base - 4096, false) == null and byte(s, FsRoles.owner_stack_top, false) == null);
            for (0..stack_pages) |i| {
                const page = s.pages[code_pages + i];
                require(page.address == FsRoles.owner_stack_base + i * 4096 and page.flags == 7 | nx);
                for (s.backing[code_pages + i]) |value| require(value == 0);
            }
        }
        if (queryEnabled()) mapQueryOwner(s, hash_reference) else mapHashOwner(s, hash_reference);
    } else auditOwnerStack(s, (supervisor_code.len + 4095) / 4096);
    if (@hasDecl(@import("build_options"), "native_package_bytecount") and @import("build_options").native_package_bytecount)
        mapBytecountSnapshot(s);
    std.mem.writeInt(u16, s.context().fp[0..2], 0x037f, .little);
    std.mem.writeInt(u32, s.context().fp[24..28], 0x1f80, .little);
    s.admitted = true;
    active = supervisorSlot();
    // Do not switch CR3 on the bootloader stack. Finalize aliases without a reload.
    for (&states) |*mapping| for (s.pages[0..s.count], 0..) |page, i| {
        if (page.flags & 2 != 0) continue;
        setBackingAlias(mapping, s, i, false);
        if (external_backing and backingAliasEntry(mapping, s, i) & 2 != 0) @panic("native backing immutable alias writable");
    };
    if (init_large or connections_large or @import("build_options").native_service_activation) {
        const code_pages = (supervisor_code.len + 4095) / 4096;
        for (s.pages[0..code_pages], 0..) |page, i| {
            require(page.address == 0x400000 + i * 4096 and page.flags == 5);
            for (&states) |*mapping| require(backingAliasEntry(mapping, s, i) == backingFrame(s, i) | 1 | nx);
        }
        const import_profile = @hasDecl(@import("build_options"), "native_package_import") and @import("build_options").native_package_import;
        const stack_base: usize = if (desktop_profile) FsRoles.desktop_owner_stack_base else if (import_profile) FsRoles.owner_stack_base else if (@hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external) FsRoles.zsh_external_owner_stack_base else 0x800000;
        require(s.pages[code_pages].address == stack_base and s.pages[code_pages].flags == 7 | nx);
        for (supervisor_code.len..code_pages * 4096) |i| if (s.backing[i / 4096][i % 4096] != 0) {
            @panic("native init code tail not zeroed");
        };
    }
    if (init_large) {
        const code_pages = (supervisor_code.len + 4095) / 4096;
        var note: [100]u8 = undefined;
        serial.write(std.fmt.bufPrint(&note, "NATIVE INIT {s} bytes={d} pages={d} mappings=verified\n", .{ if (init_composed) @as([]const u8, "COMPOSED") else "LARGE", supervisor_code.len, code_pages }) catch "init mapping check\n");
    }
    nativeBackingViews();
}
fn handle(slot: usize) u64 {
    if (sustained) return Sustained.identity(.instance, @intCast(slot), @intCast(states[slot].generation)) catch unreachable;
    return 0xb0000000 | (states[slot].generation << 8) | (slot + 1);
}
fn lookup(value: u64) ?usize {
    for (0..workerCount()) |slot| if (slot != supervisorSlot() and states[slot].admitted and value == handle(slot)) return slot;
    return null;
}
fn control(frame: *const Frame) *const Frame {
    const caller = &states[active];
    if (frame.rax == 0x20004 or frame.rax == 0x20005) {
        if (active == supervisorSlot()) {
            result(caller, -13);
        } else if (frame.rax == 0x20004) {
            const first_ready = !caller.ready;
            if (visible_host and first_ready and Console.modeProbe(graphical_roots, active, handle(active), false)) {
                var note: [64]u8 = undefined;
                serial.write(std.fmt.bufPrint(&note, "NATIVE PTY ready slot={d} ticks={d}\n", .{ active, total_ticks }) catch unreachable);
            }
            if (!caller.ready) {
                caller.revision += 1;
                publishSustained();
            }
            caller.ready = true;
            result(caller, 0);
            if (af09_enabled) af09Ready(first_ready);
        } else result(caller, @intCast(caller.generation));
        return select();
    }
    if (active != supervisorSlot()) {
        result(caller, -13);
        return select();
    }
    if (frame.rax == 0x20006) {
        if (router_test) @panic("host fixture cannot halt the system");
        if (runtime_probe) {
            require(frame.rdi == 101 and reclaimed == 2 and staged.size == 0 and frames.free == frames.total and deferred_pages == 0 and frames.duplicates == 0);
            const file = &states[1];
            const app = &states[2];
            for ([_]*State{ file, app }) |worker| {
                require(worker.generation == 1 and worker.terminal_kind == 1 and worker.status == 0);
                for (worker.children) |*c| require(!c.used and !c.running);
            }
            require(file.output_count == 24 and file.output[0] == 150 and file.output[8] == 152 and file.output[16] == 154);
            require(app.child_admissions == 7 and app.output_count == 16 and app.output[0] == 153 and app.output[8] == 151);
            require(caller.output_count == 40);
            for (0..5) |i| require(caller.output[i * 8] == 211 + i);
            for (channels[0..channelCount()]) |*c| require(c.owners[0] == null and c.owners[1] == null);
            for (states[0..workerCount()], 0..) |*worker, i| if (i != supervisorSlot()) require(!worker.admitted);
            serial.write("AETHER DESKTOP RUNTIME PASS\n");
            serial.halt();
        }
        if (vm_probe) {
            const app = &states[1];
            require(frame.rdi == 100 and reclaimed == 10 and staged.size == 0 and frames.free == frames.total and deferred_pages == 0 and frames.duplicates == 0);
            require(app.terminal_kind == 2 and app.status == 142 and app.output_count == (if (frames.total > 43520) @as(usize, 72) else 64));
            const stages = [_]u8{ 101, 102, 103, 104, 105, 107, 109, 110 };
            for (stages, 0..) |stage, i| require(app.output[(i + @as(usize, @intFromBool(i > 0 and frames.total > 43520))) * 8] == stage);
            if (frames.total > 43520) require(app.output[8] == 108);
            for ([_]usize{ 2, 3, 4, 5, 7, 8 }) |i| {
                const child = &states[i];
                require(child.terminal_kind == 1 and child.status == 0);
                if (i == 2) require(child.output_count == 8 and child.output[0] == 141 and child.child_admissions == 3);
                for (child.children) |*c| require(!c.used and !c.running);
            }
            const markers = [_]u8{ 202, 203, 201, 207, 208, 209, 210 };
            require(caller.output_count == markers.len * 8);
            for (markers, 0..) |mark, i| require(caller.output[i * 8] == mark);
            for (channels[0..channelCount()]) |*c| require(c.owners[0] == null and c.owners[1] == null);
            for (states[0..workerCount()], 0..) |*worker, i| if (i != supervisorSlot()) require(!worker.admitted);
            serial.write("AETHER DESKTOP VM PASS\n");
            serial.halt();
        }
        if (lifecycleEnabled()) {
            result(caller, -38);
            return select();
        }
        if (partition_profile) partition_owner.revoke(partitionDriver());
        var b: [100]u8 = undefined;
        if (worker_clock) {
            var clock_note: [160]u8 = undefined;
            serial.write(std.fmt.bufPrint(&clock_note, "NATIVE CLOCK workers scans={d} max_contexts={d} max_ns={d} valid={d}\n", .{ clock_scan_ticks, clock_scan_max_contexts, clock_scan_max_ns, @intFromBool(clock_scan_valid) }) catch unreachable);
        }
        serial.write(std.fmt.bufPrint(&b, "NATIVE supervisor result={d} reclaimed={d}\n", .{ frame.rdi, reclaimed }) catch "supervisor result\n");
        require(!@import("build_options").native_runner_local or connections_profile);
        if (@import("build_options").native_exec_denial) require(connections_profile and states[0].generation == 1 and states[1].generation == 1 and states[2].generation == 2);
        require(frame.rdi == 100);
        if (virtio_net) require(Net.cleaned());
        if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) {
            require(reclaimed == (if (@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) 1 + states[2].generation else 1) and states[0].generation == 0 and block_closed and block_count == 0 and block_rights == 0);
        } else if (partition_profile) {
            require(partition_owner.phase == .closed and reclaimed == 1 and states[0].terminal_kind == 1 and states[0].status == 0);
        } else if (pipeline_session) {
            require(@import("../../native_session_observation.zig").finished(session_observations, session_report_reclaimed, reclaimed));
        } else require(reclaimed == (if (firewall_restart) @as(usize, 10) else if (pipeline_capacity) @as(usize, 15) else if (@import("build_options").native_exec_denial) @as(usize, 4) else if (@import("build_options").native_process_copy) @as(usize, 6) else if (@import("build_options").native_runner_local) (if (@import("build_options").native_runner_files) @as(usize, 6) else 4) else if (x11_probe) @as(usize, 2) else if (connections_profile) @as(usize, 6) else if (program_profile) @as(usize, 5) else if (io_profile) @as(usize, 2) else 3));
        for (states[0..workerCount()], 0..) |*worker, i| if (i != supervisorSlot()) require(!worker.admitted);
        if (channel_profile) for (channels[0..channelCount()]) |*c| {
            require(c.owners[0] == null and c.owners[1] == null);
            for (c.stream.bytes) |value| require(value == 0);
        };
        serial.write(if (block_profile) "AETHER NATIVE BLOCK PASS\n" else if (console_profile) "AETHER NATIVE CONSOLE PASS\n" else if (connections_profile) "AETHER NATIVE CONNECTIONS PASS\n" else if (program_profile) "AETHER NATIVE PROGRAM PASS\n" else if (coexist_profile) "AETHER NATIVE COEXIST PASS\n" else if (init_composed) "AETHER NATIVE INIT COMPOSED PASS\n" else if (init_large) "AETHER NATIVE INIT LARGE PASS\n" else if (init_profile) "AETHER NATIVE INIT PASS\n" else if (file_profile) "AETHER NATIVE FILE SERVICE PASS\n" else if (channel_profile) "AETHER NATIVE CHANNEL PASS\n" else if (launch_profile) "AETHER NATIVE LAUNCH PASS\n" else if (io_profile) "AETHER NATIVE IO PASS\n" else "AETHER NATIVE SUPERVISION PASS\n");
        serial.halt();
    }
    if (frame.rax == 0x20000 or (@import("build_options").native_service_channel and frame.rax == 0x20008)) {
        if (visible_peer) {
            result(caller, -13);
            return select();
        }
        if (@import("build_options").native_service_channel and frame.rax == 0x20000) {
            result(caller, -38);
            return select();
        }
        if (launch_profile and !combined_profile) {
            result(caller, -38);
            return select();
        }
        if (frame.rdi != 0xa001) {
            result(caller, -13);
            return select();
        }
        if (frame.rsi >= workerCount()) {
            result(caller, -22);
            return select();
        }
        const slot: usize = @intCast(frame.rsi);
        if (partition_profile and (slot != 0 or states[0].generation != 0)) {
            result(caller, -13);
            return select();
        }
        if ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) or (combined_profile and slot != FsRoles.engine_slot)) {
            result(caller, -13);
            return select();
        }
        const s = &states[slot];
        if (s.admitted) {
            result(caller, -16);
            return select();
        }
        if (s.generation >= (if (combined_profile) @as(u64, 3) else lifetimeLimit())) {
            result(caller, -28);
            return select();
        }
        if (service_memory and !@import("build_options").native_service_skip_image_budget and (launch.backingPages(if (combined_profile) &engine_image else &service_image) catch unreachable) > s.pages.len) {
            result(caller, -12);
            return select();
        }
        if (@import("build_options").native_service_channel) {
            if (frame.r8 | frame.r9 != 0) {
                result(caller, -22);
                return select();
            }
            if (@import("../../native_channel.zig").connectionPair(channels[(if (combined_profile) channelCount() - 2 else 0)..channelCount()], active, frame.rdx, frame.r10) == null) {
                result(caller, -13);
                return select();
            }
        }
        const generation = s.generation + 1;
        // Prior reclamation removed mappings, flushed aliases and zeroed all backing.
        resetState(s);
        s.generation = generation;
        if (@import("build_options").native_service_channel) {
            // IF=0 and no fallible operation remains. Publish the worker only
            // after both retained endpoint bindings and its auxv are complete.
            const pair = @import("../../native_channel.zig").connectionPair(channels[(if (combined_profile) channelCount() - 2 else 0)..channelCount()], active, frame.rdx, frame.r10).?;
            require(pair.request.transfer(active, frame.rdx, slot));
            require(pair.reply.transfer(active, frame.r10, slot));
            s.channel_cap = frame.rdx;
            s.channel_reply_cap = frame.r10;
        }
        load(s, if (combined_profile) engine_bytes[0..engine_len] else service_bytes[0..service_len], if (combined_profile) &engine_image else &service_image, if (combined_profile) &engine_entropy else &bootstrap, slot);
        // New mappings must also protect every other immutable domain's aliases.
        for (&states) |*owner| aliases(owner, false);
        result(caller, @intCast(handle(slot)));
        if (af09_enabled and slot == 0) af09EngineAdmitted();
        return select();
    }
    const slot = lookup(frame.rdi) orelse {
        result(caller, -9);
        return select();
    };
    const s = &states[slot];
    switch (frame.rax) {
        0x20001 => {
            if (af09_enabled and af09Query(slot)) {
                rotate();
                return select();
            }
            ordinaryQuery(caller, s);
            if (visible_peer) return resumeFrame(true);
        },
        0x20002 => {
            if (!s.terminal) {
                result(caller, -16);
                return select();
            }
            nativeCleanupTrace(slot, 3);
            s.root[0] = 0;
            aliases(s, true); // Current CR3 reload also flushes the detached local domain.
            nativeCleanupTrace(slot, 4);
            if (@hasDecl(State, "shared") and s.shared()) {
                s.releaseImage();
                nativeCleanupTrace(slot, 5);
            } else {
                if (!@import("build_options").native_skip_zero) for (s.payload()) |*page| {
                    @memset(page, 0);
                };
                nativeCleanupTrace(slot, 5);
                // Page alignment/geometry permit a complete word scan with no tail.
                for (s.payload()) |*page| require(std.mem.allEqual(u64, std.mem.bytesAsSlice(u64, page), 0));
            }
            nativeCleanupTrace(slot, 6);
            s.admitted = false;
            s.app_binding = .{};
            if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) s.tty_signal_owner_generation = null;
            // Retired image metadata must not re-protect zeroed backing when a
            // different slot loads before this slot is reused.
            s.count = 0;
            @memset(s.records(), .{});
            if (@import("build_options").native_signal_actions) s.signal_actions.reset();
            s.execution.reset();
            for (s.childRecords()) |*c| c.reset();
            reclaimed += 1;
            publishSustained();
            if (fs_restart and slot == FsRoles.engine_slot) {
                block_retirement.record(.{
                    .generation = s.generation,
                    .ready = s.ready,
                    .normal_exit = s.terminal_kind == 1 and s.status == 0,
                    .reclaimed = !s.admitted,
                    .block_closed = block_closed,
                    .channels_closed = restartChannelsClosed(),
                    .clients_gone = restartClientsGone(),
                });
            }
            nativeCleanupTrace(slot, 7);
            result(caller, 0);
            if (af09_enabled) {
                af09Row(15, slot, 0, 0, 0);
                af09.cancel(slot, s.generation);
            }
        },
        0x20003 => {
            result(caller, if (frame.rsi < s.output_count) s.output[@intCast(frame.rsi)] else -11);
        },
        0x20007 => {
            if (!s.terminal) {
                if (virtio_net and (slot == 0 or (@import("build_options").native_network_demo and slot == 1))) _ = Net.stop();
                if (channel_profile) closeChannels(slot);
                s.terminal = true;
                if (desktop_network_peer and (slot == DesktopNet.driver or slot == DesktopNet.protocol)) _ = Net.stop();
                if (visible_peer) retireSeat(slot);
                s.revision += 1;
                publishSustained();
                if (development_clock) s.development_clock_cap = 0;
                s.memory_cap = 0;
                s.entropy_grant.selector = 0;
                s.status = 143;
                s.terminal_kind = 3;
                if (pipeline_session or x11_probe) {
                    var note: [100]u8 = undefined;
                    serial.write(std.fmt.bufPrint(&note, "NATIVE terminal slot={d} generation={d} kind=3 detail=143\n", .{ slot, s.generation }) catch unreachable);
                }
                if (io_profile) {
                    s.stream_closed = @splat(true);
                    s.input.reader_closed = true;
                }
                stopContexts(s);
                notifyParent(s);
            }
            result(caller, 0);
            if (af09_enabled) {
                af09Row(14, slot, 0, 0, 0);
                af09.cancel(slot, s.generation);
            }
        },
        else => result(caller, -38),
    }
    return select();
}

// BSP interrupt gates keep the checked owner and both mapping fragments
// stable for this call. No caller pointer or physical address crosses the ABI.
fn networkOperation(f: *const Frame) i64 {
    const s = &states[active];
    if (desktop_network_peer) {
        if (active != DesktopNet.driver or s.generation != 1 or visible_epoch != 1 or
            !s.admitted or s.terminal or s.on_child or f.rdi != s.channel_cap or
            !DesktopNet.owns(channels[0..channelCount()], active, s.channel_cap, s.channel_reply_cap)) return -13;
    } else if (active != 0 or f.rdi != s.channel_cap or !networkOwner(0)) return -13;
    if (Net.cleaned()) return -9;
    if (f.r10 | f.r8 | f.r9 != 0) return -22;
    if (f.rax != 0x2c002 and f.rax != 0x2c004) {
        if (f.rsi | f.rdx != 0) return -22;
        return switch (f.rax) {
            0x2c000 => Net.start(physical, virtual),
            0x2c001 => Net.postRx(),
            0x2c003 => Net.pollTx(),
            0x2c005 => Net.stop(),
            else => unreachable,
        };
    }

    var frame: [1514]u8 = undefined;
    if (f.rax == 0x2c002) {
        if (f.rdx < 60 or f.rdx > frame.len) return -22;
        const payload = frame[0..@intCast(f.rdx)];
        if (!readUserBytes(s, @intCast(f.rsi), payload)) return -14;
        return Net.submitTx(payload);
    }
    if (f.rdx != frame.len) return -22;
    const address: usize = @intCast(f.rsi);
    if (address > std.math.maxInt(usize) - (frame.len - 1)) return -14;
    // The receive window is shorter than a page. Check both ends before
    // consuming a completion, including when it straddles a page boundary.
    if (byte(s, address, true) == null or byte(s, address + frame.len - 1, true) == null) return -14;
    const received = Net.pollRx(&frame);
    if (received > 0) copy(s, address, frame[0..@intCast(received)]);
    return received;
}

fn entropyError(s: *State, err: Entropy.Failure) void {
    result(s, switch (err) {
        error.Denied => -13,
        error.Closed => -9,
        error.Invalid => -22,
        error.Exhausted => -28,
    });
}
// IF stays clear through full preflight, DMA, copying and volatile clearing.
fn entropyOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (!s.admitted or s.terminal or (supervised and active == supervisorSlot())) {
        result(s, -13);
        return select();
    }
    s.entropy_grant.check(f.rdi) catch |err| {
        entropyError(s, err);
        return select();
    };
    const closing = f.rax == 0x2b001;
    if (f.r10 | f.r8 | f.r9 != 0 or (closing and f.rsi | f.rdx != 0)) {
        result(s, -22);
    } else if (closing) {
        s.entropy_grant.close(f.rdi) catch unreachable;
        result(s, 0);
    } else if (f.rdx == 0 or f.rdx > Entropy.max_draw) {
        result(s, -22);
    } else if (f.rsi > std.math.maxInt(u64) - f.rdx) {
        result(s, -14);
    } else {
        const count: usize = @intCast(f.rdx);
        for (0..count) |i| if (byte(s, @intCast(f.rsi + i), true) == null) {
            result(s, -14);
            return select();
        };
        const next = s.entropy_grant.afterDraw(f.rdi, count, total_ticks) catch |err| {
            entropyError(s, err);
            return select();
        };
        var buffer: [Entropy.max_draw]u8 = undefined;
        drawEntropy(buffer[0..count]);
        for (buffer[0..count], 0..) |value, i| byte(s, @intCast(f.rsi + i), true).?.* = value;
        @import("entropy.zig").clear(buffer[0..count]);
        if (!@import("build_options").native_entropy_skip_quota) s.entropy_grant = next;
        result(s, @intCast(count));
    }
    return select();
}

// BSP-only copied block transport. IF stays clear through validation and DMA
// completion; user mappings cannot change between validation and copying.
fn partitionDriver() Partition.Driver {
    return .{ .device = .{ .physical = physical, .virtual = virtual, .readonly = partition_readonly, .installed = installed_profile } };
}
fn storageCaller(slot: usize) Claim.Caller {
    const s = &states[slot];
    return .{ .slot = slot, .generation = s.generation, .live = s.admitted and !s.terminal };
}
fn partitionOperation(f: *const Frame) i64 {
    const recipient = if (f.rax == 0x27005) lookup(f.rsi) else null;
    return partition_owner.call(storageCaller(active), if (recipient) |slot| storageCaller(slot) else null, f.rax, f.rdi, f.rsi, f.rdx, f.r10, MetadataMemory{ .state = &states[active] }, partitionDriver());
}
fn blockOperation(f: *const Frame) *const Frame {
    if (@hasDecl(State, "host_router") and State.host_router) @panic("unsupported host fixture operation: blockOperation");
    const s = &states[active];
    if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) {
        result(s, -9);
        return select();
    }
    if (partition_profile) {
        result(s, partitionOperation(f));
        return select();
    }
    const owns = if (block_recipient) |owner|
        active == owner.slot and s.admitted and !s.terminal and s.generation == owner.generation
    else
        active == supervisorSlot();
    // This exception permits delegation only. The supervisor never regains IO.
    const redelegating = fs_restart and active == supervisorSlot() and
        block_recipient != null and f.rax == 0x27005;
    if ((!owns and !redelegating) or f.rdi != 0xf101) {
        result(s, -13);
    } else if (block_closed and !redelegating) {
        result(s, -9);
    } else if (f.rax == 0x27006) {
        if (f.rdx != 32 or f.r10 != 0) {
            result(s, -22);
        } else if (f.rsi > std.math.maxInt(u64) - 32) {
            result(s, -14);
        } else {
            for (0..32) |i| if (byte(s, @intCast(f.rsi + i), true) == null) {
                result(s, -14);
                return select();
            };
            var info: [32]u8 = @splat(0);
            std.mem.writeInt(u64, info[0..8], 512, .little);
            std.mem.writeInt(u64, info[8..16], block_count, .little);
            std.mem.writeInt(u64, info[16..24], block_rights, .little);
            for (info, 0..) |value, i| byte(s, @intCast(f.rsi + i), true).?.* = value;
            result(s, 0);
        }
    } else if (f.rax == 0x27005) {
        if (active != supervisorSlot()) {
            result(s, -13);
        } else if (f.r10 != 24) {
            result(s, -22);
        } else if (f.rdx > std.math.maxInt(u64) - 24) {
            result(s, -14);
        } else {
            var record: [24]u8 = undefined;
            for (&record, 0..) |*value, i| {
                const p = byte(s, @intCast(f.rdx + i), false) orelse {
                    result(s, -14);
                    return select();
                };
                value.* = p.*;
            }
            const region_start = std.mem.readInt(u64, record[0..8], .little);
            const count = std.mem.readInt(u64, record[8..16], .little);
            const rights = std.mem.readInt(u64, record[16..24], .little);
            if (redelegating) {
                const slot = lookup(f.rsi) orelse {
                    result(s, -9);
                    return select();
                };
                const previous = block_recipient.?;
                if (!block_retirement.permits(.{
                    .previous_slot = previous.slot,
                    .previous_generation = previous.generation,
                    .slot = slot,
                    .generation = states[slot].generation,
                    .live = states[slot].admitted and !states[slot].terminal,
                    .clients_gone = restartClientsGone(),
                    .block_closed = block_closed,
                    .current = .{ block_base, block_count, block_rights },
                    .requested = .{ region_start, count, rights },
                })) {
                    result(s, -13);
                    return select();
                }
                block_retirement = .{};
                block_closed = false;
                block_recipient = .{ .slot = slot, .generation = states[slot].generation };
                result(s, 0);
                return select();
            }
            if (fs_restart and (region_start != 8 or count != 2097152 or rights != 7 or
                (lookup(f.rsi) orelse workerCount()) != FsRoles.engine_slot or states[FsRoles.engine_slot].generation != 1))
            {
                result(s, -13);
                return select();
            }
            if (count == 0 or region_start >= block_count or count > block_count - region_start or rights == 0 or rights & ~block_rights != 0) {
                result(s, -22);
            } else if (lookup(f.rsi)) |slot| {
                if (combined_profile and slot != FsRoles.engine_slot) {
                    result(s, -13);
                } else if (states[slot].terminal) {
                    result(s, -9);
                } else {
                    block_base += region_start;
                    block_count = count;
                    block_rights = rights;
                    block_recipient = .{ .slot = slot, .generation = states[slot].generation };
                    result(s, 0);
                }
            } else result(s, -9);
        }
    } else if (f.rax == 0x27003) {
        if (fs_restart or active != supervisorSlot()) {
            result(s, -13);
        } else if (f.rdx == 0 or f.rdx & ~block_rights != 0 or f.r10 != 0) {
            result(s, -22);
        } else if (lookup(f.rsi)) |slot| {
            if (combined_profile and slot != FsRoles.engine_slot) {
                result(s, -13);
            } else if (states[slot].terminal) {
                result(s, -9);
            } else {
                block_recipient = .{ .slot = slot, .generation = states[slot].generation };
                block_rights = f.rdx;
                result(s, 0);
            }
        } else result(s, -9);
    } else if (f.rax == 0x27004) {
        if (f.rsi != 0 or f.rdx != 0 or f.r10 != 0) {
            result(s, -22);
        } else {
            block_closed = true;
            result(s, 0);
        }
    } else {
        const right: u64 = if (f.rax == 0x27000) 1 else if (f.rax == 0x27001) 2 else 4;
        if (block_rights & right == 0) {
            result(s, -13);
        } else if (f.rax == 0x27002) {
            if (f.rsi != 0 or f.rdx != 0 or f.r10 != 0) {
                result(s, -22);
            } else {
                @import("block.zig").flush();
                result(s, 0);
            }
        } else if (f.rsi >= block_count or f.r10 != 512) {
            result(s, -22);
        } else if (f.rdx > std.math.maxInt(u64) - 512) {
            result(s, -14);
        } else {
            const reading = f.rax == 0x27000;
            // IF stays clear: validation, copying and synchronous completion cannot
            // overlap a user unmap, stop or task replacement on this BSP profile.
            // A sector spans at most two pages. Validate both before effects;
            // IF=0 pins each owner-local backing borrow until this call returns.
            var fragments: [2][]u8 = undefined;
            var fragment_count: usize = 0;
            var offset: usize = 0;
            while (offset < 512) {
                const address: usize = @intCast(f.rdx + offset);
                const first = byte(s, address, reading) orelse {
                    result(s, -14);
                    return select();
                };
                const count = @min(512 - offset, 4096 - address % 4096);
                const pointer: [*]u8 = @ptrCast(first);
                fragments[fragment_count] = pointer[0..count];
                fragment_count += 1;
                offset += count;
            }
            var buffer: [512]u8 = undefined;
            if (reading) @import("block.zig").readSector(block_base + f.rsi, &buffer) catch unreachable;
            offset = 0;
            for (fragments[0..fragment_count]) |fragment| {
                if (reading) @memcpy(fragment, buffer[offset..][0..fragment.len]) else @memcpy(buffer[offset..][0..fragment.len], fragment);
                offset += fragment.len;
            }
            if (!reading) @import("block.zig").writeSector(block_base + f.rsi, &buffer) catch unreachable;
            result(s, 512);
        }
    }
    return select();
}

fn metadataDriver() Metadata.Driver {
    return .{ .physical = physical, .virtual = virtual, .readonly = metadata_owner.readOnlyInspection() };
}

const MetadataMemory = struct {
    state: *State,

    pub fn read(self: MetadataMemory, address: usize, output: []u8) bool {
        return readUserBytes(self.state, address, output);
    }

    pub fn writable(self: MetadataMemory, address: usize, count: usize) bool {
        if (address > std.math.maxInt(usize) - count) return false;
        var offset: usize = 0;
        while (offset < count) {
            const at = address + offset;
            _ = byte(self.state, at, true) orelse return false;
            offset += @min(count - offset, 4096 - at % 4096);
        }
        return true;
    }

    pub fn publish(self: MetadataMemory, address: usize, bytes: []const u8) void {
        // IF=0 keeps all preflighted pages stable across the synchronous read.
        copy(self.state, address, bytes);
    }

    pub fn matches(self: MetadataMemory, address: usize, bytes: []const u8) bool {
        if (address > std.math.maxInt(usize) - bytes.len) return false;
        for (bytes, 0..) |v, i| {
            const source = byte(self.state, address + i, false) orelse return false;
            if (source.* != v) return false;
        }
        return true;
    }
};

fn inventoryOperation(f: *const Frame) i64 {
    const Inventory = @import("storage_inventory.zig");
    if (!sustained or active != supervisorSlot() or f.rdi != 0xf102) return -13;
    if (inventory_closed) return -9;
    if (f.r10 != 0 or f.r8 != 0 or f.r9 != 0) return -22;
    if (f.rax == 0x27011) {
        if (f.rsi != 0 or f.rdx != 0) return -22;
        inventory_closed = true;
        return 0;
    }
    if (f.rdx != Inventory.size) return -22;
    if (f.rsi > std.math.maxInt(usize) - (Inventory.size - 1)) return -14;
    // IF=0 keeps both pages stable. Never expose a partial observation.
    const s = &states[active];
    for (0..Inventory.size) |i| _ = byte(s, f.rsi + i, true) orelse return -14;
    const discovery = Inventory.read() orelse return -5;
    if (claim_profile) disk_claim.reviewed = discovery;
    if (metadata_profile) metadata_owner.reviewed = discovery;
    for (discovery.snapshot, 0..) |value, i| byte(s, f.rsi + i, true).?.* = value;
    return Inventory.size;
}

fn consoleOperation(f: *const Frame) *const Frame {
    if (@hasDecl(State, "host_router") and State.host_router) @panic("unsupported host fixture operation: consoleOperation");
    const s = &states[active];
    const owns = if (console_recipient) |owner|
        active == owner.slot and s.admitted and !s.terminal and s.generation == owner.generation
    else
        active == supervisorSlot();
    if (f.rax == 0x26004) {
        result(s, TtyMode.query(.{
            .selected = @import("build_options").native_tty_mode_probe,
            .owns = owns,
            .closed = console_closed,
            .grant = f.rdi,
            .arguments = .{ f.rsi, f.rdx, f.r10, f.r8, f.r9 },
        }, serial));
    } else if (lifecycleEnabled() and (f.r10 != 0 or f.r8 != 0 or f.r9 != 0 or (f.rax == 0x26002 and (f.rsi != 0 or f.rdx != 0)))) {
        result(s, -22);
    } else if (!owns or f.rdi != 0xf001) {
        result(s, -13);
    } else if (console_closed) {
        result(s, -9);
    } else if (f.rax == 0x26003) {
        if (lifecycleEnabled() or active != supervisorSlot()) {
            result(s, -13);
        } else if (f.rdx != 0) {
            result(s, -22);
        } else if (lookup(f.rsi)) |slot| {
            if (states[slot].terminal) {
                result(s, -9);
            } else {
                console_recipient = .{ .slot = slot, .generation = states[slot].generation };
                result(s, 0);
            }
        } else {
            result(s, -9);
        }
    } else if (f.rax == 0x26002) {
        console_closed = true;
        result(s, 0);
    } else if (f.rdx > 256 or f.rsi > std.math.maxInt(u64) - f.rdx) {
        result(s, -14);
    } else {
        const reading = f.rax == 0x26000;
        const count: usize = @intCast(@min(f.rdx, 16));
        for (0..count) |i| if (byte(s, @intCast(f.rsi + i), reading) == null) {
            result(s, -14);
            return select();
        };
        var used: usize = 0;
        var failure: i64 = -11;
        while (used < count) : (used += 1) {
            const p = byte(s, @intCast(f.rsi + used), reading).?;
            if (reading) {
                const value = serial.readByte() catch {
                    failure = -5;
                    break;
                };
                p.* = value orelse break;
            } else if (!serial.writeByte(p.*)) break;
        }
        result(s, if (used > 0 or count == 0) @intCast(used) else failure);
    }
    return select();
}

fn streamOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (active == supervisorSlot() or f.rdi > 2) {
        result(s, -13);
        return select();
    }
    const id: usize = @intCast(f.rdi);
    if (s.stream_closed[id]) {
        result(s, -9);
        return select();
    }
    if (f.rax == 0x21002) {
        s.stream_closed[id] = true;
        if (id == 0) s.input.reader_closed = true;
        result(s, 0);
        return select();
    }
    const reading = f.rax == 0x21000;
    if ((reading and id != 0) or (!reading and id == 0)) {
        result(s, -9);
        return select();
    }
    if (!reading and @import("build_options").native_no_output) {
        result(s, -13);
        return select();
    }
    if (f.rdx > 256 or f.rsi > std.math.maxInt(u64) - f.rdx) {
        result(s, -14);
        return select();
    }
    const count: usize = @intCast(@min(f.rdx, if (reading) @as(u64, 4) else 16));
    for (0..count) |i| if (byte(s, @intCast(f.rsi + i), reading) == null) {
        result(s, -14);
        return select();
    };
    if (count == 0) {
        result(s, 0);
        return select();
    }
    if (reading) {
        if (s.input.count == 0) {
            result(s, if (s.input.sealed) 0 else -11);
            return select();
        }
        const amount = @min(count, s.input.count);
        for (0..amount) |i| byte(s, @intCast(f.rsi + i), true).?.* = @intCast(s.input.pop());
        result(s, @intCast(amount));
    } else {
        const buffer = if (id == 1) &s.output else &s.errors;
        const used = if (id == 1) &s.output_count else &s.errors_count;
        if (count > buffer.len - used.*) {
            result(s, -11);
            return select();
        }
        for (0..count) |i| buffer[used.* + i] = byte(s, @intCast(f.rsi + i), false).?.*;
        used.* += count;
        result(s, @intCast(count));
    }
    return select();
}
fn streamControl(f: *const Frame) *const Frame {
    const caller = &states[active];
    if (active != supervisorSlot()) {
        result(caller, -13);
        return select();
    }
    const slot = lookup(f.rdi) orelse {
        result(caller, -9);
        return select();
    };
    const s = &states[slot];
    if (f.rax == 0x20008) {
        if (f.rsi > 256) result(caller, -22) else if (s.input.reader_closed or s.terminal) result(caller, -32) else if (f.rsi == 256) {
            s.input.sealed = true;
            result(caller, 0);
        } else result(caller, s.input.push(@intCast(f.rsi)));
    } else {
        const id = f.rsi >> 32;
        const offset: usize = @intCast(f.rsi & 0xffffffff);
        if (id != 1 and id != 2) {
            result(caller, -22);
            return select();
        }
        const buffer = if (id == 1) &s.output else &s.errors;
        const used = if (id == 1) s.output_count else s.errors_count;
        result(caller, if (offset < used) buffer[offset] else if (s.stream_closed[@intCast(id)]) 256 else -11);
    }
    return select();
}

// The interrupt gate keeps IF clear; this BSP-only transaction cannot be
// preempted by a user task, supervisor stop, or timer. Nothing is published
// until the full plan is validated. No fallible operation follows PTE commit.
var import_mmap_reported = false;
fn importMmapFailure(s: *State, bytes: u64, err: memory.Error, table_failure: bool) void {
    const writer = installed_probe and package_seed;
    if ((!importEnabled() and !writer) or active != 0 or err != error.Exhausted or import_mmap_reported) return;
    const requested = memory.length(bytes) catch return;
    // Called only after a default-limit planner refused, before any commit.
    // Every nonempty record owns its corresponding backing slot.
    const used = arena.used(s.records());
    const free_records = s.pages.len - used;
    const free_backing = s.payload().len - used;
    const cause = if (table_failure) "tables" else if (requested > free_records) "quota" else "arena";
    import_mmap_reported = true;
    var note: [160]u8 = undefined;
    const prefix = if (writer) "NATIVE SEED" else "NATIVE IMPORT";
    serial.write(std.fmt.bufPrint(&note, prefix ++ " MMAP v=1 slot=0 bytes={d} backing_free={d} records_free={d} cause={s}\n", .{ bytes, free_backing, free_records, cause }) catch unreachable);
}
fn memoryError(s: *State, err: memory.Error) *const Frame {
    result(s, switch (err) {
        error.Invalid => -22,
        error.Denied => -13,
        error.Exhausted => -12,
    });
    return select();
}
fn memoryAlias(s: *State, index: usize, writable: bool) void {
    for (states[0..if (desktop_profile) 1 else states.len]) |*mapping| setBackingAlias(mapping, s, index, writable);
}
fn flushMemory() void {
    if (router_test) {
        RouterHost.flushes += 1;
        return;
    }
    asm volatile ("mov %[p], %%cr3"
        :
        : [p] "r" (phys(&states[active].root)),
        : .{ .memory = true });
}
// The desktop loader confines ELF segments below 8 MiB and mmap starts at
// 256 MiB. The stack reservation between them belongs to this image alone.
// IF=0 and one local CPU keep the current generation stable through commit.
fn desktopPageFault(code: u64, fault: usize) bool {
    // Accept exact user data faults only. A present write must additionally
    // match a live, logically writable COW record.
    if (!desktop_profile or (code != 4 and code != 6 and code != 7) or !processSlot(active)) return false;
    const s = &states[active];
    if (!s.admitted or s.terminal or s.frozen or s.image_commit.pending or s.generation == 0 or
        s.memory_cap != 0x40000000 | (s.generation << 8) | (active + 1)) return false;

    if (code == 7) {
        for (s.pages[0..s.count], 0..) |page, slot| {
            if (page.address != fault & ~@as(usize, 4095) or !page.cow or page.flags & 7 != 7 or page.deferred) continue;
            if (s.userLeaf(page).* & 7 != 5) return false;
            s.ensurePrivate(slot);
            return true;
        }
        return false;
    }
    if (fault >= memory.base) {
        if (fault >= arenaEnd(s)) return false;
        const leaf = s.anonLeaf(fault);
        const hint = leaf.* >> 12;
        if (leaf.* & 4095 != 0 or hint == 0 or hint > s.count) return false;
        const slot = hint - 1;
        const record = &s.pages[slot];
        if (record.address != fault & ~@as(usize, 4095)) return false;
        const flags = record.faultFlags(code) orelse return false;
        // Convert exactly one held credit into a private, zeroed frame.
        // No further operation can fail and the CPU cannot switch owners.
        s.cancelPage(slot);
        s.claim(slot);
        record.deferred = false;
        record.flags = flags;
        if (flags & 2 == 0) memoryAlias(s, slot, false);
        leaf.* = backingFrame(s, slot) | flags;
        return true;
    }

    if (s.available() == 0) return false;
    const page = memory.demandZero(s.records(), launch.desktop_stack_low, launch.desktop_stack_start, fault) catch return false;
    const tables = memory.tables(s.pt_index[0..s.pt_count], s.pts.len, page.address, 1, true) catch return false;
    const entry = tables.entries[0];
    const leaf = &s.pts[entry.slot];
    const index = page.address / memory.page_size % 512;
    if (entry.fresh) {
        if (s.pd[entry.directory] != 0) return false;
    } else if (leaf[index] != 0) return false;

    // Stack pages begin private and participate in COW outside mmap control.
    s.claim(page.slot);
    if (entry.fresh) {
        @memset(leaf, 0);
        s.pt_index[entry.slot] = entry.directory;
        s.pt_count = @max(s.pt_count, entry.slot + 1);
        s.pd[entry.directory] = phys(leaf) | 7;
    }
    s.pages[page.slot] = .{ .address = page.address, .flags = 7 | nx };
    s.count = @max(s.count, page.slot + 1);
    leaf[index] = backingFrame(s, page.slot) | 7 | nx;
    return true;
}

fn memoryOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (!s.admitted or s.terminal or s.memory_cap == 0 or f.rdi != s.memory_cap or (supervised and active == supervisorSlot()))
        return memoryError(s, error.Denied);
    // Unused inputs are reserved and must be zero, never interpreted as flags.
    if (f.r8 != 0 or f.r9 != 0 or (f.rax != 0x22002 and f.r10 != 0)) return memoryError(s, error.Invalid);
    if (f.rax == 0x22000) {
        if (f.rsi != 0 or f.rdx != 0) return memoryError(s, error.Invalid);
        result(s, @intCast(if (@hasDecl(State, "available")) s.available() else s.pages.len - arena.used(s.records())));
        s.context().frame.rdx = memory.base;
        s.context().frame.rcx = arenaEnd(s);
        s.context().frame.r8 = s.pages.len;
        if (@hasDecl(State, "desktopDomain") and s.shared()) s.context().frame.r9 = s.children.len;
        return select();
    }
    if (@hasDecl(State, "anonOperation") and s.shared()) return s.anonOperation(f);
    if (f.rax == 0x22001) {
        const plan = arena.map(s.records(), f.rsi, f.rdx, .{}) catch |err| {
            importMmapFailure(s, f.rsi, err, false);
            return memoryError(s, err);
        };
        const tables = arena.planTables(s.pt_index[0..s.pt_count], s.pts.len, plan.address, plan.count, true) catch |err| {
            importMmapFailure(s, f.rsi, err, true);
            return memoryError(s, err);
        };
        const flags = memory.flags(f.rdx) catch unreachable;
        for (tables.entries[0..tables.count]) |entry| if (entry.fresh) {
            const t = entry.slot;
            @memset(&s.pts[t], 0);
            s.pt_index[t] = entry.directory;
            s.pd[s.pt_index[t]] = phys(&s.pts[t]) | 7;
            s.pt_count = @max(s.pt_count, t + 1);
        };
        var backing_slots = plan.freeSlots(s.records());
        for (0..plan.count) |i| {
            const slot = backing_slots.next().?;
            const address = plan.address + i * 4096;
            const t = tables.slot(address);
            s.count = @max(s.count, @as(usize, slot) + 1);
            @memset(&s.backing[slot], 0);
            s.pages[slot] = .{ .address = address, .flags = flags, .anonymous = true };
            s.pts[t][address / 4096 % 512] = if (flags & 1 != 0) backingFrame(s, slot) | flags else 0;
            memoryAlias(s, slot, flags & 2 != 0);
        }
        result(s, @intCast(plan.address));
        return select(); // CR3 reload completes translation invalidation.
    }
    var batch = arena.SlotBatch{};
    var run: arena.Run = undefined;
    const plan = arena.rangeWithRun(s.records(), f.rsi, f.rdx, s.execution.fs, s.execution.clear_tid, &run) catch |err| return memoryError(s, err);
    for (s.children) |c| if (c.running and !@import("build_options").native_threads_skip_pin) {
        plan.checkPins(c.execution.fs, c.execution.clear_tid) catch |err| return memoryError(s, err);
        if (c.execution.tls_bytes != 0 and plan.address < c.execution.tls_base + c.execution.tls_bytes and
            plan.address + plan.count * 4096 > c.execution.tls_base) return memoryError(s, error.Denied);
        if (plan.address < c.stack + c.stack_bytes and plan.address + plan.count * 4096 > c.stack)
            return memoryError(s, error.Denied);
    };
    if (!@import("build_options").native_wait_skip_pin) {
        const contexts = s.contexts();
        for (contextView(&contexts)) |context| {
            const key = context.wait.address;
            if (key != 0 and plan.address < key + 4 and plan.address + plan.count * 4096 > key)
                return memoryError(s, error.Denied);
        }
    }
    const tables = arena.planTables(s.pt_index[0..s.pt_count], s.pts.len, plan.address, plan.count, false) catch |err| return memoryError(s, err);
    if (f.rax == 0x22002) {
        const flags = memory.flags(f.r10) catch |err| return memoryError(s, err);
        if (@import("build_options").native_memory_deny_protect_once and !s.memory_protect_denied) {
            s.memory_protect_denied = true;
            return memoryError(s, error.Denied);
        }
        if (!@import("build_options").native_memory_skip_protect or flags & 2 != 0) {
            var slots = plan.rangeSlots(s.records());
            for (0..plan.count) |offset| {
                const slot = if (service_memory) slots.next().? else run.slot(plan, s.records(), offset, &batch);
                const t = tables.slot(s.pages[slot].address);
                s.pages[slot].protect(flags);
                s.pts[t][s.pages[slot].address / 4096 % 512] = if (flags & 1 != 0) backingFrame(s, slot) | flags else 0;
                memoryAlias(s, slot, flags & 2 != 0);
            }
        }
    } else {
        var slots = plan.rangeSlots(s.records());
        for (0..plan.count) |offset| {
            const slot = if (service_memory) slots.next().? else run.slot(plan, s.records(), offset, &batch);
            const t = tables.slot(s.pages[slot].address);
            s.pts[t][s.pages[slot].address / 4096 % 512] = 0;
            memoryAlias(s, slot, true);
        }
        flushMemory(); // Access removed before zeroing and returning quota.
        slots = plan.rangeSlots(s.records());
        for (0..plan.count) |offset| {
            const slot = if (service_memory) slots.next().? else plan.slotFrom(s.records(), offset, run.first, &batch);
            if (!@import("build_options").native_memory_skip_zero) @memset(&s.backing[slot], 0);
            for (std.mem.bytesAsSlice(u64, &s.backing[slot])) |value| if (value != 0) @panic("native runtime backing not zeroed");
            s.pages[slot] = .{};
        }
        for (tables.entries[0..tables.count]) |entry| {
            var any = false;
            for (s.records()) |page| if (page.address != 0 and page.address / memory.leaf_span == entry.directory) {
                any = true;
                break;
            };
            if (!any) {
                s.pd[entry.directory] = 0;
                @memset(&s.pts[entry.slot], 0);
                s.pt_index[entry.slot] = memory.vacant_table;
            }
        }
    }
    result(s, 0);
    return select();
}

fn appBindingValid(binding: *const App.Binding, slot: usize, generation: u64, admitted: bool, terminal: bool, value: u64) bool {
    if ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and (@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and slot == 2) return binding.validRescueChild(slot, generation, admitted, terminal, value);
    if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) return binding.validDiskless(slot, generation, admitted, terminal, value);
    return if (importEnabled()) binding.validImport(slot, generation, admitted, terminal, value) else binding.valid(slot, generation, admitted, terminal, value);
}
fn importEnabled() bool {
    return @hasDecl(@import("build_options"), "native_package_import") and @import("build_options").native_package_import;
}
fn queryEnabled() bool {
    return @hasDecl(@import("build_options"), "native_package_query") and @import("build_options").native_package_query;
}
fn hashLastSlot() usize {
    return if (importEnabled()) 9 else if (queryEnabled()) 5 else 4;
}
fn mawkEnabled() bool {
    return @hasDecl(@import("build_options"), "native_package_mawk") and @import("build_options").native_package_mawk;
}
fn hashEnabled() bool {
    return @hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash;
}
fn hashRootValid() bool {
    const owner = &states[supervisorSlot()];
    const root = &states[1];
    const engine = &states[0];
    const storage_valid = if ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and (@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools)) !engine.admitted and engine.generation == 0 else engine.admitted and !engine.terminal and root.app_binding.epoch == engine.channel_cap;
    return storage_valid and owner.admitted and !owner.terminal and root.tty_signal_owner_generation == owner.generation and
        appBindingValid(&root.app_binding, 1, root.generation, root.admitted, root.terminal, root.app_binding.clock) and root.image_commit.sequence == 0;
}
fn hashParentSlot(slot: usize) ?usize {
    if (slot < 2 or slot > hashLastSlot()) return null;
    for (1..hashLastSlot() + 1) |parent| {
        if (parent == slot) continue;
        const state = &states[parent];
        if (state.admitted and !state.terminal and
            states[slot].parent_pid == state.generation * states.len + parent + 1)
            return parent;
    }
    return null;
}
fn hashProcessValid(slot: usize, shell: bool) bool {
    if (slot < 1 or slot > hashLastSlot() or !hashRootValid()) return false;
    const root = &states[1];
    var current = slot;
    for (0..if (importEnabled()) @as(usize, 9) else 5) |_| {
        const state = &states[current];
        if (!appBindingValid(&state.app_binding, current, state.generation, state.admitted, state.terminal, state.app_binding.clock) or
            state.app_binding.reader != root.app_binding.reader or state.app_binding.writer != root.app_binding.writer or
            state.app_binding.epoch != root.app_binding.epoch or
            (current != 1 and state.tty_signal_owner_generation != null) or
            ((shell or current != slot) and state.image_commit.sequence != 0 and
                !(queryEnabled() and (state.image_commit.image == 0xc001 or (importEnabled() and state.import_find and state.image_commit.image == 0xc005)) and !state.image_commit.pending)))
            return false;
        const reader = ownedChannel(current, state.channel_cap) orelse return false;
        const writer = ownedChannel(current, state.channel_reply_cap) orelse return false;
        if (reader == writer or reader.lookup(current, state.channel_cap) != 0 or
            writer.lookup(current, state.channel_reply_cap) != 1 or
            reader.owners[1] != supervisorSlot() or writer.owners[0] != supervisorSlot() or
            reader.stream.reader_closed or writer.stream.reader_closed or reader.stream.sealed or writer.stream.sealed)
            return false;
        if (current == 1) return true;
        current = hashParentSlot(current) orelse return false;
    }
    return false;
}

// Scalar-only cooperative boundary. IF=0 excludes scheduling through validation
// and state publication; the interrupt entry already saved registers and FX state.
fn freezeOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if (f.rax == 0x23003) {
        if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) {
            if (!hashProcessValid(active, true)) {
                result(caller, -95);
                return select();
            }
        } else if (@hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external) {
            const parent = &states[1];
            const owner = &states[supervisorSlot()];
            const parent_valid = owner.admitted and !owner.terminal and parent.tty_signal_owner_generation == owner.generation and
                parent.app_binding.valid(1, parent.generation, parent.admitted, parent.terminal, parent.app_binding.clock);
            const child_valid = active == 2 and caller.tty_signal_owner_generation == null and
                caller.parent_pid == parent.generation * states.len + 2 and
                caller.app_binding.valid(active, caller.generation, caller.admitted, caller.terminal, caller.app_binding.clock) and
                caller.app_binding.reader == parent.app_binding.reader and caller.app_binding.writer == parent.app_binding.writer and caller.app_binding.epoch == parent.app_binding.epoch;
            if (!parent_valid or (active != 1 and !child_valid)) {
                result(caller, -95);
                return select();
            }
        } else if (caller.app_binding.bound()) {
            result(caller, -95);
            return select();
        }
        var error_code: i64 = 0;
        if (active == supervisorSlot()) error_code = -13 else if (f.rdi | f.rsi | f.rdx | f.r10 | f.r8 | f.r9 != 0) error_code = -22 else if (threadedSlot(active) or (@import("build_options").native_signal_actions and !@import("build_options").native_copy_signals)) error_code = -95 else if (caller.frozen or (@hasDecl(State, "threadBusy") and caller.threadBusy())) error_code = -16 else if (caller.freeze_sequence == std.math.maxInt(i64)) error_code = -28;
        if (error_code != 0) {
            result(caller, error_code);
            return select();
        }
        caller.freeze_sequence += 1;
        caller.frozen = !@import("build_options").native_freeze_skip_park;
        if (session_lifecycle) publishSustained();
        // Cancellation returns EAGAIN; opt-in private copy can install a child result.
        result(caller, -11);
        rotate();
        return select();
    }
    if (active != supervisorSlot()) {
        result(caller, -13);
        return select();
    }
    if (f.rdx | f.r10 | f.r8 | f.r9 != 0 or (f.rax == 0x23004 and f.rsi != 0)) {
        result(caller, -22);
        return select();
    }
    const slot = lookup(f.rdi) orelse {
        result(caller, -9);
        return select();
    };
    const source = &states[slot];
    if (!processSlot(slot)) {
        result(caller, -13);
        return select();
    }
    if (source.terminal) {
        result(caller, -16);
    } else if (f.rax == 0x23004) {
        result(caller, if (source.frozen) @intCast(source.freeze_sequence) else 0);
    } else if (@import("build_options").native_process_exec and source.image_commit.pending) {
        result(caller, -16);
    } else if (!source.frozen) {
        result(caller, -16);
    } else if ((f.rsi == 0 or f.rsi != source.freeze_sequence) and !@import("build_options").native_freeze_ignore_token) {
        result(caller, -9);
    } else {
        source.frozen = false;
        result(source, -11);
        result(caller, 0);
    }
    return select();
}

// Source is parked and IF=0. Only owned backing is copied; no kernel pointers,
// source endpoint ownership, waits or clear-TID registrations enter the child.
fn copyOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and !(@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools)) {
        result(caller, -95);
        return select();
    }
    if (active != supervisorSlot() or f.rdi != 0xa001) {
        result(caller, -13);
        return select();
    }
    const from = lookup(f.rsi) orelse {
        result(caller, -9);
        return select();
    };
    const destination = if (@hasDecl(State, "copyDesktop") and states[from].shared() and f.rdx == 0) State.desktopDestination() orelse {
        result(caller, -28);
        return select();
    } else f.rdx;
    if (destination >= workerCount() or destination == from) {
        result(caller, -22);
        return select();
    }
    const source = &states[from];
    if (visible_peer and (from != 1 or destination != 2 or source.generation != visible_epoch or (states[2].generation != visible_epoch - 1 and
        !(desktop_restart and manager_restart_pin.moduleCopy(visible_epoch, source.generation, source.image_commit.sequence, source.image_commit.pending, states[2].generation)))))
    {
        result(caller, -13);
        return select();
    }
    const external = @hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external;
    if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) {
        if (((@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and (from != 1 or f.rdx != 2)) or !caller.admitted or caller.terminal or (!hashProcessValid(from, true) or (importEnabled() and source.import_callback)) or f.rdx < 2 or f.rdx > hashLastSlot()) {
            result(caller, -95);
            return select();
        }
    } else if (external) {
        if (from != 1 or f.rdx != 2 or !caller.admitted or caller.terminal or source.tty_signal_owner_generation != caller.generation or
            !appBindingValid(&source.app_binding, from, source.generation, source.admitted, source.terminal, source.app_binding.clock))
        {
            result(caller, -95);
            return select();
        }
    } else if (source.app_binding.bound()) {
        result(caller, -95);
        return select();
    }
    const slot: usize = @intCast(destination);
    const child = &states[slot];
    if (source.terminal or !source.frozen or child.admitted or (@hasDecl(State, "threadBusy") and source.threadBusy()) or
        (@import("build_options").native_process_exec and source.image_commit.pending and !@import("build_options").native_exec_copy))
    {
        result(caller, -16);
        return select();
    }
    if (f.r10 == 0 or f.r10 != source.freeze_sequence) {
        result(caller, -9);
        return select();
    }
    if (threadedSlot(from) or !processSlot(from) or !processSlot(slot) or (@import("build_options").native_signal_actions and !@import("build_options").native_copy_signals)) {
        result(caller, -95);
        return select();
    }
    if (child.generation >= lifetimeLimit()) {
        result(caller, -28);
        return select();
    }
    const reader = ownedChannel(active, f.r8) orelse {
        result(caller, -13);
        return select();
    };
    const writer = ownedChannel(active, f.r9) orelse {
        result(caller, -13);
        return select();
    };
    if (reader == writer or reader.lookup(active, f.r8).? != 0 or writer.lookup(active, f.r9).? != 1 or
        reader.owners[0] != active or reader.owners[1] != active or writer.owners[0] != active or writer.owners[1] != active or
        reader.stream.count != 0 or writer.stream.count != 0 or reader.stream.sealed or reader.stream.reader_closed or writer.stream.sealed or writer.stream.reader_closed)
    {
        result(caller, -13);
        return select();
    }
    if ((@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and (reader.identity >= 18 or writer.identity >= 18 or reader.read_started or reader.write_started or writer.read_started or writer.write_started)) {
        result(caller, -13);
        return select();
    }
    if (!copyPreflight(source, child) or (@hasDecl(State, "copyDesktop") and source.shared() and @import("build_options").native_copy_fail_stage)) {
        result(caller, -12);
        return select();
    }
    var child_binding = child.app_binding;
    if (external) {
        // Namespace fields are retained kernel custody provenance, never grants.
        child_binding = (if (comptime ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and (@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools))) @TypeOf(source.app_binding).initRescueChild(slot, child.generation + 1) else (if (comptime importEnabled()) @TypeOf(source.app_binding).initImport else @TypeOf(source.app_binding).init)(slot, child.generation + 1, source.app_binding.reader, source.app_binding.writer, source.app_binding.epoch)) orelse {
            result(caller, -28);
            return select();
        };
    }
    // Preflight covers private frames, ledger slots and leaf directories. The
    // source metadata is kernel-owned and validated at each map/load operation.
    const prior_generation = child.generation;
    resetState(child);
    child.generation = prior_generation;
    mapKernel(child);
    child.root[0] = phys(&child.pdpt) | 7;
    child.pdpt[0] = phys(&child.pd) | 7;
    if (@hasDecl(State, "copyDesktop") and source.shared()) {
        child.copyDesktop(source);
    } else for (source.pages[0..source.count], 0..) |page, i| {
        if (page.address == 0) continue;
        addPage(child, page.address, page.flags);
        const at = child.count - 1;
        child.pages[at].anonymous = page.anonymous and !@import("build_options").native_copy_lose_anonymous;
        @memcpy(&child.backing[at], &source.backing[i]);
        if (@import("build_options").native_copy_share and page.anonymous and page.flags & 2 != 0 and
            !(source.execution.fs >= page.address and source.execution.fs - page.address < 4096))
        {
            for (child.pt_index[0..child.pt_count], 0..) |directory, t| {
                if (directory == page.address / memory.leaf_span) child.pts[t][page.address / 4096 % 512] = backingFrame(source, i) | page.flags;
            }
        }
    }
    if (@import("build_options").native_copy_fail_stage) {
        child.root[0] = 0; // Never installed in CR3 or published to a worker.
        if (@hasDecl(State, "shared") and child.shared()) {
            child.releaseImage();
        } else {
            if (!@import("build_options").native_copy_skip_zero) @memset(child.payloadBytes(), 0);
            for (child.payload()) |*page| for (page) |value| {
                if (value != 0) @panic("native copy rollback not zeroed");
            };
        }
        resetState(child);
        child.generation = prior_generation;
        result(caller, -12);
        return select();
    }
    child.generation = prior_generation + 1;
    child.execution = .{
        .frame = source.execution.frame,
        .fp = source.execution.fp,
        .fs = source.execution.fs,
        .tls_base = source.execution.tls_base,
        .tls_bytes = source.execution.tls_bytes,
        .signal_mask = source.execution.signal_mask,
    };
    // Private dispositions, empty child pending set, before publication.
    if (@import("build_options").native_signal_actions) {
        if (!@import("build_options").native_copy_signals_drop) child.signal_actions.inheritFrom(&source.signal_actions);
        if (@import("build_options").native_copy_signals_pending) child.signal_actions.pending = source.signal_actions.pending;
        if (@import("build_options").native_copy_signals_parent) source.signal_actions.pending = 0;
    }
    if (external) {
        child.app_binding = child_binding;
        // Owner generation0 is valid, so numeric0 would retain signal authority.
        child.tty_signal_owner_generation = null;
    }
    child.import_callback = importEnabled() and source.import_find;
    child.parent_pid = if (@hasDecl(State, "pid")) source.pid(from) else source.generation * states.len + from + 1;
    child.memory_cap = 0x40000000 | (child.generation << 8) | (slot + 1);
    child.channel_cap = f.r8;
    child.channel_reply_cap = f.r9;
    child.execution.frame.rax = 0;
    child.execution.frame.rdi = child.memory_cap;
    child.execution.frame.rsi = child.channel_cap;
    child.execution.frame.rdx = child.channel_reply_cap;
    if (@hasDecl(State, "runtimeImage") and child.shared()) {
        child.thread_cap = 0x50000000 | (child.generation << 8) | (slot + 1);
        child.execution.frame.r8 = child.thread_cap;
    }
    // Protect every domain's immutable aliases and flush before publication.
    for (&states) |*owner| aliases(owner, false);
    require(reader.transfer(active, f.r8, slot) and writer.transfer(active, f.r9, slot));
    child.admitted = true;
    if (af09_enabled) af09Bind(from, slot);
    source.frozen = false;
    result(source, @intCast(if (@hasDecl(State, "pid")) child.pid(slot) else child.generation * states.len + slot + 1));
    result(caller, @intCast(handle(slot)));
    return select();
}

// Private image-only primitive. The owner publishes after its descriptor policy;
// this operation never interprets Unix FD flags or creates executable authority.
fn execOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if (((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) or (@hasDecl(@import("build_options"), "native_rescue_storage") and @import("build_options").native_rescue_storage)) and (!(@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) or (f.rax != 0x23008 and f.rax != 0x23009))) {
        result(caller, -95);
        return select();
    }
    // This selector uses the third cache only as private snapshot scratch.
    // Query/publication remain available; the boot-held image route does not.
    if (@hasDecl(@import("build_options"), "native_zsh_file_exec") and @import("build_options").native_zsh_file_exec and f.rax == 0x23007 and !queryEnabled()) {
        result(caller, -13);
        return select();
    }
    if (active != supervisorSlot() or f.rdi != 0xa001) {
        result(caller, -13);
        return select();
    }
    const slot = lookup(f.rsi) orelse {
        result(caller, -9);
        return select();
    };
    const s = &states[slot];
    const manager_restart = desktop_restart and slot == 1;
    const renewed_module = desktop_restart and manager_restart_pin.used and slot == 2 and s.generation == visible_epoch + 1;
    if (((@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and
        (slot != 2 or !caller.admitted or caller.terminal)) or
        (manager_restart and !manager_restart_pin.manager(desktop_restart, visible_epoch, s.generation, s.image_commit.sequence, f.rax)) or
        (f.rax == DesktopRestart.operation and !manager_restart) or
        (visible_peer and !manager_restart and (slot != 2 or (s.generation != visible_epoch and !renewed_module) or
            (f.rax == 0x23007 and (!State.runtimeImage(f.rdx) or s.image_commit.sequence != 0)))))
    {
        result(caller, -13);
        return select();
    }
    if (f.rax != 0x23008) {
        if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) {
            if (!caller.admitted or caller.terminal or slot < 2 or slot > hashLastSlot() or !hashProcessValid(slot, false)) {
                result(caller, -95);
                return select();
            }
        } else if (@hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external) {
            const parent = &states[1];
            if (slot != 2 or !caller.admitted or caller.terminal or parent.tty_signal_owner_generation != caller.generation or
                !parent.app_binding.valid(1, parent.generation, parent.admitted, parent.terminal, parent.app_binding.clock) or
                s.parent_pid != parent.generation * states.len + 2 or s.tty_signal_owner_generation != null or
                !appBindingValid(&s.app_binding, slot, s.generation, s.admitted, s.terminal, s.app_binding.clock) or
                s.app_binding.reader != parent.app_binding.reader or s.app_binding.writer != parent.app_binding.writer or s.app_binding.epoch != parent.app_binding.epoch)
            {
                result(caller, -95);
                return select();
            }
            if (f.rax == 0x23007 and f.rdx != 0xc003) {
                result(caller, -13);
                return select();
            }
        } else if (s.app_binding.bound()) {
            result(caller, -95);
            return select();
        }
    }
    if (!processSlot(slot)) {
        result(caller, -13);
        return select();
    }
    if (f.rax == 0x23008) {
        if (f.rdx | f.r10 | f.r8 | f.r9 != 0) {
            result(caller, -22);
        } else {
            result(caller, @intCast(s.image_commit.sequence));
            caller.execution.frame.rdx = s.image_commit.image;
            caller.execution.frame.r8 = @intFromBool(s.image_commit.pending);
        }
        return select();
    }
    if (s.terminal) {
        result(caller, -16);
        return select();
    }
    if (f.rax == 0x23009) {
        if (manager_restart and !s.image_commit.pending) {
            result(caller, -16);
            return select();
        }
        if (f.r10 | f.r8 | f.r9 != 0) {
            result(caller, -22);
        } else if ((f.rdx == 0 or f.rdx != s.image_commit.sequence or s.freeze_sequence != s.image_commit.sequence) and !@import("build_options").native_exec_token) {
            result(caller, -9);
        } else {
            s.image_commit.pending = false;
            s.frozen = false;
            result(caller, 0);
        }
        return select();
    }
    if (((comptime queryEnabled()) and (f.rdx != 0xc001 or !hashProcessValid(slot, true) or (importEnabled() and
        (s.import_find or (make_development and !disk_development and s.import_callback))))) or
        (f.rdx != 0xc001 and f.rdx != 0xc002 and f.rdx != 0xc003 and !(@hasDecl(State, "runtimeImage") and State.runtimeImage(f.rdx))))
    {
        result(caller, -13);
        return select();
    }
    if (f.r9 != 0) {
        result(caller, -22);
        return select();
    }
    if (manager_restart and (states[2].admitted or states[2].generation != visible_epoch or !State.runtimeImage(f.rdx))) {
        result(caller, -16);
        return select();
    }
    if (!s.frozen or s.image_commit.pending or (@hasDecl(State, "threadBusy") and s.threadBusy())) {
        result(caller, -16);
        return select();
    }
    if (f.r10 == 0 or f.r10 != s.freeze_sequence) {
        result(caller, -9);
        return select();
    }
    const desktop = @hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop;
    var raw: [if (importEnabled()) launch.import_record_size else if (desktop or queryEnabled()) launch.query_record_size else launch.record_size]u8 = undefined;
    if (f.r8 > std.math.maxInt(u64) - raw.len) {
        result(caller, -14);
        return select();
    }
    for (&raw, 0..) |*v, index| {
        const address = byte(caller, @intCast(f.r8 + index), false) orelse {
            result(caller, -14);
            return select();
        };
        v.* = address.*;
    }
    const args = (if (comptime importEnabled()) launch.importArguments(&raw) else if (comptime desktop or queryEnabled()) launch.queryArguments(&raw) else launch.arguments(&raw)) catch {
        result(caller, -22);
        return select();
    };
    if (comptime importEnabled()) {
        if (args.role != 0) {
            result(caller, -13);
            return select();
        }
    }
    var restart_reader: u64 = 0;
    var restart_writer: u64 = 0;
    if (manager_restart) {
        if (f.r8 > std.math.maxInt(u64) - DesktopRestart.record_size or
            !manager_restart_pin.matches(third_bytes[0..third_len], @ptrCast(&raw)))
        {
            result(caller, -13);
            return select();
        }
        var endpoints: [16]u8 = undefined;
        if (!readUserBytes(caller, f.r8 + 512, &endpoints)) {
            result(caller, -14);
            return select();
        }
        restart_reader = std.mem.readInt(u64, endpoints[0..8], .little);
        restart_writer = std.mem.readInt(u64, endpoints[8..16], .little);
        const pair = @import("../../native_channel.zig").connectionPair(channels[0 .. channelCount() - 2], active, restart_reader, restart_writer) orelse {
            result(caller, -13);
            return select();
        };
        if (pair.request.read_started or pair.request.write_started or pair.reply.read_started or pair.reply.write_started) {
            result(caller, -16);
            return select();
        }
    }
    const image = if (f.rdx == 0xc001) &service_image else if (f.rdx == 0xc002) &second_image else &third_image;
    const bytes = if (f.rdx == 0xc001) service_bytes[0..service_len] else if (f.rdx == 0xc002) second_bytes[0..second_len] else third_bytes[0..third_len];
    if (!imagePreflight(s, image)) {
        if (@hasDecl(State, "tracePressure")) State.tracePressure();
        result(caller, -12);
        return select();
    }
    // Boot-validated immutable image and checked capacity. No recoverable operation
    // follows this point. We execute under IF=0 on the supervisor's CR3.
    const next = s.execution.forImage(image.entry, 0x0800c000);
    if (manager_restart) {
        manager_restart_pin.used = true;
        if (ownedChannel(slot, s.channel_cap)) |old| old.closeOwner(slot);
        if (ownedChannel(slot, s.channel_reply_cap)) |old| old.closeOwner(slot);
        require(ownedChannel(active, restart_reader).?.transfer(active, restart_reader, slot));
        require(ownedChannel(active, restart_writer).?.transfer(active, restart_writer, slot));
        s.channel_cap = restart_reader;
        s.channel_reply_cap = restart_writer;
    }
    aliases(s, true);
    @memset(std.mem.asBytes(&s.root), 0);
    @memset(std.mem.asBytes(&s.pdpt), 0);
    @memset(std.mem.asBytes(&s.pd), 0);
    if (@hasDecl(State, "bindTables") and @import("build_options").native_desktop) @memset(s.pts, @splat(0)) else @memset(std.mem.asBytes(&s.pts), 0);
    @memset(std.mem.asBytes(&s.pt_index), 0);
    if (@hasDecl(State, "shared") and s.shared()) s.releaseImage() else @memset(s.payloadBytes(), 0);
    @memset(s.recordBytes(), 0);
    s.count = 0;
    s.pt_count = 0;
    s.execution = .{};
    if (@import("build_options").native_signal_actions) s.signal_actions = s.signal_actions.forImage();
    load(s, bytes, image, &bootstrap, slot);
    s.execution = next;
    launchStack(s, &args, image);
    s.ready = false;
    s.import_find = false;
    s.import_callback = false;
    s.image_commit = .{ .sequence = f.r10, .image = f.rdx, .pending = true };
    if (@hasDecl(State, "traceImage")) s.traceImage("exec", slot);
    s.frozen = !@import("build_options").native_exec_early;
    for (&states) |*owner| aliases(owner, false);
    if (af09_enabled and af09.engine_bound) af09Fail(slot, -6);
    result(caller, 0);
    return select();
}

// Only the new profile maps this window; absent pages are never touched.
fn clearMakeStaging() void {
    if (!make_development) return;
    const owner = &states[supervisorSlot()];
    for (0..FsQuery.make_cache_limit / 4096) |page| {
        if (byte(owner, FsQuery.make_cache_base + page * 4096, true)) |first| {
            @memset(@as([*]u8, @ptrCast(first))[0..4096], 0);
        }
    }
}

// One actual Rust Owner lifetime may install one complete filesystem snapshot
// into its exact frozen helper. IF=0 pins every source/counterpart borrow until
// the copied image has passed preflight and finished eager load/RELRO.
fn fileExecOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and !(@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools)) {
        result(caller, -95);
        return select();
    }
    if (!(@hasDecl(@import("build_options"), "native_zsh_file_exec") and @import("build_options").native_zsh_file_exec)) {
        result(caller, -38);
        return select();
    }
    // All boot-cache consumers are denied under this selector. This scratch is
    // never published or mapped into a user domain, including on rejection.
    const package_bytecount = @hasDecl(@import("build_options"), "native_package_bytecount") and @import("build_options").native_package_bytecount;
    const scratch = third_bytes[0..if (comptime (@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set)) 0 else if (make_development) FsQuery.make_cache_limit else if (queryEnabled()) FsQuery.cache_limit else if (mawkEnabled()) FsMawk.snapshot_bytes else if (hashEnabled()) FsHash.snapshot_bytes else if (package_bytecount) FsRoles.bytecount_snapshot_bytes else 4096];
    @memset(scratch, 0);
    defer @memset(scratch, 0);
    // Owner clears before filling; preserve the source until snapshot. Only its
    // authenticated request may erase staging; peer refusal cannot mutate it.
    const owner_staging = make_development and active == supervisorSlot() and caller.admitted and !caller.terminal and f.rdi == 0xa001;
    defer if (owner_staging) clearMakeStaging();
    if (active != supervisorSlot() or !caller.admitted or caller.terminal or f.rdi != 0xa001) {
        result(caller, -13);
        return select();
    }
    const slot = lookup(f.rsi) orelse {
        result(caller, -9);
        return select();
    };
    const s = &states[slot];
    const parent = &states[1];
    const engine = &states[0];
    if (@hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash) {
        if (((@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and slot != 2) or slot < 2 or slot > hashLastSlot() or !hashProcessValid(slot, true)) {
            result(caller, -13);
            return select();
        }
    } else if (slot != 2 or !processSlot(slot) or parent.tty_signal_owner_generation != caller.generation or
        !parent.app_binding.valid(1, parent.generation, parent.admitted, parent.terminal, parent.app_binding.clock) or
        s.parent_pid != parent.generation * states.len + 2 or s.tty_signal_owner_generation != null or
        !appBindingValid(&s.app_binding, slot, s.generation, s.admitted, s.terminal, s.app_binding.clock) or
        s.app_binding.reader != parent.app_binding.reader or s.app_binding.writer != parent.app_binding.writer or
        s.app_binding.epoch != parent.app_binding.epoch or !engine.admitted or engine.terminal or
        engine.channel_cap != parent.app_binding.epoch)
    {
        result(caller, -13);
        return select();
    }
    if (!(@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) or (@hasDecl(@import("build_options"), "native_rescue_storage") and @import("build_options").native_rescue_storage)) {
        const reader = ownedChannel(active, parent.app_binding.reader) orelse {
            result(caller, -13);
            return select();
        };
        const writer = ownedChannel(active, parent.app_binding.writer) orelse {
            result(caller, -13);
            return select();
        };
        if (reader == writer or reader.lookup(active, parent.app_binding.reader) != 0 or
            writer.lookup(active, parent.app_binding.writer) != 1 or
            reader.lookup(0, engine.channel_reply_cap) != 1 or writer.lookup(0, engine.channel_cap) != 0 or
            reader.stream.reader_closed or reader.stream.sealed or writer.stream.reader_closed or writer.stream.sealed)
        {
            result(caller, -13);
            return select();
        }
    }
    if (!s.frozen or s.image_commit.pending or (s.image_commit.sequence != 0 and !queryEnabled())) {
        result(caller, -16);
        return select();
    }
    if (f.r10 == 0 or f.r10 != s.freeze_sequence) {
        result(caller, -9);
        return select();
    }
    if (!(@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set) and (f.r9 == 0 or f.r9 > scratch.len)) {
        result(caller, -22);
        return select();
    }
    if ((@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and !(@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set) and (f.rdx != 0x9c0000 or development_pair_length == 0 or f.r9 != development_pair_length)) {
        result(caller, -14);
        return select();
    }
    if (!(@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) and ((make_development and f.rdx != FsQuery.make_cache_base) or
        (!make_development and queryEnabled() and !((f.rdx == FsQuery.cache_bases[0] and f.r9 == query_cache_lengths[0]) or (f.rdx == FsQuery.cache_bases[1] and f.r9 == query_cache_lengths[1]) or (importEnabled() and import_installed_length != 0 and f.rdx == 0x9c0000 and (f.r9 == import_installed_length or (development and (f.r9 == development_wc_length or f.r9 == development_pair_length)))))) or
        (hashEnabled() and !queryEnabled() and f.rdx != FsHash.snapshot_base) or (package_bytecount and f.rdx != FsRoles.bytecount_snapshot_base)))
    {
        result(caller, -14);
        return select();
    }
    if (importEnabled() and (s.import_find or (s.import_callback and !(make_development and !disk_development)))) {
        result(caller, -13);
        return select();
    }
    if ((@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set) and (f.rdx != 0x9c0000 or f.r9 != 1)) {
        result(caller, -14);
        return select();
    }
    const length: usize = @intCast(f.r9);
    var raw: [if (importEnabled()) launch.import_record_size else if (queryEnabled()) launch.query_record_size else if (mawkEnabled()) launch.package_record_size else launch.record_size]u8 = undefined;
    defer @memset(&raw, 0);
    if (f.r8 > std.math.maxInt(usize) - (raw.len - 1) or f.rdx > std.math.maxInt(usize) - (length - 1)) {
        result(caller, -14);
        return select();
    }
    for (&raw, 0..) |*value, i| {
        const source = byte(caller, @intCast(f.r8 + i), false) orelse {
            result(caller, -14);
            return select();
        };
        value.* = source.*;
    }
    var args = (if (comptime importEnabled()) launch.importArguments(&raw) else if (comptime queryEnabled()) launch.queryArguments(&raw) else if (comptime mawkEnabled()) launch.packageArguments(&raw) else launch.arguments(&raw)) catch {
        result(caller, -22);
        return select();
    };
    defer @memset(std.mem.asBytes(&args), 0);
    if (comptime importEnabled()) {
        if (args.role == 3 and !(make_development and !disk_development) and f.rdx != FsQuery.cache_bases[1]) {
            result(caller, -13);
            return select();
        }
    }
    const bytes = if (comptime (@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set)) embedded: {
        const pinned: [*]const u8 = @ptrCast(&caller.backing[make_reference_first]);
        const select_image = if (comptime (@hasDecl(@import("build_options"), "native_rescue_move") and @import("build_options").native_rescue_move)) FsQuery.rescueMoveExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_select") and @import("build_options").native_rescue_select)) FsQuery.rescueSelectExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_backup") and @import("build_options").native_rescue_backup)) FsQuery.rescueBackupExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_dirs") and @import("build_options").native_rescue_dirs)) FsQuery.rescueDirsExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_transform") and @import("build_options").native_rescue_transform)) FsQuery.rescueTransformExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_inspect") and @import("build_options").native_rescue_inspect)) FsQuery.rescueInspectExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_names") and @import("build_options").native_rescue_names)) FsQuery.rescueNamesExecutable else if (comptime (@hasDecl(@import("build_options"), "native_rescue_paths") and @import("build_options").native_rescue_paths)) FsQuery.rescuePathsExecutable else FsQuery.rescueSetExecutable;
        break :embedded select_image(pinned[0..make_reference_length], @embedFile("native_rescue_set_archive"), &args) orelse {
            result(caller, -13);
            return select();
        };
    } else staged: {
        const selected = scratch[0..length];
        if (!readUserBytes(caller, @intCast(f.rdx), selected)) {
            result(caller, -14);
            return select();
        }
        break :staged selected;
    };
    if (!(@hasDecl(@import("build_options"), "native_rescue_set") and @import("build_options").native_rescue_set) and @hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) {
        // Derive the pointer after backing rebinding. Only the already checked
        // RO/NX reference inside the Owner partition can authorize these bytes.
        const pinned: [*]const u8 = @ptrCast(&caller.backing[make_reference_first]);
        const matched = if (comptime (@hasDecl(@import("build_options"), "native_rescue_tr") and @import("build_options").native_rescue_tr)) FsQuery.matchesRescueTrExecutable(pinned[0..make_reference_length], bytes, &args) else FsQuery.matchesRescueExecutable(pinned[0..make_reference_length], bytes, &args);
        if (!matched) {
            result(caller, -13);
            return select();
        }
    }
    var terminal_tool = !cc_development;
    if (make_development) {
        // The reference's RO/NX pages and kernel aliases cannot be changed by
        // the Owner. Derive this pointer after backing-view rebinding; it spans
        // contiguous pages inside the checked Owner partition, not boot memory.
        const pinned: [*]const u8 = @ptrCast(&caller.backing[make_reference_first]);
        const matched = if (choice_development)
            args.role == 0 and FsQuery.matchesChoiceExecutable(pinned[0..make_reference_length], bytes)
        else if (disk_development)
            args.role == 0 and FsQuery.matchesDiskExecutable(pinned[0..make_reference_length], bytes)
        else if (cc_development) cc: {
            const kind = FsQuery.ccLaunch(pinned[0..make_reference_length], bytes, &args, s.import_callback) orelse break :cc false;
            terminal_tool = kind == .direct_tool;
            break :cc true;
        } else FsQuery.matchesMakeRole(pinned[0..make_reference_length], bytes, args.role, s.import_callback);
        if (!matched) {
            result(caller, -13);
            return select();
        }
    }
    const image = elf.parseApplication(bytes) catch {
        result(caller, -8);
        return select();
    };
    if (!imagePreflight(s, &image)) {
        result(caller, -12);
        return select();
    }
    // Same fixed-pool eager replacement as boot-held exec. All source bytes,
    // arguments and resource plans are now kernel-owned and validated. No
    // recoverable operation follows destruction; the snapshot lives through load.
    const next = s.execution.forImage(image.entry, 0x0800c000);
    aliases(s, true);
    @memset(std.mem.asBytes(&s.root), 0);
    @memset(std.mem.asBytes(&s.pdpt), 0);
    @memset(std.mem.asBytes(&s.pd), 0);
    if (@hasDecl(State, "bindTables") and @import("build_options").native_desktop) @memset(s.pts, @splat(0)) else @memset(std.mem.asBytes(&s.pts), 0);
    @memset(std.mem.asBytes(&s.pt_index), 0);
    @memset(s.payloadBytes(), 0);
    @memset(s.recordBytes(), 0);
    s.count = 0;
    s.pt_count = 0;
    s.execution = .{};
    if (@import("build_options").native_signal_actions) s.signal_actions = s.signal_actions.forImage();
    load(s, bytes, &image, &bootstrap, slot);
    s.execution = next;
    if (@hasDecl(@import("build_options"), "native_development_terminal") and @import("build_options").native_development_terminal and terminal_tool) {
        // The selected direct-tool launch policy starts SIGINT with its default
        // disposition and unblocked. Later transaction masks remain authoritative.
        _ = s.signal_actions.install(2, .default) catch unreachable;
        s.execution.signal_mask &= ~@as(u64, 2);
    }
    launchStack(s, &args, &image);
    s.ready = false;
    s.import_find = if (comptime importEnabled()) args.role == 3 else false;
    s.import_callback = false;
    s.image_commit = .{ .sequence = f.r10, .image = if (s.import_find) @as(u64, 0xc005) else 0xc004, .pending = true, .terminal_tool = terminal_tool };
    s.frozen = true;
    for (&states) |*owner| aliases(owner, false);
    if (af09_enabled and af09.engine_bound) af09Fail(slot, -6);
    result(caller, 0);
    return select();
}

fn ordinaryAppEnabled() bool {
    const terminfo = @hasDecl(@import("build_options"), "native_zsh_terminfo") and @import("build_options").native_zsh_terminfo;
    return combined_profile and combined_init and combined_owner_stack and !combined_application_profile and
        !@import("build_options").native_service_lifetime and launch_profile and connections_profile or
        (terminfo and combined_profile and combined_init and combined_owner_stack and combined_application_profile and
            @import("build_options").native_tty_mode_probe and @import("build_options").native_tty_signal_probe and
            !@import("build_options").native_service_lifetime and launch_profile and connections_profile);
}

// Separate ordinary ABI31 operation. IF=0 spans the full snapshot, all resource
// plans and fixed-pool commit. No channel/user pointer survives this call.
fn appLaunchOperation(f: *const Frame) *const Frame {
    if (@hasDecl(State, "host_router") and State.host_router) @panic("unsupported host fixture operation: appLaunchOperation");
    const caller = &states[active];
    const graphical = visible_host and handoff == .terminal and
        (f.rdx == 2 or f.rdx == 3) and graphical_roots[f.rdx - 2] == 0 and
        hashRootValid();
    if (@hasDecl(@import("build_options"), "native_zsh_file_exec") and @import("build_options").native_zsh_file_exec and f.rsi == 0xc003) {
        result(caller, -13);
        return select();
    }
    if (!ordinaryAppEnabled()) {
        result(caller, -38);
        return select();
    }
    if (active != supervisorSlot() or f.rdi != 0xa001 or
        (f.rsi != 0xc001 and f.rsi != 0xc002 and f.rsi != 0xc003))
    {
        result(caller, -13);
        return select();
    }
    if (@hasDecl(@import("build_options"), "native_zsh_external") and @import("build_options").native_zsh_external) {
        if (f.rsi != 0xc002 or (f.rdx != 1 and !graphical)) {
            result(caller, -13);
            return select();
        }
    }
    if (f.rdx >= workerCount() or !processSlot(@intCast(f.rdx))) {
        result(caller, -22);
        return select();
    }
    const slot: usize = @intCast(f.rdx);
    if ((@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and (slot != 1 or f.rsi != 0xc002)) {
        result(caller, -13);
        return select();
    }
    const s = &states[slot];
    if (s.admitted) {
        result(caller, -16);
        return select();
    }
    if (s.generation >= lifetimeLimit()) {
        result(caller, -28);
        return select();
    }
    var raw: [if (importEnabled()) App.import_record_size else if (queryEnabled()) App.query_record_size else App.record_size]u8 = undefined;
    if (f.r10 > std.math.maxInt(usize) - (raw.len - 1)) {
        result(caller, -14);
        return select();
    }
    for (&raw, 0..) |*value, i| {
        const p = byte(caller, @intCast(f.r10 + i), false) orelse {
            result(caller, -14);
            return select();
        };
        value.* = p.*;
    }
    const retained_namespace = @hasDecl(@import("build_options"), "native_zsh_terminfo") and @import("build_options").native_zsh_terminfo;
    const hash_profile = @hasDecl(@import("build_options"), "native_package_hash") and @import("build_options").native_package_hash;
    if (hash_profile and (!retained_namespace or !caller.admitted or caller.terminal or f.rsi != 0xc002 or (slot != 1 and !graphical))) {
        result(caller, -13);
        return select();
    }
    const record = (if (comptime (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless)) App.decodeImportDiskless(&raw) else if (comptime importEnabled()) App.decodeImport(&raw) else if (comptime queryEnabled()) App.decodeQuery(&raw) else App.decodeSelected(&raw, retained_namespace)) catch {
        result(caller, -22);
        return select();
    };
    const plan = if (comptime (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless)) App.preflightDiskless(channels[0..channelCount()], active, f.r8, f.r9) orelse {
        result(caller, -13);
        return select();
    } else storage: {
        const engine_slot = lookup(record.engine) orelse {
            result(caller, -13);
            return select();
        };
        const engine = &states[engine_slot];
        const preflight = if (comptime importEnabled()) App.preflightImport else if (hash_profile) App.preflightHashRetained else App.preflight;
        break :storage preflight(channels[0..channelCount()], active, .{
            .slot = engine_slot,
            .admitted = engine.admitted,
            .terminal = engine.terminal,
            .request = engine.channel_cap,
            .reply = engine.channel_reply_cap,
        }, f.r8, f.r9, record.reader, record.writer) orelse {
            result(caller, -13);
            return select();
        };
    };
    const binding = (if (comptime (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless)) App.Binding.initDiskless(slot, s.generation + 1) else (if (comptime importEnabled()) App.Binding.initImport else App.Binding.init)(slot, s.generation + 1, record.reader, record.writer, plan.epoch)) orelse {
        result(caller, -28);
        return select();
    };
    const image = if (f.rsi == 0xc001) &service_image else if (f.rsi == 0xc002) &second_image else &third_image;
    if (!imagePreflight(s, image)) {
        result(caller, -12);
        return select();
    }
    // All denial paths end above. The fixed stack includes the checked record
    // placement (native_app's compile-time geometry), and load is infallible.
    const generation = s.generation + 1;
    resetState(s);
    s.generation = generation;
    load(s, if (f.rsi == 0xc001) service_bytes[0..service_len] else if (f.rsi == 0xc002) second_bytes[0..second_len] else third_bytes[0..third_len], image, &bootstrap, slot);
    require(plan.process_reader.transfer(active, f.r8, slot));
    require(plan.process_writer.transfer(active, f.r9, slot));
    // The selected Owner keeps both namespace endpoints. The same
    // preflight still validates their live engine counterparts before effects.
    if (!(@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) and !retained_namespace) {
        require(plan.namespace_reader.?.transfer(active, record.reader, slot));
        require(plan.namespace_writer.?.transfer(active, record.writer, slot));
    }
    s.channel_cap = f.r8;
    s.channel_reply_cap = f.r9;
    s.app_binding = binding;
    if (graphical) {
        graphical_roots[slot - 2] = handle(slot);
        s.parent_pid = states[1].generation * states.len + 2;
    } else if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) s.tty_signal_owner_generation = caller.generation;
    launchStack(s, &record.args, image);
    for (&states) |*owner| aliases(owner, false);
    publishSustained();
    result(caller, @intCast(handle(slot)));
    return select();
}

// Only the opt-in development console may target a committed direct child. The
// authenticated Rust owner holds foreground policy, never a numeric group ID.
fn terminalForegroundChild(slot: usize) bool {
    if (!@hasDecl(@import("build_options"), "native_development_terminal") or !@import("build_options").native_development_terminal) return false;
    if (slot < 2 or slot > hashLastSlot() or !hashRootValid()) return false;
    const root = &states[1];
    const child = &states[slot];
    return child.admitted and !child.terminal and child.ready and
        child.parent_pid == root.generation * states.len + 2 and
        child.tty_signal_owner_generation == null and
        appBindingValid(&child.app_binding, slot, child.generation, child.admitted, child.terminal, child.app_binding.clock) and
        child.app_binding.reader == root.app_binding.reader and child.app_binding.writer == root.app_binding.writer and child.app_binding.epoch == root.app_binding.epoch and
        child.image_commit.sequence != 0 and child.image_commit.image == 0xc004 and child.image_commit.terminal_tool and !child.image_commit.pending;
}

// Completes only the checked foreground child. Pending signal state and
// execution backing retire through the ordinary stopped-context path.
fn finishForegroundChild(slot: usize) void {
    const target = &states[slot];
    if (channel_profile) closeChannels(slot);
    target.status = 2;
    target.terminal_kind = 4;
    target.terminal = true;
    target.revision += 1;
    if (io_profile) {
        target.stream_closed = @splat(true);
        target.input.reader_closed = true;
    }
    target.memory_cap = 0;
    target.entropy_grant.selector = 0;
    stopContexts(target);
    notifyParent(target);
    publishSustained();
    var note: [100]u8 = undefined;
    serial.write(std.fmt.bufPrint(&note, "NATIVE terminal slot={d} generation={d} kind=4 detail=2\n", .{ slot, target.generation }) catch unreachable);
}

// One selected relationship, recorded by ordinary app admission. IF=0 spans
// current disposition classification and pending-bit publication; no lease.
fn ttySignalOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if (!@import("build_options").native_tty_signal_probe) {
        result(caller, -38);
        return select();
    }
    if (f.rsi != 2 or f.rdx > 1 or f.r10 | f.r8 | f.r9 != 0) {
        result(caller, -22);
        return select();
    }
    if (active != supervisorSlot() or !caller.admitted or caller.terminal) {
        result(caller, -13);
        return select();
    }
    if (f.rdi == handle(active)) {
        result(caller, -13);
        return select();
    }
    const slot = lookup(f.rdi) orelse {
        result(caller, -3);
        return select();
    };
    const target = &states[slot];
    if (!target.admitted or target.terminal) {
        result(caller, -3);
        return select();
    }
    const foreground_child = terminalForegroundChild(slot);
    // The graphical shell checks ISIG before readiness. Its supervisor can
    // query the disposition, but cannot post to it through this exception.
    const graphical_probe = visible_host and handoff == .terminal and
        Console.modeProbe(graphical_roots, slot, f.rdi, f.rdx != 0) and
        target.image_commit.sequence == 0 and hashParentSlot(slot) == 1 and hashProcessValid(slot, true);
    // Foreground children already passed the import profile's binding check.
    // Only the original shell relationship uses the smaller legacy geometry.
    if (!processSlot(slot) or threadedSlot(slot) or
        (!foreground_child and !graphical_probe and (target.tty_signal_owner_generation != caller.generation or
            !(if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless) target.app_binding.validDiskless(slot, target.generation, target.admitted, target.terminal, target.app_binding.clock) else target.app_binding.valid(slot, target.generation, target.admitted, target.terminal, target.app_binding.clock)))))
    {
        result(caller, -13);
        return select();
    }
    if (foreground_child and (target.signal_actions.action(2) catch unreachable) == .default) {
        // Preserve a masked occurrence until this exact child is selected with
        // SIGINT unblocked. No target is executed inside the owner's syscall.
        if (target.context().signal_mask & 2 != 0) {
            const outcome: i64 = if (f.rdx == 0 or target.signal_actions.pending & 2 == 0) 1 else 2;
            if (f.rdx == 1) target.signal_actions.post(2) catch unreachable;
            result(caller, outcome);
            return select();
        }
        if (f.rdx == 1) {
            finishForegroundChild(slot);
        }
        result(caller, 3);
        return select();
    }
    if (graphical_probe and !graphical_probed[slot - 2]) {
        graphical_probed[slot - 2] = true;
        serial.write(if (slot == 2) "NATIVE PTY mode slot=2\n" else "NATIVE PTY mode slot=3\n");
    }
    const outcome = target.signal_actions.ttySigint(f.rdx == 1) catch {
        result(caller, -95);
        return select();
    };
    result(caller, outcome);
    return select();
}

fn appClockOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (!ordinaryAppEnabled()) {
        result(s, -38);
    } else if (!appBindingValid(&s.app_binding, active, s.generation, s.admitted, s.terminal, f.rdi)) {
        result(s, -13);
    } else if (f.rsi | f.rdx | f.r10 | f.r8 | f.r9 != 0) {
        result(s, -22);
    } else if (!@import("build_options").native_clock or @import("build_options").native_clock_ticks) {
        result(s, -38);
    } else {
        const now = monotonicRead() catch |err| {
            result(s, switch (err) {
                error.Unavailable => -38,
                error.Regression => -5,
                error.Overflow => -75,
            });
            return select();
        };
        result(s, if (now > std.math.maxInt(i64)) -75 else @intCast(now));
    }
    return select();
}

// Complete user record copy and validation precede any slot/generation mutation.
// Request then reply. Caller ownership has already been checked and both
// transfers commit with interrupts masked. Restart uses its next private seed.
fn networkLaunch(f: *const Frame) bool {
    if (firewall_restart) return Firewall.restartLaunchAllowed(&channels, &states, .{ .op = f.rax, .image = f.rsi, .slot = @intCast(f.rdx), .reader = f.r8, .writer = f.r9 }, reclaimed, Net.restartReady());
    if (firewall) return Firewall.launchAllowed(&channels, &states, .{ .op = f.rax, .image = f.rsi, .slot = @intCast(f.rdx), .reader = f.r8, .writer = f.r9 });
    if (socket_link and f.rdx == 2) {
        if (f.rsi != 0xc003) return false;
        // No endpoints for the probes before admission and after reclaim.
        if (states[2].generation == 2)
            return f.rax == 0x23000 and reclaimed == 4 and Net.cleaned() and
                (!@import("build_options").native_network_demo or Net.stoppedWithRx());
        if (!networkOwner(0) or !networkOwner(1) or
            channels[2].lookup(1, 0xd1020101) != 0 or channels[3].lookup(1, 0xd1030102) != 1) return false;
        if (states[2].generation == 0) return f.rax == 0x23000 and reclaimed == 0;
        return states[2].generation == 1 and reclaimed == 1 and f.rax == 0x23002 and
            f.r8 == 0xd1030101 and f.r9 == 0xd1020102;
    }
    if (!socket_link and f.rdx == 1 and states[1].generation == 1)
        return f.rax == 0x23000 and f.rsi == 0xc002 and reclaimed == 2;
    if (f.rax != 0x23002 or states[@intCast(f.rdx)].generation != 0) return false;
    if (f.rdx == 0)
        return f.rsi == 0xc001 and f.r8 == channels[0].cap(0) and f.r9 == channels[1].cap(1) and
            @import("../../native_channel.zig").connectionPair(channels[0..2], active, f.r8, f.r9) != null;
    // The socket service launch also delegates the fixed, unused client pair.
    if (socket_link and @import("../../native_channel.zig").connectionPair(channels[2..4], active, 0xd1020101, 0xd1030102) == null)
        return false;
    return f.rdx == 1 and f.rsi == 0xc002 and f.r8 == channels[1].cap(0) and f.r9 == channels[0].cap(1) and
        networkOwner(0);
}

// The launcher assigns each worker the reader of its own channel and
// the writer of the opposite channel. Either close withdraws the binding.
fn networkOwner(comptime slot: usize) bool {
    const s = &states[slot];
    return s.admitted and !s.terminal and s.generation >= 1 and s.generation <= (if (firewall_restart) @as(u64, 2) else 1) and
        channels[slot].lookup(slot, s.channel_cap) == 0 and
        channels[1 - slot].lookup(slot, s.channel_reply_cap) == 1;
}

// Additional restrictions on the ordinary lifecycle gates. The process
// channels carry Owner RPCs, not the pipe bytes as ambient kernel grants.
// No path or service lookup here. The supervisor streams its authorized
// executable into the otherwise inaccessible third desktop cache. IF=0
// protects the whole grant check and the copy of each bounded fragment.
fn imageOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    const rc: i64 = blk: {
        if (active != supervisorSlot() or !caller.admitted or caller.terminal or f.rdi != 0xa001) break :blk -13;
        if (f.r9 != 0 or (f.rax != 0x2300d and f.rdx | f.r10 | f.r8 != 0)) break :blk -22;
        if (f.rax == 0x2300c) break :blk staged.begin(f.rsi);
        if (!staged.matches(f.rsi)) break :blk -9;
        switch (f.rax) {
            0x2300d => {
                if (!staged.accepts(f.r8, f.r10)) break :blk -22;
                const out = third_bytes[staged.used..][0..f.r10];
                if (!readUserBytes(caller, f.rdx, out)) {
                    @memset(out, 0);
                    break :blk -14;
                }
                staged.used += out.len;
            },
            0x2300e => {
                if (staged.sealed) break :blk -16;
                third_image = staged.seal(third_bytes[0..staged.size]) catch break :blk -8;
                third_len = staged.size;
            },
            0x2300f => {
                staged.revoke(&third_bytes);
                third_len = 0;
                third_image = undefined;
            },
            else => break :blk -22,
        }
        break :blk 0;
    };
    result(caller, rc);
    return select();
}
fn desktopOperationAllowed(f: *const Frame) bool {
    if (f.rax >= 0x23003 and f.rax <= 0x23005) return true; // existing freeze protocol
    if (active != supervisorSlot() or !states[active].admitted or states[active].terminal or f.rdi != 0xa001)
        return false;
    const root = &states[1];
    const child = &states[2];
    switch (f.rax) {
        0x23002, 0x23006 => {
            if (f.rax == 0x23002) {
                if (visible_peer and !State.runtimeImage(f.rsi)) return false;
                if (State.runtimeImage(f.rsi)) {
                    if (f.rdx != 0 and State.launchDestination(f) == null) return false;
                } else if (f.rsi != 0xc001 or f.rdx != 1 or root.generation != 0 or child.admitted) return false;
            } else {
                const from = lookup(f.rsi) orelse return false;
                if (!processSlot(from) or states[from].terminal or (f.rdx != 0 and (from != 1 or f.rdx != 2))) return false;
            }
            if (desktop_network_peer and f.rax == 0x23002 and DesktopNet.role(@intCast(f.rdx)))
                return DesktopNet.launch(channels[0..channelCount()], states[0..workerCount()], active, visible_epoch, @intCast(f.rdx), f.r8, f.r9);
            if (visible_peer and f.rax == 0x23002 and f.rdx == 8)
                return f.r8 == 0 and f.r9 == 0;
            const pair = @import("../../native_channel.zig").connectionPair(channels[0 .. channelCount() - 2], active, f.r8, f.r9) orelse return false;
            return !pair.request.read_started and !pair.request.write_started and
                !pair.reply.read_started and !pair.reply.write_started;
        },
        0x23007, 0x23008, 0x23009 => {
            const slot = lookup(f.rsi) orelse return false;
            if (!processSlot(slot)) return false;
            if (slot == 1) return manager_restart_pin.manager(desktop_restart, visible_epoch, states[slot].generation, states[slot].image_commit.sequence, f.rax);
            if (f.rax == 0x23008) return true;
            const target = &states[slot];
            // A supervisor launch has no application parent. A committed
            // image is private and may be published after grant revocation.
            if (f.rax == 0x23009 and target.image_commit.image > 0xffffffff) return target.image_commit.pending;
            if (f.rax == 0x23007 and State.runtimeImage(f.rdx)) return true;
            for (1..workerCount()) |parent| {
                const source = &states[parent];
                if (parent == slot or parent == supervisorSlot() or !source.admitted or source.terminal or target.parent_pid != source.pid(parent)) continue;
                return if (f.rax == 0x23007) f.rdx == 0xc002 and target.image_commit.sequence == 0 else target.image_commit.pending;
            }
            return false;
        },
        else => return false,
    }
}

fn launchOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if (@hasDecl(@import("build_options"), "native_zsh_file_exec") and @import("build_options").native_zsh_file_exec) {
        result(caller, -13);
        return select();
    }
    const runtime = @hasDecl(State, "runtimeImage") and State.runtimeImage(f.rsi);
    const destination = if (runtime) State.launchDestination(f) orelse {
        result(caller, -28);
        return select();
    } else f.rdx;
    var failure: i64 = 0;
    const seat = visible_peer and runtime and destination == 8;
    const paired = f.rax == 0x23002 and !seat;
    const transferring = f.rax == 0x23001 or paired;
    if (x11_probe and !X11Probe.permitted(f.rax, f.rsi, f.rdx)) {
        result(caller, -13);
        return select();
    }
    if (!processSlot(@intCast(destination)) or active != supervisorSlot() or f.rdi != 0xa001 or (!runtime and f.rsi != 0xc001 and f.rsi != 0xc002 and !(program_profile and f.rsi == 0xc003)) or (transferring and ownedChannel(active, f.r8) == null) or (paired and (f.r8 == f.r9 or ownedChannel(active, f.r9) == null))) {
        failure = -13;
    } else if (destination >= workerCount() or (!transferring and f.r8 != 0) or (!paired and f.r9 != 0)) {
        failure = -22;
    } else if (states[@intCast(destination)].admitted) {
        failure = -16;
    } else if (states[@intCast(destination)].generation >= lifetimeLimit()) {
        failure = -28;
    }
    if ((loopback or virtio_net) and failure == 0 and !networkLaunch(f)) failure = -13;
    const desktop = @hasDecl(@import("build_options"), "native_desktop") and @import("build_options").native_desktop;
    var raw: [if (desktop) launch.query_record_size else launch.record_size]u8 = undefined;
    if (failure == 0) {
        if (f.r10 > std.math.maxInt(u64) - raw.len) {
            failure = -14;
        } else for (&raw, 0..) |*v, i| {
            const p = byte(caller, @intCast(f.r10 + i), false) orelse {
                failure = -14;
                break;
            };
            v.* = p.*;
        }
    }
    if (failure != 0) {
        result(caller, failure);
        return select();
    }
    const args = (if (comptime desktop) launch.queryArguments(&raw) else launch.arguments(&raw)) catch {
        result(caller, -22);
        return select();
    };
    const slot: usize = @intCast(destination);
    const s = &states[slot];
    const second = f.rsi == 0xc002;
    const third = runtime or (program_profile and f.rsi == 0xc003);
    const image = if (third) &third_image else if (second) &second_image else &service_image;
    if (!imagePreflight(s, image)) {
        result(caller, -12);
        return select();
    }
    if (desktop_restart and slot == 1) manager_restart_pin = DesktopRestart.Pin.init(third_bytes[0..third_len], @ptrCast(&raw));
    const generation = s.generation + 1;
    if (firewall_restart and slot == 0 and generation == 2 and !Net.rearm()) {
        result(caller, -5);
        return select();
    }
    resetState(s);
    s.generation = generation;
    const entropy: []const u8 = if (firewall_restart) bootstrap[(generation - 1) * 80 ..][0..80] else &bootstrap;
    load(s, if (third) third_bytes[0..third_len] else if (second) second_bytes[0..second_len] else service_bytes[0..service_len], image, entropy, slot);
    // Explicit service launches join the live manager's session. getppid
    // must agree with the descriptor greeting. This label grants no rights.
    if ((installed_probe or visible_peer) and runtime and f.rdx != 0) s.parent_pid = states[1].pid(1);
    if (transferring) {
        require(ownedChannel(active, f.r8).?.transfer(active, f.r8, slot));
        s.channel_cap = f.r8;
    }
    if (paired) {
        require(ownedChannel(active, f.r9).?.transfer(active, f.r9, slot));
        s.channel_reply_cap = f.r9;
    }
    if (desktop_network_peer and slot == DesktopNet.protocol) {
        require(channels[14].transfer(active, DesktopNet.endpoint(14, 0), slot));
        require(channels[15].transfer(active, DesktopNet.endpoint(15, 1), slot));
    }
    // Commit the preflighted socket client pair in the same trap as the
    // service's driver endpoints. No device selector reaches the client.
    if (virtio_net and @import("build_options").native_socket_link and slot == 1) {
        require(channels[2].transfer(active, channels[2].cap(0), slot));
        require(channels[3].transfer(active, channels[3].cap(1), slot));
        if (firewall) for ([_]usize{ 4, 6 }) |first| {
            require(channels[first].transfer(active, channels[first].cap(0), slot));
            require(channels[first + 1].transfer(active, channels[first + 1].cap(1), slot));
        };
    }
    launchStack(s, &args, image);
    if (visible_peer and (slot == 3 or slot == 8)) bindSeat(s, slot);
    for (&states) |*owner| aliases(owner, false);
    if (@hasDecl(State, "traceImage") and runtime) s.traceImage("launch", slot);
    publishSustained();
    result(caller, @intCast(handle(slot)));
    return select();
}
fn launchStack(s: *State, args: anytype, image: *const elf.Image) void {
    const import = @TypeOf(args.*) == launch.ImportArguments;
    const query = import or @TypeOf(args.*) == launch.QueryArguments;
    const package = @TypeOf(args.*) == launch.PackageArguments;
    const strings = if (package or query) launch.package_launch_strings_address else launch.launch_strings_address;
    if (query) {
        copy(s, strings, &args.strings);
    } else {
        for (&args.strings, 0..) |*value, i| copy(s, strings + i * 32, value);
    }
    if (@hasDecl(State, "runtimeImage") and s.shared()) s.thread_cap = 0x50000000 | (s.generation << 8) | (backingOwner(s) + 1);
    var auxiliary = launch.StackAuxiliary{
        .memory = if (@import("build_options").native_memory) s.memory_cap else null,
        .reader = if (s.channel_cap != 0) s.channel_cap else null,
        .writer = if (s.channel_reply_cap != 0) s.channel_reply_cap else null,
    };
    if (@hasDecl(State, "runtimeImage") and s.shared()) auxiliary.thread = s.thread_cap;
    if (s.app_binding.bound() and !(@hasDecl(@import("build_options"), "native_zsh_terminfo") and @import("build_options").native_zsh_terminfo)) {
        const startup = s.app_binding.startup();
        copy(s, App.startup_address, &startup);
        auxiliary.startup = .{ .tag = App.startup_tag, .address = App.startup_address };
    }
    var plan = (if (import) launch.importStack(args, image, auxiliary) else if (query) launch.queryStack(args, image, auxiliary) else if (package) launch.packageStack(args, image, auxiliary) else launch.stack(args, image, auxiliary)) catch unreachable;
    defer @memset(std.mem.asBytes(&plan), 0);
    for (plan.words[0..plan.len], 0..) |value, i| word(s, launch.launch_stack_pointer + i * 8, value);
}

fn channelOperation(f: *const Frame) *const Frame {
    const s = &states[active];
    if (f.rax == 0x24004 and !channelWaitEnabled()) {
        result(s, -38);
        return select();
    }
    if (f.rax == 0x24000) {
        if (desktop_network_peer and f.rsi == 1) {
            if (active != supervisorSlot() or !s.admitted or s.terminal or s.on_child or f.rdi != 0xd001 or visible_epoch != 1 or
                f.rdx | f.r10 | f.r8 | f.r9 != 0 or channels.len < DesktopNet.channel_end) {
                result(s, -13); return select();
            }
            const created = DesktopNet.create(channels[0..channelCount()], active);
            result(s, created.status);
            if (created.status >= 0) s.context().frame.rdx = created.writer;
            return select();
        }
        const factory_range = if (!combined_profile) null else if (@hasDecl(State, "runtimeChannelRange")) State.runtimeChannelRange(f.rdi) else FsRoles.channelRange(f.rdi);
        if (active != supervisorSlot() or (if (combined_profile) factory_range == null else f.rdi != 0xd001)) {
            result(s, -13);
            return select();
        }
        if (f.rsi != 0 or f.rdx != 0 or f.r10 != 0 or f.r8 != 0 or f.r9 != 0) {
            result(s, -22);
            return select();
        }
        if (firewall_restart and !Firewall.createAllowed(&channels, &states, reclaimed, Net.restartReady())) {
            result(s, -13);
            return select();
        }
        var free: ?*@import("../../native_channel.zig").Channel = null;
        var busy = false;
        const range = if (combined_profile) factory_range.? else FsRoles.ChannelRange{ .first = 0, .end = channelCount() };
        for (channels[range.first..range.end], range.first..) |*c, index| {
            if (desktop_network_peer and DesktopNet.reserved(index)) continue;
            if (c.owners[0] != null or c.owners[1] != null) {
                busy = true;
                continue;
            }
            if (c.generation < (if (combined_profile and range.first != 0) @as(u64, 3) else if (cc_development) @as(u64, 192) else if (importEnabled()) @as(u64, 96) else lifetimeLimit())) {
                free = c;
                break;
            }
        }
        const selected = free orelse {
            result(s, if (busy) -16 else -28);
            return select();
        };
        // Probe the retired endpoints with the same owner after rebinding,
        // when a generation error would otherwise authorize the old handle.
        const replacement = (visible_host or visible_peer) and visible_epoch == 2 and selected.generation != 0;
        const prior = if (replacement) [2]u64{ selected.cap(0), selected.cap(1) } else undefined;
        const r = if (cc_development and range.first == 0) selected.createDevelopmentCc(active) else if (importEnabled() and range.first == 0) selected.createImport(active) else if (sustained) selected.createSustained(active) else if (pipeline_session and (!combined_profile or range.first == 0)) selected.createSession(active) else selected.create(active);
        result(s, r);
        if (r >= 0) {
            if (replacement) {
                for (prior) |old| require(ownedChannel(active, old) == null);
            }
            s.context().frame.rdx = selected.cap(1);
            publishSustained();
        }
        return select();
    }
    const endpoint = @import("../../native_channel.zig").findEndpoint(channels[0..channelCount()], active, f.rdi) orelse {
        result(s, -13);
        if (af09_enabled and f.rax == 0x24003 and active == 6) af09CloseFailed(f.rdi, -13);
        return select();
    };
    const selected = endpoint.channel;
    const end = endpoint.end;
    if (f.rax == 0x24004) {
        // A channel wait parks the entire domain. Do not strand a runnable peer.
        if ((@import("build_options").native_service_channel_wait and s.on_child) or
            (@hasDecl(State, "threadBusy") and s.threadBusy()))
        {
            result(s, -22);
            return select();
        }
        if (f.rsi | f.rdx | f.r10 | f.r8 | f.r9 != 0) {
            result(s, -22);
        } else if (s.channel_wait.begin(selected, active, f.rdi, channelInterrupted(s))) |done| {
            result(s, done);
        } else {
            // IF=0 spans readiness check, registration and scheduler exclusion.
            traceStorageChannelWait(active, "park", 0);
            rotate();
        }
        return select();
    }
    if (f.r10 != 0 or f.r8 != 0 or f.r9 != 0 or f.rdx > 256 or (f.rax == 0x24003 and (f.rsi != 0 or f.rdx != 0))) {
        result(s, -22);
        return select();
    }
    if (f.rax == 0x24003) {
        // The demo also depends on the protocol service retaining its grants.
        if (desktop_network_peer and ((active == DesktopNet.protocol and
            (f.rdi == DesktopNet.endpoint(12, 1) or f.rdi == DesktopNet.endpoint(13, 0))) or
            (active == DesktopNet.driver and (f.rdi == DesktopNet.endpoint(12, 0) or f.rdi == DesktopNet.endpoint(13, 1))))) _ = Net.stop();
        if (virtio_net and (active == 0 or (@import("build_options").native_network_demo and active == 1 and
            (!firewall or Firewall.serviceDriverEndpointAt(f.rdi, states[active].generation))))) _ = Net.stop();
        const queued_before_close = selected.stream.count;
        const closed = selected.close(active, f.rdi);
        if (af09_enabled) af09Closed(selected, queued_before_close, closed);
        result(s, closed);
        if (closed == 0) publishSustained();
        return select();
    }
    const reading = f.rax == 0x24001;
    if ((reading and end != 0) or (!reading and end != 1)) {
        result(s, -9);
        return select();
    }
    const count: usize = @intCast(@min(f.rdx, 16));
    if (f.rsi > std.math.maxInt(u64) - count) {
        result(s, -14);
        return select();
    }
    if (count == 0) {
        result(s, 0);
        return select();
    }
    const buffer = channelBuffer(s, @intCast(f.rsi), count, reading) orelse {
        result(s, -14);
        return select();
    };
    if (!reading and selected.stream.reader_closed) {
        result(s, -32);
        return select();
    }
    const amount = @min(count, if (reading) selected.stream.count else 32 - selected.stream.count);
    if (amount == 0) {
        const transfer_status: i64 = if (reading and selected.stream.sealed) 0 else -11;
        result(s, transfer_status);
        if (af09_enabled) af09Transfer(selected, reading, 0, transfer_status);
        if (visible_peer) return resumeFrame(!buffer.remapped);
        return select();
    }
    require(selected.stream.transfer(reading, buffer.first, buffer.second, amount));
    if (reading) selected.read_started = true else selected.write_started = true;
    if (amount > 0) publishSustained();
    result(s, @intCast(amount));
    if (af09_enabled) af09Transfer(selected, reading, amount, @intCast(amount));
    if (visible_peer) {
        peer_fragments +|= 1;
        return resumeFrame(!buffer.remapped);
    }
    channelHandoff(selected, reading, amount);
    return select();
}

fn channelHandoff(c: *const @import("../../native_channel.zig").Channel, reading: bool, amount: usize) void {
    if (!importEnabled()) return;
    const peer = c.handoffPeer(import_channel_phase, active, supervisorSlot(), reading, amount) orelse return;
    if (peer >= states.len or !states[active].admitted or states[active].terminal or !states[peer].admitted or states[peer].terminal) return;
    // The caller's active context already holds its committed positive result.
    // Normal rotation retains all wait, freeze and context-selection rules.
    rotate();
}

fn ownedChannel(owner: usize, value: u64) ?*@import("../../native_channel.zig").Channel {
    const endpoint = @import("../../native_channel.zig").findEndpoint(channels[0..channelCount()], owner, value) orelse return null;
    return endpoint.channel;
}
fn closeChannels(owner: usize) void {
    // Exit, fault and forced stop all pass through here before slot reuse.
    if (partition_profile and owner == 0) partition_owner.revoke(partitionDriver());
    if (claim_profile and owner == 0) disk_claim.revoke();
    if (metadata_profile and owner == 0) metadata_owner.revoke(metadataDriver());
    for (channels[0..channelCount()]) |*c| {
        const before = c.stream.count;
        c.closeOwner(owner);
        if (af09_enabled and af09.bound and af09Matches(c, 0) and before > c.stream.count) af09Row(13, 2, 0, before - c.stream.count, af09.late_read);
    }
}

fn channelInterrupted(s: *const State) bool {
    if (!@import("build_options").native_signal_actions) return false;
    return s.signal_actions.interrupts(s.execution.signal_mask);
}

fn channelWaitEnabled() bool {
    return session_lifecycle or @import("build_options").native_service_channel_wait;
}
fn storagePrimaryWaiting(s: *const State) bool {
    return @import("build_options").native_service_channel_wait and s.channel_wait.endpoint != 0;
}
fn traceStorageChannelWait(owner: usize, phase: []const u8, status: i64) void {
    if (!@import("build_options").native_service_channel_wait) return;
    // A multi-MiB executable generates a successful wait per small IPC
    // transfer. Keep the bounded diagnostic stream for failures and exits.
    if (installed_probe and status == 0) return;
    if (quietRoutineWaits() and status == 0) return;
    // The traced ABI31 console shares UART with partial shell output. Keep the
    // machine row on its own line; old profiles retain their exact output.
    if (combined_owner_stack) serial.write("\n");
    var line: [128]u8 = undefined;
    serial.write(std.fmt.bufPrint(&line, "NATIVE STORAGE WAIT slot={d} generation={d} phase={s} status={d}\n", .{ owner, states[owner].generation, phase, status }) catch unreachable);
}
fn refreshChannelWaits() void {
    if (!channelWaitEnabled()) return;
    for (&states, 0..) |*s, owner| {
        if (!s.admitted or s.terminal or s.channel_wait.endpoint == 0) continue;
        const channel = ownedChannel(owner, s.channel_wait.endpoint);
        if (s.channel_wait.poll(channel, owner, channelInterrupted(s))) |done| {
            // Only a registered primary context receives this completion, once.
            s.execution.frame.rax = @bitCast(done);
            traceStorageChannelWait(owner, "wake", done);
        }
    }
}

fn refreshWait() void {
    if (!init_profile or !observation.occupied) return;
    const slot = lookup(observation.target);
    observation.refresh(total_ticks, if (slot) |i| states[i].revision else null);
}
fn waitOperation(f: *const Frame) *const Frame {
    const caller = &states[active];
    // A live service channel permits a tick sample only. No observation,
    // registration or control over other domains follows from this grant.
    if (f.rax == 0x25000 and f.rdi == caller.channel_cap and
        ((desktop_network_peer and active == DesktopNet.protocol and caller.generation == 1 and visible_epoch == 1 and DesktopNet.owns(channels[0..channelCount()], active, caller.channel_cap, caller.channel_reply_cap)) or
            (loopback and active == 0 and networkOwner(0)) or
            (ipv4_link and active == 1 and networkOwner(1))))
    {
        if (f.rsi | f.rdx | f.r10 | f.r8 | f.r9 != 0) {
            result(caller, -22);
        } else result(caller, @intCast(total_ticks));
        return select();
    }
    if (active != supervisorSlot() or f.rdi != 0xe001) {
        result(caller, -13);
        return select();
    }
    if (f.r8 != 0 or f.r9 != 0 or (f.rax != 0x25002 and (f.rdx != 0 or f.r10 != 0)) or (f.rax == 0x25000 and f.rsi != 0)) {
        result(caller, -22);
        return select();
    }
    refreshWait();
    if (f.rax == 0x25000) {
        result(caller, @intCast(total_ticks));
    } else if (f.rax == 0x25001 or f.rax == 0x25002) {
        const slot = lookup(f.rsi) orelse {
            result(caller, -9);
            return select();
        };
        const target = &states[slot];
        if (f.rax == 0x25001) {
            result(caller, @intCast(target.revision));
            caller.context().frame.rdx = if (target.terminal) target.status + 1 else 0;
            caller.context().frame.r8 = @intFromBool(target.ready);
        } else result(caller, observation.register(f.rsi, f.rdx, if (@import("build_options").native_init_skip_deadline) std.math.maxInt(u64) else f.r10, total_ticks, target.revision));
    } else if (!observation.valid(f.rsi)) {
        result(caller, -9);
    } else if (f.rax == 0x25005) {
        observation.occupied = false;
        result(caller, 0);
    } else {
        if (f.rax == 0x25004) observation.cancel(total_ticks);
        result(caller, @intCast(observation.status));
        caller.context().frame.rdx = observation.revision;
        caller.context().frame.r8 = observation.completed;
    }
    return select();
}
// This profile shuts down the entire BSP domain; it does not select a successor.
fn closeInit() noreturn {
    if (router_test) @panic("host fixture cannot close init");
    var live: usize = 0;
    var terminal: usize = 0;
    for (states[0..2]) |*s| if (s.admitted) {
        if (s.terminal) terminal += 1 else live += 1;
    };
    var note: [128]u8 = undefined;
    serial.write(std.fmt.bufPrint(&note, "NATIVE init closing live={d} terminal={d} queued={d} wait={d}\n", .{ live, terminal, channels[0].stream.count + channels[1].stream.count, @intFromBool(observation.occupied) }) catch "init closing\n");
    observation = .{};
    // Stop all user execution and detach roots before making backing writable.
    for (&states, 0..) |*s, i| {
        s.terminal = true;
        s.admitted = false;
        if (development_clock) s.development_clock_cap = 0;
        s.memory_cap = 0;
        s.entropy_grant.selector = 0;
        s.channel_cap = 0;
        s.channel_reply_cap = 0;
        s.app_binding = .{};
        if (@hasDecl(@import("build_options"), "native_tty_signal_probe") and @import("build_options").native_tty_signal_probe) s.tty_signal_owner_generation = null;
        s.root[0] = 0;
        closeChannels(i);
    }
    // The visible peer has no filesystem engine in slot zero. Its process
    // windows are sparse and can share read-only frames until the last drop.
    const owned = if (visible_peer) states[1..workerCount()] else states[0..];
    for (owned) |*s| aliases(s, true);
    for (owned) |*s| {
        if (visible_peer and s.shared()) {
            if (s.count != 0) s.releaseImage();
        } else {
            if (!@import("build_options").native_skip_zero) for (s.payload()) |*page| {
                @memset(page, 0);
            };
            for (s.payload()) |*page| for (page) |v| if (v != 0) {
                @panic("native init cleanup not zeroed");
            };
        }
        s.input = .{};
        @memset(&s.output, 0);
        @memset(&s.errors, 0);
        s.output_count = 0;
        s.errors_count = 0;
        s.context().fs = 0;
        s.context().clear_tid = 0;
        s.ready = false;
        s.revision = 0;
        s.status = 0;
        s.terminal_kind = 0;
    }
    for (channels[0..channelCount()]) |*c| {
        require(c.owners[0] == null and c.owners[1] == null);
        for (c.stream.bytes) |v| require(v == 0);
    }
    msr(0xc0000100, 0);
    serial.write(if (init_composed) "AETHER NATIVE INIT COMPOSED CLOSED\n" else if (init_large) "AETHER NATIVE INIT LARGE CLOSED\n" else "AETHER NATIVE INIT CLOSED\n");
    serial.halt();
}

fn sessionObservation(f: *const Frame) *const Frame {
    const caller = &states[active];
    if (active != supervisorSlot() or f.rdi != 0xa001) {
        result(caller, -13);
        return select();
    }
    if (session_observations == 3) {
        result(caller, -28);
        return select();
    }
    if (f.rdx != 176 or f.r8 | f.r9 != 0) {
        result(caller, -22);
        return select();
    }
    if (f.r10 != @as(u64, session_observations) + 1) {
        result(caller, -9);
        return select();
    }
    var raw: [176]u8 = undefined;
    if (f.rsi > std.math.maxInt(u64) - raw.len) {
        result(caller, -14);
        return select();
    }
    for (&raw, 0..) |*value, index| {
        const pointer = byte(caller, @intCast(f.rsi + index), false) orelse {
            result(caller, -14);
            return select();
        };
        value.* = pointer.*;
    }
    const record = @import("../../native_session_observation.zig").parse(&raw) catch {
        result(caller, -22);
        return select();
    };
    for (states[0..workerCount()]) |*worker| if (worker.admitted) {
        result(caller, -16);
        return select();
    };
    for (channels[0..channelCount()]) |*channel| if (channel.owners[0] != null or channel.owners[1] != null or channel.stream.count != 0) {
        result(caller, -16);
        return select();
    };
    if (reclaimed - session_report_reclaimed != @as(usize, record.copies) + 1) {
        result(caller, -22);
        return select();
    }
    var header: [100]u8 = undefined;
    serial.write(std.fmt.bufPrint(&header, "NATIVE SESSION generation={d} copies={d} execs={d} stdout=", .{ f.r10, record.copies, record.execs }) catch unreachable);
    const digits = "0123456789abcdef";
    for (record.stdout) |value| {
        const pair = [_]u8{ digits[value >> 4], digits[value & 15] };
        serial.write(&pair);
    }
    serial.write(" stderr=");
    for (record.stderr) |value| {
        const pair = [_]u8{ digits[value >> 4], digits[value & 15] };
        serial.write(&pair);
    }
    serial.write("\n");
    session_observations += 1;
    session_report_reclaimed = reclaimed;
    result(caller, 0);
    return select();
}

fn publishSustained() void {
    if (ownerEventsEnabled()) sustained_events.publish(total_ticks) catch @panic("native event sequence exhausted");
}

fn refreshSustained() void {
    if (!ownerEventsEnabled()) return;
    sustained_events.poll(total_ticks, !storageLifetime() and !console_closed and serial.inputReady());
    if (sustained_events.take()) |completion| {
        const owner = &states[supervisorSlot()];
        result(owner, switch (completion.outcome) {
            .event => 0,
            .deadline => -110,
            .cancelled => -125,
        });
        owner.context().frame.rdx = completion.sequence;
        owner.context().frame.r8 = completion.tick;
        if (af09_enabled and af09.observed) af09RowAt(.{ .phase = 11, .slot = supervisorSlot(), .gen = owner.generation, .seq = completion.sequence, .tick = completion.tick, .deadline = af09.deadline, .status = @bitCast(owner.context().frame.rax) });
        if (storageLifetime()) {
            var note: [128]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE STORAGE wake tick={d} outcome={s}\n", .{ completion.tick, @tagName(completion.outcome) }) catch unreachable);
        }
    }
}

// IF=0 serializes the caller checks, snapshot comparison and scheduler publication.
fn sustainedOperation(f: *const Frame) *const Frame {
    const owner = &states[active];
    const halt = f.rax == 0x2a002;
    if (active != supervisorSlot() or f.rdi != (if (halt) @as(u64, 0xf002) else 0xe002)) {
        result(owner, -13);
        return select();
    }
    if (f.r10 != 0 or f.r8 != 0 or f.r9 != 0 or (f.rax != 0x2a001 and f.rdx != 0) or (f.rax == 0x2a000 and f.rsi != 0)) {
        result(owner, -22);
        return select();
    }
    if (halt) {
        if (storageLifetime()) {
            result(owner, -38);
            return select();
        }
        if (f.rsi != 0) {
            result(owner, -38);
            return select();
        }
        const storage_busy = if (@hasDecl(@import("build_options"), "native_rescue_diskless") and @import("build_options").native_rescue_diskless)
            !block_closed or block_count != 0 or block_rights != 0 or block_recipient != null or states[0].generation != 0 or reclaimed != (if (@hasDecl(@import("build_options"), "native_rescue_tools") and @import("build_options").native_rescue_tools) 1 + states[2].generation else 1)
        else if (installed_profile)
            partition_owner.phase != .closed or states[0].generation != 1 or states[0].terminal_kind != 1 or states[0].status != 0
        else
            combined_profile and !block_closed;
        var busy = sustained_events.occupied or !console_closed or storage_busy or (inventory_profile and !inventory_closed);
        // Desktop's dynamic table spans the live supervisor at slot six.
        // Only the other domains need to be gone before the Owner can halt.
        for (states[0..workerCount()], 0..) |*worker, slot| {
            if (slot != supervisorSlot()) busy = busy or worker.admitted;
        }
        if (desktop_profile) busy = busy or staged.size != 0 or frames.free != frames.total or deferred_pages != 0 or frames.duplicates != 0;
        for (channels[0..channelCount()]) |*channel| busy = busy or channel.owners[0] != null or channel.owners[1] != null or channel.stream.count != 0;
        if (busy) {
            result(owner, -16);
            return select();
        }
        var note: [128]u8 = undefined;
        serial.write(std.fmt.bufPrint(&note, "NATIVE init halted ticks={d} idle={d} reclaimed={d}\n", .{ total_ticks, idle_ticks, reclaimed }) catch unreachable);
        if (af09_enabled) {
            af09Row(23, active, 0, 0, 0);
            if (af09_mode.negative()) af09Fail(active, -6);
        }
        if (combined_profile) serial.write("AETHER NATIVE BLOCK PASS\n");
        // The operator controls UART text. Confirm the checked host halt on
        // a separate, write-only QEMU port that no user task can access.
        if (visible_host and @import("build_options").native_personal_vm)
            serial.out(0x505, 0x53);
        serial.halt();
    }
    if (f.rax == 0x2a000) {
        result(owner, 0);
        owner.context().frame.rdx = sustained_events.sequence;
        owner.context().frame.r8 = total_ticks;
        if (af09_enabled and af09.query_positive and !af09.observed) {
            if (af09.beginDrain(total_ticks)) af09Row(9, active, 0, 0, 0) else af09Fail(active, -4);
        }
        if (storageLifetime()) {
            var note: [128]u8 = undefined;
            serial.write(std.fmt.bufPrint(&note, "NATIVE STORAGE observe tick={d}\n", .{total_ticks}) catch unreachable);
        }
        return select();
    }
    if (af09_enabled and af09BeforePark(f)) {
        rotate();
        return select();
    }
    sustained_events.park(f.rsi, total_ticks, if (f.rdx == 0) null else f.rdx, !storageLifetime() and !console_closed and serial.inputReady()) catch |err| {
        result(owner, switch (err) {
            error.Busy => -16,
            error.FutureSequence => -22,
            error.Exhausted => -28,
        });
        return select();
    };
    if (storageLifetime()) {
        var note: [128]u8 = undefined;
        serial.write(std.fmt.bufPrint(&note, "NATIVE STORAGE park tick={d} deadline={d}\n", .{ total_ticks, f.rdx }) catch unreachable);
    }
    refreshSustained();
    if (sustained_events.parked()) rotate();
    return select();
}

test "native teardown clear-TID wakes a matching parent once and preserves an unrelated wait" {
    if (!@import("build_options").native_thread_pair) return error.SkipZigTest;
    const s = try std.testing.allocator.create(State);
    defer std.testing.allocator.destroy(s);
    s.* = .{};
    s.count = 1;
    s.pages[0] = .{ .address = 0x4000, .flags = 7 };
    @memset(&s.backing[0], 0xa5);
    const saved_ticks = total_ticks;
    defer total_ticks = saved_ticks;
    total_ticks = 10;
    s.children[0] = .{ .used = true, .running = true, .id = 11 };
    s.children[1] = .{ .used = true, .running = true, .id = 19 };
    s.on_child = true;
    s.selected_child = 1;
    s.child().execution.clear_tid = 0x4ffc;
    s.backing[0][4092..].* = .{ 19, 0, 0, 0 };
    const peer = &s.children[0].execution;
    try std.testing.expectEqual(0, peer.wait.parkIndefinite(0x4ff8, 0xa5a5a5a5, 0xa5a5a5a5, 2));
    const pending = peer.wait;
    try std.testing.expectEqual(0, s.execution.wait.park(0x4ffc, 19, 19, 3, 8));

    clearTid(s, &s.child().execution);
    try std.testing.expectEqual(0, s.child().execution.clear_tid);
    try std.testing.expectEqual(0xa5, s.backing[0][4091]);
    try std.testing.expectEqualSlices(u8, &.{ 0, 0, 0, 0 }, s.backing[0][4092..]);
    try std.testing.expectEqualDeep((Execution{}).wait, s.execution.wait);
    try std.testing.expectEqual(0, s.execution.frame.rax);
    try std.testing.expectEqual(7, s.execution.frame.rdx);
    try std.testing.expectEqualDeep(pending, peer.wait);

    // Reusing the word must not let repeated cleanup wake a new registration.
    s.backing[0][4092] = 27;
    try std.testing.expectEqual(0, s.execution.wait.parkIndefinite(0x4ffc, 27, 27, 10));
    clearTid(s, &s.child().execution);
    try std.testing.expectEqual(27, s.backing[0][4092]);
    try std.testing.expectEqual(0x4ffc, s.execution.wait.address);
}

test "native teardown clear-TID wakes all matching contexts subject to deadline precedence" {
    if (!@import("build_options").native_thread_pair) return error.SkipZigTest;
    const s = try std.testing.allocator.create(State);
    defer std.testing.allocator.destroy(s);
    s.* = .{};
    s.count = 1;
    s.pages[0] = .{ .address = 0x4000, .flags = 7 };
    const saved_ticks = total_ticks;
    defer total_ticks = saved_ticks;
    total_ticks = 10;
    for ([_]u64{ 10, 11 }) |deadline| {
        s.execution = .{ .frame = .{ .rax = 99 } };
        s.children[0] = .{ .used = true, .running = true, .id = 11 };
        s.children[1] = .{ .used = true, .running = true, .id = 19 };
        const exiting = &s.children[0].execution;
        const peer = &s.children[1].execution;
        peer.frame.rax = 99;
        exiting.clear_tid = 0x4010;
        s.backing[0][16] = 11;
        try std.testing.expectEqual(0, s.execution.wait.park(0x4010, 11, 11, 2, deadline - 2));
        try std.testing.expectEqual(0, peer.wait.parkIndefinite(0x4010, 11, 11, 4));
        clearTid(s, exiting);
        try std.testing.expectEqual(0, s.backing[0][16]);
        try std.testing.expectEqual(0, exiting.clear_tid);
        try std.testing.expectEqual(0, s.execution.wait.address);
        try std.testing.expectEqual(0, peer.wait.address);
        const status: i64 = if (deadline == 10) -110 else 0;
        try std.testing.expectEqual(status, @as(i64, @bitCast(s.execution.frame.rax)));
        try std.testing.expectEqual(8, s.execution.frame.rdx);
        try std.testing.expectEqual(0, peer.frame.rax);
        try std.testing.expectEqual(6, peer.frame.rdx);
    }
}

test "native teardown domain stop cancels waits and drops pins before retirement" {
    if (!@import("build_options").native_thread_pair) return error.SkipZigTest;
    const s = try std.testing.allocator.create(State);
    defer std.testing.allocator.destroy(s);
    s.* = .{};
    s.terminal = true;
    s.status = 143;
    s.generation = 3;
    s.thread_cap = 55;
    s.frozen = true;
    s.app_binding = .{ .clock = 1, .reader = 2, .writer = 3, .epoch = 4 };
    s.channel_wait.endpoint = 77;
    s.on_child = true;
    s.selected_child = 1;
    s.child_admissions = 2;
    s.children[0] = .{ .used = true, .running = true, .id = 11 };
    s.children[1] = .{ .used = true, .running = true, .id = 19 };

    // Parent registration straddles adjacent virtual pages in reversed backing slots.
    s.count = 2;
    s.pages[0] = .{ .address = 0x5000, .flags = 7 };
    s.pages[1] = .{ .address = 0x4000, .flags = 7 };
    @memset(&s.backing[0], 0xa5);
    @memset(&s.backing[1], 0x5a);
    s.execution.clear_tid = 0x4ffe;
    s.children[0].execution.clear_tid = 0x4010;
    s.children[1].execution.clear_tid = 0x5020;
    try std.testing.expectEqual(0, s.execution.wait.parkIndefinite(0x4010, 11, 11, 0));
    try std.testing.expectEqual(0, s.children[0].execution.wait.park(0x5040, 1, 1, 0, 5));
    try std.testing.expectEqual(0, s.children[1].execution.wait.parkIndefinite(0x4010, 11, 11, 0));
    const saved_ticks = total_ticks;
    defer total_ticks = saved_ticks;
    total_ticks = 3;

    // The parent cancels before child 0 clears its word. Child 1 is still
    // waiting at that point and must receive the wake before its own stop.
    s.execution.frame.rax = 91;
    s.children[0].execution.frame.rax = 92;
    s.children[1].execution.frame.rax = 93;
    stopContexts(s);
    try std.testing.expectEqual(91, s.execution.frame.rax);
    try std.testing.expectEqual(92, s.children[0].execution.frame.rax);
    try std.testing.expectEqual(0, s.children[1].execution.frame.rax);
    try std.testing.expectEqual(3, s.children[1].execution.frame.rdx);
    try std.testing.expect(!s.on_child and !s.frozen);
    try std.testing.expectEqual(0, s.thread_cap);
    try std.testing.expectEqualDeep(App.Binding{}, s.app_binding);
    try std.testing.expectEqual(0, s.channel_wait.endpoint);
    try std.testing.expect(s.terminal);
    try std.testing.expectEqual(143, s.status);
    try std.testing.expectEqual(3, s.generation);
    try std.testing.expectEqual(2, s.child_admissions);
    const contexts = s.contexts();
    for (contextView(&contexts)) |ctx| {
        try std.testing.expectEqual(0, ctx.clear_tid);
        try std.testing.expectEqualDeep((Execution{}).wait, ctx.wait);
    }
    for (s.backing[0], s.backing[1], 0..) |upper, lower, i| {
        try std.testing.expectEqual(@as(u8, if (i < 2 or (i >= 32 and i < 36)) 0 else 0xa5), upper);
        try std.testing.expectEqual(@as(u8, if (i >= 4094 or (i >= 16 and i < 20)) 0 else 0x5a), lower);
    }
    total_ticks = 6;
    try std.testing.expectEqual(0, wakeAddress(s, 0x5040));
    try std.testing.expectEqual(0, wakeAddress(s, 0x4010));
    try std.testing.expectEqual(92, s.children[0].execution.frame.rax);
    for (s.childRecords(), [_]u32{ 11, 19 }) |*child, id| {
        try std.testing.expect(child.used and !child.running);
        try std.testing.expectEqual(0, child.retire(id));
    }
}

test "native lifecycle exit and supervisor stop retain one outcome until reclaim" {
    if (!@import("build_options").native_signal_suspend) return error.SkipZigTest;
    const Fixture = struct {
        var restores: usize = 0;

        fn restore(s: *State, writable: bool) void {
            // No hardware translations in the fixture. Observe the detach point.
            std.debug.assert(s == &states[1] and s.admitted and s.terminal and writable);
            std.debug.assert(s.root[0] == 0 and s.count == 1 and s.backing[0][0] == 0xa5);
            restores += 1;
        }

        fn request(op: u64, target: u64, expected: i64) !void {
            _ = control(&.{ .rax = op, .rdi = target });
            try std.testing.expectEqual(expected, @as(i64, @bitCast(states[active].context().frame.rax)));
        }
    };
    const parent = &states[0];
    const child = &states[1];
    const owner = &states[supervisorSlot()];
    supervised = true;
    RouterHost.observeDetach = Fixture.restore;
    defer {
        RouterHost.observeDetach = null;
        RouterHost.reset();
    }
    launch_profile = true;
    channel_profile = true;
    io_profile = true;
    for ([_]u64{ 0x1003c, 0x100e7, 0x20007 }) |op| {
        for (&states) |*state| resetState(state);
        channels = initChannels();
        reclaimed = 0;
        Fixture.restores = 0;
        parent.admitted = true;
        parent.generation = 2;
        parent.backing[0][0] = 0x77;
        _ = try parent.signal_actions.install(17, .{ .handler = .{ .entry = 0x201000, .restorer = 0x202000, .mask = 0 } });
        owner.admitted = true;
        child.admitted = true;
        child.generation = 1;
        child.parent_pid = parent.pid(0);
        child.revision = 8;
        child.memory_cap = 17;
        child.entropy_grant.selector = 18;
        child.count = 1;
        child.root[0] = 7;
        child.pages[0] = .{ .address = 0x4000, .flags = 7 };
        for (child.payload()) |*page| @memset(page, 0xa5);
        child.execution.clear_tid = 0x4010;
        child.execution.fs = 0x4100;
        try child.signal_actions.post(2);
        try std.testing.expect(channels[0].create(0) > 0);
        try std.testing.expect(channels[0].transfer(0, channels[0].cap(1), 1));
        const target = handle(1);
        active = 0;
        try Fixture.request(0x20007, target, -13);
        try Fixture.request(0x20002, target, -13);
        active = supervisorSlot();
        try Fixture.request(0x20002, target, -16);
        try std.testing.expectEqual(0, parent.signal_actions.pending);
        try std.testing.expectEqual(0x4010, child.execution.clear_tid);
        try std.testing.expectEqual(1, channels[0].owners[1].?);
        try std.testing.expect(!child.terminal and child.root[0] == 7 and child.memory_cap == 17);
        try std.testing.expectEqual(0, Fixture.restores);

        const forced = op == 0x20007;
        if (forced) {
            try std.testing.expectEqual(0, child.execution.wait.parkIndefinite(0x4020, 1, 1, 0));
            try Fixture.request(op, target, 0);
        } else {
            active = 1;
            _ = RouterHost.call(.{ .rax = op, .rdi = 0x123 });
            active = supervisorSlot();
        }
        try std.testing.expect(child.admitted and child.terminal);
        try std.testing.expectEqual(0, child.memory_cap);
        try std.testing.expectEqual(0, child.entropy_grant.selector);
        try std.testing.expectEqual(0, child.execution.wait.address);
        try std.testing.expectEqual(0, child.execution.clear_tid);
        try std.testing.expectEqualSlices(u8, &.{ 0, 0, 0, 0 }, child.backing[0][16..20]);
        try std.testing.expect(child.input.reader_closed and std.mem.allEqual(bool, &child.stream_closed, true));
        try std.testing.expect(channels[0].owners[1] == null and channels[0].owners[0] == 0 and channels[0].stream.sealed);
        try std.testing.expectEqual(1 << 16, parent.signal_actions.pending);
        try parent.signal_actions.commit(17);

        try Fixture.request(0x20007, target, 0);
        try Fixture.request(0x20001, target, if (forced) 144 else 0x24);
        try std.testing.expectEqual(@as(u64, if (forced) 3 else 1), owner.execution.frame.r8);
        try std.testing.expectEqual(9, child.revision);
        try std.testing.expectEqual(0, parent.signal_actions.pending);
        try std.testing.expectEqual(7, child.root[0]);
        try Fixture.request(0x20002, target, 0);
        try std.testing.expect(!child.admitted and child.count == 0);
        for (child.payload()) |*page| try std.testing.expect(std.mem.allEqual(u8, page, 0));
        for (child.records()) |page| try std.testing.expectEqualDeep(Page{}, page);
        try std.testing.expectEqualDeep(Execution{}, child.execution);
        try std.testing.expectEqual(0, child.signal_actions.pending);
        try std.testing.expectEqual(0, parent.signal_actions.pending);
        try std.testing.expectEqual(0x77, parent.backing[0][0]);
        try Fixture.request(0x20002, target, -9);
        resetState(child);
        child.generation = 2;
        child.admitted = true;
        try Fixture.request(0x20007, target, -9);
        try Fixture.request(0x20002, target, -9);
        try std.testing.expect(!child.terminal and child.admitted);
        try std.testing.expectEqual(1, reclaimed);
        try std.testing.expectEqual(1, Fixture.restores);
    }
}

test "native lifecycle exit skips absent stale stopped and ignoring parents" {
    if (!@import("build_options").native_signal_suspend) return error.SkipZigTest;
    const parent = &states[0];
    const child = &states[1];
    supervised = true;
    defer RouterHost.reset();
    const Case = enum { absent, stale, stopped, reclaimed_parent, ignored, default };
    for (std.enums.values(Case)) |scenario| {
        resetState(parent);
        resetState(child);
        parent.admitted = true;
        parent.generation = 1;
        child.admitted = true;
        child.parent_pid = parent.pid(0);
        _ = try parent.signal_actions.install(17, .{ .handler = .{ .entry = 0x201000, .restorer = 0x202000, .mask = 0 } });
        switch (scenario) {
            .absent => child.parent_pid = 0,
            .stale => parent.generation += 1,
            .stopped => parent.terminal = true,
            .reclaimed_parent => parent.admitted = false,
            .ignored => _ = try parent.signal_actions.install(17, .ignore),
            .default => _ = try parent.signal_actions.install(17, .default),
        }
        try parent.signal_actions.post(2);
        const before = parent.signal_actions;
        active = 1;
        states[supervisorSlot()].admitted = true;
        _ = RouterHost.call(.{ .rax = 0x1003c, .rdi = 0x123 });
        try std.testing.expectEqual(0x123, child.status);
        try std.testing.expect(child.terminal);
        try std.testing.expectEqualDeep(before, parent.signal_actions);
    }
}

// Only the host test profile supplies these register images and PIC observations.
const RouterHost = struct {
    var ram: [@import("backing_geometry.zig").bytes]u8 align(4096) = undefined;
    var flushes: usize = 0;
    var fp: [512]u8 = @splat(0);
    var fs: u64 = 0;
    var root: ?*Table = null;
    var acknowledgements: usize = 0;

    var observeDetach: ?*const fn (*State, bool) void = null;

    fn out(port: u16, value: u8) void {
        std.debug.assert(port == 0x20 and value == 0x20);
        acknowledgements += 1;
    }
    fn halt() noreturn {
        @panic("host fixture cannot halt the system");
    }
    // After a switch the result belongs to the resumed context.
    fn call(args: Frame) i64 {
        var f = args;
        f.vector = 129;
        f.cs = 0x23;
        f.ss = 0x1b;
        f.flags = 0x202;
        return @bitCast(exception(&f).rax);
    }
    fn write(_: []const u8) void {}
    fn inputReady() bool {
        return false;
    }
    fn reset() void {
        for (&states) |*s| resetState(s);
        active = 0;
        idle = false;
        idle_ticks = 0;
        idle_frame = .{};
        supervised = false;
        launch_profile = false;
        file_profile = false;
        service_len = 0;
        second_len = 0;
        channel_profile = false;
        connections_profile = false;
        init_profile = false;
        io_profile = false;
        session_lifecycle = false;
        channels = initChannels();
        observation = .{};
        sustained_events = .{};
        reclaimed = 0;
        total_ticks = 0;
        fp = @splat(0);
        fs = 0;
        root = null;
        acknowledgements = 0;
    }
};

test "native router saves a user frame and returns the selected context on yield" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    const a = &states[0];
    const b = &states[1];
    a.admitted = true;
    b.admitted = true;
    b.execution.fs = 0x5000;
    b.execution.fp = @splat(0xbb);
    b.execution.frame = .{ .cs = 0x23, .rip = 0x5500, .rsp = 0x7000 };
    RouterHost.fp = @splat(0xaa);
    const frame = Frame{ .cs = 0x23, .vector = 129, .rax = 0x1fffe, .rip = 0x4400, .rsp = 0x6000, .r15 = 99 };
    const next = exception(&frame);
    try std.testing.expect(next == &b.execution.frame);
    try std.testing.expectEqual(1, a.yields);
    try std.testing.expectEqual(0, RouterHost.acknowledgements);
    try std.testing.expectEqual(0x5000, RouterHost.fs);
    try std.testing.expect(RouterHost.root == &b.root);
    try std.testing.expect(std.mem.allEqual(u8, &RouterHost.fp, 0xbb));
    try std.testing.expect(std.mem.allEqual(u8, &a.execution.fp, 0xaa));
    var saved = frame;
    saved.rax = 0;
    try std.testing.expectEqualDeep(saved, a.execution.frame);
}

test "native router denies worker stop then routes supervisor stop query and reclaim" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    supervised = true;
    const worker = &states[0];
    worker.generation = 1;
    worker.admitted = true;
    worker.root[0] = 7;
    worker.backing[0][4] = 42;
    const owner = &states[supervisorSlot()];
    owner.admitted = true;
    owner.execution.frame = .{ .cs = 0x23, .rip = 0x7777 };
    var call = Frame{ .cs = 0x23, .vector = 129, .rax = 0x20007, .rdi = handle(0) };
    const denied = exception(&call);
    try std.testing.expectEqual(-13, @as(i64, @bitCast(denied.rax)));
    try std.testing.expect(!worker.terminal);
    try std.testing.expect(exception(&.{ .cs = 0x23, .vector = 32 }) == &owner.execution.frame);
    try std.testing.expectEqual(0, exception(&call).rax);
    try std.testing.expect(worker.terminal and worker.admitted);
    call.rax = 0x20001;
    const report = exception(&call);
    try std.testing.expectEqual(144, report.rax);
    try std.testing.expectEqual(3, report.r8);
    call.rax = 0x20002;
    try std.testing.expectEqual(0, exception(&call).rax);
    try std.testing.expect(!worker.admitted and worker.backing[0][4] == 0);
    try std.testing.expectEqual(-9, @as(i64, @bitCast(exception(&call).rax)));
    try std.testing.expectEqual(1, reclaimed);
    try std.testing.expectEqual(1, RouterHost.acknowledgements);
}

test "native router preempts a child and restores the parent then the saved child" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    const s = &states[0];
    s.admitted = true;
    s.on_child = true;
    s.selected_child = 1;
    s.children[1] = .{ .used = true, .running = true, .id = 19 };
    const child = &s.children[1].execution;
    child.fs = 0x5100;
    s.execution.fs = 0x6200;
    s.execution.fp = @splat(0x62);
    s.execution.frame = .{ .cs = 0x23, .rip = 0x9000, .rsp = 0xa000 };
    RouterHost.fp = @splat(0x51);
    const interrupt = Frame{ .cs = 0x23, .ss = 0x1b, .vector = 32, .rip = 0x3210, .rsp = 0x7100, .flags = 0x202, .rax = 0x1003c, .rdi = 7, .r11 = 0xdead };
    try std.testing.expect(exception(&interrupt) == &s.execution.frame);
    try std.testing.expect(!s.terminal and !s.on_child);
    try std.testing.expectEqualDeep(interrupt, child.frame);
    try std.testing.expectEqual(0x6200, RouterHost.fs);
    try std.testing.expect(std.mem.allEqual(u8, &RouterHost.fp, 0x62));
    var second = s.execution.frame;
    second.vector = 32;
    RouterHost.fp = @splat(0x63);
    const restored = exception(&second);
    try std.testing.expect(restored == &child.frame);
    try std.testing.expectEqualDeep(interrupt, restored.*);
    try std.testing.expectEqual(0x5100, RouterHost.fs);
    try std.testing.expect(std.mem.allEqual(u8, &RouterHost.fp, 0x51));
    try std.testing.expect(std.mem.allEqual(u8, &s.execution.fp, 0x63));
    try std.testing.expectEqual(2, RouterHost.acknowledgements);
    try std.testing.expectEqual(2, s.ticks);
    try std.testing.expectEqual(2, total_ticks);
}

test "native router idle timer preserves blocked user frame until its deadline" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    const s = &states[0];
    s.admitted = true;
    s.execution.fs = 0x5550;
    s.execution.fp = @splat(0x55);
    s.execution.frame = .{ .cs = 0x23, .rip = 0x3456, .rsp = 0x5000, .rax = 123, .rdi = 99 };
    try std.testing.expectEqual(0, s.execution.wait.park(0x4000, 1, 1, 0, 2));
    const blocked = s.execution;
    RouterHost.fs = 0x5550;
    rotate();
    const parked = select();
    try std.testing.expect(parked == &idle_frame and parked.cs == 8 and parked.ss == 16);
    try std.testing.expectEqual(@intFromPtr(&idleEntry), parked.rip);
    try std.testing.expectEqual(0x202, parked.flags);
    try std.testing.expectEqual(0, RouterHost.fs);
    var tick = parked.*;
    tick.vector = 32;
    tick.rax = 0x9999;
    try std.testing.expect(exception(&tick) == &idle_frame);
    try std.testing.expectEqualDeep(blocked, s.execution);
    const resumed = exception(&tick);
    try std.testing.expect(resumed == &s.execution.frame and !idle);
    var expected = blocked.frame;
    expected.rax = @bitCast(@as(i64, -110));
    expected.rdx = 2;
    try std.testing.expectEqualDeep(expected, resumed.*);
    try std.testing.expectEqual(0, s.execution.wait.address);
    try std.testing.expectEqual(0x5550, RouterHost.fs);
    try std.testing.expectEqualDeep(blocked.fp, RouterHost.fp);
    try std.testing.expectEqual(2, idle_ticks);
    try std.testing.expectEqual(2, total_ticks);
    try std.testing.expectEqual(0, s.ticks);
    try std.testing.expectEqual(2, RouterHost.acknowledgements);
}

test "native router checks set-FS and preserves the caller on unknown syscall" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    const s = &states[0];
    s.admitted = true;
    s.count = 1;
    s.pages[0] = .{ .address = 0x4000, .flags = 7 };
    var call = Frame{ .cs = 0x23, .vector = 129, .rax = 0x1009e, .rdi = 0x1002, .rsi = 0x4080, .rip = 0x3030, .r12 = 123 };
    try std.testing.expectEqual(0, exception(&call).rax);
    try std.testing.expectEqual(0x4080, RouterHost.fs);
    call.rsi = 0x5000;
    try std.testing.expectEqual(-22, @as(i64, @bitCast(exception(&call).rax)));
    try std.testing.expectEqual(0x4080, s.execution.fs);
    call.rax = 0xffff;
    const returned = exception(&call);
    var expected = call;
    expected.rax = @bitCast(@as(i64, -38));
    try std.testing.expectEqualDeep(expected, returned.*);
    try std.testing.expectEqual(0x4080, RouterHost.fs);
    try std.testing.expectEqual(0, RouterHost.acknowledgements);
}

test "native router separates user faults from exit syscalls and never returns a stopped frame" {
    if (!router_test) return error.SkipZigTest;
    defer RouterHost.reset();
    for ([_]u64{ 6, 129 }) |vector| {
        RouterHost.reset();
        const task = &states[0];
        const peer = &states[1];
        task.admitted = true;
        peer.admitted = true;
        peer.execution.fs = 0x8000;
        task.count = 1;
        task.pages[0] = .{ .address = 0x4000, .flags = 7 };
        task.backing[0][8] = 1;
        try std.testing.expectEqual(1, exception(&.{ .cs = 0x23, .vector = 129, .rax = 0x100da, .rdi = 0x4008 }).rax);
        const next = exception(&.{ .cs = 0x23, .vector = vector, .rax = 0x1003c, .rdi = 42, .rip = 0x2000 });
        try std.testing.expect(next == &peer.execution.frame);
        try std.testing.expect(task.terminal and task.execution.clear_tid == 0);
        try std.testing.expectEqual(0, task.backing[0][8]);
        try std.testing.expectEqual(@as(u64, if (vector == 6) 134 else 42), task.status);
        try std.testing.expectEqual(@as(u64, if (vector == 6) 2 else 1), task.terminal_kind);
        try std.testing.expectEqual(0x8000, RouterHost.fs);
        try std.testing.expectEqual(0, RouterHost.acknowledgements);
    }
}

test "native router thread grant creation compare-and-park child exit and retirement" {
    if (!router_test or !@import("build_options").native_threads) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    const s = &states[0];
    s.admitted = true;
    s.thread_cap = 0x33;
    s.execution.signal_mask = 4;
    s.count = 3;
    s.pages[0] = .{ .address = 0x200000, .flags = 5 };
    s.pages[1] = .{ .address = memory.base, .flags = 7 | nx, .anonymous = true };
    s.pages[2] = .{ .address = 0x4000, .flags = 7 | nx };
    var create = Frame{ .rax = 0x28000, .rdi = 0x34, .rsi = 0x200010, .rdx = memory.base, .r10 = 0x4100, .r8 = 77, .r9 = 0x4020 };
    try std.testing.expectEqual(-13, RouterHost.call(create));
    create.rdi = s.thread_cap;
    create.rsi = 0x4000;
    try std.testing.expectEqual(-14, RouterHost.call(create));
    try std.testing.expectEqual(0, s.child_admissions);
    try std.testing.expectEqual(0, s.backing[2][32]);
    create.rsi = 0x200010;
    try std.testing.expectEqual(1, RouterHost.call(create));
    try std.testing.expectEqual(1, std.mem.readInt(u32, s.backing[2][32..36], .little));
    try std.testing.expectEqual(4, s.children[0].execution.signal_mask);
    const retire = Frame{ .rax = 0x2800a, .rdi = s.thread_cap, .rsi = 1 };
    try std.testing.expectEqual(-16, RouterHost.call(retire));
    var wait = Frame{ .rax = 0x28003, .rdi = s.thread_cap, .rsi = 0x4020, .rdx = 2, .r10 = 4 };
    try std.testing.expectEqual(-11, RouterHost.call(wait));
    try std.testing.expect(!s.on_child and s.execution.wait.address == 0);
    wait.rdx = 1;
    _ = RouterHost.call(wait);
    try std.testing.expect(s.on_child and s.execution.wait.address == 0x4020);
    try std.testing.expectEqual(create.rsi, s.context().frame.rip);
    try std.testing.expectEqual(create.r8, s.context().frame.rdi);
    try std.testing.expectEqual(create.r10, RouterHost.fs);
    try std.testing.expectEqual(-13, RouterHost.call(retire));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x28001, .rdi = s.thread_cap, .rsi = 37 }));
    try std.testing.expect(!s.on_child and !s.children[0].running and s.execution.wait.address == 0);
    try std.testing.expectEqual(0, std.mem.readInt(u32, s.backing[2][32..36], .little));
    try std.testing.expectEqual(38, RouterHost.call(.{ .rax = 0x2800b, .rdi = s.thread_cap, .rsi = 1 }));
    try std.testing.expectEqual(0, RouterHost.call(retire));
    try std.testing.expectEqual(-2, RouterHost.call(retire));
}

test "native lifecycle masked signal enters on suspend and sigreturn restores interrupted state" {
    if (!router_test or !@import("build_options").native_signal_suspend) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    const s = &states[0];
    s.admitted = true;
    s.count = 2;
    s.pages[0] = .{ .address = 0x200000, .flags = 5 };
    s.pages[1] = .{ .address = 0x08000000, .flags = 7 | nx };
    const actions = @import("native_pending.zig");
    const action = actions.Record{ .entry = 0x200080, .restorer = 0x200100, .flags = actions.restorer_flag, .mask = 8 };
    @memcpy(s.backing[1][0..32], std.mem.asBytes(&action));
    const install = Frame{ .rax = 0x1000d, .rdi = 10, .rsi = 0x08000000, .r10 = 8 };
    try std.testing.expectEqual(-38, RouterHost.call(install));
    connections_profile = true;
    try std.testing.expectEqual(0, RouterHost.call(install));
    const blocked = 1 << 9;
    std.mem.writeInt(u64, s.backing[1][32..40], blocked, .little);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x1000e, .rdi = 2, .rsi = 0x08000020, .r10 = 8 }));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x29002, .rdi = 10 }));
    try std.testing.expectEqual(blocked, s.signal_actions.pending);
    const suspend_call = Frame{ .rax = 0x10082, .rdi = 0x08000028, .rsi = 8, .rip = 0x200200, .rsp = 0x08001000, .r12 = 73 };
    // An unmapped signal stack cannot consume the pending occurrence.
    var missing_stack = suspend_call;
    missing_stack.rsp += 4096;
    try std.testing.expectEqual(-22, RouterHost.call(missing_stack));
    try std.testing.expectEqual(blocked, s.signal_actions.pending);
    try std.testing.expectEqual(blocked, s.execution.signal_mask);
    try std.testing.expect(s.suspend_mask == null);
    _ = RouterHost.call(suspend_call);
    const entry = s.execution.frame;
    try std.testing.expectEqual(action.entry, entry.rip);
    try std.testing.expectEqual(10, entry.rdi);
    try std.testing.expectEqual(0, s.signal_actions.pending);
    try std.testing.expectEqual(blocked | action.mask, s.execution.signal_mask);
    const payload = entry.rsp + 8;
    try std.testing.expectEqual(-22, RouterHost.call(.{ .rax = 0x1000f, .rsp = payload + 1 }));
    try std.testing.expectEqual(blocked | action.mask, s.execution.signal_mask);
    try std.testing.expectEqual(-4, RouterHost.call(.{ .rax = 0x1000f, .rsp = payload }));
    try std.testing.expectEqual(suspend_call.rip, s.execution.frame.rip);
    try std.testing.expectEqual(suspend_call.rsp, s.execution.frame.rsp);
    try std.testing.expectEqual(suspend_call.r12, s.execution.frame.r12);
    try std.testing.expectEqual(blocked, s.execution.signal_mask);
}

test "native lifecycle channel wait resumes for data and for writer exit" {
    if (!router_test or @import("build_options").native_threads) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    supervised = true;
    channel_profile = true;
    session_lifecycle = true;
    const owner = &states[supervisorSlot()];
    const worker = &states[0];
    for ([_]*State{ owner, worker }) |s| {
        s.admitted = true;
        s.count = 1;
        s.pages[0] = .{ .address = 0x4000, .flags = 7 | nx };
    }
    const create = Frame{ .rax = 0x24000, .rdi = 0xd001 };
    try std.testing.expectEqual(-13, RouterHost.call(create));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(supervisorSlot(), active);
    const reader: u64 = @intCast(RouterHost.call(create));
    const writer = owner.execution.frame.rdx;
    // Supply the endpoint transfer normally performed by image admission.
    try std.testing.expect(channels[0].transfer(active, writer, 0));
    const wait = Frame{ .rax = 0x24004, .rdi = reader };
    _ = RouterHost.call(wait);
    try std.testing.expectEqual(0, active);
    try std.testing.expectEqual(reader, owner.channel_wait.endpoint);
    try std.testing.expectEqual(-13, RouterHost.call(.{ .rax = 0x24003, .rdi = reader }));
    worker.backing[0][0..3].* = "abc".*;
    try std.testing.expectEqual(3, RouterHost.call(.{ .rax = 0x24002, .rdi = writer, .rsi = 0x4000, .rdx = 3 }));
    try std.testing.expectEqual(0, owner.channel_wait.endpoint);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x1fffe }));
    try std.testing.expectEqual(supervisorSlot(), active);
    var read = Frame{ .rax = 0x24001, .rdi = reader, .rsi = 0x4fff, .rdx = 3 };
    try std.testing.expectEqual(-14, RouterHost.call(read));
    try std.testing.expectEqual(3, channels[0].stream.count);
    read.rsi = 0x4000;
    try std.testing.expectEqual(3, RouterHost.call(read));
    try std.testing.expectEqualStrings("abc", owner.backing[0][0..3]);
    _ = RouterHost.call(wait);
    try std.testing.expectEqual(0, active);
    try std.testing.expectEqual(reader, owner.channel_wait.endpoint);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x1003c }));
    try std.testing.expectEqual(supervisorSlot(), active);
    try std.testing.expect(worker.terminal and channels[0].stream.sealed);
    try std.testing.expectEqual(0, owner.channel_wait.endpoint);
    try std.testing.expectEqual(0, RouterHost.call(read));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x24003, .rdi = reader }));
    try std.testing.expectEqual(-13, RouterHost.call(read));
}

test "native router supervisor observation retains stop before cancel and rejects a released token" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    supervised = true;
    init_profile = true;
    const worker = &states[0];
    worker.admitted = true;
    worker.generation = 1;
    const owner = &states[supervisorSlot()];
    owner.admitted = true;
    const observe = Frame{ .rax = 0x25002, .rdi = 0xe001, .rsi = handle(0), .r10 = 10 };
    try std.testing.expectEqual(-13, RouterHost.call(observe));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    const token: u64 = @intCast(RouterHost.call(observe));
    try std.testing.expectEqual(-16, RouterHost.call(observe));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = handle(0) }));
    try std.testing.expectEqual(1, RouterHost.call(.{ .rax = 0x25004, .rdi = 0xe001, .rsi = token }));
    try std.testing.expectEqual(1, owner.execution.frame.rdx);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x25005, .rdi = 0xe001, .rsi = token }));
    try std.testing.expectEqual(-9, RouterHost.call(.{ .rax = 0x25003, .rdi = 0xe001, .rsi = token }));
}

test "native lifecycle child exit interrupts channel wait without consuming SIGCHLD or EOF" {
    if (!router_test or !@import("build_options").native_signal_suspend) return error.SkipZigTest;
    defer RouterHost.reset();
    for ([_]bool{ false, true }) |masked| {
        RouterHost.reset();
        supervised = true;
        session_lifecycle = true;
        channel_profile = true;
        connections_profile = true;
        const parent = &states[0];
        const child = &states[1];
        parent.admitted = true;
        parent.generation = 1;
        parent.count = 1;
        parent.pages[0] = .{ .address = 0x4000, .flags = 7 | nx };
        const bit = 1 << 16;
        parent.execution.signal_mask = if (masked) bit else 0;
        _ = try parent.signal_actions.install(17, .{ .handler = .{ .entry = 0x201000, .restorer = 0x202000, .mask = 0 } });
        child.admitted = true;
        child.parent_pid = parent.pid(0);
        const reader: u64 = @intCast(channels[0].create(0));
        try std.testing.expect(channels[0].transfer(0, channels[0].cap(1), 1));
        _ = RouterHost.call(.{ .rax = 0x24004, .rdi = reader });
        try std.testing.expectEqual(1, active);
        try std.testing.expectEqual(reader, parent.channel_wait.endpoint);
        const resumed = RouterHost.call(.{ .rax = 0x100e7, .rdi = 7 });
        try std.testing.expectEqual(0, active);
        try std.testing.expectEqual(@as(i64, if (masked) 0 else -4), resumed);
        try std.testing.expectEqual(0, parent.channel_wait.endpoint);
        try std.testing.expectEqual(bit, parent.signal_actions.pending);
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x24001, .rdi = reader, .rsi = 0x4000, .rdx = 1 }));
        try std.testing.expectEqual(bit, parent.signal_actions.pending);
    }
}

test "native lifecycle supervisor park resumes on worker readiness and idle deadline" {
    if (!router_test or @import("build_options").native_threads) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    supervised = true;
    session_lifecycle = true;
    const owner = &states[supervisorSlot()];
    owner.admitted = true;
    states[0].admitted = true;
    const sample = Frame{ .rax = 0x2a000, .rdi = 0xe002 };
    try std.testing.expectEqual(-13, RouterHost.call(sample));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(0, RouterHost.call(sample));
    try std.testing.expectEqual(0, owner.execution.frame.rdx);
    _ = RouterHost.call(.{ .rax = 0x2a001, .rdi = 0xe002, .rdx = 3 });
    try std.testing.expect(active == 0 and sustained_events.parked());
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20004 }));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x1fffe }));
    try std.testing.expectEqual(supervisorSlot(), active);
    try std.testing.expectEqual(1, owner.execution.frame.rdx);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = handle(0) }));
    try std.testing.expectEqual(0, RouterHost.call(sample));
    const seq = owner.execution.frame.rdx;
    try std.testing.expectEqual(2, seq);
    _ = RouterHost.call(.{ .rax = 0x2a001, .rdi = 0xe002, .rsi = seq, .rdx = 1 });
    try std.testing.expect(idle and sustained_events.parked());
    const resumed = exception(&.{ .cs = 8, .vector = 32 });
    try std.testing.expect(!idle and resumed == &owner.execution.frame);
    try std.testing.expectEqual(-110, @as(i64, @bitCast(resumed.rax)));
    try std.testing.expectEqual(seq, resumed.rdx);
    try std.testing.expectEqual(1, resumed.r8);
}

test "native router stream input stays queued on failed copy and closes at the worker" {
    if (!router_test) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    supervised = true;
    io_profile = true;
    const worker = &states[0];
    worker.admitted = true;
    worker.generation = 1;
    worker.count = 1;
    worker.pages[0] = .{ .address = 0x4000, .flags = 7 | nx };
    states[supervisorSlot()].admitted = true;
    const push = Frame{ .rax = 0x20008, .rdi = handle(0), .rsi = 'x' };
    try std.testing.expectEqual(-13, RouterHost.call(push));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(0, RouterHost.call(push));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(-14, RouterHost.call(.{ .rax = 0x21000, .rsi = 0x5000, .rdx = 1 }));
    try std.testing.expectEqual(1, RouterHost.call(.{ .rax = 0x21000, .rsi = 0x4000, .rdx = 1 }));
    try std.testing.expectEqual('x', worker.backing[0][0]);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x21002 }));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(-32, RouterHost.call(push));
}

// Boot-supplied, inert ELF bytes. Use a distinct data marker for each grant.
fn prepareLaunchFixture() void {
    RouterHost.reset();
    supervised = true;
    launch_profile = true;
    channel_profile = true;
    file_profile = true;
    const image = elf.testImage(0x202000, 8, false);
    var envelope: [56 + image.len * 2 + 1]u8 = @splat(0);
    @memcpy(envelope[0..8], "AENFS001");
    std.mem.writeInt(u32, envelope[8..12], image.len, .little);
    std.mem.writeInt(u32, envelope[12..16], image.len, .little);
    std.mem.writeInt(u32, envelope[16..20], 1, .little);
    @memset(envelope[24..56], 0x77);
    const first = envelope[56..][0..image.len];
    const second = envelope[56 + image.len ..][0..image.len];
    @memcpy(first, &image);
    second.* = elf.testImage(0x202000, 8, true);
    first[8192] = 0x11;
    second[8192] = 0x22;
    envelope[envelope.len - 1] = 0xc3;
    startSupervised(&envelope);
    const supervisor = &states[active];
    word(supervisor, 0x800000, 1);
    word(supervisor, 0x800008, 1);
    copy(supervisor, 0x800010, "probe\x00");
    copy(supervisor, 0x800090, "MODE=test\x00");
}

test "native lifecycle launch maps cached ELF and copied process stack" {
    if (!router_test or @import("build_options").native_threads) return error.SkipZigTest;
    prepareLaunchFixture();
    defer RouterHost.reset();
    const owner = &states[supervisorSlot()];
    try std.testing.expectEqual(5, owner.execution.frame.rdi);
    const child = &states[0];
    const call = Frame{ .rax = 0x23000, .rdi = 0xa001, .rsi = 0xc001, .r10 = 0x800000 };
    const id = RouterHost.call(call);
    try std.testing.expect(id > 0 and child.admitted);
    try std.testing.expectEqual(handle(0), @as(u64, @intCast(id)));
    try std.testing.expectEqual(19, child.count);
    try std.testing.expectEqual(0x201000, child.execution.frame.rip);
    try std.testing.expectEqual(launch.launch_stack_pointer, child.execution.frame.rsp);
    try std.testing.expectEqual(0x11, child.backing[2][0]);
    try std.testing.expectEqual(0, child.backing[2][7]);
    try std.testing.expectEqual(0xc3, child.backing[1][0]);
    try std.testing.expectEqual(phys(&child.pdpt) | 7, child.root[0]);
    try std.testing.expectEqual(phys(&child.pd) | 7, child.pdpt[0]);
    try std.testing.expectEqual(2, child.pt_count);
    for (child.pages[0..child.count], 0..) |page, i| {
        const address = if (i < 3) 0x200000 + i * 4096 else 0x08000000 + (i - 3) * 4096;
        const flags: u64 = switch (i) {
            0 => 5 | nx,
            1 => 5,
            else => 7 | nx,
        };
        try std.testing.expectEqual(address, page.address);
        try std.testing.expectEqual(flags, page.flags);
        const table: usize = if (i < 3) 0 else 1;
        try std.testing.expectEqual(phys(&child.pts[table]) | 7, child.pd[address / memory.leaf_span]);
        try std.testing.expectEqual(phys(&child.backing[i]) | flags, child.pts[table][address / 4096 % 512]);
        for (&states) |*mapping| {
            const alias = phys(&child.backing[i]) | nx | 1 | (flags & 2);
            try std.testing.expectEqual(alias, backingAliasEntry(mapping, child, i));
        }
    }
    try std.testing.expect(byte(child, 0x201000, true) == null);
    try std.testing.expect(byte(child, 0x202000, true) != null);
    try std.testing.expectEqual(0, child.pd[63]);
    try std.testing.expectEqual(0, child.pts[1][16]);
    try std.testing.expect(byte(child, 0x07ffffff, false) == null);
    try std.testing.expect(byte(child, 0x08010000, false) == null);

    // The supervisor may overwrite its launch record immediately after return.
    @memset(owner.backing[1][0..launch.record_size], 0);
    const stack = &child.backing[3 + 12];
    const data = &child.backing[3 + 14];
    try std.testing.expectEqual(1, std.mem.readInt(u64, stack[0..8], .little));
    try std.testing.expectEqual(launch.launch_strings_address, std.mem.readInt(u64, stack[8..16], .little));
    try std.testing.expectEqual(launch.launch_strings_address + 128, std.mem.readInt(u64, stack[24..32], .little));
    try std.testing.expectEqualStrings("probe\x00", data[256..262]);
    try std.testing.expectEqualStrings("MODE=test\x00", data[384..394]);
    try std.testing.expect(std.mem.allEqual(u8, data[128..144], 0x77));
    try std.testing.expectEqual(0x23, child.execution.frame.cs);
    try std.testing.expectEqual(0x1b, child.execution.frame.ss);
    try std.testing.expectEqual(0x202, child.execution.frame.flags);
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(0, active);
    try std.testing.expectEqual(-13, RouterHost.call(call));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x1003c, .rdi = 0x123 }));
    try std.testing.expectEqual(supervisorSlot(), active);
    try std.testing.expectEqual(0x24, RouterHost.call(.{ .rax = 0x20001, .rdi = handle(0) }));
}

test "native lifecycle failed paired launches preserve both slots and endpoint ownership" {
    if (!router_test or @import("build_options").native_threads) return error.SkipZigTest;
    prepareLaunchFixture();
    defer RouterHost.reset();
    const owner = &states[active];
    const child = &states[0];
    const peer = &states[1];
    const plain = Frame{ .rax = 0x23000, .rdi = 0xa001, .rsi = 0xc001, .rdx = 1, .r10 = 0x800000 };
    try std.testing.expect(RouterHost.call(plain) > 0);
    const create = Frame{ .rax = 0x24000, .rdi = 0xd001 };
    const reader: u64 = @intCast(RouterHost.call(create));
    try std.testing.expect(RouterHost.call(create) > 0);
    const writer = owner.execution.frame.rdx;
    const request = Frame{ .rax = 0x23002, .rdi = 0xa001, .rsi = 0xc001, .r10 = 0x800000, .r8 = reader, .r9 = writer };
    const before_channels = channels;
    const before_child = try std.testing.allocator.dupe(u8, std.mem.asBytes(child));
    defer std.testing.allocator.free(before_child);
    const before_peer = try std.testing.allocator.dupe(u8, std.mem.asBytes(peer));
    defer std.testing.allocator.free(before_peer);
    const Case = enum { factory, image, slot, busy, duplicate, missing, partial, count, unterminated, stack, capacity };
    const cached = service_image;
    for (std.enums.values(Case)) |scenario| {
        var call = request;
        const expected: i64 = switch (scenario) {
            .factory, .image, .duplicate, .missing => -13,
            .slot, .count, .unterminated => -22,
            .busy => -16,
            .partial => -14,
            .stack, .capacity => -12,
        };
        switch (scenario) {
            .factory => call.rdi = 0,
            .image => call.rsi = 0xc003,
            .slot => call.rdx = workerCount(),
            .busy => call.rdx = 1,
            .duplicate => call.r9 = reader,
            .missing => call.r9 = 0,
            .partial => call.r10 = 0x801000 - launch.record_size + 1,
            .count => word(owner, request.r10, 5),
            .unterminated => @memset(owner.backing[1][16..48], 'X'),
            // Inject parsed metadata at the preflight boundary. Startup
            // normally excludes these images before the supervisor runs.
            .stack => service_image = try elf.parse(&elf.testImage(0x08000000, 8, false)),
            .capacity => service_image = try elf.parseWithLimits(&elf.testImage(0x202000, 111 * 4096, false), elf.large_limits),
        }
        try std.testing.expectEqual(expected, RouterHost.call(call));
        try std.testing.expect(std.mem.eql(u8, before_child, std.mem.asBytes(child)));
        try std.testing.expect(std.mem.eql(u8, before_peer, std.mem.asBytes(peer)));
        try std.testing.expectEqualDeep(before_channels, channels);
        try std.testing.expectEqual(0, reclaimed);
        service_image = cached;
        word(owner, request.r10, 1);
        @memset(owner.backing[1][16..48], 0);
        copy(owner, request.r10 + 16, "probe\x00");
    }

    try std.testing.expect(RouterHost.call(request) > 0);
    try std.testing.expectEqual(1, child.generation);
    try std.testing.expect(ownedChannel(0, reader) != null and ownedChannel(0, writer) != null);
    try std.testing.expect(ownedChannel(active, reader) == null and ownedChannel(active, writer) == null);
    const stack = &child.backing[3 + 12];
    for ([_]u64{ 0xa001, reader, 0xa002, writer, 0, 0 }, 29..) |value, i| {
        try std.testing.expectEqual(value, std.mem.readInt(u64, stack[i * 8 ..][0..8], .little));
    }
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = handle(0) }));
    try std.testing.expect(ownedChannel(0, reader) == null and ownedChannel(0, writer) == null);
}

test "native lifecycle reclaim scrubs prior data and relaunch replaces writable mappings with RELRO" {
    if (!router_test or @import("build_options").native_threads) return error.SkipZigTest;
    prepareLaunchFixture();
    defer RouterHost.reset();
    const child = &states[0];
    var call = Frame{ .rax = 0x23000, .rdi = 0xa001, .rsi = 0xc001, .r10 = 0x800000 };
    var previous: u64 = 0;
    for (1..4) |generation| {
        call.rsi = if (generation == 2) 0xc002 else 0xc001;
        const id: u64 = @intCast(RouterHost.call(call));
        try std.testing.expect(id != previous);
        try std.testing.expectEqual(generation, child.generation);
        if (previous != 0) try std.testing.expectEqual(-9, RouterHost.call(.{ .rax = 0x20007, .rdi = previous }));
        const relro = generation == 2;
        const flags: u64 = if (relro) 5 | nx else 7 | nx;
        try std.testing.expectEqual(flags, child.pages[2].flags);
        try std.testing.expectEqual(phys(&child.backing[2]) | flags, child.pts[0][2]);
        try std.testing.expectEqual(!relro, byte(child, 0x202000, true) != null);
        for (&states) |*mapping| try std.testing.expectEqual(!relro, backingAliasEntry(mapping, child, 2) & 2 != 0);
        try std.testing.expectEqual(@as(u8, if (relro) 0x22 else 0x11), child.backing[2][0]);
        try std.testing.expectEqual(0, child.backing[2][7]);
        if (!relro) child.backing[2][7] = 0xff;
        try std.testing.expectEqual(-16, RouterHost.call(.{ .rax = 0x20002, .rdi = id }));
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = id }));
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20002, .rdi = id }));
        try std.testing.expect(!child.admitted and child.root[0] == 0 and child.count == 0);
        for (&states) |*mapping| try std.testing.expect(backingAliasEntry(mapping, child, 2) & 2 != 0);
        for (child.payload()) |*page| try std.testing.expect(std.mem.allEqual(u8, page, 0));
        previous = id;
    }
    try std.testing.expectEqual(-28, RouterHost.call(call));
    try std.testing.expectEqual(3, child.generation);
    try std.testing.expectEqual(3, reclaimed);
    try std.testing.expect(!child.admitted and child.root[0] == 0);
}

test "native lifecycle fixed image admits exactly 128 pages and isolates sibling backing" {
    if (!router_test or @import("build_options").native_threads) return error.SkipZigTest;
    RouterHost.reset();
    defer RouterHost.reset();
    supervised = true;
    // Two header/code pages and sixteen stack pages leave 110 data pages.
    const image = elf.testImage(0x202000, 110 * 4096, false);
    try std.testing.expectError(error.InvalidImage, parseStartup(&elf.testImage(0x202000, 111 * 4096, false)));
    var envelope: [48 + image.len + 1]u8 = @splat(0);
    @memcpy(envelope[0..8], "AENSUP01");
    std.mem.writeInt(u32, envelope[8..12], image.len, .little);
    std.mem.writeInt(u32, envelope[12..16], 1, .little);
    @memset(envelope[16..32], 0x11);
    @memset(envelope[32..48], 0x22);
    @memcpy(envelope[48..][0..image.len], &image);
    envelope[envelope.len - 1] = 0xc3;
    try std.testing.expect(!supervisedEnvelopeValid(envelope[0 .. envelope.len - 1]));
    startSupervised(&envelope);
    @memset(&envelope, 0); // Later admissions must use the kernel-owned copy.
    try std.testing.expectEqual(1, states[active].execution.frame.rdi);
    var create = Frame{ .rax = 0x20000, .rdi = 0xa001 };
    for (0..2) |slot| {
        create.rsi = slot;
        try std.testing.expect(RouterHost.call(create) > 0);
        const child = &states[slot];
        try std.testing.expectEqual(128, child.count);
        try std.testing.expectEqual(0xc3, child.backing[1][0]);
        try std.testing.expectEqual(0, child.backing[111][4095]);
        try std.testing.expectEqual(@as(u8, if (slot == 0) 0x11 else 0x22), child.backing[126][128]);
        try std.testing.expectEqual(-16, RouterHost.call(create));
    }
    try std.testing.expect(states[0].root[0] != states[1].root[0]);
    try std.testing.expect(states[0].pts[0][2] != states[1].pts[0][2]);
    states[0].backing[2][0] = 0xaa;
    try std.testing.expectEqual(0, states[1].backing[2][0]);
}

fn prepareHostPool() void {
    backing_pool = .{};
    @memset(std.mem.asBytes(&states), 0);
    RouterHost.flushes = 0;
    const geometry = @import("backing_geometry.zig");
    const Entry = @import("../../limine.zig").MemoryEntry;
    const entries = [_]*const Entry{
        &.{ .base = 0, .length = 0x200000, .kind = 1 },
        &.{ .base = 0x200000, .length = geometry.bytes - 4096, .kind = 0 },
        &.{ .base = 0x8000000, .length = geometry.bytes, .kind = 0 },
    };
    prepareBacking(0xffff800000000000, &.{ .revision = 0, .count = entries.len, .entries = &entries });
}

test "native pool boot reservation maps supervisor aliases and binds disjoint worker partitions" {
    if (!router_test or !external_backing) return error.SkipZigTest;
    const geometry = @import("backing_geometry.zig");
    prepareHostPool();
    defer {
        // resetState requires native views even if a boot assertion fails.
        if (backing_boot_views) nativeBackingViews();
        RouterHost.reset();
    }
    try std.testing.expect(backing_boot_views and backing_pool.ready);
    try std.testing.expectEqual(0x8000000, backing_pool.plan.physical);
    try std.testing.expectEqual(@intFromPtr(&backing_pool.pd) | 3, backing_pool.pdpt[0]);
    for (&backing_pool.pts, 0..) |*pt, i| {
        try std.testing.expectEqual(@intFromPtr(pt) | 3, backing_pool.pd[i]);
    }
    for (0..geometry.pages) |i| {
        try std.testing.expectEqual(0x8000000 + i * 4096 | 3 | nx, backing_pool.entry(i));
    }
    for (&states, 0..) |*state, i| {
        mapKernel(state);
        try std.testing.expectEqual(@intFromPtr(&backing_pool.pdpt) | 3, state.root[geometry.base >> 39 & 511]);
        try std.testing.expectEqual(i * 128, backing_partitions[i].first);
        try std.testing.expectEqual(128, backing_partitions[i].count);
        try std.testing.expectError(error.Invalid, backing_partitions[i].frame(backing_pool.plan, 128));
        state.backing[127][4095] = @intCast(10 + i);
    }
    nativeBackingViews();
    try std.testing.expect(!backing_boot_views);
    for (&states, 0..) |*state, i| {
        try std.testing.expectEqual(@intFromPtr(&RouterHost.ram) + i * @sizeOf(Payload), @intFromPtr(state.backing));
        try std.testing.expectEqual(10 + i, state.backing[127][4095]);
    }
}

fn preparePoolWorkers() !void {
    prepareHostPool();
    supervised = true;
    const image = elf.testImage(0x202000, 8, false);
    var envelope: [48 + image.len + 1]u8 = @splat(0);
    @memcpy(envelope[0..8], "AENSUP01");
    std.mem.writeInt(u32, envelope[8..12], image.len, .little);
    std.mem.writeInt(u32, envelope[12..16], 1, .little);
    @memcpy(envelope[48..][0..image.len], &image);
    envelope[envelope.len - 1] = 0xc3;
    startSupervised(&envelope);
    for (0..2) |slot| {
        try std.testing.expect(RouterHost.call(.{ .rax = 0x20000, .rdi = 0xa001, .rsi = slot }) > 0);
    }
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(0, active);
}

test "native pool exhaustion stays local and unmap returns scrubbed pages to the same owner" {
    if (!router_test or !external_backing) return error.SkipZigTest;
    try preparePoolWorkers();
    defer RouterHost.reset();
    const worker = &states[0];
    const peer = &states[1];
    const grant = worker.memory_cap;
    const query = Frame{ .rax = 0x22000, .rdi = grant };
    try std.testing.expectEqual(109, RouterHost.call(query));
    try std.testing.expectEqual(128, worker.execution.frame.r8);
    try std.testing.expectEqual(memory.base, worker.execution.frame.rdx);
    try std.testing.expectEqual(memory.base + 128 * 4096, worker.execution.frame.rcx);
    const map = Frame{ .rax = 0x22001, .rdi = grant, .rsi = 109 * 4096, .rdx = 3 };
    try std.testing.expectEqual(@as(i64, memory.base), RouterHost.call(map));
    try std.testing.expectEqual(0, RouterHost.call(query));
    for (19..128) |slot| {
        const frame = try backing_partitions[0].frame(backing_pool.plan, slot);
        try std.testing.expectEqual(frame | 7 | nx, worker.pts[2][slot - 19]);
        try std.testing.expectEqual(frame | 3 | nx, backing_pool.entry(slot));
        @memset(&worker.backing[slot], 0xa5);
    }
    const ledger = worker.pages;
    const leaf = worker.pts[2];
    const aliases_before = backing_pool.pts[0];
    const single = Frame{ .rax = 0x22001, .rdi = grant, .rsi = 1, .rdx = 3 };
    try std.testing.expectEqual(-12, RouterHost.call(single));
    try std.testing.expectEqualDeep(ledger, worker.pages);
    try std.testing.expectEqualDeep(leaf, worker.pts[2]);
    try std.testing.expectEqualDeep(aliases_before, backing_pool.pts[0]);
    for (19..128) |slot| {
        try std.testing.expect(std.mem.allEqual(u8, &worker.backing[slot], 0xa5));
    }

    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(1, active);
    try std.testing.expectEqual(-13, RouterHost.call(single));
    try std.testing.expectEqual(@as(i64, memory.base), RouterHost.call(.{ .rax = 0x22001, .rdi = peer.memory_cap, .rsi = 4096, .rdx = 3 }));
    try std.testing.expectEqual(try backing_partitions[1].frame(backing_pool.plan, 19) | 7 | nx, peer.pts[2][0]);
    peer.backing[19][0] = 0x44;
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(0, active);

    const unmap = Frame{ .rax = 0x22003, .rdi = grant, .rsi = memory.base, .rdx = 109 * 4096 };
    try std.testing.expectEqual(0, RouterHost.call(unmap));
    try std.testing.expectEqual(1, RouterHost.flushes);
    try std.testing.expectEqual(109, RouterHost.call(query));
    try std.testing.expectEqual(memory.vacant_table, worker.pt_index[2]);
    try std.testing.expectEqual(0, worker.pd[memory.base / memory.leaf_span]);
    try std.testing.expect(std.mem.allEqual(u64, &worker.pts[2], 0));
    for (19..128) |slot| {
        try std.testing.expectEqualDeep(Page{}, worker.pages[slot]);
        try std.testing.expect(std.mem.allEqual(u8, &worker.backing[slot], 0));
    }
    try std.testing.expectEqual(@as(i64, memory.base), RouterHost.call(map));
    try std.testing.expectEqualDeep(leaf, worker.pts[2]);
    try std.testing.expectEqual(3, worker.pt_count);
    try std.testing.expectEqual(0x44, peer.backing[19][0]);
}

test "native pool protection and partial unmap preserve neighbors and reuse a scrubbed hole" {
    if (!router_test or !external_backing) return error.SkipZigTest;
    try preparePoolWorkers();
    defer RouterHost.reset();
    const s = &states[0];
    const cap = s.memory_cap;
    const base: i64 = memory.base;
    const middle = memory.base + 4096;
    try std.testing.expectEqual(-13, RouterHost.call(.{ .rax = 0x22001, .rdi = cap, .rsi = 4096, .rdx = 7 }));
    try std.testing.expectEqual(base, RouterHost.call(.{ .rax = 0x22001, .rdi = cap, .rsi = 8193, .rdx = 3 }));
    for (19..22) |slot| @memset(&s.backing[slot], @intCast(slot));
    const before = s.pts[2];
    const frame = try backing_pool.plan.frame(20);
    for ([_]u64{ 1, 0 }) |prot| {
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x22002, .rdi = cap, .rsi = middle, .rdx = 4096, .r10 = prot }));
        try std.testing.expectEqual(if (prot == 0) 0 else frame | 5 | nx, s.pts[2][1]);
        try std.testing.expectEqual(frame | 1 | nx, backing_pool.entry(20));
        try std.testing.expectEqual(prot != 0, byte(s, middle, false) != null);
        try std.testing.expect(byte(s, middle, true) == null);
        try std.testing.expectEqual(20, s.backing[20][0]);
    }
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x22003, .rdi = cap, .rsi = middle, .rdx = 1 }));
    try std.testing.expectEqual(frame | 3 | nx, backing_pool.entry(20));
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[20], 0));
    try std.testing.expectEqual(107, RouterHost.call(.{ .rax = 0x22000, .rdi = cap }));
    // A range spanning the hole must fail before altering the first page.
    try std.testing.expectEqual(-12, RouterHost.call(.{ .rax = 0x22003, .rdi = cap, .rsi = memory.base, .rdx = 12288 }));
    try std.testing.expectEqual(1, RouterHost.flushes);
    try std.testing.expectEqual(before[0], s.pts[2][0]);
    try std.testing.expectEqual(before[2], s.pts[2][2]);
    try std.testing.expectEqual(base + 4096, RouterHost.call(.{ .rax = 0x22001, .rdi = cap, .rsi = 4096, .rdx = 3 }));
    try std.testing.expectEqualDeep(before, s.pts[2]);
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[19], 19));
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[20], 0));
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[21], 21));
}

test "native pool forced stop releases pins and reclaim rebinds the same partition with fresh authority" {
    if (!router_test or !external_backing) return error.SkipZigTest;
    try preparePoolWorkers();
    defer RouterHost.reset();
    const worker = &states[0];
    const peer = &states[1];
    const old = worker.memory_cap;
    const id = handle(0);
    const backing = @intFromPtr(worker.backing);
    const tail = states.len * @sizeOf(Payload);
    RouterHost.ram[tail] = 0x77;
    peer.backing[2][0] = 0x88;
    const query = Frame{ .rax = 0x22000, .rdi = old };
    try std.testing.expectEqual(@as(i64, memory.base), RouterHost.call(.{ .rax = 0x22001, .rdi = old, .rsi = 8192, .rdx = 3 }));
    @memset(&worker.backing[19], 0x91);
    @memset(&worker.backing[20], 0x92);
    try std.testing.expectEqual(1, RouterHost.call(.{ .rax = 0x100da, .rdi = memory.base + 4096 }));
    try std.testing.expectEqual(-13, RouterHost.call(.{ .rax = 0x22003, .rdi = old, .rsi = memory.base, .rdx = 8192 }));
    try std.testing.expectEqual(-13, RouterHost.call(.{ .rax = 0x22002, .rdi = old, .rsi = memory.base, .rdx = 8192, .r10 = 0 }));
    try std.testing.expectEqual(0, RouterHost.flushes);
    try std.testing.expectEqual(107, RouterHost.call(query));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x22002, .rdi = old, .rsi = memory.base, .rdx = 4096, .r10 = 1 }));
    try std.testing.expectEqual(0, backing_pool.entry(19) & 2);
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(supervisorSlot(), active);
    const reclaim = Frame{ .rax = 0x20002, .rdi = id };
    try std.testing.expectEqual(-16, RouterHost.call(reclaim));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = id }));
    try std.testing.expectEqual(0, worker.memory_cap);
    try std.testing.expectEqual(0, worker.execution.clear_tid);
    try std.testing.expectEqual(0, std.mem.readInt(u32, worker.backing[20][0..4], .little));
    try std.testing.expectEqual(0x92, worker.backing[20][4]);
    try std.testing.expectEqual(0, RouterHost.call(reclaim));
    try std.testing.expectEqual(-9, RouterHost.call(reclaim));
    try std.testing.expect(!worker.admitted and worker.root[0] == 0);
    for (worker.payload(), 0..) |*page, i| {
        try std.testing.expect(std.mem.allEqual(u8, page, 0));
        try std.testing.expectEqual(try backing_pool.plan.frame(i) | 3 | nx, backing_pool.entry(i));
    }
    try std.testing.expect(RouterHost.call(.{ .rax = 0x20000, .rdi = 0xa001, .rsi = 0 }) > 0);
    try std.testing.expectEqual(backing, @intFromPtr(worker.backing));
    try std.testing.expect(worker.memory_cap != old and handle(0) != id);
    try std.testing.expectEqual(0, backing_pool.entry(1) & 2);
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(0, active);
    try std.testing.expectEqual(-13, RouterHost.call(query));
    try std.testing.expectEqual(109, RouterHost.call(.{ .rax = 0x22000, .rdi = worker.memory_cap }));
    try std.testing.expectEqual(0x88, peer.backing[2][0]);
    try std.testing.expectEqual(0x77, RouterHost.ram[tail]);
}

// Two application windows and a deliberately small shared frame budget.
// Host memory models the aliases, not the MMU that would connect them.
const FaultHost = struct {
    const n = 38; // Two complete 19-page ELF images.
    var ram: [2][n][4096]u8 align(4096) = undefined;
    var records: [2][n]Page = undefined;
    var anon: [2]Table align(4096) = undefined;
    var tables: [2][2]Table align(4096) = undefined;
    var leaves: [1024]u64 align(4096) = undefined;
    var refs: [n]u16 = undefined;
    var unused: [n]u32 = undefined;
    var address: usize = 0;
    var invalidations: usize = 0;

    fn bind(s: *State, i: usize) void {
        @memset(&records[i], .{});
        @memset(&anon[i], 0);
        @memset(&tables[i], @splat(0));
        s.children = &.{};
        s.pts = &tables[i];
        s.pages = records[i][0..frames.total];
        s.backing = ram[i][0..frames.total];
    }

    fn init() !*State {
        return initBudget(4);
    }

    fn initBudget(total: usize) !*State {
        connections_profile = false;
        channel_profile = false;
        channels = initChannels();
        active = 1;
        supervised = true;
        RouterHost.root = null;
        RouterHost.flushes = 0;
        reclaimed = 0;
        const supervisor = &states[supervisorSlot()];
        supervisor.* = .{};
        supervisor.admitted = true;
        supervisor.children = &.{};
        deferred_pages = 0;
        invalidations = 0;
        storage.layout = try Storage.planDesktop(&.{.{ .base = 1 << 20, .length = 255 << 20, .kind = 0 }});
        @memset(&refs, 0);
        @memset(&leaves, 0);
        frames.init(total, unused[0..total], refs[0..total], &leaves);
        for (states[1..3], 0..) |*s, i| {
            s.* = .{};
            bind(s, i);
            @memset(std.mem.asBytes(&ram[i]), 0xa5);
            s.admitted = true;
            s.generation = 1;
            s.memory_cap = 0x40000100 | (i + 2);
        }
        return &states[1];
    }
};

test "native fault stack first touch zeroes one frame and reuses the table" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const s = try FaultHost.init();
    const low = launch.desktop_stack_low;
    FaultHost.address = low + 123;
    const input = Frame{ .cs = 0x23, .vector = 14, .error_code = 6, .rip = 0x202123, .rax = 0x1234 };
    const resumed = exception(&input);
    try std.testing.expectEqualDeep(input, resumed.*);
    try std.testing.expect(RouterHost.root == &s.root);
    try std.testing.expectEqual(low, s.pages[0].address);
    try std.testing.expectEqual(storage.frame(0) | 7 | nx, s.userLeaf(s.pages[0]).*);
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[0], 0));
    try std.testing.expectEqual(0xa5, s.backing[1][0]);
    s.backing[0][0] = 0x42;
    try std.testing.expect(!desktopPageFault(4, low));
    try std.testing.expect(desktopPageFault(4, low + 4096));
    try std.testing.expectEqual(1, s.pt_count);
    try std.testing.expectEqual(2, frames.free);
    try std.testing.expectEqual(2, FaultHost.invalidations);
    try std.testing.expectEqual(0x42, s.backing[0][0]);
}

test "native fault reserved first touch survives exhaustion and unmap recovers credits" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const s = try FaultHost.init();
    const cap = s.memory_cap;
    const base: i64 = memory.base;
    const map = Frame{ .rax = 0x22001, .rdi = cap, .rsi = 4 * 4096, .rdx = 3 };
    try std.testing.expectEqual(base, RouterHost.call(map));
    try std.testing.expectEqual(4, deferred_pages);
    try std.testing.expectEqual(4, frames.free);
    try std.testing.expectEqual(0, s.available());
    try std.testing.expectEqual(-12, RouterHost.call(map));
    try std.testing.expect(!desktopPageFault(6, launch.desktop_stack_low));
    const middle = memory.base + 4096;
    try std.testing.expectEqual(2 << 12, s.anonLeaf(middle).*);
    try std.testing.expect(byte(s, middle, false) == null);
    FaultHost.address = middle + 4095;
    const input = Frame{ .cs = 0x23, .vector = 14, .error_code = 6, .rip = 0x202345 };
    try std.testing.expectEqualDeep(input, exception(&input).*);
    try std.testing.expectEqual(3, deferred_pages);
    try std.testing.expectEqual(3, frames.free);
    try std.testing.expectEqual(0, s.available());
    try std.testing.expectEqual(storage.frame(0) | 7 | nx, s.anonLeaf(middle).*);
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[1], 0));
    try std.testing.expectEqual(0xa5, s.backing[0][0]);
    byte(s, middle, true).?.* = 0x55;
    try std.testing.expect(!desktopPageFault(6, middle));
    try std.testing.expectEqual(0x55, s.backing[1][0]);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x22003, .rdi = cap, .rsi = memory.base, .rdx = 4 * 4096 }));
    try std.testing.expectEqual(1, RouterHost.flushes);
    try std.testing.expectEqual(0, deferred_pages);
    try std.testing.expectEqual(4, s.available());
    try std.testing.expect(std.mem.allEqual(u64, &FaultHost.anon[0], 0));
    try std.testing.expect(std.mem.allEqual(u8, &s.backing[1], 0));
    try std.testing.expect(!desktopPageFault(4, middle));
    try std.testing.expect(desktopPageFault(6, launch.desktop_stack_start - 1));
    try std.testing.expectEqual(storage.frame(0), frames.frame(1, 0));
    try std.testing.expectEqual(1, frames.next);
}

test "native fault denied write terminates only its owner and retains credits until release" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const s = try FaultHost.init();
    const peer = &states[2];
    peer.execution.frame.rip = 0x205678;
    const id = handle(1);
    s.root[0] = phys(&s.pdpt) | 7;
    try std.testing.expectEqual(@as(i64, memory.base), RouterHost.call(.{ .rax = 0x22001, .rdi = s.memory_cap, .rsi = 8192, .rdx = 1 }));
    try std.testing.expect(desktopPageFault(4, memory.base));
    try std.testing.expectEqual(storage.frame(0) | 5 | nx, s.anonLeaf(memory.base).*);
    try std.testing.expectEqual(storage.frame(0) | 1 | nx, frames.entry(1, 0).*);
    FaultHost.address = memory.base + 4096;
    const resumed = exception(&.{ .cs = 0x23, .vector = 14, .error_code = 6, .rip = 0x202456 });
    try std.testing.expect(s.terminal and !peer.terminal);
    try std.testing.expectEqual(142, s.status);
    try std.testing.expectEqual(2, s.terminal_kind);
    try std.testing.expectEqual(0, s.memory_cap);
    try std.testing.expectEqual(2, active);
    try std.testing.expectEqual(0x205678, resumed.rip);
    try std.testing.expect(RouterHost.root == &peer.root);
    try std.testing.expectEqual(1, deferred_pages);
    try std.testing.expectEqual(3, frames.free);
    try std.testing.expectEqual(0xa5, s.backing[1][0]);
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(DesktopRoles.owner_slot, active);
    const reclaim = Frame{ .rax = 0x20002, .rdi = id };
    try std.testing.expectEqual(0, RouterHost.call(reclaim));
    try std.testing.expectEqual(-9, RouterHost.call(reclaim));
    try std.testing.expectEqual(0, s.root[0]);
    try std.testing.expect(!s.admitted and s.count == 0);
    try std.testing.expectEqual(0, deferred_pages);
    try std.testing.expectEqual(4, frames.free);
    try std.testing.expect(std.mem.allEqual(u64, &FaultHost.leaves, 0));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(2, active);
    try std.testing.expect(desktopPageFault(4, launch.desktop_stack_low));
}

test "native fault stale authority, invalid hints and denied data access preserve reservations" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const s = try FaultHost.init();
    const cap = s.memory_cap;
    const base = memory.base;
    try std.testing.expectEqual(@as(i64, base), RouterHost.call(.{ .rax = 0x22001, .rdi = cap, .rsi = 8192, .rdx = 3 }));
    const before = FaultHost.records[0];
    const leaf = s.anonLeaf(base);
    const hint = leaf.*;
    for ([_]u64{ 0, 1, 2, 3, 5, 7, 12, 14, 20, 22, 36 }) |code| {
        try std.testing.expect(!desktopPageFault(code, base));
    }
    for ([_]u64{ 0, hint | 1, 2 << 12, 3 << 12, nx }) |bad| {
        leaf.* = bad;
        try std.testing.expect(!desktopPageFault(4, base));
        try std.testing.expectEqual(bad, leaf.*);
    }
    leaf.* = hint;
    s.generation += 1;
    try std.testing.expect(!desktopPageFault(4, base));
    s.generation -= 1;
    s.memory_cap = states[2].memory_cap;
    try std.testing.expect(!desktopPageFault(4, base));
    s.memory_cap = cap;
    for ([_]*bool{ &s.frozen, &s.terminal, &s.image_commit.pending, &s.admitted }) |flag| {
        flag.* = !flag.*;
        try std.testing.expect(!desktopPageFault(4, base));
        flag.* = !flag.*;
    }
    try std.testing.expectEqualDeep(before, FaultHost.records[0]);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x22002, .rdi = cap, .rsi = base, .rdx = 4096, .r10 = 0 }));
    try std.testing.expect(!desktopPageFault(4, base));
    try std.testing.expect(!desktopPageFault(6, base));
    try std.testing.expectEqual(hint, leaf.*);
    try std.testing.expectEqual(2, deferred_pages);
    try std.testing.expectEqual(4, frames.free);
    try std.testing.expectEqual(0, FaultHost.invalidations);
    try std.testing.expect(std.mem.allEqual(u8, std.mem.asBytes(&FaultHost.ram), 0xa5));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x22002, .rdi = cap, .rsi = base, .rdx = 4096, .r10 = 1 }));
    try std.testing.expect(desktopPageFault(4, base));
    try std.testing.expectEqual(storage.frame(0) | 5 | nx, leaf.*);
}

test "native fault stack guard and table exhaustion refuse before frame claim" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const s = try FaultHost.init();
    const low = launch.desktop_stack_low;
    for ([_]usize{ low - 1, launch.desktop_stack_start, arenaEnd(s), std.math.maxInt(usize) }) |address| {
        try std.testing.expect(!desktopPageFault(6, address));
    }
    const dir = low / memory.leaf_span;
    s.pd[dir] = 7;
    try std.testing.expect(!desktopPageFault(4, low));
    try std.testing.expectEqual(7, s.pd[dir]);
    s.pd[dir] = 0;
    try std.testing.expectEqual(4, frames.free);
    try std.testing.expect(desktopPageFault(4, low));
    try std.testing.expect(desktopPageFault(6, low + memory.leaf_span));
    const pd = s.pd;
    const records = FaultHost.records[0];
    try std.testing.expect(!desktopPageFault(6, low + 2 * memory.leaf_span));
    try std.testing.expectEqualDeep(pd, s.pd);
    try std.testing.expectEqualDeep(records, FaultHost.records[0]);
    try std.testing.expectEqual(2, frames.free);
    try std.testing.expectEqual(2, s.pt_count);
    try std.testing.expectEqual(2, FaultHost.invalidations);
}

test "native fault copy on write spends one split credit and upgrades the final reference in place" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const parent = try FaultHost.init();
    const child = &states[2];
    const base = memory.base;
    try std.testing.expectEqual(@as(i64, base), RouterHost.call(.{ .rax = 0x22001, .rdi = parent.memory_cap, .rsi = 8192, .rdx = 3 }));
    try std.testing.expect(desktopPageFault(6, base));
    @memset(&parent.backing[0], 0x57);
    parent.frozen = true;
    child.copyDesktop(parent);
    parent.frozen = false;
    // Host arrays cannot alias the same frame. Seed the child's view once.
    @memcpy(&child.backing[0], &parent.backing[0]);
    const original = storage.frame(0);
    for ([_]*State{ parent, child }) |s| {
        try std.testing.expectEqual(original | 5 | nx, s.anonLeaf(base).*);
        try std.testing.expectEqual(original | 1 | nx, frames.entry(backingOwner(s), 0).*);
        try std.testing.expect(s.pages[0].cow and s.pages[1].deferred);
    }
    try std.testing.expectEqual(0, parent.available());
    try std.testing.expectEqual(2, deferred_pages);
    try std.testing.expectEqual(1, frames.duplicates);
    try std.testing.expect(!desktopPageFault(7, base + 4096));
    FaultHost.address = base + 15;
    const write = Frame{ .cs = 0x23, .vector = 14, .error_code = 7, .rip = 0x202abc };
    try std.testing.expectEqualDeep(write, exception(&write).*);
    try std.testing.expectEqual(0, frames.duplicates);
    try std.testing.expectEqual(2, frames.free);
    try std.testing.expectEqual(0, parent.available());
    try std.testing.expectEqual(storage.frame(1) | 7 | nx, parent.anonLeaf(base).*);
    try std.testing.expectEqual(storage.frame(1) | 3 | nx, frames.entry(1, 0).*);
    try std.testing.expect(std.mem.allEqual(u8, &parent.backing[0], 0x57));
    try std.testing.expect(!desktopPageFault(7, base));
    active = 2;
    try std.testing.expectEqual(original | 5 | nx, child.anonLeaf(base).*);
    try std.testing.expect(desktopPageFault(7, base));
    try std.testing.expectEqual(original | 7 | nx, child.anonLeaf(base).*);
    try std.testing.expectEqual(original | 3 | nx, frames.entry(2, 0).*);
    try std.testing.expectEqual(2, frames.free);
    try std.testing.expectEqual(2, frames.next);
    for ([_]*State{ parent, child }) |s| {
        s.releaseImage();
        try std.testing.expect(std.mem.allEqual(u8, &s.backing[0], 0));
    }
    try std.testing.expectEqual(4, frames.free);
    try std.testing.expectEqual(0, deferred_pages);
    try std.testing.expect(std.mem.allEqual(u16, &FaultHost.refs, 0));
}

const ForkHost = struct {
    fn setup(total: usize) !*State {
        const parent = try FaultHost.initBudget(total);
        connections_profile = true;
        channel_profile = true;
        const child = &states[2];
        child.admitted = false;
        child.generation = 0;
        child.memory_cap = 0;
        return parent;
    }

    fn park(total: usize) !Frame {
        const parent = try setup(total);
        try std.testing.expectEqual(@as(i64, memory.base), RouterHost.call(.{
            .rax = 0x22001,
            .rdi = parent.memory_cap,
            .rsi = 8192,
            .rdx = 3,
        }));
        try std.testing.expect(desktopPageFault(6, memory.base));
        @memset(&parent.backing[0], 0x63);
        parent.execution.clear_tid = memory.base + 64;
        parent.execution.fs = memory.base + 128;
        parent.execution.signal_mask = 4;
        RouterHost.fp[40] = 0x42;
        return freeze(parent, 0x203456);
    }

    fn freeze(parent: *State, rip: usize) !Frame {
        _ = RouterHost.call(.{ .rax = 0x23003, .rip = rip, .rsp = 0x800c000, .r12 = 123 });
        try std.testing.expect(parent.frozen and active == supervisorSlot());
        const token = RouterHost.call(.{ .rax = 0x23004, .rdi = handle(1) });
        try std.testing.expectEqual(1, token);
        for (channels[0..2]) |*channel| {
            const reader = RouterHost.call(.{ .rax = 0x24000, .rdi = 0xd001 });
            try std.testing.expectEqual(@as(i64, @intCast(channel.cap(0))), reader);
        }
        return .{
            .rax = 0x23006,
            .rdi = 0xa001,
            .rsi = handle(1),
            .rdx = 2,
            .r10 = @intCast(token),
            .r8 = channels[0].cap(0),
            .r9 = channels[1].cap(1),
        };
    }

    fn clone(request: Frame) !void {
        try std.testing.expectEqual(@as(i64, 0xb0000103), RouterHost.call(request));
        // Separate host buffers model the initial contents of each shared frame.
        const child = &states[2];
        for (child.pages[0..child.count], 0..) |page, i| {
            if (page.cow) @memcpy(&child.backing[i], &states[1].backing[i]);
        }
    }
};

test "native fork frozen source publishes child context and splits only the written frame" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const request = try ForkHost.park(4);
    const parent = &states[1];
    const child = &states[2];
    try ForkHost.clone(request);
    try std.testing.expect(child.admitted and !child.frozen and !parent.frozen);
    try std.testing.expectEqual(child.pid(2), parent.execution.frame.rax);
    try std.testing.expectEqual(parent.pid(1), child.parent_pid);
    try std.testing.expectEqual(0, child.execution.frame.rax);
    try std.testing.expectEqual(0x203456, child.execution.frame.rip);
    try std.testing.expectEqual(123, child.execution.frame.r12);
    try std.testing.expectEqual(0x42, child.execution.fp[40]);
    try std.testing.expectEqual(parent.execution.fs, child.execution.fs);
    try std.testing.expectEqual(4, child.execution.signal_mask);
    try std.testing.expectEqual(0, child.execution.clear_tid);
    try std.testing.expectEqual(memory.base + 64, parent.execution.clear_tid);
    try std.testing.expectEqual(0x40000103, child.execution.frame.rdi);
    try std.testing.expectEqual(0x50000103, child.execution.frame.r8);
    try std.testing.expectEqual(request.r8, child.execution.frame.rsi);
    try std.testing.expectEqual(request.r9, child.execution.frame.rdx);
    try std.testing.expect(ownedChannel(2, request.r8) == &channels[0] and ownedChannel(2, request.r9) == &channels[1]);
    try std.testing.expect(ownedChannel(active, request.r8) == null and ownedChannel(active, request.r9) == null);
    try std.testing.expectEqual(1, frames.duplicates);
    try std.testing.expectEqual(2, deferred_pages);
    try std.testing.expectEqual(0, child.available());
    const original = storage.frame(0) | 5 | nx;
    try std.testing.expectEqual(original, child.anonLeaf(memory.base).*);
    try std.testing.expectEqual(original, parent.anonLeaf(memory.base).*);
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(1, active);
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(2, active);
    FaultHost.address = memory.base;
    const write = Frame{ .cs = 0x23, .vector = 14, .error_code = 7, .rip = 0x203457 };
    try std.testing.expectEqualDeep(write, exception(&write).*);
    try std.testing.expectEqual(storage.frame(1) | 7 | nx, child.anonLeaf(memory.base).*);
    try std.testing.expectEqual(original, parent.anonLeaf(memory.base).*);
    try std.testing.expect(std.mem.allEqual(u8, &child.backing[0], 0x63));
    try std.testing.expectEqual(0, frames.duplicates);
    try std.testing.expect(desktopPageFault(4, memory.base + 4096));
    try std.testing.expect(parent.pages[1].deferred and !child.pages[1].deferred);
    try std.testing.expectEqual(1, deferred_pages);
}

test "native fork refusal preserves source and endpoint ownership until cancellation" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const request = try ForkHost.park(3);
    const before = FaultHost.records[0];
    const leaf = FaultHost.anon[0];
    var bad = request;
    bad.rdi = 0;
    try std.testing.expectEqual(-13, RouterHost.call(bad));
    bad = request;
    bad.r10 += 1;
    try std.testing.expectEqual(-9, RouterHost.call(bad));
    bad = request;
    bad.r9 = channels[0].cap(1);
    try std.testing.expectEqual(-13, RouterHost.call(bad));
    try std.testing.expectEqual(-12, RouterHost.call(request));
    try std.testing.expect(states[1].frozen and !states[2].admitted);
    try std.testing.expectEqual(0, states[2].generation);
    try std.testing.expectEqual(0, states[2].root[0]);
    try std.testing.expectEqualDeep(before, FaultHost.records[0]);
    try std.testing.expectEqualDeep(leaf, FaultHost.anon[0]);
    try std.testing.expectEqual(0, frames.duplicates);
    try std.testing.expectEqual(1, deferred_pages);
    for (channels[0..2]) |channel| {
        for (channel.owners) |owner| try std.testing.expectEqual(supervisorSlot(), owner.?);
    }
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x23005, .rdi = request.rsi, .rsi = request.r10 }));
    try std.testing.expectEqual(-16, RouterHost.call(request));
    try std.testing.expectEqual(-11, RouterHost.call(.{ .rax = 0x1fffe }));
    try std.testing.expectEqual(1, active);
}

const ExecHost = struct {
    const base = 0x900000;
    const args = base + 3 * 4096;
    var ram: [4][4096]u8 align(4096) = undefined;
    var records: [4]Page = undefined;

    fn prepare(total: usize) !Frame {
        try ForkHost.clone(try ForkHost.park(total));
        _ = RouterHost.call(.{ .rax = 0x1fffe });
        _ = RouterHost.call(.{ .rax = 0x1fffe });
        try std.testing.expectEqual(2, active);
        _ = RouterHost.call(.{ .rax = 0x23003, .rip = 0x203abc, .r12 = 0x99 });
        try std.testing.expect(active == supervisorSlot() and states[2].frozen);

        // The supervisor supplies three pages of ELF input and one argument page.
        const geometry = @import("backing_geometry.zig");
        backing_pool = .{};
        backing_pool.initialize(try geometry.Plan.init(0x20000000, geometry.bytes, 0xffff800020000000), physical);
        backing_partitions[active] = try @import("backing_pool.zig").Partition.filesystemDesktop(active, FsRoles.domain_count);
        const owner = &states[active];
        owner.backing = &ram;
        owner.pages = &records;
        owner.count = records.len;
        for (&records, 0..) |*page, i| page.* = .{ .address = base + i * 4096, .flags = 7 | nx };
        const image = elf.testImage(0x202000, 8, false);
        @memset(std.mem.asBytes(&ram), 0);
        @memcpy(std.mem.asBytes(&ram)[0..image.len], &image);
        ram[3][0] = 1;
        ram[3][4] = 5;
        ram[3][6] = 1;
        @memcpy(ram[3][128..133], "demo\x00");
        staged = .{};
        const grant = RouterHost.call(.{ .rax = 0x2300c, .rdi = 0xa001, .rsi = image.len });
        try std.testing.expect(grant > 0);
        const id: u64 = @intCast(grant);
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x2300d, .rdi = 0xa001, .rsi = id, .rdx = base, .r10 = image.len }));
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x2300e, .rdi = 0xa001, .rsi = id }));
        return .{ .rax = 0x23007, .rdi = 0xa001, .rsi = handle(2), .rdx = id, .r10 = states[2].freeze_sequence, .r8 = args };
    }
};

test "native fork exec replaces the child at exact capacity and waits for publication after revocation" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const request = try ExecHost.prepare(21);
    const child = &states[2];
    const parent = &states[1];
    const endpoint = child.channel_cap;
    try std.testing.expectEqual(17, child.available());
    try std.testing.expectEqual(0, RouterHost.call(request));
    try std.testing.expect(child.frozen and child.image_commit.pending);
    try std.testing.expectEqual(19, child.count);
    try std.testing.expectEqual(0, child.available());
    try std.testing.expectEqual(0, frames.duplicates);
    try std.testing.expectEqual(1, deferred_pages);
    try std.testing.expectEqual(0, child.anonLeaf(memory.base).*);
    try std.testing.expect(byte(child, memory.base, false) == null);
    try std.testing.expectEqual(storage.frame(0) | 5 | nx, parent.anonLeaf(memory.base).*);
    try std.testing.expect(std.mem.allEqual(u8, &parent.backing[0], 0x63));
    try std.testing.expectEqual(0x201000, child.execution.frame.rip);
    try std.testing.expectEqual(launch.launch_stack_pointer, child.execution.frame.rsp);
    try std.testing.expectEqual(0, child.execution.frame.r12);
    try std.testing.expectEqual(0, child.execution.fs);
    try std.testing.expectEqual(4, child.execution.signal_mask);
    try std.testing.expectEqual(0, child.execution.fp[40]);
    try std.testing.expectEqual(0x40000103, child.memory_cap);
    try std.testing.expectEqual(parent.pid(1), child.parent_pid);
    try std.testing.expect(ownedChannel(2, endpoint) == &channels[0]);
    try std.testing.expectEqual(5, child.pages[1].flags);
    try std.testing.expectEqual(7 | nx, child.pages[2].flags);
    var arg: [5]u8 = undefined;
    try std.testing.expect(readUserBytes(child, launch.package_launch_strings_address, &arg));
    try std.testing.expectEqualStrings("demo\x00", &arg);
    const query = Frame{ .rax = 0x23008, .rdi = 0xa001, .rsi = request.rsi };
    try std.testing.expectEqual(1, RouterHost.call(query));
    try std.testing.expectEqual(request.rdx, states[active].execution.frame.rdx);
    try std.testing.expectEqual(1, states[active].execution.frame.r8);
    try std.testing.expectEqual(-16, RouterHost.call(.{ .rax = 0x23005, .rdi = request.rsi, .rsi = request.r10 }));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x2300f, .rdi = 0xa001, .rsi = request.rdx }));
    try std.testing.expectEqual(-13, RouterHost.call(request));
    var publish = Frame{ .rax = 0x23009, .rdi = 0xa001, .rsi = request.rsi, .rdx = request.r10 + 1 };
    try std.testing.expectEqual(-9, RouterHost.call(publish));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expect(active == supervisorSlot() and child.frozen);
    publish.rdx = request.r10;
    try std.testing.expectEqual(0, RouterHost.call(publish));
    try std.testing.expect(!child.frozen and !child.image_commit.pending);
    try std.testing.expectEqual(-13, RouterHost.call(publish));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expect(active == 2 and RouterHost.root == &child.root);
    try std.testing.expectEqual(0x201000, child.execution.frame.rip);
    _ = RouterHost.call(.{ .rax = 0x100e7, .rdi = 7 });
    try std.testing.expect(active == supervisorSlot() and child.terminal);
    try std.testing.expect(ownedChannel(2, endpoint) == null);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20002, .rdi = request.rsi }));
    try std.testing.expectEqual(19, parent.available());
    try std.testing.expectEqual(1, deferred_pages);
    try std.testing.expect(std.mem.allEqual(u8, std.mem.sliceAsBytes(child.backing[0..19]), 0));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = handle(1) }));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20002, .rdi = handle(1) }));
    try std.testing.expectEqual(21, frames.free);
    try std.testing.expectEqual(0, deferred_pages);
    try std.testing.expect(std.mem.allEqual(u64, &FaultHost.leaves, 0));
}

test "native fork exec refusal keeps the old address space resumable one frame below capacity" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const request = try ExecHost.prepare(20);
    const child = &states[2];
    const before = child.execution;
    const root = child.root;
    const records = FaultHost.records[1];
    const leaves = FaultHost.leaves;
    const user = FaultHost.anon[1];
    const reader = child.channel_cap;
    const writer = child.channel_reply_cap;
    var bad = request;
    bad.r10 += 1;
    try std.testing.expectEqual(-9, RouterHost.call(bad));
    bad = request;
    bad.r8 = ExecHost.args + 4096 - 1;
    try std.testing.expectEqual(-14, RouterHost.call(bad));
    ExecHost.ram[3][6] = 0;
    try std.testing.expectEqual(-22, RouterHost.call(request));
    ExecHost.ram[3][6] = 1;
    try std.testing.expectEqual(18, child.available() + child.committed());
    try std.testing.expectEqual(-12, RouterHost.call(request));
    try std.testing.expect(child.frozen and !child.image_commit.pending);
    try std.testing.expectEqual(0, child.image_commit.sequence);
    try std.testing.expectEqualDeep(before, child.execution);
    try std.testing.expectEqualDeep(root, child.root);
    try std.testing.expectEqualDeep(records, FaultHost.records[1]);
    try std.testing.expectEqualDeep(leaves, FaultHost.leaves);
    try std.testing.expectEqualDeep(user, FaultHost.anon[1]);
    try std.testing.expectEqual(1, frames.duplicates);
    try std.testing.expectEqual(2, deferred_pages);
    try std.testing.expect(ownedChannel(2, reader) == &channels[0] and ownedChannel(2, writer) == &channels[1]);
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x2300f, .rdi = 0xa001, .rsi = request.rdx }));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x23005, .rdi = request.rsi, .rsi = request.r10 }));
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(-11, RouterHost.call(.{ .rax = 0x1fffe }));
    try std.testing.expect(active == 2 and RouterHost.root == &child.root);
    try std.testing.expectEqual(0x203abc, child.execution.frame.rip);
    try std.testing.expect(desktopPageFault(7, memory.base));
    try std.testing.expect(std.mem.allEqual(u8, &child.backing[0], 0x63));
    try std.testing.expectEqual(0, frames.duplicates);
}

test "native fork freeze waits for worker retirement" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const parent = try FaultHost.init();
    connections_profile = true;
    var workers = [_]Child{.{ .used = true }};
    parent.children = &workers;
    defer parent.children = &.{};
    try std.testing.expectEqual(-16, RouterHost.call(.{ .rax = 0x23003 }));
    try std.testing.expect(!parent.frozen and parent.freeze_sequence == 0);
    workers[0].used = false;
    _ = RouterHost.call(.{ .rax = 0x23003 });
    try std.testing.expect(parent.frozen and parent.freeze_sequence == 1 and active == 2);
}

test "native fork loaded ELF shares immutable text and splits the writable startup stack" {
    if (!router_test or !desktop_profile) return error.SkipZigTest;
    const parent = try ForkHost.setup(38);
    const bytes = elf.testImage(0x202000, 8, true);
    const image = try elf.parseDesktop(&bytes);
    load(parent, &bytes, &image, &bootstrap, 1);
    try ForkHost.clone(try ForkHost.freeze(parent, image.entry));
    const child = &states[2];
    try std.testing.expectEqual(19, frames.duplicates);
    try std.testing.expectEqual(0, child.available());
    try std.testing.expect(child.root[0] != parent.root[0]);
    for (parent.pages[0..parent.count], 0..) |page, i| {
        try std.testing.expectEqualDeep(page, child.pages[i]);
        try std.testing.expectEqual(storage.frame(i) | (page.flags & ~@as(u64, 2)), child.userLeaf(page).*);
        try std.testing.expectEqual(parent.userLeaf(page).*, child.userLeaf(page).*);
        try std.testing.expectEqual(2, frames.count(&storage, 2, i));
    }
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    _ = RouterHost.call(.{ .rax = 0x1fffe });
    try std.testing.expectEqual(2, active);
    try std.testing.expect(!desktopPageFault(7, image.entry));
    try std.testing.expect(!desktopPageFault(7, 0x202000)); // RELRO
    try std.testing.expectEqual(19, frames.duplicates);
    const stack = launch.launch_stack_pointer;
    const slot = 3 + (stack - launch.desktop_stack_start) / 4096;
    try std.testing.expect(desktopPageFault(7, stack));
    try std.testing.expectEqual(18, frames.duplicates);
    try std.testing.expectEqual(storage.frame(19) | 7 | nx, child.userLeaf(child.pages[slot]).*);
    try std.testing.expectEqual(storage.frame(slot) | 5 | nx, parent.userLeaf(parent.pages[slot]).*);
    try std.testing.expectEqualSlices(u8, &parent.backing[slot], &child.backing[slot]);
    try std.testing.expectEqual(2, std.mem.readInt(u64, child.backing[slot][0..8], .little));
}


const RestartHost = struct {
    fn prepare() !Frame {
        const child_request = try ExecHost.prepare(21);
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20007, .rdi = handle(2) }));
        try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x20002, .rdi = handle(2) }));
        const manager = &states[1];
        manager.frozen = true;
        for (0..2) |i| {
            const reader: u64 = @intCast(RouterHost.call(.{ .rax = 0x24000, .rdi = 0xd001 }));
            if (i == 0) {
                manager.channel_cap = reader;
                try std.testing.expect(ownedChannel(active, reader).?.transfer(active, reader, 1));
            } else {
                manager.channel_reply_cap = states[active].execution.frame.rdx;
                try std.testing.expect(ownedChannel(active, manager.channel_reply_cap).?.transfer(active, manager.channel_reply_cap, 1));
            }
        }
        const reader: u64 = @intCast(RouterHost.call(.{ .rax = 0x24000, .rdi = 0xd001 }));
        _ = RouterHost.call(.{ .rax = 0x24000, .rdi = 0xd001 });
        const writer = states[active].execution.frame.rdx;
        std.mem.writeInt(u64, ExecHost.ram[3][512..520], reader, .little);
        std.mem.writeInt(u64, ExecHost.ram[3][520..528], writer, .little);
        manager_restart_pin = DesktopRestart.Pin.init(third_bytes[0..third_len], ExecHost.ram[3][0..512]);
        return .{ .rax = DesktopRestart.operation, .rdi = 0xa001, .rsi = handle(1), .rdx = child_request.rdx, .r10 = manager.freeze_sequence, .r8 = ExecHost.args };
    }
};

test "native restart resumed dispatch samples only the returning supervisor once" {
    if (!restart_router_test) return error.SkipZigTest;
    _ = try RestartHost.prepare();
    defer manager_restart_pin = .{};
    const owner = active;
    const prior = sustained_events.sequence;
    defer sustained_events.sequence = prior;
    restart_observation = true;
    active = 1;
    resumeObservation(&states[active]);
    try std.testing.expect(restart_observation);
    active = owner;
    sustained_events.sequence = 73;
    const s = &states[active];
    resumeObservation(s);
    try std.testing.expect(!restart_observation);
    try std.testing.expectEqual(73, s.context().frame.rdx);
    try std.testing.expectEqual(Console.emptyRequests(channels[0..channelCount()], &states, owner), s.context().frame.r8);
    sustained_events.sequence = 74;
    resumeObservation(s);
    try std.testing.expectEqual(73, s.context().frame.rdx);
}

test "native restart live hints require an empty bound channel and a live original worker" {
    if (!restart_router_test) return error.SkipZigTest;
    _ = try RestartHost.prepare();
    defer manager_restart_pin = .{};
    const peer = &states[1];
    peer.ready = true;
    peer.generation = 1;
    const empty = Console.emptyRequests(channels[0..channelCount()], &states, active) & 2;
    try std.testing.expectEqual(2, empty);
    try std.testing.expectEqual(0, restartLiveHints(empty)); // frozen
    peer.frozen = false;
    try std.testing.expectEqual(0, restartLiveHints(0));
    try std.testing.expectEqual(2 << 16, restartLiveHints(empty));
    peer.terminal = true;
    try std.testing.expectEqual(0, restartLiveHints(empty));
    peer.terminal = false;
    peer.generation = 2;
    try std.testing.expectEqual(0, restartLiveHints(empty));
}

test "native restart ordinary profile rejects manager replacement" {
    if (!router_test or !desktop_profile or desktop_restart) return error.SkipZigTest;
    const request = try RestartHost.prepare();
    defer manager_restart_pin = .{};
    try std.testing.expectEqual(-38, RouterHost.call(request));
    try std.testing.expect(states[1].frozen and states[1].image_commit.sequence == 0);
    // Model a committed image with otherwise live startup channels.
    const manager = &states[1];
    manager.frozen = false;
    manager.ready = true;
    ownedChannel(1, manager.channel_cap).?.read_started = true;
    try std.testing.expectEqual(-14, desktopConsoleStat(1, 0, 0));
    manager.image_commit.sequence = 1;
    manager_restart_pin.used = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, 0));
}

test "native restart actual manager replacement preserves PID and rotates channels" {
    if (!restart_router_test) return error.SkipZigTest;
    const request = try RestartHost.prepare();
    defer manager_restart_pin = .{};
    const manager = &states[1];
    const pid = manager.pid(1);
    const old = [2]u64{ manager.channel_cap, manager.channel_reply_cap };
    const fresh = [2]u64{ std.mem.readInt(u64, ExecHost.ram[3][512..520], .little), std.mem.readInt(u64, ExecHost.ram[3][520..528], .little) };
    var bad = request;
    bad.r10 = 0;
    try std.testing.expectEqual(-9, RouterHost.call(bad));
    try std.testing.expect(!manager_restart_pin.used);
    for (old) |endpoint| try std.testing.expect(ownedChannel(1, endpoint) != null);
    bad = request;
    bad.rdi = 0;
    try std.testing.expectEqual(-13, RouterHost.call(bad));
    ExecHost.ram[3][128] ^= 1;
    try std.testing.expectEqual(-13, RouterHost.call(request));
    ExecHost.ram[3][128] ^= 1;
    third_bytes[third_len - 1] ^= 1;
    try std.testing.expectEqual(-13, RouterHost.call(request));
    third_bytes[third_len - 1] ^= 1;
    try std.testing.expectEqual(0, RouterHost.call(request));
    try std.testing.expectEqual(pid, manager.pid(1));
    try std.testing.expectEqual(1, manager.generation);
    try std.testing.expect(manager.frozen and manager.image_commit.pending);
    try std.testing.expectEqualSlices(u64, &fresh, &.{ manager.channel_cap, manager.channel_reply_cap });
    for (old) |endpoint| try std.testing.expect(ownedChannel(1, endpoint) == null);
    for (fresh) |endpoint| try std.testing.expect(ownedChannel(1, endpoint) != null and ownedChannel(active, endpoint) == null);
    const receipt = Frame{ .rax = 0x23008, .rdi = 0xa001, .rsi = handle(1) };
    try std.testing.expectEqual(@as(i64, @intCast(request.r10)), RouterHost.call(receipt));
    try std.testing.expectEqual(request.rdx, states[active].execution.frame.rdx);
    try std.testing.expectEqual(1, states[active].execution.frame.r8);
    const publish = Frame{ .rax = 0x23009, .rdi = 0xa001, .rsi = handle(1), .rdx = request.r10 };
    try std.testing.expectEqual(0, RouterHost.call(publish));
    try std.testing.expect(!manager.frozen and !manager.image_commit.pending);
    try std.testing.expectEqual(-16, RouterHost.call(publish));
    try std.testing.expectEqual(@as(i64, @intCast(request.r10)), RouterHost.call(receipt));
    try std.testing.expectEqual(0, states[active].execution.frame.r8);
    try std.testing.expectEqual(-13, RouterHost.call(request));

    // Reproduce the replacement startup after consuming its launch record.
    const address = 0x08001000 - 72;
    const reader = ownedChannel(1, manager.channel_cap).?;
    const writer = ownedChannel(1, manager.channel_reply_cap).?;
    manager.ready = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    reader.read_started = true;
    for (0..3) |fd| {
        byte(manager, address, true).?.* = 0xaa;
        byte(manager, address + 143, true).?.* = 0xaa;
        try std.testing.expectEqual(0, desktopConsoleStat(1, fd, address));
        try std.testing.expectEqual(3, byte(manager, address, false).?.*);
        try std.testing.expectEqual(0, byte(manager, address + 143, false).?.*);
    }
    try std.testing.expectEqual(-9, desktopConsoleStat(1, 3, address));
    try std.testing.expectEqual(-14, desktopConsoleStat(1, 1, 0));
    try std.testing.expectEqual(-38, desktopConsoleStat(2, 1, address));
    manager.frozen = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    manager.frozen = false;
    manager.ready = false;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    manager.ready = true;
    manager.generation += 1;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    manager.generation -= 1;
    manager.image_commit.pending = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    manager.image_commit.pending = false;
    manager_restart_pin.used = false;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    manager_restart_pin.used = true;
    manager_restart_pin.valid = false;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
    manager_restart_pin.valid = true;
    writer.write_started = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, address));
}

test "native restart published manager can stat only its untouched console streams" {
    if (!restart_router_test) return error.SkipZigTest;
    const request = try RestartHost.prepare();
    defer manager_restart_pin = .{};
    try std.testing.expectEqual(0, RouterHost.call(request));
    const manager = &states[1];
    const reader = ownedChannel(1, manager.channel_cap).?;
    const writer = ownedChannel(1, manager.channel_reply_cap).?;
    const out = 0x08001000;
    manager.ready = true;
    reader.read_started = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    try std.testing.expectEqual(0, RouterHost.call(.{ .rax = 0x23009, .rdi = 0xa001, .rsi = handle(1), .rdx = request.r10 }));
    for (0..3) |fd| {
        try std.testing.expectEqual(0, desktopConsoleStat(1, fd, out));
        var stat: [144]u8 = undefined;
        try std.testing.expect(readUserBytes(manager, out, &stat));
        try std.testing.expectEqual(0o020600, std.mem.readInt(u32, stat[24..28], .little));
    }
    try std.testing.expectEqual(-9, desktopConsoleStat(1, 3, out));
    try std.testing.expectEqual(-14, desktopConsoleStat(1, 0, 0));
    try std.testing.expectEqual(-38, desktopConsoleStat(2, 0, out));
    manager.freeze_sequence += 1;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    manager.freeze_sequence -= 1;
    manager.ready = false;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    manager.ready = true;
    const endpoint = manager.channel_cap;
    manager.channel_cap = manager.channel_reply_cap;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    manager.channel_cap = endpoint;
    manager_restart_pin.used = false;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    manager_restart_pin.used = true;
    reader.read_started = false;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    reader.read_started = true;
    reader.stream.count = 1;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
    reader.stream.count = 0;
    writer.write_started = true;
    try std.testing.expectEqual(-38, desktopConsoleStat(1, 0, out));
}
