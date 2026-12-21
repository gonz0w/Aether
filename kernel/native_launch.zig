// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf.zig");
pub const record_size = 272;
pub const Arguments = struct { argc: usize, envc: usize, strings: [8][32]u8 };
pub const Error = error{InvalidLaunch};
pub fn arguments(raw: *const [record_size]u8) Error!Arguments {
    const argc = std.mem.readInt(u64, raw[0..8], .little);
    const envc = std.mem.readInt(u64, raw[8..16], .little);
    if (argc == 0 or argc > 4 or envc > 4) return error.InvalidLaunch;
    var result = Arguments{ .argc = @intCast(argc), .envc = @intCast(envc), .strings = undefined };
    for (&result.strings, 0..) |*s, i| {
        @memcpy(s, raw[16 + i * 32 ..][0..32]);
        if ((i < argc or (i >= 4 and i - 4 < envc)) and std.mem.indexOfScalar(u8, s, 0) == null) return error.InvalidLaunch;
    }
    return result;
}
pub const package_record_size = 400;
pub const PackageArguments = struct { argc: usize, envc: usize, strings: [12][32]u8 };
/// The separately selected package launch record reserves eight argv slots,
/// followed by four environment slots. Command identity remains Owner policy.
pub fn packageArguments(raw: *const [package_record_size]u8) Error!PackageArguments {
    const argc = std.mem.readInt(u64, raw[0..8], .little);
    const envc = std.mem.readInt(u64, raw[8..16], .little);
    if (argc == 0 or argc > 8 or envc > 4) return error.InvalidLaunch;
    var result = PackageArguments{ .argc = @intCast(argc), .envc = @intCast(envc), .strings = undefined };
    for (&result.strings, 0..) |*s, i| {
        @memcpy(s, raw[16 + i * 32 ..][0..32]);
        const active = i < argc or (i >= 8 and i - 8 < envc);
        if (active) {
            const end = std.mem.indexOfScalar(u8, s, 0) orelse return error.InvalidLaunch;
            if ((i == 0 and end == 0) or !std.mem.allEqual(u8, s[end..], 0)) return error.InvalidLaunch;
        } else if (!std.mem.allEqual(u8, s, 0)) return error.InvalidLaunch;
    }
    return result;
}
pub const query_record_size = 512;
pub const QueryArguments = struct {
    argc: usize,
    envc: usize,
    used: usize,
    offsets: [30]u16,
    strings: [384]u8,
};
/// Closed package queries use a canonical packed vector. Offsets must describe
/// every active string exactly once, with no aliases or unvalidated gaps.
pub fn queryArguments(raw: *const [query_record_size]u8) Error!QueryArguments {
    const argc = std.mem.readInt(u16, raw[0..2], .little);
    const envc = std.mem.readInt(u16, raw[2..4], .little);
    const used = std.mem.readInt(u16, raw[4..6], .little);
    if (argc == 0 or argc > 20 or envc > 10 or used > 384 or
        std.mem.readInt(u16, raw[6..8], .little) != 1 or
        !std.mem.allEqual(u8, raw[8..16], 0) or
        !std.mem.allEqual(u8, raw[76..128], 0) or
        !std.mem.allEqual(u8, raw[128 + @as(usize, used) ..], 0))
        return error.InvalidLaunch;
    var result = QueryArguments{ .argc = argc, .envc = envc, .used = used, .offsets = undefined, .strings = undefined };
    @memcpy(&result.strings, raw[128..512]);
    var next: usize = 0;
    for (&result.offsets, 0..) |*offset, i| {
        offset.* = std.mem.readInt(u16, raw[16 + i * 2 ..][0..2], .little);
        const active = i < argc or (i >= 20 and i - 20 < envc);
        if (!active) {
            if (offset.* != 0) return error.InvalidLaunch;
            continue;
        }
        if (offset.* != next or next >= used) return error.InvalidLaunch;
        const length = std.mem.indexOfScalar(u8, result.strings[next..used], 0) orelse return error.InvalidLaunch;
        if ((i == 0 and length == 0) or length + 1 > (if (i < 20) @as(usize, 160) else 32))
            return error.InvalidLaunch;
        next += length + 1;
    }
    if (next != used) return error.InvalidLaunch;
    return result;
}
pub const import_record_size = 1152;
pub const ImportArguments = struct {
    argc: usize,
    envc: usize,
    used: usize,
    role: u16,
    offsets: [32]u16,
    strings: [1024]u8,
};
/// Closed package queries use a canonical packed vector. Offsets must describe
/// every active string exactly once, with no aliases or unvalidated gaps.
pub fn importArguments(raw: *const [import_record_size]u8) Error!ImportArguments {
    const argc = std.mem.readInt(u16, raw[0..2], .little);
    const envc = std.mem.readInt(u16, raw[2..4], .little);
    const used = std.mem.readInt(u16, raw[4..6], .little);
    const role = std.mem.readInt(u16, raw[8..10], .little);
    if ((role != 0 and role != 3) or argc == 0 or argc > 20 or envc > 12 or used > 1024 or
        std.mem.readInt(u16, raw[6..8], .little) != 1 or
        !std.mem.allEqual(u8, raw[10..16], 0) or
        !std.mem.allEqual(u8, raw[80..128], 0) or
        !std.mem.allEqual(u8, raw[128 + @as(usize, used) ..], 0))
        return error.InvalidLaunch;
    var result = ImportArguments{ .argc = argc, .envc = envc, .used = used, .role = role, .offsets = undefined, .strings = undefined };
    @memcpy(&result.strings, raw[128..1152]);
    var next: usize = 0;
    for (&result.offsets, 0..) |*offset, i| {
        offset.* = std.mem.readInt(u16, raw[16 + i * 2 ..][0..2], .little);
        const active = i < argc or (i >= 20 and i - 20 < envc);
        if (!active) {
            if (offset.* != 0) return error.InvalidLaunch;
            continue;
        }
        if (offset.* != next or next >= used) return error.InvalidLaunch;
        const length = std.mem.indexOfScalar(u8, result.strings[next..used], 0) orelse return error.InvalidLaunch;
        if ((i == 0 and length == 0) or length + 1 > (if (i < 20) @as(usize, 160) else 80))
            return error.InvalidLaunch;
        next += length + 1;
    }
    if (next != used) return error.InvalidLaunch;
    return result;
}
// The desktop retains the startup mapping and its packed entry ABI. Only
// the lower part of this private 8 MiB reservation faults in on demand.
pub const desktop_stack_start = 0x08000000;
pub const desktop_stack_low = desktop_stack_start + 16 * 4096 - 8 * 1024 * 1024;
pub const launch_stack_pointer = 0x0800c000;
pub const launch_data_address = 0x0800e000;
pub const launch_strings_address = launch_data_address + 256;
// The existing 64-byte application startup record starts at data+512.
pub const package_launch_strings_address = launch_data_address + 576;
pub const StackAuxiliary = struct {
    thread: ?u64 = null,
    memory: ?u64 = null,
    reader: ?u64 = null,
    writer: ?u64 = null,
    startup: ?struct { tag: u64, address: u64 } = null,
};
pub const StackWords = struct {
    words: [72]u64 = @splat(0),
    len: usize = 0,
    fn append(self: *StackWords, value: u64) void {
        self.words[self.len] = value;
        self.len += 1;
    }
    fn pair(self: *StackWords, tag: u64, value: u64) void {
        self.append(tag);
        self.append(value);
    }
};
pub fn stack(args: *const Arguments, image: *const elf.Image, auxiliary: StackAuxiliary) Error!StackWords {
    return stackWords(4, launch_strings_address, args.argc, args.envc, image, auxiliary);
}
pub fn packageStack(args: *const PackageArguments, image: *const elf.Image, auxiliary: StackAuxiliary) Error!StackWords {
    return stackWords(8, package_launch_strings_address, args.argc, args.envc, image, auxiliary);
}
pub fn queryStack(args: *const QueryArguments, image: *const elf.Image, auxiliary: StackAuxiliary) Error!StackWords {
    if (args.argc == 0 or args.argc > 20 or args.envc > 10) return error.InvalidLaunch;
    var result = StackWords{};
    result.append(args.argc);
    for (0..args.argc) |i| result.append(package_launch_strings_address + @as(usize, args.offsets[i]));
    result.append(0);
    for (0..args.envc) |i| result.append(package_launch_strings_address + @as(usize, args.offsets[20 + i]));
    result.append(0);
    appendAuxiliary(&result, image, auxiliary, package_launch_strings_address);
    return result;
}
pub fn importStack(args: *const ImportArguments, image: *const elf.Image, auxiliary: StackAuxiliary) Error!StackWords {
    if (args.argc == 0 or args.argc > 20 or args.envc > 12) return error.InvalidLaunch;
    var result = StackWords{};
    result.append(args.argc);
    for (0..args.argc) |i| result.append(package_launch_strings_address + @as(usize, args.offsets[i]));
    result.append(0);
    for (0..args.envc) |i| result.append(package_launch_strings_address + @as(usize, args.offsets[20 + i]));
    result.append(0);
    appendAuxiliary(&result, image, auxiliary, package_launch_strings_address);
    return result;
}
fn appendAuxiliary(result: *StackWords, image: *const elf.Image, auxiliary: StackAuxiliary, strings: usize) void {
    const aux = [_]u64{ 3, image.phdr, 4, 56, 5, image.phnum, 6, 4096, 9, image.entry, 11, 1000, 12, 1000, 13, 1000, 14, 1000, 23, 0, 25, launch_data_address + 128, 31, strings };
    for (aux) |value| result.append(value);
    if (auxiliary.memory) |cap| result.pair(0xa000, cap);
    if (auxiliary.reader) |cap| result.pair(0xa001, cap);
    if (auxiliary.writer) |cap| result.pair(0xa002, cap);
    if (auxiliary.thread) |cap| result.pair(0xa006, cap);
    if (auxiliary.startup) |startup| result.pair(startup.tag, startup.address);
    result.pair(0, 0);
}
fn stackWords(comptime argv_slots: usize, comptime strings: usize, argc: usize, envc: usize, image: *const elf.Image, auxiliary: StackAuxiliary) Error!StackWords {
    if (argc == 0 or argc > argv_slots or envc > 4) return error.InvalidLaunch;
    var result = StackWords{};
    result.append(argc);
    for (0..argc) |i| result.append(strings + i * 32);
    result.append(0);
    for (0..envc) |i| result.append(strings + (argv_slots + i) * 32);
    result.append(0);
    appendAuxiliary(&result, image, auxiliary, strings);
    return result;
}
pub const Bundle = struct { images: [3][]const u8, supervisor: []const u8, entropy: []const u8 };
pub fn bundle(raw: []const u8) Error!Bundle {
    if (raw.len >= 8 and (std.mem.eql(u8, raw[0..8], "AENSI001") or std.mem.eql(u8, raw[0..8], "AENPG001") or std.mem.eql(u8, raw[0..8], "AENMX001") or std.mem.eql(u8, raw[0..8], "AENMX002") or std.mem.eql(u8, raw[0..8], "AENMX003"))) {
        return threeImageBundle(raw, 80);
    }
    if (raw.len < 56 or (!std.mem.eql(u8, raw[0..8], "AENEX001") and !std.mem.eql(u8, raw[0..8], "AENCH001") and !std.mem.eql(u8, raw[0..8], "AENFS001") and !std.mem.eql(u8, raw[0..8], "AENIN001") and !std.mem.eql(u8, raw[0..8], "AENIN002") and !std.mem.eql(u8, raw[0..8], "AENIN003") and !std.mem.eql(u8, raw[0..8], "AENCO001") and !std.mem.eql(u8, raw[0..8], "AENSC003"))) return error.InvalidLaunch;
    const a: usize = std.mem.readInt(u32, raw[8..12], .little);
    const b: usize = std.mem.readInt(u32, raw[12..16], .little);
    const c: usize = std.mem.readInt(u32, raw[16..20], .little);
    if (a == 0 or a > 1024 * 1024 or b == 0 or b > 1024 * 1024 or c == 0 or c > (if (std.mem.eql(u8, raw[0..8], "AENIN003")) @as(usize, 16384) else if (std.mem.eql(u8, raw[0..8], "AENIN002")) @as(usize, 8192) else 4096) or std.mem.readInt(u32, raw[20..24], .little) != 0 or raw.len != 56 + a + b + c) return error.InvalidLaunch;
    return .{ .images = .{ raw[56..][0..a], raw[56 + a ..][0..b], &.{} }, .supervisor = raw[56 + a + b ..], .entropy = raw[24..56] };
}
/// The isolated firewall profile alone accepts five startup entropy blocks.
/// Three images serve five separate worker address spaces.
pub fn firewallBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENFW001")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, 4096, 1024 * 1024);
}

/// Two rounds of five isolated workers. The second service has fresh private
/// identity material. This entry never accepts a one-shot envelope.
pub fn firewallRestartBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENFW002")) return error.InvalidLaunch;
    const result = try threeImageBundleLimit(raw, 192, 4096, 1024 * 1024);
    for (0..10) |i| {
        const seed = result.entropy[i * 16 ..][0..16];
        if (std.mem.allEqual(u8, seed, 0)) return error.InvalidLaunch;
        for (0..i) |j| if (std.mem.eql(u8, seed, result.entropy[j * 16 ..][0..16])) return error.InvalidLaunch;
    }
    const first = std.mem.readInt(u64, result.entropy[16..24], .little);
    const second = std.mem.readInt(u64, result.entropy[96..104], .little);
    if (first == 0 or second == 0 or first == second) return error.InvalidLaunch;
    return result;
}

/// Candidate five-worker envelope only. The normal bundle/start path continues
/// to reject this magic until the separate native capacity profile is qualified.
pub fn pipelineBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or (!std.mem.eql(u8, raw[0..8], "AENMX004") and !std.mem.eql(u8, raw[0..8], "AENMX005") and !std.mem.eql(u8, raw[0..8], "AENMX006") and !std.mem.eql(u8, raw[0..8], "AENMX007") and !std.mem.eql(u8, raw[0..8], "AENMX008") and !std.mem.eql(u8, raw[0..8], "AENMX009"))) return error.InvalidLaunch;
    return threeImageBundle(raw, 112);
}

fn threeImageBundle(raw: []const u8, header: usize) Error!Bundle {
    const limit: usize = if (raw.len >= 8 and (std.mem.eql(u8, raw[0..8], "AENMX005") or std.mem.eql(u8, raw[0..8], "AENMX006") or std.mem.eql(u8, raw[0..8], "AENMX007") or std.mem.eql(u8, raw[0..8], "AENMX008") or std.mem.eql(u8, raw[0..8], "AENMX009"))) 24576 else if (raw.len >= 8 and !std.mem.eql(u8, raw[0..8], "AENMX001") and !std.mem.eql(u8, raw[0..8], "AENPG001")) 16384 else 8192;
    return threeImageBundleLimit(raw, header, limit, 1024 * 1024);
}
/// Only the separately selected ABI31 filesystem owner accepts this nested wire.
pub fn ownerStackBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX010")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").owner_stack_code_limit, 1024 * 1024);
}
/// Selected application composition only; old bundle entry points reject it.
pub fn applicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX011")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").owner_stack_code_limit, elf.application_limits.file_bytes);
}
/// Three fixed desktop caches: WM, module and reserved future helper.
/// The input cannot opt an ordinary launch into the desktop allowance.
pub fn desktopBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX013")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").desktop_owner_code_limit, elf.desktop_limits.file_bytes);
}
/// Same application wire, only under the validated external-Zsh selection.
pub fn externalApplicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX011")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").zsh_external_owner_code_limit, elf.application_limits.file_bytes);
}
/// Same wire, only under the validated home-redirection operator selection.
pub fn homeRedirectionApplicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX011")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").zsh_home_redirection_owner_code_limit, elf.application_limits.file_bytes);
}
/// Only the kernel-selected operator note composition may use the 88 KiB ceiling.
pub fn operatorNoteApplicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX011")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").zsh_operator_note_owner_code_limit, elf.application_limits.file_bytes);
}
/// Selected bytecount trial only, within the existing Owner backing.
pub fn bytecountApplicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX011")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 112, @import("arch/x86_64/native_fs_roles.zig").bytecount_owner_code_limit, elf.application_limits.file_bytes);
}
/// Kernel-selected import composition reserves entropy for all ten non-engine domains.
pub fn importApplicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX012")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 192, @import("arch/x86_64/native_import_roles.zig").owner_code_limit, elf.application_limits.file_bytes);
}
/// Selected compiler image alone permits the larger filesystem Owner.
pub fn ccApplicationBundle(raw: []const u8) Error!Bundle {
    if (raw.len < 8 or !std.mem.eql(u8, raw[0..8], "AENMX012")) return error.InvalidLaunch;
    return threeImageBundleLimit(raw, 192, @import("arch/x86_64/native_import_roles.zig").cc_owner_code_limit, elf.application_limits.file_bytes);
}
fn threeImageBundleLimit(raw: []const u8, header: usize, limit: usize, image_limit: usize) Error!Bundle {
    if (raw.len < header) return error.InvalidLaunch;
    const a: usize = std.mem.readInt(u32, raw[8..12], .little);
    const b: usize = std.mem.readInt(u32, raw[12..16], .little);
    const c: usize = std.mem.readInt(u32, raw[16..20], .little);
    const d: usize = std.mem.readInt(u32, raw[20..24], .little);
    if (a == 0 or a > image_limit or b == 0 or b > image_limit or c == 0 or c > image_limit or d == 0 or d > limit or std.mem.readInt(u64, raw[24..32], .little) != 0 or raw.len != header + a + b + c + d) return error.InvalidLaunch;
    return .{ .images = .{ raw[header..][0..a], raw[header + a ..][0..b], raw[header + a + b ..][0..c] }, .supervisor = raw[header + a + b + c ..], .entropy = raw[32..header] };
}

// Actual loader backing includes the fixed sixteen-page main stack. The parser
// separately checks flags/overlap/layout; this checks a selected owner's budget.
pub fn backingPages(image: *const elf.Image) Error!usize {
    if (image.count > image.segments.len) return error.InvalidLaunch;
    var count: usize = 16;
    for (image.segments[0..image.count]) |segment| {
        const bytes = std.math.add(usize, segment.address % 4096, segment.memsz) catch return error.InvalidLaunch;
        const rounded = std.math.add(usize, bytes, 4095) catch return error.InvalidLaunch;
        count = std.math.add(usize, count, rounded / 4096) catch return error.InvalidLaunch;
    }
    return count;
}

// Preflight actual loader limits, beyond generic ELF syntax. No runtime reparse.
pub fn layout(image: *const elf.Image) Error!void {
    var tables: [32]usize = undefined;
    tables[0] = 0x08000000 / (2 * 1024 * 1024);
    var count: usize = 1;
    for (image.segments[0..image.count]) |s| {
        const end = s.address + s.memsz; // Generic parser already bounds arithmetic.
        if (end >= 0x10000000 or (s.address < 0x08010000 and end > 0x08000000)) return error.InvalidLaunch;
        var page = s.address & ~@as(usize, 4095);
        while (page < end) : (page += 4096) {
            const index = page / (2 * 1024 * 1024);
            if (std.mem.indexOfScalar(usize, tables[0..count], index) == null) {
                if (count == tables.len) return error.InvalidLaunch;
                tables[count] = index;
                count += 1;
            }
        }
    }
}
test "launch arguments validate counts and active terminators" {
    var raw = [_]u8{0} ** record_size;
    try std.testing.expectError(error.InvalidLaunch, arguments(&raw));
    raw[0] = 4;
    raw[8] = 4;
    _ = try arguments(&raw);
    @memset(raw[16..48], 'x');
    try std.testing.expectError(error.InvalidLaunch, arguments(&raw));
    raw[47] = 0;
    _ = try arguments(&raw);
    raw[8] = 5;
    try std.testing.expectError(error.InvalidLaunch, arguments(&raw));
}
test "package launch separates eight arguments from four environment entries" {
    var raw = [_]u8{0} ** package_record_size;
    std.mem.writeInt(u64, raw[0..8], 8, .little);
    std.mem.writeInt(u64, raw[8..16], 4, .little);
    const calls = [_][8][]const u8{
        .{ "awk", "-v", "mode=record", "-v", "expected=bytecount", "-f", "mk/state-schema.awk", "/pkg/package.tsv" },
        .{ "awk", "-v", "mode=list", "-v", "query=", "-f", "mk/state-views.awk", "/pkg/database" },
    };
    const environment = [_][]const u8{ "PATH=/pkg/bin", "LC_ALL=C", "HOME=/pkg", "PWD=/pkg" };
    for (calls) |call| {
        @memset(raw[16..], 0);
        for (call, 0..) |value, i| @memcpy(raw[16 + i * 32 ..][0..value.len], value);
        for (environment, 0..) |value, i| @memcpy(raw[272 + i * 32 ..][0..value.len], value);
        const parsed = try packageArguments(&raw);
        try std.testing.expectEqual(@as(usize, 8), parsed.argc);
        try std.testing.expectEqual(@as(usize, 4), parsed.envc);
        for (call, 0..) |value, i| try std.testing.expectEqualStrings(value, std.mem.sliceTo(&parsed.strings[i], 0));
        for (environment, 0..) |value, i| try std.testing.expectEqualStrings(value, std.mem.sliceTo(&parsed.strings[8 + i], 0));
        try std.testing.expectError(error.InvalidLaunch, arguments(raw[0..record_size]));
    }
}
test "package launch checks complete counts and every active string terminator" {
    var raw = [_]u8{0} ** package_record_size;
    raw[16] = 'a';
    for ([_]u64{ 0, 9, std.math.maxInt(u64) }) |argc| {
        std.mem.writeInt(u64, raw[0..8], argc, .little);
        try std.testing.expectError(error.InvalidLaunch, packageArguments(&raw));
    }
    std.mem.writeInt(u64, raw[0..8], 8, .little);
    for ([_]u64{ 5, std.math.maxInt(u64) }) |envc| {
        std.mem.writeInt(u64, raw[8..16], envc, .little);
        try std.testing.expectError(error.InvalidLaunch, packageArguments(&raw));
    }
    std.mem.writeInt(u64, raw[8..16], 4, .little);
    for (0..12) |i| {
        @memset(raw[16 + i * 32 ..][0..32], 'x');
        try std.testing.expectError(error.InvalidLaunch, packageArguments(&raw));
        raw[16 + i * 32 + 31] = 0;
        _ = try packageArguments(&raw);
    }
    // The new record's inactive slots and bytes after NUL are canonical zeroes.
    @memset(raw[16..], 0);
    try std.testing.expectError(error.InvalidLaunch, packageArguments(&raw));
    raw[16] = 'a';
    std.mem.writeInt(u64, raw[0..8], 1, .little);
    std.mem.writeInt(u64, raw[8..16], 1, .little);
    _ = try packageArguments(&raw);
    for ([_]usize{ 18, 47, 48, 271, 273, 303, 304, 399 }) |at| {
        raw[at] = 'x';
        try std.testing.expectError(error.InvalidLaunch, packageArguments(&raw));
        raw[at] = 0;
    }
}
test "shared launch stack preserves legacy word layout and handoff addresses" {
    const image = elf.Image{ .entry = 0x200800, .phdr = 0x200040, .phnum = 3, .count = 0, .segments = undefined };
    const args = Arguments{ .argc = 4, .envc = 4, .strings = @splat(@splat(0)) };
    const auxiliary = StackAuxiliary{ .memory = 0xb001, .reader = 0xc001, .writer = 0xc002, .startup = .{ .tag = 0xa003, .address = 0x800e200 } };
    const result = try stack(&args, &image, auxiliary);
    const expected = [_]u64{
        4,         0x800e100, 0x800e120, 0x800e140, 0x800e160, 0,
        0x800e180, 0x800e1a0, 0x800e1c0, 0x800e1e0, 0,         3,
        0x200040,  4,         56,        5,         3,         6,
        4096,      9,         0x200800,  11,        1000,      12,
        1000,      13,        1000,      14,        1000,      23,
        0,         25,        0x800e080, 31,        0x800e100, 0xa000,
        0xb001,    0xa001,    0xc001,    0xa002,    0xc002,    0xa003,
        0x800e200, 0,         0,
    };
    try std.testing.expectEqualSlices(u64, &expected, result.words[0..result.len]);
    try std.testing.expectEqual(@as(usize, 0x800c000), launch_stack_pointer);
    try std.testing.expectEqual(@as(usize, 0x800e000), launch_data_address);
    const minimal = try stack(&args, &image, .{});
    try std.testing.expectEqualSlices(u64, expected[0..35], minimal.words[0..35]);
    try std.testing.expectEqualSlices(u64, &.{ 0, 0 }, minimal.words[35..minimal.len]);
}
test "package launch stack uses eight argv slots without overlapping entropy or startup" {
    const image = elf.Image{ .entry = 0x200800, .phdr = 0x200040, .phnum = 3, .count = 0, .segments = undefined };
    var args = PackageArguments{ .argc = 8, .envc = 4, .strings = @splat(@splat(0)) };
    const result = try packageStack(&args, &image, .{ .memory = 0, .reader = 1, .writer = 2, .startup = .{ .tag = 0xa003, .address = 0x800e200 } });
    try std.testing.expectEqual(@as(usize, 49), result.len);
    try std.testing.expectEqual(@as(u64, 8), result.words[0]);
    for (0..8) |i| try std.testing.expectEqual(@as(u64, package_launch_strings_address + i * 32), result.words[1 + i]);
    try std.testing.expectEqual(@as(u64, 0), result.words[9]);
    for (0..4) |i| try std.testing.expectEqual(@as(u64, package_launch_strings_address + (8 + i) * 32), result.words[10 + i]);
    try std.testing.expectEqual(@as(u64, 0), result.words[14]);
    try std.testing.expectEqual(@as(u64, 31), result.words[37]);
    try std.testing.expectEqual(@as(u64, package_launch_strings_address), result.words[38]);
    try std.testing.expectEqual(@as(u64, 0x800e200), result.words[46]);
    try std.testing.expect(package_launch_strings_address >= 0x800e200 + 64);
    try std.testing.expect(package_launch_strings_address + 12 * 32 <= 0x8010000);
    try std.testing.expect(launch_stack_pointer + result.len * 8 <= launch_data_address);
    args.argc = 9;
    try std.testing.expectError(error.InvalidLaunch, packageStack(&args, &image, .{}));
    args.argc = 1;
    args.envc = 5;
    try std.testing.expectError(error.InvalidLaunch, packageStack(&args, &image, .{}));
}
test "launch bundle rejects truncation, excess, reserved and huge lengths" {
    var raw = [_]u8{0} ** 59;
    @memcpy(raw[0..8], "AENEX001");
    raw[8] = 1;
    raw[12] = 1;
    raw[16] = 1;
    for ([_][]const u8{ "AENEX001", "AENCH001", "AENFS001", "AENIN001", "AENCO001", "AENSC003" }) |magic| {
        @memcpy(raw[0..8], magic);
        _ = try bundle(&raw);
    }
    try std.testing.expectError(error.InvalidLaunch, bundle(raw[0..58]));
    raw[20] = 1;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[20] = 0;
    @memset(raw[8..12], 255);
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
}

test "loader preflight excludes stack, upper arena and excess leaf tables" {
    var image = elf.Image{ .entry = 0, .phdr = 0, .phnum = 0, .count = 1, .segments = undefined };
    image.segments[0] = .{ .flags = 6, .offset = 0, .address = 0x08000000, .filesz = 1, .memsz = 4096 };
    try std.testing.expectError(error.InvalidLaunch, layout(&image));
    image.segments[0].address = 0x10000000;
    try std.testing.expectError(error.InvalidLaunch, layout(&image));
    for (&image.segments, 0..) |*s, i| s.* = .{ .flags = 6, .offset = 0, .address = (i * 2 + 2) * 0x200000 - 4096, .filesz = 1, .memsz = 8192 };
    image.count = 15;
    try layout(&image);
    image.count = 16;
    try std.testing.expectError(error.InvalidLaunch, layout(&image));
}

test "program envelope validates third image, entropy, reserved words and exact size" {
    var raw = [_]u8{0} ** 84;
    @memcpy(raw[0..8], "AENPG001");
    for ([_]usize{ 8, 12, 16, 20 }) |i| raw[i] = 1;
    const parsed = try bundle(&raw);
    try std.testing.expectEqual(48, parsed.entropy.len);
    try std.testing.expectEqual(1, parsed.images[2].len);
    try std.testing.expectEqual(1, parsed.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, bundle(raw[0..83]));
    raw[28] = 1;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[28] = 0;
    raw[24] = 1;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[24] = 0;
    raw[16] = 0;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[16] = 1;
    std.mem.writeInt(u32, raw[20..24], 8193, .little);
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    std.mem.writeInt(u32, raw[20..24], 1, .little);
    @memcpy(raw[0..8], "AENCO001");
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
}

test "connections envelope selects the bounded three-image header" {
    var raw = [_]u8{0} ** 84;
    @memcpy(raw[0..8], "AENMX001");
    for ([_]usize{ 8, 12, 16, 20 }) |i| raw[i] = 1;
    const parsed = try bundle(&raw);
    try std.testing.expectEqual(3, parsed.images.len);
    try std.testing.expectEqual(48, parsed.entropy.len);
    try std.testing.expectError(error.InvalidLaunch, bundle(raw[0..79]));
    raw[24] = 1;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[24] = 0;
    raw[28] = 1;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[28] = 0;
    raw[16] = 0;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[16] = 1;
    std.mem.writeInt(u32, raw[20..24], 8193, .little);
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
}

test "init v3 capacity preserves v1/v2 and rejects malformed bounds" {
    var raw = [_]u8{0} ** (58 + 16385);
    raw[8] = 1;
    raw[12] = 1;
    for ([_][]const u8{ "AENIN001", "AENIN002", "AENIN003" }) |magic| {
        @memcpy(raw[0..8], magic);
        const limit: usize = if (std.mem.eql(u8, magic, "AENIN003")) 16384 else if (std.mem.eql(u8, magic, "AENIN002")) 8192 else 4096;
        for ([_]usize{ 1, 4095, 4096, 8191, 8192, 8193, 12287, 12288, 16383, 16384, 16385 }) |n| {
            std.mem.writeInt(u32, raw[16..20], @intCast(n), .little);
            if (n <= limit) {
                const parsed = try bundle(raw[0 .. 58 + n]);
                try std.testing.expectEqual(n, parsed.supervisor.len);
            } else try std.testing.expectError(error.InvalidLaunch, bundle(raw[0 .. 58 + n]));
        }
        for ([_]u32{ 0, std.math.maxInt(u32) }) |n| {
            std.mem.writeInt(u32, raw[16..20], n, .little);
            try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
        }
        std.mem.writeInt(u32, raw[16..20], @intCast(limit), .little);
        try std.testing.expectError(error.InvalidLaunch, bundle(raw[0 .. 57 + limit]));
        try std.testing.expectError(error.InvalidLaunch, bundle(raw[0 .. 59 + limit]));
        raw[20] = 1;
        try std.testing.expectError(error.InvalidLaunch, bundle(raw[0 .. 58 + limit]));
        raw[20] = 0;
    }
}

test "large connections preserves version bounds and canonical framing" {
    var raw = [_]u8{0} ** (80 + 3 + 16385);
    for ([_][]const u8{ "AENMX001", "AENMX002", "AENMX003" }) |magic| {
        @memcpy(raw[0..8], magic);
        for ([_]usize{ 8, 12, 16 }) |i| raw[i] = 1;
        const limit: usize = if (std.mem.eql(u8, magic, "AENMX001")) 8192 else 16384;
        for ([_]usize{ 0, 1, 4095, 4096, 8192, 8193, 12288, 16383, 16384, 16385 }) |n| {
            std.mem.writeInt(u32, raw[20..24], @intCast(n), .little);
            const input = raw[0 .. 83 + n];
            if (n == 0 or n > limit) {
                try std.testing.expectError(error.InvalidLaunch, bundle(input));
                continue;
            }
            const result = try bundle(input);
            try std.testing.expectEqual(n, result.supervisor.len);
            try std.testing.expectEqual(48, result.entropy.len);
            try std.testing.expectError(error.InvalidLaunch, bundle(input[0 .. input.len - 1]));
            raw[28] = 1;
            try std.testing.expectError(error.InvalidLaunch, bundle(input));
            raw[28] = 0;
        }
    }
}

test "candidate five-worker bundle keeps entropy and payloads separate" {
    var raw = [_]u8{0} ** 122;
    @memcpy(raw[0..8], "AENMX004");
    for ([_]usize{ 8, 12, 16, 20 }, 1..) |offset, size| {
        std.mem.writeInt(u32, raw[offset..][0..4], @intCast(size), .little);
    }
    for (0..5) |slot| @memset(raw[32 + slot * 16 ..][0..16], @intCast(slot + 1));
    @memcpy(raw[112..], "abbcccdddd");
    const parsed = try pipelineBundle(&raw);
    try std.testing.expectEqual(80, parsed.entropy.len);
    for (0..5) |slot| {
        for (parsed.entropy[slot * 16 ..][0..16]) |byte| try std.testing.expectEqual(slot + 1, byte);
    }
    try std.testing.expectEqualStrings("a", parsed.images[0]);
    try std.testing.expectEqualStrings("bb", parsed.images[1]);
    try std.testing.expectEqualStrings("ccc", parsed.images[2]);
    try std.testing.expectEqualStrings("dddd", parsed.supervisor);
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
}

test "candidate five-worker header rejects malformed framing and old versions" {
    var raw = [_]u8{0} ** 117;
    @memcpy(raw[0..8], "AENMX004");
    for ([_]usize{ 8, 12, 16, 20 }) |offset| raw[offset] = 1;
    for (0..116) |length| try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw[0..length]));
    _ = try pipelineBundle(raw[0..116]);
    try std.testing.expectError(error.InvalidLaunch, pipelineBundle(&raw));
    for (24..32) |offset| {
        raw[offset] = 1;
        try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw[0..116]));
        raw[offset] = 0;
    }
    for ([_]usize{ 8, 12, 16, 20 }) |offset| {
        for ([_]u32{ 0, 1024 * 1024 + 1, std.math.maxInt(u32) }) |length| {
            std.mem.writeInt(u32, raw[offset..][0..4], length, .little);
            try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw[0..116]));
        }
        std.mem.writeInt(u32, raw[offset..][0..4], 1, .little);
    }
    for ([_][]const u8{ "AENMX001", "AENMX002", "AENMX003", "AENPG001", "AENMX010" }) |magic| {
        @memcpy(raw[0..8], magic);
        try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw[0..116]));
    }
}

test "candidate five-worker section limits preserve legacy rejection" {
    const image_limit = 1024 * 1024;
    const supervisor_limit = 16384;
    const raw = try std.testing.allocator.alloc(u8, 112 + 3 * image_limit + supervisor_limit + 1);
    defer std.testing.allocator.free(raw);
    @memset(raw, 0);
    @memcpy(raw[0..8], "AENMX004");
    for ([_]usize{ 8, 12, 16 }) |offset| std.mem.writeInt(u32, raw[offset..][0..4], image_limit, .little);
    std.mem.writeInt(u32, raw[20..24], supervisor_limit, .little);
    const valid = raw[0 .. raw.len - 1];
    const parsed = try pipelineBundle(valid);
    for (parsed.images) |image| try std.testing.expectEqual(image_limit, image.len);
    try std.testing.expectEqual(supervisor_limit, parsed.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, bundle(valid));
    std.mem.writeInt(u32, raw[20..24], supervisor_limit + 1, .little);
    try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw));
    std.mem.writeInt(u32, raw[20..24], supervisor_limit, .little);
    for ([_]usize{ 8, 12, 16 }) |offset| {
        std.mem.writeInt(u32, raw[offset..][0..4], image_limit + 1, .little);
        try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw));
        std.mem.writeInt(u32, raw[offset..][0..4], image_limit, .little);
    }
}

test "wide private supervisor limit preserves version and framing boundaries" {
    const raw = try std.testing.allocator.alloc(u8, 112 + 3 + 24577);
    defer std.testing.allocator.free(raw);
    for ([_][]const u8{ "AENMX004", "AENMX005", "AENMX006", "AENMX007", "AENMX008", "AENMX009" }) |magic| {
        const limit: usize = if (!std.mem.eql(u8, magic, "AENMX004")) 24576 else 16384;
        for ([_]usize{ 0, 1, 4096, 16384, 16385, 20480, 20481, 24575, 24576, 24577 }) |length| {
            @memset(raw, 0);
            @memcpy(raw[0..8], magic);
            for ([_]usize{ 8, 12, 16 }) |offset| std.mem.writeInt(u32, raw[offset..][0..4], 1, .little);
            std.mem.writeInt(u32, raw[20..24], @intCast(length), .little);
            const input = raw[0 .. 115 + length];
            try std.testing.expectError(error.InvalidLaunch, bundle(input));
            if (length == 0 or length > limit) {
                try std.testing.expectError(error.InvalidLaunch, pipelineBundle(input));
                continue;
            }
            const parsed = try pipelineBundle(input);
            try std.testing.expectEqual(length, parsed.supervisor.len);
            try std.testing.expectEqual(80, parsed.entropy.len);
            try std.testing.expectError(error.InvalidLaunch, pipelineBundle(input[0 .. input.len - 1]));
            try std.testing.expectError(error.InvalidLaunch, pipelineBundle(raw[0 .. input.len + 1]));
            for (24..32) |offset| {
                raw[offset] = 1;
                try std.testing.expectError(error.InvalidLaunch, pipelineBundle(input));
                raw[offset] = 0;
            }
        }
    }
}

test "sustained three-image envelope retains bounds and rejects five-worker routing" {
    var raw = [_]u8{0} ** 84;
    @memcpy(raw[0..8], "AENSI001");
    for (0..4) |i| std.mem.writeInt(u32, raw[8 + i * 4 ..][0..4], 1, .little);
    const decoded = try bundle(&raw);
    try std.testing.expectEqual(@as(usize, 1), decoded.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, pipelineBundle(&raw));
    raw[24] = 1;
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    raw[24] = 0;
    try std.testing.expectError(error.InvalidLaunch, bundle(raw[0..83]));
}

test "image backing preflight includes stack and separates large from small owners" {
    var image = elf.Image{ .entry = 0, .phdr = 0, .phnum = 0, .count = 1, .segments = undefined };
    image.segments[0] = .{ .address = 0x200000, .memsz = 2 * 1024 * 1024, .filesz = 1, .offset = 0, .flags = 5 };
    try std.testing.expectEqual(@as(usize, 528), try backingPages(&image));
    try std.testing.expect((try backingPages(&image)) > 128);
    try std.testing.expect((try backingPages(&image)) < 8192);
    image.segments[0].memsz = std.math.maxInt(usize);
    try std.testing.expectError(error.InvalidLaunch, backingPages(&image));
    image.count = image.segments.len + 1;
    try std.testing.expectError(error.InvalidLaunch, backingPages(&image));
}

test "selected application envelope is explicit and caps each image independently" {
    const cap = elf.application_limits.file_bytes;
    const raw = try std.testing.allocator.alloc(u8, 112 + cap + 1 + 1 + 1 + 1);
    defer std.testing.allocator.free(raw);
    for (0..3) |selected| {
        @memset(raw, 0);
        @memcpy(raw[0..8], "AENMX011");
        for (0..3) |i| std.mem.writeInt(u32, raw[8 + i * 4 ..][0..4], @intCast(if (i == selected) cap else 1), .little);
        raw[20] = 1;
        const exact = raw[0 .. raw.len - 1];
        const parsed = try applicationBundle(exact);
        try std.testing.expectEqual(cap, parsed.images[selected].len);
        try std.testing.expectError(error.InvalidLaunch, ownerStackBundle(exact));
        try std.testing.expectError(error.InvalidLaunch, pipelineBundle(exact));
        try std.testing.expectError(error.InvalidLaunch, bundle(exact));
        std.mem.writeInt(u32, raw[8 + selected * 4 ..][0..4], @intCast(cap + 1), .little);
        try std.testing.expectError(error.InvalidLaunch, applicationBundle(raw));
    }
    @memset(raw, 0);
    @memcpy(raw[0..8], "AENMX010");
    try std.testing.expectError(error.InvalidLaunch, applicationBundle(raw));
}

test "query packed arguments preserve long argv and reject noncanonical records" {
    var raw = [_]u8{0} ** query_record_size;
    std.mem.writeInt(u16, raw[0..2], 2, .little);
    std.mem.writeInt(u16, raw[2..4], 1, .little);
    std.mem.writeInt(u16, raw[4..6], 166, .little);
    std.mem.writeInt(u16, raw[6..8], 1, .little);
    std.mem.writeInt(u16, raw[18..20], 4, .little);
    std.mem.writeInt(u16, raw[56..58], 156, .little);
    @memcpy(raw[128..132], "awk\x00");
    @memset(raw[132..283], 'a');
    @memcpy(raw[284..294], "ROOT=/pkg\x00");
    const args = try queryArguments(&raw);
    try std.testing.expectEqual(@as(usize, 2), args.argc);
    try std.testing.expectEqual(@as(u16, 156), args.offsets[20]);
    var image = std.mem.zeroes(elf.Image);
    image.entry = 0x200000;
    const plan = try queryStack(&args, &image, .{ .memory = 1, .reader = 2, .writer = 3, .startup = .{ .tag = 4, .address = 5 } });
    try std.testing.expectEqual(@as(u64, package_launch_strings_address + 4), plan.words[2]);
    try std.testing.expectEqual(@as(u64, package_launch_strings_address + 156), plan.words[4]);
    for ([_]usize{ 0, 2, 4, 6, 8, 18, 20, 56, 76, 511 }) |at| {
        var bad = raw;
        bad[at] ^= 0xff;
        try std.testing.expectError(error.InvalidLaunch, queryArguments(&bad));
    }
    var maximum = [_]u8{0} ** query_record_size;
    std.mem.writeInt(u16, maximum[0..2], 20, .little);
    std.mem.writeInt(u16, maximum[2..4], 10, .little);
    std.mem.writeInt(u16, maximum[4..6], 60, .little);
    std.mem.writeInt(u16, maximum[6..8], 1, .little);
    for (0..30) |i| {
        std.mem.writeInt(u16, maximum[16 + i * 2 ..][0..2], @intCast(i * 2), .little);
        maximum[128 + i * 2] = 'x';
    }
    const maximum_args = try queryArguments(&maximum);
    const maximum_plan = try queryStack(&maximum_args, &image, .{ .memory = 1, .reader = 2, .writer = 3, .startup = .{ .tag = 4, .address = 5 } });
    try std.testing.expectEqual(@as(usize, 67), maximum_plan.len);
    try std.testing.expect(maximum_plan.len <= maximum_plan.words.len);
    // Removing the last terminator cannot read the unused zero tail.
    raw[293] = 'x';
    try std.testing.expectError(error.InvalidLaunch, queryArguments(&raw));
}

test "import packed arguments retain canonical ownership and larger environment" {
    var raw: [import_record_size]u8 = @splat(0);
    std.mem.writeInt(u16, raw[0..2], 1, .little);
    std.mem.writeInt(u16, raw[2..4], 1, .little);
    std.mem.writeInt(u16, raw[4..6], 75, .little);
    std.mem.writeInt(u16, raw[6..8], 1, .little);
    std.mem.writeInt(u16, raw[56..58], 3, .little);
    @memcpy(raw[128..131], "sh\x00");
    @memcpy(raw[131..138], "DIGEST=");
    @memset(raw[138..202], 'a');
    try std.testing.expectEqual(@as(usize, 75), (try importArguments(&raw)).used);
    raw[8] = 3;
    try std.testing.expectEqual(@as(u16, 3), (try importArguments(&raw)).role);
    raw[8] = 2;
    try std.testing.expectError(error.InvalidLaunch, importArguments(&raw));
    raw[8] = 0;
    raw[80] = 1;
    try std.testing.expectError(error.InvalidLaunch, importArguments(&raw));
    raw[80] = 0;
    raw[56] = 2;
    try std.testing.expectError(error.InvalidLaunch, importArguments(&raw));
    raw[56] = 3;
    raw[4] = 0xff;
    raw[5] = 0xff;
    try std.testing.expectError(error.InvalidLaunch, importArguments(&raw));
}

test "import envelope reserves ten entropy blocks and rejects old framing" {
    var raw: [196]u8 = @splat(0);
    @memcpy(raw[0..8], "AENMX012");
    for ([_]usize{ 8, 12, 16, 20 }) |offset| std.mem.writeInt(u32, raw[offset..][0..4], 1, .little);
    const parsed = try importApplicationBundle(&raw);
    try std.testing.expectEqual(@as(usize, 160), parsed.entropy.len);
    try std.testing.expectEqual(@as(usize, 1), parsed.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, bytecountApplicationBundle(&raw));
    @memcpy(raw[0..8], "AENMX011");
    try std.testing.expectError(error.InvalidLaunch, importApplicationBundle(&raw));
}

test "import Owner code limit applies only to its selected bundle" {
    const limit = @import("arch/x86_64/native_import_roles.zig").owner_code_limit;
    const raw = try std.testing.allocator.alloc(u8, 192 + 3 + limit + 1);
    defer std.testing.allocator.free(raw);
    @memset(raw, 0);
    @memcpy(raw[0..8], "AENMX012");
    for ([_]usize{ 8, 12, 16 }) |offset| std.mem.writeInt(u32, raw[offset..][0..4], 1, .little);
    std.mem.writeInt(u32, raw[20..24], limit, .little);
    const exact = raw[0 .. raw.len - 1];
    try std.testing.expectEqual(@as(usize, 132 * 1024), (try importApplicationBundle(exact)).supervisor.len);
    std.mem.writeInt(u32, raw[20..24], limit + 1, .little);
    try std.testing.expectError(error.InvalidLaunch, importApplicationBundle(raw));

    @memcpy(raw[0..8], "AENMX011");
    std.mem.writeInt(u32, raw[20..24], 124 * 1024, .little);
    _ = try bytecountApplicationBundle(raw[0 .. 112 + 3 + 124 * 1024]);
    std.mem.writeInt(u32, raw[20..24], 124 * 1024 + 1, .little);
    try std.testing.expectError(error.InvalidLaunch, bytecountApplicationBundle(raw[0 .. 112 + 3 + 124 * 1024 + 1]));
}

test "firewall envelope has five private seeds and an exact bounded body" {
    var raw = [_]u8{0} ** 116;
    @memcpy(raw[0..8], "AENFW001");
    for ([_]usize{ 8, 12, 16, 20 }) |i| raw[i] = 1;
    for (0..5) |slot| @memset(raw[32 + slot * 16 ..][0..16], @intCast(slot + 1));
    const parsed = try firewallBundle(&raw);
    try std.testing.expectEqual(@as(usize, 80), parsed.entropy.len);
    for (0..5) |slot| for (parsed.entropy[slot * 16 ..][0..16]) |v| {
        try std.testing.expectEqual(slot + 1, v);
    };
    try std.testing.expectEqual(@as(usize, 1), parsed.images[2].len);
    try std.testing.expectEqual(@as(usize, 1), parsed.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    try std.testing.expectError(error.InvalidLaunch, pipelineBundle(&raw));
    try std.testing.expectError(error.InvalidLaunch, firewallBundle(raw[0..115]));
    raw[24] = 1;
    try std.testing.expectError(error.InvalidLaunch, firewallBundle(&raw));
    raw[24] = 0;
    raw[28] = 1;
    try std.testing.expectError(error.InvalidLaunch, firewallBundle(&raw));
    raw[28] = 0;
    for ([_]usize{ 8, 12, 16, 20 }) |i| {
        raw[i] = 0;
        try std.testing.expectError(error.InvalidLaunch, firewallBundle(&raw));
        raw[i] = 1;
    }
    std.mem.writeInt(u32, raw[20..24], 4097, .little);
    try std.testing.expectError(error.InvalidLaunch, firewallBundle(&raw));
    std.mem.writeInt(u32, raw[20..24], 1, .little);
    @memcpy(raw[0..8], "AENPG001");
    try std.testing.expectError(error.InvalidLaunch, firewallBundle(&raw));
}

test "firewall restart envelope rejects reused or absent identity seeds" {
    var raw = [_]u8{0} ** 196;
    @memcpy(raw[0..8], "AENFW002");
    for ([_]usize{ 8, 12, 16, 20 }) |i| raw[i] = 1;
    for (0..10) |i| @memset(raw[32 + i * 16 ..][0..16], @intCast(i + 1));
    const result = try firewallRestartBundle(&raw);
    try std.testing.expectEqual(@as(usize, 160), result.entropy.len);
    try std.testing.expectError(error.InvalidLaunch, firewallBundle(&raw));
    try std.testing.expectError(error.InvalidLaunch, bundle(&raw));
    try std.testing.expectError(error.InvalidLaunch, firewallRestartBundle(raw[0..195]));
    const saved = raw;
    @memcpy(raw[128..144], raw[48..64]);
    try std.testing.expectError(error.InvalidLaunch, firewallRestartBundle(&raw));
    raw = saved;
    @memcpy(raw[128..136], raw[48..56]);
    try std.testing.expectError(error.InvalidLaunch, firewallRestartBundle(&raw));
    raw = saved;
    @memset(raw[128..136], 0);
    try std.testing.expectError(error.InvalidLaunch, firewallRestartBundle(&raw));
    raw = saved;
    @memset(raw[32..48], 0);
    try std.testing.expectError(error.InvalidLaunch, firewallRestartBundle(&raw));
    raw = saved;
    raw[24] = 1;
    try std.testing.expectError(error.InvalidLaunch, firewallRestartBundle(&raw));
}

test "compiler Owner code ceiling preserves the import ceiling" {
    const limit = @import("arch/x86_64/native_import_roles.zig").cc_owner_code_limit;
    const raw = try std.testing.allocator.alloc(u8, 192 + 3 + limit + 1);
    defer std.testing.allocator.free(raw);
    @memset(raw, 0);
    @memcpy(raw[0..8], "AENMX012");
    for ([_]usize{ 8, 12, 16 }) |offset| std.mem.writeInt(u32, raw[offset..][0..4], 1, .little);
    std.mem.writeInt(u32, raw[20..24], limit, .little);
    const exact = raw[0 .. raw.len - 1];
    try std.testing.expectEqual(@as(usize, 168 * 1024), (try ccApplicationBundle(exact)).supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, importApplicationBundle(exact));
    std.mem.writeInt(u32, raw[20..24], limit + 1, .little);
    try std.testing.expectError(error.InvalidLaunch, ccApplicationBundle(raw));
    @memcpy(raw[0..8], "AENMX011");
    try std.testing.expectError(error.InvalidLaunch, ccApplicationBundle(raw));
}

test "desktop nested wire bounds each cache and preserves ordinary admission" {
    const cap = elf.desktop_limits.file_bytes;
    const owner_cap = @import("arch/x86_64/native_fs_roles.zig").desktop_owner_code_limit;
    const raw = try std.testing.allocator.alloc(u8, 112 + cap + 2 + owner_cap + 1);
    defer std.testing.allocator.free(raw);
    for (0..3) |selected| {
        @memset(raw, 0);
        @memcpy(raw[0..8], "AENMX013");
        for (0..3) |i| std.mem.writeInt(u32, raw[8 + i * 4 ..][0..4], @intCast(if (i == selected) cap else 1), .little);
        std.mem.writeInt(u32, raw[20..24], owner_cap, .little);
        const exact = raw[0 .. raw.len - 1];
        const parsed = try desktopBundle(exact);
        try std.testing.expectEqual(cap, parsed.images[selected].len);
        try std.testing.expectEqual(owner_cap, parsed.supervisor.len);
        try std.testing.expectEqual(@as(usize, 80), parsed.entropy.len);
        try std.testing.expectError(error.InvalidLaunch, applicationBundle(exact));
        try std.testing.expectError(error.InvalidLaunch, pipelineBundle(exact));
        try std.testing.expectError(error.InvalidLaunch, bundle(exact));
        try std.testing.expectError(error.InvalidLaunch, importApplicationBundle(exact));
        try std.testing.expectError(error.InvalidLaunch, desktopBundle(exact[0 .. exact.len - 1]));
        try std.testing.expectError(error.InvalidLaunch, desktopBundle(raw));
        std.mem.writeInt(u32, raw[8 + selected * 4 ..][0..4], @intCast(cap + 1), .little);
        try std.testing.expectError(error.InvalidLaunch, desktopBundle(raw));
        std.mem.writeInt(u32, raw[8 + selected * 4 ..][0..4], @intCast(cap), .little);
        std.mem.writeInt(u32, raw[20..24], owner_cap + 1, .little);
        try std.testing.expectError(error.InvalidLaunch, desktopBundle(raw));
        std.mem.writeInt(u32, raw[20..24], owner_cap, .little);
        for (24..32) |at| {
            raw[at] = 1;
            try std.testing.expectError(error.InvalidLaunch, desktopBundle(exact));
            raw[at] = 0;
        }
        for ([_]usize{ 8, 12, 16, 20 }) |at| {
            const saved = std.mem.readInt(u32, raw[at..][0..4], .little);
            for ([_]u32{ 0, std.math.maxInt(u32) }) |length| {
                std.mem.writeInt(u32, raw[at..][0..4], length, .little);
                try std.testing.expectError(error.InvalidLaunch, desktopBundle(exact));
            }
            std.mem.writeInt(u32, raw[at..][0..4], saved, .little);
        }
    }
    for ([_][]const u8{ "AENMX010", "AENMX011", "AENMX012" }) |tag| {
        @memcpy(raw[0..8], tag);
        try std.testing.expectError(error.InvalidLaunch, desktopBundle(raw));
    }
    for (0..112) |length| try std.testing.expectError(error.InvalidLaunch, desktopBundle(raw[0..length]));
}
