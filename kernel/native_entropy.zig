// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
pub const Failure = error{ Denied, Closed, Invalid, Exhausted };
pub const max_draw = 256;
const burst = 4096;

pub const Grant = struct {
    selector: u64 = 0,
    remaining: usize = burst,
    // Null grants retain the fixed lifetime quota. Only the loader selects
    // renewal, and all threads in the service share this one balance.
    refill_tick: ?usize = null,
    closed: bool = false,
    pub fn check(self: *const Grant, selector: u64) Failure!void {
        if (self.selector == 0 or selector != self.selector) return error.Denied;
        if (self.closed) return error.Closed;
    }
    // Stage the debit locally. Publish it only after a complete copied draw.
    pub fn afterDraw(self: Grant, selector: u64, count: usize, tick: usize) Failure!Grant {
        try self.check(selector);
        if (count == 0 or count > max_draw) return error.Invalid;
        var next = self;
        if (self.refill_tick) |last| {
            if (tick < last) return error.Invalid;
            // One maximum draw per delivered tick. Bound before multiplying
            // so even a long idle interval cannot overflow or bank credit.
            const elapsed: usize = @min(tick - last, burst / max_draw);
            next.remaining = @min(burst, self.remaining + elapsed * max_draw);
            next.refill_tick = tick;
        }
        if (count > next.remaining) return error.Exhausted;
        next.remaining -= count;
        return next;
    }
    pub fn close(self: *Grant, selector: u64) Failure!void {
        try self.check(selector);
        self.closed = true;
    }
};
test "bound selector and permanent close; rejected operations preserve quota" {
    var grant = Grant{ .selector = 0x60000101 };
    try std.testing.expectError(error.Denied, grant.afterDraw(0x60000001, 1, 0));
    try std.testing.expectError(error.Denied, grant.afterDraw(0x60000102, 1, 0));
    try std.testing.expectError(error.Invalid, grant.afterDraw(grant.selector, 257, 0));
    try std.testing.expectEqual(@as(usize, 4096), grant.remaining);
    try grant.close(grant.selector);
    try std.testing.expectError(error.Closed, grant.afterDraw(grant.selector, 1, 0));
    try std.testing.expectError(error.Closed, grant.close(grant.selector));
}
test "only completed draws consume quota; default is unbound" {
    var grant = Grant{ .selector = 1 };
    for (0..16) |_| {
        grant = try grant.afterDraw(1, 256, 0);
    }
    try std.testing.expectError(error.Exhausted, grant.afterDraw(1, 1, std.math.maxInt(usize)));
    try std.testing.expectEqual(@as(usize, 0), grant.remaining);
    try std.testing.expectError(error.Denied, (Grant{}).check(1));
}

test "filesystem draws share one bounded burst and sustain service beyond 4 KiB" {
    var grant = Grant{ .selector = 1, .refill_tick = 7 };
    for (0..16) |_| grant = try grant.afterDraw(1, 256, 7);
    try std.testing.expectError(error.Exhausted, grant.afterDraw(1, 4, 7));
    // Two callers split one tick's credit. More draws in the same tick fail.
    for (8..1008) |tick| {
        grant = try grant.afterDraw(1, 4, tick);
        grant = try grant.afterDraw(1, 252, tick);
        try std.testing.expectError(error.Exhausted, grant.afterDraw(1, 1, tick));
    }
    try std.testing.expectEqual(@as(usize, 0), grant.remaining);
}

test "idle refill saturates, failed draws and backward ticks cannot mint credit" {
    const last = std.math.maxInt(usize);
    var grant = Grant{ .selector = 1, .refill_tick = 10, .remaining = 0 };
    try std.testing.expectError(error.Invalid, grant.afterDraw(1, 1, 9));
    try std.testing.expectError(error.Invalid, grant.afterDraw(1, 257, last));
    try std.testing.expectError(error.Invalid, grant.afterDraw(1, 0, last));
    try std.testing.expectError(error.Denied, grant.afterDraw(2, 1, last));
    // Even a valid preflight does not commit if the transfer never completes.
    _ = try grant.afterDraw(1, 1, last);
    try std.testing.expectEqual(@as(usize, 0), grant.remaining);
    try std.testing.expectEqual(@as(?usize, 10), grant.refill_tick);
    for (0..16) |_| grant = try grant.afterDraw(1, 256, last);
    try std.testing.expectError(error.Exhausted, grant.afterDraw(1, 1, last));
    try std.testing.expectError(error.Invalid, grant.afterDraw(1, 1, 0));
}

test "elapsed time never reopens a closed or replaced service grant" {
    var grant = Grant{ .selector = 0x60000101, .refill_tick = 0 };
    try grant.close(0x60000101);
    try std.testing.expectError(error.Closed, grant.afterDraw(0x60000101, 4, 100));
    grant = .{ .selector = 0x60000201, .refill_tick = 100 };
    try std.testing.expectError(error.Denied, grant.afterDraw(0x60000101, 4, 101));
    grant.selector = 0;
    try std.testing.expectError(error.Denied, grant.afterDraw(0, 4, 102));
}
