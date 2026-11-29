// SPDX-License-Identifier: BSD-2-Clause
//! Fixed read-only package-record and view inputs for the selected mawk trial.
const std = @import("std");
const hash = @import("native_fs_package_hash.zig");
pub const magic = "AEPA0001";
pub const descriptor_bytes = 192;
pub const snapshot_bytes = 272 * 1024;
pub const maximum_bytes = descriptor_bytes + 512 + snapshot_bytes + 3101 + 1757 + 4096 + 4096;
pub const maximum_reference_pages = 72;
pub const runtime_base = hash.runtime_base;
pub const runtime_bytes = hash.runtime_bytes;
pub const workspace_base = hash.workspace_base;
pub const workspace_bytes = hash.workspace_bytes;
pub const snapshot_base = hash.snapshot_base;
pub const reference_base = hash.reference_base;
pub const Error = error{InvalidPayload};
pub const Payload = struct {
    raw: []const u8,
    objects: [6][]const u8,
    pub fn pages(self: Payload) usize {
        return (self.raw.len + 4095) / 4096;
    }
};
pub fn parse(raw: []const u8) Error!Payload {
    if (raw.len < descriptor_bytes or raw.len > maximum_bytes or
        !std.mem.eql(u8, raw[0..8], magic) or
        std.mem.readInt(u32, raw[8..12], .little) != 1 or
        std.mem.readInt(u32, raw[12..16], .little) != 6 or
        std.mem.readInt(u32, raw[16..20], .little) != raw.len or
        !std.mem.allEqual(u8, raw[20..32], 0) or
        !std.mem.allEqual(u8, raw[176..descriptor_bytes], 0))
        return error.InvalidPayload;
    var result = Payload{ .raw = raw, .objects = undefined };
    var offset: usize = descriptor_bytes;
    for (&result.objects, 0..) |*object, i| {
        const row = raw[32 + i * 24 ..][0..24];
        const length: usize = std.mem.readInt(u32, row[8..12], .little);
        if (std.mem.readInt(u32, row[0..4], .little) != i + 1 or
            std.mem.readInt(u32, row[4..8], .little) != offset or
            !std.mem.allEqual(u8, row[12..24], 0) or
            length == 0 or length > raw.len - offset)
            return error.InvalidPayload;
        const limit: usize = switch (i) {
            0 => 512,
            1 => snapshot_bytes,
            2 => 3101,
            3 => 1757,
            4, 5 => 4096,
            else => unreachable,
        };
        if (length > limit or ((i == 2 or i == 3) and length != limit)) return error.InvalidPayload;
        object.* = raw[offset..][0..length];
        offset += length;
    }
    if (offset != raw.len) return error.InvalidPayload;
    return result;
}
test "fixed mawk inputs use exact bounds and preserve hash rejection" {
    var raw = [_]u8{0} ** maximum_bytes;
    @memcpy(raw[0..8], magic);
    std.mem.writeInt(u32, raw[8..12], 1, .little);
    std.mem.writeInt(u32, raw[12..16], 6, .little);
    std.mem.writeInt(u32, raw[16..20], raw.len, .little);
    var offset: u32 = descriptor_bytes;
    for ([_]u32{ 512, snapshot_bytes, 3101, 1757, 4096, 4096 }, 0..) |length, i| {
        const row = raw[32 + i * 24 ..][0..24];
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], offset, .little);
        std.mem.writeInt(u32, row[8..12], length, .little);
        offset += length;
    }
    const accepted = try parse(&raw);
    try std.testing.expectEqual(@as(usize, 72), accepted.pages());
    try std.testing.expectEqual(@as(usize, snapshot_bytes), accepted.objects[1].len);
    try std.testing.expectError(error.InvalidPayload, hash.parse(&raw));
    for ([_]usize{ 0, 8, 12, 16, 20, 31, 176, 191 }) |at| {
        raw[at] ^= 1;
        try std.testing.expectError(error.InvalidPayload, parse(&raw));
        raw[at] ^= 1;
    }
    for (0..6) |i| {
        const at = 32 + i * 24;
        for ([_]usize{ 0, 4, 8, 12, 23 }) |field| {
            raw[at + field] ^= 1;
            try std.testing.expectError(error.InvalidPayload, parse(&raw));
            raw[at + field] ^= 1;
        }
    }
    try std.testing.expectError(error.InvalidPayload, parse(raw[0 .. raw.len - 1]));
    std.mem.writeInt(u32, raw[16..20], raw.len - 1, .little);
    try std.testing.expectError(error.InvalidPayload, parse(raw[0 .. raw.len - 1]));
}
