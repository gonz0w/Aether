// SPDX-License-Identifier: BSD-2-Clause
// Desktop bootstrap owns these scatter frames exclusively. Construction uses
// Limine's HHDM only. The returned virtual storage is valid after native CR3.
const std = @import("std");
const boot = @import("../../boot_backing.zig");
const roles = @import("desktop_roles.zig");
const geometry = @import("backing_geometry.zig");
const Table = [512]u64;
const page = 4096;
const gib = 1024 * 1024 * 1024;
const nx = @as(u64, 1) << 63;
pub const engine_pages = 8192;
pub const metadata_base: usize = geometry.base + gib;

pub const Layout = struct {
    scatter: boot.Scatter,
    total: usize,
    processes: usize,
    payload_pages: usize,
    leaf_tables: usize,
    metadata_pages: usize,
    metadata_tables: usize,
    metadata_dirs: usize,
    alias_dirs: usize,
    storage_pages: usize,
    alias_start: usize,

    pub fn engineFrame(self: *const Layout, ordinal: usize) u64 {
        std.debug.assert(ordinal < engine_pages);
        return self.scatter.frame(ordinal) catch unreachable;
    }
    pub fn frame(self: *const Layout, ordinal: usize) u64 {
        std.debug.assert(ordinal < self.total);
        return self.scatter.frame(engine_pages + self.storage_pages + ordinal) catch unreachable;
    }
    pub fn index(self: *const Layout, physical: u64) boot.Error!usize {
        const ordinal = try self.scatter.index(physical);
        const first = engine_pages + self.storage_pages;
        if (ordinal < first or ordinal - first >= self.total) return error.Exhausted;
        return ordinal - first;
    }
    pub fn metadataFrame(self: *const Layout, address: usize) u64 {
        std.debug.assert(address >= metadata_base and address - metadata_base < self.metadata_pages * page);
        return (self.scatter.frame(engine_pages + (address - metadata_base) / page) catch unreachable) + (address - metadata_base) % page;
    }
    pub fn alias(self: *const Layout, owner: usize) usize {
        std.debug.assert(roles.process(owner) and roles.ordinal(owner) <= self.processes);
        return geometry.base + self.alias_start * gib + (roles.ordinal(owner) - 1) * self.leaf_tables * 512 * page;
    }
    pub fn leavesBase(self: *const Layout) usize {
        return metadata_base + self.payload_pages * page;
    }
    pub fn supervisorFrame(self: *const Layout, ordinal: usize) u64 {
        std.debug.assert(ordinal < 128);
        return self.scatter.supervisor.physical + ordinal * page;
    }
};

fn ceil(value: usize, unit: usize) usize {
    return value / unit + @intFromBool(value % unit != 0);
}
fn layoutFor(scatter: boot.Scatter, processes: usize, total: usize, payload_bytes: usize) boot.Error!Layout {
    if (processes == 0 or total == 0) return error.Exhausted;
    const payload = ceil(payload_bytes, page);
    const leaves = ceil(total, 512);
    const all_leaves = std.math.mul(usize, processes, leaves) catch return error.Exhausted;
    const mapped = std.math.add(usize, payload, all_leaves) catch return error.Exhausted;
    const tables = ceil(mapped, 512);
    const dirs = ceil(tables, 512);
    const alias_dirs = ceil(all_leaves, 512);
    if (dirs >= 511 or alias_dirs > 511 - dirs) return error.Exhausted;
    const storage = std.math.add(usize, mapped, tables + dirs + alias_dirs) catch return error.Exhausted;
    return .{
        .scatter = scatter,
        .total = total,
        .processes = processes,
        .payload_pages = payload,
        .leaf_tables = leaves,
        .metadata_pages = mapped,
        .metadata_tables = tables,
        .metadata_dirs = dirs,
        .alias_dirs = alias_dirs,
        .storage_pages = storage,
        .alias_start = 1 + dirs,
    };
}

// Half the pages remaining after engine and supervisor reservation are left
// outside this pool. Metadata and paging structures are charged to its half.
// bytesFor is an internal monotonic, overflow-checked layout calculation.
pub fn plan(entries: []const boot.Entry, processes: usize, comptime bytesFor: anytype) boot.Error!Layout {
    const ranges = try boot.scatter(entries);
    if (ranges.total <= engine_pages) return error.Exhausted;
    const budget = (ranges.total - engine_pages) / 2;
    var low: usize = 1;
    var high = budget;
    var best: ?Layout = null;
    while (low <= high) {
        const mid = low + (high - low) / 2;
        const bytes = if (@typeInfo(@TypeOf(bytesFor)).@"fn".params.len == 1) bytesFor(mid) else bytesFor(mid, processes);
        const candidate = layoutFor(ranges, processes, mid, bytes) catch {
            high = mid - 1;
            continue;
        };
        if (candidate.storage_pages <= budget - mid) {
            best = candidate;
            low = mid + 1;
        } else high = mid - 1;
    }
    return best orelse error.Exhausted;
}

pub fn planDesktop(entries: []const boot.Entry) boot.Error!Layout {
    return plan(entries, try roles.capacity(entries), @import("desktop_metadata.zig").bytesFor);
}

pub const Storage = struct {
    layout: Layout,
    supervisor_boot: usize,

    pub fn frame(self: *const Storage, ordinal: usize) u64 {
        return self.layout.frame(ordinal);
    }
    pub fn index(self: *const Storage, physical: u64) boot.Error!usize {
        return self.layout.index(physical);
    }
    pub fn metadataFrame(self: *const Storage, address: usize) u64 {
        return self.layout.metadataFrame(address);
    }
    pub fn alias(self: *const Storage, owner: usize) usize {
        return self.layout.alias(owner);
    }
    pub fn leaves(self: *const Storage) []u64 {
        const pointer: [*]u64 = @ptrFromInt(self.layout.leavesBase());
        return pointer[0 .. self.layout.processes * self.layout.leaf_tables * 512];
    }
};

const Hhdm = struct {
    offset: usize,
    fn table(self: Hhdm, physical: u64) *align(page) Table {
        return @ptrFromInt(self.offset + physical);
    }
};

// Every table frame is already counted by plan. No native virtual pointer is
// dereferenced during bootstrap, including the leaf tables mapped as metadata.
fn construct(layout: *const Layout, pdpt: *Table, memory: anytype) void {
    const first = engine_pages;
    for (0..layout.storage_pages) |i| {
        @memset(memory.table(layout.scatter.frame(first + i) catch unreachable), 0);
    }
    const tables_first = first + layout.metadata_pages;
    const dirs_first = tables_first + layout.metadata_tables;
    const alias_first = dirs_first + layout.metadata_dirs;
    for (0..layout.metadata_dirs) |i| {
        pdpt[1 + i] = (layout.scatter.frame(dirs_first + i) catch unreachable) | 3;
    }
    for (0..layout.metadata_tables) |i| {
        const directory = memory.table(layout.scatter.frame(dirs_first + i / 512) catch unreachable);
        directory[i % 512] = (layout.scatter.frame(tables_first + i) catch unreachable) | 3;
    }
    for (0..layout.metadata_pages) |i| {
        const table = memory.table(layout.scatter.frame(tables_first + i / 512) catch unreachable);
        table[i % 512] = (layout.scatter.frame(first + i) catch unreachable) | 3 | nx;
    }
    for (0..layout.alias_dirs) |i| {
        pdpt[layout.alias_start + i] = (layout.scatter.frame(alias_first + i) catch unreachable) | 3;
    }
    for (0..layout.processes * layout.leaf_tables) |i| {
        const directory = memory.table(layout.scatter.frame(alias_first + i / 512) catch unreachable);
        directory[i % 512] = (layout.scatter.frame(first + layout.payload_pages + i) catch unreachable) | 3;
    }
}

pub fn build(layout: Layout, hhdm: usize, pdpt: *Table) boot.Error!Storage {
    if (hhdm < 0xffff800000000000 or hhdm % page != 0) return error.Malformed;
    for (layout.scatter.extents[0..layout.scatter.count]) |range| {
        const end = std.math.add(u64, range.physical, range.bytes) catch return error.Malformed;
        const alias_end = std.math.add(u64, hhdm, end) catch return error.Malformed;
        if (alias_end > 0xffffffff80000000) return error.Malformed;
    }
    const supervisor_boot = std.math.add(usize, hhdm, layout.scatter.supervisor.physical) catch return error.Malformed;
    if (supervisor_boot > 0xffffffff80000000 - 128 * page) return error.Malformed;
    for (pdpt[1..]) |entry| if (entry != 0) return error.Malformed;
    construct(&layout, pdpt, Hhdm{ .offset = hhdm });
    return .{ .layout = layout, .supervisor_boot = supervisor_boot };
}

fn testBytes(total: usize) usize {
    return total * 64;
}
test "scatter storage scales past 160 MiB without a contiguous pool" {
    var entries: [18]boot.Entry = undefined;
    entries[0] = .{ .base = 1 << 20, .length = 24 << 20, .kind = 0 };
    entries[1] = .{ .base = 64 << 20, .length = 24 << 20, .kind = 0 };
    for (entries[2..], 0..) |*entry, i|
        entry.* = .{ .base = (@as(u64, 1) << 32) + i * (64 << 20), .length = 48 << 20, .kind = 0 };
    const layout = try plan(&entries, 5, testBytes);
    try std.testing.expect(layout.total > 40960);
    try std.testing.expect(layout.total + layout.storage_pages <= (layout.scatter.total - engine_pages) / 2);
    try std.testing.expect(layout.frame(layout.total - 1) > 1 << 32);
    for (0..layout.total) |i| {
        try std.testing.expectEqual(i, try layout.index(layout.frame(i)));
    }
    try std.testing.expectError(error.Exhausted, layout.index(layout.engineFrame(0)));
    try std.testing.expectError(error.Exhausted, layout.index(layout.supervisorFrame(0)));
    try std.testing.expect(layout.metadataFrame(metadata_base) != layout.frame(0));
    try std.testing.expect(layout.alias(1) >= metadata_base + layout.metadata_pages * page);
    try std.testing.expect(layout.alias(5) + layout.total * page <= geometry.base + 512 * gib);
    try std.testing.expectError(error.Exhausted, plan(&entries, std.math.maxInt(usize), testBytes));
    try std.testing.expectError(error.Exhausted, plan(&entries, 0, testBytes));
    try std.testing.expectError(error.Malformed, plan(&.{ entries[0], entries[0] }, 5, testBytes));
}

test "bootstrap metadata and sparse leaf tables use disjoint scattered frames" {
    const entries = [_]boot.Entry{.{ .base = 1 << 20, .length = 40 << 20, .kind = 0 }};
    const layout = try plan(&entries, 2, testBytes);
    const Fake = struct {
        layout: *const Layout,
        pages: []Table,
        fn table(self: @This(), physical: u64) *align(page) Table {
            const ordinal = self.layout.scatter.index(physical) catch unreachable;
            std.debug.assert(ordinal >= engine_pages and ordinal - engine_pages < self.pages.len);
            return @alignCast(&self.pages[ordinal - engine_pages]);
        }
    };
    const allocated = try std.testing.allocator.alignedAlloc(Table, .fromByteUnits(page), layout.storage_pages);
    defer std.testing.allocator.free(allocated);
    @memset(std.mem.sliceAsBytes(allocated), 0xa5);
    const fake = Fake{ .layout = &layout, .pages = allocated };
    var pdpt: Table = @splat(0);
    pdpt[0] = 0x123003;
    construct(&layout, &pdpt, fake);
    try std.testing.expectEqual(0x123003, pdpt[0]);
    for (0..layout.metadata_pages) |i| {
        const pd = fake.table(pdpt[1 + i / (512 * 512)] & 0x000f_ffff_ffff_f000);
        const pt = fake.table(pd[i / 512 % 512] & 0x000f_ffff_ffff_f000);
        try std.testing.expectEqual(layout.metadataFrame(metadata_base + i * page) | 3 | nx, pt[i % 512]);
    }
    for (0..layout.processes * layout.leaf_tables) |i| {
        const pd = fake.table(pdpt[layout.alias_start + i / 512] & 0x000f_ffff_ffff_f000);
        const leaf = fake.table(pd[i % 512] & 0x000f_ffff_ffff_f000);
        for (leaf) |entry| try std.testing.expectEqual(0, entry);
    }
    for (allocated[0..layout.payload_pages]) |payload|
        for (payload) |value| try std.testing.expectEqual(0, value);
    try std.testing.expectError(error.Malformed, build(layout, 0, &pdpt));
    // Preflight refuses existing mappings or a non-canonical HHDM before writes.
    const before = pdpt;
    try std.testing.expectError(error.Malformed, build(layout, 0xffff800000000000, &pdpt));
    try std.testing.expectEqualDeep(before, pdpt);
    var empty: Table = @splat(0);
    try std.testing.expectError(error.Malformed, build(layout, 0xfffffffffffff000, &empty));
    for (empty) |entry| try std.testing.expectEqual(0, entry);
    try std.testing.expectEqual(layout.metadataFrame(metadata_base) + 37, layout.metadataFrame(metadata_base + 37));
}

test "desktop planning scales application capacity and retains the large mapping" {
    const small = [_]boot.Entry{.{ .base = 1 << 20, .length = 200 << 20, .kind = 0 }};
    const large = [_]boot.Entry{.{ .base = 1 << 20, .length = 456 << 20, .kind = 0 }};
    const a = try planDesktop(&small);
    const b = try planDesktop(&large);
    try std.testing.expectEqual(7, a.processes);
    try std.testing.expect(b.processes > a.processes);
    try std.testing.expect(b.total > 43520);
    try std.testing.expectEqual(b.alias(5) + b.leaf_tables * 512 * page, b.alias(7));
    try std.testing.expectEqual(b.alias(7) + b.leaf_tables * 512 * page, b.alias(8));
    const max = try plan(&large, roles.max_processes, @import("desktop_metadata.zig").bytesFor);
    try std.testing.expect(max.alias(127) + max.total * page <= geometry.base + 512 * gib);
}
