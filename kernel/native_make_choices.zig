// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
pub const sectors = 688;
pub const disk_bytes = sectors * 512;
pub const disk_pages = (disk_bytes + 4095) / 4096;
pub const image_bytes = 302960;
pub const image_sha256 = "da00bb12fbf6fb631095282845065239dc7fd7bd56b7245c64540ef7fcc272d9";
pub const Error = error{InvalidPins};

fn valid(pins: *const [128]u8) bool {
    for (0..4) |i| {
        const pin = pins[i * 32 ..][0..32];
        if (std.mem.allEqual(u8, pin, 0)) return false;
        for (0..i) |j| {
            if (std.mem.eql(u8, pin, pins[j * 32 ..][0..32])) return false;
        }
    }
    return true;
}

pub fn decode(encoded: []const u8) Error![128]u8 {
    if (encoded.len != 256) return error.InvalidPins;
    for (encoded) |c| {
        if (!(c >= '0' and c <= '9') and !(c >= 'a' and c <= 'f')) return error.InvalidPins;
    }
    var pins: [128]u8 = undefined;
    _ = std.fmt.hexToBytes(&pins, encoded) catch return error.InvalidPins;
    if (!valid(&pins)) return error.InvalidPins;
    return pins;
}

// Pins come from the closed build, never the medium or writable pool.
pub fn index(raw: []const u8, pins: *const [128]u8) ?usize {
    if (raw.len != disk_bytes or !valid(pins)) return null;
    var digest: [32]u8 = undefined;
    std.crypto.hash.sha2.Sha256.hash(raw, &digest, .{});
    for (0..4) |i| {
        if (std.mem.eql(u8, &digest, pins[i * 32 ..][0..32])) return i;
    }
    return null;
}

test "choice pins require four distinct nonzero lowercase SHA-256 values" {
    var encoded: [256]u8 = @splat('1');
    @memset(encoded[64..128], '2');
    @memset(encoded[128..192], '3');
    @memset(encoded[192..], '4');
    const pins = try decode(&encoded);
    try std.testing.expectEqual(@as(u8, 0x11), pins[0]);
    try std.testing.expectError(error.InvalidPins, decode(encoded[0..255]));
    encoded[0] = 'A';
    try std.testing.expectError(error.InvalidPins, decode(&encoded));
    encoded[0] = '1';
    @memset(encoded[0..64], '0');
    try std.testing.expectError(error.InvalidPins, decode(&encoded));
    @memset(encoded[0..64], '2');
    try std.testing.expectError(error.InvalidPins, decode(&encoded));
}

test "choice disk permits only the selected exact medium including padding" {
    const raw = try std.testing.allocator.alloc(u8, disk_bytes);
    defer std.testing.allocator.free(raw);
    @memset(raw, 0);
    var pins: [128]u8 = @splat(0);
    for (0..4) |i| {
        raw[0] = @intCast(i + 1);
        std.crypto.hash.sha2.Sha256.hash(raw, pins[i * 32 ..][0..32], .{});
    }
    for (0..4) |i| {
        raw[0] = @intCast(i + 1);
        try std.testing.expectEqual(i, index(raw, &pins).?);
    }
    try std.testing.expect(index(raw[0 .. raw.len - 1], &pins) == null);
    raw[raw.len - 1] = 1;
    try std.testing.expect(index(raw, &pins) == null);
    raw[raw.len - 1] = 0;
    raw[0] = 5;
    try std.testing.expect(index(raw, &pins) == null);
    @memcpy(pins[32..64], pins[0..32]);
    raw[0] = 1;
    try std.testing.expect(index(raw, &pins) == null);
    @memset(pins[32..64], 0);
    try std.testing.expect(index(raw, &pins) == null);
}
