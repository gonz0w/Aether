// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("native_launch.zig");
const elf = @import("native_elf.zig");

test "native loopback admission" {
    const raw = @embedFile("bundle");
    try std.testing.expectEqualStrings("AENIN001", raw[0..8]);
    const bundle = try launch.bundle(raw);
    for (bundle.images[0..2], 0..) |bytes, slot| {
        const image = try elf.parse(bytes);
        try launch.layout(&image);
        const pages = try launch.backingPages(&image);
        try std.testing.expect(pages <= 128);
        std.debug.print("slot {d} has {d} bytes and uses {d}/128 pages\n", .{ slot, bytes.len, pages });
    }
}
