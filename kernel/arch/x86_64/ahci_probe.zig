// SPDX-License-Identifier: BSD-2-Clause
//! Private Q35 boot probe. Only the explicit IDENTIFY profile programs a port.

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
        signature: u32 = 0x00000101,
        signature_reads: usize = 0,
        change_signature: bool = false,
        changed: bool = false,
        reads: usize = 0,

        fn load(self: *@This(), offset: usize) u32 {
            if (offset == 0xc) return self.pi;
            if (offset == 0x224) {
                self.signature_reads += 1;
                return if (self.change_signature and self.signature_reads > 1) 0 else self.signature;
            }
            std.debug.assert(offset >= 0x128 and offset <= 0x3a8 and (offset - 0x128) % 128 == 0);
            if (offset != 0x228) return 0;
            self.reads += 1;
            return if (self.changed and self.reads > 1) 0 else self.status;
        }
    };
    var device: Fake = .{};
    try std.testing.expectEqualDeep(Ports{ .active = 4, .ata = 4 }, links(&device).?);
    try std.testing.expectEqual(2, device.signature_reads);
    // Packet device, port multiplier, enclosure bridge and unknown signatures.
    for ([_]u32{ 0xeb140101, 0x96690101, 0xc33c0101, 0, 0xffffffff, 0x10101 }) |sig| {
        device = .{ .signature = sig };
        try std.testing.expectEqualDeep(Ports{ .active = 4, .ata = 0 }, links(&device).?);
    }
    device = .{ .change_signature = true };
    try std.testing.expect(links(&device) == null);
    device = .{ .status = 0 };
    try std.testing.expectEqualDeep(Ports{}, links(&device).?);
    try std.testing.expectEqual(0, device.signature_reads);
    for ([_]u32{ 1, 3, 0x103, 0x213, 0xffffffff }) |bad| {
        device = .{ .status = bad };
        try std.testing.expectEqual(@as(?Ports, null), links(&device));
    }
    device = .{ .changed = true };
    try std.testing.expectEqual(@as(?Ports, null), links(&device));
    device = .{ .pi = 0xffffffff };
    try std.testing.expectEqual(@as(?Ports, null), links(&device));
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

test "mixed ports keep packet links separate from ATA signatures" {
    const Fake = struct {
        fn load(_: @This(), offset: usize) u32 {
            return switch (offset) {
                0x0c => 0x3f,
                0x128, 0x3a8 => 0x133,
                0x124 => 0xeb140101,
                0x3a4 => 0x00000101,
                0x1a8, 0x228, 0x2a8, 0x328 => 0,
                else => unreachable,
            };
        }
    };
    try std.testing.expectEqualDeep(Ports{ .active = 0x21, .ata = 0x20 }, links(Fake{}).?);
}

const identify = @import("ata_identify.zig");
pub const Ports = struct {
    active: u8 = 0,
    ata: u8 = 0,
    identity: ?identify.Identity = null,
};

fn links(device: anytype) ?Ports {
    // Q35 ICH9 implements exactly six ports.
    if (device.load(0x0c) != 0x3f) return null;
    var ports: Ports = .{};
    for (0..6) |port| {
        const offset = 0x128 + port * 0x80;
        const status = device.load(offset);
        if (status == 0) {
            if (device.load(offset) != 0) return null;
            continue;
        }
        const speed = (status >> 4) & 15;
        if (status & 0xf0f != 0x103 or speed < 1 or speed > 3) return null;
        // PxSIG immediately precedes PxSSTS. Bracket both reads with link checks.
        const signature = device.load(offset - 4);
        if (device.load(offset - 4) != signature or device.load(offset) != status) return null;
        const bit = @as(u8, 1) << @intCast(port);
        ports.active |= bit;
        if (signature == 0x00000101) ports.ata |= bit;
    }
    return if (device.load(0x0c) == 0x3f) ports else null;
}

const Page = [512]u64;
var tables: [4]Page align(4096) = @splat(@splat(0));
const Registers = struct {
    pub fn barrier(_: @This()) void {
        asm volatile ("mfence" ::: .{ .memory = true });
    }

    pub fn store(_: @This(), offset: usize, value: u32) void {
        const reg: *volatile u32 = @ptrFromInt(0x400000 + offset);
        reg.* = value;
    }

    pub fn load(_: @This(), offset: usize) u32 {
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
// install one non-global, supervisor-only, UC/NX leaf. Only IDENTIFY needs write access.
pub fn observe(comptime request_identity: bool, comptime sector: bool, comptime config: anytype, entries: anytype, hhdm: u64, physical: u64, virtual: u64) ?Ports {
    const bdf = 0xfa;
    if (config(bdf, 0) != 0x29228086 or config(bdf, 8) >> 8 != 0x010601 or
        config(bdf, 4) & 2 == 0) return null;
    if (request_identity and config(bdf, 4) & 4 == 0) return null;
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
    const flags: u64 = if (request_identity) 3 else 1;
    tables[0][0] = (base + 4096) | flags;
    tables[1][0] = (base + 8192) | flags;
    tables[2][2] = (base + 12288) | flags;
    tables[3][0] = @as(u64, bar) | 0x8000000000000018 | flags;
    switchRoot(base);
    defer switchRoot(saved);
    var ports = links(Registers{}) orelse return null;
    if (request_identity) {
        if (ports.active != 4 or ports.ata != 4) return null;
        ports.identity = identify.run(Registers{}, physical, virtual, sector) orelse return null;
    }
    return ports;
}
