// SPDX-License-Identifier: BSD-2-Clause
// Fixed private composition, not a general role table or an authority issuer.
const std = @import("std");
const elf = @import("native_elf.zig");
const launch = @import("native_launch.zig");
const hash = @import("native_fs_package_hash.zig");
const mawk = @import("native_fs_package_awk.zig");
const query = @import("native_fs_package_query.zig");
const import_reference = @import("native_fs_package_import.zig");
const roles = @import("arch/x86_64/native_fs_roles.zig");
const import_roles = @import("arch/x86_64/native_import_roles.zig");
pub const magic = "AENFS002";
pub const init_magic = "AENFS003";
pub const owner_data_magic = "AENFS004";
pub const owner_stack_magic = "AENFS005";
pub const application_magic = "AENFS006";
pub const desktop_magic = "AENFS020";
pub const operator_note_magic = "AENFS007";
pub const bytecount_magic = "AENFS008";
pub const hash_magic = "AENFS009";
pub const mawk_magic = "AENFS010";
pub const development_magic = "AENFS014";
pub const installed_magic = "AENFS015";
pub const make_development_magic = "AENFS017";
pub const cc_development_magic = "AENFS018";
pub const disk_development_magic = "AENFS016";
pub const choice_development_magic = "AENFS019";
pub const make_development_application_envelope_limit = import_application_envelope_limit - import_reference.maximum_bytes + import_reference.make_development_maximum_bytes;
pub const cc_development_application_envelope_limit = import_application_envelope_limit - import_reference.maximum_bytes + import_reference.cc_development_maximum_bytes + import_roles.cc_owner_code_limit - import_roles.owner_code_limit;
pub const development_application_envelope_limit = import_application_envelope_limit - import_reference.maximum_bytes + import_reference.development_maximum_bytes;
pub const import_magic = "AENFS012";
pub const import_application_envelope_limit: u64 = 64 + elf.large_limits.file_bytes + 192 + 3 * elf.application_limits.file_bytes + import_roles.owner_code_limit + import_reference.maximum_bytes;
pub const query_magic = "AENFS011";
pub const query_application_envelope_limit: u64 = 64 + elf.large_limits.file_bytes + 112 + 3 * elf.application_limits.file_bytes + roles.bytecount_owner_code_limit + query.maximum_bytes;
pub const hash_application_envelope_limit: u64 = 64 + elf.large_limits.file_bytes + 112 + 3 * elf.application_limits.file_bytes + roles.bytecount_owner_code_limit + hash.maximum_bytes;
pub const mawk_application_envelope_limit: u64 = 64 + elf.large_limits.file_bytes + 112 + 3 * elf.application_limits.file_bytes + roles.bytecount_owner_code_limit + mawk.maximum_bytes;
// Outer/header + existing engine + three selected apps + existing ABI31 Owner.
pub const application_envelope_limit: u64 = 48 + elf.large_limits.file_bytes + 112 +
    3 * elf.application_limits.file_bytes + roles.owner_stack_code_limit;
pub const desktop_envelope_limit: u64 = 48 + elf.large_limits.file_bytes + 112 +
    3 * elf.desktop_limits.file_bytes + roles.desktop_owner_code_limit;
pub const external_application_envelope_limit: u64 = 48 + elf.large_limits.file_bytes + 112 +
    3 * elf.application_limits.file_bytes + roles.zsh_external_owner_code_limit;
pub const home_redirection_application_envelope_limit: u64 = 48 + elf.large_limits.file_bytes + 112 +
    3 * elf.application_limits.file_bytes + roles.zsh_home_redirection_owner_code_limit;
pub const operator_note_application_envelope_limit: u64 = 48 + elf.large_limits.file_bytes + 112 +
    3 * elf.application_limits.file_bytes + roles.zsh_operator_note_owner_code_limit;
pub const bytecount_application_envelope_limit: u64 = 48 + elf.large_limits.file_bytes + 112 +
    3 * elf.application_limits.file_bytes + roles.bytecount_owner_code_limit;
pub const Error = roles.Error;
pub const Bundle = struct {
    engine: []const u8,
    engine_entropy: []const u8,
    session: launch.Bundle,
    boot_reference: []const u8 = &.{},
};
pub fn parse(raw: []const u8) Error!Bundle {
    return parseProfile(raw, false);
}
// Kernel selection only. The input cannot choose its own code allowance.
pub fn parseProfile(raw: []const u8, comptime init_owner: bool) Error!Bundle {
    return parseSelected(raw, if (init_owner) .init else .conformance);
}
pub fn parseOwnerData(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .owner_data);
}
pub fn parseOwnerStack(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .owner_stack);
}
pub fn parseApplication(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .application);
}
pub fn parseDesktop(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .desktop);
}
// The input magic cannot select its own larger Owner allowance.
pub fn parseExternalApplication(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .external_application);
}
// Only the closed kernel build selection may choose issue158's allowance.
pub fn parseHomeRedirectionApplication(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .home_redirection_application);
}
pub fn parseOperatorNoteApplication(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .operator_note_application);
}
pub fn parseBytecountApplication(raw: []const u8) Error!Bundle {
    return parseSelected(raw, .bytecount_application);
}
pub fn parseHashApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .hash);
}
pub fn parseMawkApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .mawk);
}
pub fn parseQueryApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .query);
}
pub fn parseImportApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .package_import);
}
pub fn parseDevelopmentApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .development);
}
pub fn parseRescueTrApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_tr);
}
pub fn parseRescueSetApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_set);
}
pub fn parseRescuePathsApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_paths);
}
pub fn parseRescueNamesApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_names);
}
pub fn parseRescueInspectApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_inspect);
}
pub fn parseRescueTransformApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_transform);
}
pub fn parseRescueDirsApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_dirs);
}
pub fn parseRescueBackupApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_backup);
}
pub fn parseRescueSelectApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_select);
}
pub fn parseRescueMoveApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .rescue_move);
}
pub fn parseInstalledApplication(raw: []const u8) Error!Bundle {
    return parseWithMagic(raw, .development, installed_magic);
}
pub fn parseMakeApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .make_development);
}
pub fn parseCcApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .cc_development);
}
pub fn parseDiskApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .disk_development);
}
pub fn parseChoiceApplication(raw: []const u8) Error!Bundle {
    return parseReferenceApplication(raw, .choice_development);
}
const Reference = enum { hash, mawk, query, package_import, development, rescue_tr, rescue_set, rescue_paths, rescue_names, rescue_inspect, rescue_transform, rescue_dirs, rescue_backup, rescue_select, rescue_move, make_development, cc_development, disk_development, choice_development };
fn parseReferenceApplication(raw: []const u8, comptime profile: Reference) Error!Bundle {
    return parseWithMagic(raw, profile, switch (profile) {
        .hash => hash_magic,
        .mawk => mawk_magic,
        .query => query_magic,
        .package_import => import_magic,
        .development, .rescue_tr, .rescue_set, .rescue_paths, .rescue_names, .rescue_inspect, .rescue_transform, .rescue_dirs, .rescue_backup, .rescue_select, .rescue_move => development_magic,
        .make_development => make_development_magic,
        .cc_development => cc_development_magic,
        .disk_development => disk_development_magic,
        .choice_development => choice_development_magic,
    });
}
fn parseWithMagic(raw: []const u8, comptime profile: Reference, comptime tag: *const [8:0]u8) Error!Bundle {
    const reference_contract = switch (profile) {
        .hash => hash,
        .mawk => mawk,
        .query => query,
        .package_import, .development, .rescue_tr, .rescue_set, .rescue_paths, .rescue_names, .rescue_inspect, .rescue_transform, .rescue_dirs, .rescue_backup, .rescue_select, .rescue_move, .make_development, .cc_development, .disk_development, .choice_development => import_reference,
    };
    if (raw.len < 64 or !std.mem.eql(u8, raw[0..8], tag) or
        std.mem.readInt(u32, raw[20..24], .little) != 0 or
        std.mem.readInt(u64, raw[56..64], .little) != 0)
        return error.InvalidComposition;
    const engine: usize = std.mem.readInt(u32, raw[8..12], .little);
    const session: usize = std.mem.readInt(u32, raw[12..16], .little);
    const data: usize = std.mem.readInt(u32, raw[16..20], .little);
    const imports = profile == .package_import or profile == .development or profile == .rescue_tr or profile == .rescue_set or profile == .rescue_paths or profile == .rescue_names or profile == .rescue_inspect or profile == .rescue_transform or profile == .rescue_dirs or profile == .rescue_backup or profile == .rescue_select or profile == .rescue_move or profile == .make_development or profile == .cc_development or profile == .disk_development or profile == .choice_development;
    const nested_header: usize = if (imports) 192 else 112;
    const owner_limit = if (profile == .cc_development) import_roles.cc_owner_code_limit else if (imports) import_roles.owner_code_limit else roles.bytecount_owner_code_limit;
    if (engine == 0 or engine > elf.large_limits.file_bytes or session < nested_header or
        session > nested_header + 3 * elf.application_limits.file_bytes + owner_limit or
        data > (if (profile == .rescue_set or profile == .rescue_paths or profile == .rescue_names or profile == .rescue_inspect or profile == .rescue_transform or profile == .rescue_dirs or profile == .rescue_backup or profile == .rescue_select or profile == .rescue_move) import_reference.rescue_set_reference_bytes else if (profile == .rescue_tr) import_reference.rescue_tr_maximum_bytes else if (profile == .cc_development) import_reference.cc_development_maximum_bytes else if (profile == .make_development) import_reference.make_development_maximum_bytes else if (profile == .development or profile == .disk_development or profile == .choice_development) import_reference.development_maximum_bytes else reference_contract.maximum_bytes) or raw.len != 64 + engine + session + data)
        return error.InvalidComposition;
    const engine_bytes = raw[64..][0..engine];
    const engine_image = elf.parseWithLimits(engine_bytes, elf.large_limits) catch return error.InvalidComposition;
    launch.layout(&engine_image) catch return error.InvalidComposition;
    const bundle = (if (profile == .cc_development) launch.ccApplicationBundle else if (imports) launch.importApplicationBundle else launch.bytecountApplicationBundle)(raw[64 + engine ..][0..session]) catch return error.InvalidComposition;
    if (!std.mem.eql(u8, bundle.images[0], bundle.images[1]) or !std.mem.eql(u8, bundle.images[1], bundle.images[2]))
        return error.InvalidComposition;
    for (bundle.images) |bytes| {
        const image = elf.parseApplication(bytes) catch return error.InvalidComposition;
        launch.layout(&image) catch return error.InvalidComposition;
    }
    const reference = raw[64 + engine + session ..];
    _ = (if (profile == .rescue_move) import_reference.parseRescueMove else if (profile == .rescue_select) import_reference.parseRescueSelect else if (profile == .rescue_backup) import_reference.parseRescueBackup else if (profile == .rescue_dirs) import_reference.parseRescueDirs else if (profile == .rescue_transform) import_reference.parseRescueTransform else if (profile == .rescue_inspect) import_reference.parseRescueInspect else if (profile == .rescue_names) import_reference.parseRescueNames else if (profile == .rescue_paths) import_reference.parseRescuePaths else if (profile == .rescue_set) import_reference.parseRescueSet else if (profile == .rescue_tr) import_reference.parseRescueTr else if (profile == .choice_development) import_reference.parseChoiceDevelopment else if (profile == .disk_development) import_reference.parseDiskDevelopment else if (profile == .cc_development) import_reference.parseCcDevelopment else if (profile == .make_development) import_reference.parseMakeDevelopment else if (profile == .development) import_reference.parseDevelopment else reference_contract.parse)(reference) catch return error.InvalidComposition;
    return .{ .engine = engine_bytes, .engine_entropy = raw[24..56], .session = bundle, .boot_reference = reference };
}
const Profile = enum { desktop, conformance, init, owner_data, owner_stack, application, external_application, home_redirection_application, operator_note_application, bytecount_application };
fn parseSelected(raw: []const u8, comptime profile: Profile) Error!Bundle {
    const init_owner = profile != .conformance;
    const application = profile == .bytecount_application or profile == .application or profile == .external_application or profile == .home_redirection_application or profile == .operator_note_application;
    const limit: usize = if (profile == .bytecount_application) roles.bytecount_owner_code_limit else if (profile == .operator_note_application) roles.zsh_operator_note_owner_code_limit else if (profile == .home_redirection_application) roles.zsh_home_redirection_owner_code_limit else if (profile == .external_application) roles.zsh_external_owner_code_limit else if (profile == .desktop) roles.desktop_owner_code_limit else if (profile == .owner_stack or profile == .application) roles.owner_stack_code_limit else if (init_owner) 16384 else roles.controller_limit;
    const selected_magic = switch (profile) {
        .desktop => desktop_magic,
        .conformance => magic,
        .init => init_magic,
        .owner_data => owner_data_magic,
        .owner_stack => owner_stack_magic,
        .application, .external_application, .home_redirection_application => application_magic,
        .operator_note_application => operator_note_magic,
        .bytecount_application => bytecount_magic,
    };
    if (raw.len < 48 or !std.mem.eql(u8, raw[0..8], selected_magic)) return error.InvalidComposition;
    const engine: usize = std.mem.readInt(u32, raw[8..12], .little);
    const session: usize = std.mem.readInt(u32, raw[12..16], .little);
    const image_limit: usize = if (profile == .desktop) elf.desktop_limits.file_bytes else if (application) elf.application_limits.file_bytes else 1024 * 1024;
    if (engine == 0 or engine > elf.large_limits.file_bytes or
        session < 112 or session > 112 + 3 * image_limit + limit or
        raw.len != 48 + engine + session) return error.InvalidComposition;
    const bytes = raw[48..][0..engine];
    const image = elf.parseWithLimits(bytes, elf.large_limits) catch return error.InvalidComposition;
    launch.layout(&image) catch return error.InvalidComposition;
    const nested = raw[48 + engine ..];
    if (!std.mem.eql(u8, nested[0..8], if (profile == .desktop) "AENMX013" else if (application) "AENMX011" else if (profile == .owner_stack) "AENMX010" else "AENMX009")) return error.InvalidComposition;
    const bundle = (if (profile == .desktop) launch.desktopBundle(nested) else if (profile == .bytecount_application) launch.bytecountApplicationBundle(nested) else if (profile == .operator_note_application) launch.operatorNoteApplicationBundle(nested) else if (profile == .home_redirection_application) launch.homeRedirectionApplicationBundle(nested) else if (profile == .external_application) launch.externalApplicationBundle(nested) else if (profile == .application) launch.applicationBundle(nested) else if (profile == .owner_stack) launch.ownerStackBundle(nested) else launch.pipelineBundle(nested)) catch return error.InvalidComposition;
    if (bundle.supervisor.len > limit) return error.InvalidComposition;
    for (bundle.images) |process_bytes| {
        const process_image = (if (profile == .desktop) elf.parseDesktop(process_bytes) else if (application) elf.parseApplication(process_bytes) else elf.parse(process_bytes)) catch return error.InvalidComposition;
        launch.layout(&process_image) catch return error.InvalidComposition;
    }
    return .{ .engine = bytes, .engine_entropy = raw[16..48], .session = bundle };
}

test "selected outer and nested application admission parses all three image roles" {
    const Fixture = struct {
        fn image(address: u64, memsz: u64) [4096]u8 {
            var bytes = [_]u8{0} ** 4096;
            @memcpy(bytes[0..8], "\x7fELF\x02\x01\x01\x00");
            std.mem.writeInt(u16, bytes[16..18], 2, .little);
            std.mem.writeInt(u16, bytes[18..20], 62, .little);
            std.mem.writeInt(u32, bytes[20..24], 1, .little);
            std.mem.writeInt(u64, bytes[24..32], address + 512, .little);
            std.mem.writeInt(u64, bytes[32..40], 64, .little);
            std.mem.writeInt(u16, bytes[52..54], 64, .little);
            std.mem.writeInt(u16, bytes[54..56], 56, .little);
            std.mem.writeInt(u16, bytes[56..58], 4, .little);
            const headers = [_][8]u64{
                .{ 6, 4, 64, address + 64, address + 64, 224, 224, 8 },
                .{ 1, 5, 0, address, address, 4096, memsz, 4096 },
                .{ 7, 4, 768, address + 768, address + 768, 4, 4, 4 },
                .{ 0x6474e551, 6, 0, 0, 0, 0, 0, 16 },
            };
            for (headers, 0..) |header, i| {
                const offset = 64 + i * 56;
                std.mem.writeInt(u32, bytes[offset..][0..4], @intCast(header[0]), .little);
                std.mem.writeInt(u32, bytes[offset + 4 ..][0..4], @intCast(header[1]), .little);
                for (header[2..], 0..) |value, j| std.mem.writeInt(u64, bytes[offset + 8 + j * 8 ..][0..8], value, .little);
            }
            return bytes;
        }
    };
    var raw = [_]u8{0} ** (48 + 4096 + 112 + 3 * 4096 + 1);
    @memcpy(raw[0..8], application_magic);
    std.mem.writeInt(u32, raw[8..12], 4096, .little);
    std.mem.writeInt(u32, raw[12..16], 112 + 3 * 4096 + 1, .little);
    const small = Fixture.image(0x200000, 4096);
    @memcpy(raw[48..][0..4096], &small);
    const nested = raw[48 + 4096 ..];
    @memcpy(nested[0..8], "AENMX011");
    for (0..3) |i| std.mem.writeInt(u32, nested[8 + i * 4 ..][0..4], 4096, .little);
    nested[20] = 1;
    for (0..3) |i| @memcpy(nested[112 + i * 4096 ..][0..4096], &small);
    _ = try parseApplication(&raw);
    try std.testing.expectError(error.InvalidComposition, parseOwnerStack(&raw));
    for (0..3) |i| {
        const process_bytes = nested[112 + i * 4096 ..][0..4096];
        @memcpy(process_bytes, &Fixture.image(0x200000, 368 * 4096));
        _ = try parseApplication(&raw); // 368 image pages plus sixteen stack pages.
        @memcpy(raw[0..8], owner_stack_magic);
        @memcpy(nested[0..8], "AENMX010");
        try std.testing.expectError(error.InvalidComposition, parseOwnerStack(&raw));
        @memcpy(raw[0..8], application_magic);
        @memcpy(nested[0..8], "AENMX011");
        @memcpy(process_bytes, &Fixture.image(0x200000, 369 * 4096));
        try std.testing.expectError(error.InvalidComposition, parseApplication(&raw));
        @memcpy(process_bytes, &Fixture.image(0x400000, 4096));
        try std.testing.expectError(error.InvalidComposition, parseApplication(&raw));
        @memcpy(process_bytes, &small);
        process_bytes[124] = 7; // W+X on the actual process LOAD.
        try std.testing.expectError(error.InvalidComposition, parseApplication(&raw));
        @memcpy(process_bytes, &small);
    }
    try std.testing.expectError(error.InvalidComposition, parseOperatorNoteApplication(&raw));
    @memcpy(raw[0..8], operator_note_magic);
    _ = try parseOperatorNoteApplication(&raw);
    try std.testing.expectError(error.InvalidComposition, parseHomeRedirectionApplication(&raw));
    var larger = [_]u8{0} ** (raw.len - 1 + roles.zsh_operator_note_owner_code_limit + 1);
    @memcpy(larger[0..raw.len], &raw);
    const note = larger[0 .. larger.len - 1];
    std.mem.writeInt(u32, note[12..16], @intCast(note.len - 48 - 4096), .little);
    std.mem.writeInt(u32, note[48 + 4096 + 20 ..][0..4], roles.zsh_operator_note_owner_code_limit, .little);
    _ = try parseOperatorNoteApplication(note);
    @memcpy(note[0..8], application_magic);
    try std.testing.expectError(error.InvalidComposition, parseHomeRedirectionApplication(note));
    @memcpy(larger[0..8], operator_note_magic);
    std.mem.writeInt(u32, larger[12..16], @intCast(larger.len - 48 - 4096), .little);
    std.mem.writeInt(u32, larger[48 + 4096 + 20 ..][0..4], roles.zsh_operator_note_owner_code_limit + 1, .little);
    try std.testing.expectError(error.InvalidComposition, parseOperatorNoteApplication(&larger));
    var package = [_]u8{0} ** (raw.len - 1 + roles.bytecount_owner_code_limit + 1);
    @memcpy(package[0..raw.len], &raw);
    @memcpy(package[0..8], bytecount_magic);
    const exact = package[0 .. package.len - 1];
    std.mem.writeInt(u32, exact[12..16], @intCast(exact.len - 48 - 4096), .little);
    std.mem.writeInt(u32, exact[48 + 4096 + 20 ..][0..4], roles.bytecount_owner_code_limit, .little);
    _ = try parseBytecountApplication(exact);
    try std.testing.expectError(error.InvalidComposition, parseOperatorNoteApplication(exact));
    @memcpy(exact[0..8], operator_note_magic);
    try std.testing.expectError(error.InvalidComposition, parseOperatorNoteApplication(exact));
    try std.testing.expectError(error.InvalidComposition, parseBytecountApplication(exact));
    @memcpy(package[0..8], bytecount_magic);
    std.mem.writeInt(u32, package[12..16], @intCast(package.len - 48 - 4096), .little);
    std.mem.writeInt(u32, package[48 + 4096 + 20 ..][0..4], roles.bytecount_owner_code_limit + 1, .little);
    try std.testing.expectError(error.InvalidComposition, parseBytecountApplication(&package));
    @memcpy(exact[0..8], application_magic);
    try std.testing.expectError(error.InvalidComposition, parseApplication(exact));
    try std.testing.expectError(error.InvalidComposition, parseExternalApplication(exact));
    try std.testing.expectError(error.InvalidComposition, parseHomeRedirectionApplication(exact));
    @memcpy(raw[0..8], application_magic);
    @memcpy(nested[0..8], "AENMX010");
    try std.testing.expectError(error.InvalidComposition, parseApplication(&raw));
    @memcpy(raw[0..8], owner_stack_magic);
    _ = try parseOwnerStack(&raw); // Original selector still accepts its small closure.
    const payload_bytes = 128 + 41089 + 1 + 1 + 6;
    var leaf = [_]u8{0} ** (64 + 4096 + 112 + 3 * 4096 + 1 + payload_bytes);
    @memcpy(leaf[0..8], hash_magic);
    std.mem.writeInt(u32, leaf[8..12], 4096, .little);
    std.mem.writeInt(u32, leaf[12..16], 112 + 3 * 4096 + 1, .little);
    std.mem.writeInt(u32, leaf[16..20], payload_bytes, .little);
    @memcpy(leaf[64..][0..4096], raw[48..][0..4096]);
    @memcpy(leaf[64 + 4096 ..][0 .. 112 + 3 * 4096 + 1], raw[48 + 4096 ..]);
    @memcpy(leaf[64 + 4096 ..][0..8], "AENMX011");
    const payload = leaf[leaf.len - payload_bytes ..];
    @memcpy(payload[0..8], hash.magic);
    std.mem.writeInt(u32, payload[8..12], 1, .little);
    std.mem.writeInt(u32, payload[12..16], 4, .little);
    std.mem.writeInt(u32, payload[16..20], payload_bytes, .little);
    var data_offset: u32 = 128;
    for ([_]u32{ 41089, 1, 1, 6 }, 0..) |length, i| {
        const row = payload[32 + 24 * i ..][0..24];
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], data_offset, .little);
        std.mem.writeInt(u32, row[8..12], length, .little);
        data_offset += length;
    }
    @memcpy(payload[payload.len - 6 ..], "abcdef");
    const leaf_bundle = try parseHashApplication(&leaf);
    try std.testing.expectEqual(@as(usize, payload_bytes), leaf_bundle.boot_reference.len);
    try std.testing.expectError(error.InvalidComposition, parseBytecountApplication(&leaf));
    try std.testing.expectError(error.InvalidComposition, parseOperatorNoteApplication(&leaf));
    const hostile_fields = [_]usize{ 8, 12, 16, 20, 56, 63, 64 + 4096 + 112 + 4096 + 512 };
    for (hostile_fields) |at| {
        leaf[at] ^= 1;
        try std.testing.expectError(error.InvalidComposition, parseHashApplication(&leaf));
        leaf[at] ^= 1;
    }
    try std.testing.expectError(error.InvalidComposition, parseHashApplication(leaf[0 .. leaf.len - 1]));
    var excess = [_]u8{0} ** (leaf.len + 1);
    @memcpy(excess[0..leaf.len], &leaf);
    try std.testing.expectError(error.InvalidComposition, parseHashApplication(&excess));
    try std.testing.expectError(error.InvalidComposition, parseMawkApplication(&leaf));
    const mawk_payload_bytes = 192 + 1 + 1 + 3101 + 1757 + 1 + 1;
    var awk = [_]u8{0} ** (64 + 4096 + 112 + 3 * 4096 + 1 + mawk_payload_bytes);
    const prefix = leaf.len - payload_bytes;
    @memcpy(awk[0..prefix], leaf[0..prefix]);
    @memcpy(awk[0..8], mawk_magic);
    std.mem.writeInt(u32, awk[16..20], mawk_payload_bytes, .little);
    const awk_payload = awk[prefix..];
    @memcpy(awk_payload[0..8], mawk.magic);
    std.mem.writeInt(u32, awk_payload[8..12], 1, .little);
    std.mem.writeInt(u32, awk_payload[12..16], 6, .little);
    std.mem.writeInt(u32, awk_payload[16..20], mawk_payload_bytes, .little);
    var awk_offset: u32 = 192;
    for ([_]u32{ 1, 1, 3101, 1757, 1, 1 }, 0..) |length, i| {
        const row = awk_payload[32 + i * 24 ..][0..24];
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], awk_offset, .little);
        std.mem.writeInt(u32, row[8..12], length, .little);
        awk_offset += length;
    }
    const awk_bundle = try parseMawkApplication(&awk);
    try std.testing.expectEqual(@as(usize, mawk_payload_bytes), awk_bundle.boot_reference.len);
    try std.testing.expectError(error.InvalidComposition, parseHashApplication(&awk));
    @memcpy(awk[0..8], hash_magic);
    try std.testing.expectError(error.InvalidComposition, parseHashApplication(&awk));
    @memcpy(awk[0..8], mawk_magic);
    for ([_]usize{ 20, 56, 63, prefix + 12, prefix + 176, prefix + 191 }) |at| {
        awk[at] ^= 1;
        try std.testing.expectError(error.InvalidComposition, parseMawkApplication(&awk));
        awk[at] ^= 1;
    }
    var queries = [_]u8{0} ** (64 + 4096 + 112 + 3 * 4096 + 1 + query.descriptor_bytes);
    @memcpy(queries[0..prefix], leaf[0..prefix]);
    @memcpy(queries[0..8], query_magic);
    std.mem.writeInt(u32, queries[16..20], query.descriptor_bytes, .little);
    const manifest = queries[prefix..];
    @memcpy(manifest[0..8], query.magic);
    for ([_]u32{ 1, 3, 10, query.descriptor_bytes }, 0..) |value, i|
        std.mem.writeInt(u32, manifest[8 + i * 4 ..][0..4], value, .little);
    for (query.fixed_lengths, 0..) |fixed, i| {
        const row = manifest[64 + i * 64 ..][0..64];
        std.mem.writeInt(u32, row[0..4], @intCast(i + 1), .little);
        std.mem.writeInt(u32, row[4..8], if (i == 0 or i == 4) 0o700 else 0o600, .little);
        std.mem.writeInt(u32, row[8..12], @intCast(fixed orelse 1), .little);
    }
    const queries_bundle = try parseQueryApplication(&queries);
    try std.testing.expectEqual(@as(usize, 1024), queries_bundle.boot_reference.len);
    try std.testing.expectError(error.InvalidComposition, parseMawkApplication(&queries));
    try std.testing.expectError(error.InvalidComposition, parseHashApplication(&queries));
    try std.testing.expectError(error.InvalidComposition, parseBytecountApplication(&queries));
    for ([_]usize{ 20, 56, 63, prefix + 12, prefix + 704, prefix + 1023 }) |at| {
        queries[at] ^= 1;
        try std.testing.expectError(error.InvalidComposition, parseQueryApplication(&queries));
        queries[at] ^= 1;
    }
}

const TestApplicationImage = struct {
    fn image(address: u64, memsz: u64) [4096]u8 {
        var bytes = [_]u8{0} ** 4096;
        @memcpy(bytes[0..8], "\x7fELF\x02\x01\x01\x00");
        std.mem.writeInt(u16, bytes[16..18], 2, .little);
        std.mem.writeInt(u16, bytes[18..20], 62, .little);
        std.mem.writeInt(u32, bytes[20..24], 1, .little);
        std.mem.writeInt(u64, bytes[24..32], address + 512, .little);
        std.mem.writeInt(u64, bytes[32..40], 64, .little);
        std.mem.writeInt(u16, bytes[52..54], 64, .little);
        std.mem.writeInt(u16, bytes[54..56], 56, .little);
        std.mem.writeInt(u16, bytes[56..58], 4, .little);
        const headers = [_][8]u64{
            .{ 6, 4, 64, address + 64, address + 64, 224, 224, 8 },
            .{ 1, 5, 0, address, address, 4096, memsz, 4096 },
            .{ 7, 4, 768, address + 768, address + 768, 4, 4, 4 },
            .{ 0x6474e551, 6, 0, 0, 0, 0, 0, 16 },
        };
        for (headers, 0..) |header, i| {
            const offset = 64 + i * 56;
            std.mem.writeInt(u32, bytes[offset..][0..4], @intCast(header[0]), .little);
            std.mem.writeInt(u32, bytes[offset + 4 ..][0..4], @intCast(header[1]), .little);
            for (header[2..], 0..) |value, j| std.mem.writeInt(u64, bytes[offset + 8 + j * 8 ..][0..8], value, .little);
        }
        return bytes;
    }
};

test "compiler application requires AENFS018 and exact compiler reference" {
    const rows = [_]usize{ 64 + 64 + 1286 + 4, 64 + 64 + 666 + 4, 64 + 64 + 26428 + 69632 + 8 + 32 + 32, 64 + 64 + 35151 + 4 };
    const reference_length = rows[0] + rows[1] + rows[2] + rows[3];
    const nested_length = 192 + 3 * 4096 + 1;
    const allocator = std.testing.allocator;
    const raw = try allocator.alloc(u8, 64 + 4096 + nested_length + reference_length);
    defer allocator.free(raw);
    @memset(raw, 0);
    @memcpy(raw[0..8], cc_development_magic);
    std.mem.writeInt(u32, raw[8..12], 4096, .little);
    std.mem.writeInt(u32, raw[12..16], nested_length, .little);
    std.mem.writeInt(u32, raw[16..20], reference_length, .little);
    const image = TestApplicationImage.image(0x200000, 4096);
    @memcpy(raw[64..][0..4096], &image);
    const nested = raw[64 + 4096 ..][0..nested_length];
    @memcpy(nested[0..8], "AENMX012");
    for ([_]usize{ 8, 12, 16 }) |at| std.mem.writeInt(u32, nested[at..][0..4], 4096, .little);
    nested[20] = 1;
    for (0..3) |i| @memcpy(nested[192 + i * 4096 ..][0..4096], &image);
    const reference = raw[64 + 4096 + nested_length ..];
    var end: usize = 0;
    for ([_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVCC4", "AEDEVMA1" }, [_]u32{ 1286, 666, 26428, 35151 }, rows, 0..) |tag, notice, length, index| {
        @memcpy(reference[end..][0..8], tag);
        for (0..6) |i| std.mem.writeInt(u32, reference[end + 8 + i * 4 ..][0..4], 1, .little);
        std.mem.writeInt(u32, reference[end + 8 ..][0..4], 64, .little);
        std.mem.writeInt(u32, reference[end + 12 ..][0..4], notice, .little);
        if (index == 2) {
            for ([_]u32{ 69632, 8, 32, 32 }, 0..) |n, i|
                std.mem.writeInt(u32, reference[end + 16 + i * 4 ..][0..4], n, .little);
            const runner = reference[end + 64 + 64 + 26428 ..][0..69632];
            @memcpy(runner[0..4096], &image);
            std.mem.writeInt(u64, runner[64 + 56 + 32 ..][0..8], 69632, .little);
            std.mem.writeInt(u64, runner[64 + 56 + 40 ..][0..8], 69632, .little);
            std.mem.writeInt(u32, reference[end + 64 + 64 + 26428 + 69632 ..][0..4], 4096, .little);
            std.mem.writeInt(u32, reference[end + 64 + 64 + 26428 + 69632 + 4 ..][0..4], 131072, .little);
            std.mem.writeInt(u16, runner[56..58], 5, .little);
            const at = 64 + 4 * 56;
            std.mem.writeInt(u32, runner[at..][0..4], 1, .little);
            std.mem.writeInt(u32, runner[at + 4 ..][0..4], 6, .little);
            std.mem.writeInt(u64, runner[at + 16 ..][0..8], 0x200000 + 135168, .little);
            std.mem.writeInt(u64, runner[at + 40 ..][0..8], 65536, .little);
            std.mem.writeInt(u64, runner[at + 48 ..][0..8], 4096, .little);
            std.mem.writeInt(u64, runner[64 + 32 ..][0..8], 280, .little);
            std.mem.writeInt(u64, runner[64 + 40 ..][0..8], 280, .little);
        }
        end += length;
    }
    try std.testing.expectEqualStrings("AENFS018", cc_development_magic);
    try std.testing.expectEqual(reference_length, (try parseCcApplication(raw)).boot_reference.len);
    const expanded_owner = import_roles.cc_owner_code_limit;
    const expanded_nested = nested_length - 1 + expanded_owner;
    const larger = try allocator.alloc(u8, 64 + 4096 + expanded_nested + reference_length + 1);
    defer allocator.free(larger);
    @memset(larger, 0);
    @memcpy(larger[0 .. 64 + 4096 + nested_length - 1], raw[0 .. 64 + 4096 + nested_length - 1]);
    std.mem.writeInt(u32, larger[12..16], expanded_nested, .little);
    std.mem.writeInt(u32, larger[64 + 4096 + 20 ..][0..4], expanded_owner, .little);
    @memcpy(larger[64 + 4096 + expanded_nested ..][0..reference_length], reference);
    try std.testing.expectEqual(expanded_owner, (try parseCcApplication(larger[0 .. larger.len - 1])).session.supervisor.len);
    try std.testing.expectError(error.InvalidLaunch, launch.importApplicationBundle(larger[64 + 4096 ..][0..expanded_nested]));
    std.mem.writeInt(u32, larger[12..16], expanded_nested + 1, .little);
    std.mem.writeInt(u32, larger[64 + 4096 + 20 ..][0..4], expanded_owner + 1, .little);
    @memcpy(larger[64 + 4096 + expanded_nested + 1 ..][0..reference_length], reference);
    try std.testing.expectError(error.InvalidComposition, parseCcApplication(larger));
    try std.testing.expectError(error.InvalidComposition, parseMakeApplication(raw));
    try std.testing.expectError(error.InvalidComposition, parseDevelopmentApplication(raw));
    try std.testing.expectError(error.InvalidComposition, parseInstalledApplication(raw));
    try std.testing.expectError(error.InvalidComposition, parseDiskApplication(raw));
    try std.testing.expectError(error.InvalidComposition, parseChoiceApplication(raw));
    for ([_]*const [8:0]u8{ make_development_magic, development_magic, installed_magic, disk_development_magic, choice_development_magic }) |tag| {
        @memcpy(raw[0..8], tag);
        try std.testing.expectError(error.InvalidComposition, parseCcApplication(raw));
    }
    @memcpy(raw[0..8], cc_development_magic);
    for ([_]usize{ 8, 12, 16, 20, 56, 64 + 4096 + nested_length + rows[0] + rows[1] }) |at| {
        raw[at] ^= 1;
        try std.testing.expectError(error.InvalidComposition, parseCcApplication(raw));
        raw[at] ^= 1;
    }
}

test "Make application envelope uses its own version and exact complete four-row reference" {
    const reference_length = 4 * (64 + 64 + 4) + 1286 + 666 + 18652 + 35151;
    const nested_length = 192 + 3 * 4096 + 1;
    var raw: [64 + 4096 + nested_length + reference_length]u8 = @splat(0);
    @memcpy(raw[0..8], make_development_magic);
    std.mem.writeInt(u32, raw[8..12], 4096, .little);
    std.mem.writeInt(u32, raw[12..16], nested_length, .little);
    std.mem.writeInt(u32, raw[16..20], reference_length, .little);
    const image = TestApplicationImage.image(0x200000, 4096);
    @memcpy(raw[64..][0..4096], &image);
    const nested = raw[64 + 4096 ..][0..nested_length];
    @memcpy(nested[0..8], "AENMX012");
    for ([_]usize{ 8, 12, 16 }) |at| std.mem.writeInt(u32, nested[at..][0..4], 4096, .little);
    nested[20] = 1;
    for (0..3) |i| @memcpy(nested[192 + i * 4096 ..][0..4096], &image);
    const reference = raw[64 + 4096 + nested_length ..];
    var end: usize = 0;
    for ([_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVGC1", "AEDEVMA1" }, [_]u32{ 1286, 666, 18652, 35151 }) |tag, notice| {
        @memcpy(reference[end..][0..8], tag);
        for (0..6) |i| std.mem.writeInt(u32, reference[end + 8 + i * 4 ..][0..4], 1, .little);
        std.mem.writeInt(u32, reference[end + 8 ..][0..4], 64, .little);
        std.mem.writeInt(u32, reference[end + 12 ..][0..4], notice, .little);
        end += 64 + 64 + notice + 4;
    }
    try std.testing.expectEqualStrings("AENFS014", development_magic);
    try std.testing.expectEqualStrings("AENFS015", installed_magic);
    try std.testing.expectEqualStrings("AENFS016", disk_development_magic);
    try std.testing.expectEqualStrings("AENFS017", make_development_magic);
    try std.testing.expectEqualStrings("AENFS019", choice_development_magic);
    const parsed = try parseMakeApplication(&raw);
    try std.testing.expectError(error.InvalidComposition, parseInstalledApplication(&raw));
    try std.testing.expectEqual(reference_length, parsed.boot_reference.len);
    try std.testing.expectError(error.InvalidComposition, parseDevelopmentApplication(&raw));
    try std.testing.expectError(error.InvalidComposition, parseImportApplication(&raw));
    for ([_]usize{ 0, 8, 12, 16, 20, 56 }) |at| {
        raw[at] ^= 0xff;
        try std.testing.expectError(error.InvalidComposition, parseMakeApplication(&raw));
        raw[at] ^= 0xff;
    }
    @memcpy(raw[0..8], development_magic);
    try std.testing.expectError(error.InvalidComposition, parseMakeApplication(&raw));
    try std.testing.expectError(error.InvalidComposition, parseDevelopmentApplication(&raw));
    // The old unpublished four-row image shared the installed tag.
    @memcpy(raw[0..8], installed_magic);
    try std.testing.expectError(error.InvalidComposition, parseMakeApplication(&raw));
    try std.testing.expectError(error.InvalidComposition, parseInstalledApplication(&raw));
    @memcpy(raw[0..8], disk_development_magic);
    try std.testing.expectError(error.InvalidComposition, parseDiskApplication(&raw));
    const fourth = 64 + 64 + 35151 + 4;
    const disk = raw[0 .. raw.len - fourth];
    std.mem.writeInt(u32, disk[16..20], reference_length - fourth, .little);
    _ = try parseDiskApplication(disk);
    try std.testing.expectError(error.InvalidComposition, parseChoiceApplication(disk));
    @memcpy(disk[0..8], choice_development_magic);
    _ = try parseChoiceApplication(disk);
    try std.testing.expectError(error.InvalidComposition, parseDiskApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseInstalledApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseMakeApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseDevelopmentApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseChoiceApplication(&raw));
    @memcpy(disk[0..8], disk_development_magic);
    try std.testing.expectError(error.InvalidComposition, parseInstalledApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseMakeApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseDevelopmentApplication(disk));
    @memcpy(disk[0..8], installed_magic);
    _ = try parseInstalledApplication(disk);
    try std.testing.expectError(error.InvalidComposition, parseDevelopmentApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseDiskApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseMakeApplication(disk));
    @memcpy(disk[0..8], development_magic);
    _ = try parseDevelopmentApplication(disk);
    try std.testing.expectError(error.InvalidComposition, parseInstalledApplication(disk));
    try std.testing.expectError(error.InvalidComposition, parseDiskApplication(disk));
}

test "desktop outer selection validates every cache and unchanged engine framing" {
    const Fixture = struct {
        fn image(address: u64, memsz: u64) [4096]u8 {
            var bytes = [_]u8{0} ** 4096;
            @memcpy(bytes[0..8], "\x7fELF\x02\x01\x01\x00");
            std.mem.writeInt(u16, bytes[16..18], 2, .little);
            std.mem.writeInt(u16, bytes[18..20], 62, .little);
            std.mem.writeInt(u32, bytes[20..24], 1, .little);
            std.mem.writeInt(u64, bytes[24..32], address + 512, .little);
            std.mem.writeInt(u64, bytes[32..40], 64, .little);
            std.mem.writeInt(u16, bytes[52..54], 64, .little);
            std.mem.writeInt(u16, bytes[54..56], 56, .little);
            std.mem.writeInt(u16, bytes[56..58], 4, .little);
            const headers = [_][8]u64{
                .{ 6, 4, 64, address + 64, address + 64, 224, 224, 8 },
                .{ 1, 5, 0, address, address, 4096, memsz, 4096 },
                .{ 7, 4, 768, address + 768, address + 768, 4, 4, 4 },
                .{ 0x6474e551, 6, 0, 0, 0, 0, 0, 16 },
            };
            for (headers, 0..) |header, i| {
                const offset = 64 + i * 56;
                std.mem.writeInt(u32, bytes[offset..][0..4], @intCast(header[0]), .little);
                std.mem.writeInt(u32, bytes[offset + 4 ..][0..4], @intCast(header[1]), .little);
                for (header[2..], 0..) |value, j| std.mem.writeInt(u64, bytes[offset + 8 + j * 8 ..][0..8], value, .little);
            }
            return bytes;
        }
    };
    var raw = [_]u8{0} ** (48 + 4096 + 112 + 3 * 4096 + 1);
    @memcpy(raw[0..8], desktop_magic);
    std.mem.writeInt(u32, raw[8..12], 4096, .little);
    std.mem.writeInt(u32, raw[12..16], 112 + 3 * 4096 + 1, .little);
    @memset(raw[16..48], 0x21);
    const small = Fixture.image(0x200000, 4096);
    @memcpy(raw[48..][0..4096], &small);
    const nested = raw[48 + 4096 ..];
    @memcpy(nested[0..8], "AENMX013");
    for (0..3) |i| std.mem.writeInt(u32, nested[8 + i * 4 ..][0..4], 4096, .little);
    nested[20] = 1;
    @memset(nested[32..112], 0x42);
    for (0..3) |i| @memcpy(nested[112 + i * 4096 ..][0..4096], &small);
    const parsed = try parseDesktop(&raw);
    try std.testing.expectEqualSlices(u8, raw[16..48], parsed.engine_entropy);
    try std.testing.expectEqualSlices(u8, nested[32..112], parsed.session.entropy);
    try std.testing.expectEqual(@as(u64, 48 + elf.large_limits.file_bytes + 112 + 3 * elf.desktop_limits.file_bytes + roles.desktop_owner_code_limit), desktop_envelope_limit);
    try std.testing.expectError(error.InvalidComposition, parseApplication(&raw));
    try std.testing.expectError(error.InvalidComposition, parseOwnerStack(&raw));
    try std.testing.expectError(error.InvalidComposition, parse(&raw));
    for (0..3) |i| {
        const bytes = nested[112 + i * 4096 ..][0..4096];
        @memcpy(bytes, &Fixture.image(0x200000, 1264 * 4096));
        _ = try parseDesktop(&raw);
        @memcpy(bytes, &Fixture.image(0x200000, 1265 * 4096));
        try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
        @memcpy(bytes, &Fixture.image(0x7ff000, 4096));
        _ = try parseDesktop(&raw);
        @memcpy(bytes, &Fixture.image(0x7ff000, 4097));
        try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
        @memcpy(bytes, &small);
        bytes[124] = 7;
        try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
        @memcpy(bytes, &small);
    }
    for ([_][]const u8{ "AENMX010", "AENMX011", "AENMX012" }) |tag| {
        @memcpy(nested[0..8], tag);
        try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
    }
    @memcpy(nested[0..8], "AENMX013");
    for ([_][]const u8{ owner_stack_magic, application_magic, import_magic }) |tag| {
        @memcpy(raw[0..8], tag);
        try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
    }
    @memcpy(raw[0..8], desktop_magic);
    raw[48] = 0;
    try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
    @memcpy(raw[48..][0..4096], &Fixture.image(0x10000000, 4096));
    try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
    @memcpy(raw[48..][0..4096], &small);
    for ([_]usize{ 8, 12 }) |at| {
        const saved = std.mem.readInt(u32, raw[at..][0..4], .little);
        for ([_]u32{ 0, std.math.maxInt(u32) }) |length| {
            std.mem.writeInt(u32, raw[at..][0..4], length, .little);
            try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
        }
        std.mem.writeInt(u32, raw[at..][0..4], saved, .little);
    }
    for (0..48) |length| try std.testing.expectError(error.InvalidComposition, parseDesktop(raw[0..length]));
    try std.testing.expectError(error.InvalidComposition, parseDesktop(raw[0 .. raw.len - 1]));
    nested[24] = 1;
    try std.testing.expectError(error.InvalidComposition, parseDesktop(&raw));
    nested[24] = 0;
    // A desktop selector does not inherit later, larger Owner code allowances.
    const larger = try std.testing.allocator.alloc(u8, raw.len - 1 + roles.desktop_owner_code_limit + 1);
    defer std.testing.allocator.free(larger);
    @memset(larger, 0);
    @memcpy(larger[0..raw.len], &raw);
    const exact = larger[0 .. larger.len - 1];
    std.mem.writeInt(u32, exact[12..16], @intCast(exact.len - 48 - 4096), .little);
    std.mem.writeInt(u32, exact[48 + 4096 + 20 ..][0..4], roles.desktop_owner_code_limit, .little);
    _ = try parseDesktop(exact);
    std.mem.writeInt(u32, larger[12..16], @intCast(larger.len - 48 - 4096), .little);
    std.mem.writeInt(u32, larger[48 + 4096 + 20 ..][0..4], roles.desktop_owner_code_limit + 1, .little);
    try std.testing.expectError(error.InvalidComposition, parseDesktop(larger));
}
