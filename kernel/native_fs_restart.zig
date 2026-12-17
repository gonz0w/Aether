// SPDX-License-Identifier: BSD-2-Clause
//! Private development region redelegation. The Owner proves export in userland.
const std = @import("std");
const region = [3]u64{ 8, 2097152, 7 };

pub const Cleanup = struct {
    generation: u64,
    ready: bool,
    normal_exit: bool,
    reclaimed: bool,
    block_closed: bool,
    channels_closed: bool,
    clients_gone: bool,
};
pub const Request = struct {
    previous_slot: usize,
    previous_generation: u64,
    slot: usize,
    generation: u64,
    live: bool,
    clients_gone: bool,
    block_closed: bool,
    current: [3]u64,
    requested: [3]u64,
};
pub const Retirement = struct {
    generation: u64 = 0,
    pub fn record(self: *Retirement, c: Cleanup) void {
        self.generation = if (c.generation >= 1 and c.generation <= 2 and c.ready and c.normal_exit and
            c.reclaimed and c.block_closed and c.channels_closed and c.clients_gone) c.generation else 0;
    }
    pub fn permits(self: Retirement, r: Request) bool {
        return self.generation >= 1 and self.generation <= 2 and r.previous_slot == 0 and
            r.previous_generation == self.generation and r.slot == 0 and
            r.generation == self.generation + 1 and r.live and r.clients_gone and r.block_closed and
            std.mem.eql(u64, &r.current, &region) and std.mem.eql(u64, &r.requested, &region);
    }
};
const clean = Cleanup{ .generation = 1, .ready = true, .normal_exit = true, .reclaimed = true, .block_closed = true, .channels_closed = true, .clients_gone = true };
const request = Request{ .previous_slot = 0, .previous_generation = 1, .slot = 0, .generation = 2, .live = true, .clients_gone = true, .block_closed = true, .current = region, .requested = region };
test "two successive clean retirements authorize only their immediate successor" {
    var r: Retirement = .{};
    try std.testing.expect(!r.permits(request));
    for (1..3) |generation| {
        var c = clean;
        c.generation = generation;
        r.record(c);
        var q = request;
        q.previous_generation = generation;
        q.generation = generation + 1;
        try std.testing.expect(r.permits(q));
        q.generation += 1;
        try std.testing.expect(!r.permits(q));
        r = .{}; // The kernel consumes retirement after successful delegation.
        try std.testing.expect(!r.permits(request));
    }
    for ([_]u64{ 0, 3, std.math.maxInt(u64) }) |generation| {
        var c = clean;
        c.generation = generation;
        r.record(c);
        try std.testing.expect(!r.permits(request));
    }
}
test "uncertain cleanup revokes eligibility even after a prior clean record" {
    inline for (.{ "ready", "normal_exit", "reclaimed", "block_closed", "channels_closed", "clients_gone" }) |field| {
        var r: Retirement = .{};
        r.record(clean);
        var c = clean;
        @field(c, field) = false;
        r.record(c);
        try std.testing.expect(!r.permits(request));
    }
}
test "redelegation rejects stale holders clients and any changed range or rights" {
    var r: Retirement = .{};
    r.record(clean);
    inline for (.{ "live", "clients_gone", "block_closed" }) |field| {
        var q = request;
        @field(q, field) = false;
        try std.testing.expect(!r.permits(q));
    }
    inline for (.{ "previous_slot", "previous_generation", "slot", "generation" }) |field| {
        var q = request;
        @field(q, field) += 1;
        try std.testing.expect(!r.permits(q));
    }
    inline for (.{ "current", "requested" }) |field| {
        for (0..3) |i| {
            for ([_]u64{ 0, 1, std.math.maxInt(u64) }) |value| {
                var q = request;
                @field(q, field)[i] = value;
                try std.testing.expect(!r.permits(q));
            }
        }
    }
}
