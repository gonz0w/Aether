// SPDX-License-Identifier: BSD-2-Clause
// Local desktop frame pool. Each process has a sparse kernel window.
// Its PTE is the only alias and records the frame backing a ledger slot.
const std = @import("std");
const geometry = @import("backing_geometry.zig");
const roles = @import("native_fs_roles.zig");
const Table = [512]u64;
pub const first = 8192;
pub const capacity = roles.desktop_pages;
const tables = (capacity + 511) / 512;

pub fn alias(owner: usize) usize {
    std.debug.assert(roles.process(owner));
    return geometry.base + geometry.bytes + (owner - 1) * tables * 512 * geometry.page;
}

pub const Frames = struct {
    leaves: [roles.process_count][tables]Table align(4096) = @splat(@splat(@splat(0))),
    unused: [capacity]u16 = undefined,
    free: usize = 0,

    pub fn init(self: *Frames) void {
        std.debug.assert(self.free == 0);
        for (&self.unused, 0..) |*slot, i| slot.* = @intCast(first + capacity - 1 - i);
        self.free = capacity;
    }

    pub fn entry(self: *Frames, owner: usize, slot: usize) *u64 {
        std.debug.assert(roles.process(owner) and slot < capacity);
        return &self.leaves[owner - 1][slot / 512][slot % 512];
    }

    pub fn claim(self: *Frames, plan: geometry.Plan, owner: usize, slot: usize) void {
        const pte = self.entry(owner, slot);
        std.debug.assert(pte.* == 0 and self.free > 0);
        self.free -= 1;
        pte.* = (plan.frame(self.unused[self.free]) catch unreachable) | 3 | (@as(u64, 1) << 63);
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
        std.debug.assert(index >= first and index < first + capacity and self.free < capacity);
        self.entry(owner, slot).* = 0;
        self.unused[self.free] = @intCast(index);
        self.free += 1;
    }
};

test "desktop can consume all frames and return one to a different application" {
    const plan = try geometry.Plan.init(0x100000, geometry.bytes, 0xffff800000100000);
    const pool = try std.testing.allocator.create(Frames);
    defer std.testing.allocator.destroy(pool);
    pool.* = .{};
    pool.init();
    try std.testing.expect(alias(1) + capacity * 4096 <= alias(2));
    for (0..capacity) |i| {
        pool.claim(plan, 1, i);
        try std.testing.expectEqual(try plan.frame(first + i), pool.frame(1, i));
    }
    try std.testing.expectEqual(0, pool.free);
    const moved = pool.frame(1, 150);
    pool.release(plan, 1, 150);
    pool.claim(plan, 2, 6);
    try std.testing.expectEqual(moved, pool.frame(2, 6));
    try std.testing.expectEqual(0, pool.entry(1, 150).*);
    pool.release(plan, 2, 6);
    for (0..capacity) |i| if (i != 150) pool.release(plan, 1, i);
    try std.testing.expectEqual(capacity, pool.free);
}
