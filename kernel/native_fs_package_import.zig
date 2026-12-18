// SPDX-License-Identifier: BSD-2-Clause
//! Closed package query reference. Filesystem and command policy stay in Rust.
const std = @import("std");
const hash = @import("native_fs_package_hash.zig");
const elf = @import("native_elf.zig");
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
    runner: Member = std.mem.zeroes(Member),
    runner_slot: usize = 0,
    runner_data_delta: usize = 0,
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
const choices = @import("native_make_choices.zig");
pub const choice_disk_bytes = choices.disk_bytes;
pub const choice_disk_pages = choices.disk_pages;
pub const choice_make_length = choices.image_bytes;
pub fn parseChoiceDevelopment(raw: []const u8) Error!Payload {
    return parseDiskDevelopment(raw);
}
pub fn choiceDiskIndex(raw: []const u8, pins: *const [128]u8) ?usize {
    return choices.index(raw, pins);
}
pub fn matchesChoiceExecutable(reference: []const u8, bytes: []const u8) bool {
    const selected = parseChoiceDevelopment(reference) catch return false;
    for (selected.members[16..]) |member| {
        if (bytes.len == member.length and std.mem.eql(u8, bytes, reference[member.offset..][0..member.length])) return true;
    }
    return bytes.len == choice_make_length and matchesDigest(bytes, choices.image_sha256);
}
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
const cc_reference_limit = 960 * 1024;
// Leave one guard page between the largest pinned source set and the Make cache.
pub const cc_development_maximum_bytes = 1020 * 1024;
pub const zpipe_source_bytes = 113296;
pub const cc_slot_bytes = 65536;
pub const puff_source_bytes = 44300;
pub const make_cache_base = 0xb00000;
pub const make_cache_limit = 320 * 1024;
pub fn parseMakeDevelopment(raw: []const u8) Error!Payload {
    return parseBuildDevelopment(raw, false);
}
pub fn parseCcDevelopment(raw: []const u8) Error!Payload {
    return parseBuildDevelopment(raw, true);
}
fn parseBuildDevelopment(raw: []const u8, comptime cc: bool) Error!Payload {
    if (raw.len > (if (cc) cc_development_maximum_bytes else make_development_maximum_bytes)) return error.InvalidPayload;
    var result = std.mem.zeroes(Payload);
    result.raw = raw;
    result.phase = 8;
    var at: usize = 0;
    const tags = [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", if (cc) "AEDEVCC4" else "AEDEVGC1", "AEDEVMA1" };
    const notices = [_]usize{ 1286, 666, if (cc) 26428 else 18652, 35151 };
    const limits = [_]usize{ 48 * 1024, 100 * 1024, if (cc) 480 * 1024 else 196 * 1024, 352 * 1024 };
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
                if (length < 64 or length > (if (index == 3 or cc and index == 2) @as(usize, make_cache_limit) else 176 * 1024)) return error.InvalidPayload;
                result.development_members[index] = .{ .length = length, .offset = at + 64, .digest = @splat(0) };
                if (index < 3) result.members[16 + index] = result.development_members[index];
            }
            if (cc and index == 2) switch (i) {
                2 => {
                    if (length < cc_slot_bytes or length > 160 * 1024) return error.InvalidPayload;
                    result.runner = .{ .length = length, .offset = at + total, .digest = @splat(0) };
                },
                3 => {
                    if (length != 8) return error.InvalidPayload;
                    result.runner_slot = std.mem.readInt(u32, rest[total..][0..4], .little);
                    result.runner_data_delta = std.mem.readInt(u32, rest[total + 4 ..][0..4], .little);
                },
                4, 5 => if (length != 32) return error.InvalidPayload,
                else => {},
            };
            total += length;
        }
        at += total;
    }
    // Only the compiler image may append the fixed, non-executable source
    // suffix. The host and immutable Owner pin its exact bytes; it never joins
    // the executable member list used by the kernel's sealed launcher.
    const suffix = raw.len - at;
    if (suffix != 0 and (!cc or (suffix != puff_source_bytes and suffix != zpipe_source_bytes))) return error.InvalidPayload;
    if (raw.len > cc_reference_limit and suffix != zpipe_source_bytes) return error.InvalidPayload;
    if (cc) try validateRunner(raw[result.runner.offset..][0..result.runner.length], result.runner_slot, result.runner_data_delta);
    return result;
}

// The only bytes replaced in this sealed ELF are an RX slot. The Owner supplies
// a complete snapshot before normal eager loading; no writable executable view
// or later fixup is exposed to the generated program.
fn validateRunner(bytes: []const u8, slot: usize, delta: usize) Error!void {
    if (delta < cc_slot_bytes or delta > 65535 * 16 or delta % 16 != 0) return error.InvalidPayload;
    if (slot < 64 or slot > bytes.len or cc_slot_bytes > bytes.len - slot or
        !std.mem.allEqual(u8, bytes[slot..][0..cc_slot_bytes], 0)) return error.InvalidPayload;
    const image = elf.parseApplication(bytes) catch return error.InvalidPayload;
    const phoff: usize = @intCast(std.mem.readInt(u64, bytes[32..40], .little));
    const phbytes: usize = @as(usize, std.mem.readInt(u16, bytes[56..58], .little)) * 56;
    if (slot < phoff + phbytes and phoff < slot + cc_slot_bytes) return error.InvalidPayload;
    var matched = false;
    var slot_address: usize = 0;
    for (image.segments[0..image.count]) |segment| {
        if (segment.offset >= slot + cc_slot_bytes or slot >= segment.offset + segment.filesz) continue;
        if (matched or segment.flags != 5 or slot < segment.offset or
            slot - segment.offset > segment.filesz or cc_slot_bytes > segment.filesz - (slot - segment.offset))
            return error.InvalidPayload;
        matched = true;
        slot_address = segment.address + slot - segment.offset;
    }
    if (!matched) return error.InvalidPayload;
    const data_address = slot_address + delta;
    var writable = false;
    for (image.segments[0..image.count]) |segment| {
        if (data_address < segment.address or data_address >= segment.address + segment.memsz) continue;
        if (writable or segment.flags != 6 or data_address < segment.address + segment.filesz or
            cc_slot_bytes > segment.address + segment.memsz - data_address) return error.InvalidPayload;
        writable = true;
    }
    if (!writable) return error.InvalidPayload;
}

fn generatedSlot(slot: []const u8, data_delta: usize) bool {
    if (slot.len != cc_slot_bytes) return false;
    const legacy = std.mem.allEqual(u8, slot[0 .. cc_slot_bytes - 4096], 0);
    const bytes = if (legacy) slot[cc_slot_bytes - 4096 ..] else slot;
    const length: usize = std.mem.readInt(u16, bytes[8..10], .little);
    const entry: usize = std.mem.readInt(u16, bytes[10..12], .little);
    if (legacy) {
        if (!(std.mem.eql(u8, bytes[0..8], "AETC0001") or std.mem.eql(u8, bytes[0..8], "AETC0002")) or
            length == 0 or length > 4080 or entry >= length) return false;
    } else {
        if (!std.mem.eql(u8, bytes[0..8], "AETC0003") or length < 9 or length > cc_slot_bytes - 16)
            return false;
        const text: usize = std.mem.readInt(u16, bytes[16..18], .little);
        const data: usize = std.mem.readInt(u16, bytes[18..20], .little);
        const bss: usize = std.mem.readInt(u16, bytes[20..22], .little);
        const delta = std.mem.readInt(u16, bytes[22..24], .little);
        if (text == 0 or entry >= text or length != 8 + text + data or
            data + bss > cc_slot_bytes or @as(usize, delta) * 16 != data_delta) return false;
    }
    if (!std.mem.allEqual(u8, bytes[16 + length ..], 0)) return false;
    var sum: u32 = 2166136261;
    for (bytes[8..12]) |b| sum = (sum ^ b) *% 16777619;
    for (bytes[16..][0..length]) |b| sum = (sum ^ b) *% 16777619;
    return sum == std.mem.readInt(u32, bytes[12..16], .little);
}

// A compiler cannot turn its inherited input into an implicit command. The
// explicit runner selects a checked immutable snapshot with the ordinary tool
// role and receives no process or additional filesystem authority.
pub const CcLaunch = enum { ordinary, direct_tool };

// Classify by the checked image bytes. Only a direct bytecount or wc launch
// from Zsh may enter a foreground group, never a Make recipe.
pub fn ccLaunch(reference: []const u8, bytes: []const u8, args: *const @import("native_launch.zig").ImportArguments, callback: bool) ?CcLaunch {
    const selected = parseCcDevelopment(reference) catch return null;
    if (args.role != 0 and args.role != 3 or callback and args.role != 0) return null;
    // importArguments checked each string. FILE enforces names and rights.
    if (args.argc == 0) return null;
    const command = std.mem.sliceTo(args.strings[args.offsets[0]..args.used], 0);
    const compiler = selected.development_members[2];
    if (bytes.len == compiler.length and std.mem.eql(u8, bytes, reference[compiler.offset..][0..compiler.length]))
        return if (args.role == 0 and args.argc <= 10 and std.mem.eql(u8, command, "/bin/cc")) .ordinary else null;
    const runner = reference[selected.runner.offset..][0..selected.runner.length];
    const slot = selected.runner_slot;
    if (bytes.len == runner.len and args.role == 0 and args.argc <= 9 and !callback and
        std.mem.eql(u8, command, "/bin/run") and
        std.mem.eql(u8, bytes[0..slot], runner[0..slot]) and
        std.mem.eql(u8, bytes[slot + cc_slot_bytes ..], runner[slot + cc_slot_bytes ..]) and
        generatedSlot(bytes[slot..][0..cc_slot_bytes], selected.runner_data_delta)) return .ordinary;
    for ([_]usize{ 0, 1, 3 }) |i| {
        if (args.role == 3 and i != 3 or callback and i == 3) continue;
        const member = selected.development_members[i];
        if (bytes.len == member.length and std.mem.eql(u8, bytes, reference[member.offset..][0..member.length]))
            return if (i < 2 and !callback) .direct_tool else .ordinary;
    }
    return null;
}
pub fn matchesCcRole(reference: []const u8, bytes: []const u8, args: *const @import("native_launch.zig").ImportArguments, callback: bool) bool {
    return ccLaunch(reference, bytes, args, callback) != null;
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
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw[0 .. end + puff_source_bytes]));
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw[0 .. offsets[3] + puff_source_bytes]));
    try std.testing.expectError(error.InvalidPayload, parseDiskDevelopment(raw[0 .. offsets[3] + puff_source_bytes]));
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

test "compiler profile parses only its sealed rows and checks runner snapshots" {
    const alloc = std.testing.allocator;
    const row_lengths = [_]usize{ 64 + 64 + 1286 + 4, 64 + 64 + 666 + 4, 64 + 64 + 26428 + 69632 + 8 + 32 + 32, 64 + 64 + 35151 + 4 };
    var offsets: [4]usize = undefined;
    var end: usize = 0;
    for (row_lengths, 0..) |n, i| {
        offsets[i] = end;
        end += n;
    }
    const raw = try alloc.alloc(u8, end);
    defer alloc.free(raw);
    @memset(raw, 0);
    for (offsets, [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVCC4", "AEDEVMA1" }, [_]u32{ 1286, 666, 26428, 35151 }, 0..) |at, tag, notice, index| {
        @memcpy(raw[at..][0..8], tag);
        for (0..6) |i| std.mem.writeInt(u32, raw[at + 8 + i * 4 ..][0..4], 1, .little);
        std.mem.writeInt(u32, raw[at + 8 ..][0..4], 64, .little);
        std.mem.writeInt(u32, raw[at + 12 ..][0..4], notice, .little);
        raw[at + 64] = @intCast(index + 1);
    }
    const cc = offsets[2];
    for ([_]u32{ 69632, 8, 32, 32 }, 0..) |n, i| std.mem.writeInt(u32, raw[cc + 16 + i * 4 ..][0..4], n, .little);
    const runner_at = cc + 64 + 64 + 26428;
    const runner = raw[runner_at..][0..69632];
    const base = 0x200000;
    @memcpy(runner[0..8], "\x7fELF\x02\x01\x01\x00");
    std.mem.writeInt(u16, runner[16..18], 2, .little);
    std.mem.writeInt(u16, runner[18..20], 62, .little);
    std.mem.writeInt(u32, runner[20..24], 1, .little);
    std.mem.writeInt(u64, runner[24..32], base + 512, .little);
    std.mem.writeInt(u64, runner[32..40], 64, .little);
    std.mem.writeInt(u16, runner[52..54], 64, .little);
    std.mem.writeInt(u16, runner[54..56], 56, .little);
    std.mem.writeInt(u16, runner[56..58], 5, .little);
    const headers = [_][8]u64{
        .{ 6, 4, 64, base + 64, 0, 280, 280, 8 },
        .{ 1, 5, 0, base, 0, 69632, 69632, 4096 },
        .{ 7, 4, 500, base + 500, 0, 4, 4, 4 },
        .{ 0x6474e551, 6, 0, 0, 0, 0, 0, 0 },
        .{ 1, 6, 0, base + 135168, 0, 0, 65536, 4096 },
    };
    for (headers, 0..) |h, i| {
        const at = 64 + i * 56;
        std.mem.writeInt(u32, runner[at..][0..4], @intCast(h[0]), .little);
        std.mem.writeInt(u32, runner[at + 4 ..][0..4], @intCast(h[1]), .little);
        for (h[2..], 0..) |v, j| std.mem.writeInt(u64, runner[at + 8 + j * 8 ..][0..8], v, .little);
    }
    std.mem.writeInt(u32, raw[runner_at + 69632 ..][0..4], 4096, .little);
    std.mem.writeInt(u32, raw[runner_at + 69632 + 4 ..][0..4], 131072, .little);
    const data = try parseCcDevelopment(raw);
    try std.testing.expectEqual(@as(usize, 131072), data.runner_data_delta);
    try std.testing.expectEqual(runner_at, data.runner.offset);
    try std.testing.expectEqual(@as(usize, 4096), data.runner_slot);
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(raw));
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(raw));
    var args = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
    args.argc = 1;
    args.used = 8;
    @memcpy(args.strings[0..8], "/bin/cc\x00");
    const compiler = raw[cc + 64 ..][0..64];
    try std.testing.expectEqual(CcLaunch.ordinary, ccLaunch(raw, compiler, &args, false).?);
    for (offsets[0..2]) |at| {
        const tool = raw[at + 64 ..][0..64];
        try std.testing.expectEqual(CcLaunch.direct_tool, ccLaunch(raw, tool, &args, false).?);
        try std.testing.expectEqual(CcLaunch.ordinary, ccLaunch(raw, tool, &args, true).?);
    }
    try std.testing.expectEqual(CcLaunch.ordinary, ccLaunch(raw, raw[offsets[3] + 64 ..][0..64], &args, false).?);
    try std.testing.expect(matchesCcRole(raw, compiler, &args, true));
    args.role = 3;
    try std.testing.expect(!matchesCcRole(raw, compiler, &args, false));
    args.role = 0;
    args.argc = 10;
    try std.testing.expect(matchesCcRole(raw, compiler, &args, true));
    args.argc = 11;
    try std.testing.expect(!matchesCcRole(raw, compiler, &args, false));
    args.argc = 1;
    @memcpy(args.strings[0..8], "/bin/no\x00");
    try std.testing.expect(!matchesCcRole(raw, compiler, &args, false));
    args.used = 9;
    @memcpy(args.strings[0..9], "/bin/run\x00");
    const snapshot = try alloc.dupe(u8, runner);
    defer alloc.free(snapshot);
    const slot = snapshot[65536..][0..4096];
    @memcpy(slot[0..8], "AETC0001");
    std.mem.writeInt(u16, slot[8..10], 1, .little);
    slot[16] = 0xc3;
    var sum: u32 = 2166136261;
    for (slot[8..12]) |b| sum = (sum ^ b) *% 16777619;
    sum = (sum ^ slot[16]) *% 16777619;
    std.mem.writeInt(u32, slot[12..16], sum, .little);
    try std.testing.expect(matchesCcRole(raw, snapshot, &args, false));
    slot[7] = '2';
    args.argc = 9;
    try std.testing.expectEqual(CcLaunch.ordinary, ccLaunch(raw, snapshot, &args, false).?);
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, true));
    args.argc = 10;
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
    args.argc = 1;
    slot[7] = '3';
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
    slot[7] = '1';
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, true));
    try std.testing.expect(!matchesCcRole(raw, runner, &args, false));
    for ([_]usize{ 0, 4095, 4096, 65535, 65536, 65544, 65546, 65548, 65552, 65553, 69631 }) |at| {
        snapshot[at] ^= 1;
        try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
        snapshot[at] ^= 1;
    }
    try std.testing.expect(!matchesCcRole(raw, snapshot[0..69631], &args, false));
    for ([_]u16{ 0, 4081, 65535 }) |length| {
        std.mem.writeInt(u16, slot[8..10], length, .little);
        try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
    }
    std.mem.writeInt(u16, slot[8..10], 1, .little);
    std.mem.writeInt(u16, slot[10..12], 1, .little);
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
    std.mem.writeInt(u16, slot[10..12], 0, .little);
    @memset(slot[16..], 0xc3);
    std.mem.writeInt(u16, slot[8..10], 4080, .little);
    std.mem.writeInt(u16, slot[10..12], 4079, .little);
    sum = 2166136261;
    for (slot[8..12]) |b| sum = (sum ^ b) *% 16777619;
    for (slot[16..]) |b| sum = (sum ^ b) *% 16777619;
    std.mem.writeInt(u32, slot[12..16], sum, .little);
    try std.testing.expect(matchesCcRole(raw, snapshot, &args, false));
    args.role = 3;
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
    args.role = 0;
    @memset(snapshot[4096..][0..cc_slot_bytes], 0);
    const current = snapshot[4096..][0..cc_slot_bytes];
    @memcpy(current[0..8], "AETC0003");
    std.mem.writeInt(u16, current[8..10], 9, .little);
    std.mem.writeInt(u16, current[16..18], 1, .little);
    std.mem.writeInt(u16, current[20..22], 65535, .little);
    std.mem.writeInt(u16, current[22..24], 8192, .little);
    current[24] = 0xc3;
    testGeneratedChecksum(current);
    try std.testing.expect(matchesCcRole(raw, snapshot, &args, false));
    std.mem.writeInt(u16, current[22..24], 8193, .little);
    testGeneratedChecksum(current);
    try std.testing.expect(!matchesCcRole(raw, snapshot, &args, false));
    for (offsets) |at| {
        for ([_]usize{ 0, 12, 32, 63 }) |field| {
            raw[at + field] ^= 1;
            try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
            raw[at + field] ^= 1;
        }
    }
    runner[4096] = 1;
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    runner[4096] = 0;
    for ([_]u32{ 0, 64, 4097, 0xffffffff }) |offset| {
        std.mem.writeInt(u32, raw[runner_at + 69632 ..][0..4], offset, .little);
        try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    }
    std.mem.writeInt(u32, raw[runner_at + 69632 ..][0..4], 4096, .little);
    std.mem.writeInt(u32, runner[64 + 56 + 4 ..][0..4], 6, .little);
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    std.mem.writeInt(u32, runner[64 + 56 + 4 ..][0..4], 5, .little);
    // A virtual-disjoint writable segment cannot alias the runner's code bytes.
    std.mem.writeInt(u16, runner[56..58], 6, .little);
    std.mem.writeInt(u64, runner[64 + 32 ..][0..8], 336, .little);
    std.mem.writeInt(u64, runner[64 + 40 ..][0..8], 336, .little);
    const alias = [_]u64{ 1, 6, 4096, base + 262144, 0, 4096, 4096, 4096 };
    const alias_at = 64 + 5 * 56;
    std.mem.writeInt(u32, runner[alias_at..][0..4], 1, .little);
    std.mem.writeInt(u32, runner[alias_at + 4 ..][0..4], 6, .little);
    for (alias[2..], 0..) |v, j| std.mem.writeInt(u64, runner[alias_at + 8 + j * 8 ..][0..8], v, .little);
    _ = try elf.parseApplication(runner);
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    @memset(runner[alias_at..][0..56], 0);
    std.mem.writeInt(u16, runner[56..58], 5, .little);
    std.mem.writeInt(u64, runner[64 + 32 ..][0..8], 280, .little);
    std.mem.writeInt(u64, runner[64 + 40 ..][0..8], 280, .little);
    for ([_]usize{ 16, 20, 24, 28 }) |field| {
        raw[cc + field] ^= 1;
        try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
        raw[cc + field] ^= 1;
    }
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw[0 .. raw.len - 1]));
    _ = try parseCcDevelopment(raw);
    @memcpy(raw[cc..][0..8], "AEDEVCC1");
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    @memcpy(raw[cc..][0..8], "AEDEVCC4");

    for ([_]*const [8]u8{ "AEDEVCC2", "AEDEVCC3" }) |tag| {
        @memcpy(raw[cc..][0..8], tag);
        try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    }
    @memcpy(raw[cc..][0..8], "AEDEVCC4");
    for ([_]u32{ 0, 65535, 65536, 131071, 131088, 65535 * 16 + 16 }) |delta| {
        std.mem.writeInt(u32, raw[runner_at + 69632 + 4 ..][0..4], delta, .little);
        try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(raw));
    }
    std.mem.writeInt(u32, raw[runner_at + 69632 + 4 ..][0..4], 131072, .little);
    _ = try parseCcDevelopment(raw);

    const with_puff = try alloc.alloc(u8, raw.len + puff_source_bytes + 1);
    defer alloc.free(with_puff);
    @memcpy(with_puff[0..raw.len], raw);
    @memset(with_puff[raw.len..], 0x50);
    const sourced = try parseCcDevelopment(with_puff[0 .. with_puff.len - 1]);
    try std.testing.expectEqual((try parseCcDevelopment(raw)).development_members, sourced.development_members);
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(with_puff));
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(with_puff[0 .. with_puff.len - 2]));
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(with_puff[0 .. with_puff.len - 1]));
    try std.testing.expectError(error.InvalidPayload, parseDevelopment(with_puff[0 .. with_puff.len - 1]));
    try std.testing.expectError(error.InvalidPayload, parseDiskDevelopment(with_puff[0 .. with_puff.len - 1]));

    // Exercise the complete 960 KiB reference without enlarging Make admission.
    const extended = try alloc.alloc(u8, cc_development_maximum_bytes + 1);
    defer alloc.free(extended);
    @memset(extended, 0);
    const capacities = [_]usize{ 48 * 1024, 100 * 1024, 460 * 1024, 352 * 1024 };
    var out: usize = 0;
    for (offsets, row_lengths, capacities, 0..) |at, n, capacity, index| {
        if (index != 2) {
            @memcpy(extended[out..][0..n], raw[at..][0..n]);
            const tail = std.mem.readInt(u32, extended[out + 28 ..][0..4], .little);
            std.mem.writeInt(u32, extended[out + 28 ..][0..4], @intCast(tail + capacity - n), .little);
        } else {
            const extended_runner = 131072;
            const compiler_bytes = capacity - (64 + 26428 + extended_runner + 8 + 32 + 32);
            @memcpy(extended[out..][0..64], raw[at..][0..64]);
            std.mem.writeInt(u32, extended[out + 8 ..][0..4], @intCast(compiler_bytes), .little);
            std.mem.writeInt(u32, extended[out + 16 ..][0..4], extended_runner, .little);
            const next_runner = out + 64 + compiler_bytes + 26428;
            @memcpy(extended[next_runner..][0..69632], runner);
            std.mem.writeInt(u32, extended[next_runner + extended_runner ..][0..4], 4096, .little);
            std.mem.writeInt(u32, extended[next_runner + extended_runner + 4 ..][0..4], 131072, .little);
        }
        out += capacity;
    }
    try std.testing.expectEqual(cc_reference_limit, out);
    try std.testing.expectEqual(@as(usize, 240), (try parseCcDevelopment(extended[0..out])).pages());
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(extended[0 .. out + 1]));
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(extended[0 .. out + puff_source_bytes]));
    // Only the decoder suffix may use the additional read-only pages.
    const last = out - capacities[3];
    const tail = extended[last + 28 ..][0..4];
    const reduction = cc_reference_limit + zpipe_source_bytes - cc_development_maximum_bytes;
    std.mem.writeInt(u32, tail, std.mem.readInt(u32, tail, .little) - reduction, .little);
    const full = extended[0..cc_development_maximum_bytes];
    const decoder = try parseCcDevelopment(full);
    try std.testing.expectEqual(@as(usize, 255), decoder.pages());
    try std.testing.expectEqual(make_cache_base, reference_base + (decoder.pages() + 1) * 4096);
    try std.testing.expectEqual(sourced.development_members[3].length, decoder.development_members[3].length);
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(full[0 .. full.len - 1]));
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(full));
    try std.testing.expectError(error.InvalidPayload, parseCcDevelopment(extended));
    try std.testing.expectError(error.InvalidPayload, parseMakeDevelopment(extended[0..out]));
}

fn testGeneratedChecksum(slot: []u8) void {
    const length = std.mem.readInt(u16, slot[8..10], .little);
    var sum: u32 = 2166136261;
    for (slot[8..12]) |b| sum = (sum ^ b) *% 16777619;
    for (slot[16..][0..length]) |b| sum = (sum ^ b) *% 16777619;
    std.mem.writeInt(u32, slot[12..16], sum, .little);
}

test "generated records admit a full 64 KiB file and private data without wrapping u16 fields" {
    var slot: [65536]u8 = @splat(0);
    @memcpy(slot[0..8], "AETC0003");
    std.mem.writeInt(u16, slot[8..10], 65520, .little);
    std.mem.writeInt(u16, slot[10..12], 65510, .little);
    std.mem.writeInt(u16, slot[16..18], 65511, .little);
    std.mem.writeInt(u16, slot[18..20], 1, .little);
    std.mem.writeInt(u16, slot[20..22], 65535, .little);
    std.mem.writeInt(u16, slot[22..24], 8192, .little);
    @memset(slot[24..], 0xc3);
    testGeneratedChecksum(&slot);
    try std.testing.expect(generatedSlot(&slot, 131072));
    std.mem.writeInt(u16, slot[16..18], 65510, .little);
    std.mem.writeInt(u16, slot[18..20], 2, .little);
    testGeneratedChecksum(&slot);
    try std.testing.expect(!generatedSlot(&slot, 131072));
}

test "generated data records require bounded text data and zero fill" {
    var slot: [65536]u8 = @splat(0);
    @memcpy(slot[0..8], "AETC0003");
    std.mem.writeInt(u16, slot[8..10], 6008, .little);
    std.mem.writeInt(u16, slot[10..12], 4999, .little);
    std.mem.writeInt(u16, slot[16..18], 5000, .little);
    std.mem.writeInt(u16, slot[18..20], 1000, .little);
    std.mem.writeInt(u16, slot[20..22], 64536, .little);
    std.mem.writeInt(u16, slot[22..24], 8192, .little);
    @memset(slot[24..6024], 0xc3);
    testGeneratedChecksum(&slot);
    try std.testing.expect(generatedSlot(&slot, 131072));
    for ([_]usize{ 0, 7, 8, 10, 12, 16, 18, 20, 22, 24, 6023, 65535 }) |at| {
        slot[at] ^= 1;
        try std.testing.expect(!generatedSlot(&slot, 131072));
        slot[at] ^= 1;
    }
    for ([_][2]u16{ .{ 8, 6007 }, .{ 8, 65521 }, .{ 10, 5000 }, .{ 16, 0 }, .{ 18, 1001 }, .{ 20, 64537 }, .{ 22, 0 } }) |change| {
        const at = change[0];
        const prior = std.mem.readInt(u16, slot[at..][0..2], .little);
        std.mem.writeInt(u16, slot[at..][0..2], change[1], .little);
        if (change[0] != 8 or change[1] <= slot.len - 16) testGeneratedChecksum(&slot);
        try std.testing.expect(!generatedSlot(&slot, 131072));
        std.mem.writeInt(u16, slot[at..][0..2], prior, .little);
    }
    testGeneratedChecksum(&slot);
    try std.testing.expect(generatedSlot(&slot, 131072));
    try std.testing.expect(!generatedSlot(slot[0..65535], 131072));
    try std.testing.expect(!generatedSlot(&slot, 131088));
    @memset(&slot, 0);
    @memcpy(slot[0..8], "AETC0003");
    std.mem.writeInt(u16, slot[8..10], 65520, .little);
    std.mem.writeInt(u16, slot[10..12], 65510, .little);
    std.mem.writeInt(u16, slot[16..18], 65511, .little);
    std.mem.writeInt(u16, slot[18..20], 1, .little);
    std.mem.writeInt(u16, slot[20..22], 65535, .little);
    std.mem.writeInt(u16, slot[22..24], 8192, .little);
    @memset(slot[24..], 0xc3);
    testGeneratedChecksum(&slot);
    try std.testing.expect(generatedSlot(&slot, 131072));
    std.mem.writeInt(u16, slot[16..18], 65510, .little);
    std.mem.writeInt(u16, slot[18..20], 2, .little);
    testGeneratedChecksum(&slot);
    try std.testing.expect(!generatedSlot(&slot, 131072));
}
