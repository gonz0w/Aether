// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("kernel/native_launch.zig");
const elf = @import("kernel/native_elf.zig");
const desktop = @import("kernel/native_desktop.zig");

test "checkpoint keeps file and drawing slots separate" {
    const allocator = std.testing.allocator;
    const cwd = std.Io.Dir.cwd();
    const files = try cwd.readFileAlloc(std.testing.io, "files.bin", allocator, .limited(3 * 1024 * 1024 + 8272));
    defer allocator.free(files);
    const drawing = try cwd.readFileAlloc(std.testing.io, "drawing.bin", allocator, .limited(3 * 1024 * 1024));
    defer allocator.free(drawing);
    try std.testing.expectError(error.InvalidLaunch, desktop.bundle(files));
    try std.testing.expectError(error.InvalidLaunch, launch.bundle(drawing));
    try std.testing.expectEqualStrings("AENMX001", files[0..8]);
    const group = try launch.bundle(files);
    for (group.images, [_]usize{ 22, 66, 22 }) |raw, expected| {
        const image = try elf.parse(raw);
        try launch.layout(&image);
        try std.testing.expectEqual(expected, try launch.backingPages(&image));
    }
    try std.testing.expectEqual(5528, group.supervisor.len);
    const pair = try desktop.bundle(drawing);
    try std.testing.expectEqual([_]usize{ 627, 91 }, try desktop.measure(pair));
    try std.testing.expectEqual(11200, pair.supervisor.len);
    files[8] ^= 1;
    drawing[8] ^= 1;
    try std.testing.expectError(error.InvalidLaunch, launch.bundle(files));
    try std.testing.expectError(error.InvalidLaunch, desktop.bundle(drawing));
}
