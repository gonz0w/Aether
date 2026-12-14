// SPDX-License-Identifier: BSD-2-Clause
//! Decode the actual sys-init launch request captured by the installed host test.
const std = @import("std");
const app = @import("app");

test "installed serial shell launch" {
    const record = try app.decodeImport(@embedFile("launch"));
    const args = record.args;
    try std.testing.expectEqual(@as(usize, 4), args.argc);
    try std.testing.expectEqual(@as(usize, 11), args.envc);
    const expected = @embedFile("settings");
    const name = std.mem.sliceTo(expected[16..80], 0);
    const host = std.mem.sliceTo(args.strings[args.offsets[29]..], 0);
    try std.testing.expect(std.mem.startsWith(u8, host, "AETHER_HOSTNAME="));
    try std.testing.expectEqualStrings(name, host[16..]);
    try std.testing.expectEqualStrings("TERM=vt100", std.mem.sliceTo(args.strings[args.offsets[21]..], 0));
    try std.testing.expectEqualStrings("LC_ALL=C", std.mem.sliceTo(args.strings[args.offsets[26]..], 0));
    try std.testing.expectEqualStrings("TZ=UTC0", std.mem.sliceTo(args.strings[args.offsets[30]..], 0));
}
