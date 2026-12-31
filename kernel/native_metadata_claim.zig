// SPDX-License-Identifier: BSD-2-Clause
//! Fixed, ordered metadata extents. The trusted launcher supplies the approved
//! bytes. The native tool owns GPT encoding, interpretation and partition policy.
const std = @import("std");
const Inventory = @import("arch/x86_64/storage_inventory.zig");
const Claim = @import("native_storage_claim.zig");
const Block = @import("arch/x86_64/block.zig");

const sectors = 1048576;
const slot = 6;
pub const locations = [_]u64{ sectors - 33, sectors - 1, 2, 1, 0 };
pub const payload: comptime_int = 512 * locations.len;
pub const inspection = 48 + payload;
const Plan = [120 + inspection]u8;

pub const Driver = struct {
    physical: u64,
    virtual: u64,
    readonly: bool = false,
    installed: bool = false,

    pub fn current(self: Driver, review: *const Inventory.Observation, attached: bool) bool {
        const now = (if (self.installed) Inventory.readInstalled() else Inventory.read()) orelse return false;
        var pci = review.pci;
        // Attachment enables I/O and bus mastering and masks INTx.
        if (attached) pci.command[1] |= 0x405;
        return std.meta.eql(pci, now.pci) and std.mem.eql(u8, &review.snapshot, &now.snapshot) and
            (!attached or Block.bindingCurrentMode(slot, pci.bars[1], sectors, self.readonly));
    }

    pub fn start(self: Driver, bar: u32) void {
        Block.beginClaimMode(self.physical, self.virtual, slot, bar, sectors, self.readonly);
    }
    fn ids(_: Driver) ?[48]u8 {
        return Inventory.metadataIds();
    }
    fn observation(_: Driver, bytes: *Plan) bool {
        return Inventory.metadataObservation(bytes);
    }
    fn approved(_: Driver, plan: *Plan) bool {
        return Inventory.metadataApproval(plan);
    }
    pub fn read(_: Driver, at: u64, bytes: *[512]u8) void {
        Block.readClaim(at, bytes);
    }
    pub fn write(_: Driver, at: u64, bytes: *const [512]u8) bool {
        Block.writeClaim(at, bytes);
        return true;
    }
    pub fn flush(_: Driver) bool {
        Block.flushClaim();
        return true;
    }
    pub fn stop(_: Driver) void {
        Block.endClaim(slot);
    }
};

// The 62 remaining sectors must be all zero in this two-entry profile.
// Preserve them on disk. Never present a truncated array as a valid one.
fn scan(driver: anytype, bytes: *[payload]u8) bool {
    var tail: [512]u8 = undefined;
    for (locations, 0..) |at, i| {
        driver.read(at, bytes[i * 512 ..][0..512]);
        if (i == 0 or i == 2) {
            for (1..32) |offset| {
                driver.read(at + offset, &tail);
                if (!std.mem.allEqual(u8, &tail, 0)) return false;
            }
        }
    }
    return true;
}

pub const Owner = struct {
    reviewed: ?Inventory.Observation = null,
    attached: bool = false,
    phase: enum { idle, blank, inspected, held, pending, spent, unknown, closed } = .idle,
    // Single BSP, IF=0. No buffer here is DMA-visible or shared with the caller.
    plan: Plan = undefined,
    identifiers: [48]u8 = undefined,

    pub fn readOnlyInspection(self: *const Owner) bool {
        const raw = &(self.reviewed orelse return false).snapshot;
        return Claim.directTarget(raw, sectors * 512) and
            std.mem.eql(u8, raw[104..112], &.{ 6, 9, 2, 0, 0, 0, 0, 0 });
    }

    pub fn revoke(self: *Owner, driver: anytype) void {
        if (self.attached) driver.stop();
        self.attached = false;
        self.phase = .closed;
    }

    fn approval(self: *Owner, driver: anytype, snapshot: *const Inventory.Snapshot) bool {
        return driver.approved(&self.plan) and std.mem.eql(u8, self.plan[0..8], "AEGPT001") and
            std.mem.eql(u8, self.plan[8..120], snapshot) and std.mem.eql(u8, self.plan[120..168], &self.identifiers);
    }

    // Memory is the checked native page adapter. It never lends a user pointer
    // to the device or retains one after the trap returns.
    pub fn call(self: *Owner, caller: Claim.Caller, op: u64, cap: u64, a: u64, b: u64, reserved: u64, memory: anytype, driver: anytype) i64 {
        if (!caller.live or caller.slot != 0 or caller.generation != 1) return -13;
        const required: u64 = switch (op) {
            0x27020, 0x27023 => 0xf105,
            0x27021 => 0xf106,
            0x27022 => 0xf107,
            else => return -22,
        };
        if (cap != required) return -13;
        if (reserved != 0) return -22;
        if (self.phase == .closed) return -9;
        if (op == 0x27023) {
            if (a != 0 or b != 0) return -22;
            self.revoke(driver);
            return 0;
        }
        if (self.phase == .pending or self.phase == .unknown) return -5;
        const review = &(self.reviewed orelse return -13);
        const raw = &review.snapshot;
        const readonly = self.readOnlyInspection();
        if (driver.readonly != readonly) return -13;
        if (readonly) {
            if (op != 0x27020) return -13;
            // The installer compares this inert record with its own GPT read.
            // This branch cannot issue a claim or read the engine grant.
            if (b == self.plan.len) {
                if (self.phase != .inspected) return -9;
                if (!memory.writable(a, self.plan.len)) return -14;
                if (!driver.current(review, true)) return -116;
                if (!driver.observation(&self.plan)) return -5;
                memory.publish(a, &self.plan);
                return self.plan.len;
            }
            self.phase = .spent;
        } else if (!Claim.eligible(raw, sectors * 512)) return -13;
        if (op == 0x27020) {
            if (b != inspection) return -22;
            if (!memory.writable(a, inspection)) return -14;
            if (!driver.current(review, self.attached)) return -116;
            const ids = driver.ids() orelse return -5;
            if (!self.attached) {
                driver.start(review.pci.bars[1]);
                self.attached = true;
                self.identifiers = ids;
            } else if (!std.mem.eql(u8, &self.identifiers, &ids)) return -116;
            if (!driver.current(review, true)) return -116;
            @memcpy(self.plan[120..168], &ids);
            if (!scan(driver, self.plan[168..])) {
                self.phase = .spent;
                return -74;
            }
            if (readonly) {
                if (!std.mem.allEqual(u8, self.plan[168..], 0)) self.phase = .inspected;
            } else if (self.phase == .idle or self.phase == .blank) {
                self.phase = if (std.mem.allEqual(u8, self.plan[168..], 0)) .blank else .spent;
            }
            memory.publish(a, self.plan[120..]);
            return inspection;
        }
        if (op == 0x27021) {
            if (self.phase == .held) return -16;
            if (self.phase != .blank) return -9;
            if (a != std.mem.readInt(u64, raw[80..88], .little)) return -13;
            if (b != std.mem.readInt(u64, raw[8..16], .little)) return -116;
            self.phase = .held;
            if (!driver.current(review, true) or !self.approval(driver, raw)) {
                self.phase = .spent;
                return -13;
            }
            return 0xf107;
        }
        if (self.phase != .held) return -9;
        self.phase = .spent; // Even a failed apply consumes this one-shot grant.
        if (b != payload) return -22;
        if (!driver.current(review, true)) return -116;
        if (!scan(driver, self.plan[168..]) or !std.mem.allEqual(u8, self.plan[168..], 0)) return -116;
        const ids = driver.ids() orelse return -116;
        if (!std.mem.eql(u8, &self.identifiers, &ids) or !self.approval(driver, raw)) return -13;
        if (!memory.matches(a, self.plan[168..])) return -13;
        if (!driver.current(review, true)) return -116;
        self.phase = .pending;
        for (locations, 0..) |at, i| {
            if (!driver.write(at, self.plan[168 + i * 512 ..][0..512]) or
                ((i == 1 or i == 4) and !driver.flush()))
            {
                self.phase = .unknown;
                return -5;
            }
        }
        self.phase = .spent;
        return payload;
    }
};

const Fixture = struct {
    owner: Owner = .{ .reviewed = Claim.testObservation(sectors * 512) },
    readonly: bool = false,
    permit: bool = true,
    unchanged: bool = true,
    exact: bool = true,
    tail: bool = false,
    populated: bool = false,
    published: usize = 0,
    reads: usize = 0,
    checks: usize = 0,
    stopped: bool = false,
    effects: [7]u64 = @splat(0),
    count: usize = 0,
    fail_at: usize = 0,

    fn observation(self: *Fixture, bytes: *Plan) bool {
        @memset(bytes, 3);
        return self.permit;
    }
    fn current(self: *Fixture, _: *const Inventory.Observation, _: bool) bool {
        return self.unchanged;
    }
    fn start(_: *Fixture, _: u32) void {}
    fn stop(self: *Fixture) void {
        self.stopped = true;
    }
    fn ids(_: *Fixture) ?[48]u8 {
        return @splat(7);
    }
    fn approved(self: *Fixture, plan: *Plan) bool {
        self.checks += 1;
        @memcpy(plan[0..8], "AEGPT001");
        @memcpy(plan[8..120], &self.owner.reviewed.?.snapshot);
        @memset(plan[120..168], 7);
        @memset(plan[168..], 9);
        return self.permit;
    }
    fn read(self: *Fixture, at: u64, dest: *[512]u8) void {
        self.reads += 1;
        @memset(dest, 0);
        if (self.populated and at == 1) dest[0] = 1;
        if (self.tail and at == 33) dest[511] = 1;
    }
    fn write(self: *Fixture, at: u64, bytes: *const [512]u8) bool {
        std.debug.assert(std.mem.allEqual(u8, bytes, 9));
        self.effects[self.count] = at;
        self.count += 1;
        return self.count != self.fail_at;
    }
    fn flush(self: *Fixture) bool {
        self.effects[self.count] = 0xffff;
        self.count += 1;
        return self.count != self.fail_at;
    }
    fn writable(_: *Fixture, address: u64, _: usize) bool {
        return address == 0;
    }
    fn publish(self: *Fixture, _: u64, bytes: []const u8) void {
        self.published = bytes.len;
    }
    fn matches(self: *Fixture, _: u64, _: []const u8) bool {
        return self.exact;
    }
    fn call(self: *Fixture, op: u64, cap: u64, a: u64, b: u64) i64 {
        return self.owner.call(.{ .slot = 0, .generation = 1, .live = true }, op, cap, a, b, 0, self, self);
    }
    fn preview(self: *Fixture) !void {
        try std.testing.expectEqual(inspection, self.call(0x27020, 0xf105, 0, inspection));
        try std.testing.expectEqual(67, self.reads);
        try std.testing.expectEqual(0, self.checks);
    }
};

test "read-only inspection and stale, competing or edited requests have no effects" {
    var denied = Fixture{ .permit = false };
    try denied.preview();
    try std.testing.expectEqual(-13, denied.call(0x27021, 0xf106, 3, 7));
    try std.testing.expectEqual(0, denied.count);
    for (0..5) |mode| {
        var f = Fixture{};
        try f.preview();
        try std.testing.expectEqual(-13, f.call(0x27021, 0xf106, 2, 7));
        try std.testing.expectEqual(-116, f.call(0x27021, 0xf106, 3, 8));
        try std.testing.expectEqual(0xf107, f.call(0x27021, 0xf106, 3, 7));
        try std.testing.expectEqual(-16, f.call(0x27021, 0xf106, 3, 7));
        try std.testing.expectEqual(-13, f.owner.call(.{ .slot = 1, .generation = 1, .live = true }, 0x27022, 0xf107, 0, payload, 0, &f, &f));
        switch (mode) {
            0 => f.permit = false,
            1 => f.unchanged = false,
            2 => f.exact = false,
            3 => f.tail = true,
            else => f.owner.revoke(&f),
        }
        try std.testing.expect(f.call(0x27022, 0xf107, 0, payload) < 0);
        try std.testing.expectEqual(-9, f.call(0x27022, 0xf107, 0, payload));
        try std.testing.expectEqual(0, f.count);
    }
}

test "ordered metadata commits stop at every failed write or flush without replay" {
    const order = [_]u64{ 1048543, 1048575, 0xffff, 2, 1, 0, 0xffff };
    for (0..8) |failure| {
        var f = Fixture{ .fail_at = failure };
        try f.preview();
        try std.testing.expectEqual(0xf107, f.call(0x27021, 0xf106, 3, 7));
        const expected: i64 = if (failure == 0) payload else -5;
        try std.testing.expectEqual(expected, f.call(0x27022, 0xf107, 0, payload));
        try std.testing.expect(f.call(0x27022, 0xf107, 0, payload) < 0);
        try std.testing.expect(f.call(0x27021, 0xf106, 3, 7) < 0);
        try std.testing.expectEqual(if (failure == 0) order.len else failure, f.count);
        try std.testing.expectEqualSlices(u64, order[0..f.count], f.effects[0..f.count]);
        try std.testing.expectEqual(0, f.call(0x27023, 0xf105, 0, 0));
        try std.testing.expect(f.stopped);
        try std.testing.expectEqual(-9, f.call(0x27020, 0xf105, 0, inspection));
    }
}

test "partitioned read-only inspection never grants a claim even on a blank scan" {
    var f = Fixture{ .readonly = true };
    const raw = &f.owner.reviewed.?.snapshot;
    @memcpy(raw[104..112], &[_]u8{ 6, 9, 2, 0, 0, 0, 0, 0 });
    try f.preview();
    try std.testing.expectEqual(-13, f.call(0x27021, 0xf106, 3, 7));
    try std.testing.expectEqual(-13, f.call(0x27022, 0xf107, 0, payload));
    try std.testing.expectEqual(0, f.checks);
    try std.testing.expectEqual(0, f.count);
    f.tail = true;
    try std.testing.expectEqual(-74, f.call(0x27020, 0xf105, 0, inspection));
    try std.testing.expectEqual(0, f.call(0x27023, 0xf105, 0, 0));
    try std.testing.expect(f.stopped);
}

test "partitioned inspection rejects mode mismatch and protected role drift before reads" {
    for ([_]usize{ 0, 72, 73, 75, 80, 89, 104, 105, 106, 107, 108 }) |at| {
        var f = Fixture{ .readonly = at != 0 };
        const raw = &f.owner.reviewed.?.snapshot;
        @memcpy(raw[104..112], &[_]u8{ 6, 9, 2, 0, 0, 0, 0, 0 });
        if (at != 0) raw[at] ^= 1;
        try std.testing.expectEqual(-13, f.call(0x27020, 0xf105, 0, inspection));
        try std.testing.expectEqual(0, f.reads);
    }
}

test "creation observation requires read-only scan, current binding and complete delivery" {
    var f = Fixture{};
    const length = @sizeOf(Plan);
    try std.testing.expectEqual(-22, f.call(0x27020, 0xf105, 0, length));
    f.readonly = true;
    @memcpy(f.owner.reviewed.?.snapshot[104..112], &[_]u8{ 6, 9, 2, 0, 0, 0, 0, 0 });
    try std.testing.expectEqual(-9, f.call(0x27020, 0xf105, 0, length));
    try f.preview();
    try std.testing.expectEqual(-9, f.call(0x27020, 0xf105, 0, length));
    f.populated = true;
    try std.testing.expectEqual(inspection, f.call(0x27020, 0xf105, 0, inspection));
    try std.testing.expectEqual(-14, f.call(0x27020, 0xf105, 1, length));
    f.unchanged = false;
    try std.testing.expectEqual(-116, f.call(0x27020, 0xf105, 0, length));
    f.unchanged = true;
    f.permit = false;
    try std.testing.expectEqual(-5, f.call(0x27020, 0xf105, 0, length));
    try std.testing.expectEqual(inspection, f.published);
    f.permit = true;
    try std.testing.expectEqual(length, f.call(0x27020, 0xf105, 0, length));
    try std.testing.expectEqual(length, f.published);
    try std.testing.expectEqual(-13, f.call(0x27021, 0xf106, 3, 7));
    try std.testing.expectEqual(-13, f.call(0x27022, 0xf107, 0, payload));
    try std.testing.expectEqual(0, f.count);
    try std.testing.expectEqual(0, f.checks);
    f.owner.revoke(&f);
    try std.testing.expectEqual(-9, f.call(0x27020, 0xf105, 0, length));
}
