// SPDX-License-Identifier: BSD-2-Clause
//! Single-use, BSP-local storage owner for the approved ABI22 experiment.
const std = @import("std");
const Inventory = @import("arch/x86_64/storage_inventory.zig");
const Observation = Inventory.Observation;
const Approval = [144]u8;
const sector = 2048;
const length = 512;
const fill = 0xa5;
const capacity = 64 * 1024 * 1024;

pub const Caller = struct { slot: usize, generation: u64, live: bool };

fn number(bytes: *const [8]u8) u64 {
    return std.mem.readInt(u64, bytes, .little);
}

// Only the trusted launcher can publish approval. Require the exact live,
// reserved and verified-zero roles, with three distinct direct backings.
pub fn eligible(raw: *const Inventory.Snapshot, target_bytes: u64) bool {
    return directTarget(raw, target_bytes) and
        std.mem.eql(u8, raw[104..112], &.{ 6, 24, 0, 0, 0, 0, 0, 0 });
}

// Each profile also checks its own target role, partition and membership bytes.
pub fn directTarget(raw: *const Inventory.Snapshot, target_bytes: u64) bool {
    const live = number(raw[16..24]);
    const pool = number(raw[48..56]);
    const blank = number(raw[80..88]);
    const iso_bytes = number(raw[24..32]);
    return live != 0 and pool != 0 and blank != 0 and live != pool and live != blank and pool != blank and
        std.mem.eql(u8, raw[0..8], "AEINV001") and number(raw[8..16]) != 0 and
        iso_bytes != 0 and iso_bytes % 2048 == 0 and number(raw[32..40]) == 2048 and
        std.mem.eql(u8, raw[40..48], &.{ 0, 15, 255, 255, 0, 0, 0, 0 }) and
        number(raw[56..64]) == 1024 * 1024 * 1024 and number(raw[64..72]) == (512 | (512 << 32)) and
        std.mem.eql(u8, raw[72..80], &.{ 5, 13, 0, 1, 0, 0, 0, 0 }) and
        number(raw[88..96]) == target_bytes and number(raw[96..104]) == (512 | (512 << 32));
}

fn matches(raw: *const Inventory.Snapshot, plan: *const Approval) bool {
    const blank = number(raw[80..88]);
    return eligible(raw, capacity) and std.mem.eql(u8, plan[0..8], "AECLM001") and std.mem.eql(u8, plan[8..120], raw) and
        number(plan[120..128]) == blank and number(plan[128..136]) == sector and
        std.mem.readInt(u32, plan[136..140], .little) == length and
        std.mem.eql(u8, plan[140..144], &.{ fill, 0, 0, 0 });
}

pub const Driver = struct {
    physical: u64,
    virtual: u64,

    fn current(_: Driver) ?Observation {
        return Inventory.read();
    }

    fn approval(_: Driver) ?Approval {
        return Inventory.approval();
    }

    fn apply(self: Driver, bar: u32) bool {
        @import("arch/x86_64/block.zig").applyClaim(self.physical, self.virtual, 6, bar, capacity / length, sector, fill);
        return true; // Production uncertainty halts inside the driver.
    }
};

pub const Owner = struct {
    reviewed: ?Observation = null,
    phase: enum { available, held, pending, verified, retired, unknown } = .available,

    fn validate(review: *const Observation, driver: anytype) bool {
        const now = driver.current() orelse return false;
        const plan = driver.approval() orelse return false;
        return std.meta.eql(review.pci, now.pci) and std.mem.eql(u8, &review.snapshot, &now.snapshot) and
            matches(&now.snapshot, &plan);
    }

    pub fn revoke(self: *Owner) void {
        self.phase = switch (self.phase) {
            .pending, .unknown => .unknown,
            else => .retired,
        };
    }

    pub fn call(self: *Owner, caller: Caller, op: u64, grant: u64, a: u64, b: u64, reserved: u64, driver: anytype) i64 {
        if (!caller.live or caller.slot != 0 or caller.generation != 1) return -13;
        if (grant != (if (op == 0x27012) @as(u64, 0xf103) else 0xf104)) return -13;
        if (reserved != 0) return -22;
        if (self.phase == .unknown or self.phase == .pending) return -5;
        if (self.phase == .retired) return -9;
        const review = &(self.reviewed orelse return -13);
        switch (op) {
            0x27012 => {
                if (self.phase != .available) return -16;
                if (a != number(review.snapshot[80..88])) return -13;
                if (b != number(review.snapshot[8..16])) return -116;
                // Reserve before the first recheck. A changed device or plan
                // permanently consumes this boot's authorization.
                self.phase = .held;
                if (!validate(review, driver)) {
                    self.revoke();
                    return -116;
                }
                return 0xf104;
            },
            0x27013 => {
                if (self.phase != .held) return -9;
                if (a != sector or b != length) return -22;
                if (!validate(review, driver)) {
                    self.revoke();
                    return -116;
                }
                // No user pointer, scheduling point or cancellation window.
                self.phase = .pending;
                if (!driver.apply(review.pci.bars[1]) or self.phase != .pending) {
                    self.phase = .unknown;
                    return -5;
                }
                self.phase = .verified;
                return length;
            },
            0x27014 => {
                if (a != 0 or b != 0) return -22;
                if (self.phase != .held and self.phase != .verified) return -9;
                self.revoke();
                return 0;
            },
            else => return -22,
        }
    }
};

pub fn testObservation(target_bytes: u64) Observation {
    var observed = Fixture.init().observed;
    std.mem.writeInt(u64, observed.snapshot[88..96], target_bytes, .little);
    return observed;
}

const client = Caller{ .slot = 0, .generation = 1, .live = true };
const Fixture = struct {
    observed: Observation,
    plan: ?Approval,
    attempts: usize = 0,
    uncertain: bool = false,

    fn init() Fixture {
        var raw: Inventory.Snapshot = @splat(0);
        @memcpy(raw[0..8], "AEINV001");
        raw[8] = 7;
        raw[16] = 1;
        raw[48] = 2;
        raw[80] = 3;
        std.mem.writeInt(u64, raw[24..32], 4096, .little);
        std.mem.writeInt(u64, raw[32..40], 2048, .little);
        std.mem.writeInt(u64, raw[56..64], 1 << 30, .little);
        std.mem.writeInt(u64, raw[88..96], capacity, .little);
        for ([_]usize{ 64, 68, 96, 100 }) |i| std.mem.writeInt(u32, raw[i..][0..4], 512, .little);
        @memcpy(raw[40..44], &[_]u8{ 0, 15, 255, 255 });
        @memcpy(raw[72..76], &[_]u8{ 5, 13, 0, 1 });
        @memcpy(raw[104..108], &[_]u8{ 6, 24, 0, 0 });
        var plan: Approval = @splat(0);
        @memcpy(plan[0..8], "AECLM001");
        @memcpy(plan[8..120], &raw);
        plan[120] = 3;
        std.mem.writeInt(u64, plan[128..136], sector, .little);
        std.mem.writeInt(u32, plan[136..140], length, .little);
        plan[140] = fill;
        return .{ .observed = .{ .snapshot = raw, .pci = .{ .bars = .{ 0x6001, 0x6041 }, .command = .{ 1, 1 } } }, .plan = plan };
    }

    fn current(self: *Fixture) ?Observation {
        return self.observed;
    }
    fn approval(self: *Fixture) ?Approval {
        return self.plan;
    }
    fn apply(self: *Fixture, bar: u32) bool {
        self.attempts += 1;
        return !self.uncertain and bar == 0x6041;
    }
};

test "exclusive claim binds the first live caller and permits one exact extent" {
    var device = Fixture.init();
    var owner = Owner{ .reviewed = device.observed };
    for (1..3) |id| try std.testing.expectEqual(-13, owner.call(client, 0x27012, 0xf103, id, 7, 0, &device));
    try std.testing.expectEqual(-116, owner.call(client, 0x27012, 0xf103, 3, 8, 0, &device));
    try std.testing.expectEqual(0xf104, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
    try std.testing.expectEqual(-16, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
    for ([_]Caller{
        .{ .slot = 1, .generation = 1, .live = true },
        .{ .slot = 0, .generation = 2, .live = true },
        .{ .slot = 0, .generation = 1, .live = false },
    }) |foreign| {
        try std.testing.expectEqual(-13, owner.call(foreign, 0x27012, 0xf103, 3, 7, 0, &device));
        try std.testing.expectEqual(-13, owner.call(foreign, 0x27013, 0xf104, sector, length, 0, &device));
        try std.testing.expectEqual(-13, owner.call(foreign, 0x27014, 0xf104, 0, 0, 0, &device));
    }
    try std.testing.expectEqual(-22, owner.call(client, 0x27013, 0xf104, sector + 1, length, 0, &device));
    try std.testing.expectEqual(-22, owner.call(client, 0x27013, 0xf104, sector, length, 1, &device));
    try std.testing.expectEqual(0, device.attempts);
    try std.testing.expectEqual(512, owner.call(client, 0x27013, 0xf104, sector, length, 0, &device));
    try std.testing.expectEqual(-9, owner.call(client, 0x27013, 0xf104, sector, length, 0, &device));
    try std.testing.expectEqual(0, owner.call(client, 0x27014, 0xf104, 0, 0, 0, &device));
    try std.testing.expectEqual(-9, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
    try std.testing.expectEqual(1, device.attempts);
}

test "reject aliases and protected roles even with a matching plan" {
    for ([_]usize{ 41, 73, 80, 96, 105, 106, 107 }) |at| {
        var device = Fixture.init();
        device.observed.snapshot[at] ^= 1; // ID 3 becomes the seed ID 2.
        @memcpy(device.plan.?[8..120], &device.observed.snapshot);
        const id = number(device.observed.snapshot[80..88]);
        std.mem.writeInt(u64, device.plan.?[120..128], id, .little);
        var owner = Owner{ .reviewed = device.observed };
        try std.testing.expectEqual(-116, owner.call(client, 0x27012, 0xf103, id, 7, 0, &device));
        try std.testing.expectEqual(0, device.attempts);
    }
}

test "missing approval, plan edits or replacement after acquisition prevent effects" {
    for (0..10) |mode| {
        var device = Fixture.init();
        var owner = Owner{ .reviewed = device.observed };
        try std.testing.expectEqual(0xf104, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
        switch (mode) {
            0 => device.plan = null,
            1 => device.plan.?[128] ^= 1,
            2 => device.plan.?[140] ^= 1,
            3 => device.observed.pci.bars[1] += 64,
            4 => device.observed.snapshot[8] ^= 1,
            5 => device.observed.snapshot[80] ^= 4,
            6 => device.observed.snapshot[105] |= 4,
            7 => device.observed.snapshot[100] ^= 1,
            8 => device.plan.?[136] ^= 1,
            else => device.plan.?[120] ^= 1,
        }
        try std.testing.expectEqual(-116, owner.call(client, 0x27013, 0xf104, sector, length, 0, &device));
        try std.testing.expectEqual(-9, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
        try std.testing.expectEqual(0, device.attempts);
    }
}

test "death and unknown completion cannot reopen or replay a submitted operation" {
    for (0..3) |mode| {
        var device = Fixture.init();
        var owner = Owner{ .reviewed = device.observed };
        try std.testing.expectEqual(0xf104, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
        if (mode == 1) owner.phase = .pending;
        if (mode == 2) {
            device.uncertain = true;
            try std.testing.expectEqual(-5, owner.call(client, 0x27013, 0xf104, sector, length, 0, &device));
        }
        owner.revoke();
        const denial: i64 = if (mode == 0) -9 else -5;
        try std.testing.expectEqual(denial, owner.call(client, 0x27013, 0xf104, sector, length, 0, &device));
        try std.testing.expectEqual(denial, owner.call(client, 0x27014, 0xf104, 0, 0, 0, &device));
        try std.testing.expectEqual(denial, owner.call(client, 0x27012, 0xf103, 3, 7, 0, &device));
        try std.testing.expectEqual(@as(usize, @intFromBool(mode == 2)), device.attempts);
    }
}
