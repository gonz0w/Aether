// SPDX-License-Identifier: BSD-2-Clause
//! Actual selected Make ELF and the existing kernel application loader.
const std = @import("std");
const elf = @import("elf");
test "selected choice Make is independently pinned and loader compatible" {
    const raw = @embedFile("image");
    try std.testing.expectEqual(@as(usize, 302960), raw.len);
    var hash: [32]u8 = undefined;
    std.crypto.hash.sha2.Sha256.hash(raw, &hash, .{});
    var expected: [32]u8 = undefined;
    _ = try std.fmt.hexToBytes(&expected, "da00bb12fbf6fb631095282845065239dc7fd7bd56b7245c64540ef7fcc272d9");
    try std.testing.expectEqualSlices(u8, &expected, &hash);
    _ = try elf.parseApplication(raw);
}
