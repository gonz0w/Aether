// SPDX-License-Identifier: BSD-2-Clause
// Filesystem Owner validates the bytes just read from its held disk file.
const std = @import("std");
export fn aether_query_sha256(input: [*]const u8, len: usize, out: *[32]u8) void {
    std.crypto.hash.sha2.Sha256.hash(input[0..len], out, .{});
}
