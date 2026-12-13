// SPDX-License-Identifier: BSD-2-Clause
//! Fixed role admission for the default-off isolated firewall profile.
const std = @import("std");
const Channel = @import("native_channel.zig").Channel;
const connectionPair = @import("native_channel.zig").connectionPair;

pub const workers = 5;
pub const supervisor = 5;
pub const channel_count = 8;
pub const Pair = struct { reader: u64, writer: u64 };

pub fn clientPair(slot: usize) ?Pair {
    const first: usize = switch (slot) {
        2 => 2,
        3 => 4,
        4 => 6,
        else => return null,
    };
    return .{ .reader = endpoint(first + 1, 0), .writer = endpoint(first, 1) };
}

fn endpoint(index: usize, end: usize) u64 {
    return 0xd1000100 | (@as(u64, @intCast(index)) << 16) | (end + 1);
}

fn live(states: anytype, slot: usize) bool {
    const s = &states[slot];
    return s.admitted and !s.terminal and s.generation == 1;
}

fn driverOwned(channels: []Channel, states: anytype) bool {
    return live(states, 0) and channels[0].lookup(0, endpoint(0, 0)) == 0 and
        channels[1].lookup(0, endpoint(1, 1)) == 1;
}

fn serviceOwned(channels: []Channel, states: anytype) bool {
    return live(states, 1) and channels[1].lookup(1, endpoint(1, 0)) == 0 and
        channels[0].lookup(1, endpoint(0, 1)) == 1;
}

pub const Request = struct { op: u64, image: u64, slot: usize, reader: u64, writer: u64 };

/// Called after the ordinary supervisor, factory and endpoint ownership checks.
/// No generation or endpoint mutation precedes this complete preflight.
pub fn launchAllowed(channels: []Channel, states: anytype, request: Request) bool {
    if (channels.len != channel_count or request.slot >= workers or
        request.op != 0x23002 or states[request.slot].generation != 0) return false;
    const slot = request.slot;
    if (slot == 0) {
        return request.image == 0xc001 and request.reader == endpoint(0, 0) and
            request.writer == endpoint(1, 1) and
            connectionPair(channels[0..2], supervisor, request.reader, request.writer) != null;
    }
    if (!driverOwned(channels, states)) return false;
    if (slot == 1) {
        if (request.image != 0xc002 or request.reader != endpoint(1, 0) or
            request.writer != endpoint(0, 1)) return false;
        for (2..workers) |client| {
            const pair = clientPair(client).?;
            if (connectionPair(channels, supervisor, pair.writer ^ 3, pair.reader ^ 3) == null)
                return false;
        }
        return channels[1].lookup(supervisor, request.reader) == 0 and
            channels[0].lookup(supervisor, request.writer) == 1;
    }
    const pair = clientPair(slot).?;
    if (request.image != 0xc003 or request.reader != pair.reader or request.writer != pair.writer or
        !serviceOwned(channels, states)) return false;
    // The administrator and observer may finish before application admission.
    if (slot == 4 and states[3].generation != 1) return false;
    if (slot == 2 and (states[3].generation != 1 or states[4].generation != 1)) return false;
    const first: usize = if (slot == 2) 2 else if (slot == 3) 4 else 6;
    const input = &channels[first];
    const output = &channels[first + 1];
    return input.lookup(1, pair.writer ^ 3) == 0 and output.lookup(1, pair.reader ^ 3) == 1 and
        input.lookup(supervisor, pair.writer) == 1 and output.lookup(supervisor, pair.reader) == 0 and
        input.stream.count == 0 and output.stream.count == 0 and
        !input.stream.sealed and !input.stream.reader_closed and
        !output.stream.sealed and !output.stream.reader_closed;
}

/// Only the service's driver pair carries enforcement lifetime. Closing an
/// administrative or observation endpoint leaves the installed policy intact.
pub fn serviceDriverEndpoint(cap: u64) bool {
    return cap == endpoint(1, 0) or cap == endpoint(0, 1);
}

const TestState = struct { admitted: bool = false, terminal: bool = false, generation: u64 = 0 };
const Fixture = struct {
    channels: [channel_count]Channel = undefined,
    states: [workers]TestState = @splat(.{}),
    fn init() Fixture {
        var f: Fixture = .{};
        for (&f.channels, 0..) |*c, i| {
            c.* = .{ .identity = i };
            std.debug.assert(c.create(supervisor) == endpoint(i, 0));
        }
        return f;
    }
    fn request(slot: usize) Request {
        const pair = clientPair(slot) orelse if (slot == 0)
            Pair{ .reader = endpoint(0, 0), .writer = endpoint(1, 1) }
        else
            Pair{ .reader = endpoint(1, 0), .writer = endpoint(0, 1) };
        return .{ .slot = slot, .op = 0x23002, .image = if (slot == 0) 0xc001 else if (slot == 1) 0xc002 else 0xc003, .reader = pair.reader, .writer = pair.writer };
    }
    fn launch(f: *Fixture, slot: usize) !void {
        const r = request(slot);
        try std.testing.expect(launchAllowed(&f.channels, &f.states, r));
        for (&f.channels) |*c| {
            if (c.lookup(supervisor, r.reader) != null) try std.testing.expect(c.transfer(supervisor, r.reader, slot));
            if (c.lookup(supervisor, r.writer) != null) try std.testing.expect(c.transfer(supervisor, r.writer, slot));
        }
        if (slot == 1) for (2..workers) |client| {
            const pair = clientPair(client).?;
            for (&f.channels) |*c| {
                if (c.lookup(supervisor, pair.reader ^ 3) != null) try std.testing.expect(c.transfer(supervisor, pair.reader ^ 3, 1));
                if (c.lookup(supervisor, pair.writer ^ 3) != null) try std.testing.expect(c.transfer(supervisor, pair.writer ^ 3, 1));
            }
        };
        f.states[slot] = .{ .admitted = true, .generation = 1 };
    }
};

test "firewall role admission binds three distinct pairs and forbids reuse" {
    var f = Fixture.init();
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(1)));
    try f.launch(0);
    try f.launch(1);
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(2)));
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(4)));
    for ([_]usize{ 3, 4, 2 }) |slot| {
        const correct = Fixture.request(slot);
        for ([_]u64{ 0x23000, 0x23001 }) |op| {
            var wrong = correct;
            wrong.op = op;
            try std.testing.expect(!launchAllowed(&f.channels, &f.states, wrong));
        }
        for ([_]u64{ 0xc001, 0xc002 }) |image| {
            var wrong = correct;
            wrong.image = image;
            try std.testing.expect(!launchAllowed(&f.channels, &f.states, wrong));
        }
        for (2..workers) |other| {
            if (other == slot) continue;
            var wrong = correct;
            wrong.reader = clientPair(other).?.reader;
            wrong.writer = clientPair(other).?.writer;
            try std.testing.expect(!launchAllowed(&f.channels, &f.states, wrong));
        }
        try f.launch(slot);
        const pair = clientPair(slot).?;
        // Guessed endpoints never become authority. Each isolated role owns
        // exactly its response reader and request writer, even with equal
        // channel generations and the same executable bytes.
        for (&f.channels) |*c| for (0..2) |end| {
            const cap = c.cap(end);
            const expected: ?usize = if (cap == pair.reader) 0 else if (cap == pair.writer) 1 else null;
            try std.testing.expectEqual(expected, c.lookup(slot, cap));
            try std.testing.expectEqual(@as(?usize, null), c.lookup(slot, cap ^ 0x100));
        };
        for (&f.channels) |*c| c.closeOwner(slot);
        f.states[slot].admitted = false;
        try std.testing.expect(!launchAllowed(&f.channels, &f.states, correct));
        try std.testing.expect(!serviceDriverEndpoint(pair.reader ^ 3));
        try std.testing.expect(!serviceDriverEndpoint(pair.writer ^ 3));
    }
    try std.testing.expect(serviceOwned(&f.channels, &f.states));
    try std.testing.expect(serviceDriverEndpoint(0xd1010101));
    try std.testing.expect(serviceDriverEndpoint(0xd1000102));
}

test "firewall refusal preserves state on incomplete grants and hostile queues" {
    var f = Fixture.init();
    try f.launch(0);
    const original = f;
    _ = f.channels[6].close(supervisor, endpoint(6, 0));
    const closed = f;
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(1)));
    try std.testing.expectEqualDeep(closed, f);
    f = original;
    try f.launch(1);
    const base = f;
    f.channels[4].stream.count = 1;
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(3)));
    f = base;
    f.states[1].terminal = true;
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(3)));
    f = base;
    f.channels[5].generation += 1;
    try std.testing.expect(!launchAllowed(&f.channels, &f.states, Fixture.request(3)));
}
