// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("native_launch");

test "sys-init delivers the entire FvwmCommand query through the packed launch record" {
    const data = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "command.bin", std.testing.allocator, .limited(513));
    defer std.testing.allocator.free(data);
    try std.testing.expectEqual(launch.query_record_size, data.len);
    const raw = data[0..launch.query_record_size];
    const args = try launch.queryArguments(raw);
    const expected = [_][]const u8{
        "/usr/local/bin/FvwmCommand", "-f", "/tmp/f", "--request",
        \\{"version":1,"id":"one","method":"query","resource":"files"}
    };
    try std.testing.expectEqual(expected.len, args.argc);
    for (expected, 0..) |arg, i| {
        const value = std.mem.sliceTo(args.strings[args.offsets[i]..args.used], 0);
        try std.testing.expectEqualStrings(arg, value);
    }
    // Early NUL in the query would silently turn it into a different request.
    raw[128 + @as(usize, args.offsets[4]) + 31] = 0;
    try std.testing.expectError(error.InvalidLaunch, launch.queryArguments(raw));
}
