// SPDX-License-Identifier: BSD-2-Clause
// One mapping, charged before any application frame can be handed out.
// Each process has disjoint ledgers, anonymous leaf tables and high PDs.
const std = @import("std");
const memory = @import("../../native_memory.zig");
const ds = @import("desktop_storage.zig");
const roles = @import("native_fs_roles.zig");
const Frames = @import("desktop_frames.zig").Frames;
const page = 4096;
const gib = 1 << 30;
const Table = [512]u64;

const Layout = struct {
    total: usize,
    records: usize,
    leaves: usize,
    tables: usize,
    directories: usize,
    stride: usize,

    fn init(n: usize) Layout {
        // The checked scatter planner accepts physical addresses below 2^52.
        std.debug.assert(n <= 1 << 40);
        const records = std.mem.alignForward(usize, n * (@sizeOf(u32) + @sizeOf(u16)), page);
        const leaves = std.mem.alignForward(usize, n * @sizeOf(memory.Page), page);
        const tables = (n + 511) / 512;
        const directories = (memory.base + n * page - 1) / gib;
        return .{ .total = n, .records = records, .leaves = leaves, .tables = tables, .directories = directories, .stride = leaves + (tables + directories) * page };
    }
    fn start(self: Layout, owner: usize) usize {
        std.debug.assert(roles.process(owner));
        return ds.metadata_base + self.records + (owner - 1) * self.stride;
    }
};

pub fn bytesFor(n: usize) usize {
    const l = Layout.init(n);
    return l.records + roles.process_count * l.stride;
}
pub fn bind(pool: *Frames, storage: *const ds.Storage) void {
    const n = storage.layout.total;
    const unused: [*]u32 = @ptrFromInt(ds.metadata_base);
    const refs: [*]u16 = @ptrFromInt(ds.metadata_base + n * @sizeOf(u32));
    pool.init(n, unused[0..n], refs[0..n], storage.leaves());
}
pub fn ledger(n: usize, owner: usize) []memory.Page {
    const records: [*]memory.Page = @ptrFromInt(Layout.init(n).start(owner));
    return records[0..n];
}
pub fn leaf(n: usize, owner: usize, address: usize) *u64 {
    const l = Layout.init(n);
    const entries: [*]u64 = @ptrFromInt(l.start(owner) + l.leaves);
    const index = (address - memory.base) / page;
    std.debug.assert(index < n);
    return &entries[index];
}
pub fn attach(storage: *const ds.Storage, owner: usize, address: usize, pdpt: *Table, low: *Table) void {
    const l = Layout.init(storage.layout.total);
    const start = l.start(owner) + l.leaves;
    const top = address / gib;
    const directory = if (top == 0) low else blk: {
        std.debug.assert(top <= l.directories and top < pdpt.len);
        const high = start + (l.tables + top - 1) * page;
        pdpt[top] = storage.metadataFrame(high) | 7;
        break :blk @as(*Table, @ptrFromInt(high));
    };
    const table = (address - memory.base) / memory.leaf_span;
    std.debug.assert(table < l.tables);
    directory[address / memory.leaf_span % 512] = storage.metadataFrame(start + table * page) | 7;
}

test "anonymous leaves and upper directories never overlap another ledger" {
    for ([_]usize{ 1, 45500, 196608, 196609, 1048576 }) |n| {
        const layout = Layout.init(n);
        try std.testing.expectEqual((memory.base + n * page - 1) / gib, layout.directories);
        for (1..roles.process_count + 1) |owner| {
            const start = @intFromPtr(ledger(n, owner).ptr);
            const first = @intFromPtr(leaf(n, owner, memory.base));
            const last = @intFromPtr(leaf(n, owner, memory.base + (n - 1) * page));
            try std.testing.expect(start + n * @sizeOf(memory.Page) <= first and first % page == 0);
            try std.testing.expect(last + 8 <= start + layout.stride - layout.directories * page);
            try std.testing.expect(start + layout.stride <= ds.metadata_base + bytesFor(n));
        }
    }
}
