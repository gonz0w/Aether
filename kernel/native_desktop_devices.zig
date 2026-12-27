// SPDX-License-Identifier: BSD-2-Clause
//! Installed visible seat framebuffer and polled PS/2 input.
//! The kernel assigns slot 8 and its session token. Callers pass the actual
//! generation and liveness. These helpers never perform application port I/O.
//! Focused host command: zig test kernel/native_desktop_devices.zig
const std = @import("std");
const grants = @import("display_grant.zig");
const limine = @import("limine.zig");
const Layout = @import("framebuffer.zig").Layout;
pub const address = grants.base;
pub const operation = 0x28016;
pub const seat_slot: usize = 8;
pub const token: u64 = seatToken(1);
pub fn seatToken(generation: u64) u64 {
    return 0xd001000000000000 | generation;
}
pub const bytes = 800 * 600 * 4;
pub const flags: u64 = 0x1f | (@as(u64, 1) << 63); // present,user,RW,UC,NX
pub const Error = error{ InvalidLayout, InvalidMemory, Timeout, Controller };
pub fn capture(fb: limine.Framebuffer, hhdm: u64, map: *const limine.MemoryResponse) !grants.Grant {
    const layout = try Layout.validate(fb);
    if (layout.width != 800 or layout.height != 600 or layout.stride != 800 or layout.red != 16 or layout.green != 8 or layout.blue != 0 or fb.pitch != 3200) return error.InvalidLayout;
    const virtual = @intFromPtr(fb.address.?);
    if (virtual < hhdm) return error.InvalidMemory;
    const grant = try grants.Grant.init(virtual - hhdm, bytes);
    const rounded_end = grant.physical + grant.pages * 4096;
    var found = false;
    if (map.count == 0 or map.count > @import("boot_backing.zig").entry_limit) return error.InvalidMemory;
    const entries = map.entries orelse return error.InvalidMemory;
    for (entries[0..@intCast(map.count)]) |entry| {
        const end = std.math.add(u64, entry.base, entry.length) catch return error.InvalidMemory;
        // Limine reports the exact pixel span (not its page rounding).
        // Match display.capture and reject other ownership even in page padding.
        if (entry.kind == 7 and grant.physical >= entry.base and grant.physical + bytes <= end) found = true;
        if (entry.kind != 7 and entry.base < rounded_end and end > grant.physical) return error.InvalidMemory;
    }
    if (!found) return error.InvalidMemory;
    try grant.require(grants.root, true);
    return grant;
}
/// Build a complete immutable mapping plan before publication. Device frames
/// never enter the anonymous backing ledger or consume its zeroing path.
pub fn mapping(grant: grants.Grant, occupied: bool, plan: *[512]u64) !void {
    try grant.require(grants.root, true);
    const checked = try grants.Grant.init(grant.physical, grant.bytes);
    if (occupied or grant.bytes != bytes or grant.pages != checked.pages or grant.pages > 512) return error.InvalidMemory;
    // Avoid a page-sized temporary on the interrupt stack. This private
    // table remains unpublished until every guard has succeeded.
    for (plan) |entry| if (entry != 0) return error.InvalidMemory;
    for (0..grant.pages) |i| plan[i] = grant.physical + i * 4096 | flags;
}
/// This scalar is valid only with the selected kernel's admitted seat state.
/// The kernel removes liveness before revoking its framebuffer and input grant.
pub fn authorized(slot: usize, generation: u64, live: bool, supplied: u64) bool {
    return slot == seat_slot and generation >= 1 and generation <= 2 and live and supplied == seatToken(generation);
}

pub fn tagged(status: u8, value: u8) Error!i64 {
    if (status & 1 == 0) return -11;
    if (status & 0xc0 != 0) return error.Controller;
    return @as(i64, if (status & 0x20 != 0) @as(u16, 0x200) else @as(u16, 0x100)) | value;
}
pub fn read(io: anytype) Error!i64 {
    const status = io.input(0x64);
    if (status & 1 == 0) return -11;
    return tagged(status, io.input(0x60));
}
fn ready(io: anytype) Error!void {
    for (0..10000) |_| {
        if (io.input(0x64) & 2 == 0) return;
    }
    return error.Timeout;
}
fn command(io: anytype, value: u8) Error!void {
    try ready(io);
    io.output(0x64, value);
}
fn data(io: anytype, value: u8) Error!void {
    try ready(io);
    io.output(0x60, value);
}
fn response(io: anytype, mouse: bool) Error!u8 {
    for (0..10000) |_| {
        const status = io.input(0x64);
        if (status & 1 == 0) continue;
        const value = io.input(0x60);
        if (status & 0xc0 != 0 or (status & 0x20 != 0) != mouse) return error.Controller;
        return value;
    }
    return error.Timeout;
}
pub const Drain = struct { disabled: u8, enabled: u8 };

fn drain(io: anytype, limit: u8) Error!u8 {
    for (0..limit) |count| {
        if (io.input(0x64) & 1 == 0) return @intCast(count);
        _ = io.input(0x60);
    }
    return error.Controller;
}

/// Bounded controller setup is kernel-owned. The delegated operation only reads.
pub fn initialize(io: anytype) Error!Drain {
    try command(io, 0xad);
    try command(io, 0xa7);
    const disabled = try drain(io, 64);
    try command(io, 0x20);
    const config = try response(io, false);
    // Polling only, both ports enabled, keyboard set2 -> translated set1.
    try command(io, 0x60);
    try data(io, (config | 0x40) & ~@as(u8, 0x33));
    try command(io, 0xae);
    try command(io, 0xa8);
    // Disabled ports can hide pending bytes behind the latched output.
    // Drain again before sending any device command. A keyboard reply
    // can otherwise jump ahead of a break byte that then masks an AUX ACK.
    const enabled = try drain(io, 64 - disabled);
    try data(io, 0xf4);
    if (try response(io, false) != 0xfa) return error.Controller;
    try command(io, 0xd4);
    try data(io, 0xf6);
    if (try response(io, true) != 0xfa) return error.Controller;
    try command(io, 0xd4);
    try data(io, 0xf4);
    if (try response(io, true) != 0xfa) return error.Controller;
    return .{ .disabled = disabled, .enabled = enabled };
}
test "only the live installed seat may use its current device token" {
    try std.testing.expect(authorized(8, 1, true, token));
    for (0..128) |slot| {
        if (slot != 8) try std.testing.expect(!authorized(slot, 1, true, token));
    }
    try std.testing.expect(!authorized(std.math.maxInt(usize), 1, true, token));
    for ([_]u64{ 0, 2, 8, std.math.maxInt(u64) }) |generation|
        try std.testing.expect(!authorized(8, generation, true, token));
    try std.testing.expect(!authorized(8, 1, false, token));
    for ([_]u64{ 0, 0xd001000000000000, 0xd001000000000002, std.math.maxInt(u64) }) |supplied|
        try std.testing.expect(!authorized(8, 1, true, supplied));
}

test "a replacement seat rejects the retired device token" {
    try std.testing.expectEqual(@as(u64, 0xd001000000000002), seatToken(2));
    try std.testing.expect(authorized(8, 2, true, 0xd001000000000002));
    try std.testing.expect(!authorized(8, 2, true, token));
    try std.testing.expect(!authorized(8, 1, true, 0xd001000000000002));
    try std.testing.expect(!authorized(8, 2, false, 0xd001000000000002));
    try std.testing.expect(!authorized(8, 3, true, 0xd001000000000003));
}

test "polled input preserves source tags and refuses controller faults" {
    try std.testing.expectEqual(@as(i64, 0x11c), try tagged(1, 0x1c));
    try std.testing.expectEqual(@as(i64, 0x208), try tagged(0x21, 8));
    try std.testing.expectEqual(@as(i64, -11), try tagged(0, 0));
    try std.testing.expectError(error.Controller, tagged(0x81, 1));
    try std.testing.expectError(error.Controller, tagged(0x41, 1));
    const Busy = struct {
        pub fn input(_: *@This(), _: u16) u8 {
            return 2;
        }
        pub fn output(_: *@This(), _: u16, _: u8) void {
            unreachable;
        }
    };
    var busy = Busy{};
    try std.testing.expectError(error.Timeout, initialize(&busy));
}

test "framebuffer exact memory type, extent and alignment" {
    var fb = limine.Framebuffer{ .address = @ptrFromInt(0x80000000), .width = 800, .height = 600, .pitch = 3200, .bpp = 32, .memory_model = 1, .red_mask_size = 8, .red_mask_shift = 16, .green_mask_size = 8, .green_mask_shift = 8, .blue_mask_size = 8, .blue_mask_shift = 0 };
    var entry = limine.MemoryEntry{ .base = 0x80000000, .length = bytes, .kind = 7 };
    const overlap = limine.MemoryEntry{ .base = entry.base + bytes, .length = 1, .kind = 1 };
    var list = [_]*const limine.MemoryEntry{ &entry, &overlap };
    var map = limine.MemoryResponse{ .revision = 0, .count = 1, .entries = &list };
    const grant = try capture(fb, 0, &map);
    try std.testing.expectEqual(469, grant.pages);
    map.count = 0;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    map.count = @import("boot_backing.zig").entry_limit + 1;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    map.count = 1;
    map.entries = null;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    map.entries = &list;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0x90000000, &map));
    entry.length = std.math.maxInt(u64);
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    entry.length = bytes;
    map.count = 2;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    map.count = 1;
    entry.kind = 0;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    entry.kind = 7;
    entry.length -= 4096;
    try std.testing.expectError(error.InvalidMemory, capture(fb, 0, &map));
    entry.length += 4096;
    fb.width = 801;
    try std.testing.expectError(error.InvalidPitchOrAlignment, capture(fb, 0, &map));
    fb.width = 800;
    fb.pitch = 3204;
    try std.testing.expectError(error.InvalidLayout, capture(fb, 0, &map));
    fb.pitch = 3200;
    fb.address = @ptrFromInt(0x80000004);
    try std.testing.expectError(error.InvalidSpan, capture(fb, 0, &map));
}
test "controller setup checks ACK and leaves polling ports enabled" {
    const Fake = struct {
        queued: bool = false,
        aux: bool = false,
        value: u8 = 0,
        config_next: bool = false,
        mouse_next: bool = false,
        configured: u8 = 0,
        keyboard: bool = false,
        mouse: bool = false,
        bad: bool = false,
        stale: usize = 0,
        discarded: usize = 0,
        // With the ports disabled the controller can expose one latched
        // make byte and hide its pending break until the mode write.
        pending_break: bool = false,
        ports_open: bool = false,
        breaks: usize = 0,
        wrong_source: bool = false,
        pub fn input(self: *@This(), port: u16) u8 {
            if (self.stale != 0) {
                if (port == 0x64) return 0x21;
                std.debug.assert(port == 0x60);
                self.stale -= 1;
                self.discarded += 1;
                return 0xff;
            }
            // Keyboard command replies take priority over queued keys.
            // A pending keyboard byte in turn takes priority over AUX.
            if (self.pending_break and self.ports_open and (!self.queued or self.aux)) {
                if (port == 0x64) return 1;
                std.debug.assert(port == 0x60);
                self.pending_break = false;
                self.breaks += 1;
                return 0xac;
            }
            if (port == 0x64) return if (self.queued) (if (self.aux) @as(u8, 0x21) else @as(u8, 1)) else 0;
            std.debug.assert(port == 0x60 and self.queued);
            self.queued = false;
            return self.value;
        }
        pub fn output(self: *@This(), port: u16, value: u8) void {
            if (port == 0x64) {
                switch (value) {
                    0xad => self.ports_open = false,
                    0x20 => {
                        self.queued = true;
                        self.aux = false;
                        self.value = 0x33;
                    },
                    0x60 => self.config_next = true,
                    0xd4 => self.mouse_next = true,
                    else => {},
                }
                return;
            }
            if (self.config_next) {
                self.configured = value;
                self.ports_open = value & 0x30 == 0;
                self.config_next = false;
                return;
            }
            self.aux = self.mouse_next != self.wrong_source;
            self.mouse_next = false;
            self.queued = true;
            self.value = if (self.bad) 0xfe else 0xfa;
            if (value == 0xf4) {
                if (self.aux) self.mouse = true else self.keyboard = true;
            }
        }
    };
    var good = Fake{};
    _ = try initialize(&good);
    try std.testing.expect(good.keyboard and good.mouse and good.configured & 0x33 == 0 and good.configured & 0x40 != 0);
    good.queued = true;
    good.aux = true;
    good.value = 0x80;
    try std.testing.expectEqual(@as(i64, 0x280), try read(&good));
    try std.testing.expectEqual(@as(i64, -11), try read(&good));
    var bad = Fake{ .bad = true };
    try std.testing.expectError(error.Controller, initialize(&bad));
    // Input accumulated after the previous seat stopped must not enter the
    // new seat's fresh software ring or PS/2 decoder.
    var queued = Fake{ .queued = true, .value = 0x2c, .pending_break = true };
    const counts = try initialize(&queued);
    try std.testing.expectEqual(Drain{ .disabled = 1, .enabled = 1 }, counts);
    try std.testing.expectEqual(@as(usize, 1), queued.breaks);
    try std.testing.expectEqual(@as(i64, -11), try read(&queued));
    var wrong = Fake{ .wrong_source = true };
    try std.testing.expectError(error.Controller, initialize(&wrong));
    var flooded = Fake{ .stale = 64 };
    try std.testing.expectError(error.Controller, initialize(&flooded));
    var split_flood = Fake{ .stale = 63, .pending_break = true };
    try std.testing.expectError(error.Controller, initialize(&split_flood));
    good.stale = 63;
    _ = try initialize(&good);
    try std.testing.expectEqual(@as(usize, 63), good.discarded);
    try std.testing.expectEqual(@as(i64, -11), try read(&good));
}

test "mapping plan refuses collision and invalid span before publication" {
    var grant = try grants.Grant.init(0x80000000, bytes);
    var plan = [_]u64{0} ** 512;
    try mapping(grant, false, &plan);
    try std.testing.expectError(error.InvalidMemory, mapping(grant, false, &plan));
    try std.testing.expectEqual(0x80000000 | flags, plan[0]);
    try std.testing.expectEqual(0x80000000 + 468 * 4096 | flags, plan[468]);
    try std.testing.expect(std.mem.allEqual(u64, plan[469..], 0));
    @memset(&plan, 0);
    try std.testing.expectError(error.InvalidMemory, mapping(grant, true, &plan));
    try std.testing.expect(std.mem.allEqual(u64, &plan, 0));
    plan[511] = 1;
    try std.testing.expectError(error.InvalidMemory, mapping(grant, false, &plan));
    try std.testing.expect(std.mem.allEqual(u64, plan[0..511], 0));
    try std.testing.expectEqual(@as(u64, 1), plan[511]);
    plan[511] = 0;
    grant.bytes -= 4;
    try std.testing.expectError(error.InvalidMemory, mapping(grant, false, &plan));
    try std.testing.expect(std.mem.allEqual(u64, &plan, 0));
    grant.bytes += 4;
    grant.map_right = false;
    try std.testing.expectError(error.Denied, mapping(grant, false, &plan));
    grant.map_right = true;
    grant.pages = 513;
    try std.testing.expectError(error.InvalidMemory, mapping(grant, false, &plan));
}

test "controller setup stops on a missing response or unbounded pending input" {
    const Missing = struct {
        pub fn input(_: *@This(), _: u16) u8 {
            return 0;
        }
        pub fn output(_: *@This(), _: u16, _: u8) void {}
    };
    var missing = Missing{};
    try std.testing.expectError(error.Timeout, initialize(&missing));
    const Flood = struct {
        reads: usize = 0,
        pub fn input(self: *@This(), port: u16) u8 {
            if (port == 0x64) return 1;
            std.debug.assert(port == 0x60);
            self.reads += 1;
            return 0;
        }
        pub fn output(_: *@This(), _: u16, _: u8) void {}
    };
    var flood = Flood{};
    try std.testing.expectError(error.Controller, initialize(&flood));
    try std.testing.expectEqual(@as(usize, 64), flood.reads);
}
