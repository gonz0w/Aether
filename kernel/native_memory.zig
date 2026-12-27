// SPDX-License-Identifier: BSD-2-Clause
// Pure validation/reservation for the bounded caller-local native memory profile.
const std = @import("std");
pub const base: usize = 0x10000000;
pub const page_size: usize = 4096;
pub const nx = @as(u64, 1) << 63;
pub const Page = struct {
    address: usize = 0,
    flags: u64 = 0,
    anonymous: bool = false,
    deferred: bool = false,
    cow: bool = false,

    // Until first touch the ledger retains user/write permissions but
    // clears present, so kernel copies cannot dereference a missing alias.
    pub fn reserve(address: usize, requested: u64) Page {
        return .{ .address = address, .flags = requested & ~@as(u64, 1), .anonymous = true, .deferred = true };
    }
    pub fn protect(self: *Page, requested: u64) void {
        self.flags = if (self.deferred) requested & ~@as(u64, 1) else requested;
    }
    pub fn faultFlags(self: Page, code: u64) ?u64 {
        if (!self.deferred or !self.anonymous or (code != 4 and code != 6)) return null;
        if (self.flags == (nx | 6) or (code == 4 and self.flags == (nx | 4))) return self.flags | 1;
        return null;
    }
};
pub const Error = error{ Invalid, Denied, Exhausted };
pub const leaf_span = 512 * page_size;
pub const table_capacity = 32;
pub const visible_engine_pages = 64 * 1024 * 1024 / page_size;
pub const desktop_engine_pages = 512 * 1024 * 1024 / page_size;
pub const desktop_tables = table_capacity + desktop_engine_pages / 512;
pub const vacant_table = std.math.maxInt(usize);
pub const DemandPage = struct { address: usize, slot: usize };

// A caller-owned private reservation needs no per-page record until first
// touch. The owner serializes this read-only plan through pmap publication.
pub fn demandZero(pages: []const Page, low: usize, high: usize, fault: usize) Error!DemandPage {
    if (low == 0 or low >= high or low % page_size != 0 or high % page_size != 0)
        return error.Invalid;
    if (fault < low or fault >= high) return error.Denied;
    const address = fault & ~@as(usize, page_size - 1);
    var free: ?usize = null;
    for (pages, 0..) |page, i| {
        // A non-present PTE can also represent an existing protected page.
        if (page.address == address) return error.Denied;
        if (free == null and page.address == 0) free = i;
    }
    return .{ .address = address, .slot = free orelse return error.Exhausted };
}

pub const TableReservation = struct { directory: u16, slot: u16, fresh: bool };
pub const TablePlan = PlanFor(table_capacity);
fn PlanFor(comptime capacity_limit: usize) type {
    return struct {
        count: usize = 0,
        entries: [capacity_limit]TableReservation = undefined,

        pub fn slot(self: *const @This(), address: usize) usize {
            const directory = address / leaf_span;
            for (self.entries[0..self.count]) |entry| {
                if (entry.directory == directory) return entry.slot;
            }
            unreachable; // Only addresses in the successfully reserved range are used.
        }
    };
}

// Borrowed owner-local metadata only. The caller commits the returned plan while
// mutation/dispatch remains excluded; no table or backing bytes change here.
pub fn tables(indices: []const usize, total: usize, address: usize, count: usize, create: bool) Error!TablePlan {
    return planTablesFor(table_capacity, indices, total, address, count, create);
}
fn planTablesFor(comptime maximum: usize, indices: []const usize, total: usize, address: usize, count: usize, create: bool) Error!PlanFor(maximum) {
    if (total > maximum or indices.len > total or count == 0 or
        address % page_size != 0 or address >= 512 * leaf_span or
        count > (512 * leaf_span - address) / page_size) return error.Invalid;
    for (indices, 0..) |directory, i| {
        if (directory == vacant_table) continue;
        if (directory >= 512) return error.Invalid;
        for (indices[0..i]) |prior| if (prior == directory) return error.Invalid;
    }
    const first = address / leaf_span;
    const last = (address + count * page_size - 1) / leaf_span;
    if (last - first + 1 > total) return error.Exhausted;
    var plan = PlanFor(maximum){};
    var reserved = [_]bool{false} ** maximum;
    for (first..last + 1) |directory| {
        var selected: ?usize = null;
        for (indices, 0..) |existing, i| {
            if (existing == directory) selected = i;
        }
        const fresh = selected == null;
        if (fresh) {
            if (!create) return error.Exhausted;
            for (0..total) |i| {
                if (!reserved[i] and (i >= indices.len or indices[i] == vacant_table)) {
                    selected = i;
                    break;
                }
            }
        }
        const chosen = selected orelse return error.Exhausted;
        reserved[chosen] = true;
        plan.entries[plan.count] = .{ .directory = @intCast(directory), .slot = @intCast(chosen), .fresh = fresh };
        plan.count += 1;
    }
    return plan;
}
pub fn flags(prot: u64) Error!u64 {
    if (prot & ~@as(u64, 7) != 0) return error.Invalid;
    if (prot & 4 != 0 or prot == 2) return error.Denied;
    return switch (prot) {
        0 => nx,
        1 => 5 | nx,
        3 => 7 | nx,
        else => error.Invalid,
    };
}
pub fn length(bytes: u64) Error!usize {
    if (bytes == 0 or bytes > std.math.maxInt(usize) - (page_size - 1)) return error.Invalid;
    return (@as(usize, @intCast(bytes)) + (page_size - 1)) / page_size;
}
pub fn Arena(comptime quota: usize) type {
    if (quota == 0 or (quota > 8192 and quota != visible_engine_pages and quota != desktop_engine_pages)) @compileError("unsupported native memory quota");
    return struct {
        const Records = if (quota >= 8192) []const Page else *const [quota]Page;
        pub const page_count = quota;
        pub const max_tables = if (quota > 8192) table_capacity + quota / 512 else table_capacity;
        pub fn planTables(indices: []const usize, total: usize, address: usize, count: usize, create: bool) Error!PlanFor(max_tables) {
            return planTablesFor(max_tables, indices, total, address, count, create);
        }
        pub const arena_end = base + quota * page_size;
        // Only successful constructors issue plans. The authoritative owner keeps
        // metadata stable through preflight/commit; visited records may change.
        pub const Plan = struct {
            address: usize,
            count: usize,

            // A range constructor already checked bounds and coverage. Under
            // the same owner serialization, only context pins differ; do not
            // rescan unchanged mappings for each live child. No pointer retained.
            pub fn checkPins(self: Plan, fs: u64, clear_tid: usize) Error!void {
                const stop = self.address + self.count * page_size;
                // FS may use negative TLS offsets: pin its preceding page too.
                const fs_start = if (fs >= page_size) (fs & ~@as(u64, page_size - 1)) - page_size else 0;
                const fs_end = (fs & ~@as(u64, page_size - 1)) + page_size;
                if (fs != 0 and self.address < fs_end and stop > fs_start) return error.Denied;
                if (clear_tid != 0 and self.address < clear_tid + 4 and stop > clear_tid) return error.Denied;
            }

            // Range order remains virtual-address order even when backing records
            // are fragmented. No quota-sized snapshot is placed on the stack.
            pub fn slot(self: Plan, pages: Records, offset: usize) usize {
                std.debug.assert(offset < self.count);
                const address = self.address + offset * page_size;
                for (pages, 0..) |record, index| if (record.address == address and record.anonymous) return index;
                @panic("native range plan metadata changed");
            }

            // The owner keeps mapped addresses unique and stable except for
            // entries already committed. Hints belong to this operation only.
            pub fn slotFrom(self: Plan, pages: Records, offset: usize, first: usize, batch: *SlotBatch) usize {
                std.debug.assert(offset < self.count);
                if (offset < batch.start or offset - batch.start >= batch.indices.len) {
                    if (first < pages.len and offset < pages.len - first) {
                        const p = pages[first + offset];
                        if (p.address == self.address + offset * page_size and p.anonymous) return first + offset;
                    }
                    if (quota >= 8192 or self.count - offset < 3) return self.slot(pages, offset);
                    batch.fill(self, pages, offset, @min(self.count - offset, batch.indices.len));
                }
                // A filled batch already identifies the candidate. Recheck
                // that exact record without probing an unrelated slot first.
                const index = batch.indices[offset - batch.start];
                const p = pages[index];
                if (p.anonymous and p.address == self.address + offset * page_size) return index;
                @panic("native range plan metadata changed");
            }

            // Map only: preflight already proved count free records. Advancing
            // before returning permits the caller to publish each visited record.
            pub fn freeSlots(self: Plan, pages: Records) FreeSlots {
                return .{ .pages = pages, .remaining = self.count };
            }

            // Range only: the owner guarantees unique addresses and excludes
            // mutation/dispatch except for already visited records during commit.
            pub fn rangeSlots(self: Plan, pages: Records) RangeSlots {
                return .{ .pages = pages, .plan = self, .remaining = self.count };
            }
        };
        // Small arenas commit in virtual order. On a miss, collect a bounded
        // window of backing indices rather than restarting at zero per page.
        pub const SlotBatch = struct {
            start: usize = std.math.maxInt(usize),
            indices: [64]u16 = undefined,

            noinline fn fill(self: *SlotBatch, plan: Plan, pages: Records, offset: usize, n: usize) void {
                const low = plan.address + offset * page_size;
                const high = low + n * page_size;
                var missing: u64 = ~@as(u64, 0) >> @intCast(64 - n);
                for (pages, 0..) |p, i| {
                    if (p.address < low or p.address >= high or !p.anonymous or p.address % page_size != 0) continue;
                    const bit = (p.address - low) / page_size;
                    self.indices[bit] = @intCast(i);
                    missing &= ~(@as(u64, 1) << @intCast(bit));
                    if (missing == 0) break;
                } else @panic("native range plan metadata changed");
                self.start = offset;
            }
        };
        pub const RangeSlots = struct {
            pages: Records,
            plan: Plan,
            remaining: usize,
            cursor: usize = 0,
            pub fn next(self: *RangeSlots) ?usize {
                if (self.remaining == 0) return null;
                while (self.cursor < self.pages.len) {
                    const index = self.cursor;
                    self.cursor += 1;
                    const record = self.pages[index];
                    if (record.anonymous and record.address >= self.plan.address and
                        record.address < self.plan.address + self.plan.count * page_size)
                    {
                        self.remaining -= 1;
                        return index;
                    }
                }
                @panic("native range plan metadata changed");
            }
        };
        pub const FreeSlots = struct {
            pages: Records,
            remaining: usize,
            cursor: usize = 0,
            pub fn next(self: *FreeSlots) ?usize {
                if (self.remaining == 0) return null;
                while (self.cursor < self.pages.len) {
                    const index = self.cursor;
                    self.cursor += 1;
                    if (self.pages[index].address == 0) {
                        self.remaining -= 1;
                        return index;
                    }
                }
                @panic("native map plan metadata changed");
            }
        };
        pub const Limits = struct { backing: usize = quota, records: usize = quota, arena: usize = quota, table_available: bool = true, fail_after: ?usize = null };
        pub fn used(pages: Records) usize {
            var n: usize = 0;
            for (pages) |p| if (p.address != 0) {
                n += 1;
            };
            return n;
        }
        pub fn map(pages: Records, bytes: u64, prot: u64, limits: Limits) Error!Plan {
            if (pages.len == 0 or pages.len > quota) return error.Invalid;
            _ = try flags(prot);
            const n = try length(bytes);
            const live = @This().used(pages);
            if (n > limits.arena or live > @min(limits.backing, pages.len) or n > @min(limits.backing, pages.len) - live or
                live > @min(limits.records, pages.len) or n > @min(limits.records, pages.len) - live or !limits.table_available) return error.Exhausted;
            var start: usize = 0;
            var run: usize = 0;
            // Bound scratch to 1 KiB and avoid rescanning the ledger for each
            // candidate address even in the fixed-size worker arenas.
            const window_end = @min(limits.arena, pages.len);
            var window: usize = 0;
            while (window < window_end and run < n) : (window += 8192) {
                const low = base + window * page_size;
                const size = @min(8192, window_end - window);
                var occupied = std.StaticBitSet(@min(quota, 8192)).initEmpty();
                for (pages) |p| {
                    if (p.address >= low and p.address < low + size * page_size and p.address % page_size == 0)
                        occupied.set((p.address - low) / page_size);
                }
                for (0..size) |a| {
                    if (occupied.isSet(a)) {
                        run = 0;
                    } else {
                        if (run == 0) start = window + a;
                        run += 1;
                        if (run == n) break;
                    }
                }
            }
            if (run != n) return error.Exhausted;
            const plan = Plan{ .address = base + start * page_size, .count = n };
            var selected: usize = 0;
            for (pages) |p| if (p.address == 0) {
                if (limits.fail_after == selected) return error.Exhausted;
                selected += 1;
                if (selected == n) return plan;
            };
            return error.Exhausted;
        }
        pub fn range(pages: Records, address: u64, bytes: u64, fs: u64, clear_tid: usize) Error!Plan {
            var run: Run = undefined;
            return rangeWithRun(pages, address, bytes, fs, clear_tid, &run);
        }

        // Valid only with the successful plan and its unchanged owner ledger.
        // Every address and anonymous bit in an ordered run was checked during
        // preflight. No dispatch or mutation of unvisited records is permitted.
        pub const Run = struct {
            first: usize = 0,
            ordered: bool = false,

            pub inline fn slot(self: Run, plan: Plan, pages: Records, offset: usize, batch: *SlotBatch) usize {
                std.debug.assert(offset < plan.count);
                if (self.ordered) return self.first + offset;
                return plan.slotFrom(pages, offset, self.first, batch);
            }
        };

        // A hole requires a complete search. Check four records per
        // loop branch, including arenas with a partial final group.
        noinline fn containsAnonymous(pages: Records, address: u64) bool {
            var i: usize = 0;
            while (i + 4 <= pages.len) : (i += 4) {
                inline for (0..4) |j| {
                    const p = pages[i + j];
                    if (p.address == address and p.anonymous) return true;
                }
            }
            for (pages[i..]) |p| if (p.address == address and p.anonymous) return true;
            return false;
        }

        pub fn rangeWithRun(pages: Records, address: u64, bytes: u64, fs: u64, clear_tid: usize, run: *Run) Error!Plan {
            run.* = .{};
            if (pages.len == 0 or pages.len > quota) return error.Invalid;
            const n = try length(bytes);
            if (address % page_size != 0 or address > std.math.maxInt(usize) - n * page_size) return error.Invalid;
            const stop = address + n * page_size;
            // Immutable image/stack and other regions are outside the granted arena.
            if (address < base or stop > base + pages.len * page_size) return error.Denied;
            const plan = Plan{ .address = @intCast(address), .count = n };
            try plan.checkPins(fs, clear_tid);
            // Follow an ordered run from the first matching record. On a
            // break, a single exact search can reject a hole cheaply, or
            // complete the request if only the last page was outstanding.
            if (quota < 8192) {
                const first = for (pages, 0..) |p, i| {
                    if (p.address == address and p.anonymous) break i;
                } else return error.Exhausted;
                run.first = first;
                if (n == 1) {
                    run.ordered = true;
                    return plan;
                }
                var matched: usize = 1;
                for (pages[first + 1 ..]) |p| {
                    if (p.address != address + matched * page_size or !p.anonymous) break;
                    matched += 1;
                    if (matched == n) {
                        run.ordered = true;
                        return plan;
                    }
                }
                // Follow a run across the ledger boundary. The commit still
                // uses checked batch indices because the slots are not linear.
                if (first + matched == pages.len) {
                    for (pages[0..first]) |p| {
                        if (p.address != address + matched * page_size or !p.anonymous) break;
                        matched += 1;
                        if (matched == n) return plan;
                    }
                }
                if (matched > 1 or n == 2) {
                    if (!containsAnonymous(pages, address + matched * page_size)) return error.Exhausted;
                    if (matched + 1 == n) return plan;
                }
                // Recheck fragmented ranges in any ledger order. Each
                // distinct aligned address clears just its own bit.
                if (n <= 64) {
                    var missing: u64 = ~@as(u64, 0) >> @intCast(64 - n);
                    for (pages) |p| {
                        if (p.address < address or p.address >= stop or !p.anonymous or p.address % page_size != 0) continue;
                        missing &= ~(@as(u64, 1) << @intCast((p.address - address) / page_size));
                        if (missing == 0) return plan;
                    }
                    return error.Exhausted;
                }
            }
            // Check larger ranges in one ledger pass per window. The bitmap
            // is local to this preflight and duplicates cannot hide holes.
            var window: usize = 0;
            while (window < n) : (window += 8192) {
                const low = @as(usize, @intCast(address)) + window * page_size;
                const size = @min(8192, n - window);
                var covered = std.StaticBitSet(@min(quota, 8192)).initEmpty();
                var remaining = size;
                for (pages) |p| {
                    if (!p.anonymous or p.address < low or p.address >= low + size * page_size or p.address % page_size != 0) continue;
                    const bit = (p.address - low) / page_size;
                    if (quota < 8192) {
                        // A small arena fits in one window. Only a newly
                        // covered page can complete this request.
                        if (covered.isSet(bit)) continue;
                        remaining -= 1;
                        if (remaining == 0) return plan;
                    }
                    covered.set(bit);
                }
                if (quota < 8192 or covered.count() != size) return error.Exhausted;
            }
            return plan;
        }
    };
}
pub const Default = Arena(128);
pub const capacity = Default.page_count;
pub const end = Default.arena_end;
pub const used = Default.used;
pub const map = Default.map;
pub const range = Default.range;

test "reservations are atomic under isolated resource and reservation failures" {
    var pages = [_]Page{.{}} ** capacity;
    pages[0] = .{ .address = 0x200000 };
    const before = pages;
    for ([_]Default.Limits{ .{ .backing = 2 }, .{ .records = 2 }, .{ .arena = 1 }, .{ .table_available = false }, .{ .fail_after = 0 }, .{ .fail_after = 1 } }) |limits| {
        try std.testing.expectError(error.Exhausted, map(&pages, 8192, 3, limits));
        try std.testing.expectEqualDeep(before, pages);
    }
    const p = try map(&pages, 8192, 0, .{});
    try std.testing.expectEqual(@as(usize, 2), p.count);
    var slots = p.freeSlots(&pages);
    try std.testing.expectEqual(@as(usize, 1), slots.next().?);
    try std.testing.expectEqualDeep(before, pages);
}
test "subranges holes fragmentation and pinned ranges" {
    var pages = [_]Page{.{}} ** capacity;
    for (0..4) |i| pages[i] = .{ .address = base + i * page_size, .anonymous = true };
    const p = try range(&pages, base + page_size, page_size, 0, 0);
    try std.testing.expectEqual(@as(usize, 1), p.slot(&pages, 0));
    try std.testing.expectError(error.Denied, range(&pages, base, page_size, base + page_size + 8, 0));
    try std.testing.expectError(error.Denied, range(&pages, base, page_size, 0, base + 100));
    pages[1] = .{};
    try std.testing.expectError(error.Exhausted, range(&pages, base, 3 * page_size, 0, 0));
    try std.testing.expectError(error.Exhausted, map(&pages, 2 * page_size, 3, .{ .arena = 4 }));
    const reuse = try map(&pages, page_size, 3, .{});
    try std.testing.expectEqual(base + page_size, reuse.address);
}
test "invalid arithmetic permissions and immutable ranges" {
    const pages = [_]Page{.{}} ** capacity;
    try std.testing.expectError(error.Invalid, map(&pages, 0, 3, .{}));
    try std.testing.expectError(error.Invalid, map(&pages, std.math.maxInt(u64), 3, .{}));
    for ([_]u64{ 2, 4, 5, 6, 7 }) |p| try std.testing.expectError(error.Denied, flags(p));
    try std.testing.expectError(error.Invalid, flags(8));
    try std.testing.expectError(error.Invalid, range(&pages, std.math.maxInt(u64) - 4095, 4096, 0, 0));
    try std.testing.expectError(error.Denied, range(&pages, 0x8000000, 4096, 0, 0));
}

test "table reservation spans boundaries and reuses holes before growth" {
    const indices = [_]usize{ 7, vacant_table, 3 };
    const before = indices;
    // One page in directory 2, all of 3, one page in 4.
    const p = try tables(&indices, 4, 3 * leaf_span - page_size, 514, true);
    try std.testing.expectEqual(@as(usize, 3), p.count);
    try std.testing.expectEqualDeep(TableReservation{ .directory = 2, .slot = 1, .fresh = true }, p.entries[0]);
    try std.testing.expectEqualDeep(TableReservation{ .directory = 3, .slot = 2, .fresh = false }, p.entries[1]);
    try std.testing.expectEqualDeep(TableReservation{ .directory = 4, .slot = 3, .fresh = true }, p.entries[2]);
    try std.testing.expectEqual(@as(usize, 1), p.slot(3 * leaf_span - page_size));
    try std.testing.expectEqual(@as(usize, 2), p.slot(3 * leaf_span));
    try std.testing.expectEqual(@as(usize, 3), p.slot(4 * leaf_span));
    try std.testing.expectEqualDeep(before, indices);
    const exact = try tables(&.{3}, 1, 3 * leaf_span, 512, false);
    try std.testing.expectEqual(@as(usize, 1), exact.count);
    try std.testing.expect(!exact.entries[0].fresh);
}

test "late table exhaustion and missing existing table leave metadata unchanged" {
    const indices = [_]usize{ 7, vacant_table, 3 };
    const before = indices;
    // Total count alone fits, but directory 7 consumes a slot outside the range.
    try std.testing.expectError(error.Exhausted, tables(&indices, 3, 2 * leaf_span, 1025, true));
    try std.testing.expectError(error.Exhausted, tables(&indices, 4, 3 * leaf_span, 513, false));
    try std.testing.expectEqualDeep(before, indices);
    const retry = try tables(&indices, 3, 2 * leaf_span, 513, true);
    try std.testing.expectEqual(@as(usize, 1), retry.entries[0].slot);
    try std.testing.expectEqual(@as(usize, 2), retry.entries[1].slot);
}

test "table reservation rejects invalid geometry and respects fixed bounds" {
    try std.testing.expectError(error.Invalid, tables(&.{}, table_capacity + 1, 0, 1, true));
    try std.testing.expectError(error.Invalid, tables(&.{1}, 0, 0, 1, true));
    try std.testing.expectError(error.Invalid, tables(&.{ 1, 1 }, 2, 0, 1, true));
    try std.testing.expectError(error.Invalid, tables(&.{512}, 1, 0, 1, true));
    try std.testing.expectError(error.Invalid, tables(&.{}, 1, 1, 1, true));
    try std.testing.expectError(error.Invalid, tables(&.{}, 1, 0, 0, true));
    try std.testing.expectError(error.Invalid, tables(&.{}, 1, 0, std.math.maxInt(usize), true));
    try std.testing.expectError(error.Invalid, tables(&.{}, 1, 512 * leaf_span, 1, true));
    try std.testing.expectError(error.Invalid, tables(&.{}, 1, 512 * leaf_span - page_size, 2, true));
    try std.testing.expectError(error.Exhausted, tables(&.{}, 0, 0, 1, true));
    try std.testing.expectError(error.Exhausted, tables(&.{}, 32, 0, 32 * 512 + 1, true));
    const full = try tables(&.{}, 32, 0, 32 * 512, true);
    try std.testing.expectEqual(32, full.count);
    for (full.entries[0..full.count], 0..) |entry, i| {
        try std.testing.expectEqual(i, entry.slot);
        try std.testing.expectEqual(i, entry.directory);
        try std.testing.expect(entry.fresh);
    }
    const last = try tables(&.{}, 1, 512 * leaf_span - page_size, 1, true);
    try std.testing.expectEqual(@as(usize, 511), last.entries[0].directory);
}

test "large arena preserves wide backing slots and exact quota" {
    const Large = Arena(2048);
    var pages = [_]Page{.{}} ** Large.page_count;
    for (0..24) |i| pages[i] = .{ .address = 0x200000 + i * page_size };
    const before = pages;
    const p = try Large.map(&pages, 2024 * page_size, 3, .{});
    var last_slots = p.freeSlots(&pages);
    var last_slot: usize = 0;
    while (last_slots.next()) |slot| last_slot = slot;
    try std.testing.expectEqual(@as(usize, 2047), last_slot);
    try std.testing.expectError(error.Exhausted, Large.map(&pages, 2025 * page_size, 3, .{}));
    try std.testing.expectEqualDeep(before, pages);
    var selected = p.freeSlots(&pages);
    for (0..p.count) |i| pages[selected.next().?] = .{ .address = base + i * page_size, .anonymous = true };
    try std.testing.expect(selected.next() == null);
    const r = try Large.range(&pages, base + 511 * page_size, 2 * page_size, 0, 0);
    try std.testing.expectEqual(@as(usize, 535), r.slot(&pages, 0));
    try std.testing.expectEqual(@as(usize, 536), r.slot(&pages, 1));
    try std.testing.expectError(error.Exhausted, Large.map(&pages, page_size, 3, .{}));
}

test "extreme lengths and adjacent pin boundaries preserve metadata" {
    const maximum = std.math.maxInt(u64) - (page_size - 1);
    try std.testing.expectEqual(maximum / page_size, try length(maximum));
    try std.testing.expectError(error.Invalid, length(maximum + 1));
    var pages = [_]Page{.{}} ** capacity;
    for (0..3) |i| pages[i] = .{ .address = base + i * page_size, .flags = 7 | nx, .anonymous = true };
    pages[3] = .{ .address = end - page_size, .flags = nx, .anonymous = true };
    const before = pages;
    const last = try range(&pages, end - page_size, page_size, 0, 0);
    try std.testing.expectEqual(@as(usize, 3), last.slot(&pages, 0));
    try std.testing.expectError(error.Denied, range(&pages, end - page_size, page_size + 1, 0, 0));
    try std.testing.expectError(error.Invalid, range(&pages, base, maximum, 0, 0));
    // A legacy clear-TID word may straddle pages; both remain pinned.
    for (0..2) |i| try std.testing.expectError(error.Denied, range(&pages, base + i * page_size, page_size, 0, base + page_size - 2));
    _ = try range(&pages, base + 2 * page_size, page_size, 0, base + page_size - 2);
    // FS pins its own page and the previous page, but not the following page.
    for (0..2) |i| try std.testing.expectError(error.Denied, range(&pages, base + i * page_size, page_size, base + page_size, 0));
    _ = try range(&pages, base + 2 * page_size, page_size, base + page_size, 0);
    try std.testing.expectEqualDeep(before, pages);
}

test "plan and free cursor sizes stay constant across supported quotas" {
    try std.testing.expectEqual(@as(usize, 2 * @sizeOf(usize)), @sizeOf(Default.Plan));
    try std.testing.expectEqual(@sizeOf(Default.Plan), @sizeOf(Arena(2048).Plan));
    try std.testing.expectEqual(@sizeOf(Default.FreeSlots), @sizeOf(Arena(2048).FreeSlots));
    try std.testing.expect(@sizeOf(Arena(2048).FreeSlots) <= 32);
}

test "range order survives permuted backing and committed clearing" {
    var pages = [_]Page{.{}} ** capacity;
    pages[9] = .{ .address = base, .anonymous = true };
    pages[3] = .{ .address = base + page_size, .anonymous = true };
    pages[7] = .{ .address = base + 2 * page_size, .anonymous = true };
    const before = pages;
    const plan = try range(&pages, base, 3 * page_size, 0, 0);
    try std.testing.expectEqualDeep(before, pages);
    for ([_]usize{ 9, 3, 7 }, 0..) |expected, offset| {
        const slot = plan.slot(&pages, offset);
        try std.testing.expectEqual(expected, slot);
        pages[slot] = .{};
    }
    try std.testing.expectEqual(@as(usize, 0), used(&pages));
    try std.testing.expectError(error.Exhausted, range(&pages, base, 3 * page_size, 0, 0));
}

test "service view clamps arena and records to its actual small owner" {
    const Service = Arena(8192);
    var pages = [_]Page{.{}} ** 128;
    pages[0] = .{ .address = 0x200000 };
    const before = pages;
    try std.testing.expectError(error.Exhausted, Service.map(&pages, 128 * page_size, 3, .{}));
    try std.testing.expectEqualDeep(before, pages);
    const plan = try Service.map(&pages, 127 * page_size, 3, .{});
    try std.testing.expectEqual(@as(usize, 127), plan.count);
    var cursor = plan.freeSlots(&pages);
    var visited: usize = 0;
    while (cursor.next()) |slot| {
        try std.testing.expect(slot < pages.len);
        pages[slot] = .{ .address = base + visited * page_size, .anonymous = true };
        visited += 1;
    }
    try std.testing.expectEqual(@as(usize, 127), visited);
    try std.testing.expectEqual(@as(usize, 128), Service.used(&pages));
    try std.testing.expectError(error.Exhausted, Service.map(&pages, page_size, 3, .{}));
    try std.testing.expectError(error.Denied, Service.range(&pages, base + 128 * page_size, page_size, 0, 0));
}

test "service plans cover a full larger owner without stack-sized slot snapshots" {
    const Service = Arena(8192);
    const pages = try std.testing.allocator.create([8192]Page);
    defer std.testing.allocator.destroy(pages);
    @memset(pages, .{});
    pages[0] = .{ .address = 0x200000 };
    const plan = try Service.map(pages, 8191 * page_size, 3, .{});
    var cursor = plan.freeSlots(pages);
    for (0..plan.count) |offset| {
        const slot = cursor.next().?;
        pages[slot] = .{ .address = plan.address + offset * page_size, .flags = 7 | nx, .anonymous = true };
    }
    try std.testing.expect(cursor.next() == null);
    try std.testing.expectEqual(@as(usize, 8192), Service.used(pages));
    const last = try Service.range(pages, base + 8190 * page_size, page_size, 0, 0);
    try std.testing.expectEqual(@as(usize, 8191), last.slot(pages, 0));
    const tables_plan = try tables(&.{}, table_capacity, plan.address, plan.count, true);
    try std.testing.expectEqual(@as(usize, 16), tables_plan.count);
    try std.testing.expectEqual(@sizeOf(Default.Plan), @sizeOf(Service.Plan));
    try std.testing.expect(@sizeOf(Service.FreeSlots) <= 40);
    try std.testing.expectError(error.Exhausted, Service.map(pages, page_size, 3, .{}));
}

test "invalid borrowed metadata extent rejects before resource access" {
    const Service = Arena(8192);
    const pages = try std.testing.allocator.create([8193]Page);
    defer std.testing.allocator.destroy(pages);
    @memset(pages, .{});
    for ([_][]const Page{ pages[0..0], pages[0..8193] }) |view| {
        try std.testing.expectError(error.Invalid, Service.map(view, page_size, 3, .{}));
        try std.testing.expectError(error.Invalid, Service.range(view, base, page_size, 0, 0));
    }
}

fn expectSamePlan(expected: anytype, actual: anytype) !void {
    if (expected) |p| {
        const q = try actual;
        try std.testing.expectEqual(p.address, q.address);
        try std.testing.expectEqual(p.count, q.count);
    } else |err| try std.testing.expectError(err, actual);
}

test "sliced scans preserve legacy small-owner results on fragmented layouts" {
    const Service = Arena(8192);
    var records: [128]Page = undefined;
    for (0..32) |layout| {
        for (&records, 0..) |*p, i| {
            const index = (i * 37 + layout * 13) % 128;
            p.* = if ((index + layout) % 5 == 0) .{} else .{
                .address = if (index % 7 == 0) 0x200000 + index * page_size else base + index * page_size,
                .flags = 7 | nx,
                .anonymous = index % 11 != 0,
            };
        }
        const before = records;
        for ([_]u64{ 0, 1, 3, 4, 8 }) |prot| {
            for ([_]usize{ 0, 1, 2, 5, 127, 128, 129 }) |count| {
                try expectSamePlan(Default.map(&records, count * page_size, prot, .{}), Service.map(&records, count * page_size, prot, .{}));
                try expectSamePlan(Default.map(&records, count * page_size, prot, .{ .arena = 16, .fail_after = 1 }), Service.map(&records, count * page_size, prot, .{ .arena = 16, .fail_after = 1 }));
            }
        }
        for (0..128) |index| {
            for ([_]usize{ 1, 2, 7 }) |count| {
                const addr = base + index * page_size;
                try expectSamePlan(Default.range(&records, addr, count * page_size, 0, 0), Service.range(&records, addr, count * page_size, 0, 0));
                try expectSamePlan(Default.range(&records, addr, count * page_size, base + 10 * page_size, 0), Service.range(&records, addr, count * page_size, base + 10 * page_size, 0));
            }
        }
        try std.testing.expectEqualDeep(before, records);
    }
}

test "service range cursor covers permuted whole-owner records and permits clearing" {
    const Service = Arena(8192);
    const records = try std.testing.allocator.create([8192]Page);
    defer std.testing.allocator.destroy(records);
    for (records, 0..) |*p, index| p.* = .{ .address = base + ((index * 37) % 8192) * page_size, .flags = 7 | nx, .anonymous = true };
    const original = records[4097];
    records[4097].anonymous = false;
    try std.testing.expectError(error.Exhausted, Service.range(records, base, 8192 * page_size, 0, 0));
    records[4097] = .{};
    try std.testing.expectError(error.Exhausted, Service.range(records, base, 8192 * page_size, 0, 0));
    records[4097] = original;
    try std.testing.expectError(error.Denied, Service.range(records, base, 8192 * page_size, base + 4096, 0));
    try std.testing.expectError(error.Denied, Service.range(records, base, 8192 * page_size, 0, base + 100));
    const plan = try Service.range(records, base, 8192 * page_size, 0, 0);
    var slots = plan.rangeSlots(records);
    for (0..8192) |i| {
        try std.testing.expectEqual(i, slots.next().?);
        records[i] = .{};
    }
    try std.testing.expect(slots.next() == null);
    try std.testing.expectEqual(@as(usize, 0), Service.used(records));
    try std.testing.expectEqual(@as(usize, 1024), @sizeOf(std.StaticBitSet(8192)));
    try std.testing.expect(@sizeOf(Service.RangeSlots) <= 48);
    try std.testing.expectEqual(@as(usize, 16), @sizeOf(Service.Plan));
}

test "validated ranges retain context pin boundaries and pin-before-hole errors" {
    var pages = [_]Page{.{}} ** capacity;
    for (0..4) |i| pages[i] = .{ .address = base + i * page_size, .anonymous = true };
    const plan = try range(&pages, base + page_size, 2 * page_size, 0, 0);
    for ([_]u64{ 0, base, base + 4 * page_size }) |fs| try plan.checkPins(fs, 0);
    for ([_]u64{ base + page_size, base + 2 * page_size, base + 3 * page_size }) |fs|
        try std.testing.expectError(error.Denied, plan.checkPins(fs, 0));
    for ([_]usize{ 0, base + page_size - 4, base + 3 * page_size }) |tid| try plan.checkPins(0, tid);
    for ([_]usize{ base + page_size - 2, base + page_size, base + 3 * page_size - 2 }) |tid|
        try std.testing.expectError(error.Denied, plan.checkPins(0, tid));
    pages[2] = .{};
    const before = pages;
    try std.testing.expectError(error.Denied, range(&pages, plan.address, 2 * page_size, base + 2 * page_size, 0));
    try std.testing.expectError(error.Denied, range(&pages, plan.address, 2 * page_size, 0, base + 2 * page_size));
    try std.testing.expectError(error.Exhausted, range(&pages, plan.address, 2 * page_size, 0, 0));
    try std.testing.expectEqualDeep(before, pages);
}

test "640-record application view clamps defaults exhaustion ranges and pins" {
    const Service = Arena(8192);
    var pages = [_]Page{.{}} ** 640;
    // Image and existing stack consume records even outside the anonymous arena.
    for (pages[0..384], 0..) |*p, i| p.* = .{ .address = 0x200000 + i * page_size, .flags = 5 | nx };
    const before = pages;
    try std.testing.expectEqual(@as(usize, 384), Service.used(&pages));
    try std.testing.expectError(error.Exhausted, Service.map(&pages, 257 * page_size, 3, .{}));
    for ([_]Service.Limits{ .{ .backing = 384 }, .{ .records = 384 }, .{ .arena = 0 }, .{ .table_available = false }, .{ .fail_after = 255 } }) |limits| {
        try std.testing.expectError(error.Exhausted, Service.map(&pages, 256 * page_size, 3, limits));
        try std.testing.expectEqualDeep(before, pages);
    }
    const plan = try Service.map(&pages, 256 * page_size, 3, .{});
    var slots = plan.freeSlots(&pages);
    for (0..256) |i| pages[slots.next().?] = .{ .address = plan.address + i * page_size, .flags = 7 | nx, .anonymous = true };
    try std.testing.expectEqual(@as(usize, 640), Service.used(&pages));
    try std.testing.expectError(error.Exhausted, Service.map(&pages, page_size, 0, .{}));
    _ = try Service.range(&pages, base, 256 * page_size, 0, 0);
    try std.testing.expectError(error.Denied, Service.range(&pages, base + 640 * page_size, page_size, 0, 0));
    try std.testing.expectError(error.Denied, Service.range(&pages, base, page_size, base + page_size, 0));
    try std.testing.expectError(error.Denied, Service.range(&pages, base, page_size, 0, base + 16));
    try std.testing.expectError(error.Denied, Service.range(&pages, 0x200000, page_size, 0, 0));
    try std.testing.expectError(error.Denied, Service.map(&pages, page_size, 7, .{}));
}

test "demand-zero preflight reserves only the touched page and reuses holes" {
    const start = 0x07810000;
    const limit = 0x08000000;
    var pages = [_]Page{ .{ .address = base }, .{}, .{ .address = limit } };
    const before = pages;
    const plan = try demandZero(&pages, start, limit, start + 7);
    try std.testing.expectEqual(start, plan.address);
    try std.testing.expectEqual(1, plan.slot);
    try std.testing.expectEqual(limit - page_size, (try demandZero(&pages, start, limit, limit - 1)).address);
    try std.testing.expectError(error.Denied, demandZero(&pages, start, limit, start - 1));
    try std.testing.expectError(error.Denied, demandZero(&pages, start, limit, limit));
    try std.testing.expectError(error.Denied, demandZero(&pages, start, limit, std.math.maxInt(usize)));
    try std.testing.expectError(error.Invalid, demandZero(&pages, start + 1, limit, start + 1));
    try std.testing.expectError(error.Invalid, demandZero(&pages, start, limit - 1, start));
    try std.testing.expectError(error.Invalid, demandZero(&pages, limit, start, limit));
    try std.testing.expectEqualDeep(before, pages);
    pages[1] = .{ .address = start };
    try std.testing.expectError(error.Denied, demandZero(&pages, start, limit, start));
    try std.testing.expectError(error.Exhausted, demandZero(&pages, start, limit, start + page_size));
}

test "desktop sparse reservations preserve requested access without exposing absent pages" {
    var record = Page.reserve(base, try flags(1));
    try std.testing.expect(record.flags & 1 == 0);
    try std.testing.expectEqual(try flags(1), record.faultFlags(4).?);
    for ([_]u64{ 0, 2, 5, 6, 7, 20, 36 }) |code| try std.testing.expect(record.faultFlags(code) == null);
    record.protect(try flags(0));
    try std.testing.expect(record.faultFlags(4) == null);
    record.protect(try flags(3));
    try std.testing.expectEqual(try flags(3), record.faultFlags(6).?);
    try std.testing.expect(record.flags & 1 == 0);
    record.deferred = false;
    record.protect(try flags(1));
    try std.testing.expect(record.faultFlags(4) == null);
    try std.testing.expectEqual(try flags(1), record.flags);
}

test "installed 512 MiB engine maps across windows and uses the last record" {
    const Engine = Arena(desktop_engine_pages);
    const records = try std.testing.allocator.alloc(Page, desktop_engine_pages);
    defer std.testing.allocator.free(records);
    @memset(records, .{});
    const bytes = desktop_engine_pages * page_size;
    const full = try Engine.map(records, bytes, 3, .{});
    try std.testing.expectEqual(base, full.address);
    const leaves = try Engine.planTables(&.{ 1, 2, 3, 4 }, Engine.max_tables, base, full.count, true);
    try std.testing.expectEqual(256, leaves.count);
    try std.testing.expectEqual(259, leaves.slot(base + bytes - 1));
    try std.testing.expectError(error.Exhausted, Engine.planTables(&.{}, 255, base, full.count, true));
    for (records, 0..) |*rec, i| rec.* = .{ .address = base + i * page_size, .anonymous = true };
    _ = try Engine.range(records, base, bytes, 0, 0);
    try std.testing.expectError(error.Exhausted, Engine.map(records, 1, 3, .{}));
    records[records.len - 1] = .{};
    try std.testing.expectError(error.Exhausted, Engine.range(records, base, bytes, 0, 0));
    const last = try Engine.map(records, page_size, 3, .{});
    try std.testing.expectEqual(base + bytes - page_size, last.address);
    try std.testing.expectError(error.Exhausted, Engine.map(records[0..16384], bytes, 3, .{}));
}

test "visible serial AF09 admits the denied worker map and enforces its own limit" {
    const records = try std.testing.allocator.alloc(Page, visible_engine_pages);
    defer std.testing.allocator.free(records);
    @memset(records, .{});
    for (records[0..8167], 0..) |*item, i| item.* = .{ .address = base + i * page_size, .flags = 7 | nx, .anonymous = true };
    try std.testing.expectError(error.Exhausted, Arena(8192).map(records[0..8192], 106496, 3, .{}));
    const Engine = Arena(visible_engine_pages);
    const plan = try Engine.map(records, 106496, 3, .{});
    try std.testing.expectEqual(26, plan.count);
    try std.testing.expectEqual(base + 8167 * page_size, plan.address);
    try std.testing.expectEqual(2, (try Engine.planTables(&.{}, Engine.max_tables, plan.address, plan.count, true)).count);
    try std.testing.expectError(error.Exhausted, Engine.map(records, (visible_engine_pages - 8167 + 1) * page_size, 3, .{}));
}

test "deferred fault admission follows current permissions and never grants execution" {
    var page = Page.reserve(base, try flags(3));
    // Downgrade and restore access before first touch. Only non-present
    // user data faults may materialize the reservation.
    for ([_]u64{ 1, 0, 3, 1 }) |prot| {
        try std.testing.expect(page.deferred);
        page.protect(try flags(prot));
        const before = page;
        for (0..64) |code| {
            const expected: ?u64 = switch (prot) {
                1 => if (code == 4) nx | 5 else null,
                3 => if (code == 4 or code == 6) nx | 7 else null,
                else => null,
            };
            try std.testing.expectEqual(expected, page.faultFlags(code));
        }
        try std.testing.expectEqualDeep(before, page);
        try std.testing.expectEqual(@as(u64, 0), page.flags & 1);
    }
    page.anonymous = false;
    try std.testing.expect(page.faultFlags(4) == null);
}

test "nonpresent records block demand zero even after a free slot" {
    const high = base + 3 * page_size;
    const pages = [_]Page{
        .{},
        .{ .address = base, .flags = nx, .anonymous = true },
        Page.reserve(base + page_size, try flags(1)),
    };
    const before = pages;
    for ([_]usize{ base, base + page_size - 1, base + page_size, high - page_size - 1 }) |fault|
        try std.testing.expectError(error.Denied, demandZero(&pages, base, high, fault));
    const available = try demandZero(&pages, base, high, high - 1);
    try std.testing.expectEqual(@as(usize, 0), available.slot);
    try std.testing.expectEqual(high - page_size, available.address);
    try std.testing.expectEqualDeep(before, pages);
}

test "range and mapping plans stay within the caller ledger at equal virtual addresses" {
    const Service = Arena(8192);
    const first = Page.reserve(base, try flags(3));
    const next = Page.reserve(base + page_size, try flags(1));
    // Adjacent owners use the same virtual addresses. One has an immutable
    // page where the other has an anonymous page. Neither may borrow a slot.
    const records = [_]Page{
        first, .{ .address = next.address, .flags = nx | 5 }, .{},
        next,  first,                                         .{},
    };
    const before = records;
    inline for (.{ Arena(3), Service }) |A| {
        const left = records[0..3];
        const right = records[3..6];
        const bytes = page_size + 1;
        try std.testing.expectError(error.Exhausted, A.range(left, base, bytes, 0, 0));
        try std.testing.expectError(error.Denied, A.range(left, base + 2 * page_size, bytes, 0, 0));
        const plan = try A.range(right, base, bytes, 0, 0);
        try std.testing.expectEqual(@as(usize, 1), plan.slot(right, 0));
        try std.testing.expectEqual(@as(usize, 0), plan.slot(right, 1));
        try std.testing.expectError(error.Exhausted, A.map(left, bytes, 3, .{}));
        const free = try A.map(left, page_size, 3, .{});
        try std.testing.expectEqual(base + 2 * page_size, free.address);
        var slots = free.freeSlots(left);
        try std.testing.expectEqual(@as(usize, 2), slots.next().?);
        try std.testing.expectEqual(null, slots.next());
    }
    try std.testing.expectEqualDeep(before, records);
}

test "anonymous coverage rejects duplicates, unaligned records, holes and pins before commit" {
    var pages: [128]Page = @splat(.{});
    for (&pages, 0..) |*p, i| p.* = .{ .address = base + ((i * 37) % 128) * page_size, .anonymous = true, .flags = 7 | nx };
    for ([_]usize{ 7, 8, 9, 63, 64, 65, 128 }) |n| {
        const bytes = n * page_size;
        try std.testing.expectEqual(n, (try range(&pages, base, bytes, 0, 0)).count);
        const saved = pages[0];
        pages[0] = pages[1];
        try std.testing.expectError(error.Exhausted, range(&pages, base, bytes, 0, 0));
        pages[0] = saved;
        pages[0].address += 1;
        try std.testing.expectError(error.Exhausted, range(&pages, base, bytes, 0, 0));
        pages[0] = saved;
        pages[0].anonymous = false;
        const before = pages;
        try std.testing.expectError(error.Exhausted, range(&pages, base, bytes, 0, 0));
        try std.testing.expectError(error.Denied, range(&pages, base, bytes, base + page_size, 0));
        try std.testing.expectError(error.Denied, range(&pages, base, bytes, 0, base + bytes - 4));
        try std.testing.expectEqualDeep(before, pages);
        pages[0] = saved;
    }
}

test "nearby permutation needs every distinct page even with a duplicate before the last slot" {
    var pages: [128]Page = @splat(.{});
    for (pages[0..8], 0..) |*p, i| p.* = .{ .address = base + i * page_size, .anonymous = true };
    std.mem.swap(Page, &pages[3], &pages[4]);
    try std.testing.expectEqual(8, (try range(&pages, base, 8 * page_size, 0, 0)).count);
    const last = pages[7];
    pages[7] = pages[3];
    try std.testing.expectError(error.Exhausted, range(&pages, base, 8 * page_size, 0, 0));
    pages[127] = last;
    try std.testing.expectEqual(8, (try range(&pages, base, 8 * page_size, 0, 0)).count);
}

test "short range validation can wrap the ledger but cannot borrow a missing page" {
    var pages: [128]Page = @splat(.{});
    for ([_]usize{ 2, 3, 7, 8, 63, 64, 65 }) |n| {
        pages = @splat(.{});
        // First record at the end forces the search to revisit earlier slots.
        for (0..n) |i| pages[(127 + i) % pages.len] = Page.reserve(base + i * page_size, try flags(1));
        const bytes = n * page_size - 1;
        try std.testing.expectEqual(n, (try range(&pages, base, bytes, 0, 0)).count);
        const last = pages[n - 2];
        pages[n - 2] = pages[127];
        try std.testing.expectError(error.Exhausted, range(&pages, base, bytes, 0, 0));
        pages[n - 2] = last;
        pages[n - 2].address += 1;
        try std.testing.expectError(error.Exhausted, range(&pages, base, bytes, 0, 0));
        pages[n - 2] = last;
        pages[n - 2].anonymous = false;
        const before = pages;
        try std.testing.expectError(error.Exhausted, range(&pages, base, bytes, 0, 0));
        try std.testing.expectError(error.Denied, range(&pages, base, bytes, 0, last.address));
        try std.testing.expectEqualDeep(before, pages);
    }
}

test "commit hint rechecks ownership and address through fragmentation and clearing" {
    var pages: [128]Page = @splat(.{});
    const order = [_]usize{ 120, 121, 9, 8, 124, 11, 12, 13, 14 };
    for (order, 0..) |slot, i| pages[slot] = .{ .address = base + i * page_size, .anonymous = true };
    pages[122] = .{ .address = base + 2 * page_size };
    pages[123] = .{ .address = base + 30 * page_size, .anonymous = true };
    var run: Default.Run = undefined;
    const plan = try Default.rangeWithRun(&pages, base, order.len * page_size, 0, 0, &run);
    try std.testing.expectEqual(120, run.first);
    var batch = Default.SlotBatch{};
    for (order, 0..) |slot, offset| {
        try std.testing.expectEqual(slot, plan.slotFrom(&pages, offset, std.math.maxInt(usize), &batch));
        try std.testing.expectEqual(slot, run.slot(plan, &pages, offset, &batch));
        pages[slot] = .{};
    }
    try std.testing.expectEqual(base + 2 * page_size, pages[122].address);
    try std.testing.expectEqual(base + 30 * page_size, pages[123].address);
    try std.testing.expectError(error.Exhausted, Default.rangeWithRun(&pages, base, page_size, 0, 0, &run));
}

test "scattered commit walks virtual order across bounded batches and both unmap passes" {
    const A = Arena(256);
    try std.testing.expect(@sizeOf(A.SlotBatch) <= 136);
    try std.testing.expectEqual(@sizeOf(A.SlotBatch), @sizeOf(Arena(2048).SlotBatch));
    var pages: [256]Page = @splat(.{});
    for (0..256) |i| pages[(i * 37 + 19) % 256] = Page.reserve(base + i * page_size, try flags(3));
    const original = pages;
    for ([_]usize{ 4, 8, 64, 65, 66, 129, 132, 200 }) |n| {
        pages = original;
        var run: A.Run = undefined;
        const plan = try A.rangeWithRun(&pages, base, n * page_size, 0, 0, &run);
        var batch = A.SlotBatch{};
        for (0..2) |pass| {
            for (0..n) |offset| {
                const slot = run.slot(plan, &pages, offset, &batch);
                try std.testing.expectEqual((offset * 37 + 19) % 256, slot);
                if (pass == 1) pages[slot] = .{};
            }
        }
        try std.testing.expectEqual(256 - n, A.used(&pages));
        for (n..256) |i| {
            const slot = (i * 37 + 19) % 256;
            try std.testing.expectEqualDeep(original[slot], pages[slot]);
        }
    }
}

test "only a completely ordered preflight can use direct commit indices" {
    var pages: [128]Page = @splat(.{});
    for (pages[64..], 0..) |*p, i| p.* = Page.reserve(base + i * page_size, try flags(3));
    var run: Default.Run = undefined;
    var batch = Default.SlotBatch{};
    for ([_]usize{ 1, 2, 64 }) |n| {
        const plan = try Default.rangeWithRun(&pages, base, n * page_size, 0, 0, &run);
        try std.testing.expect(run.ordered);
        for (0..n) |i| try std.testing.expectEqual(64 + i, run.slot(plan, &pages, i, &batch));
    }
    std.mem.swap(Page, &pages[127], &pages[0]);
    const fragmented = try Default.rangeWithRun(&pages, base, 64 * page_size, 0, 0, &run);
    try std.testing.expect(!run.ordered);
    try std.testing.expectEqual(0, run.slot(fragmented, &pages, 63, &batch));
    _ = try Default.rangeWithRun(&pages, base, page_size, 0, 0, &run);
    try std.testing.expectError(error.Denied, Default.rangeWithRun(&pages, base, page_size, base, 0, &run));
    try std.testing.expect(!run.ordered);
    pages[0].anonymous = false;
    try std.testing.expectError(error.Exhausted, Default.rangeWithRun(&pages, base, 64 * page_size, 0, 0, &run));
    try std.testing.expect(!run.ordered);
}

test "wrapped range checks both sides and falls back after a displaced page" {
    const A = Arena(7);
    var pages: [7]Page = @splat(.{});
    for (0..6) |i| pages[(5 + i) % 7] = Page.reserve(base + i * page_size, try flags(3));
    var run: A.Run = undefined;
    var batch = A.SlotBatch{};
    const plan = try A.rangeWithRun(&pages, base, 6 * page_size, 0, 0, &run);
    try std.testing.expect(!run.ordered);
    for (0..6) |i| try std.testing.expectEqual((5 + i) % 7, run.slot(plan, &pages, i, &batch));
    std.mem.swap(Page, &pages[1], &pages[4]);
    batch = .{};
    const displaced = try A.rangeWithRun(&pages, base, 6 * page_size, 0, 0, &run);
    try std.testing.expectEqual(4, run.slot(displaced, &pages, 3, &batch));
    for ([_]usize{ 6, 0, 4, 3 }) |hole| {
        pages[hole].anonymous = false;
        try std.testing.expectError(error.Exhausted, A.rangeWithRun(&pages, base, 6 * page_size, 0, 0, &run));
        pages[hole].anonymous = true;
    }
}

test "fixed arenas choose the first contiguous hole across shuffled reservations" {
    const Small = Arena(128);
    var pages = [_]Page{.{}} ** Small.page_count;
    pages[0] = .{ .address = base + 66 * page_size };
    pages[127] = Page.reserve(base + 62 * page_size, try flags(3));
    for (0..62) |i| pages[1 + i] = .{ .address = base + (61 - i) * page_size };
    const before = pages;
    const plan = try Small.map(&pages, 3 * page_size, 3, .{});
    try std.testing.expectEqual(base + 63 * page_size, plan.address);
    try std.testing.expectError(error.Exhausted, Small.map(&pages, 3 * page_size, 3, .{ .arena = 65 }));
    try std.testing.expectError(error.Exhausted, Small.map(&pages, 3 * page_size, 3, .{ .fail_after = 2 }));
    try std.testing.expectEqualDeep(before, pages);
}
