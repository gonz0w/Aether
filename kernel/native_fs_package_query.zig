// SPDX-License-Identifier: BSD-2-Clause
//! Closed package query reference. Filesystem and command policy stay in Rust.
const std = @import("std");
const hash = @import("native_fs_package_hash.zig");
pub const magic = "AEPQ0001";
pub const descriptor_bytes = 1024;
pub const maximum_reference_pages = 72;
pub const maximum_bytes = maximum_reference_pages * 4096;
pub const runtime_base = hash.runtime_base;
pub const runtime_bytes = hash.runtime_bytes;
pub const workspace_base = hash.workspace_base;
pub const workspace_bytes = hash.workspace_bytes;
pub const reference_base = hash.reference_base;
pub const cache_bases = [_]usize{ 0x910000, 0x954000 };
pub const cache_limit = 272 * 1024;
pub const fixed_lengths = [_]?usize{ null, 19, 0, 1208, null, 9717, 4422, 41089, 3101, 1757 };
pub const Error = error{InvalidPayload};
pub const Member = struct { length: usize, offset: usize, digest: [32]u8 };
pub const Payload = struct {
    raw: []const u8,
    phase: u32,
    members: [10]Member,
    pub fn pages(self: Payload) usize {
        return (self.raw.len + 4095) / 4096;
    }
    pub fn cold(self: Payload) bool {
        return self.phase >= 3;
    }
};
pub fn parse(raw: []const u8) Error!Payload {
    if (raw.len < descriptor_bytes or raw.len > maximum_bytes or
        !std.mem.eql(u8, raw[0..8], magic) or
        std.mem.readInt(u32, raw[8..12], .little) != 1 or
        std.mem.readInt(u32, raw[16..20], .little) != 10 or
        std.mem.readInt(u32, raw[20..24], .little) != raw.len or
        !std.mem.allEqual(u8, raw[24..64], 0) or
        !std.mem.allEqual(u8, raw[704..descriptor_bytes], 0))
        return error.InvalidPayload;
    const phase = std.mem.readInt(u32, raw[12..16], .little);
    if (phase < 1 or phase > 4) return error.InvalidPayload;
    var result = Payload{ .raw = raw, .phase = phase, .members = undefined };
    var end: usize = descriptor_bytes;
    for (&result.members, 0..) |*member, i| {
        const row = raw[64 + i * 64 ..][0..64];
        const length: usize = std.mem.readInt(u32, row[8..12], .little);
        const offset: usize = std.mem.readInt(u32, row[12..16], .little);
        const tool = i == 0 or i == 4;
        if (std.mem.readInt(u32, row[0..4], .little) != i + 1 or
            std.mem.readInt(u32, row[4..8], .little) != (if (tool) @as(u32, 0o700) else 0o600) or
            !std.mem.allEqual(u8, row[48..64], 0) or
            length > (if (tool) @as(usize, cache_limit) else 65536) or
            (i == 2 and length != 0) or (i != 2 and length == 0))
            return error.InvalidPayload;
        if (fixed_lengths[i]) |expected| {
            if (length != expected) return error.InvalidPayload;
        }
        @memcpy(&member.digest, row[16..48]);
        member.length = length;
        member.offset = offset;
        const selected = phase == 1 and i < 4 or phase == 2 and i >= 4;
        if (!selected or length == 0) {
            if (offset != 0) return error.InvalidPayload;
            continue;
        }
        if (offset != end or length > raw.len - end) return error.InvalidPayload;
        end += length;
    }
    if (end != raw.len) return error.InvalidPayload;
    return result;
}

test "query reference checks phases exact members and payload geometry" {
    const seed_bytes = 1 + 9717 + 4422 + 41089 + 3101 + 1757;
    var raw = [_]u8{0} ** (descriptor_bytes + seed_bytes);
    @memcpy(raw[0..8], magic);
    std.mem.writeInt(u32, raw[8..12], 1, .little);
    std.mem.writeInt(u32, raw[12..16], 2, .little);
    std.mem.writeInt(u32, raw[16..20], 10, .little);
    std.mem.writeInt(u32, raw[20..24], raw.len, .little);
    var offset: usize = descriptor_bytes;
    for (0..10) |i| {
        const row = raw[64 + i * 64 ..][0..64];
        const length = fixed_lengths[i] orelse 1;
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], if (i == 0 or i == 4) 0o700 else 0o600, .little);
        std.mem.writeInt(u32, row[8..12], @intCast(length), .little);
        if (i >= 4) {
            std.mem.writeInt(u32, row[12..16], @intCast(offset), .little);
            @memset(raw[offset..][0..length], @intCast(i));
            @memset(row[16..48], @intCast(i));
            offset += length;
        }
    }
    const data = try parse(&raw);
    try std.testing.expect(!data.cold());
    try std.testing.expectEqual((raw.len + 4095) / 4096, data.pages());
    for ([_]usize{ 0, 8, 12, 16, 20, 24, 64, 68, 64 + 4 * 64 + 12, 64 + 4 * 64 + 8, 704 }) |at| {
        var bad = raw;
        bad[at] ^= 0xff;
        try std.testing.expectError(error.InvalidPayload, parse(&bad));
    }
    var cold = raw[0..descriptor_bytes].*;
    std.mem.writeInt(u32, cold[12..16], 3, .little);
    std.mem.writeInt(u32, cold[20..24], descriptor_bytes, .little);
    for (0..10) |i| @memset(cold[64 + i * 64 + 12 ..][0..4], 0);
    try std.testing.expect((try parse(&cold)).cold());
    cold[64 + 4 * 64 + 12] = 1;
    try std.testing.expectError(error.InvalidPayload, parse(&cold));
}
