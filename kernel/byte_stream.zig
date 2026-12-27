const std = @import("std");
pub const Stream = struct {
    bytes: [32]u8 = @splat(0),
    head: usize = 0,
    count: usize = 0,
    sealed: bool = false,
    reader_closed: bool = false,
    // Synchronous channel transfer. Both spans have already passed the
    // caller's mapping checks. Nothing may mutate the FIFO during the copy.
    pub fn transfer(s: *Stream, reading: bool, first: []u8, second: []u8, amount: usize) bool {
        if (amount == 1 and first.len != 0) {
            if (!reading) return s.push(first[0]) == 0;
            const value = s.pop();
            if (value < 0 or value > 255) return false;
            first[0] = @intCast(value);
            return true;
        }
        if (s.reader_closed or (!reading and s.sealed) or amount == 0 or amount > 16 or
            amount -| first.len > second.len or
            amount > (if (reading) s.count else s.bytes.len - s.count)) return false;
        const start = if (reading) s.head else s.head + s.count;
        const split = @min(first.len, amount);
        s.copySpan(reading, start, first[0..split]);
        if (amount > split) s.copySpan(reading, start + split, second[0 .. amount - split]);
        if (reading) {
            s.head = (s.head + amount) % s.bytes.len;
            s.count -= amount;
        } else {
            s.count += amount;
        }
        return true;
    }

    // Both spans and FIFO capacity are checked before either copy.
    inline fn copySpan(s: *Stream, reading: bool, start: usize, span: []u8) void {
        for (span, 0..) |*p, i| {
            const slot = &s.bytes[(start + i) % s.bytes.len];
            if (reading) {
                p.* = slot.*;
                slot.* = 0;
            } else {
                slot.* = p.*;
            }
        }
    }

    pub fn push(s: *Stream, value: u8) i64 {
        if (s.reader_closed or s.sealed) return -32;
        if (s.count == s.bytes.len) return -11;
        s.bytes[(s.head + s.count) % s.bytes.len] = value;
        s.count += 1;
        return 0;
    }
    pub fn pop(s: *Stream) i64 {
        if (s.reader_closed) return -9;
        if (s.count == 0) return if (s.sealed) 256 else -11;
        const value = s.bytes[s.head];
        s.bytes[s.head] = 0;
        s.head = (s.head + 1) % s.bytes.len;
        s.count -= 1;
        return value;
    }
};
test "stream preserves order under backpressure, wrap and sealed drain" {
    var s: Stream = .{};
    try std.testing.expectEqual(-11, s.pop());
    for (0..32) |i| try std.testing.expectEqual(0, s.push(@intCast(i)));
    try std.testing.expectEqual(-11, s.push(99));
    for (0..16) |i| try std.testing.expectEqual(@as(i64, @intCast(i)), s.pop());
    for (32..48) |i| try std.testing.expectEqual(0, s.push(@intCast(i)));
    s.sealed = true;
    try std.testing.expectEqual(-32, s.push(0));
    for (16..48) |i| try std.testing.expectEqual(@as(i64, @intCast(i)), s.pop());
    try std.testing.expectEqual(256, s.pop());
    s.reader_closed = true;
    try std.testing.expectEqual(-9, s.pop());
    try std.testing.expectEqual(-32, s.push(1));
}

test "channel chunks match scalar FIFO across wrap, page splits and short transfers" {
    for (0..32) |head| {
        for (0..33) |used| {
            var initial = Stream{ .head = head };
            for (0..used) |i| try std.testing.expectEqual(0, initial.push(@intCast(i + 1)));
            for ([_]bool{ true, false }) |reading| {
                for (1..17) |requested| {
                    const n = @min(requested, if (reading) used else 32 - used);
                    var expected = initial;
                    var wanted = [_]u8{0xa5} ** 18;
                    for (0..n) |i| {
                        if (reading) wanted[1 + i] = @intCast(expected.pop()) else try std.testing.expectEqual(0, expected.push(wanted[1 + i]));
                    }
                    for (1..requested + 1) |split| {
                        var actual = initial;
                        var data = [_]u8{0xa5} ** 18;
                        try std.testing.expectEqual(n > 0, actual.transfer(reading, data[1..][0..split], data[1 + split .. 1 + requested], n));
                        try std.testing.expectEqualDeep(expected, actual);
                        try std.testing.expectEqualSlices(u8, &wanted, &data);
                    }
                }
            }
        }
    }
}

test "invalid spans, closed ends and excess amounts reject before effects" {
    var s = Stream{};
    var data = [_]u8{7} ** 17;
    try std.testing.expect(!s.transfer(false, &data, data[0..0], 17));
    try std.testing.expect(!s.transfer(false, data[0..1], data[2..3], 3));
    try std.testing.expectEqualDeep(Stream{}, s);
    try std.testing.expect(s.transfer(false, data[0..1], data[2..4], 3));
    s.sealed = true;
    const before = s;
    try std.testing.expect(!s.transfer(false, &data, data[0..0], 1));
    try std.testing.expect(!s.transfer(true, &data, data[0..0], 4));
    try std.testing.expectEqualDeep(before, s);
    try std.testing.expect(s.transfer(true, &data, data[0..0], 3));
    s.reader_closed = true;
    const closed = s;
    try std.testing.expect(!s.transfer(true, &data, data[0..0], 1));
    try std.testing.expectEqualDeep(closed, s);
}

test "separate page spans preserve byte order, guards and EOF" {
    var s = Stream{ .head = 31 };
    var first = [_]u8{ 99, 1, 2, 99 };
    var second = [_]u8{ 88, 3, 4, 5, 88 };
    try std.testing.expect(s.transfer(false, first[1..3], second[1..4], 5));
    try std.testing.expectEqualSlices(u8, &.{ 1, 2, 3, 4, 5 }, &.{ s.bytes[31], s.bytes[0], s.bytes[1], s.bytes[2], s.bytes[3] });
    s.sealed = true;
    try std.testing.expect(s.transfer(true, second[1..4], first[1..3], 5));
    try std.testing.expectEqualSlices(u8, &.{ 99, 4, 5, 99 }, &first);
    try std.testing.expectEqualSlices(u8, &.{ 88, 1, 2, 3, 88 }, &second);
    try std.testing.expect(!s.transfer(true, &first, &second, 1));
    try std.testing.expectEqual(99, first[0]);
    try std.testing.expect(std.mem.allEqual(u8, &s.bytes, 0));
}
