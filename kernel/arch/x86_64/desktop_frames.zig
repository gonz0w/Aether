// SPDX-License-Identifier: BSD-2-Clause
// Local desktop frame pool. Each process has a sparse kernel window.
// Each PTE is supervisor-only and records the frame backing a ledger slot.
const std = @import("std");
const roles = @import("desktop_roles.zig");
pub const Frames = struct {
    leaves: []u64 = undefined,
    refs: []u16 = undefined,
    unused: []u32 = undefined,
    recycled: usize = 0,
    next: usize = 0,
    free: usize = 0,
    total: usize = 0,
    duplicates: usize = 0,
    processes: usize = 0,

    // Bind only. Zero-filled storage becomes accessible on native CR3.
    pub fn init(self: *Frames, total: usize, unused: []u32, refs: []u16, leaves: []u64) void {
        std.debug.assert(total > 0 and total <= std.math.maxInt(u32));
        const stride = std.mem.alignForward(usize, total, 512);
        const processes = leaves.len / stride;
        std.debug.assert(unused.len == total and refs.len == total and
            leaves.len % stride == 0 and processes > 0 and processes <= roles.max_processes);
        self.* = .{ .total = total, .free = total, .unused = unused, .refs = refs, .leaves = leaves, .processes = processes };
    }
    pub fn entry(self: *Frames, owner: usize, slot: usize) *u64 {
        std.debug.assert(roles.process(owner) and roles.ordinal(owner) <= self.processes and slot < self.total);
        return &self.leaves[(roles.ordinal(owner) - 1) * (self.leaves.len / self.processes) + slot];
    }
    pub fn claim(self: *Frames, storage: anytype, owner: usize, slot: usize) void {
        const leaf = self.entry(owner, slot);
        std.debug.assert(leaf.* == 0 and self.free > 0);
        const index: usize = if (self.recycled > 0) blk: {
            self.recycled -= 1;
            break :blk self.unused[self.recycled];
        } else blk: {
            self.next += 1;
            break :blk self.next - 1;
        };
        std.debug.assert(self.refs[index] == 0);
        self.refs[index] = 1;
        self.free -= 1;
        leaf.* = storage.frame(index) | 3 | (@as(u64, 1) << 63);
    }
    pub fn frame(self: *Frames, owner: usize, slot: usize) u64 {
        const value = self.entry(owner, slot).*;
        std.debug.assert(value & 1 != 0);
        return value & 0x000f_ffff_ffff_f000;
    }

    pub fn count(self: *Frames, storage: anytype, owner: usize, slot: usize) usize {
        return self.refs[storage.index(self.frame(owner, slot)) catch unreachable];
    }
    pub fn share(self: *Frames, storage: anytype, source: usize, owner: usize, slot: usize) void {
        const index = storage.index(self.frame(source, slot)) catch unreachable;
        const leaf = self.entry(owner, slot);
        const parent = self.entry(source, slot);
        std.debug.assert(self.refs[index] > 0 and self.refs[index] < self.processes and leaf.* == 0);
        self.refs[index] += 1;
        self.duplicates += 1;
        parent.* &= ~@as(u64, 2);
        leaf.* = parent.*;
    }
    // Caller detached the user translation and scrubbed any last reference.
    pub fn release(self: *Frames, storage: anytype, owner: usize, slot: usize) void {
        const index = storage.index(self.frame(owner, slot)) catch unreachable;
        self.entry(owner, slot).* = 0;
        self.refs[index] -= 1;
        if (self.refs[index] != 0) {
            self.duplicates -= 1;
            return;
        }
        self.unused[self.recycled] = @intCast(index);
        self.recycled += 1;
        self.free += 1;
    }
};

test "three shares, split credit, last-reference recycling beyond 160 MiB" {
    const backing = struct {
        fn frame(_: @This(), i: usize) u64 {
            return 0x100000000 + i * 4096;
        }
        fn index(_: @This(), address: u64) !usize {
            return (address - 0x100000000) / 4096;
        }
    }{};
    const n = 45056;
    const allocator = std.testing.allocator;
    const stack = try allocator.alloc(u32, n);
    defer allocator.free(stack);
    const refs = try allocator.alloc(u16, n);
    defer allocator.free(refs);
    const leaves = try allocator.alloc(u64, n * 5);
    defer allocator.free(leaves);
    @memset(refs, 0);
    @memset(leaves, 0);
    var pool = Frames{};
    pool.init(n, stack, refs, leaves);
    for (0..n - 2) |i| pool.claim(backing, 1, i);
    const k = n - 3;
    pool.share(backing, 1, 2, k);
    pool.share(backing, 2, 3, k);
    try std.testing.expectEqual(pool.free, pool.duplicates);
    for (1..4) |owner| try std.testing.expect(pool.entry(owner, k).* & 3 == 1);
    pool.release(backing, 2, k);
    pool.claim(backing, 2, k);
    try std.testing.expect(pool.frame(1, k) != pool.frame(2, k));
    try std.testing.expectEqual(2, pool.count(backing, 3, k));
    pool.release(backing, 1, k);
    pool.release(backing, 2, k);
    pool.release(backing, 3, k);
    try std.testing.expectEqual(0, pool.duplicates);
    for (0..k) |i| pool.release(backing, 1, i);
    for (0..n) |i| pool.claim(backing, 1, i);
    try std.testing.expectEqual(0, pool.free);
    for (refs) |r| try std.testing.expectEqual(1, r);
}

test "runtime process aliases skip the supervisor through final channel slot" {
    const backing = struct {
        fn frame(_: @This(), i: usize) u64 {
            return 0x100000 + i * 4096;
        }
        fn index(_: @This(), address: u64) !usize {
            return (address - 0x100000) / 4096;
        }
    }{};
    var unused: [8]u32 = undefined;
    var refs: [8]u16 = @splat(0);
    const leaves = try std.testing.allocator.alloc(u64, roles.max_processes * 512);
    defer std.testing.allocator.free(leaves);
    @memset(leaves, 0);
    var pool = Frames{};
    pool.init(8, &unused, &refs, leaves);
    try std.testing.expectEqual(roles.max_processes, pool.processes);
    pool.claim(backing, 1, 0);
    for (1..roles.domain_count) |slot| {
        if (!roles.process(slot) or slot == 1) continue;
        pool.share(backing, 1, slot, 0);
    }
    try std.testing.expectEqual(roles.max_processes, pool.count(backing, 127, 0));
    try std.testing.expectEqual(@intFromPtr(pool.entry(5, 0)) + 512 * 8, @intFromPtr(pool.entry(7, 0)));
    try std.testing.expectEqual(@intFromPtr(pool.entry(7, 0)) + 512 * 8, @intFromPtr(pool.entry(8, 0)));
    for (1..roles.domain_count) |slot| {
        if (roles.process(slot)) pool.release(backing, slot, 0);
    }
    try std.testing.expectEqual(8, pool.free);
    try std.testing.expectEqual(0, pool.duplicates);
}
