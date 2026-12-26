// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("native_launch");
test "whole MFL bundle and truncation" {
    const b = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "native-c.bin", std.testing.allocator, .limited(4 * 1024 * 1024));
    defer std.testing.allocator.free(b);
    _ = try launch.bundle(b);
    try std.testing.expectError(error.InvalidLaunch, launch.bundle(b[0 .. b.len - 1]));
}
