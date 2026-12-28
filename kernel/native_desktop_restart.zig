// SPDX-License-Identifier: BSD-2-Clause
//! One diagnostic replacement, bound to the initially admitted manager.
const std = @import("std");

pub const operation = 0x23010;
pub const record_size = 528;
// Private successful-handback metadata. The host consumes it before serial return.
pub const consumed = 0x52535431;
pub fn successfulReturn(enabled: bool, terminal: bool, image: bool, metadata: u64) bool {
    return (terminal and metadata == 0) or (enabled and metadata == consumed and (terminal or image));
}
pub fn canRelaunch(epoch: u64, metadata: u64) bool {
    return epoch == 1 and metadata == 0;
}
pub const Pin = struct {
    digest: [32]u8 = @splat(0),
    valid: bool = false,
    used: bool = false,

    pub fn init(image: []const u8, arguments: *const [512]u8) Pin {
        var hash = std.crypto.hash.sha2.Sha256.init(.{});
        hash.update(image);
        hash.update(arguments);
        return .{ .digest = hash.finalResult(), .valid = true };
    }
    pub fn matches(self: Pin, image: []const u8, arguments: *const [512]u8) bool {
        return self.valid and !self.used and std.mem.eql(u8, &self.digest, &init(image, arguments).digest);
    }
    pub fn manager(self: Pin, enabled: bool, epoch: u64, generation: u64, sequence: u64, op: u64) bool {
        if (!enabled or epoch != 1 or generation != epoch or !self.valid) return false;
        return switch (op) {
            operation => !self.used and sequence == 0,
            0x23008, 0x23009 => self.used and sequence != 0,
            else => false,
        };
    }
    pub fn retire(self: Pin, status: u64, epoch: u64, reclaimed: u64, generations: [7]u64) bool {
        if (!self.valid or epoch != 1 or (status != 0 and status != 1)) return false;
        if (status == 0 and (!self.used or generations[1] != 2)) return false;
        if (generations[1] != 1 and generations[1] != 2) return false;
        var expected = [_]u64{1} ** 7;
        expected[1] = generations[1];
        return std.mem.eql(u64, &generations, &expected) and reclaimed == 6 + generations[1];
    }
    pub fn publishedManager(self: Pin, epoch: u64, generation: u64, sequence: u64, pending: bool) bool {
        return self.valid and self.used and epoch == 1 and generation == epoch and sequence != 0 and !pending;
    }
    pub fn moduleCopy(self: Pin, epoch: u64, manager_generation: u64, sequence: u64, pending: bool, module_generation: u64) bool {
        return self.publishedManager(epoch, manager_generation, sequence, pending) and module_generation == epoch;
    }
};

test "manager replacement is pinned and consumed once" {
    var args: [512]u8 = @splat(0);
    var pin = Pin.init("manager image", &args);
    try std.testing.expect(pin.matches("manager image", &args));
    try std.testing.expect(!pin.matches("other image", &args));
    args[511] = 1;
    try std.testing.expect(!pin.matches("manager image", &args));
    args[511] = 0;
    try std.testing.expect(pin.manager(true, 1, 1, 0, operation));
    try std.testing.expect(!pin.manager(false, 1, 1, 0, operation));
    try std.testing.expect(!pin.manager(true, 2, 2, 0, operation));
    try std.testing.expect(!pin.manager(true, 1, 2, 0, operation));
    try std.testing.expect(!pin.manager(true, 1, 1, 0, 0x23007));
    try std.testing.expect(!pin.manager(true, 1, 1, 0, 0x23009));
    pin.used = true;
    try std.testing.expect(!pin.matches("manager image", &args));
    try std.testing.expect(!pin.manager(true, 1, 1, 1, operation));
    try std.testing.expect(pin.manager(true, 1, 1, 1, 0x23008));
    try std.testing.expect(pin.manager(true, 1, 1, 1, 0x23009));
}

test "module renewal follows confirmed manager publication exactly once" {
    var pin = Pin.init("manager", &@as([512]u8, @splat(0)));
    try std.testing.expect(!pin.moduleCopy(1, 1, 0, false, 1));
    pin.used = true;
    try std.testing.expect(!pin.moduleCopy(1, 1, 1, true, 1));
    try std.testing.expect(pin.moduleCopy(1, 1, 1, false, 1));
    try std.testing.expect(!pin.moduleCopy(1, 1, 1, false, 2));
    try std.testing.expect(!pin.moduleCopy(2, 2, 1, false, 1));
}

test "diagnostic retirement accounts for the extra module lifetime" {
    var pin = Pin.init("manager", &@as([512]u8, @splat(0)));
    try std.testing.expect(pin.retire(1, 1, 7, @splat(1)));
    try std.testing.expect(!pin.retire(0, 1, 7, @splat(1)));
    pin.used = true;
    const renewed = [7]u64{ 1, 2, 1, 1, 1, 1, 1 };
    try std.testing.expect(pin.retire(0, 1, 8, renewed));
    try std.testing.expect(pin.retire(1, 1, 8, renewed));
    try std.testing.expect(!pin.retire(0, 1, 7, renewed));
    try std.testing.expect(!pin.retire(0, 1, 9, renewed));
    try std.testing.expect(!pin.retire(0, 2, 8, renewed));
    for (0..7) |i| {
        var wrong = renewed;
        wrong[i] += 1;
        try std.testing.expect(!pin.retire(0, 1, 8, wrong));
    }
}

test "consumed diagnostic retires both schedulers while ordinary Quit can relaunch" {
    for ([_]u64{ 1, 2 }) |epoch| {
        try std.testing.expectEqual(epoch == 1, canRelaunch(epoch, 0));
        try std.testing.expect(!canRelaunch(epoch, consumed));
    }
}

test "only consumed diagnostics finish through an outstanding image loan" {
    try std.testing.expect(successfulReturn(false, true, false, 0));
    try std.testing.expect(!successfulReturn(false, false, true, 0));
    try std.testing.expect(!successfulReturn(false, false, true, consumed));
    try std.testing.expect(!successfulReturn(true, false, true, 0));
    try std.testing.expect(successfulReturn(true, false, true, consumed));
    try std.testing.expect(successfulReturn(true, true, false, consumed));
    try std.testing.expect(!successfulReturn(true, false, false, consumed));
    try std.testing.expect(!successfulReturn(true, true, false, consumed + 1));
}

// A single outcome on the offline supervisor's yield. No string, address,
// or session record crosses the boundary. See visible_restart.rs.
pub const Report = struct {
    emitted: bool = false,

    pub fn line(self: *Report, raw: u64, tick: u64, buffer: *[160]u8) ?[]const u8 {
        const deadline = raw & 0xffff;
        const phase = (raw >> 16) & 15;
        const step = (raw >> 20) & 15;
        const slot = (raw >> 24) & 15;
        const reason = (raw >> 28) & 15;
        const error_number = raw >> 32;
        if (self.emitted or deadline < 1500 or deadline >= 18000 or
            phase == 0 or phase > 7 or step > 7 or slot == 6 or slot > 8 or
            reason > 4 or error_number > 4096 or (phase == 7) != (reason == 4) or
            (reason == 4) != (error_number == 0)) return null;
        self.emitted = true;
        return std.fmt.bufPrint(buffer, "NATIVE restart phase={d} module={d} slot={d} reason={d} start={d} deadline={d} tick={d} status={d}\n", .{
            phase, step, slot, reason, deadline - 1500, deadline, tick, -@as(i64, @intCast(error_number)),
        }) catch unreachable;
    }
};

test "one bounded restart outcome rejects invalid fields before consuming the row" {
    var report = Report{};
    var buf: [160]u8 = undefined;
    const failure: u64 = 0x006e_2076_1388;
    for ([_]u64{ 0, failure | 1 << 60, failure | 8 << 20, failure | 6 << 24, failure | 8 << 28, failure - 5000, failure + 13000 }) |bad|
        try std.testing.expect(report.line(bad, 5000, &buf) == null);
    try std.testing.expectEqualStrings("NATIVE restart phase=6 module=7 slot=0 reason=2 start=3500 deadline=5000 tick=5000 status=-110\n", report.line(failure, 5000, &buf).?);
    try std.testing.expect(report.line(failure, 5001, &buf) == null);
    report = .{};
    try std.testing.expectEqualStrings("NATIVE restart phase=7 module=7 slot=0 reason=4 start=3500 deadline=5000 tick=4999 status=0\n", report.line(0x4077_1388, 4999, &buf).?);
}

// The pinned manager sends only milestone numbers, never XIDs or text.
// Permit gaps so a missing observation cannot suppress the next milestone.
pub const ManagerProgress = struct {
    last: u8 = 0,

    pub fn accept(self: *ManagerProgress, pin: Pin, epoch: u64, generation: u64, sequence: u64, pending: bool, step: u64) bool {
        if (!pin.publishedManager(epoch, generation, sequence, pending) or
            step <= self.last or step > 20) return false;
        self.last = @intCast(step);
        return true;
    }
};

test "manager progress is bounded and follows pinned publication" {
    var progress = ManagerProgress{};
    var pin = Pin{ .valid = true };
    try std.testing.expect(!progress.accept(pin, 1, 1, 1, false, 1));
    pin.used = true;
    try std.testing.expect(!progress.accept(pin, 1, 1, 0, false, 1));
    try std.testing.expect(!progress.accept(pin, 1, 1, 1, true, 1));
    try std.testing.expect(!progress.accept(pin, 1, 2, 1, false, 1));
    try std.testing.expect(!progress.accept(pin, 2, 2, 1, false, 1));
    for ([_]u64{ 0, 21, std.math.maxInt(u64) }) |step|
        try std.testing.expect(!progress.accept(pin, 1, 1, 1, false, step));
    for ([_]u64{ 1, 3, 20 }) |step| {
        try std.testing.expect(progress.accept(pin, 1, 1, 1, false, step));
        try std.testing.expect(!progress.accept(pin, 1, 1, 1, false, step));
        try std.testing.expect(!progress.accept(pin, 1, 1, 1, false, step - 1));
    }
}
