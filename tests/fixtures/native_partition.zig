// SPDX-License-Identifier: BSD-2-Clause
// Combined with the actual native adapter by test_native_partition.py.
const std = @import("std");
const Claim = @import("partition");
const expect = std.testing.expect;
const sustained = false;
const installed_profile = true;
const combined_profile = true;
const block_closed = false;
const Sustained = @compileError("unexpected sustained path");
const Frame = struct { rax: u64, rdi: u64 = 0xf101, rsi: u64, rdx: u64, r10: u64 };
const Page = struct { address: usize, flags: u64 = 7 };
const State = struct {
    admitted: bool = true,
    terminal: bool = false,
    terminal_kind: u64 = 0,
    status: u64 = 0,
    generation: u64 = 1,
    count: usize = 2,
    pages: [2]Page = .{ .{ .address = 0x1000 }, .{ .address = 0x2000 } },
    backing: [2][4096]u8 = @splat(@splat(0)),
};
fn supervisorSlot() usize {
    return if (partition_owner.installed != null) 10 else 2;
}
fn workerCount() usize {
    return 2;
}

const original = @embedFile("plan.bin")[0..2728].*;
var plan = original;
const pins = @embedFile("pins.bin")[0..64].*;
const installed = @embedFile("installed.bin")[0..2728].*;
var snapshot = original[8..120].*;
var states: [11]State = undefined;
var active: usize = undefined;
var partition_owner: Claim.Owner = .{};
var device: Device = .{};

const Device = struct {
    corrupt: ?u64 = null,
    last: u64 = 0,
    reads: usize = 0,
    writes: usize = 0,
    flushes: usize = 0,
    stops: usize = 0,
    attached: bool = false,
    changed: bool = false,
    failure: bool = false,

    pub fn current(d: *Device, _: *const Claim.Observation, attached: bool) bool {
        return d.attached == attached and !(attached and d.changed);
    }
    pub fn start(d: *Device, bar: u32) void {
        std.debug.assert(!d.attached and bar == 0x6041);
        d.attached = true;
    }
    pub fn stop(d: *Device) void {
        std.debug.assert(d.attached);
        d.attached = false;
        d.stops += 1;
    }
    pub fn read(d: *Device, at: u64, bytes: *[512]u8) void {
        d.reads += 1;
        d.last = at;
        bytes.* = @splat(0);
        for ([_]u64{ 1048543, 1048575, 2, 1, 0 }, 0..) |lba, i| {
            if (at == lba) bytes.* = original[168 + i * 512 ..][0..512].*;
        }
        if (d.corrupt == at) bytes[511] ^= 1;
    }
    pub fn write(d: *Device, at: u64, bytes: *const [512]u8) bool {
        std.debug.assert(bytes[0] == 123 and bytes[511] == 42);
        d.last = at;
        d.writes += 1;
        return !d.failure;
    }
    pub fn flush(d: *Device) bool {
        d.flushes += 1;
        return !d.failure;
    }
};

const Fake = struct {
    device: *Device,
    pub fn observe(_: Fake) ?Claim.Observation {
        return .{ .snapshot = snapshot, .pci = .{ .bars = .{ 0x6001, 0x6041 }, .command = .{ 1, 1 } } };
    }
    pub fn approved(_: Fake, dest: *[2728]u8) bool {
        dest.* = plan;
        return true;
    }
    pub fn bound(d: Fake, bar: u32) bool {
        return d.device.attached and bar == 0x6041;
    }
};
fn partitionDriver() Fake {
    return .{ .device = &device };
}
fn reset() void {
    plan = original;
    snapshot = original[8..120].*;
    device = .{};
    states = @splat(.{});
    partition_owner = .{};
    std.mem.writeInt(u64, states[2].backing[0][8..16], 520192, .little);
    states[2].backing[0][16] = 7;
    states[0].backing[0][0xf00] = 123;
    states[0].backing[1][255] = 42;
}
fn call(slot: usize, op: u64, a: u64, b: u64, len: u64) i64 {
    active = slot;
    return partitionOperation(&.{ .rax = op, .rsi = a, .rdx = b, .r10 = len });
}
fn grant() i64 {
    return call(2, 0x27005, handle(0), 0x1000, 24);
}

test "only first live engine, exact transfer, no supervisor or sibling I/O" {
    reset();
    try expect(call(0, 0x27002, 0, 0, 0) == -13);
    try expect(supervisorSlot() == 2);
    try expect(call(2, 0x27005, handle(2), 0x1000, 24) == -9);
    try expect(call(2, 0x27003, handle(0), 7, 0) == -13);
    try expect(call(2, 0x27005, handle(1), 0x1000, 24) == -13);
    try expect(call(2, 0x27005, handle(0) + 256, 0x1000, 24) == -9);
    try expect(call(2, 0x27005, handle(0), 0x2ff8, 24) == -14);
    states[0].terminal = true;
    try expect(grant() == -13);
    states[0].terminal = false;
    states[0].generation = 2;
    try expect(grant() == -13);
    states[0].generation = 1;
    for ([_]usize{ 0, 8, 16 }) |at| {
        states[2].backing[0][at] ^= 1;
        try expect(grant() == -22);
        states[2].backing[0][at] ^= 1;
    }
    try expect(device.reads == 0 and grant() == 0 and device.reads == 67);
    try expect(grant() == -9);
    for ([_]usize{ 1, 2 }) |slot| {
        for (0x27000..0x27005) |op| try expect(call(slot, op, 0, 0, 0) == -13);
    }
    states[0].generation = 2;
    try expect(call(0, 0x27002, 0, 0, 0) == -13);
    try expect(device.flushes == 0);
    partition_owner.revoke(partitionDriver());
    partition_owner.revoke(partitionDriver());
    try expect(device.stops == 1 and grant() == -9);
}

test "relative sectors, checked crossing, exact query and clean close" {
    reset();
    try expect(grant() == 0);
    try expect(call(0, 0x27006, 0x1000, 32, 0) == 0);
    const info = &states[0].backing[0];
    for ([_]u64{ 512, 520192, 7, 0 }, 0..) |value, i| try expect(std.mem.readInt(u64, info[i * 8 ..][0..8], .little) == value);
    for ([_]u64{ 0x27000, 0x27001 }) |op| {
        for ([_]u64{ 520192, std.math.maxInt(u64) }) |at| try expect(call(0, op, at, 0x1f00, 512) == -22);
        try expect(call(0, op, 0, 0x1f00, 513) == -22);
        try expect(call(0, op, 0, std.math.maxInt(u64), 512) == -14);
    }
    states[0].pages[1].flags = 5;
    try expect(call(0, 0x27000, 0, 0x1f00, 512) == -14);
    states[0].pages[1].flags = 0;
    try expect(call(0, 0x27001, 0, 0x1f00, 512) == -14);
    try expect(device.reads == 67 and device.writes == 0);
    states[0].pages[1].flags = 7;
    try expect(call(0, 0x27001, 520191, 0x1f00, 512) == 512 and device.last == 1046527);
    try expect(call(0, 0x27000, 0, 0x1f00, 512) == 512 and device.last == 526336);
    try expect(info[0xf00] == 0 and states[0].backing[1][255] == 0);
    try expect(call(0, 0x27002, 0, 0, 0) == 0 and device.flushes == 1);
    try expect(call(0, 0x27004, 0, 0, 0) == 0 and device.stops == 1);
    try expect(call(0, 0x27002, 0, 0, 0) == -9 and grant() == -9);
    try expect(device.flushes == 1 and partition_owner.phase == .closed);
}

test "changed launch, GUID, GPT copy, tail or attached device consumes transfer" {
    for ([_]usize{ 16, 88, 120, 136, 152, 168 + 160 }) |at| {
        reset();
        plan[at] ^= 1;
        try expect(grant() == -13 and grant() == -9 and device.reads == 0);
    }
    for ([_]u64{ 0, 1, 2, 33, 1048543, 1048574, 1048575 }) |at| {
        reset();
        device.corrupt = at;
        try expect(grant() == -116 and grant() == -9);
        try expect(device.stops == 1 and device.writes == 0);
    }
    reset();
    device.changed = true;
    try expect(grant() == -116 and device.reads == 0 and device.stops == 1);
}

test "no retry after uncertain write or flush" {
    for ([_]u64{ 0x27001, 0x27002 }) |op| {
        reset();
        try expect(grant() == 0);
        device.failure = true;
        const write = op == 0x27001;
        try expect(call(0, op, 0, if (write) 0x1f00 else 0, if (write) 512 else 0) == -5);
        try expect(call(0, op, 0, 0, 0) == -9 and grant() == -9);
        try expect(device.stops == 1 and device.flushes + device.writes == 1);
    }
}

test "cold grant requires its own plan and rights, denies writes and flush" {
    reset();
    partition_owner.readonly = true;
    states[2].backing[0][16] = 1;
    // A creation approval cannot authorize an import, even for the same disk.
    try expect(grant() == -13 and device.reads == 0);
    reset();
    @memcpy(plan[0..8], "AEZFR001");
    try expect(grant() == -13 and device.reads == 0);
    reset();
    partition_owner.readonly = true;
    @memcpy(plan[0..8], "AEZFR001");
    try expect(grant() == -22 and device.reads == 0);
    states[2].backing[0][16] = 1;
    try expect(grant() == 0 and device.reads == 67);
    for ([_]u64{ 0x27001, 0x27002 }) |op| {
        try expect(call(0, op, 0, 0x1f00, 512) == -13);
        try expect(call(0, op, 0, 0, 0) == -13);
    }
    try expect(call(0, 0x27006, 0x1000, 32, 0) == 0);
    try expect(std.mem.readInt(u64, states[0].backing[0][16..24], .little) == 1);
    for ([_]u64{ 0, 520191 }) |at| {
        try expect(call(0, 0x27000, at, 0x1f00, 512) == 512);
        try expect(device.last == 526336 + at);
    }
    try expect(call(0, 0x27000, 520192, 0x1f00, 512) == -22);
    states[0].generation = 2;
    try expect(call(0, 0x27000, 0, 0x1f00, 512) == -13);
    states[0].generation = 1;
    try expect(device.writes == 0 and device.flushes == 0);
    try expect(call(0, 0x27004, 0, 0, 0) == 0 and device.stops == 1);
    try expect(call(0, 0x27000, 0, 0x1f00, 512) == -9 and grant() == -9);
}

fn resetInstalled() void {
    reset();
    partition_owner.installed = &pins;
    plan = installed;
    snapshot = plan[8..120].*;
    states[10] = states[2];
    states[10].generation = 0;
}

fn transfer() i64 {
    return call(10, 0x27005, handle(0), 0x1000, 24);
}

test "installed session requires the pinned pair, target and matching fresh observations" {
    try expect(Claim.payloadMatches(&pins, "AENFS015paired"));
    try expect(!Claim.payloadMatches(&pins, "AENFS015changed"));
    try expect(!Claim.payloadMatches(&pins, "AENFS014paired"));
    for ([_]usize{ 0, 8, 24, 32, 72, 80, 88, 120, 168, 2727 }) |index| {
        resetInstalled();
        plan[index] ^= 1;
        snapshot = plan[8..120].*;
        try expect(transfer() == -13 and transfer() == -9 and device.reads == 0);
    }
    for ([_]usize{ 8, 32 }) |at| {
        resetInstalled();
        snapshot[at] ^= 1;
        try expect(transfer() == -13 and device.reads == 0);
        resetInstalled();
        @memset(snapshot[at..][0..if (at == 8) @as(usize, 8) else 32], 0);
        plan[8..120].* = snapshot;
        try expect(transfer() == -13 and device.reads == 0);
    }
    resetInstalled();
    plan = original;
    snapshot = plan[8..120].*;
    try expect(transfer() == -13 and device.reads == 0);
    resetInstalled();
    device.corrupt = 33;
    try expect(transfer() == -116 and device.stops == 1 and device.writes == 0);
}

test "only installed sys-init delegates and only generation one uses the region" {
    resetInstalled();
    try expect(supervisorSlot() == 10);
    try expect(call(10, 0x27005, handle(10), 0x1000, 24) == -9 and device.reads == 0);
    try expect(grant() == -13);
    states[10].generation = 1;
    try expect(transfer() == -13);
    states[10].generation = 0;
    states[0].generation = 2;
    try expect(transfer() == -13);
    states[0].generation = 1;
    try expect(transfer() == 0 and transfer() == -9);
    try expect(call(10, 0x27002, 0, 0, 0) == -13);
    try expect(call(1, 0x27001, 0, 0x1f00, 512) == -13);
    try expect(call(0, 0x27000, 0, 0x1000, 512) == 512 and device.last == 526336);
    try expect(call(0, 0x27001, 520192, 0x1f00, 512) == -22);
    try expect(call(0, 0x27001, 520191, 0x1f00, 512) == 512 and device.last == 1046527);
    try expect(call(0, 0x27002, 0, 0, 0) == 0);
    try expect(call(0, 0x27004, 0, 0, 0) == 0 and partition_owner.phase == .closed);
    partition_owner.revoke(partitionDriver());
    try expect(device.stops == 1 and device.writes == 1 and device.flushes == 1);
    try expect(storageBusy());
    states[0].terminal_kind = 1;
    try expect(!storageBusy());
    states[0].status = 1;
    try expect(storageBusy());
    states[0].status = 0;
    states[0].generation = 2;
    try expect(storageBusy());
    resetInstalled();
    try expect(transfer() == 0);
    partition_owner.revoke(partitionDriver());
    states[0].terminal_kind = 1;
    try expect(storageBusy() and partition_owner.phase == .retired and device.stops == 1 and transfer() == -9);
    try expect(call(0, 0x27004, 0, 0, 0) == -9);
}
