// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("native_launch.zig");
const elf = @import("native_elf.zig");

test "installer admission" {
    const raw = @embedFile("bundle");
    try std.testing.expectEqualStrings("AENSI001", raw[0..8]);
    const bundle = try launch.bundle(raw);
    for (bundle.images[1..]) |copy| try std.testing.expectEqualSlices(u8, bundle.images[0], copy);
    const image = try elf.parse(bundle.images[0]);
    try launch.layout(&image);
    const pages = try launch.backingPages(&image);
    try std.testing.expect(pages <= 128);
    std.debug.print("installer {d}/128 pages, sys-init {d}/16384 bytes\n", .{ pages, bundle.supervisor.len });
}
