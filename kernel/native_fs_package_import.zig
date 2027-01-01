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

// One identity covers the complete sorted kernel-held archive, including every
// length word. The one-page Owner descriptor grants no executable mapping.
pub const rescue_set_sha256 = "f6daf7ac6bb5f380b42895988b3f5989f16dee192b499744da7f132b0adada19";
pub const rescue_paths_sha256 = "549448cfb074acaca80d0c4b5e6c3f04e4256114365126c41e801b3d17207e6e";
pub const rescue_names_sha256 = "1ab92f28ec03e2eceb49b8a1f5fb770c5f6a2a8b7f529d5555acafa16c93b4b7";
pub const rescue_inspect_sha256 = "f113fbcfb21bf19c18df692c2767ad37c38590775463d13e5e63f43bf530d5ad";
pub const rescue_transform_sha256 = "ac72e0e0b4cca609373769cfc185e2ec32fbd0af15703401e15e3b85bb33ba83";
pub const rescue_dirs_sha256 = "3ca76da0be33f854c97deb31ec7a2c969e0ff3780a7fcf92da8873d2f23b94e9";
pub const rescue_backup_sha256 = "b6542252dd9c3387e81c17534859ea9613e01f7f84e5ee18cc8aa4d1e6f31884";
pub const rescue_select_sha256 = "6dfb07dffa87612ccf5b9a41907497a6ab27145b1247b11dfe6775f5c06fadf9";
pub const rescue_move_sha256 = "b0fc37a7d04db1f41e991e76a9a1e488decc0543f42d996ad6af557822448ad2";
pub const rescue_set_reference_bytes = 1024;
pub const rescue_set_toybox_index = 15;
pub const rescue_set_archive_entries = rescue_set_toybox_index + 1;
pub const rescue_set_invocations = [_][]const []const u8{
    &.{ "awk", "{print $1}" },
    &.{ "chmod", "600", "/missing" },
    &.{ "cmp", "/missing", "/absent" },
    &.{ "cp", "/missing", "/absent" },
    &.{ "find", "/missing", "-print" },
    &.{ "grep", "-F", "Aether" },
    &.{ "ls", "/missing" },
    &.{ "mv", "/missing", "/absent" },
    &.{ "rm", "/missing" },
    &.{ "sed", "s/old/new/g" },
    &.{"sha256sum"},
    &.{ "sort", "--parallel=1", "-S", "64K" },
    &.{ "stty", "-a" },
    &.{ "tail", "-n", "2" },
    &.{ "tr", "-d", "[:space:]" },
    &.{"true"},
    &.{"false"},
    &.{ "printf", "TOOL:%s:%d\\n", "ok", "7" },
    &.{ "echo", "TOOLS", "ok" },
    &.{ "[", "yes", "=", "yes", "]" },
    &.{"pwd"},
    &.{ "basename", "/a/b" },
    &.{ "dirname", "/a/b" },
    &.{ "test", "-e", "/missing" },
    &.{ "cat", "/missing" },
    &.{ "head", "/missing" },
    &.{ "wc", "/missing" },
    &.{ "mkdir", "/missing" },
    &.{ "rmdir", "/missing" },
    &.{ "ln", "/missing", "/new" },
    &.{ "mktemp", "-q", "/tmp/rXXXXXX" },
};
// This profile changes only the named regular-file consumers. The older table
// and archive identity remain available to their existing selections.
pub const rescue_paths_invocations = blk: {
    var selected = rescue_set_invocations;
    selected[3] = &.{ "cp", "/home/backup", "/home/active" };
    selected[6] = &.{ "ls", "/home/active" };
    selected[7] = &.{ "mv", "/home/active", "/home/moved" };
    selected[8] = &.{ "rm", "/home/moved" };
    selected[24] = &.{ "cat", "/home/active" };
    break :blk selected;
};
pub fn parseRescuePaths(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_paths_sha256);
}
pub fn rescuePathsArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_paths_sha256);
}

pub fn parseRescueMove(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_move_sha256);
}
pub fn rescueMoveArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_move_sha256);
}
pub fn rescueMoveCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (rescueSelectCommand(args)) |index| return index;
    if (args.argc != 3 or args.envc != 0 or args.role != 0 or args.used < 4 or args.used > args.strings.len or args.offsets[0] != 0 or args.offsets[1] != 3 or !std.mem.eql(u8, args.strings[0..3], "mv\x00")) return null;
    var paths: [2][]const u8 = undefined;
    var at: usize = 3;
    for (&paths, 0..) |*path, i| {
        if (at >= args.used or args.offsets[i + 1] != at) return null;
        const length = std.mem.indexOfScalar(u8, args.strings[at..args.used], 0) orelse return null;
        path.* = args.strings[at..][0..length];
        if (!rescueBackupPath(path.*)) return null;
        at += length + 1;
    }
    if (at != args.used or std.mem.eql(u8, paths[0], paths[1]) or !std.mem.allEqual(u16, args.offsets[3..], 0) or !std.mem.allEqual(u8, args.strings[at..], 0)) return null;
    return 7;
}
pub fn rescueMoveExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueMove(reference) catch return null;
    const cmd = rescueMoveCommand(args) orelse return null;
    const entries = rescueMoveArchive(archive) catch return null;
    return entries[if (cmd < rescue_set_toybox_index) cmd else rescue_set_toybox_index];
}

pub fn parseRescueSelect(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_select_sha256);
}
pub fn rescueSelectArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_select_sha256);
}
pub fn rescueSelectCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (rescueBackupCommand(args)) |index| return index;
    if (args.argc != 3 or args.envc != 0 or args.role != 0 or args.used < 7 or args.used > args.strings.len or args.offsets[0] != 0 or args.offsets[1] != 3 or args.offsets[2] != 6) return null;
    if (!std.mem.eql(u8, args.strings[0..6], "ls\x00-1\x00") or args.strings[args.used - 1] != 0 or !rescueNamesPath(args.strings[6 .. args.used - 1]) or !std.mem.allEqual(u16, args.offsets[3..], 0) or !std.mem.allEqual(u8, args.strings[args.used..], 0)) return null;
    return 6;
}
pub fn rescueSelectExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueSelect(reference) catch return null;
    const cmd = rescueSelectCommand(args) orelse return null;
    const entries = rescueSelectArchive(archive) catch return null;
    return entries[if (cmd < rescue_set_toybox_index) cmd else rescue_set_toybox_index];
}

pub fn parseRescueBackup(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_backup_sha256);
}
pub fn rescueBackupArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_backup_sha256);
}
pub fn rescueBackupPath(path: []const u8) bool {
    if (!std.mem.startsWith(u8, path, "/home/")) return false;
    const relative = path[6..];
    if (relative.len > 16) return false;
    const slash = std.mem.indexOfScalar(u8, relative, '/') orelse return false;
    if (slash == 0 or slash + 1 == relative.len or std.mem.indexOfScalar(u8, relative[slash + 1 ..], '/') != null) return false;
    for ([_][]const u8{ relative[0..slash], relative[slash + 1 ..] }) |part| {
        if (!(std.ascii.isAlphanumeric(part[0]) or part[0] == '_')) return false;
        var dot = false;
        for (part) |c| {
            const next = c == '.';
            if (!(std.ascii.isAlphanumeric(c) or c == '_' or c == '-' or next) or (dot and next)) return false;
            dot = next;
        }
    }
    return true;
}
pub fn rescueBackupCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (rescueDirsCommand(args)) |index| return index;
    if (args.argc == 0 or args.envc != 0 or args.role != 0 or args.used > args.strings.len or args.offsets[0] != 0) return null;
    const end = std.mem.indexOfScalar(u8, args.strings[0..args.used], 0) orelse return null;
    const cmd = args.strings[0..end];
    const index: usize = if (std.mem.eql(u8, cmd, "cp")) 3 else if (std.mem.eql(u8, cmd, "cmp")) 2 else if (std.mem.eql(u8, cmd, "cat")) 24 else if (std.mem.eql(u8, cmd, "rm")) 8 else if (std.mem.eql(u8, cmd, "sha256sum")) 10 else return null;
    const count: usize = if (index == 3 or index == 2) 2 else 1;
    if (args.argc != count + 1) return null;
    var nested: usize = 0;
    var at = end + 1;
    for (0..count) |i| {
        if (at >= args.used or args.offsets[i + 1] != at) return null;
        const len = std.mem.indexOfScalar(u8, args.strings[at..args.used], 0) orelse return null;
        const p = args.strings[at..][0..len];
        if (rescueBackupPath(p)) {
            nested += 1;
        } else if (!rescueNamesPath(p)) return null;
        at += len + 1;
    }
    if (nested != 1 or at != args.used or !std.mem.allEqual(u16, args.offsets[args.argc..], 0) or !std.mem.allEqual(u8, args.strings[at..], 0)) return null;
    return index;
}
pub fn rescueBackupExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueBackup(reference) catch return null;
    const cmd = rescueBackupCommand(args) orelse return null;
    const entries = rescueBackupArchive(archive) catch return null;
    return entries[if (cmd < rescue_set_toybox_index) cmd else rescue_set_toybox_index];
}

pub fn parseRescueDirs(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_dirs_sha256);
}
pub fn rescueDirsArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_dirs_sha256);
}
pub fn rescueDirsCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (rescueTransformCommand(args)) |index| return index;
    if (args.argc == 0 or args.envc != 0 or args.role != 0 or args.used > args.strings.len) return null;
    // Empty words mark the sole path operand; the other words are exact syntax.
    const forms = [_]struct { index: usize, path: usize, words: []const []const u8 }{
        .{ .index = 27, .path = 1, .words = &.{ "mkdir", "" } },
        .{ .index = 28, .path = 1, .words = &.{ "rmdir", "" } },
        .{ .index = 6, .path = 2, .words = &.{ "ls", "-d", "" } },
        .{ .index = 4, .path = 1, .words = &.{ "find", "", "-maxdepth", "0", "-type", "d", "-perm", "0700" } },
        .{ .index = 4, .path = 1, .words = &.{ "find", "", "-maxdepth", "0", "-type", "d", "-perm", "0755" } },
        .{ .index = 1, .path = 2, .words = &.{ "chmod", "700", "" } },
        .{ .index = 1, .path = 2, .words = &.{ "chmod", "755", "" } },
    };
    for (forms) |form| {
        if (args.argc != form.words.len) continue;
        var at: usize = 0;
        var matched = true;
        for (form.words, 0..) |word, i| {
            if (at >= args.used or args.offsets[i] != at) {
                matched = false;
                break;
            }
            const length = std.mem.indexOfScalar(u8, args.strings[at..args.used], 0) orelse {
                matched = false;
                break;
            };
            const value = args.strings[at..][0..length];
            if (!(if (i == form.path) rescueNamesPath(value) else std.mem.eql(u8, value, word))) {
                matched = false;
                break;
            }
            at += length + 1;
        }
        if (matched and at == args.used and std.mem.allEqual(u16, args.offsets[args.argc..], 0) and
            std.mem.allEqual(u8, args.strings[at..], 0)) return form.index;
    }
    return null;
}
pub fn rescueDirsExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueDirs(reference) catch return null;
    const command = rescueDirsCommand(args) orelse return null;
    const entries = rescueDirsArchive(archive) catch return null;
    return entries[if (command < rescue_set_toybox_index) command else rescue_set_toybox_index];
}

pub fn parseRescueTransform(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_transform_sha256);
}
pub fn rescueTransformArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_transform_sha256);
}
pub fn rescueTransformCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (rescueInspectCommand(args)) |index| return index;
    if (args.argc == 0 or args.envc != 0 or args.role != 0 or args.used > args.strings.len) return null;
    const command_end = std.mem.indexOfScalar(u8, args.strings[0..args.used], 0) orelse return null;
    const command = args.strings[0..command_end];
    const index: usize = if (std.mem.eql(u8, command, "head")) 25 else if (std.mem.eql(u8, command, "wc")) 26 else if (std.mem.eql(u8, command, "sort")) 11 else if (std.mem.eql(u8, command, "awk")) 0 else return null;
    const prefix: []const []const u8 = switch (index) {
        25 => &.{ "head", "-n", "2" },
        26 => &.{ "wc", "-l" },
        else => rescue_set_invocations[index],
    };
    if (args.argc != prefix.len + 1) return null;
    var at: usize = 0;
    for (prefix, 0..) |word, i| {
        if (at > args.used or word.len + 1 > args.used - at or args.offsets[i] != at or
            !std.mem.eql(u8, args.strings[at..][0..word.len], word) or args.strings[at + word.len] != 0) return null;
        at += word.len + 1;
    }
    if (at >= args.used or args.offsets[prefix.len] != at) return null;
    const length = std.mem.indexOfScalar(u8, args.strings[at..args.used], 0) orelse return null;
    if (!rescueNamesPath(args.strings[at..][0..length])) return null;
    at += length + 1;
    if (at != args.used or !std.mem.allEqual(u16, args.offsets[args.argc..], 0) or
        !std.mem.allEqual(u8, args.strings[at..], 0)) return null;
    return index;
}
pub fn rescueTransformExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueTransform(reference) catch return null;
    const command = rescueTransformCommand(args) orelse return null;
    const entries = rescueTransformArchive(archive) catch return null;
    return entries[if (command < rescue_set_toybox_index) command else rescue_set_toybox_index];
}

pub fn parseRescueInspect(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_inspect_sha256);
}
pub fn rescueInspectArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_inspect_sha256);
}
pub fn rescueInspectCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (rescueNamesCommand(args)) |index| return index;
    if (args.argc == 0 or args.envc != 0 or args.role != 0 or args.used > args.strings.len) return null;
    const command_end = std.mem.indexOfScalar(u8, args.strings[0..args.used], 0) orelse return null;
    const command = args.strings[0..command_end];
    const index: usize = if (std.mem.eql(u8, command, "grep")) 5 else if (std.mem.eql(u8, command, "sed")) 9 else if (std.mem.eql(u8, command, "tail")) 13 else if (std.mem.eql(u8, command, "sha256sum")) 10 else if (std.mem.eql(u8, command, "cmp")) 2 else return null;
    const operands: usize = if (index == 2) 2 else 1;
    const prefix = rescue_set_invocations[index][0..if (index == 2) 1 else rescue_set_invocations[index].len];
    if (args.argc != prefix.len + operands) return null;
    var at: usize = 0;
    for (prefix, 0..) |word, i| {
        if (at > args.used or word.len + 1 > args.used - at or args.offsets[i] != at or
            !std.mem.eql(u8, args.strings[at..][0..word.len], word) or args.strings[at + word.len] != 0) return null;
        at += word.len + 1;
    }
    var paths: [2][]const u8 = undefined;
    for (0..operands) |i| {
        if (at >= args.used or args.offsets[prefix.len + i] != at) return null;
        const length = std.mem.indexOfScalar(u8, args.strings[at..args.used], 0) orelse return null;
        const path = args.strings[at..][0..length];
        if (!rescueNamesPath(path)) return null;
        paths[i] = path;
        at += length + 1;
    }
    if (at != args.used or !std.mem.allEqual(u16, args.offsets[args.argc..], 0) or !std.mem.allEqual(u8, args.strings[at..], 0) or
        (operands == 2 and std.mem.eql(u8, paths[0], paths[1]))) return null;
    return index;
}
pub fn rescueInspectExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueInspect(reference) catch return null;
    const command = rescueInspectCommand(args) orelse return null;
    const entries = rescueInspectArchive(archive) catch return null;
    return entries[if (command < rescue_set_toybox_index) command else rescue_set_toybox_index];
}

pub fn parseRescueNames(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_names_sha256);
}
pub fn rescueNamesArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_names_sha256);
}
pub fn rescueNamesPath(path: []const u8) bool {
    if (!std.mem.startsWith(u8, path, "/home/")) return false;
    const leaf = path[6..];
    if (leaf.len == 0 or leaf.len > 16 or !(std.ascii.isAlphanumeric(leaf[0]) or leaf[0] == '_')) return false;
    var previous_dot = false;
    for (leaf) |char| {
        const dot = char == '.';
        if (!(std.ascii.isAlphanumeric(char) or char == '_' or char == '-' or dot) or (previous_dot and dot)) return false;
        previous_dot = dot;
    }
    return true;
}
pub fn rescueNamesCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    if (args.argc == 0 or args.envc != 0 or args.role != 0 or args.used > args.strings.len or args.offsets[0] != 0) return null;
    const command_end = std.mem.indexOfScalar(u8, args.strings[0..args.used], 0) orelse return null;
    const command = args.strings[0..command_end];
    const index: usize = if (std.mem.eql(u8, command, "cat")) 24 else if (std.mem.eql(u8, command, "ls")) 6 else if (std.mem.eql(u8, command, "rm")) 8 else if (std.mem.eql(u8, command, "cp")) 3 else if (std.mem.eql(u8, command, "mv")) 7 else return rescuePathsCommand(args);
    const operands: usize = if (index == 3 or index == 7) 2 else 1;
    if (args.argc != operands + 1) return null;
    var paths: [2][]const u8 = undefined;
    var at = command_end + 1;
    for (0..operands) |i| {
        if (at >= args.used or args.offsets[i + 1] != at) return null;
        const length = std.mem.indexOfScalar(u8, args.strings[at..args.used], 0) orelse return null;
        const path = args.strings[at..][0..length];
        if (!rescueNamesPath(path)) return null;
        paths[i] = path;
        at += length + 1;
    }
    if (at != args.used or !std.mem.allEqual(u16, args.offsets[args.argc..], 0) or !std.mem.allEqual(u8, args.strings[at..], 0) or
        (operands == 2 and std.mem.eql(u8, paths[0], paths[1]))) return null;
    return index;
}
pub fn rescueNamesExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueNames(reference) catch return null;
    const command = rescueNamesCommand(args) orelse return null;
    const entries = rescueNamesArchive(archive) catch return null;
    return entries[if (command < rescue_set_toybox_index) command else rescue_set_toybox_index];
}

pub fn parseRescueSet(raw: []const u8) Error!Payload {
    return parseRescueSetWithPin(raw, rescue_set_sha256);
}
fn parseRescueSetWithPin(raw: []const u8, comptime pin: *const [64]u8) Error!Payload {
    if (raw.len != rescue_set_reference_bytes or !std.mem.eql(u8, raw[0..8], "AERSET01") or
        !std.mem.allEqual(u8, raw[40..], 0)) return error.InvalidPayload;
    var expected: [32]u8 = undefined;
    _ = std.fmt.hexToBytes(&expected, pin) catch return error.InvalidPayload;
    if (!std.mem.eql(u8, raw[8..40], &expected)) return error.InvalidPayload;
    var result = std.mem.zeroes(Payload);
    result.raw = raw;
    result.phase = 8;
    return result;
}
pub fn rescueSetArchive(raw: []const u8) Error![rescue_set_archive_entries][]const u8 {
    return rescueSetArchiveWithPin(raw, rescue_set_sha256);
}
fn rescueSetArchiveWithPin(raw: []const u8, comptime pin: *const [64]u8) Error![rescue_set_archive_entries][]const u8 {
    if (raw.len > rescue_set_archive_entries * (4 + elf.application_limits.file_bytes) or
        !matchesDigest(raw, pin)) return error.InvalidPayload;
    var entries: [rescue_set_archive_entries][]const u8 = undefined;
    var at: usize = 0;
    for (&entries) |*entry| {
        if (raw.len - at < 4) return error.InvalidPayload;
        const length: usize = std.mem.readInt(u32, raw[at..][0..4], .little);
        at += 4;
        if (length == 0 or length > elf.application_limits.file_bytes or length > raw.len - at) return error.InvalidPayload;
        entry.* = raw[at..][0..length];
        at += length;
    }
    if (at != raw.len) return error.InvalidPayload;
    return entries;
}
pub fn rescueSetCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    return rescueCommand(args, &rescue_set_invocations);
}
pub fn rescuePathsCommand(args: *const @import("native_launch.zig").ImportArguments) ?usize {
    return rescueCommand(args, &rescue_paths_invocations);
}
fn rescueCommand(args: *const @import("native_launch.zig").ImportArguments, comptime invocations: []const []const []const u8) ?usize {
    if (args.argc == 0 or args.envc != 0 or args.role != 0 or args.used > args.strings.len) return null;
    for (invocations, 0..) |form, index| {
        if (args.argc != form.len) continue;
        var at: usize = 0;
        var matched = true;
        for (form, 0..) |word, i| {
            if (at > args.used or word.len + 1 > args.used - at or args.offsets[i] != at or
                !std.mem.eql(u8, args.strings[at..][0..word.len], word) or args.strings[at + word.len] != 0)
            {
                matched = false;
                break;
            }
            at += word.len + 1;
        }
        if (matched and at == args.used and std.mem.allEqual(u16, args.offsets[form.len..], 0) and
            std.mem.allEqual(u8, args.strings[at..], 0)) return index;
    }
    return null;
}
pub fn rescueSetExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescueSet(reference) catch return null;
    const command = rescueSetCommand(args) orelse return null;
    const entries = rescueSetArchive(archive) catch return null;
    return entries[if (command < rescue_set_toybox_index) command else rescue_set_toybox_index];
}
pub fn rescuePathsExecutable(reference: []const u8, archive: []const u8, args: *const @import("native_launch.zig").ImportArguments) ?[]const u8 {
    _ = parseRescuePaths(reference) catch return null;
    const command = rescuePathsCommand(args) orelse return null;
    const entries = rescuePathsArchive(archive) catch return null;
    return entries[if (command < rescue_set_toybox_index) command else rescue_set_toybox_index];
}

// The dedicated GNU image is an immutable build input. This target identity
// is separate from Toybox; only its complete checked bytes may be executed.
pub const rescue_tr_sha256 = "0a05cca0b9bbdcafe4d1f70957b0046407381fee4792a2148ab7e9da545a07e1";
pub const rescue_tr_maximum_bytes = 64 + 176 * 1024;
pub fn parseRescueTr(raw: []const u8) Error!Payload {
    return parseRescueTrWithPin(raw, rescue_tr_sha256);
}
fn parseRescueTrWithPin(raw: []const u8, comptime pin: *const [64]u8) Error!Payload {
    if (raw.len < 64 or raw.len > rescue_tr_maximum_bytes or
        !std.mem.eql(u8, raw[0..8], "AERTR001") or
        !std.mem.allEqual(u8, raw[12..64], 0)) return error.InvalidPayload;
    const length: usize = std.mem.readInt(u32, raw[8..12], .little);
    if (length == 0 or length > 176 * 1024 or raw.len != 64 + length or
        !matchesDigest(raw[64..], pin)) return error.InvalidPayload;
    var result = std.mem.zeroes(Payload);
    result.raw = raw;
    result.phase = 8;
    result.members[18] = .{ .offset = 64, .length = length, .digest = undefined };
    _ = std.fmt.hexToBytes(&result.members[18].digest, pin) catch return error.InvalidPayload;
    return result;
}
/// The canonical packed vector must contain only tr -d '[:space:]'.
pub fn rescueTrArguments(args: *const @import("native_launch.zig").ImportArguments) bool {
    return args.argc == 3 and args.envc == 0 and args.role == 0 and args.used == 16 and
        args.offsets[0] == 0 and args.offsets[1] == 3 and args.offsets[2] == 6 and
        std.mem.allEqual(u16, args.offsets[3..], 0) and
        std.mem.eql(u8, args.strings[0..16], "tr\x00-d\x00[:space:]\x00") and
        std.mem.allEqual(u8, args.strings[16..], 0);
}
pub fn matchesRescueTrExecutable(reference: []const u8, bytes: []const u8, args: *const @import("native_launch.zig").ImportArguments) bool {
    if (!rescueTrArguments(args)) return false;
    const selected = parseRescueTr(reference) catch return false;
    const member = selected.members[18];
    return bytes.len == member.length and std.mem.eql(u8, bytes, reference[member.offset..][0..member.length]);
}

/// Only bare selected applet names may enter the diskless rescue image. The
/// packed vector has already passed importArguments; it cannot select a role.
pub fn matchesRescueExecutable(reference: []const u8, bytes: []const u8, args: *const @import("native_launch.zig").ImportArguments) bool {
    if (args.role != 0 or args.argc == 0 or args.used == 0 or args.used > args.strings.len or args.offsets[0] != 0) return false;
    const command = std.mem.sliceTo(args.strings[0..args.used], 0);
    const names = [_][]const u8{ "printf", "test", "[", "true", "false", "echo", "pwd", "cat", "wc", "head", "mkdir", "rmdir", "ln", "basename", "dirname", "mktemp" };
    var allowed = false;
    for (names) |name| allowed = allowed or std.mem.eql(u8, command, name);
    if (!allowed) return false;
    const selected = parseDevelopment(reference) catch return false;
    const pair = selected.members[18];
    return bytes.len == pair.length and std.mem.eql(u8, bytes, reference[pair.offset..][0..pair.length]);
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

test "rescue tools bind exact bare names to only the complete immutable pair image" {
    const first = 64 + 1 + 1286 + 4;
    const third = first + 64 + 2 + 666 + 4;
    const end = third + 64 + 3 + 18652 + 4;
    var raw = [_]u8{0} ** end;
    for ([_]usize{ 0, first, third }, [_]*const [8]u8{ "AEDEV001", "AEDEVWC1", "AEDEVGC1" }, [_]u32{ 1286, 666, 18652 }, 1..) |at, tag, notice, size| {
        @memcpy(raw[at..][0..8], tag);
        for (0..6) |i| std.mem.writeInt(u32, raw[at + 8 + i * 4 ..][0..4], 1, .little);
        std.mem.writeInt(u32, raw[at + 8 ..][0..4], @intCast(size), .little);
        std.mem.writeInt(u32, raw[at + 12 ..][0..4], notice, .little);
    }
    @memcpy(raw[third + 64 ..][0..3], "elf");
    var args = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
    args.argc = 1;
    const names = [_][]const u8{ "printf", "test", "[", "true", "false", "echo", "pwd", "cat", "wc", "head", "mkdir", "rmdir", "ln", "basename", "dirname", "mktemp" };
    for (names) |name| {
        args.strings = @splat(0);
        @memcpy(args.strings[0..name.len], name);
        args.used = name.len + 1;
        try std.testing.expect(matchesRescueExecutable(&raw, "elf", &args));
    }
    for ([_][]const u8{ "", "/bin/cat", "./cat", "../cat", "toybox", "sh", "env", "catx", " cat", "cat ", "CAT" }) |name| {
        args.strings = @splat(0);
        @memcpy(args.strings[0..name.len], name);
        args.used = name.len + 1;
        try std.testing.expect(!matchesRescueExecutable(&raw, "elf", &args));
    }
    args.strings = @splat(0);
    @memcpy(args.strings[0..4], "cat\x00");
    args.used = 4;
    try std.testing.expect(!matchesRescueExecutable(&raw, "elF", &args));
    try std.testing.expect(!matchesRescueExecutable(&raw, "el", &args));
    try std.testing.expect(!matchesRescueExecutable(raw[0 .. end - 1], "elf", &args));
    args.role = 3;
    try std.testing.expect(!matchesRescueExecutable(&raw, "elf", &args));
    args.role = 0;
    args.argc = 0;
    try std.testing.expect(!matchesRescueExecutable(&raw, "elf", &args));
}

test "GNU tr reference framing identity and exact closed invocation" {
    var raw: [67]u8 = @splat(0);
    @memcpy(raw[0..8], "AERTR001");
    std.mem.writeInt(u32, raw[8..12], 3, .little);
    @memcpy(raw[64..67], "elf");
    const pin = "780d84b20d7ae7e6292919399348bdbf96025270136198083fc8a4da398b5ca9";
    const parsed = try parseRescueTrWithPin(&raw, pin);
    try std.testing.expectEqual(@as(u32, 8), parsed.phase);
    try std.testing.expectEqual(@as(usize, 64), parsed.members[18].offset);
    try std.testing.expectEqual(@as(usize, 3), parsed.members[18].length);
    for (parsed.members[0..18]) |member| try std.testing.expectEqual(@as(usize, 0), member.length);
    for ([_]usize{ 0, 8, 12, 63, 64, 66 }) |at| {
        raw[at] ^= 1;
        try std.testing.expectError(error.InvalidPayload, parseRescueTrWithPin(&raw, pin));
        raw[at] ^= 1;
    }
    try std.testing.expectError(error.InvalidPayload, parseRescueTrWithPin(raw[0..66], pin));
    try std.testing.expectError(error.InvalidPayload, parseRescueTrWithPin(raw[0..63], pin));
    var extra: [68]u8 = @splat(0);
    @memcpy(extra[0..67], &raw);
    try std.testing.expectError(error.InvalidPayload, parseRescueTrWithPin(&extra, pin));
    try std.testing.expectError(error.InvalidPayload, parseRescueTrWithPin(&raw, "0000000000000000000000000000000000000000000000000000000000000000"));
    var args = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
    args.argc = 3;
    args.used = 16;
    args.offsets[1] = 3;
    args.offsets[2] = 6;
    @memcpy(args.strings[0..16], "tr\x00-d\x00[:space:]\x00");
    try std.testing.expect(rescueTrArguments(&args));
    for (0..6) |which| {
        var bad = args;
        switch (which) {
            0 => bad.argc = 2,
            1 => bad.envc = 1,
            2 => bad.role = 3,
            3 => bad.strings[3] = '+',
            4 => bad.strings[6] = ' ',
            5 => bad.offsets[2] = 5,
            else => unreachable,
        }
        try std.testing.expect(!rescueTrArguments(&bad));
    }
}

test "immutable rescue set exact descriptor archive framing and closed vectors" {
    try std.testing.expectEqual(@as(usize, 31), rescue_set_invocations.len);
    const pin = "76a332c897aa098598a13b597680fcd9060ceb9458fa1a1856d76ce9de7c01a3";
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], pin);
    const payload = try parseRescueSetWithPin(&reference, pin);
    try std.testing.expectEqual(@as(u32, 8), payload.phase);
    try std.testing.expectEqual(@as(usize, 1), payload.pages());
    for (payload.members) |member| try std.testing.expectEqual(@as(usize, 0), member.length);
    for ([_]usize{ 0, 8, 39, 40, 1023 }) |at| {
        reference[at] ^= 1;
        try std.testing.expectError(error.InvalidPayload, parseRescueSetWithPin(&reference, pin));
        reference[at] ^= 1;
    }
    try std.testing.expectError(error.InvalidPayload, parseRescueSetWithPin(reference[0..1023], pin));
    var archive: [80]u8 = @splat(0);
    for (0..16) |i| {
        std.mem.writeInt(u32, archive[i * 5 ..][0..4], 1, .little);
        archive[i * 5 + 4] = @intCast(i);
    }
    const entries = try rescueSetArchiveWithPin(&archive, pin);
    for (entries, 0..) |entry, i| try std.testing.expect(entry.len == 1 and entry[0] == i);
    try std.testing.expectError(error.InvalidPayload, rescueSetArchiveWithPin(archive[0..75], "718e017ffb1d5a05bf093f8012ea4d8edf44c1f8010cd09125b438278d57458f"));
    var trailing: [81]u8 = undefined;
    @memcpy(trailing[0..80], &archive);
    trailing[80] = 'x';
    try std.testing.expectError(error.InvalidPayload, rescueSetArchiveWithPin(&trailing, "5365d0a678bbb66f639474d10928028ba020c95794577180d74886552f24030a"));
    std.mem.writeInt(u32, archive[0..4], 0, .little);
    try std.testing.expectError(error.InvalidPayload, rescueSetArchiveWithPin(&archive, "1ecc53f1cca79851b4bdff02b420f061eda19e9f5f0984c52159886a5cd6efad"));
    std.mem.writeInt(u32, archive[0..4], 1536 * 1024 + 1, .little);
    try std.testing.expectError(error.InvalidPayload, rescueSetArchiveWithPin(&archive, "fd0d53ab1146c270b4b3dc6d2c6cfbf61f5af8e0bc1bde3fe2928f20df3f2685"));
    for (rescue_set_invocations, 0..) |form, index| {
        var args = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
        args.argc = form.len;
        for (form, 0..) |word, at| {
            args.offsets[at] = @intCast(args.used);
            @memcpy(args.strings[args.used..][0..word.len], word);
            args.used += word.len + 1;
        }
        try std.testing.expectEqual(index, rescueSetCommand(&args).?);
        var bad = args;
        bad.envc = 1;
        try std.testing.expect(rescueSetCommand(&bad) == null);
        bad = args;
        bad.role = 3;
        try std.testing.expect(rescueSetCommand(&bad) == null);
        bad = args;
        bad.strings[0] = '/';
        try std.testing.expect(rescueSetCommand(&bad) == null);
        bad = args;
        bad.argc += 1;
        try std.testing.expect(rescueSetCommand(&bad) == null);
        bad = args;
        bad.strings[bad.used] = 'x';
        try std.testing.expect(rescueSetCommand(&bad) == null);
    }
}

test "rescue paths replace only five vectors and never select the older identity" {
    try std.testing.expectEqual(@as(usize, 31), rescue_paths_invocations.len);
    try std.testing.expect(!std.mem.eql(u8, rescue_paths_sha256, rescue_set_sha256));
    var paths: [1024]u8 = @splat(0);
    @memcpy(paths[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(paths[8..40], rescue_paths_sha256);
    const payload = try parseRescuePaths(&paths);
    try std.testing.expectEqual(@as(usize, 1), payload.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueSet(&paths));
    _ = try std.fmt.hexToBytes(paths[8..40], rescue_set_sha256);
    _ = try parseRescueSet(&paths);
    try std.testing.expectError(error.InvalidPayload, parseRescuePaths(&paths));
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var value = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            value.argc = form.len;
            for (form, 0..) |word, i| {
                value.offsets[i] = @intCast(value.used);
                @memcpy(value.strings[value.used..][0..word.len], word);
                value.used += word.len + 1;
            }
            return value;
        }
    };
    for (rescue_paths_invocations, 0..) |form, index| {
        const args = Pack.args(form);
        try std.testing.expectEqual(index, rescuePathsCommand(&args).?);
        const old = Pack.args(rescue_set_invocations[index]);
        const changed = index == 3 or index == 6 or index == 7 or index == 8 or index == 24;
        if (changed) {
            try std.testing.expect(rescueSetCommand(&args) == null);
            try std.testing.expect(rescuePathsCommand(&old) == null);
        } else try std.testing.expectEqual(index, rescueSetCommand(&args).?);
        try std.testing.expectEqual(index, rescueSetCommand(&old).?);
        var bad = args;
        bad.envc = 1;
        try std.testing.expect(rescuePathsCommand(&bad) == null);
        bad = args;
        bad.role = 3;
        try std.testing.expect(rescuePathsCommand(&bad) == null);
    }
    for ([_][]const []const u8{
        &.{ "cat", "/home/../active" },            &.{ "cat", "/home/active/" },
        &.{ "ls", "/home" },                       &.{ "cp", "/home/active", "/home/backup" },
        &.{ "mv", "/home/moved", "/home/active" }, &.{ "rm", "-f", "/home/moved" },
    }) |form| {
        const args = Pack.args(form);
        try std.testing.expect(rescuePathsCommand(&args) == null);
    }
}

test "rescue names enforce flat ASCII grammar arity distinctness and canonical fields" {
    try std.testing.expect(!std.mem.eql(u8, rescue_names_sha256, rescue_paths_sha256));
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_names_sha256);
    const payload = try parseRescueNames(&reference);
    try std.testing.expectEqual(@as(usize, 1), payload.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescuePaths(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueSet(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_paths_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueNames(&reference));
    var name: [23]u8 = @splat('a');
    @memcpy(name[0..6], "/home/");
    for (0..18) |length| try std.testing.expectEqual(length >= 1 and length <= 16, rescueNamesPath(name[0 .. 6 + length]));
    for (0..256) |value| {
        const char: u8 = @intCast(value);
        const alnum = char >= 'a' and char <= 'z' or char >= 'A' and char <= 'Z' or char >= '0' and char <= '9';
        name[6] = char;
        try std.testing.expectEqual(alnum or char == '_', rescueNamesPath(name[0..7]));
        name[6] = 'A';
        name[7] = char;
        try std.testing.expectEqual(alnum or char == '_' or char == '.' or char == '-', rescueNamesPath(name[0..8]));
    }
    for ([_][]const u8{ "/home/a..b", "/home/.a", "/home/-a", "/home/a/b", "/home//a", "/Home/a", "a", "/home/a/", "/home/a b" }) |path| try std.testing.expect(!rescueNamesPath(path));
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var value = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            value.argc = form.len;
            for (form, 0..) |word, i| {
                value.offsets[i] = @intCast(value.used);
                @memcpy(value.strings[value.used..][0..word.len], word);
                value.used += word.len + 1;
            }
            return value;
        }
    };
    for (rescue_paths_invocations, 0..) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueNamesCommand(&args).?);
    }
    for ([_][]const []const u8{ &.{ "cat", "/home/File_1" }, &.{ "ls", "/home/Z-9.file" }, &.{ "rm", "/home/tmp" }, &.{ "cp", "/home/input", "/home/output" }, &.{ "mv", "/home/a", "/home/b" } }, [_]usize{ 24, 6, 8, 3, 7 }) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueNamesCommand(&args).?);
        try std.testing.expect(rescuePathsCommand(&args) == null);
    }
    for ([_][]const []const u8{ &.{ "cp", "/home/a", "/home/a" }, &.{ "mv", "/home/a", "/home/a" }, &.{ "rm", "-f", "/home/a" }, &.{ "cat", "/missing" }, &.{ "cp", "/home/a", "/home/a..b" } }) |form| {
        const args = Pack.args(form);
        try std.testing.expect(rescueNamesCommand(&args) == null);
    }
    const args = Pack.args(&.{ "cp", "/home/a", "/home/b" });
    for (0..10) |which| {
        var bad = args;
        switch (which) {
            0 => bad.envc = 1,
            1 => bad.role = 3,
            2 => bad.argc = 2,
            3 => bad.offsets[0] = 1,
            4 => bad.offsets[1] = 0,
            5 => bad.offsets[2] = bad.offsets[1],
            6 => bad.offsets[10] = 1,
            7 => bad.used += 1,
            8 => bad.strings[bad.used] = 'x',
            9 => bad.used = 1025,
            else => unreachable,
        }
        try std.testing.expect(rescueNamesCommand(&bad) == null);
    }
}

test "rescue inspect extends names with five exact read-only file forms" {
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var value = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            value.argc = form.len;
            for (form, 0..) |word, i| {
                value.offsets[i] = @intCast(value.used);
                @memcpy(value.strings[value.used..][0..word.len], word);
                value.used += word.len + 1;
            }
            return value;
        }
    };
    const forms = [_][]const []const u8{
        &.{ "grep", "-F", "Aether", "/home/input_1" },
        &.{ "sed", "s/old/new/g", "/home/Output-2" },
        &.{ "tail", "-n", "2", "/home/final.v1" },
        &.{ "sha256sum", "/home/_" },
        &.{ "cmp", "/home/abcdefghijklmnop", "/home/Z" },
    };
    for (forms, [_]usize{ 5, 9, 13, 10, 2 }) |form, expected| {
        const args = Pack.args(form);
        try std.testing.expectEqual(expected, rescueInspectCommand(&args).?);
        try std.testing.expect(rescueNamesCommand(&args) == null);
        for (0..args.argc) |i| {
            var bad = args;
            bad.offsets[i] += 1;
            try std.testing.expect(rescueInspectCommand(&bad) == null);
        }
        for (0..8) |which| {
            var bad = args;
            switch (which) {
                0 => bad.envc = 1,
                1 => bad.role = 1,
                2 => bad.argc += 1,
                3 => bad.argc = 65,
                4 => bad.offsets[15] = 1,
                5 => bad.used += 1,
                6 => bad.strings[bad.used] = 'x',
                7 => bad.used = 1025,
                else => unreachable,
            }
            try std.testing.expect(rescueInspectCommand(&bad) == null);
        }
    }
    for (rescue_paths_invocations, 0..) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueInspectCommand(&args).?);
    }
    for ([_][]const []const u8{ &.{ "cat", "/home/File_1" }, &.{ "ls", "/home/Z-9.file" }, &.{ "rm", "/home/tmp" }, &.{ "cp", "/home/input", "/home/output" }, &.{ "mv", "/home/a", "/home/b" } }, [_]usize{ 24, 6, 8, 3, 7 }) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueInspectCommand(&args).?);
    }
    for ([_][]const []const u8{
        &.{ "grep", "-E", "Aether", "/home/a" },
        &.{ "grep", "-F", "Other", "/home/a" },
        &.{ "grep", "-F", "Aether", "/missing" },
        &.{ "sed", "-i", "s/old/new/g", "/home/a" },
        &.{ "sed", "s/old/new/", "/home/a" },
        &.{ "tail", "-n", "3", "/home/a" },
        &.{ "tail", "-c", "2", "/home/a" },
        &.{ "sha256sum", "-b", "/home/a" },
        &.{ "cmp", "/home/a", "/home/a" },
        &.{ "cmp", "/home/a", "/missing" },
        &.{ "cmp", "-s", "/home/a", "/home/b" },
    }) |form| {
        const args = Pack.args(form);
        try std.testing.expect(rescueInspectCommand(&args) == null);
    }
    for ([_][]const u8{ "/home/", "/home/.a", "/home/-a", "/home/a..b", "/home/a/b", "/home/abcdefghijklmnopq", "/home/a b", "/home/\xff", "/home/a\xff" }) |path| {
        for ([_][]const []const u8{ &.{ "grep", "-F", "Aether", path }, &.{ "sed", "s/old/new/g", path }, &.{ "tail", "-n", "2", path }, &.{ "sha256sum", path }, &.{ "cmp", path, "/home/z" }, &.{ "cmp", "/home/z", path } }) |form| {
            const args = Pack.args(form);
            try std.testing.expect(rescueInspectCommand(&args) == null);
        }
    }
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_inspect_sha256);
    const payload = try parseRescueInspect(&reference);
    try std.testing.expectEqual(@as(usize, 1), payload.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueNames(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescuePaths(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueSet(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_names_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueInspect(&reference));
}

test "rescue transform adds four exact file forms and keeps tr on stdin" {
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var value = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            value.argc = form.len;
            for (form, 0..) |word, i| {
                value.offsets[i] = @intCast(value.used);
                @memcpy(value.strings[value.used..][0..word.len], word);
                value.used += word.len + 1;
            }
            return value;
        }
    };
    const forms = [_][]const []const u8{
        &.{ "head", "-n", "2", "/home/input_1" },
        &.{ "wc", "-l", "/home/Output-2" },
        &.{ "sort", "--parallel=1", "-S", "64K", "/home/abcdefghijklmnop" },
        &.{ "awk", "{print $1}", "/home/_" },
    };
    for (forms, [_]usize{ 25, 26, 11, 0 }) |form, expected| {
        const args = Pack.args(form);
        try std.testing.expectEqual(expected, rescueTransformCommand(&args).?);
        try std.testing.expect(rescueInspectCommand(&args) == null);
        for (0..args.argc) |i| {
            var bad = args;
            bad.offsets[i] += 1;
            try std.testing.expect(rescueTransformCommand(&bad) == null);
        }
        for (0..8) |which| {
            var bad = args;
            switch (which) {
                0 => bad.envc = 1,
                1 => bad.role = 1,
                2 => bad.argc += 1,
                3 => bad.argc = 65,
                4 => bad.offsets[15] = 1,
                5 => bad.used += 1,
                6 => bad.strings[bad.used] = 'x',
                7 => bad.used = 1025,
                else => unreachable,
            }
            try std.testing.expect(rescueTransformCommand(&bad) == null);
        }
    }
    for (rescue_paths_invocations, 0..) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueTransformCommand(&args).?);
    }
    for ([_][]const []const u8{ &.{ "grep", "-F", "Aether", "/home/a" }, &.{ "sed", "s/old/new/g", "/home/a" }, &.{ "tail", "-n", "2", "/home/a" }, &.{ "sha256sum", "/home/a" }, &.{ "cmp", "/home/a", "/home/b" }, &.{ "cat", "/home/input_1" } }, [_]usize{ 5, 9, 13, 10, 2, 24 }) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueTransformCommand(&args).?);
    }
    for ([_][]const []const u8{
        &.{ "head", "-n", "3", "/home/a" },                   &.{ "head", "-2", "/home/a" },
        &.{ "wc", "-c", "/home/a" },                          &.{ "wc", "-l", "/home/a", "/home/b" },
        &.{ "sort", "--parallel=2", "-S", "64K", "/home/a" }, &.{ "sort", "--parallel=1", "-S", "65K", "/home/a" },
        &.{ "sort", "-o", "/home/a" },                        &.{ "awk", "{print $2}", "/home/a" },
        &.{ "awk", "{ print $1 }", "/home/a" },               &.{ "tr", "-d", "[:space:]", "/home/a" },
        &.{ "tr", "-d", "[:space:]", "/missing" },
    }) |form| {
        const args = Pack.args(form);
        try std.testing.expect(rescueTransformCommand(&args) == null);
    }
    for ([_][]const u8{ "/home/", "/home/.a", "/home/-a", "/home/a..b", "/home/a/b", "/home/abcdefghijklmnopq", "/home/a b", "/home/\xff", "/missing" }) |path| {
        for ([_][]const []const u8{ &.{ "head", "-n", "2", path }, &.{ "wc", "-l", path }, &.{ "sort", "--parallel=1", "-S", "64K", path }, &.{ "awk", "{print $1}", path } }) |form| {
            const args = Pack.args(form);
            try std.testing.expect(rescueTransformCommand(&args) == null);
        }
    }
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_transform_sha256);
    const payload = try parseRescueTransform(&reference);
    try std.testing.expectEqual(@as(usize, 1), payload.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueInspect(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueNames(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueSet(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_inspect_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueTransform(&reference));
}

test "rescue dirs admit only seven exact directory vectors and preserve transform" {
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var value = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            value.argc = form.len;
            for (form, 0..) |word, i| {
                value.offsets[i] = @intCast(value.used);
                @memcpy(value.strings[value.used..][0..word.len], word);
                value.used += word.len + 1;
            }
            return value;
        }
    };
    const forms = [_][]const []const u8{
        &.{ "mkdir", "/home/Dir_1" },                                                            &.{ "rmdir", "/home/D-2" },                                               &.{ "ls", "-d", "/home/a.v1" },
        &.{ "find", "/home/abcdefghijklmnop", "-maxdepth", "0", "-type", "d", "-perm", "0700" }, &.{ "find", "/home/_", "-maxdepth", "0", "-type", "d", "-perm", "0755" }, &.{ "chmod", "700", "/home/a" },
        &.{ "chmod", "755", "/home/b" },
    };
    for (forms, [_]usize{ 27, 28, 6, 4, 4, 1, 1 }) |form, expected| {
        const args = Pack.args(form);
        try std.testing.expectEqual(expected, rescueDirsCommand(&args).?);
        try std.testing.expect(rescueTransformCommand(&args) == null);
        for (0..args.argc) |i| {
            var bad = args;
            bad.offsets[i] += 1;
            try std.testing.expect(rescueDirsCommand(&bad) == null);
        }
        for (0..8) |which| {
            var bad = args;
            switch (which) {
                0 => bad.envc = 1,
                1 => bad.role = 1,
                2 => bad.argc += 1,
                3 => bad.argc = 65,
                4 => bad.offsets[15] = 1,
                5 => bad.used += 1,
                6 => bad.strings[bad.used] = 'x',
                7 => bad.used = 1025,
                else => unreachable,
            }
            try std.testing.expect(rescueDirsCommand(&bad) == null);
        }
    }
    for (rescue_paths_invocations, 0..) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueDirsCommand(&args).?);
    }
    for ([_][]const []const u8{
        &.{ "grep", "-F", "Aether", "/home/a" }, &.{ "sed", "s/old/new/g", "/home/a" }, &.{ "tail", "-n", "2", "/home/a" },                   &.{ "sha256sum", "/home/a" },         &.{ "cmp", "/home/a", "/home/b" },
        &.{ "head", "-n", "2", "/home/a" },      &.{ "wc", "-l", "/home/a" },           &.{ "sort", "--parallel=1", "-S", "64K", "/home/a" }, &.{ "awk", "{print $1}", "/home/a" }, &.{ "cat", "/home/a" },
    }, [_]usize{ 5, 9, 13, 10, 2, 25, 26, 11, 0, 24 }) |form, i| {
        const args = Pack.args(form);
        try std.testing.expectEqual(i, rescueDirsCommand(&args).?);
    }
    for ([_][]const []const u8{
        &.{ "mkdir", "-p", "/home/a" },                                                     &.{ "rmdir", "--ignore-fail-on-non-empty", "/home/a" },                   &.{ "ls", "-la", "/home/a" },
        &.{ "find", "/home/a", "-maxdepth", "0", "-type", "d", "-perm", "0700", "-print" }, &.{ "find", "/home/a", "-maxdepth", "1", "-type", "d", "-perm", "0700" }, &.{ "find", "/home/a", "-maxdepth", "0", "-type", "f", "-perm", "0700" },
        &.{ "find", "/home/a", "-maxdepth", "0", "-type", "d", "-perm", "700" },            &.{ "find", "/home/a", "-maxdepth", "0", "-type", "d", "-perm", "0777" }, &.{ "find", "/home/a", "-delete" },
        &.{ "chmod", "600", "/home/a" },                                                    &.{ "chmod", "0700", "/home/a" },                                         &.{ "chmod", "777", "/home/a" },
        &.{ "tr", "-d", "[:space:]", "/home/a" },
    }) |form| {
        const args = Pack.args(form);
        try std.testing.expect(rescueDirsCommand(&args) == null);
    }
    for ([_][]const u8{ "/home/", "/home/.a", "/home/-a", "/home/a..b", "/home/a/b", "/home/abcdefghijklmnopq", "/home/a b", "/home/\xff", "/tmp/a" }) |path| {
        for ([_][]const []const u8{
            &.{ "mkdir", path }, &.{ "rmdir", path }, &.{ "ls", "-d", path }, &.{ "find", path, "-maxdepth", "0", "-type", "d", "-perm", "0700" }, &.{ "find", path, "-maxdepth", "0", "-type", "d", "-perm", "0755" }, &.{ "chmod", "700", path }, &.{ "chmod", "755", path },
        }) |form| {
            const args = Pack.args(form);
            try std.testing.expect(rescueDirsCommand(&args) == null);
        }
    }
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_dirs_sha256);
    const payload = try parseRescueDirs(&reference);
    try std.testing.expectEqual(@as(usize, 1), payload.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueTransform(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueInspect(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueNames(&reference));
    try std.testing.expectError(error.InvalidPayload, parseRescueSet(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_transform_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueDirs(&reference));
}

test "rescue backup bounds one nested child and forbids nested pairs" {
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var a = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            a.argc = form.len;
            for (form, 0..) |v, i| {
                a.offsets[i] = @intCast(a.used);
                @memcpy(a.strings[a.used..][0..v.len], v);
                a.used += v.len + 1;
            }
            return a;
        }
    };
    const forms = [_][]const []const u8{ &.{ "cp", "/home/a", "/home/dir/b" }, &.{ "cp", "/home/dir/b", "/home/a" }, &.{ "cmp", "/home/a", "/home/dir/b" }, &.{ "cmp", "/home/dir/b", "/home/a" }, &.{ "cat", "/home/dir/b" }, &.{ "rm", "/home/dir/b" }, &.{ "sha256sum", "/home/dir/b" } };
    for (forms, [_]usize{ 3, 3, 2, 2, 24, 8, 10 }) |form, i| {
        const a = Pack.args(form);
        try std.testing.expectEqual(i, rescueBackupCommand(&a).?);
        try std.testing.expect(rescueDirsCommand(&a) == null);
        for (0..a.argc) |j| {
            var bad = a;
            bad.offsets[j] += 1;
            try std.testing.expect(rescueBackupCommand(&bad) == null);
        }
        for (0..8) |j| {
            var bad = a;
            switch (j) {
                0 => bad.envc = 1,
                1 => bad.role = 3,
                2 => bad.argc += 1,
                3 => bad.argc = 65,
                4 => bad.offsets[15] = 1,
                5 => bad.used += 1,
                6 => bad.strings[bad.used] = 'x',
                7 => bad.used = 1025,
                else => unreachable,
            }
            try std.testing.expect(rescueBackupCommand(&bad) == null);
        }
    }
    for (rescue_paths_invocations, 0..) |form, i| {
        const a = Pack.args(form);
        try std.testing.expectEqual(i, rescueBackupCommand(&a).?);
    }
    for ([_][]const u8{ "/home/a/b", "/home/abcdefghijklm_/Z", "/home/_/File-9.v1" }) |p| try std.testing.expect(rescueBackupPath(p));
    for ([_][]const u8{ "/home/a", "/home/a/", "/home//b", "/home/a/b/c", "/home/a//b", "/home/.a/b", "/home/a/.b", "/home/-a/b", "/home/a/-b", "/home/a../b", "/home/a/b..c", "/home/abcdefghijklmno/b", "/home/a/b c", "/home/a/\xff", "/tmp/a/b" }) |p| {
        try std.testing.expect(!rescueBackupPath(p));
        for ([_][]const []const u8{ &.{ "cp", "/home/x", p }, &.{ "cmp", p, "/home/x" } }) |form| {
            if (rescueNamesPath(p)) continue;
            const a = Pack.args(form);
            try std.testing.expect(rescueBackupCommand(&a) == null);
        }
    }
    for ([_][]const []const u8{ &.{ "cp", "/home/a/b", "/home/c/d" }, &.{ "cmp", "/home/a/b", "/home/a/b" }, &.{ "cp", "-f", "/home/a", "/home/b/c" }, &.{ "rm", "-r", "/home/a/b" }, &.{ "sha256sum", "-b", "/home/a/b" }, &.{ "mv", "/home/a", "/home/b/c" }, &.{ "ls", "/home/a/b" }, &.{ "head", "-n", "2", "/home/a/b" } }) |form| {
        const a = Pack.args(form);
        try std.testing.expect(rescueBackupCommand(&a) == null);
    }
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_backup_sha256);
    const p = try parseRescueBackup(&reference);
    try std.testing.expectEqual(@as(usize, 1), p.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueDirs(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_dirs_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueBackup(&reference));
}

test "rescue select adds only canonical flat ls one-per-line" {
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var a = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            a.argc = form.len;
            for (form, 0..) |v, i| {
                a.offsets[i] = @intCast(a.used);
                @memcpy(a.strings[a.used..][0..v.len], v);
                a.used += v.len + 1;
            }
            return a;
        }
    };
    for ([_][]const u8{ "/home/a", "/home/abcdefghijklmnop", "/home/_", "/home/Z-9.v1" }) |p| {
        const a = Pack.args(&.{ "ls", "-1", p });
        try std.testing.expectEqual(@as(usize, 6), rescueSelectCommand(&a).?);
        try std.testing.expect(rescueBackupCommand(&a) == null);
        for (0..12) |i| {
            var bad = a;
            switch (i) {
                0 => bad.argc = 2,
                1 => bad.argc = 65,
                2 => bad.envc = 1,
                3 => bad.role = 3,
                4 => bad.offsets[0] = 1,
                5 => bad.offsets[1] = 0,
                6 => bad.offsets[2] = 0,
                7 => bad.offsets[15] = 1,
                8 => bad.used += 1,
                9 => bad.used = 1025,
                10 => bad.strings[bad.used] = 'x',
                11 => bad.strings[bad.used - 1] = 'x',
                else => unreachable,
            }
            try std.testing.expect(rescueSelectCommand(&bad) == null);
        }
    }
    for ([_][]const u8{ "/home/", "/home/.a", "/home/-a", "/home/a..b", "/home/a/b", "/home/abcdefghijklmnopq", "/home/a b", "/home/\xff", "/tmp/a" }) |p| {
        const a = Pack.args(&.{ "ls", "-1", p });
        try std.testing.expect(rescueSelectCommand(&a) == null);
    }
    for ([_][]const []const u8{ &.{ "ls", "-la", "/home/a" }, &.{ "ls", "-1", "/home/a", "/home/b" }, &.{ "/bin/ls", "-1", "/home/a" }, &.{ "ls", "--format=single-column", "/home/a" } }) |form| {
        const a = Pack.args(form);
        try std.testing.expect(rescueSelectCommand(&a) == null);
    }
    for (rescue_paths_invocations, 0..) |form, i| {
        const a = Pack.args(form);
        try std.testing.expectEqual(i, rescueSelectCommand(&a).?);
    }
    for ([_][]const []const u8{ &.{ "cp", "/home/a", "/home/b/c" }, &.{ "cmp", "/home/b/c", "/home/a" }, &.{ "cat", "/home/b/c" }, &.{ "rm", "/home/b/c" }, &.{ "sha256sum", "/home/b/c" }, &.{ "mkdir", "/home/a" }, &.{ "ls", "-d", "/home/a" } }, [_]usize{ 3, 2, 24, 8, 10, 27, 6 }) |form, i| {
        const a = Pack.args(form);
        try std.testing.expectEqual(i, rescueSelectCommand(&a).?);
    }
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_select_sha256);
    const p = try parseRescueSelect(&reference);
    try std.testing.expectEqual(@as(usize, 1), p.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueBackup(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_backup_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueSelect(&reference));
}

test "rescue move admits canonical distinct nested pairs without flags" {
    const Pack = struct {
        fn args(form: []const []const u8) @import("native_launch.zig").ImportArguments {
            var a = std.mem.zeroes(@import("native_launch.zig").ImportArguments);
            a.argc = form.len;
            for (form, 0..) |v, i| {
                a.offsets[i] = @intCast(a.used);
                @memcpy(a.strings[a.used..][0..v.len], v);
                a.used += v.len + 1;
            }
            return a;
        }
    };
    for ([_][]const []const u8{ &.{ "mv", "/home/a/file", "/home/b/file" }, &.{ "mv", "/home/a/one", "/home/a/two" }, &.{ "mv", "/home/abcdefghijklm_/Z", "/home/_/File-9.v1" } }) |form| {
        const a = Pack.args(form);
        try std.testing.expectEqual(@as(usize, 7), rescueMoveCommand(&a).?);
        try std.testing.expect(rescueSelectCommand(&a) == null);
        for (0..12) |i| {
            var bad = a;
            switch (i) {
                0 => bad.argc = 2,
                1 => bad.argc = 65,
                2 => bad.envc = 1,
                3 => bad.role = 3,
                4 => bad.offsets[0] = 1,
                5 => bad.offsets[1] = 0,
                6 => bad.offsets[2] = bad.offsets[1],
                7 => bad.offsets[15] = 1,
                8 => bad.used += 1,
                9 => bad.used = 1025,
                10 => bad.strings[bad.used] = 'x',
                11 => bad.strings[bad.used - 1] = 'x',
                else => unreachable,
            }
            try std.testing.expect(rescueMoveCommand(&bad) == null);
        }
    }
    for ([_][]const u8{ "/home/", "/home/a/", "/home//b", "/home/a/b/c", "/home/.a/b", "/home/a/.b", "/home/-a/b", "/home/a/-b", "/home/a../b", "/home/a/b..c", "/home/abcdefghijklmno/b", "/home/a/b c", "/home/a/\xff", "/tmp/a/b", "/home/flat" }) |p| {
        for ([_][]const []const u8{ &.{ "mv", p, "/home/a/b" }, &.{ "mv", "/home/a/b", p } }) |form| {
            const a = Pack.args(form);
            try std.testing.expect(rescueMoveCommand(&a) == null);
        }
    }
    for ([_][]const []const u8{ &.{ "mv", "/home/a/b", "/home/a/b" }, &.{ "mv", "-f", "/home/a/b", "/home/c/d" }, &.{ "mv", "-n", "/home/a/b", "/home/c/d" }, &.{ "/bin/mv", "/home/a/b", "/home/c/d" }, &.{ "mv", "/home/a/b", "/home/c/d", "/home/e/f" } }) |form| {
        const a = Pack.args(form);
        try std.testing.expect(rescueMoveCommand(&a) == null);
    }
    for (rescue_paths_invocations, 0..) |form, i| {
        const a = Pack.args(form);
        try std.testing.expectEqual(i, rescueMoveCommand(&a).?);
    }
    for ([_][]const []const u8{ &.{ "ls", "-1", "/home/a" }, &.{ "cp", "/home/a", "/home/b/c" }, &.{ "cmp", "/home/b/c", "/home/a" }, &.{ "cat", "/home/b/c" } }, [_]usize{ 6, 3, 2, 24 }) |form, i| {
        const a = Pack.args(form);
        try std.testing.expectEqual(i, rescueMoveCommand(&a).?);
    }
    var reference: [1024]u8 = @splat(0);
    @memcpy(reference[0..8], "AERSET01");
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_move_sha256);
    const p = try parseRescueMove(&reference);
    try std.testing.expectEqual(@as(usize, 1), p.pages());
    try std.testing.expectError(error.InvalidPayload, parseRescueSelect(&reference));
    _ = try std.fmt.hexToBytes(reference[8..40], rescue_select_sha256);
    try std.testing.expectError(error.InvalidPayload, parseRescueMove(&reference));
}
