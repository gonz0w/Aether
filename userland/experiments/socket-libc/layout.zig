// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("native_launch");
test "full socket envelope binds all image bytes and supervisor" {
    const b = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "native-c.bin", std.testing.allocator, .limited(4 * 1024 * 1024));
    defer std.testing.allocator.free(b);
    const bundle = try launch.bundle(b);
    try std.testing.expectEqual(@as(usize, 48), bundle.entropy.len);
    try std.testing.expect(bundle.supervisor.len > 0 and bundle.supervisor.len <= 16384);
    std.debug.print("socket envelope: {d} bytes, owner {d} bytes\n", .{ b.len, bundle.supervisor.len });
    try std.testing.expectError(error.InvalidLaunch, launch.bundle(b[0 .. b.len - 1]));
}
