// SPDX-License-Identifier: BSD-2-Clause
//! Diskless, two-image application trial. The connection owner remains ABI17.
const std = @import("std");
const launch = @import("native_launch.zig");
const elf = @import("native_elf.zig");

pub const magic = "AENDSK01";
pub const heap_base = 0x04000000;
pub const heap_pages = 256;
pub const total_pages = elf.application_limits.pages + heap_pages;
pub const stage_operation = 0x28015;
pub const stage_limit = 64;

pub fn permitted(op: u64, image: u64, slot: u64) bool {
    return op == 0x23002 and slot < 2 and image == 0xc001 + slot;
}

pub fn bundle(raw: []const u8) launch.Error!launch.Bundle {
    if (raw.len < 56 or !std.mem.eql(u8, raw[0..8], magic)) return error.InvalidLaunch;
    const a: usize = std.mem.readInt(u32, raw[8..12], .little);
    const b: usize = std.mem.readInt(u32, raw[12..16], .little);
    const c: usize = std.mem.readInt(u32, raw[16..20], .little);
    if (a == 0 or a > elf.application_limits.file_bytes or b == 0 or b > (elf.Limits{}).file_bytes or
        c == 0 or c > 16384 or std.mem.readInt(u32, raw[20..24], .little) != 0 or raw.len != 56 + a + b + c)
        return error.InvalidLaunch;
    return .{ .images = .{ raw[56..][0..a], raw[56 + a ..][0..b], &.{} }, .supervisor = raw[56 + a + b ..], .entropy = raw[24..56] };
}

pub fn measure(pair: launch.Bundle) ![2]usize {
    const server = try elf.parseApplication(pair.images[0]);
    const client = try elf.parse(pair.images[1]);
    try launch.layout(&server);
    try launch.layout(&client);
    return .{ try launch.backingPages(&server) + heap_pages, try launch.backingPages(&client) };
}

test "only the named, paired image and slot can acquire the server heap" {
    try std.testing.expect(permitted(0x23002, 0xc001, 0));
    try std.testing.expect(permitted(0x23002, 0xc002, 1));
    try std.testing.expect(!permitted(0x23001, 0xc001, 0));
    try std.testing.expect(!permitted(0x23002, 0xc001, 1));
    try std.testing.expect(!permitted(0x23002, 0xc002, 0));
    try std.testing.expect(!permitted(0x23002, 0xc003, 2));
    try std.testing.expect(!permitted(0x23002, 0xc003, std.math.maxInt(u64)));
    try std.testing.expectEqual(640, total_pages);
    try std.testing.expect(heap_base >= elf.application_end and heap_base + heap_pages * 4096 <= 0x08000000);
}

test "desktop and existing launch wires reject each other and noncanonical inputs" {
    var data = [_]u8{0} ** 64;
    @memcpy(data[0..8], magic);
    data[8] = 2;
    data[12] = 3;
    data[16] = 3;
    const parsed = try bundle(&data);
    try std.testing.expectEqual(32, parsed.entropy.len);
    try std.testing.expectEqual(2, parsed.images[0].len);
    try std.testing.expectEqual(3, parsed.images[1].len);
    try std.testing.expectEqual(0, parsed.images[2].len);
    try std.testing.expectEqual(3, parsed.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, launch.bundle(&data));
    try std.testing.expectError(error.InvalidLaunch, bundle(data[0..63]));
    for ([_]usize{ 8, 12, 16, 20 }) |i| {
        const old = data[i];
        data[i] = if (old == 0) 1 else 0;
        try std.testing.expectError(error.InvalidLaunch, bundle(&data));
        data[i] = old;
    }
    @memcpy(data[0..8], "AENMX002");
    try std.testing.expectError(error.InvalidLaunch, bundle(&data));
}
