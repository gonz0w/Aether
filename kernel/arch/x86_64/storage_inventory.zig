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

// Controller sightings are not disk inventory or authority to access a device.
const Kind = enum { ahci, nvme };
const Controller = struct { bdf: u16, id: u32, kind: Kind };
const Controllers = struct {
    rows: [16]Controller = undefined,
    count: usize = 0,
    truncated: bool = false,
};

pub fn sataLinks(comptime identify: bool, comptime sector: bool, entries: anytype, hhdm: u64, physical: u64, virtual: u64) ?@import("ahci_probe.zig").Ports {
    if (identify) {
        const marker = file(if (sector) "opt/org.aether/ata-sector" else "opt/org.aether/ata-identify", 8) orelse return null;
        if (!std.mem.eql(u8, &marker, if (sector) "READ2048" else "Q35PORT2")) return null;
    }
    return @import("ahci_probe.zig").observe(identify, sector, config, entries, hhdm, physical, virtual);
}

pub fn controllers() Controllers {
    return discover(config);
}

// Segment zero, rooted at bus zero. Visit each reachable bus once, in
// ascending order, without recursion or reprogramming firmware bus numbers.
fn discover(comptime configuration: anytype) Controllers {
    var result: Controllers = .{};
    var limits: [256]u8 = @splat(0);
    limits[0] = 255;
    for (0..256) |bus| {
        const limit = limits[bus];
        if (limit == 0) continue;
        for (0..32) |slot| {
            var multiple = false;
            for (0..8) |function| {
                if (function != 0 and !multiple) break;
                const bdf: u16 = @intCast(bus << 8 | slot << 3 | function);
                const id = configuration(bdf, 0);
                if (id & 0xffff == 0xffff or id & 0xffff == 0) continue;
                const header: u8 = @truncate(configuration(bdf, 12) >> 16);
                if (function == 0) multiple = header & 0x80 != 0;
                const class = configuration(bdf, 8) >> 8;
                if (header & 0x7f == 1 and class >> 8 == 0x0604) {
                    const buses = configuration(bdf, 24);
                    const secondary: u8 = @truncate(buses >> 8);
                    const last: u8 = @truncate(buses >> 16);
                    if (buses & 0xff == bus and secondary > bus and secondary <= last and
                        last <= limit and limits[secondary] == 0) limits[secondary] = last;
                    continue;
                }
                if (header & 0x7f != 0) continue;
                const kind: Kind = switch (class) {
                    0x010601 => .ahci,
                    0x010802 => .nvme,
                    else => continue,
                };
                if (result.count == result.rows.len) {
                    result.truncated = true;
                    return result;
                }
                result.rows[result.count] = .{ .bdf = bdf, .id = id, .kind = kind };
                result.count += 1;
            }
        }
    }
    return result;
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

pub fn metadataObservation(bytes: *[2728]u8) bool {
    return readFile("opt/org.aether/gpt-observation", bytes);
}

pub fn metadataApproval(bytes: *[2728]u8) bool {
    return readFile("opt/org.aether/claim", bytes);
}

pub fn rootApproval(bytes: *[2728]u8) bool {
    return readFile("opt/org.aether/roots", bytes);
}

pub fn installedApproval(bytes: *[2728]u8) bool {
    return readFile("opt/org.aether/installed-plan", bytes);
}

pub fn approval() ?[144]u8 {
    return file("opt/org.aether/claim", 144);
}

pub const Devices = struct {
    bars: [2]u32,
    command: [2]u32,
};

fn devices() ?Devices {
    return devicesFor(false, config);
}

fn devicesFor(comptime installed: bool, comptime configuration: anytype) ?Devices {
    var observed: Devices = .{ .bars = .{ 0, 0 }, .command = .{ 0, 0 } };
    var found: usize = 0;
    for (0..256) |index| {
        const function: u32 = @intCast(index);
        const id = configuration(function, 0);
        if (installed and id == 0x10421af4) return null;
        if (id != 0x10011af4) continue;
        if (found >= (if (installed) @as(usize, 1) else 2) or
            index != (if (installed) @as(usize, 6) else 5 + found) * 8) return null;
        const at = if (installed) 1 else found;
        const bar = configuration(function, 0x10);
        if (bar & 3 != 1 or bar <= 1 or bar > 0xffff) return null;
        observed.bars[at] = bar;
        observed.command[at] = configuration(function, 4);
        found += 1;
    }
    if (found != (if (installed) @as(usize, 1) else 2) or observed.bars[0] == observed.bars[1]) return null;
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

fn installedConsistent(a: Devices, first: *const Snapshot, b: Devices, second: *const Snapshot) bool {
    return std.meta.eql(a, b) and a.bars[0] == 0 and a.command[0] == 0 and
        std.mem.eql(u8, first, second) and std.mem.eql(u8, first[0..8], "AEINS001");
}

pub fn readInstalled() ?Observation {
    const a = devicesFor(true, config) orelse return null;
    const first = file("opt/org.aether/installed-snapshot", size) orelse return null;
    const second = file("opt/org.aether/installed-snapshot", size) orelse return null;
    const b = devicesFor(true, config) orelse return null;
    if (!installedConsistent(a, &first, b, &second)) return null;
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

test "installed inventory requires one stable legacy disk at slot six" {
    const Fake = struct {
        var slot: u32 = 48;
        var extra: u32 = 0;
        var bar: u32 = 0x6041;
        fn configuration(function: u32, offset: u8) u32 {
            if (function == 40 and offset == 0) return extra;
            if (function != slot) return 0xffffffff;
            return switch (offset) {
                0 => 0x10011af4,
                4 => 1,
                0x10 => bar,
                else => 0,
            };
        }
    };
    var raw: Snapshot = @splat(0);
    @memcpy(raw[0..8], "AEINS001");
    const current = devicesFor(true, Fake.configuration).?;
    try std.testing.expect(current.bars[0] == 0 and current.command[0] == 0 and current.bars[1] == 0x6041);
    try std.testing.expect(installedConsistent(current, &raw, current, &raw));
    for ([_]u32{ 0x10011af4, 0x10421af4 }) |id| {
        Fake.extra = id;
        try std.testing.expect(devicesFor(true, Fake.configuration) == null);
    }
    Fake.extra = 0;
    Fake.slot = 56;
    try std.testing.expect(devicesFor(true, Fake.configuration) == null);
    Fake.slot = 48;
    Fake.bar = 0x6040;
    try std.testing.expect(devicesFor(true, Fake.configuration) == null);
    var changed = current;
    changed.command[1] |= 4;
    try std.testing.expect(!installedConsistent(current, &raw, changed, &raw));
    var next = raw;
    next[8] = 1;
    try std.testing.expect(!installedConsistent(current, &raw, current, &next));
    raw[0] ^= 1;
    try std.testing.expect(!installedConsistent(current, &raw, current, &raw));
}

test "controller discovery follows configured bridges and multifunction headers only" {
    const Fake = struct {
        fn read(bdf: u32, offset: u8) u32 {
            // A root port, multifunction chipset, nested bridge and two controllers.
            const class: u32 = switch (bdf) {
                0x20, 0x100, 0x108, 0x110 => 0x060400,
                0xf8 => 0x060100,
                0xfa => 0x010601,
                0x200, 0x209, 0x300 => 0x010802,
                0x208 => 0x010801,
                0x210 => 0x010600,
                else => return 0xffffffff,
            };
            return switch (offset) {
                0 => if (bdf == 0xfa) 0x29228086 else 0x00101b36,
                8 => class << 8,
                12 => if (bdf == 0xf8) 0x800000 else if (class == 0x060400) 0x10000 else 0,
                24 => switch (bdf) {
                    0x20 => 0x020100,
                    0x100 => 0x020201,
                    0x108 => 0x010101, // self-loop
                    0x110 => 0x030301, // outside parent window
                    else => unreachable,
                },
                else => unreachable,
            };
        }
    };
    const list = discover(Fake.read);
    try std.testing.expectEqual(2, list.count);
    try std.testing.expect(!list.truncated);
    try std.testing.expectEqual(0xfa, list.rows[0].bdf);
    try std.testing.expectEqual(0x29228086, list.rows[0].id);
    try std.testing.expectEqual(Kind.ahci, list.rows[0].kind);
    try std.testing.expectEqual(0x200, list.rows[1].bdf);
    try std.testing.expectEqual(Kind.nvme, list.rows[1].kind);
}

test "controller discovery bounds results and ignores absent vendors" {
    const Fake = struct {
        fn read(bdf: u32, offset: u8) u32 {
            return switch (offset) {
                0 => if (bdf == 0) 0x1234ffff else 0x12340001,
                8 => 0x01080200,
                12 => 0,
                else => unreachable,
            };
        }
    };
    const list = discover(Fake.read);
    try std.testing.expectEqual(list.rows.len, list.count);
    try std.testing.expect(list.truncated);
    try std.testing.expectEqual(8, list.rows[0].bdf);
}
