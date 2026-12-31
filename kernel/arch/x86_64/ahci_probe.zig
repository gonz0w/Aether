// SPDX-License-Identifier: BSD-2-Clause
//! Private Q35 boot probe. No controller writes, commands or DMA.

const std = @import("std");

test "only the configured Q35 AHCI window outside boot memory is admitted" {
    const Entry = struct { base: u64, length: u64 };
    const clear = [_]Entry{.{ .base = 0, .length = 256 << 20 }};
    const bar = 0xc1000000;
    try std.testing.expect(validWindow(bar, &clear));
    for ([_]u32{ 0, 0x100000, 0x80000001, bar + 4, bar + 8, bar + 512, 0xe0000000, 0xfee00000, 0xffffffff }) |bad|
        try std.testing.expect(!validWindow(bad, &clear));
    const overlap = [_]Entry{.{ .base = bar + 4095, .length = 1 }};
    try std.testing.expect(!validWindow(bar, &overlap));
    const overflow = [_]Entry{.{ .base = std.math.maxInt(u64), .length = 2 }};
    try std.testing.expect(!validWindow(bar, &overflow));
}

test "stable link mask excludes empty ports and refuses uncertain states" {
    const Fake = struct {
        pi: u32 = 0x3f,
        status: u32 = 0x113,
        changed: bool = false,
        reads: usize = 0,

        fn load(self: *@This(), offset: usize) u32 {
            if (offset == 0xc) return self.pi;
            std.debug.assert(offset >= 0x128 and offset <= 0x3a8 and (offset - 0x128) % 128 == 0);
            if (offset != 0x228) return 0;
            self.reads += 1;
            return if (self.changed and self.reads > 1) 0 else self.status;
        }
    };
    var device: Fake = .{};
    try std.testing.expectEqual(@as(?u8, 4), links(&device));
    device = .{ .status = 0 };
    try std.testing.expectEqual(@as(?u8, 0), links(&device));
    for ([_]u32{ 1, 3, 0x103, 0x213, 0xffffffff }) |bad| {
        device = .{ .status = bad };
        try std.testing.expectEqual(@as(?u8, null), links(&device));
    }
    device = .{ .changed = true };
    try std.testing.expectEqual(@as(?u8, null), links(&device));
    device = .{ .pi = 0xffffffff };
    try std.testing.expectEqual(@as(?u8, null), links(&device));
    try std.testing.expectEqual(0, device.reads);
}

fn validWindow(bar: u32, entries: anytype) bool {
    // The fixed 256 MiB Q35 guest assigns BAR5 in the low PCI hole.
    // Exclude ECAM, firmware, APIC and every described boot memory range.
    if (bar < 0x80000000 or bar >= 0xe0000000 or bar & 4095 != 0) return false;
    for (entries) |entry| {
        const end = std.math.add(u64, entry.base, entry.length) catch return false;
        if (entry.base < @as(u64, bar) + 4096 and end > bar) return false;
    }
    return true;
}

fn links(device: anytype) ?u8 {
    // Q35 ICH9 implements exactly six ports. Sample only PI and PxSSTS.
    if (device.load(0x0c) != 0x3f) return null;
    var mask: u8 = 0;
    for (0..6) |port| {
        const offset = 0x128 + port * 0x80;
        const status = device.load(offset);
        if (device.load(offset) != status) return null;
        if (status == 0) continue;
        const speed = (status >> 4) & 15;
        if (status & 0xf0f != 0x103 or speed < 1 or speed > 3) return null;
        mask |= @as(u8, 1) << @intCast(port);
    }
    return if (device.load(0x0c) == 0x3f) mask else null;
}

const Page = [512]u64;
var tables: [4]Page align(4096) = @splat(@splat(0));
const Registers = struct {
    fn load(_: @This(), offset: usize) u32 {
        const reg: *const volatile u32 = @ptrFromInt(0x400000 + offset);
        return reg.*;
    }
};

fn msr(index: u32) u32 {
    return asm volatile ("rdmsr"
        : [lo] "={eax}" (-> u32),
        : [i] "{ecx}" (index),
        : .{ .edx = true });
}

fn switchRoot(root: u64) void {
    asm volatile ("mov %[v], %%cr3"
        :
        : [v] "r" (root),
        : .{ .memory = true });
}

// Single BSP before user mappings. Keep the inherited higher half and
// install one non-global, supervisor-only, read-only UC/NX leaf temporarily.
pub fn observe(comptime config: anytype, entries: anytype, hhdm: u64, physical: u64, virtual: u64) ?u8 {
    const bdf = 0xfa;
    if (config(bdf, 0) != 0x29228086 or config(bdf, 8) >> 8 != 0x010601 or
        config(bdf, 4) & 2 == 0) return null;
    const bar = config(bdf, 0x24);
    if (!validWindow(bar, entries)) return null;
    const cr4 = asm volatile ("mov %%cr4, %[v]"
        : [v] "=r" (-> u64),
    );
    // Four levels, no PCID, NX enabled, PAT entry 3 is UC.
    if (cr4 & 0x21000 != 0 or msr(0xc0000080) & 0x800 == 0 or msr(0x277) >> 24 != 0) return null;
    const saved = asm volatile ("mov %%cr3, %[v]"
        : [v] "=r" (-> u64),
    );
    const inherited: *const Page = @ptrFromInt(hhdm + (saved & 0x000ffffffffff000));
    if (inherited[0] & 1 != 0) return null;
    const base = physical + (@intFromPtr(&tables) - virtual);
    for (256..512) |i| tables[0][i] = inherited[i] & ~@as(u64, 4);
    tables[0][0] = (base + 4096) | 1;
    tables[1][0] = (base + 8192) | 1;
    tables[2][2] = (base + 12288) | 1;
    tables[3][0] = @as(u64, bar) | 0x8000000000000019;
    switchRoot(base);
    defer switchRoot(saved);
    return links(Registers{});
}
