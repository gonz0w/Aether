// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const geometry = @import("backing_geometry.zig");
const Table = [512]u64;
const nx: u64 = 1 << 63;
const kernel_base: u64 = 0xffffffff80000000;
extern const kernel_end: u8;

pub const Partition = struct {
    first: usize,
    count: usize,
    pub fn init(owner: usize, owners: usize, quota: usize) geometry.Error!Partition {
        if (owners != 4 or owner >= owners or (quota != 128 and quota != 2048) or
            owners * quota > geometry.pages) return error.Invalid;
        return .{ .first = owner * quota, .count = quota };
    }
    pub fn service(owner: usize, owners: usize) geometry.Error!Partition {
        if (owners != 4 or owner >= owners) return error.Invalid;
        return if (owner == 0) .{ .first = 0, .count = 8192 } else .{ .first = 8192 + (owner - 1) * 128, .count = 128 };
    }
    // Explicit selection; service() continues to reject anything but four owners.
    pub fn filesystemSession(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_fs_roles.zig");
        if (owners != roles.domain_count) return error.Invalid;
        return .{ .first = roles.firstPage(owner) catch return error.Invalid, .count = roles.pages(owner) catch return error.Invalid };
    }
    pub fn filesystemApplication(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_fs_roles.zig");
        if (owners != roles.domain_count) return error.Invalid;
        return .{ .first = roles.applicationFirstPage(owner) catch return error.Invalid, .count = roles.applicationPages(owner) catch return error.Invalid };
    }
    pub fn filesystemDesktop(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_fs_roles.zig");
        if (owners != roles.domain_count or owner >= owners) return error.Invalid;
        if (owner == roles.engine_slot) return filesystemSession(owner, owners);
        if (owner == roles.owner_slot) return .{ .first = geometry.pages - 128, .count = 128 };
        // No private physical extent. Applications have sparse aliases.
        return .{ .first = 0, .count = 0 };
    }
    pub fn filesystemPackageMawk(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_fs_roles.zig");
        if (owners != roles.domain_count) return error.Invalid;
        return .{ .first = roles.applicationFirstPage(owner) catch return error.Invalid, .count = roles.mawkApplicationPages(owner) catch return error.Invalid };
    }
    pub fn filesystemPackageImport(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_import_roles.zig");
        if (owners != roles.domain_count) return error.Invalid;
        return .{ .first = roles.applicationFirstPage(owner) catch return error.Invalid, .count = roles.mawkApplicationPages(owner) catch return error.Invalid };
    }
    pub fn visibleSerial(owner: usize, owners: usize) geometry.Error!Partition {
        const original = try filesystemPackageImport(owner, owners);
        const extra = @import("../../native_memory.zig").visible_engine_pages - 8192;
        return if (owner == 0)
            .{ .first = 0, .count = original.count + extra }
        else
            .{ .first = original.first + extra, .count = original.count };
    }
    // The compiler uses only the remaining tail of the existing visible pool.
    // Actual code, reference and cache mappings are checked against this count.
    pub fn visibleDevelopmentCc(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_import_roles.zig");
        const selected = try visibleSerial(owner, owners);
        if (owner != roles.owner_slot) return selected;
        const available = geometry.visible_bytes / geometry.page - selected.first;
        return .{ .first = selected.first, .count = @min(available, roles.cc_owner_pages) };
    }
    pub fn filesystemDevelopmentMake(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_import_roles.zig");
        if (owners != roles.domain_count) return error.Invalid;
        const selected = try filesystemPackageImport(owner, owners);
        return .{ .first = selected.first, .count = if (owner == roles.owner_slot) roles.make_owner_pages else selected.count };
    }
    pub fn filesystemDevelopmentCc(owner: usize, owners: usize) geometry.Error!Partition {
        const roles = @import("native_import_roles.zig");
        const selected = try filesystemDevelopmentMake(owner, owners);
        return .{ .first = selected.first, .count = if (owner == roles.owner_slot) roles.cc_owner_pages else selected.count };
    }
    pub fn frame(p: Partition, plan: geometry.Plan, index: usize) geometry.Error!u64 {
        if (index >= p.count) return error.Invalid;
        return plan.frame(p.first + index);
    }
    pub fn alias(p: Partition) usize {
        return geometry.base + p.first * geometry.page;
    }
};

// One kernel-instance-owned table object. The isolated BSP lab and private
// native binding use separate instances; no allocator or global cap table.
pub const Pool = PoolFor(false);
pub fn PoolFor(comptime visible_serial: bool) type {
    const count = if (visible_serial) geometry.visible_bytes / geometry.page else geometry.pages;
    return struct {
        const Self = @This();
        pdpt: Table align(4096) = @splat(0),
        pd: Table align(4096) = @splat(0),
        pts: [count / 512]Table align(4096) = @splat(@splat(0)),
        plan: geometry.Plan = undefined,
        ready: bool = false,

        pub fn initialize(pool: *Self, plan: geometry.Plan, pbase: u64) void {
            std.debug.assert(plan.page_count == count);
            pool.initializeTables(pbase);
            pool.plan = plan;
            for (0..count) |i| pool.pts[i / 512][i % 512] = (plan.frame(i) catch unreachable) | 3 | nx;
        }
        pub fn initializeTables(pool: *Self, pbase: u64) void {
            std.debug.assert(!pool.ready);
            pool.pdpt[0] = imageFrame(&pool.pd, pbase) | 3;
            for (&pool.pts, 0..) |*pt, i| pool.pd[i] = imageFrame(pt, pbase) | 3;
            pool.ready = true;
        }
        pub fn attach(pool: *const Self, root: *Table, pbase: u64) void {
            std.debug.assert(pool.ready);
            const value = imageFrame(&pool.pdpt, pbase) | 3;
            const previous = root[geometry.base >> 39 & 511];
            std.debug.assert(previous == 0 or previous & ~@as(u64, 1 << 5) == value);
            root[geometry.base >> 39 & 511] = value;
        }
        pub fn entry(pool: *const Self, index: usize) u64 {
            std.debug.assert(pool.ready and index < count);
            return pool.pts[index / 512][index % 512];
        }
        // Caller owns the reference/mapping transition and required TLB flush.
        pub fn writable(pool: *Self, index: usize, enabled: bool) void {
            std.debug.assert(pool.ready and index < count);
            pool.pts[index / 512][index % 512] = (pool.entry(index) & 0x000f_ffff_ffff_f000) |
                (if (enabled) @as(u64, 3) else 1) | nx;
        }
    };
}

fn imageFrame(pointer: anytype, pbase: u64) u64 {
    const address = @intFromPtr(pointer);
    // Host table pages have aligned addresses but no kernel linker symbols.
    if (@import("builtin").is_test) return address;
    std.debug.assert(address >= kernel_base and address < @intFromPtr(&kernel_end));
    return pbase + (address - kernel_base);
}

test "partitions stay disjoint at existing quotas and never expose retained tail" {
    const plan = try geometry.Plan.init(0x123000, geometry.bytes, 0xffff800000123000);
    for ([_]usize{ 128, 2048 }) |quota| {
        for (0..4) |owner| {
            const p = try Partition.init(owner, 4, quota);
            try std.testing.expectEqual(owner * quota, p.first);
            try std.testing.expectEqual(quota, p.count);
            try std.testing.expectEqual(@as(u64, 0x123000) + owner * quota * 4096, try p.frame(plan, 0));
            try std.testing.expectEqual(geometry.base + owner * quota * 4096, p.alias());
            _ = try p.frame(plan, quota - 1);
            try std.testing.expectError(error.Invalid, p.frame(plan, quota));
            if (owner != 0) {
                const previous = try Partition.init(owner - 1, 4, quota);
                try std.testing.expectEqual(try previous.frame(plan, quota - 1) + 4096, try p.frame(plan, 0));
            }
        }
    }
    for ([_][3]usize{ .{ 0, 0, 128 }, .{ 4, 4, 128 }, .{ 0, 7, 128 }, .{ 0, 4, 0 }, .{ 0, 4, 16384 } }) |args|
        try std.testing.expectError(error.Invalid, Partition.init(args[0], args[1], args[2]));
}

test "one service partition leaves three small disjoint owners and retained tail" {
    const plan = try geometry.Plan.init(0x123000, geometry.bytes, 0xffff800000123000);
    var stop: usize = 0;
    for (0..4) |owner| {
        const p = try Partition.service(owner, 4);
        try std.testing.expectEqual(stop, p.first);
        try std.testing.expectEqual(@as(usize, if (owner == 0) 8192 else 128), p.count);
        try std.testing.expectEqual(plan.physical + stop * 4096, try p.frame(plan, 0));
        try std.testing.expectError(error.Invalid, p.frame(plan, p.count));
        stop += p.count;
    }
    try std.testing.expect(stop < geometry.pages);
    try std.testing.expectError(error.Invalid, Partition.service(4, 4));
    try std.testing.expectError(error.Invalid, Partition.service(0, 6));
}

test "filesystem SESSION partitions expose exactly 35 MiB without changing old quotas" {
    const plan = try geometry.Plan.init(0x123000, geometry.bytes, 0xffff800000123000);
    var stop: usize = 0;
    for (0..7) |owner| {
        const p = try Partition.filesystemSession(owner, 7);
        try std.testing.expectEqual(stop, p.first);
        try std.testing.expectEqual(@as(usize, if (owner == 0) 8192 else 128), p.count);
        try std.testing.expectEqual(plan.physical + stop * 4096, try p.frame(plan, 0));
        try std.testing.expectEqual(geometry.base + stop * 4096, p.alias());
        try std.testing.expectEqual(plan.physical + (stop + p.count - 1) * 4096, try p.frame(plan, p.count - 1));
        try std.testing.expectError(error.Invalid, p.frame(plan, p.count));
        stop += p.count;
    }
    try std.testing.expectEqual(@as(usize, 8960), stop);
    try std.testing.expect(stop < geometry.pages);
    try std.testing.expectError(error.Invalid, Partition.filesystemSession(7, 7));
    try std.testing.expectError(error.Invalid, Partition.filesystemSession(0, 4));
    try std.testing.expectError(error.Invalid, Partition.service(0, 7));
    try std.testing.expectError(error.Invalid, Partition.init(0, 7, 128));
}

test "selected application partitions cannot borrow engine owner or ungranted tail" {
    const plan = try geometry.Plan.init(0x123000, geometry.bytes, 0xffff800000123000);
    var stop: usize = 0;
    for (0..7) |owner| {
        const p = try Partition.filesystemApplication(owner, 7);
        try std.testing.expectEqual(stop, p.first);
        try std.testing.expectEqual(plan.physical + stop * 4096, try p.frame(plan, 0));
        try std.testing.expectEqual(plan.physical + (stop + p.count - 1) * 4096, try p.frame(plan, p.count - 1));
        try std.testing.expectError(error.Invalid, p.frame(plan, p.count));
        try std.testing.expectEqual(geometry.base + stop * 4096, p.alias());
        stop += p.count;
    }
    try std.testing.expectEqual(@as(usize, 11520), stop);
    try std.testing.expectEqual(@as(usize, 4864), geometry.pages - stop);
    try std.testing.expectError(error.Invalid, Partition.filesystemApplication(7, 7));
    try std.testing.expectError(error.Invalid, Partition.filesystemApplication(0, 4));
    try std.testing.expectError(error.Invalid, Partition.service(0, 7));
    try std.testing.expectError(error.Invalid, Partition.init(0, 7, 640));
}
test "mawk partitions extend only slot six without enlarging the reserved pool" {
    const plan = try geometry.Plan.init(0x123000, geometry.bytes, 0xffff800000123000);
    var stop: usize = 0;
    for (0..7) |owner| {
        const old = try Partition.filesystemApplication(owner, 7);
        const selected = try Partition.filesystemPackageMawk(owner, 7);
        try std.testing.expectEqual(old.first, selected.first);
        try std.testing.expectEqual(stop, selected.first);
        try std.testing.expectEqual(@as(usize, if (owner == 6) 192 else old.count), selected.count);
        try std.testing.expectEqual(plan.physical + stop * 4096, try selected.frame(plan, 0));
        try std.testing.expectError(error.Invalid, selected.frame(plan, selected.count));
        stop += selected.count;
    }
    try std.testing.expectEqual(@as(usize, 11584), stop);
    try std.testing.expectEqual(@as(usize, 4800), geometry.pages - stop);
    try std.testing.expectError(error.Invalid, Partition.filesystemPackageMawk(7, 7));
    try std.testing.expectError(error.Invalid, Partition.filesystemPackageMawk(0, 4));
}

test "import Owner backing ends at 208 pages inside the existing pool" {
    const plan = try geometry.Plan.init(0x123000, geometry.bytes, 0xffff800000123000);
    var stop: usize = 0;
    for (0..11) |owner| {
        const selected = try Partition.filesystemPackageImport(owner, 11);
        try std.testing.expectEqual(stop, selected.first);
        try std.testing.expectEqual(@as(usize, if (owner == 0) 8192 else if (owner == 10) 208 else 640), selected.count);
        try std.testing.expectEqual(plan.physical + stop * 4096, try selected.frame(plan, 0));
        try std.testing.expectError(error.Invalid, selected.frame(plan, selected.count));
        stop += selected.count;
    }
    try std.testing.expectEqual(@as(usize, 14160), stop);
    try std.testing.expectEqual(@as(usize, 2224), geometry.pages - stop);
    try std.testing.expectError(error.Invalid, Partition.filesystemPackageImport(11, 11));
    try std.testing.expectError(error.Invalid, Partition.filesystemPackageImport(0, 7));
    try std.testing.expectError(error.Invalid, Partition.filesystemPackageMawk(0, 11));
}

test "Make development partition is distinct from the old import Owner" {
    var stop: usize = 0;
    for (0..11) |owner| {
        const selected = try Partition.filesystemDevelopmentMake(owner, 11);
        try std.testing.expectEqual(stop, selected.first);
        try std.testing.expectEqual(@as(usize, if (owner == 0) 8192 else if (owner == 10) 320 else 640), selected.count);
        stop += selected.count;
    }
    try std.testing.expectEqual(@as(usize, 14272), stop);
    try std.testing.expectError(error.Invalid, Partition.filesystemDevelopmentMake(11, 11));
    try std.testing.expectError(error.Invalid, Partition.filesystemDevelopmentMake(0, 7));
}

test "compiler partition extends only the selected Owner within the fixed pool" {
    var stop: usize = 0;
    for (0..11) |owner| {
        const selected = try Partition.filesystemDevelopmentCc(owner, 11);
        const make = try Partition.filesystemDevelopmentMake(owner, 11);
        try std.testing.expectEqual(stop, selected.first);
        try std.testing.expectEqual(make.first, selected.first);
        try std.testing.expectEqual(@as(usize, if (owner == 0) 8192 else if (owner == 10) 392 else 640), selected.count);
        if (owner != 10) try std.testing.expectEqual(make.count, selected.count);
        stop += selected.count;
    }
    try std.testing.expectEqual(@as(usize, 14344), stop);
    try std.testing.expect(stop <= geometry.pages);
    try std.testing.expectError(error.Invalid, Partition.filesystemDevelopmentCc(11, 11));
    try std.testing.expectError(error.Invalid, Partition.filesystemDevelopmentCc(0, 7));
}

test "desktop reserves only service partitions alongside the shared pool" {
    const engine = try Partition.filesystemDesktop(0, 7);
    const owner = try Partition.filesystemDesktop(6, 7);
    try std.testing.expectEqual(8192, engine.first + engine.count);
    try std.testing.expectEqual(geometry.pages - 128, owner.first);
    try std.testing.expectEqual(geometry.pages, owner.first + owner.count);
    for (1..6) |slot| try std.testing.expectEqual(0, (try Partition.filesystemDesktop(slot, 7)).count);
    try std.testing.expectError(error.Invalid, Partition.filesystemDesktop(7, 7));
    try std.testing.expectError(error.Invalid, Partition.filesystemDesktop(1, 11));
}

test "visible serial partitions have exclusive aliases through the owner tail" {
    const roles = @import("native_import_roles.zig");
    const plan = try geometry.Plan.visible(0x200000, 0xffff800000200000);
    const physical_end = plan.physical + geometry.visible_bytes;
    try std.testing.expectError(error.Invalid, geometry.Plan.visible(0x200000, geometry.base + geometry.bytes));
    try std.testing.expectError(error.Invalid, geometry.Plan.visible((1 << 32) - geometry.bytes, 0xffff800000200000));
    try std.testing.expectError(error.Invalid, Partition.visibleSerial(roles.domain_count, roles.domain_count));
    var next: usize = 0;
    for (0..roles.domain_count) |slot| {
        const part = try Partition.visibleSerial(slot, roles.domain_count);
        const original = try Partition.filesystemPackageImport(slot, roles.domain_count);
        try std.testing.expectEqual(next, part.first);
        try std.testing.expectEqual(if (slot == 0) @as(usize, 16384) else original.count, part.count);
        try std.testing.expectEqual(geometry.base + next * geometry.page, part.alias());
        try std.testing.expect((try part.frame(plan, part.count - 1)) < physical_end);
        try std.testing.expectError(error.Invalid, part.frame(plan, part.count));
        next += part.count;
    }
    try std.testing.expectEqual(176, plan.page_count - next);
    try std.testing.expectError(error.Invalid, plan.frame(plan.page_count));
}

test "visible compiler owner consumes only the existing pool tail" {
    const roles = @import("native_import_roles.zig");
    const plan = try geometry.Plan.visible(0x200000, 0xffff800000200000);
    try std.testing.expectError(error.Invalid, Partition.visibleDevelopmentCc(roles.domain_count, roles.domain_count));
    var next: usize = 0;
    for (0..roles.domain_count) |slot| {
        const selected = try Partition.visibleDevelopmentCc(slot, roles.domain_count);
        try std.testing.expectEqual(next, selected.first);
        try std.testing.expectEqual(geometry.base + next * geometry.page, selected.alias());
        _ = try selected.frame(plan, selected.count - 1);
        try std.testing.expectError(error.Invalid, selected.frame(plan, selected.count));
        if (slot != roles.owner_slot)
            try std.testing.expectEqualDeep(try Partition.visibleSerial(slot, roles.domain_count), selected)
        else {
            try std.testing.expectEqual(@as(usize, 384), selected.count);
            try std.testing.expect(selected.count < roles.cc_owner_pages);
        }
        next += selected.count;
    }
    try std.testing.expectEqual(plan.page_count, next);
    try std.testing.expectError(error.Invalid, plan.frame(next));
}
