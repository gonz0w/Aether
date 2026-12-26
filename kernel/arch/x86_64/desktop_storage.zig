// SPDX-License-Identifier: BSD-2-Clause
// Desktop bootstrap owns these scatter frames exclusively. Construction uses
// Limine's HHDM only. The returned virtual storage is valid after native CR3.
const std = @import("std");
const boot = @import("../../boot_backing.zig");
const roles = @import("desktop_roles.zig");
const geometry = @import("backing_geometry.zig");
const Table = [512]u64;
const vm = @import("../../native_memory.zig");
const page = 4096;
const gib = 1024 * 1024 * 1024;
const nx = @as(u64, 1) << 63;
pub const engine_pages = 8192;
// Size from verified usable pages, excluding the supervisor. Allow for
// firmware and boot images below nominal RAM. Tiny fixtures keep 32 MiB.
pub fn installedPages(usable: usize) usize {
    const mib = 1024 * 1024 / page;
    if (usable < 384 * mib) return engine_pages;
    if (usable < 3072 * mib) return 64 * mib;
    if (usable < 6144 * mib) return 128 * mib;
    if (usable < 12288 * mib) return 256 * mib;
    return vm.desktop_engine_pages;
}

pub const metadata_base: usize = geometry.base + gib;

pub const Layout = struct {
    scatter: boot.Scatter,
    engine_count: usize,
    engine_meta: usize,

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

    // The installed engine's supervisor-only alias follows the original
    // 64 MiB window, before the application metadata at +1 GiB. Its leaf
    // tables, ledger and user tables are charged as bootstrap metadata.
    pub fn engineAliasBase(self: *const Layout) usize {
        return if (self.engine_count == engine_pages) geometry.base else geometry.base + geometry.bytes;
    }
    fn engineLeaves(self: *const Layout) usize {
        return self.engine_count / 512;
    }
    pub fn engineLeaf(self: *const Layout, i: usize) *u64 {
        std.debug.assert(self.engine_count > engine_pages and i < self.engine_count);
        return @ptrFromInt(self.engine_meta + i * @sizeOf(u64));
    }
    pub fn engineTables(self: *const Layout) []align(page) Table {
        std.debug.assert(self.engine_count > engine_pages);
        const ptr: [*]align(page) Table = @ptrFromInt(self.engine_meta + self.engineLeaves() * page);
        return ptr[0 .. self.engineLeaves() + vm.table_capacity];
    }
    pub fn engineLedger(self: *const Layout) []vm.Page {
        const end = self.engine_meta + (2 * self.engineLeaves() + vm.table_capacity) * page;
        const ptr: [*]vm.Page = @ptrFromInt(end);
        return ptr[0..self.engine_count];
    }

    pub fn engineFrame(self: *const Layout, ordinal: usize) u64 {
        std.debug.assert(ordinal < self.engine_count);
        return self.scatter.frame(ordinal) catch unreachable;
    }
    pub fn frame(self: *const Layout, ordinal: usize) u64 {
        std.debug.assert(ordinal < self.total);
        return self.scatter.frame(self.engine_count + self.storage_pages + ordinal) catch unreachable;
    }
    pub fn index(self: *const Layout, physical: u64) boot.Error!usize {
        const ordinal = try self.scatter.index(physical);
        const first = self.engine_count + self.storage_pages;
        if (ordinal < first or ordinal - first >= self.total) return error.Exhausted;
        return ordinal - first;
    }
    pub fn metadataFrame(self: *const Layout, address: usize) u64 {
        std.debug.assert(address >= metadata_base and address - metadata_base < self.metadata_pages * page);
        return (self.scatter.frame(self.engine_count + (address - metadata_base) / page) catch unreachable) + (address - metadata_base) % page;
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
fn layoutFor(scatter: boot.Scatter, engine: usize, processes: usize, total: usize, payload_bytes: usize) boot.Error!Layout {
    if (processes == 0 or total == 0) return error.Exhausted;
    const payload = ceil(payload_bytes, page);
    const leaves = ceil(total, 512);
    const all_leaves = std.math.mul(usize, processes, leaves) catch return error.Exhausted;
    const offset = std.math.add(usize, payload, all_leaves) catch return error.Exhausted;
    const extra = if (engine <= engine_pages) 0 else 2 * (engine / 512) + vm.table_capacity + ceil(engine * @sizeOf(vm.Page), page);
    const mapped = std.math.add(usize, offset, extra) catch return error.Exhausted;
    const tables = ceil(mapped, 512);
    const dirs = ceil(tables, 512);
    const alias_dirs = ceil(all_leaves, 512);
    if (dirs >= 511 or alias_dirs > 511 - dirs) return error.Exhausted;
    const storage = std.math.add(usize, mapped, tables + dirs + alias_dirs) catch return error.Exhausted;
    return .{
        .scatter = scatter,
        .engine_count = engine,
        .engine_meta = metadata_base + offset * page,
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
    return planRanges(try boot.scatter(entries), engine_pages, processes, bytesFor);
}
fn planRanges(ranges: boot.Scatter, engine: usize, processes: usize, comptime bytesFor: anytype) boot.Error!Layout {
    if (ranges.total <= engine) return error.Exhausted;
    const budget = (ranges.total - engine) / 2;
    var low: usize = 1;
    var high = budget;
    var best: ?Layout = null;
    while (low <= high) {
        const mid = low + (high - low) / 2;
        const bytes = if (@typeInfo(@TypeOf(bytesFor)).@"fn".params.len == 1) bytesFor(mid) else bytesFor(mid, processes);
        const candidate = layoutFor(ranges, engine, processes, mid, bytes) catch {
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

pub const VisiblePlan = struct { serial: boot.Region, graphics: Layout };

// select takes the first eligible page in one usable entry. Its prefix is
// below 1 MiB or sub-page padding. Keep only the tail for the peer, without
// splitting entries or modifying the firmware map. The peer has no engine.
pub fn planVisible(entries: []const boot.Entry) boot.Error!VisiblePlan {
    if (installedPages((try boot.scatter(entries)).total) < vm.visible_engine_pages) return error.Exhausted;
    const serial = try boot.select(entries, geometry.visible_bytes);
    const end = serial.physical + serial.bytes;
    var remaining: [boot.entry_limit]boot.Entry = undefined;
    const peer = remaining[0..entries.len];
    @memcpy(peer, entries);
    for (peer) |*entry| {
        const limit = entry.base + entry.length;
        if (entry.kind != 0 or entry.base > serial.physical or limit < end) continue;
        if (limit == end) {
            entry.kind = 1;
        } else {
            entry.base = end;
            entry.length = limit - end;
        }
        const ranges = try boot.scatter(peer);
        return .{
            .serial = serial,
            .graphics = try planRanges(ranges, 0, try roles.capacity(peer), @import("desktop_metadata.zig").bytesFor),
        };
    }
    return error.Malformed;
}

test "visible serial reservation excludes every peer frame and supervisor" {
    const mib = 1 << 20;
    const entries = [_]boot.Entry{
        .{ .base = 1 << 32, .length = 40 * mib, .kind = 0 },
        .{ .base = mib + 1, .length = 400 * mib, .kind = 0 },
    };
    const before = entries;
    const pair = try planVisible(&entries);
    try std.testing.expectEqualDeep(before, entries);
    try std.testing.expectEqualDeep(try boot.select(&entries, geometry.visible_bytes), pair.serial);
    const after = pair.serial.physical + geometry.visible_bytes;
    const g = pair.graphics;
    try std.testing.expectEqual(0, g.engine_count);
    try std.testing.expectEqual(after, g.supervisorFrame(0));
    for (g.scatter.extents[0..g.scatter.count]) |extent|
        try std.testing.expect(extent.physical >= after);
    try std.testing.expect(g.storage_pages + g.total <= g.scatter.total / 2);
}

test "visible serial exact fit leaves only independent ranges for graphics" {
    const first = boot.Entry{ .base = 1 << 20, .length = geometry.visible_bytes, .kind = 0 };
    const high = boot.Entry{ .base = 1 << 32, .length = 320 * 1024 * 1024, .kind = 0 };
    try std.testing.expectError(error.Exhausted, planVisible(&.{.{ .base = 1 << 20, .length = 384 * 1024 * 1024, .kind = 0 }}));
    const pair = try planVisible(&.{ first, high });
    try std.testing.expectEqual(high.base, pair.graphics.supervisorFrame(0));
    try std.testing.expectError(error.Exhausted, planVisible(&.{first}));
    try std.testing.expectError(error.Exhausted, planVisible(&.{high}));
    try std.testing.expectError(error.Malformed, planVisible(&.{ first, first }));
}

pub fn planInstalled(entries: []const boot.Entry) boot.Error!Layout {
    const ranges = try boot.scatter(entries);
    return planRanges(ranges, installedPages(ranges.total), try roles.capacity(entries), @import("desktop_metadata.zig").bytesFor);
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
    const first = layout.engine_count;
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

// Called once with the boot mapping, before any native root is active.
pub fn mapEngine(layout: *const Layout, hhdm: usize, pd: *Table) void {
    std.debug.assert(layout.engine_count > engine_pages);
    const boot_map = Hhdm{ .offset = hhdm };
    for (0..layout.engineLeaves()) |i| {
        const physical = layout.metadataFrame(layout.engine_meta + i * page);
        const pt = boot_map.table(physical);
        for (pt, 0..) |*pte, j| {
            const frame = layout.engineFrame(i * 512 + j);
            @memset(boot_map.table(frame), 0);
            pte.* = frame | 3 | nx;
        }
        std.debug.assert(pd[geometry.leaves + i] == 0);
        pd[geometry.leaves + i] = physical | 3;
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

test "installed filesystem reservation scales without overlapping app metadata or supervisor" {
    const mib = 1 << 20;
    for ([_]usize{ 200, 420, 1800, 3800, 7800, 15872, 32000 }, [_]usize{ 32, 64, 64, 128, 256, 512, 512 }) |usable, expected| {
        const entries = [_]boot.Entry{.{ .base = mib, .length = usable * mib, .kind = 0 }};
        const layout = try planInstalled(&entries);
        try std.testing.expectEqual(expected * mib / page, layout.engine_count);
        try std.testing.expectEqual(engine_pages, (try planDesktop(&entries)).engine_count);
        try std.testing.expect(layout.storage_pages + layout.total <= (layout.scatter.total - layout.engine_count) / 2);
        try std.testing.expectError(error.Exhausted, layout.index(layout.engineFrame(layout.engine_count - 1)));
        try std.testing.expectError(error.Exhausted, layout.index(layout.supervisorFrame(127)));
        try std.testing.expectEqual(layout.total - 1, try layout.index(layout.frame(layout.total - 1)));
        if (expected == 32) continue;
        try std.testing.expect(layout.engineAliasBase() >= geometry.base + geometry.bytes);
        try std.testing.expect(layout.engineAliasBase() + layout.engine_count * page <= metadata_base);
        try std.testing.expectEqual(layout.leavesBase() + layout.leaf_tables * layout.processes * page, layout.engine_meta);
        const ledger = layout.engineLedger();
        try std.testing.expectEqual(layout.engine_count, ledger.len);
        try std.testing.expectEqual(@intFromPtr(layout.engineTables().ptr) + layout.engineTables().len * page, @intFromPtr(ledger.ptr));
        try std.testing.expect(@intFromPtr(ledger.ptr) + ledger.len * @sizeOf(vm.Page) <= metadata_base + layout.metadata_pages * page);
        try std.testing.expect(layout.engineTables().len <= vm.desktop_tables);
        if (usable == 15872) {
            try std.testing.expectEqual(126, layout.processes);
            try std.testing.expect(layout.total >= 3 * gib / page);
        }
    }
}

test "installed engine boot mapping fills only the reserved supervisor leaves" {
    const entries = [_]boot.Entry{.{ .base = 1 << 20, .length = 420 << 20, .kind = 0 }};
    const layout = try planInstalled(&entries);
    const first = layout.engineFrame(0);
    const end = layout.metadataFrame(layout.engine_meta) + layout.engineLeaves() * page;
    const bytes = try std.testing.allocator.alignedAlloc(u8, .fromByteUnits(page), end - first);
    defer std.testing.allocator.free(bytes);
    const offset = @intFromPtr(bytes.ptr) - first;
    var pd: Table = @splat(0);
    pd[geometry.leaves - 1] = 123;
    mapEngine(&layout, offset, &pd);
    try std.testing.expectEqual(123, pd[geometry.leaves - 1]);
    try std.testing.expectEqual(0, pd[geometry.leaves + layout.engineLeaves()]);
    for (0..layout.engineLeaves()) |i| {
        const physical = layout.metadataFrame(layout.engine_meta + i * page);
        try std.testing.expectEqual(physical | 3, pd[geometry.leaves + i]);
        const leaf: *Table = @ptrFromInt(offset + physical);
        for (leaf, 0..) |entry, j| {
            const frame = layout.engineFrame(i * 512 + j);
            try std.testing.expectEqual(frame | 3 | nx, entry);
            try std.testing.expectEqual(0, bytes[frame - first]);
        }
    }
}
