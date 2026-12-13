// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");

pub const header_bytes = 10;
pub const min_frame = 60;
pub const max_frame = 1514;
pub const Failure = error{ Busy, Index, Head, Length, Inactive };
pub const Direction = enum { receive, transmit };

// One published descriptor chain at a time. Used indices wrap modulo 2^16.
// A completion with no outstanding chain is stale, even if its head is valid.
pub const Queue = struct {
    sequence: u16 = 0,
    pending: bool = false,

    pub fn begin(q: *Queue, index: u16) Failure!void {
        if (q.pending) return error.Busy;
        if (index != q.sequence) return error.Index;
        q.pending = true;
    }

    pub fn observe(q: *Queue, direction: Direction, index: u16, head: u32, written: u32) Failure!?usize {
        if (index == q.sequence) return if (q.pending) null else error.Inactive;
        if (!q.pending or index != q.sequence +% 1) return error.Index;
        if (head != 0) return error.Head;
        const amount: usize = switch (direction) {
            .receive => if (written < header_bytes + min_frame or written > header_bytes + max_frame)
                return error.Length
            else
                written - header_bytes,
            .transmit => if (written != 0) return error.Length else 0,
        };
        q.sequence +%= 1;
        q.pending = false;
        return amount;
    }
};

pub fn headerValid(header: *const [header_bytes]u8) bool {
    return std.mem.allEqual(u8, header, 0);
}

pub const Lifetime = struct {
    phase: enum { cold, live, stopping, retained, cleaned } = .cold,

    pub fn begin(l: *Lifetime) bool {
        if (l.phase != .cold) return false;
        l.phase = .live;
        return true;
    }

    // Only a separately authorized transport can call this after verifying
    // hardware quiescence and zeroed backing. Retained state is irreversible.
    pub fn rearm(l: *Lifetime) bool {
        if (l.phase != .cleaned) return false;
        l.phase = .cold;
        return true;
    }

    pub fn retain(l: *Lifetime) void {
        l.phase = .retained;
    }

    pub fn stop(l: *Lifetime) bool {
        if (l.phase != .live) return false;
        l.phase = .stopping;
        return true;
    }

    // No hardware backing may be changed before all three observations agree.
    // A failed check is permanent and cannot be repaired into a cleanup result.
    pub fn confirm(l: *Lifetime, reset: bool, no_master: bool, no_queues: bool) bool {
        if (l.phase != .stopping) return false;
        l.phase = if (reset and no_master and no_queues) .cleaned else .retained;
        return l.phase == .cleaned;
    }
};

test "one chain, capacity and sequence wrap" {
    var q = Queue{ .sequence = 65535 };
    try q.begin(65535);
    try std.testing.expectError(error.Busy, q.begin(65535));
    // Completion may already be delivered, but ownership remains outstanding
    // until poll consumes it. Duplicate admission must still report busy.
    try std.testing.expectError(error.Busy, q.begin(0));
    try std.testing.expectEqual(@as(?usize, null), try q.observe(.receive, 65535, 0, 0));
    try std.testing.expectEqual(@as(?usize, 60), try q.observe(.receive, 0, 0, 70));
    try std.testing.expect(!q.pending and q.sequence == 0);
    try std.testing.expectError(error.Inactive, q.observe(.receive, 0, 0, 70));
    try std.testing.expectError(error.Index, q.observe(.receive, 1, 0, 70));
    try q.begin(0);
    try std.testing.expectEqual(@as(?usize, 0), try q.observe(.transmit, 1, 0, 0));
}

test "invalid completion preserves outstanding ownership" {
    var q = Queue{};
    try std.testing.expectError(error.Index, q.begin(1));
    try q.begin(0);
    try std.testing.expectError(error.Index, q.observe(.receive, 2, 0, 70));
    try std.testing.expectError(error.Head, q.observe(.receive, 1, 1, 70));
    for ([_]u32{ 0, 10, 69, 1525, std.math.maxInt(u32) }) |length|
        try std.testing.expectError(error.Length, q.observe(.receive, 1, 0, length));
    try std.testing.expectError(error.Length, q.observe(.transmit, 1, 0, 70));
    try std.testing.expect(q.pending and q.sequence == 0);
    var header = [_]u8{0} ** header_bytes;
    try std.testing.expect(headerValid(&header));
    for (0..header_bytes) |index| {
        header[index] = 1;
        try std.testing.expect(!headerValid(&header));
        header[index] = 0;
    }
}

test "reset, bus master and queues jointly gate cleanup" {
    for (0..8) |bits| {
        var l = Lifetime{};
        try std.testing.expect(l.begin());
        try std.testing.expect(!l.begin());
        try std.testing.expect(l.stop());
        const cleaned = l.confirm(bits & 1 != 0, bits & 2 != 0, bits & 4 != 0);
        try std.testing.expectEqual(bits == 7, cleaned);
        try std.testing.expect(!l.begin());
        try std.testing.expect(!l.stop());
        try std.testing.expect(!l.confirm(true, true, true));
    }
    var poisoned = Lifetime{};
    try std.testing.expect(poisoned.begin());
    poisoned.retain();
    try std.testing.expect(!poisoned.stop());
    try std.testing.expect(!poisoned.confirm(true, true, true));
}

test "confirmed cleanup alone permits explicit rearm while uncertainty is permanent" {
    var l = Lifetime{};
    try std.testing.expect(!l.rearm());
    try std.testing.expect(l.begin());
    try std.testing.expect(!l.rearm());
    try std.testing.expect(l.stop());
    try std.testing.expect(!l.rearm());
    try std.testing.expect(l.confirm(true, true, true));
    try std.testing.expect(l.rearm());
    try std.testing.expect(l.begin());
    try std.testing.expect(l.stop());
    try std.testing.expect(!l.confirm(true, false, true));
    try std.testing.expect(!l.rearm());
    try std.testing.expect(!l.begin());
}
