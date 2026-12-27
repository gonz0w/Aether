// SPDX-License-Identifier: BSD-2-Clause
// Desktop application threads use resident anonymous stacks and TLS. The
// caller reserves an inaccessible page immediately below the stack.
const std = @import("std");
const memory = @import("../../native_memory.zig");
const execution = @import("native_execution.zig");
const Plan = memory.Arena(8192).Plan;
const page = memory.page_size;

pub const admissions = 65536;

// This preflight is read-only. Refuse before touching the descriptor, stack,
// clear-TID words or creator state when all contexts or IDs are consumed.
pub fn available(children: []const execution.Child, issued: u32) ?usize {
    if (issued >= admissions) return null;
    for (children, 0..) |child, i| if (!child.used) return i;
    return null;
}
pub fn id(slot: usize, generation: u64, ordinal: u32) u32 {
    std.debug.assert(slot < 128 and generation > 0 and generation < 128 and ordinal < admissions);
    return 0x40000000 | (@as(u32, @intCast(generation)) << 23) | (@as(u32, @intCast(slot)) << 16) | ordinal;
}

// The caller checks descriptor geometry before obtaining this bounded plan.
// The kernel ledger has one record per address. Count coverage before any
// stack, clear-TID or scheduling effect.
pub fn range(pages: []const memory.Page, start: usize, bytes: usize, stack: bool) memory.Error!Plan {
    if (start < memory.base or start % page != 0 or bytes == 0 or bytes % page != 0 or
        bytes > std.math.maxInt(usize) - start or (stack and start == memory.base)) return error.Invalid;
    var guard = !stack;
    var covered: usize = 0;
    for (pages) |p| {
        if (!p.anonymous) continue;
        if (stack and p.address == start - page and p.flags == memory.nx) guard = true;
        if (p.address < start or p.address >= start + bytes) continue;
        if (p.deferred or p.flags != memory.nx | 7) return error.Denied;
        covered += 1;
    }
    if (!guard or covered != bytes / page) return error.Denied;
    return .{ .address = start, .count = covered };
}

pub fn pinned(children: []const execution.Child, plan: Plan) bool {
    const length = plan.count * page;
    for (children) |*c| {
        if (!c.running) continue;
        const e = &c.execution;
        plan.checkPins(e.fs, e.clear_tid) catch return true;
        if (execution.overlaps(plan.address, length, c.stack - page, c.stack_bytes + page) or
            execution.overlaps(plan.address, length, e.tls_base, e.tls_bytes) or
            (e.wait.address != 0 and execution.overlaps(plan.address, length, e.wait.address, 4))) return true;
    }
    return false;
}

test "stack needs a mapped guard, writable resident pages and intact coverage" {
    const a = memory.base;
    var pages = [_]memory.Page{ memory.Page.reserve(a, memory.nx), .{ .address = a + page, .anonymous = true, .flags = memory.nx | 7 }, .{ .address = a + page * 2, .anonymous = true, .flags = memory.nx | 7 } };
    _ = try range(&pages, a + page, 2 * page, true);
    try std.testing.expectError(error.Denied, range(pages[1..], a + page, page, true));
    try std.testing.expectError(error.Denied, range(&pages, a + page, 3 * page, true));
    pages[0].protect(memory.nx | 5);
    try std.testing.expectError(error.Denied, range(&pages, a + page, page, true));
    pages[1] = memory.Page.reserve(a + page, memory.nx | 7);
    try std.testing.expectError(error.Denied, range(&pages, a + page, page, false));
}
test "live contexts pin guard, stack, TLS, wait and clear-TID until stopped" {
    const a = memory.base;
    var c = execution.Child{ .running = true, .stack = a + page, .stack_bytes = 2 * page };
    c.execution.tls_base = a + 3 * page;
    c.execution.tls_bytes = page;
    c.execution.clear_tid = a + 4 * page;
    c.execution.wait.address = a + 5 * page;
    for (0..6) |i| try std.testing.expect(pinned(&.{c}, .{ .address = a + i * page, .count = 1 }));
    c.running = false;
    try std.testing.expect(!pinned(&.{c}, .{ .address = a, .count = 6 }));
    try std.testing.expect(id(7, 1, 0) != id(7, 2, 0) and id(127, 15, 65535) != id(7, 15, 65535));
}

test "full application worker admission refuses the excess without changing live contexts" {
    const roles = @import("desktop_roles.zig");
    var children: [roles.workers_per_process]execution.Child = @splat(.{});
    const peer = execution.Child{ .used = true, .running = true, .id = id(127, 1, 0), .stack = memory.base + 4096, .stack_bytes = 4096 };
    for (&children, 0..) |*child, ordinal| {
        try std.testing.expectEqual(ordinal, available(&children, @intCast(ordinal)).?);
        child.* = peer;
        child.id = id(7, 1, @intCast(ordinal));
        child.execution.frame.rax = ordinal + 1;
    }
    const full = children;
    try std.testing.expectEqual(null, available(&children, roles.workers_per_process));
    try std.testing.expectEqualDeep(full, children);
    try std.testing.expectEqual(@as(usize, 4096), peer.stack_bytes);
    children[0].running = false;
    try std.testing.expectEqual(null, available(&children, roles.workers_per_process));
    try std.testing.expectEqual(@as(i64, 0), children[0].retire(children[0].id));
    try std.testing.expectEqual(@as(usize, 0), available(&children, roles.workers_per_process).?);
    try std.testing.expectEqual(null, available(&children, admissions));
    try std.testing.expectEqual(@as(usize, 0), available(&children, admissions - 1).?);
    try std.testing.expect(id(127, 127, admissions - 1) != peer.id);
}
