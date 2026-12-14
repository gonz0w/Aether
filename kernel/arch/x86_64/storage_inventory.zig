// SPDX-License-Identifier: BSD-2-Clause
//! Private, single-core QEMU observation. The launch owner binds each file
//! to a PCI address. Nothing here programs a BAR or touches a block queue.
const std = @import("std");

pub const size = 112;
pub const Snapshot = [size]u8;
const name = "opt/org.aether/storage";

// Only the fw_cfg selector and PCI configuration address are written.
fn selectFile(selector: u16) void {
    asm volatile ("outw %[v], %[p]"
        :
        : [v] "{ax}" (selector),
          [p] "{dx}" (@as(u16, 0x510)),
    );
}

fn readBytes(bytes: []u8) void {
    for (bytes) |*b| b.* = asm volatile ("inb %[p], %[v]"
        : [v] "={al}" (-> u8),
        : [p] "{dx}" (@as(u16, 0x511)),
    );
}

fn config(function: u32, offset: u8) u32 {
    asm volatile ("outl %[v], %[p]"
        :
        : [v] "{eax}" (0x80000000 | (function << 8) | offset),
          [p] "{dx}" (@as(u16, 0xcf8)),
    );
    return asm volatile ("inl %[p], %[v]"
        : [v] "={eax}" (-> u32),
        : [p] "{dx}" (@as(u16, 0xcfc)),
    );
}

fn readFile(comptime path: []const u8, bytes: []u8) bool {
    selectFile(0x19);
    var count_bytes: [4]u8 = undefined;
    readBytes(&count_bytes);
    const count = std.mem.readInt(u32, &count_bytes, .big);
    if (count > 256) return false;
    var selector: ?u16 = null;
    for (0..count) |_| {
        var entry: [64]u8 = undefined;
        readBytes(&entry);
        if (!std.mem.eql(u8, std.mem.sliceTo(entry[8..], 0), path)) continue;
        const key = std.mem.readInt(u16, entry[4..6], .big);
        if (selector != null or std.mem.readInt(u32, entry[0..4], .big) != bytes.len or
            key < 0x20 or key >= 0x4000 or entry[6] != 0 or entry[7] != 0) return false;
        selector = key;
    }
    selectFile(selector orelse return false);
    readBytes(bytes);
    return true;
}

fn file(comptime path: []const u8, comptime length: usize) ?[length]u8 {
    var bytes: [length]u8 = undefined;
    return if (readFile(path, &bytes)) bytes else null;
}

pub fn metadataIds() ?[48]u8 {
    return file("opt/org.aether/gpt", 48);
}

pub fn metadataApproval(bytes: *[2728]u8) bool {
    return readFile("opt/org.aether/claim", bytes);
}

pub fn rootApproval(bytes: *[2728]u8) bool {
    return readFile("opt/org.aether/roots", bytes);
}

pub fn approval() ?[144]u8 {
    return file("opt/org.aether/claim", 144);
}

pub const Devices = struct {
    bars: [2]u32,
    command: [2]u32,
};

fn devices() ?Devices {
    var observed: Devices = undefined;
    var found: usize = 0;
    for (0..256) |index| {
        const function: u32 = @intCast(index);
        if (config(function, 0) != 0x10011af4) continue;
        if (found >= 2 or index != (5 + found) * 8) return null;
        const bar = config(function, 0x10);
        if (bar & 3 != 1 or bar <= 1 or bar > 0xffff) return null;
        observed.bars[found] = bar;
        observed.command[found] = config(function, 4);
        found += 1;
    }
    if (found != 2 or observed.bars[0] == observed.bars[1]) return null;
    return observed;
}

fn consistent(a: Devices, first: *const Snapshot, b: Devices, second: *const Snapshot) bool {
    return std.meta.eql(a, b) and std.mem.eql(u8, first, second) and
        std.mem.eql(u8, first[0..8], "AEINV001") and first[40] == 0 and
        first[72] == 5 and first[104] == 6;
}

pub const Observation = struct {
    snapshot: Snapshot,
    pci: Devices,
};

pub fn read() ?Observation {
    const a = devices() orelse return null;
    const first = file(name, size) orelse return null;
    const second = file(name, size) orelse return null;
    const b = devices() orelse return null;
    if (!consistent(a, &first, b, &second)) return null;
    return .{ .snapshot = first, .pci = a };
}

test "inventory rejects a moved slot or changed configuration or generation" {
    var raw: Snapshot = @splat(0);
    @memcpy(raw[0..8], "AEINV001");
    raw[8] = 1;
    raw[72] = 5;
    raw[104] = 6;
    const old: Devices = .{ .bars = .{ 0x6001, 0x6041 }, .command = .{ 1, 1 } };
    try std.testing.expect(consistent(old, &raw, old, &raw));
    var changed = old;
    changed.bars[0] = 0x6081;
    try std.testing.expect(!consistent(old, &raw, changed, &raw));
    var next = raw;
    next[8] = 2;
    try std.testing.expect(!consistent(old, &raw, old, &next));
    raw[72] = 6;
    try std.testing.expect(!consistent(old, &raw, old, &raw));
}
