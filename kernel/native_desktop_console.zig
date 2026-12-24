// SPDX-License-Identifier: BSD-2-Clause
//! A single synchronous foreground call. The filesystem supervisor owns
//! the waiting shell. The desktop supervisor retains its epoch across calls.
const std = @import("std");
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
