const std = @import("std");

// One CPU's fixed runnable set. Task lifetime and backing remain separate.
pub const RunQueue = struct {
    runnable: [12]bool = @splat(false),

    pub fn next(self: *const RunQueue, after: usize) ?usize {
        for (1..self.runnable.len + 1) |offset| {
            const slot = (after + offset) % self.runnable.len;
            if (self.runnable[slot]) return slot;
        }
        return null;
    }
};

test "round robin wraps, skips stopped tasks, and reports an empty set" {
    var queue = RunQueue{};
    try std.testing.expectEqual(null, queue.next(0));
    queue.runnable[1] = true;
    queue.runnable[6] = true;
    try std.testing.expectEqual(@as(?usize, 6), queue.next(1));
    try std.testing.expectEqual(@as(?usize, 1), queue.next(6));
    queue.runnable[1] = false;
    try std.testing.expectEqual(@as(?usize, 6), queue.next(6));
    queue.runnable[6] = false;
    try std.testing.expectEqual(null, queue.next(6));
}

test "every runnable set selects the next member in cyclic slot order from every cursor" {
    var queue = RunQueue{};
    const slots = queue.runnable.len;
    for (0..1 << slots) |mask| {
        var ordered: [slots]usize = undefined;
        var count: usize = 0;
        for (&queue.runnable, 0..) |*ready, slot| {
            ready.* = mask & (@as(usize, 1) << @intCast(slot)) != 0;
            if (ready.*) {
                ordered[count] = slot;
                count += 1;
            }
        }
        for (0..slots) |cursor| {
            const expected: ?usize = for (ordered[0..count]) |slot| {
                if (slot > cursor) break slot;
            } else if (count == 0) null else ordered[0];
            try std.testing.expectEqual(expected, queue.next(cursor));
        }
    }
}
