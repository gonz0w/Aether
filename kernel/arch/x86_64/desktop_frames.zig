// SPDX-License-Identifier: BSD-2-Clause
// Local desktop frame pool. Each process has a sparse kernel window.
// Its PTE is the only alias and records the frame backing a ledger slot.
const std = @import("std");
const geometry = @import("backing_geometry.zig");
const roles = @import("native_fs_roles.zig");
const Table = [512]u64;
pub const first = 8192;
pub const initial = geometry.pages - first - 128;
pub const capacity = roles.desktop_pages;
const tables = (capacity + 511) / 512;
comptime {
    if (geometry.leaves + roles.process_count * tables > 512 or
        first + capacity + 128 > std.math.maxInt(u16))
        @compileError("desktop frame window exceeds mapping or index capacity");
}

pub fn alias(owner: usize) usize {
    std.debug.assert(roles.process(owner));
    return geometry.base + geometry.bytes + (owner - 1) * tables * 512 * geometry.page;
}

pub const Frames = struct {
    leaves: [roles.process_count][tables]Table align(4096) = @splat(@splat(@splat(0))),
    unused: [capacity]u16 = undefined,
    free: usize = 0,
    total: usize = 0,

    pub fn init(self: *Frames, total: usize) void {
        std.debug.assert(self.free == 0 and self.total == 0 and total >= initial and total <= capacity);
        for (self.unused[0..total], 0..) |*slot, i| {
            const ordinal = total - 1 - i;
            // Leave the original supervisor reservation at its fixed location.
            slot.* = @intCast(first + ordinal + (if (ordinal >= initial) @as(usize, 128) else 0));
        }
        self.total = total;
        self.free = total;
    }

    pub fn entry(self: *Frames, owner: usize, slot: usize) *u64 {
        std.debug.assert(roles.process(owner) and slot < capacity);
        return &self.leaves[owner - 1][slot / 512][slot % 512];
    }

    pub fn claim(self: *Frames, plan: geometry.Plan, owner: usize, slot: usize) void {
        const pte = self.entry(owner, slot);
        std.debug.assert(pte.* == 0 and self.free > 0);
        self.free -= 1;
        const physical = plan.physical + @as(u64, self.unused[self.free]) * geometry.page;
        std.debug.assert(physical < 1 << 32);
        pte.* = physical | 3 | (@as(u64, 1) << 63);
    }

    pub fn frame(self: *Frames, owner: usize, slot: usize) u64 {
        const value = self.entry(owner, slot).*;
        std.debug.assert(value & 1 != 0);
        return value & 0x000f_ffff_ffff_f000;
    }

    // User translation detached and page scrubbed. The caller invalidates
    // the local alias before any allocation or dispatch can intervene.
    pub fn release(self: *Frames, plan: geometry.Plan, owner: usize, slot: usize) void {
        const index = (self.frame(owner, slot) - plan.physical) / geometry.page;
        std.debug.assert(self.free < self.total and
            ((index >= first and index < first + initial) or
                (index >= geometry.pages and index < geometry.pages + self.total - initial)));
        self.entry(owner, slot).* = 0;
        self.unused[self.free] = @intCast(index);
        self.free += 1;
    }
};

test "desktop consumes its RAM-sized pool and returns frames across applications" {
    const plan = try geometry.Plan.init(0x100000, geometry.bytes, 0xffff800000100000);
    const pool = try std.testing.allocator.create(Frames);
    defer std.testing.allocator.destroy(pool);
    try std.testing.expect(alias(1) + capacity * 4096 <= alias(2));
    for ([_]usize{ initial, initial + 1, capacity }) |total| {
        pool.* = .{};
        pool.init(total);
        try std.testing.expectEqual(total, pool.total);
        for (0..total) |i| {
            pool.claim(plan, 1, i);
            const expected = first + i + (if (i >= initial) @as(usize, 128) else 0);
            try std.testing.expectEqual(plan.physical + expected * geometry.page, pool.frame(1, i));
            try std.testing.expect(pool.entry(1, i).* & 3 == 3);
            try std.testing.expect(pool.entry(1, i).* & (@as(u64, 1) << 63) != 0);
        }
        try std.testing.expectEqual(0, pool.free);
        const moved = pool.frame(1, total - 1);
        pool.release(plan, 1, total - 1);
        pool.claim(plan, 2, 6);
        try std.testing.expectEqual(moved, pool.frame(2, 6));
        try std.testing.expectEqual(0, pool.entry(1, total - 1).*);
        try std.testing.expectEqual(0, pool.free);
        pool.release(plan, 2, 6);
        for (0..total - 1) |i| pool.release(plan, 1, i);
        try std.testing.expectEqual(total, pool.free);
        for (&pool.leaves) |window| for (window) |table| for (table) |pte|
            try std.testing.expectEqual(0, pte);
    }
}
