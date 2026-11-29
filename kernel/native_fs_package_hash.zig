// SPDX-License-Identifier: BSD-2-Clause
//! Canonical immutable data for the one package hash-file profile.
const std = @import("std");
pub const magic = "AEPH0001";
pub const descriptor_bytes = 128;
pub const maximum_bytes = 237831;
pub const maximum_reference_pages = 59;
pub const runtime_base = 0x900000;
pub const runtime_bytes = 32768;
pub const workspace_base = 0x909000;
pub const workspace_bytes = 4096;
pub const snapshot_base = 0x910000;
pub const snapshot_bytes = 96 * 1024;
pub const reference_base = 0xa00000;
pub const Error = error{InvalidPayload};
pub const Payload = struct {
    raw: []const u8,
    objects: [4][]const u8,
    pub fn pages(self: Payload) usize {
        return (self.raw.len + 4095) / 4096;
    }
};
pub fn parse(raw: []const u8) Error!Payload {
    if (raw.len < descriptor_bytes or raw.len > maximum_bytes or
        !std.mem.eql(u8, raw[0..8], magic) or
        std.mem.readInt(u32, raw[8..12], .little) != 1 or
        std.mem.readInt(u32, raw[12..16], .little) != 4 or
        std.mem.readInt(u32, raw[16..20], .little) != raw.len or
        !std.mem.allEqual(u8, raw[20..32], 0))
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
        if ((i == 0 and length != 41089) or
            ((i == 1 or i == 2) and length > snapshot_bytes) or
            (i == 3 and length != 6))
            return error.InvalidPayload;
        object.* = raw[offset..][0..length];
        offset += length;
    }
    if (offset != raw.len or !std.mem.eql(u8, result.objects[3], "abcdef"))
        return error.InvalidPayload;
    return result;
}
test "fixed payload rejects changed layout, lengths, identities and tail" {
    var raw = [_]u8{0} ** maximum_bytes;
    @memcpy(raw[0..8], magic);
    std.mem.writeInt(u32, raw[8..12], 1, .little);
    std.mem.writeInt(u32, raw[12..16], 4, .little);
    std.mem.writeInt(u32, raw[16..20], raw.len, .little);
    var offset: u32 = descriptor_bytes;
    for ([_]u32{ 41089, snapshot_bytes, snapshot_bytes, 6 }, 0..) |length, i| {
        const row = raw[32 + i * 24 ..][0..24];
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], offset, .little);
        std.mem.writeInt(u32, row[8..12], length, .little);
        offset += length;
    }
    @memcpy(raw[raw.len - 6 ..], "abcdef");
    const accepted = try parse(&raw);
    try std.testing.expectEqual(@as(usize, 59), accepted.pages());
    try std.testing.expectEqual(@as(usize, 98304), accepted.objects[2].len);
    const changed = [_]usize{ 0, 8, 12, 16, 20, 31, 32, 36, 40, 44, 55, 56, 60, 64, 80, 104, raw.len - 1 };
    for (changed) |at| {
        raw[at] ^= 1;
        try std.testing.expectError(error.InvalidPayload, parse(&raw));
        raw[at] ^= 1;
    }
    try std.testing.expectError(error.InvalidPayload, parse(raw[0 .. raw.len - 1]));
    var trailing = [_]u8{0} ** (maximum_bytes + 1);
    @memcpy(trailing[0..raw.len], &raw);
    try std.testing.expectError(error.InvalidPayload, parse(&trailing));
}
