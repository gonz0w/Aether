// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf.zig");
const launch = @import("native_launch.zig");

test "root engine admission" {
    const bytes = @embedFile("engine");
    const image = try elf.parseWithLimits(bytes, elf.large_limits);
    try launch.layout(&image);
    const pages = try launch.backingPages(&image);
    try std.testing.expect(pages <= 8192);
    std.debug.print("root engine {d}/8192 pages\n", .{pages});
}
