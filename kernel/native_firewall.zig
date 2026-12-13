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
    return clientPairAt(slot, 1);
}

pub fn clientPairAt(slot: usize, generation: u64) ?Pair {
    const first: usize = switch (slot) {
        2 => 2,
        3 => 4,
        4 => 6,
        else => return null,
    };
    return .{ .reader = endpointAt(first + 1, 0, generation), .writer = endpointAt(first, 1, generation) };
}

fn endpoint(index: usize, end: usize) u64 {
    return endpointAt(index, end, 1);
}

fn endpointAt(index: usize, end: usize, generation: u64) u64 {
    return 0xd1000000 | (@as(u64, @intCast(index)) << 16) | (generation << 8) | (end + 1);
}

fn liveAt(states: anytype, slot: usize, generation: u64) bool {
    const s = &states[slot];
    return s.admitted and !s.terminal and s.generation == generation;
}

fn driverOwned(channels: []Channel, states: anytype) bool {
    return driverOwnedAt(channels, states, 1);
}

fn driverOwnedAt(channels: []Channel, states: anytype, generation: u64) bool {
    return liveAt(states, 0, generation) and channels[0].lookup(0, endpointAt(0, 0, generation)) == 0 and
        channels[1].lookup(0, endpointAt(1, 1, generation)) == 1;
}

fn serviceOwned(channels: []Channel, states: anytype) bool {
    return serviceOwnedAt(channels, states, 1);
}

fn serviceOwnedAt(channels: []Channel, states: anytype, generation: u64) bool {
    return liveAt(states, 1, generation) and channels[1].lookup(1, endpointAt(1, 0, generation)) == 0 and
        channels[0].lookup(1, endpointAt(0, 1, generation)) == 1;
}

pub const Request = struct { op: u64, image: u64, slot: usize, reader: u64, writer: u64 };

pub fn launchAllowed(channels: []Channel, states: anytype, request: Request) bool {
    return launchAt(channels, states, request, 1);
}

// The supervisor cannot begin another round while any domain or transport
// obligation remains. Reclaimed backing and endpoint ownership are independent.
fn retired(states: anytype, generation: u64) bool {
    // State includes page tables and worker backing. Never copy it onto the trap stack.
    for (states[0..workers]) |*s| if (s.admitted or s.generation != generation) return false;
    return true;
}

pub fn createAllowed(channels: []Channel, states: anytype, reclaimed: usize, device_clean: bool) bool {
    if (channels.len != channel_count) return false;
    const previous: u64 = if (reclaimed == 0) 0 else if (reclaimed == workers and device_clean) 1 else return false;
    if (!retired(states, previous)) return false;
    for (channels) |c| {
        if (c.generation < previous or c.generation > previous + 1 or c.stream.count != 0) return false;
        for (c.owners) |owner| if (owner != null and owner != supervisor) return false;
        if (c.owners[0] != c.owners[1]) return false;
        if (c.owners[0] != null and (c.generation != previous + 1 or c.stream.sealed or c.stream.reader_closed)) return false;
        for (c.stream.bytes) |byte| if (byte != 0) return false;
    }
    return true;
}

pub fn restartLaunchAllowed(channels: []Channel, states: anytype, request: Request, reclaimed: usize, device_clean: bool) bool {
    if (channels.len != channel_count) return false;
    const generation = channels[0].generation;
    if (generation == 0 or generation > 2) return false;
    if (request.slot == 0 and generation == 2 and
        (reclaimed != workers or !device_clean or !retired(states, 1))) return false;
    for (channels) |c| if (c.generation != generation) return false;
    return launchAt(channels, states, request, generation);
}

/// Called after the supervisor, factory and endpoint ownership checks.
/// No generation or endpoint mutation precedes this complete preflight.
fn launchAt(channels: []Channel, states: anytype, request: Request, generation: u64) bool {
    if (channels.len != channel_count or request.slot >= workers or
        request.op != 0x23002 or states[request.slot].generation != generation - 1) return false;
    const slot = request.slot;
    if (slot == 0) {
        return request.image == 0xc001 and request.reader == endpointAt(0, 0, generation) and
            request.writer == endpointAt(1, 1, generation) and
            connectionPair(channels[0..2], supervisor, request.reader, request.writer) != null;
    }
    if (!driverOwnedAt(channels, states, generation)) return false;
    if (slot == 1) {
        if (request.image != 0xc002 or request.reader != endpointAt(1, 0, generation) or
            request.writer != endpointAt(0, 1, generation)) return false;
        for (2..workers) |client| {
            const pair = clientPairAt(client, generation).?;
            if (connectionPair(channels, supervisor, pair.writer ^ 3, pair.reader ^ 3) == null) return false;
        }
        return channels[1].lookup(supervisor, request.reader) == 0 and
            channels[0].lookup(supervisor, request.writer) == 1;
    }
    const pair = clientPairAt(slot, generation).?;
    if (request.image != 0xc003 or request.reader != pair.reader or request.writer != pair.writer or
        !serviceOwnedAt(channels, states, generation)) return false;
    if (slot == 4 and states[3].generation != generation) return false;
    if (slot == 2 and (states[3].generation != generation or states[4].generation != generation)) return false;
    const first: usize = if (slot == 2) 2 else if (slot == 3) 4 else 6;
    const input = &channels[first];
    const output = &channels[first + 1];
    return input.lookup(1, pair.writer ^ 3) == 0 and output.lookup(1, pair.reader ^ 3) == 1 and
        input.lookup(supervisor, pair.writer) == 1 and output.lookup(supervisor, pair.reader) == 0 and
        input.stream.count == 0 and output.stream.count == 0 and
        !input.stream.sealed and !input.stream.reader_closed and
        !output.stream.sealed and !output.stream.reader_closed;
}

/// Administrative channel loss preserves policy. Only the authenticated
/// service driver pair carries enforcement lifetime, in its current round.
pub fn serviceDriverEndpoint(cap: u64) bool {
    return serviceDriverEndpointAt(cap, 1);
}
pub fn serviceDriverEndpointAt(cap: u64, generation: u64) bool {
    return cap == endpointAt(1, 0, generation) or cap == endpointAt(0, 1, generation);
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

fn restartRequest(slot: usize, generation: u64) Request {
    const pair = clientPairAt(slot, generation) orelse if (slot == 0)
        Pair{ .reader = endpointAt(0, 0, generation), .writer = endpointAt(1, 1, generation) }
    else
        Pair{ .reader = endpointAt(1, 0, generation), .writer = endpointAt(0, 1, generation) };
    return .{ .slot = slot, .op = 0x23002, .image = if (slot == 0) 0xc001 else if (slot == 1) 0xc002 else 0xc003, .reader = pair.reader, .writer = pair.writer };
}

fn restartLaunch(f: *Fixture, slot: usize, generation: u64) !void {
    const r = restartRequest(slot, generation);
    try std.testing.expect(restartLaunchAllowed(&f.channels, &f.states, r, if (generation == 2) workers else 0, true));
    for (&f.channels) |*c| {
        if (c.lookup(supervisor, r.reader) != null) try std.testing.expect(c.transfer(supervisor, r.reader, slot));
        if (c.lookup(supervisor, r.writer) != null) try std.testing.expect(c.transfer(supervisor, r.writer, slot));
    }
    if (slot == 1) for (2..workers) |client| {
        const pair = clientPairAt(client, generation).?;
        for (&f.channels) |*c| {
            if (c.lookup(supervisor, pair.reader ^ 3) != null) try std.testing.expect(c.transfer(supervisor, pair.reader ^ 3, 1));
            if (c.lookup(supervisor, pair.writer ^ 3) != null) try std.testing.expect(c.transfer(supervisor, pair.writer ^ 3, 1));
        }
    };
    f.states[slot] = .{ .admitted = true, .generation = generation };
}

test "firewall restart requires complete retirement and fresh scoped authority" {
    var f = Fixture.init();
    for ([_]usize{ 0, 1, 3, 4, 2 }) |slot| try restartLaunch(&f, slot, 1);
    try std.testing.expect(!createAllowed(&f.channels, &f.states, 0, true));
    // Enforcement loss refuses further admission before resource collection.
    f.states[1].terminal = true;
    try std.testing.expect(!restartLaunchAllowed(&f.channels, &f.states, restartRequest(2, 2), workers, true));
    for (0..workers) |slot| {
        for (&f.channels) |*c| c.closeOwner(slot);
        f.states[slot].admitted = false;
    }
    try std.testing.expect(createAllowed(&f.channels, &f.states, workers, true));
    const retired_fixture = f;
    for (0..workers) |i| {
        f.states[i].admitted = true;
        try std.testing.expect(!createAllowed(&f.channels, &f.states, workers, true));
        f = retired_fixture;
        f.states[i].generation = 0;
        try std.testing.expect(!createAllowed(&f.channels, &f.states, workers, true));
        f = retired_fixture;
        try std.testing.expect(!createAllowed(&f.channels, &f.states, i, true));
    }
    try std.testing.expect(!createAllowed(&f.channels, &f.states, workers, false));
    for (0..channel_count) |i| {
        f.channels[i].stream.bytes[0] = 1;
        try std.testing.expect(!createAllowed(&f.channels, &f.states, workers, true));
        f = retired_fixture;
        f.channels[i].owners[0] = 1;
        try std.testing.expect(!createAllowed(&f.channels, &f.states, workers, true));
        f = retired_fixture;
    }
    for (&f.channels, 0..) |*c, i| {
        try std.testing.expect(createAllowed(&f.channels, &f.states, workers, true));
        try std.testing.expectEqual(@as(i64, @intCast(endpointAt(i, 0, 2))), c.create(supervisor));
    }
    try std.testing.expect(!restartLaunchAllowed(&f.channels, &f.states, restartRequest(0, 2), workers, false));
    try std.testing.expect(!restartLaunchAllowed(&f.channels, &f.states, restartRequest(0, 2), workers - 1, true));
    for ([_]usize{ 0, 1, 3, 4, 2 }) |slot| {
        try std.testing.expect(!restartLaunchAllowed(&f.channels, &f.states, restartRequest(slot, 1), workers, true));
        try restartLaunch(&f, slot, 2);
        const pair = clientPairAt(slot, 2);
        if (pair) |p| for (&f.channels) |*c| {
            try std.testing.expect(c.lookup(slot, p.reader ^ 0x300) == null);
            try std.testing.expect(c.lookup(slot, p.writer ^ 0x300) == null);
        };
    }
    for (0..workers) |slot| {
        for (&f.channels) |*c| c.closeOwner(slot);
        f.states[slot].admitted = false;
    }
    try std.testing.expect(!createAllowed(&f.channels, &f.states, 2 * workers, true));
    try std.testing.expect(!restartLaunchAllowed(&f.channels, &f.states, restartRequest(0, 3), 2 * workers, true));
}
