// SPDX-License-Identifier: BSD-2-Clause
//! Closed package query reference. Filesystem and command policy stay in Rust.
const std = @import("std");
const hash = @import("native_fs_package_hash.zig");
pub const magic = "AEPQ0002";
pub const descriptor_bytes = 2048;
pub const maximum_reference_pages = 72;
pub const maximum_bytes = maximum_reference_pages * 4096;
pub const runtime_base = hash.runtime_base;
pub const runtime_bytes = hash.runtime_bytes;
pub const workspace_base = hash.workspace_base;
pub const workspace_bytes = hash.workspace_bytes;
pub const reference_base = hash.reference_base;
pub const cache_bases = [_]usize{ 0x910000, 0x954000 };
pub const cache_limit = 272 * 1024;
pub const fixed_lengths = [_]?usize{ null, 19, 0, 18531, null, 9717, 4422, 41089, 3101, 1757, 519, null, null, null, null, 0, null, 1286, 6 };
pub const Error = error{InvalidPayload};
pub const Member = struct { length: usize, offset: usize, digest: [32]u8 };
pub const Payload = struct {
    raw: []const u8,
    phase: u32,
    members: [19]Member,
    development_members: [4]Member = std.mem.zeroes([4]Member),
    pub fn pages(self: Payload) usize {
        return (self.raw.len + 4095) / 4096;
    }
    pub fn cold(self: Payload) bool {
        return self.phase >= 4;
    }
};
pub const development_maximum_bytes = 344 * 1024;

// Three complete records in fixed order. The Owner pins the entire reference
// and rechecks the selected installed file before using the shared cache.
pub fn parseDevelopment(raw: []const u8) Error!Payload {
    if (raw.len > development_maximum_bytes) return error.InvalidPayload;
    var result = std.mem.zeroes(Payload);
    result.raw = raw;
    result.phase = 8;
    var at: usize = 0;
    const tags = [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVGC1" };
    const notices = [_]usize{ 1286, 666, 18652 };
    for ([_]usize{ 48 * 1024, 100 * 1024, 196 * 1024 }, 0..) |limit, index| {
        const rest = raw[at..];
        const tag = tags[index];
        const notice = notices[index];
        if (rest.len < 64 or !std.mem.eql(u8, rest[0..8], tag) or
            !std.mem.allEqual(u8, rest[32..64], 0) or
            std.mem.readInt(u32, rest[12..16], .little) != notice) return error.InvalidPayload;
        var total: usize = 64;
        for (0..6) |i| {
            const length = std.mem.readInt(u32, rest[8 + i * 4 ..][0..4], .little);
            if (length == 0 or length > @min(limit, rest.len) - total) return error.InvalidPayload;
            if (i == 0 and length > 176 * 1024) return error.InvalidPayload;
            if (i == 0) result.members[16 + index] = .{ .length = length, .offset = at + 64, .digest = @splat(0) };
            total += length;
        }
        at += total;
    }
    if (at != raw.len) return error.InvalidPayload;
    return result;
}

// AENFS016 seals only the three original rows. Make may be installed on
// storage even when the external medium is absent on the next boot.
pub const disk_base = 0xa58000;
pub const disk_bytes = 651 * 512;
pub const disk_pages = (disk_bytes + 4095) / 4096;
pub const disk_make_length = 296016;
pub fn parseDiskDevelopment(raw: []const u8) Error!Payload {
    const result = try parseDevelopment(raw);
    for (result.members[16..]) |member| {
        if (member.length < 64) return error.InvalidPayload;
    }
    return result;
}

fn matchesDigest(bytes: []const u8, comptime hex: *const [64]u8) bool {
    const expected = comptime blk: {
        var pin: [32]u8 = undefined;
        _ = std.fmt.hexToBytes(&pin, hex) catch unreachable;
        break :blk pin;
    };
    var digest: [32]u8 = undefined;
    std.crypto.hash.sha2.Sha256.hash(bytes, &digest, .{});
    return std.mem.eql(u8, &digest, &expected);
}
pub fn validDisk(bytes: []const u8) bool {
    return bytes.len == disk_bytes and matchesDigest(bytes, "5866d45b24ed2f49f25a1991eb0bfcb32679ee6acf5cd95a23edddf716585ed5");
}
pub fn matchesDiskExecutable(reference: []const u8, bytes: []const u8) bool {
    const selected = parseDiskDevelopment(reference) catch return false;
    for (selected.members[16..]) |member| {
        if (bytes.len == member.length and std.mem.eql(u8, bytes, reference[member.offset..][0..member.length])) return true;
    }
    return bytes.len == disk_make_length and matchesDigest(bytes, "83845b9083275bd7759da60cb49263dddbb0935eca86875a462f508e6074d82f");
}

// Separate AENFS017 selection. The old three rows keep their exact ceilings.
pub const make_development_maximum_bytes = 768 * 1024;
pub const make_cache_base = 0xb00000;
pub const make_cache_limit = 320 * 1024;
pub fn parseMakeDevelopment(raw: []const u8) Error!Payload {
    if (raw.len > make_development_maximum_bytes) return error.InvalidPayload;
    var result = std.mem.zeroes(Payload);
    result.raw = raw;
    result.phase = 8;
    var at: usize = 0;
    const tags = [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVGC1", "AEDEVMA1" };
    const notices = [_]usize{ 1286, 666, 18652, 35151 };
    const limits = [_]usize{ 48 * 1024, 100 * 1024, 196 * 1024, 352 * 1024 };
    for (tags, notices, limits, 0..) |tag, notice, limit, index| {
        const rest = raw[at..];
        if (rest.len < 64 or !std.mem.eql(u8, rest[0..8], tag) or
            !std.mem.allEqual(u8, rest[32..64], 0) or
            std.mem.readInt(u32, rest[12..16], .little) != notice) return error.InvalidPayload;
        const bound = @min(limit, rest.len);
        var total: usize = 64;
        for (0..6) |i| {
            const length: usize = std.mem.readInt(u32, rest[8 + i * 4 ..][0..4], .little);
            if (length == 0 or length > bound - total) return error.InvalidPayload;
            if (i == 0) {
                if (length < 64 or length > (if (index == 3) @as(usize, make_cache_limit) else 176 * 1024)) return error.InvalidPayload;
                result.development_members[index] = .{ .length = length, .offset = at + 64, .digest = @splat(0) };
                if (index < 3) result.members[16 + index] = result.development_members[index];
            }
            total += length;
        }
        at += total;
    }
    if (at != raw.len) return error.InvalidPayload;
    return result;
}
// The sealed reference is kernel-held boot input, independent of writable Owner
// staging. Equal lengths or an untrusted path never select another executable.
pub fn matchesMakeExecutable(reference: []const u8, bytes: []const u8) bool {
    const selected = parseMakeDevelopment(reference) catch return false;
    for (selected.development_members) |member| {
        if (bytes.len == member.length and std.mem.eql(u8, bytes, reference[member.offset..][0..member.length])) return true;
    }
    return false;
}

// The one-level process role belongs only to Make. Its copied recipe process
// can replace itself with an ordinary tool, never with Make or another role.
pub fn matchesMakeRole(reference: []const u8, bytes: []const u8, role: u16, callback: bool) bool {
    const selected = parseMakeDevelopment(reference) catch return false;
    if (role != 0 and role != 3 or callback and role != 0) return false;
    for (selected.development_members, 0..) |member, index| {
        if ((role == 3 and index != 3) or (callback and index == 3)) continue;
        if (bytes.len == member.length and std.mem.eql(u8, bytes, reference[member.offset..][0..member.length])) return true;
    }
    return false;
}

pub fn parse(raw: []const u8) Error!Payload {
    if (raw.len < descriptor_bytes or raw.len > maximum_bytes or
        !std.mem.eql(u8, raw[0..8], magic) or
        std.mem.readInt(u32, raw[8..12], .little) != 2 or
        std.mem.readInt(u32, raw[16..20], .little) != 19 or
        std.mem.readInt(u32, raw[20..24], .little) != raw.len or
        !std.mem.allEqual(u8, raw[24..64], 0) or
        !std.mem.allEqual(u8, raw[1280..descriptor_bytes], 0))
        return error.InvalidPayload;
    const phase = std.mem.readInt(u32, raw[12..16], .little);
    if (phase < 1 or phase > 8) return error.InvalidPayload;
    var result = Payload{ .raw = raw, .phase = phase, .members = undefined };
    var end: usize = descriptor_bytes;
    var seed_effects: usize = if (phase == 1) 8 else 0;
    for (&result.members, 0..) |*member, i| {
        const row = raw[64 + i * 64 ..][0..64];
        const length: usize = std.mem.readInt(u32, row[8..12], .little);
        const offset: usize = std.mem.readInt(u32, row[12..16], .little);
        const tool = i == 0 or i == 4;
        if (std.mem.readInt(u32, row[0..4], .little) != i + 1 or
            std.mem.readInt(u32, row[4..8], .little) != (if (tool) @as(u32, 0o700) else 0o600) or
            !std.mem.allEqual(u8, row[48..64], 0) or
            length > (if (tool) @as(usize, cache_limit) else if (i == 16) @as(usize, 48 * 1024) else 65536) or
            ((i == 2 or i == 15) and length != 0) or (i != 2 and i != 15 and length == 0))
            return error.InvalidPayload;
        if (fixed_lengths[i]) |expected| {
            if (length != expected) return error.InvalidPayload;
        }
        @memcpy(&member.digest, row[16..48]);
        member.length = length;
        member.offset = offset;
        const selected = phase == 1 and i < 3 or phase == 2 and i == 4 or phase == 3 and i >= 3 and i != 4;
        if (selected) seed_effects += 1 + (length + 4095) / 4096;
        if (!selected or length == 0) {
            if (offset != 0) return error.InvalidPayload;
            continue;
        }
        if (offset != end or length > raw.len - end) return error.InvalidPayload;
        end += length;
    }
    if (end != raw.len or seed_effects > 80) return error.InvalidPayload;
    return result;
}

test "import descriptor validates nineteen identities and phase-specific payloads" {
    var raw: [descriptor_bytes]u8 = @splat(0);
    @memcpy(raw[0..8], magic);
    std.mem.writeInt(u32, raw[8..12], 2, .little);
    std.mem.writeInt(u32, raw[12..16], 4, .little);
    std.mem.writeInt(u32, raw[16..20], 19, .little);
    std.mem.writeInt(u32, raw[20..24], raw.len, .little);
    for (0..19) |i| {
        const row = raw[64 + i * 64 ..][0..64];
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], if (i == 0 or i == 4) 0o700 else 0o600, .little);
        std.mem.writeInt(u32, row[8..12], @intCast(fixed_lengths[i] orelse 1), .little);
    }
    try std.testing.expect((try parse(&raw)).cold());
    for ([_]usize{ 0, 8, 12, 16, 20, 24, 64, 68, 76, 1280 }) |at| {
        var bad = raw;
        bad[at] ^= 0xff;
        try std.testing.expectError(error.InvalidPayload, parse(&bad));
    }
    raw[12] = 1;
    try std.testing.expectError(error.InvalidPayload, parse(&raw));
}

test "development envelopes are ordered, bounded and complete" {
    const wc = 64 + 1 + 1286 + 4;
    const dev = wc + 64 + 2 + 666 + 4;
    const end = dev + 64 + 3 + 18652 + 4;
    var raw = [_]u8{0} ** (dev + 196 * 1024 + 1);
    for ([_]usize{ 0, wc, dev }, [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVGC1" }, [_]u32{ 1286, 666, 18652 }, 1..) |at, tag, notice, size| {
        @memcpy(raw[at..][0..8], tag);
        for (0..6) |i| std.mem.writeInt(u32, raw[at + 8 + i * 4 ..][0..4], 1, .little);
        std.mem.writeInt(u32, raw[at + 8 ..][0..4], @intCast(size), .little);
        std.mem.writeInt(u32, raw[at + 12 ..][0..4], notice, .little);
    }
    const payload = try parseDevelopment(raw[0..end]);
    try std.testing.expectEqual(64, payload.members[16].offset);
    try std.testing.expectEqual(wc + 64, payload.members[17].offset);
    try std.testing.expectEqual(dev + 64, payload.members[18].offset);
    try std.testing.expectEqual(3, payload.members[18].length);
    for ([_]usize{ 0, wc, dev, end - 1, end + 1 }) |n|
        try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw[0..n]));
    for ([_]usize{ 0, 8, 12, 16, 32, wc, wc + 8, wc + 12, wc + 20, wc + 63, dev, dev + 8, dev + 12, dev + 24, dev + 32 }) |at| {
        raw[at] ^= 1;
        try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw[0..end]));
        raw[at] ^= 1;
    }
    const limit = 176 * 1024;
    std.mem.writeInt(u32, raw[dev + 8 ..][0..4], limit + 1, .little);
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw[0 .. end - 3 + limit + 1]));
    std.mem.writeInt(u32, raw[dev + 8 ..][0..4], limit, .little);
    std.mem.writeInt(u32, raw[dev + 28 ..][0..4], 196 * 1024 - 64 - limit - 18652 - 3, .little);
    _ = try parseDevelopment(raw[0 .. raw.len - 1]);
    raw[dev + 28] += 1;
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(&raw));
    @memset(raw[wc + 8 ..][0..4], 0xff);
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw[0..end]));
}

// Four fixed producers; payload contents and executable identity remain Owner-checked.
test "Make development frames preserve old limits and reject mixed or malformed rows" {
    const offsets = [_]usize{ 0, 64 + 64 + 1286 + 4, 2 * (64 + 64 + 4) + 1286 + 666, 3 * (64 + 64 + 4) + 1286 + 666 + 18652 };
    const end = offsets[3] + 64 + 300 * 1024 + 35151 + 4;
    const allocator = std.testing.allocator;
    const raw = try allocator.alloc(u8, make_development_maximum_bytes + 1);
    defer allocator.free(raw);
    @memset(raw, 0);
    for (offsets, [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVGC1", "AEDEVMA1" }, [_]u32{ 1286, 666, 18652, 35151 }, 0..) |at, tag, notice, i| {
        @memcpy(raw[at..][0..8], tag);
        for (0..6) |member| std.mem.writeInt(u32, raw[at + 8 + member * 4 ..][0..4], 1, .little);
        std.mem.writeInt(u32, raw[at + 8 ..][0..4], if (i == 3) 300 * 1024 else 64, .little);
        std.mem.writeInt(u32, raw[at + 12 ..][0..4], notice, .little);
    }
    const payload = try parseMakeDevelopment(raw[0..end]);
    try std.testing.expectEqual(@as(usize, 300 * 1024), payload.development_members[3].length);
    try std.testing.expectEqual(offsets[3] + 64, payload.development_members[3].offset);
    for (0..3) |i| try std.testing.expectEqual(payload.members[16 + i], payload.development_members[i]);
    const executable = raw[offsets[3] + 64 ..][0 .. 300 * 1024];
    try std.testing.expect(matchesMakeExecutable(raw[0..end], executable));
    try std.testing.expect(matchesMakeRole(raw[0..end], executable, 0, false));
    try std.testing.expect(matchesMakeRole(raw[0..end], executable, 3, false));
    try std.testing.expect(!matchesMakeRole(raw[0..end], executable, 0, true));
    try std.testing.expect(!matchesMakeRole(raw[0..end], executable, 3, true));
    try std.testing.expect(!matchesMakeRole(raw[0..end], executable, 1, false));
    for (payload.development_members[0..3]) |member| {
        const tool = raw[member.offset..][0..member.length];
        try std.testing.expect(matchesMakeRole(raw[0..end], tool, 0, false));
        try std.testing.expect(matchesMakeRole(raw[0..end], tool, 0, true));
        try std.testing.expect(!matchesMakeRole(raw[0..end], tool, 3, false));
    }
    const copy = try allocator.dupe(u8, executable);
    defer allocator.free(copy);
    copy[copy.len - 1] ^= 1;
    try std.testing.expect(!matchesMakeExecutable(raw[0..end], copy));
    try std.testing.expect(!matchesMakeRole(raw[0..end], copy, 3, false));
    try std.testing.expect(!matchesMakeExecutable(raw[0..end], executable[0 .. executable.len - 1]));
    _ = try parseDevelopment(raw[0..offsets[3]]);
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw[0..end]));
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0..offsets[3]]));
    for ([_]usize{ 0, offsets[1], offsets[2], offsets[3], end - 1, end + 1, raw.len }) |length|
        try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0..length]));
    for (offsets) |at| {
        for ([_]usize{ 0, 12, 16, 32, 63 }) |field| {
            raw[at + field] ^= 1;
            try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0..end]));
            raw[at + field] ^= 1;
        }
        const length = std.mem.readInt(u32, raw[at + 8 ..][0..4], .little);
        @memset(raw[at + 8 ..][0..4], 0xff);
        try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0..end]));
        std.mem.writeInt(u32, raw[at + 8 ..][0..4], length, .little);
    }
    // A recognizable tag in the wrong position cannot change the selection.
    @memcpy(raw[offsets[1]..][0..8], "AEDEV001");
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0..end]));
    @memcpy(raw[offsets[1]..][0..8], "AEDEVGC1");
    @memcpy(raw[offsets[2]..][0..8], "AEDEVWC1");
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0..end]));
    @memcpy(raw[offsets[1]..][0..8], "AEDEVWC1");
    @memcpy(raw[offsets[2]..][0..8], "AEDEVGC1");
    // ELF ceiling and frame ceiling are independent; aggregate checks before slicing.
    const make = offsets[3];
    std.mem.writeInt(u32, raw[make + 8 ..][0..4], 320 * 1024 + 1, .little);
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0 .. end + 20 * 1024 + 1]));
    std.mem.writeInt(u32, raw[make + 8 ..][0..4], 320 * 1024 - 4096, .little);
    std.mem.writeInt(u32, raw[make + 28 ..][0..4], 352 * 1024 - 64 - (320 * 1024 - 4096) - 35151 - 3, .little);
    _ = try parseMakeDevelopment(raw[0 .. make + 352 * 1024]);
    raw[make + 28] += 1;
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0 .. make + 352 * 1024 + 1]));
}
