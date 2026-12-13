// SPDX-License-Identifier: BSD-2-Clause
// Filesystem Owner validates the bytes just read from its held disk file.
const std = @import("std");
const Sha256 = std.crypto.hash.sha2.Sha256;
const State = extern struct { words: [16]u64 align(16) };

comptime {
    if (@sizeOf(Sha256) > @sizeOf(State) or @alignOf(Sha256) > @alignOf(State))
        @compileError("SHA-256 does not fit the filesystem Owner's opaque state");
}

export fn aether_query_sha256(input: [*]const u8, len: usize, out: *[32]u8) void {
    Sha256.hash(input[0..len], out, .{});
}

/// The caller provides an exclusive, aligned State until finalization.
export fn aether_query_sha256_init(state: *State) void {
    const hash: *Sha256 = @ptrCast(state);
    hash.* = Sha256.init(.{});
}

export fn aether_query_sha256_update(state: *State, input: [*]const u8, len: usize) void {
    const hash: *Sha256 = @ptrCast(state);
    hash.update(input[0..len]);
}

export fn aether_query_sha256_final(state: *State, out: *[32]u8) void {
    const hash: *Sha256 = @ptrCast(state);
    hash.final(out);
    state.words = @splat(0);
}

test "streamed verification crosses workspace chunks and clears opaque state" {
    var state: State = .{ .words = @splat(0) };
    const input = "abcdef" ** 1500;
    var actual: [32]u8 = undefined;
    var expected: [32]u8 = undefined;
    aether_query_sha256_init(&state);
    aether_query_sha256_update(&state, input, 4096);
    aether_query_sha256_update(&state, input[4096..], input.len - 4096);
    aether_query_sha256_final(&state, &actual);
    aether_query_sha256(input, input.len, &expected);
    try std.testing.expectEqual(expected, actual);
    try std.testing.expect(std.mem.allEqual(u64, &state.words, 0));
}
