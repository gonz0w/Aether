// SPDX-License-Identifier: BSD-2-Clause
//! Standalone host test. No kernel build or guest entry point imports this file.
const std = @import("std");
const cap = @import("capability.zig");
const Frame = @import("arch/x86_64/context.zig").Frame;
const RunQueue = @import("arch/x86_64/run_queue.zig").RunQueue;
const keep = std.mem.doNotOptimizeAway;
const expect = std.testing.expect;

const Route = struct {
    owner: cap.Owner = .{},
    sender: usize,
    receiver: usize,
    tx: u64,
    rx: u64,

    fn init(sender: usize, receiver: usize) !Route {
        var owner = cap.Owner{};
        const tx = try owner.grant(sender, cap.send_right);
        const rx = try owner.grant(receiver, cap.receive_right);
        return .{ .owner = owner, .sender = sender, .receiver = receiver, .tx = tx, .rx = rx };
    }

    fn deliver(self: *Route, word: u64) !void {
        try self.owner.send(self.sender, self.tx, word);
        // Make the queued state observable even with whole-program optimization.
        keep(&self.owner);
        if (try self.owner.receive(self.receiver, self.rx) != word) return error.BadMessage;
    }
};

test "host endpoint refusals preserve queued words and stale grants stay invalid" {
    var route = try Route.init(8, 9);
    const owner = &route.owner;
    const other = try owner.grantObject(8, cap.send_right, .memory);
    const stale = try owner.grant(8, cap.send_right);
    try owner.close(8, stale);
    const replacement = try owner.grant(8, cap.send_right);
    try expect(stale != replacement);
    try owner.send(8, route.tx, 1);
    try std.testing.expectError(error.Denied, owner.send(9, route.rx, 99));
    try std.testing.expectError(error.Denied, owner.receive(8, route.tx));
    try std.testing.expectError(error.Invalid, owner.send(8, other, 99));
    try std.testing.expectError(error.Invalid, owner.send(8, stale, 99));
    for (2..5) |word| try owner.send(8, replacement, word);
    try std.testing.expectError(error.Full, owner.send(8, route.tx, 99));
    try expect(try owner.receive(9, route.rx) == 1);
    try owner.send(8, route.tx, 5);
    for (2..6) |word| try expect(try owner.receive(9, route.rx) == word);
    try std.testing.expectError(error.Empty, owner.receive(9, route.rx));
    try expect(std.mem.allEqual(u64, &owner.queue, 0));
}

fn sentinel(slot: usize) Frame {
    var frame: Frame = undefined;
    inline for (std.meta.fields(Frame), 0..) |field, i| {
        @field(frame, field.name) = slot * 100 + i;
    }
    return frame;
}

const Scheduler = struct {
    queue: RunQueue = .{},
    saved: [12]Frame = @splat(.{}),
    active: usize = 6,
    current: Frame = sentinel(6),

    fn init() Scheduler {
        var s = Scheduler{};
        s.queue.runnable[6] = true;
        s.queue.runnable[7] = true;
        s.saved[7] = sentinel(7);
        return s;
    }

    fn handoff(s: *Scheduler) !void {
        s.current.rax += 1;
        s.saved[s.active] = s.current;
        const next = s.queue.next(s.active) orelse return error.NoRunnableTask;
        if (next != 13 - s.active) return error.WrongTask;
        s.active = next;
        s.current = s.saved[next];
    }
};

test "host handoff preserves distinct frame words and per-task progress" {
    var s = Scheduler.init();
    for (0..24) |i| {
        try s.handoff();
        var expected = sentinel(if (i % 2 == 0) 7 else 6);
        expected.rax += (i + 1) / 2;
        try std.testing.expectEqualDeep(expected, s.current);
    }
}

const Case = enum { control, lookup, round_trip, handoff };
const batch = 4096;
const samples = 31;
const clock = std.Io.Clock.awake;

fn measure(comptime case: Case) !void {
    var request = try Route.init(8, 9);
    var reply = try Route.init(9, 8);
    var scheduler = Scheduler.init();
    var elapsed: [samples]i96 = undefined;
    for (0..samples + 1) |sample| {
        const start = clock.now(std.testing.io);
        for (0..batch) |_| {
            // The control retains the same loop and one compiler barrier.
            switch (case) {
                .control => keep(&request),
                .lookup => {
                    keep(&request);
                    try request.owner.require(8, request.tx, .endpoint, cap.send_right);
                },
                .round_trip => {
                    keep(&request);
                    try request.deliver(0x1234);
                    try reply.deliver(0x5678);
                },
                .handoff => {
                    keep(&scheduler);
                    try scheduler.handoff();
                },
            }
        }
        const ns = start.durationTo(clock.now(std.testing.io)).toNanoseconds();
        if (ns < 0) return error.ClockRegressed;
        if (sample != 0) elapsed[sample - 1] = ns;
        if (case == .handoff) {
            try expect(scheduler.active == 6);
            for (6..8) |slot| {
                var expected = sentinel(slot);
                expected.rax += (sample + 1) * (batch / 2);
                try std.testing.expectEqualDeep(expected, scheduler.saved[slot]);
            }
            try std.testing.expectEqualDeep(scheduler.saved[6], scheduler.current);
        }
        if (case == .round_trip) {
            for ([_]*Route{ &request, &reply }) |route| {
                try expect(route.owner.count == 0 and std.mem.allEqual(u64, &route.owner.queue, 0));
            }
        }
    }
    std.debug.print("host {s} batch_ns={any}\n", .{ @tagName(case), elapsed });
    std.mem.sort(i96, &elapsed, {}, std.sort.asc(i96));
    std.debug.print("host {s} completed={d} retries=0 batch_ns_min={d} median={d} max={d}\n", .{
        @tagName(case), samples * batch, elapsed[0], elapsed[samples / 2], elapsed[samples - 1],
    });
}

test "host local IPC and scheduling batches" {
    const resolution = (try clock.resolution(std.testing.io)).toNanoseconds();
    if (resolution <= 0) return error.ClockUnavailable;
    std.debug.print("\nhost awake resolution_ns={d} batch={d} samples={d} warmup=1\n", .{ resolution, batch, samples });
    inline for (comptime std.meta.tags(Case)) |case| try measure(case);
}
