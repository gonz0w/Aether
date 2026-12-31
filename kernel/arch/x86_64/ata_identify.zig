// SPDX-License-Identifier: BSD-2-Clause
//! Single-use Q35 port 2 probe. The kernel retains this page until VM exit.
const std = @import("std");

pub const Identity = struct { serial: [9]u8, sectors: u64 };
const Page = [1024]u32;
var reserved: Page align(4096) = @splat(0);
const fis = 1024;
const table = 1280;
const data = 2048;

const Command = enum { identify, read_sector };
const lba = 2048;

fn prepare(page: *Page, base: u32, comptime command: Command) void {
    page.* = @splat(0);
    page[0] = (1 << 16) | 5; // One PRD, device to host, five DWORD FIS.
    page[2] = base + table;
    // Register H2D FIS. Only these two fixed device-to-host transfers exist.
    switch (command) {
        .identify => page[table / 4] = 0x00ec8027,
        .read_sector => {
            page[table / 4] = 0x00258027; // READ DMA EXT
            page[table / 4 + 1] = 0x40000000 | lba;
            page[table / 4 + 3] = 1;
        },
    }
    page[(table + 128) / 4] = base + data;
    page[(table + 128) / 4 + 3] = 511;
}

fn decode(words: *const [256]u16) ?Identity {
    // Admit only the fixed, complete QEMU ATA response with LBA48 and
    // default 512-byte logical sectors. Check both size representations.
    if (words[0] == 0 or words[0] & 0x8004 != 0 or words[49] & 0x200 == 0 or
        words[83] & 0xc400 != 0x4400 or words[86] & 0x400 == 0 or
        (words[106] != 0 and words[106] != 0x6000 and words[106] != 0x4000)) return null;
    const sectors = std.mem.readInt(u64, std.mem.asBytes(words[100..104]), .little);
    if (sectors != 131072 or words[60] != 0 or words[61] != 2) return null;
    var serial: [20]u8 = undefined;
    for (words[10..20], 0..) |word, i| std.mem.writeInt(u16, serial[2 * i ..][0..2], word, .big);
    if (!std.mem.eql(u8, &serial, "AETHER664           ")) return null;
    return .{ .serial = serial[0..9].*, .sectors = sectors };
}

const cmd = 0x218;
const ci = 0x238;
const tfd = 0x220;
const status = 0x210;
const serr = 0x230;

fn waitClear(regs: anytype, offset: usize, mask: u32, limit: usize) bool {
    for (0..limit) |_| if (regs.load(offset) & mask == 0) return true;
    return false;
}

fn stop(regs: anytype, limit: usize) bool {
    regs.store(cmd, regs.load(cmd) & ~@as(u32, 1));
    if (!waitClear(regs, cmd, 0x8001, limit)) return false;
    regs.store(cmd, regs.load(cmd) & ~@as(u32, 0x10));
    return waitClear(regs, cmd, 0xc011, limit);
}

fn idle(regs: anytype) bool {
    return regs.load(ci) == 0 and regs.load(0x234) == 0 and regs.load(tfd) & 0xa9 == 0;
}

fn transfer(regs: anytype, page: *Page, base: u32, limit: usize, comptime command: Command) ?*[512]u8 {
    if (regs.load(4) & 0x80000001 != 0x80000000 or !idle(regs)) return null;
    regs.store(0x214, 0); // Poll with port interrupts masked.
    if (!stop(regs, limit) or !idle(regs)) return null;
    prepare(page, base, command);
    regs.barrier();
    regs.store(0x200, base);
    regs.store(0x204, 0);
    regs.store(0x208, base + fis);
    regs.store(0x20c, 0);
    regs.store(serr, regs.load(serr));
    regs.store(status, regs.load(status));
    regs.store(cmd, regs.load(cmd) | 0x10);
    if (regs.load(cmd) & 0x4010 != 0x4010 or !idle(regs) or
        regs.load(0x224) != 0x101 or regs.load(0x228) & 0xf0f != 0x103)
    {
        _ = stop(regs, limit);
        return null;
    }
    regs.store(cmd, regs.load(cmd) | 1);
    if (regs.load(cmd) & 0xc011 != 0xc011) {
        _ = stop(regs, limit);
        return null;
    }
    regs.store(ci, 1);
    const complete = waitClear(regs, ci, 0xffffffff, limit);
    if (!stop(regs, limit) or !complete or !idle(regs) or
        regs.load(status) & 0xfd800000 != 0 or regs.load(serr) != 0) return null;
    regs.barrier();
    if (page[1] != 512) return null;
    return @ptrCast(&page[data / 4]);
}

fn issue(regs: anytype, page: *Page, base: u32, limit: usize, comptime read_sector: bool) ?Identity {
    const response = transfer(regs, page, base, limit, .identify) orelse return null;
    const words: *const [256]u16 = @ptrCast(@alignCast(response));
    const disk = decode(words) orelse return null;
    if (read_sector) {
        if (words[49] & 0x100 == 0 or lba >= disk.sectors) return null;
        // The identity is copied out. Both engines stopped before page reuse.
        const sector = transfer(regs, page, base, limit, .read_sector) orelse return null;
        for (sector, 0..) |byte, i| if (byte != 1 + i % 251) return null;
    }
    return disk;
}

pub fn run(regs: anytype, physical: u64, virtual: u64, comptime read_sector: bool) ?Identity {
    const base = physical + (@intFromPtr(&reserved) - virtual);
    if (base == 0 or base > 0xfffff000 or base & 4095 != 0) return null;
    return issue(regs, &reserved, @intCast(base), 100000, read_sector);
}

fn fixture() [256]u16 {
    var words = [_]u16{0} ** 256;
    words[0] = 0x40;
    words[49] = 0x300;
    words[83] = 0x7400;
    words[86] = 0x3400;
    words[61] = 2;
    words[101] = 2;
    @memcpy(words[10..20], &[_]u16{ 0x4145, 0x5448, 0x4552, 0x3636, 0x3420, 0x2020, 0x2020, 0x2020, 0x2020, 0x2020 });
    return words;
}

test "reject packet, incomplete, stale serial, sector geometry and inconsistent LBA counts" {
    for ([_][2]u16{
        .{ 0, 0x8000 }, .{ 0, 0x44 },   .{ 10, 0x4541 }, .{ 19, 0x2021 },
        .{ 49, 0 },     .{ 83, 0x400 }, .{ 86, 0 },      .{ 106, 0x5000 },
        .{ 60, 1 },     .{ 61, 1 },     .{ 100, 1 },     .{ 101, 0 },
        .{ 103, 1 },
    }) |bad| {
        var words = fixture();
        words[bad[0]] = bad[1];
        try std.testing.expect(decode(&words) == null);
    }
}

const Fake = struct {
    page: *Page,
    control: u32 = 0xc011,
    issued: usize = 0,
    writes: usize = 0,
    fault: enum {
        none,
        busy,
        queued,
        pending,
        reset,
        changed,
        stuck,
        short,
        task_error,
        host_error,
        link_error,
        running,
        fis_running,
        bad_identity,
        no_dma,
        corrupt,
        short_read,
        read_timeout,
        read_running,
    } = .none,

    fn barrier(_: *@This()) void {}

    fn load(self: *@This(), offset: usize) u32 {
        return switch (offset) {
            4 => if (self.fault == .reset) 0x80000001 else 0x80000000,
            0x224 => if (self.fault == .changed) 0xeb140101 else 0x101,
            0x228 => 0x113,
            0x234 => @intFromBool(self.fault == .queued),
            cmd => self.control,
            ci => @intFromBool(self.fault == .pending or (self.fault == .stuck and self.issued != 0) or
                (self.fault == .read_timeout and self.issued == 2)),
            tfd => if (self.fault == .busy) 0x80 else @intFromBool(self.fault == .task_error and self.issued != 0),
            status => if (self.fault == .host_error and self.issued != 0) 1 << 29 else 0,
            serr => @intFromBool(self.fault == .link_error and self.issued != 0),
            else => unreachable,
        };
    }

    fn store(self: *@This(), offset: usize, value: u32) void {
        self.writes += 1;
        switch (offset) {
            0x200 => std.debug.assert(value == 0x100000 and self.control == 0),
            0x208 => std.debug.assert(value == 0x100400 and self.control == 0),
            0x204, 0x20c, 0x214, serr, status => std.debug.assert(value == 0),
            cmd => {
                if (self.fault == .read_running and self.issued == 2) return;
                if (self.fault == .running and self.issued != 0) return;
                if (self.fault == .fis_running and self.issued != 0 and value & 0x10 == 0) return;
                self.control = value & 0x11;
                if (value & 1 != 0) self.control |= 0x8000;
                if (value & 16 != 0) self.control |= 0x4000;
            },
            ci => {
                std.debug.assert(self.control == 0xc011 and value == 1);
                self.issued += 1;
                self.page[1] = if (self.fault == .short) 510 else 512;
                const response: *[256]u16 = @ptrCast(&self.page[data / 4]);
                if (self.issued == 1) {
                    std.debug.assert(self.page[320] == 0xec8027);
                    response.* = fixture();
                    if (self.fault == .bad_identity) response[10] = 0;
                    if (self.fault == .no_dma) response[49] = 0x200;
                } else {
                    std.debug.assert(self.issued == 2 and self.page[320] == 0x258027);
                    const bytes = std.mem.asBytes(response);
                    for (bytes, 0..) |*byte, i| {
                        std.debug.assert(byte.* == 0);
                        byte.* = @intCast(1 + i % 251);
                    }
                    if (self.fault == .corrupt) bytes[511] ^= 1;
                    if (self.fault == .short_read) self.page[1] = 511;
                }
            },
            else => unreachable,
        }
    }
};

test "one non-write slot uses a single in-page PRD and stops before returning identity" {
    var page: Page = undefined;
    var regs = Fake{ .page = &page };
    const disk = issue(&regs, &page, 0x100000, 3, false).?;
    try std.testing.expectEqualStrings("AETHER664", &disk.serial);
    try std.testing.expectEqual(131072, disk.sectors);
    try std.testing.expectEqual(1, regs.issued);
    try std.testing.expectEqual(0, regs.control);
    for (page[0..512], 0..) |word, index| {
        const expected: u32 = switch (index) {
            0 => 0x10005,
            1 => 512,
            2 => 0x100500,
            320 => 0xec8027,
            352 => 0x100800,
            355 => 511,
            else => 0,
        };
        try std.testing.expectEqual(expected, word);
    }
}

test "no replay or result on busy, timeout, partial transfer, device error or failed stop" {
    var page: Page = undefined;
    inline for (.{ .busy, .queued, .pending, .reset }) |fault| {
        var blocked = Fake{ .page = &page, .fault = fault };
        try std.testing.expect(issue(&blocked, &page, 0x100000, 3, false) == null);
        try std.testing.expectEqual(0, blocked.writes);
    }
    var regs = Fake{ .page = &page, .fault = .changed };
    try std.testing.expect(issue(&regs, &page, 0x100000, 3, false) == null);
    try std.testing.expectEqual(0, regs.issued);
    try std.testing.expectEqual(0, regs.control);
    inline for (.{ .stuck, .short, .task_error, .host_error, .link_error, .running, .fis_running }) |fault| {
        regs = .{ .page = &page, .fault = fault };
        try std.testing.expect(issue(&regs, &page, 0x100000, 3, false) == null);
        try std.testing.expectEqual(1, regs.issued);
        if (fault != .running and fault != .fis_running) try std.testing.expectEqual(0, regs.control);
    }
}

test "only a completed DMA-capable identity admits one fixed sector read" {
    var page: Page = undefined;
    var regs = Fake{ .page = &page };
    const disk = issue(&regs, &page, 0x100000, 3, true).?;
    try std.testing.expectEqualStrings("AETHER664", &disk.serial);
    try std.testing.expectEqual(2, regs.issued);
    try std.testing.expectEqual(0, regs.control);
    try std.testing.expectEqual(0x10005, page[0]);
    try std.testing.expectEqualSlices(u32, &.{ 0x258027, 0x40000800, 0, 1, 0 }, page[320..325]);
    try std.testing.expectEqualSlices(u32, &.{ 0x100800, 0, 0, 511 }, page[352..356]);
    inline for (.{ .bad_identity, .no_dma, .short, .running, .task_error }) |fault| {
        regs = .{ .page = &page, .fault = fault };
        try std.testing.expect(issue(&regs, &page, 0x100000, 3, true) == null);
        try std.testing.expectEqual(1, regs.issued);
    }
    inline for (.{ .corrupt, .short_read, .read_timeout, .read_running }) |fault| {
        regs = .{ .page = &page, .fault = fault };
        try std.testing.expect(issue(&regs, &page, 0x100000, 3, true) == null);
        try std.testing.expectEqual(2, regs.issued);
        if (fault != .read_running) try std.testing.expectEqual(0, regs.control);
    }
}
