// SPDX-License-Identifier: BSD-2-Clause
// Test representation only. No package role or endpoint is granted to either program.
const std = @import("std");
const launch = @import("launch");
const testing = std.testing;

fn check(argv: []const []const u8) !void {
    var ordinary: [launch.record_size]u8 = @splat(0);
    std.mem.writeInt(u64, ordinary[0..8], argv.len, .little);
    var raw: [launch.query_record_size]u8 = @splat(0);
    std.mem.writeInt(u16, raw[0..2], @intCast(argv.len), .little);
    std.mem.writeInt(u16, raw[6..8], 1, .little);
    var used: usize = 0;
    for (argv, 0..) |arg, i| {
        if (i < 4) {
            // Losing a terminator must never silently shorten a long argument.
            const len = @min(32, arg.len);
            @memcpy(ordinary[16 + 32 * i ..][0..len], arg[0..len]);
        }
        std.mem.writeInt(u16, raw[16 + 2 * i ..][0..2], @intCast(used), .little);
        @memcpy(raw[128 + used ..][0..arg.len], arg);
        used += arg.len + 1;
    }
    try testing.expectError(error.InvalidLaunch, launch.arguments(&ordinary));
    std.mem.writeInt(u16, raw[4..6], @intCast(used), .little);
    const args = try launch.queryArguments(&raw);
    const stack = try launch.queryStack(&args, &.{
        .phdr = 0,
        .phnum = 0,
        .entry = 0,
        .count = 0,
        .segments = undefined,
    }, .{});
    try testing.expectEqual(argv.len, stack.words[0]);
    try testing.expectEqual(0, stack.words[argv.len + 1]);
    for (argv, 0..) |arg, i| {
        const start = stack.words[i + 1] - launch.package_launch_strings_address;
        try testing.expectEqualStrings(arg, args.strings[start..][0..arg.len]);
        try testing.expectEqual(0, args.strings[start + arg.len]);
    }
    std.debug.print("{s} argc={d} packed={d}/384\n", .{ argv[0], args.argc, args.used });
    raw[128 + used - 1] = 'x';
    try testing.expectError(error.InvalidLaunch, launch.queryArguments(&raw));
}

test "offscreen server argv and command request survive packed stack construction" {
    try check(&.{ "Xvfb", ":77", "-screen", "0", "320x240x24", "-nolisten", "tcp", "-auth", "/run/Xauth", "-fp", "built-ins", "-noreset" });
    try check(&.{
        "FvwmCommand", "--request",
        \\{"version":1,"id":"one","method":"query","resource":"files"}
    });
}
