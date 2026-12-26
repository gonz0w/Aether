// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const Wait = @import("arch/x86_64/native_execution.zig").Wait;
pub const read_operation = 0x28013;
pub const sleep_operation = 0x28014;
pub const sleep_key: usize = std.math.maxInt(usize) & ~@as(usize, 3);
pub const max_sleep_ns = 100_000_000;

pub fn token(generation: u64, slot: usize) u64 {
    // The development supervisor permits three lifetimes and two workers.
    std.debug.assert(generation > 0 and generation <= 3 and slot < 2);
    return 0x37000000 | (generation << 8) | (slot + 1);
}

pub fn authorize(enabled: bool, worker: bool, admitted: bool, terminal: bool, held: u64, supplied: u64) i64 {
    if (!enabled) return -38;
    if (!worker or !admitted or terminal or held == 0 or supplied != held) return -13;
    return 0;
}

/// A reserved kernel wait key avoids inventing an application futex object.
/// This profile cannot create threads or issue wake/requeue operations.
pub fn sleep(wait: *Wait, now: u64, deadline: u64) i64 {
    if (deadline > std.math.maxInt(i64) or (deadline > now and deadline - now > max_sleep_ns)) return -22;
    if (wait.address != 0) return -16;
    if (deadline <= now) return 0;
    return wait.parkAbsolute(sleep_key, 0, 0, now, deadline);
}

pub fn completedStatus(key: usize, status: i64) i64 {
    return if (key == sleep_key and status == -110) 0 else status;
}

test "grant rejects absent foreign terminal stale and revoked callers" {
    const first = token(1, 0);
    try std.testing.expectEqual(-38, authorize(false, true, true, false, first, first));
    try std.testing.expectEqual(-13, authorize(true, false, true, false, first, first));
    try std.testing.expectEqual(-13, authorize(true, true, false, false, first, first));
    try std.testing.expectEqual(-13, authorize(true, true, true, true, first, first));
    try std.testing.expectEqual(-13, authorize(true, true, true, false, 0, 0));
    try std.testing.expectEqual(-13, authorize(true, true, true, false, first, token(1, 1)));
    try std.testing.expectEqual(-13, authorize(true, true, true, false, token(2, 0), first));
    try std.testing.expectEqual(0, authorize(true, true, true, false, first, first));
}

test "bounded wait checks boundary busy no early wake and completion status" {
    var wait: Wait = .{};
    try std.testing.expectEqual(-22, sleep(&wait, 1, 100_000_002));
    try std.testing.expectEqualDeep(Wait{}, wait);
    try std.testing.expectEqual(0, sleep(&wait, 100, 99));
    try std.testing.expectEqualDeep(Wait{}, wait);
    try std.testing.expectEqual(0, sleep(&wait, 100, 100_000_100));
    try std.testing.expectEqual(-16, sleep(&wait, 100, 101));
    try std.testing.expect(wait.completeAt(0, 99999, 100_000_099) == null);
    const key = wait.address;
    const done = wait.completeAt(0, 0, 100_000_100).?;
    try std.testing.expectEqual(0, completedStatus(key, done.status));
    try std.testing.expectEqual(100_000_000, done.elapsed);
    try std.testing.expectEqualDeep(Wait{}, wait);
    try std.testing.expectEqual(-5, completedStatus(key, -5));
    try std.testing.expectEqual(-110, completedStatus(4096, -110));
}
