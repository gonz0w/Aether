// SPDX-License-Identifier: BSD-2-Clause
//! One synchronous foreground call at a time. The filesystem supervisor owns
//! the waiting shell. The desktop supervisor retains its epoch across calls.
const std = @import("std");
pub const Handoff = enum { fresh, peer, file, terminal, restartable, retired };
pub const operation = 0x28018;
pub const master = 0x2801a;
pub const slave = 0x2801b;
pub const hangup = std.math.maxInt(u64);

// The filesystem owner offers credit for the *next* byte. Never queue a
// rejected byte here. The terminal keeps it until a successful rendezvous.
pub const Pty = struct {
    ready: bool = false,
    credit: bool = false,
    accepted: bool = false,
    closed: bool = false,

    pub fn request(self: *Pty, cap: u64, key: u64, size: u64) i64 {
        if (cap != 0xf201) return -13;
        if (self.closed) return -32;
        const width = size & 0xffff;
        const height = size >> 16;
        if (width == 0 or width > 120 or height == 0 or height > 50 or
            key > 256 or (!self.ready and key != 0)) return -22;
        self.ready = true;
        self.accepted = self.credit and key != 0;
        return 0;
    }

    pub fn validReply(word: u64) bool {
        if (word == hangup) return true;
        const bits: u6 = @intCast(((word >> 56) & 7) * 8);
        return word >> 60 == 0 and (word & 0x00ffffffffffffff) >> bits == 0;
    }

    pub fn reply(self: *Pty, word: u64) i64 {
        if (self.closed) return -32;
        if (!self.ready or !validReply(word)) return -22;
        self.closed = word == hangup;
        self.credit = !self.closed and word & (1 << 59) == 0;
        return if (self.closed) -32 else @intCast((word >> 56) & 7);
    }
};

test "private PTY requires a fresh window, honours backpressure and retires credit" {
    var p = Pty{};
    const size = 53 | (24 << 16);
    try std.testing.expectEqual(-13, p.request(0xa001, 0, size));
    for ([_]u64{ 0, 1, 121 | (1 << 16), 80 | (51 << 16) }) |bad|
        try std.testing.expectEqual(-22, p.request(0xf201, 0, bad));
    try std.testing.expectEqual(-22, p.request(0xf201, 1, size));
    try std.testing.expectEqual(0, p.request(0xf201, 0, size));
    try std.testing.expectEqual(7, p.reply(0x0fffffffffffffff));
    try std.testing.expectEqual(0, p.request(0xf201, 256, size));
    try std.testing.expect(!p.accepted);
    try std.testing.expectEqual(0, p.reply(0));
    try std.testing.expectEqual(0, p.request(0xf201, 256, size));
    try std.testing.expect(p.accepted);
    try std.testing.expect(!Pty.validReply(0x0100000000000100));
    try std.testing.expect(!Pty.validReply(1 << 60));
    try std.testing.expect(Pty.validReply(0x0701020304050607));
    try std.testing.expectEqual(-32, p.reply(hangup));
    try std.testing.expectEqual(-32, p.request(0xf201, 0, size));
}

test "switching windows cannot spend the sibling's input credit" {
    var panes = [_]Pty{ .{}, .{} };
    const size = 42 | (17 << 16);
    for (&panes) |*pane| try std.testing.expectEqual(0, pane.request(0xf201, 0, size));
    // The second slave is full. A reply from the first slave only
    // replenishes credit for the first master.
    try std.testing.expectEqual(0, panes[1].reply(1 << 59));
    try std.testing.expectEqual(0, panes[0].reply(0));
    try std.testing.expectEqual(0, panes[1].request(0xf201, 'b' + 1, size));
    try std.testing.expect(!panes[1].accepted);
    try std.testing.expectEqual(0, panes[0].request(0xf201, 'a' + 1, size));
    try std.testing.expect(panes[0].accepted);
    // The terminal retains the byte until its own slot can receive it.
    try std.testing.expectEqual(0, panes[1].reply(0));
    try std.testing.expectEqual(0, panes[1].request(0xf201, 'b' + 1, size));
    try std.testing.expect(panes[1].accepted);
    try std.testing.expectEqual(-32, panes[1].reply(hangup));
    try std.testing.expectEqual(-32, panes[1].reply(0));
    try std.testing.expectEqual(-32, panes[1].request(0xf201, 'b' + 1, size));
}

// Count only the start of a visible PTY exchange. Never inspect its bytes.
pub const StartupTrace = struct {
    seen: bool = false,
    bytes: u8 = 0,

    pub fn record(self: *StartupTrace, count: i64) bool {
        if (count < 0 or count > 7 or self.bytes >= 64) return false;
        const before = self.bytes;
        self.bytes += @intCast(count);
        const first = !self.seen;
        self.seen = true;
        return first or (before == 0 and count > 0) or
            (before < 12 and self.bytes >= 12) or self.bytes >= 64;
    }
};

test "visible PTY startup diagnostics are bounded per master" {
    var traces = [_]StartupTrace{ .{}, .{} };
    for (&traces, 0..) |*trace, index| {
        try std.testing.expect(!trace.record(-32) and !trace.record(8));
        try std.testing.expect(trace.record(@intCast(index)));
        for (0..1000) |_| try std.testing.expect(!trace.record(0));
        var emitted: usize = 1;
        for (0..1000) |_| {
            if (trace.record(7)) emitted += 1;
        }
        try std.testing.expectEqual(4 - index, emitted);
        try std.testing.expect(trace.bytes >= 64 and trace.bytes <= 70);
    }
}

// A slot number alone cannot distinguish a graphical root from a later child.
pub fn modeProbe(roots: [2]u64, slot: usize, target: u64, posting: bool) bool {
    return !posting and target != 0 and (slot == 2 or slot == 3) and roots[slot - 2] == target;
}

test "only the two original graphical handles may probe without posting" {
    const roots = [2]u64{ 0xb0000103, 0xb0000104 };
    for (roots, 2..) |target, slot| {
        try std.testing.expect(modeProbe(roots, slot, target, false));
        try std.testing.expect(!modeProbe(roots, slot, target, true));
        try std.testing.expect(!modeProbe(roots, slot, target + 0x100, false));
        try std.testing.expect(!modeProbe(roots, 5 - slot, target, false));
    }
    try std.testing.expect(!modeProbe(.{ 0, 0 }, 2, 0, false));
    try std.testing.expect(!modeProbe(roots, 1, roots[0], false));
    try std.testing.expect(!modeProbe(roots, 4, roots[1], false));
}

// Slot order is manager, module, X, Go, terminals A and B, seat.
// A failed greeting precedes module admission and all PTY exchanges.
pub fn canRetire(status: u64, phase: Handoff, reclaimed: u64, generations: [7]u64) bool {
    const epoch = generations[0];
    if (epoch != 1 and epoch != 2) return false;
    const prior = epoch - 1;
    return switch (status) {
        0 => phase == .terminal and reclaimed == 7 * epoch and
            std.mem.eql(u64, &generations, &@as([7]u64, @splat(epoch))),
        1 => phase == .file and reclaimed == 7 * prior + 3 and
            std.mem.eql(u64, &generations, &.{ epoch, prior, epoch, prior, prior, prior, epoch }),
        else => false,
    };
}

test "visible retirement requires exact phase, generation set and reclaims" {
    const started = [7]u64{ 1, 0, 1, 0, 0, 0, 1 };
    try std.testing.expect(canRetire(1, .file, 3, started));
    try std.testing.expect(!canRetire(1, .file, 2, started));
    try std.testing.expect(!canRetire(1, .terminal, 3, started));
    try std.testing.expect(!canRetire(0, .file, 3, started));
    try std.testing.expect(!canRetire(2, .file, 3, started));
    try std.testing.expect(canRetire(0, .terminal, 7, @splat(1)));
    for (0..started.len) |i| {
        var wrong = started;
        wrong[i] += 1;
        try std.testing.expect(!canRetire(1, .file, 3, wrong));
        wrong = @splat(1);
        wrong[i] = 0;
        try std.testing.expect(!canRetire(0, .terminal, 7, wrong));
    }
}

test "second retirement counts both generations and refuses mixed or third sessions" {
    try std.testing.expect(canRetire(0, .terminal, 14, @splat(2)));
    try std.testing.expect(canRetire(1, .file, 10, .{ 2, 1, 2, 1, 1, 1, 2 }));
    try std.testing.expect(!canRetire(0, .terminal, 7, @splat(2)));
    try std.testing.expect(!canRetire(0, .terminal, 14, @splat(1)));
    try std.testing.expect(!canRetire(0, .terminal, 21, @splat(3)));
    for (0..7) |i| {
        var mixed: [7]u64 = @splat(2);
        mixed[i] = 1;
        try std.testing.expect(!canRetire(0, .terminal, 14, mixed));
    }
}

/// A set bit suppresses only the speculative read of that worker's empty
/// request FIFO. Closed, replaced or unrelated channels get no such hint.
pub fn emptyRequests(channels: anytype, workers: anytype, owner: usize) u64 {
    var mask: u64 = 0;
    for (channels) |*channel| {
        if (channel.owners[0] != owner or channel.stream.count != 0 or
            channel.stream.sealed or channel.stream.reader_closed) continue;
        const slot = channel.owners[1] orelse continue;
        if (slot >= workers.len or slot >= 64 or slot == owner) continue;
        if (channel.lookup(slot, workers[slot].channel_reply_cap) == 1)
            mask |= @as(u64, 1) << @intCast(slot);
    }
    return mask;
}

test "empty request hints require the live writer and supervisor reader" {
    const Channel = @import("native_channel.zig").Channel;
    var channels = [_]Channel{ .{}, .{ .identity = 1 } };
    var workers = [_]struct { channel_reply_cap: u64 = 0 }{.{}} ** 9;
    for (&channels, [_]usize{ 1, 7 }) |*c, slot| {
        try std.testing.expect(c.create(6) > 0);
        workers[slot].channel_reply_cap = c.cap(1);
        try std.testing.expect(c.transfer(6, c.cap(1), slot));
    }
    try std.testing.expectEqual(0x82, emptyRequests(&channels, &workers, 6));
    try std.testing.expectEqual(0, emptyRequests(&channels, &workers, 5));
    try std.testing.expectEqual(0, channels[0].stream.push(1));
    try std.testing.expectEqual(0x80, emptyRequests(&channels, &workers, 6));
    channels[1].generation += 1;
    try std.testing.expectEqual(0, emptyRequests(&channels, &workers, 6));
    workers[7].channel_reply_cap = channels[1].cap(1);
    channels[1].stream.sealed = true;
    try std.testing.expectEqual(0, emptyRequests(&channels, &workers, 6));
}

// One notification per admitted seat. The caller authenticates the owner or
// live device role before invoking these operations. Re-arm only on restart.
pub const Recovery = struct {
    pending: bool = false,
    withdrawn: bool = false,
    injected: bool = false,

    pub fn notify(self: *Recovery, epoch: u64, generation: u64, phase: Handoff) bool {
        if ((phase != .terminal and phase != .file) or epoch != generation or self.withdrawn or self.pending) return false;
        self.pending = true;
        return true;
    }

    pub fn control(self: *Recovery, phase: Handoff, request: u64) i64 {
        if (request > 3) return -22;
        if (request == 0) return @intFromBool(self.pending and phase == .terminal);
        if (self.withdrawn) return -16;
        self.withdrawn = true;
        return 0;
    }

    pub fn allowProbe(self: Recovery, epoch: u64, phase: Handoff) bool {
        return epoch == 2 and phase == .terminal and !self.pending and !self.withdrawn and !self.injected;
    }
};

test "visible recovery latches only current seat and cannot rearm on poll" {
    var state: Recovery = .{};
    try std.testing.expect(!state.notify(2, 1, .terminal));
    try std.testing.expect(!state.notify(1, 1, .retired));
    try std.testing.expectEqual(0, state.control(.terminal, 0));
    try std.testing.expect(state.notify(1, 1, .terminal));
    try std.testing.expect(!state.notify(1, 1, .terminal));
    try std.testing.expectEqual(1, state.control(.terminal, 0));
    try std.testing.expectEqual(-22, state.control(.terminal, 4));
    try std.testing.expectEqual(0, state.control(.terminal, 1));
    try std.testing.expect(!state.allowProbe(2, .terminal));
    state = .{};
    try std.testing.expect(!state.allowProbe(1, .terminal));
    try std.testing.expect(state.allowProbe(2, .terminal));
    state.injected = true;
    try std.testing.expect(!state.allowProbe(2, .terminal));
    try std.testing.expectEqual(0, state.control(.terminal, 1));
    try std.testing.expect(!state.notify(2, 2, .terminal));
    try std.testing.expectEqual(-16, state.control(.terminal, 2));
    state = .{};
    try std.testing.expect(state.notify(2, 2, .file));
    try std.testing.expectEqual(0, state.control(.file, 0));
    try std.testing.expectEqual(1, state.control(.terminal, 0));
}

// A failed interactive launch may have admitted only a prefix. Never use
// this path to authorize restart. Every started generation must be reaped.
pub fn failedSession(epoch: u64, phase: Handoff, reclaimed: u64, generations: [7]u64) bool {
    if ((epoch != 1 and epoch != 2) or (phase != .file and phase != .terminal)) return false;
    var count: u64 = 0;
    for (generations) |generation| {
        if (generation != epoch and generation != epoch - 1) return false;
        if (phase == .terminal and generation != epoch) return false;
        count += generation;
    }
    return count == reclaimed;
}

test "partial launch may retire only after exact cumulative cleanup" {
    const partial = [7]u64{ 2, 1, 2, 1, 2, 1, 2 };
    try std.testing.expect(failedSession(2, .file, 11, partial));
    try std.testing.expect(!failedSession(2, .terminal, 11, partial));
    try std.testing.expect(!failedSession(2, .file, 10, partial));
    try std.testing.expect(!failedSession(2, .file, 10, .{ 2, 0, 2, 1, 2, 1, 2 }));
    try std.testing.expect(!canRetire(0, .file, 11, partial));
}
