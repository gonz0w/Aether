const std = @import("std");
const n = @import("native_desktop_network.zig");
const C = @import("native_channel.zig").Channel;
const S = struct { generation: u64 = 0, admitted: bool = false, terminal: bool = false, channel_cap: u64 = 0, channel_reply_cap: u64 = 0 };
test "desktop private network admission and retirement" {
    var channels: [16]C = @splat(.{});
    var states: [12]S = @splat(.{});
    try std.testing.expectEqual(@as(?u64, 0), n.retired(states[0..9]));
    for (&channels, 0..) |*ch, i| {
        ch.identity = i;
    }
    for (channels[12..]) |*ch| {
        _ = ch.createSession(6);
    }
    const d = n.pair(9).?;
    const p = n.pair(10).?;
    const c = n.pair(11).?;
    try std.testing.expect(n.launch(&channels, &states, 6, 1, 9, d[0], d[1]));
    try std.testing.expect(!n.launch(&channels, &states, 6, 2, 9, d[0], d[1]));
    try std.testing.expect(!n.launch(&channels, &states, 6, 1, 10, p[0], p[1]));
    states[9] = .{ .admitted = true, .generation = 1, .channel_cap = d[0], .channel_reply_cap = d[1] };
    channels[12].owners[0] = 9;
    channels[13].owners[1] = 9;
    try std.testing.expect(n.launch(&channels, &states, 6, 1, 10, p[0], p[1]));
    try std.testing.expect(!n.launch(&channels, &states, 6, 1, 10, p[1], p[0]));
    try std.testing.expect(!n.launch(&channels, &states, 6, 1, 11, c[0], c[1]));
    channels[14].owners[0] = 10;
    channels[15].owners[1] = 10;
    states[10] = .{ .admitted = true, .generation = 1, .channel_cap = p[0], .channel_reply_cap = p[1] };
    channels[13].owners[0] = 10;
    channels[12].owners[1] = 10;
    try std.testing.expect(n.launch(&channels, &states, 6, 1, 11, c[0], c[1]));
    states[10].terminal = true;
    try std.testing.expect(!n.launch(&channels, &states, 6, 1, 11, c[0], c[1]));
    states[10].terminal = false;
    try std.testing.expect(n.retired(&states) == null);
    states[9].admitted = false;
    states[10].admitted = false;
    try std.testing.expectEqual(@as(?u64, 2), n.retired(&states));
    states[11].generation = 2;
    try std.testing.expect(n.retired(&states) == null);
    for (0..20) |i| try std.testing.expectEqual(i >= 12 and i < 16, n.reserved(i));
}

test "reserved factory never reuses retired endpoints" {
    var channels: [16]C = @splat(.{});
    for (&channels, 0..) |*ch, i| ch.identity = i;
    for (12..16) |i| {
        const before = channels;
        const created = n.create(&channels, 6);
        try std.testing.expectEqual(@as(i64, @intCast(n.endpoint(i, 0))), created.status);
        try std.testing.expectEqual(n.endpoint(i, 1), created.writer);
        for (0..12) |j| try std.testing.expectEqualDeep(before[j], channels[j]);
    }
    try std.testing.expectEqual(@as(i64, -28), n.create(&channels, 6).status);
    for (channels[12..]) |*ch| ch.closeOwner(6);
    try std.testing.expectEqual(@as(i64, -28), n.create(&channels, 6).status);
    try std.testing.expectEqual(@as(i64, -28), n.create(channels[0..15], 6).status);
}

test "configuration loan is disjoint from images and precedes manager admission" {
    for (0..12) |selector| {
        try std.testing.expectEqual(selector == 7, n.configPage(false, false, selector, 0, false, false, false));
        try std.testing.expect(!n.configPage(true, false, selector, 0, false, false, false));
        try std.testing.expectEqual(selector == 10, n.configPage(true, true, selector, 0, false, false, false));
    }
    try std.testing.expect(!n.configPage(true, true, 10, 4096, false, false, false));
    try std.testing.expect(!n.configPage(true, true, 10, 0, true, false, false));
    try std.testing.expect(!n.configPage(true, true, 10, 0, false, true, false));
    try std.testing.expect(!n.configPage(true, true, 10, 0, false, false, true));
}
