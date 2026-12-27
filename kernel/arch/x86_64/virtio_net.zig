// SPDX-License-Identifier: BSD-2-Clause
// One BSP-owned legacy QEMU device. User space only borrows copied frames.
const std = @import("std");
const serial = @import("serial.zig");
const ownership = @import("../../net_queue.zig");
const Queue = ownership.Queue;
const ring_bytes = 12288;
const frame_bytes = 4096;
const avail = 4096;
const used = 8192;
const frame_offset = 16;
const queue_size = 256;
const mac = [_]u8{ 0x52, 0x54, 0x00, 0x12, 0x34, 0x56 };

var dma: [2 * ring_bytes + 2 * frame_bytes]u8 align(4096) = @splat(0);
var lifetime: ownership.Lifetime = .{};
var queues: [2]Queue = .{ .{}, .{} };
var physical: u64 = 0;
var virtual: u64 = 0;
var port: u16 = 0;
var pci: ?u32 = null;
var tx_length: usize = 0;

fn read32(p: u16) u32 {
    return asm volatile ("inl %[p], %[v]"
        : [v] "={eax}" (-> u32),
        : [p] "{dx}" (p),
    );
}
fn read16(p: u16) u16 {
    return asm volatile ("inw %[p], %[v]"
        : [v] "={ax}" (-> u16),
        : [p] "{dx}" (p),
    );
}
fn read8(p: u16) u8 {
    return asm volatile ("inb %[p], %[v]"
        : [v] "={al}" (-> u8),
        : [p] "{dx}" (p),
    );
}
fn write32(p: u16, v: u32) void {
    asm volatile ("outl %[v], %[p]"
        :
        : [v] "{eax}" (v),
          [p] "{dx}" (p),
    );
}
fn write16(p: u16, v: u16) void {
    asm volatile ("outw %[v], %[p]"
        :
        : [v] "{ax}" (v),
          [p] "{dx}" (p),
    );
}
fn config(device: u32, offset: u8) u32 {
    write32(0xcf8, device | offset);
    return read32(0xcfc);
}
fn command(value: u16) void {
    write32(0xcf8, pci.? | 4);
    write16(0xcfc, value);
}
fn noMaster() bool {
    const device = pci orelse return false;
    const old: u16 = @truncate(config(device, 4));
    command((old | 0x401) & ~@as(u16, 4));
    return config(device, 4) & 0x405 == 0x401;
}
fn barrier() void {
    asm volatile ("mfence" ::: .{ .memory = true });
}
fn phys(offset: usize) u64 {
    return physical + (@intFromPtr(&dma[offset]) - virtual);
}
fn q16(index: usize, offset: usize) *volatile u16 {
    return @ptrCast(@alignCast(&dma[index * ring_bytes + offset]));
}
fn q32(index: usize, offset: usize) *volatile u32 {
    return @ptrCast(@alignCast(&dma[index * ring_bytes + offset]));
}
fn frame(index: usize) []u8 {
    return dma[2 * ring_bytes + index * frame_bytes ..][0..frame_bytes];
}
fn clear(bytes: []u8) void {
    for (bytes) |*b| {
        const target: *volatile u8 = b;
        target.* = 0;
    }
}
fn reset() bool {
    serial.out(port + 18, 0);
    for (0..10000) |_| {
        if (read8(port + 18) == 0) return true;
        asm volatile ("pause");
    }
    return false;
}
fn noQueues() bool {
    var absent = true;
    for (0..2) |index| {
        write16(port + 14, @intCast(index));
        absent = absent and read32(port + 8) == 0;
    }
    return absent;
}
fn fail() i64 {
    // Stop admissions permanently. Best effort hardware stop cannot convert
    // an invalid completion into permission to clear or reuse its backing.
    lifetime.retain();
    if (pci != null) {
        if (port != 0) _ = reset();
        _ = noMaster();
    }
    return -5;
}
fn active() i64 {
    if (lifetime.phase == .live and read8(port + 18) != 7) return fail();
    return switch (lifetime.phase) {
        .live => 0,
        .retained => -5,
        else => -9,
    };
}

pub fn start(pbase: u64, vbase: u64) i64 {
    if (lifetime.phase == .live) return -16;
    if (lifetime.phase == .retained) return -5;
    if (!lifetime.begin()) return -9;
    physical = pbase;
    virtual = vbase;
    var found: ?u32 = null;
    for (0..256) |function| {
        const device = 0x80000000 | (@as(u32, @intCast(function)) << 8);
        const identity = config(device, 0);
        if (identity == 0x10411af4) return fail();
        if (identity != 0x10001af4) continue;
        if (found != null) return fail();
        found = device;
    }
    const device = found orelse return fail();
    const bar = config(device, 0x10);
    if (bar & 1 == 0 or bar & 0xfffffffc == 0 or bar & 0xfffffffc > 65500) return fail();
    var capability: u8 = @truncate(config(device, 0x34));
    var remaining: usize = 48;
    while (capability != 0 and remaining > 0) : (remaining -= 1) {
        if (capability < 0x40 or capability & 3 != 0) return fail();
        const entry = config(device, capability);
        if ((entry & 255 == 0x11 and entry & 0x80000000 != 0) or
            (entry & 255 == 5 and entry & 0x10000 != 0)) return fail();
        capability = @truncate(entry >> 8);
    }
    if (capability != 0) return fail();
    pci = device;
    port = @intCast(bar & 0xfffffffc);
    if (!noMaster() or !reset() or !noQueues()) return fail();
    clear(&dma);
    serial.out(port + 18, 1);
    serial.out(port + 18, 3);
    if (read32(port) & (1 << 5) == 0) return fail();
    write32(port + 4, 1 << 5); // MAC only. No checksum, GSO, merge or queue controls.
    for (mac, 0..) |expected, index| {
        if (read8(port + 20 + @as(u16, @intCast(index))) != expected or
            read8(port + 20 + @as(u16, @intCast(index))) != expected) return fail();
    }
    for (0..2) |index| {
        write16(port + 14, @intCast(index));
        if (read16(port + 12) != queue_size or read32(port + 8) != 0) return fail();
        const address = phys(index * ring_bytes);
        if (address & 4095 != 0 or address >> 12 > std.math.maxInt(u32)) return fail();
        q16(index, avail).* = 1; // Polling only, suppress notifications.
        write32(port + 8, @intCast(address >> 12));
        if (read32(port + 8) != address >> 12) return fail();
    }
    barrier();
    const old: u16 = @truncate(config(device, 4));
    command(old | 0x405);
    if (config(device, 4) & 0x405 != 0x405) return fail();
    serial.out(port + 18, 7);
    if (read8(port + 18) != 7) return fail();
    return 0;
}

fn descriptor(index: usize, length: usize) void {
    const base = index * ring_bytes;
    const data = 2 * ring_bytes + index * frame_bytes;
    const flags: u16 = if (index == 0) 2 else 0;
    std.mem.writeInt(u64, dma[base..][0..8], phys(data), .little);
    std.mem.writeInt(u32, dma[base + 8 ..][0..4], ownership.header_bytes, .little);
    std.mem.writeInt(u16, dma[base + 12 ..][0..2], flags | 1, .little);
    std.mem.writeInt(u16, dma[base + 14 ..][0..2], 1, .little);
    std.mem.writeInt(u64, dma[base + 16 ..][0..8], phys(data + frame_offset), .little);
    std.mem.writeInt(u32, dma[base + 24 ..][0..4], @intCast(length), .little);
    std.mem.writeInt(u16, dma[base + 28 ..][0..2], flags, .little);
    std.mem.writeInt(u16, dma[base + 30 ..][0..2], 0, .little);
}
fn descriptorsValid(index: usize, length: usize) bool {
    const data = 2 * ring_bytes + index * frame_bytes;
    const flags: u16 = if (index == 0) 2 else 0;
    return q32(index, 0).* == @as(u32, @truncate(phys(data))) and
        q32(index, 4).* == phys(data) >> 32 and q32(index, 8).* == 10 and
        q16(index, 12).* == flags | 1 and q16(index, 14).* == 1 and
        q32(index, 16).* == @as(u32, @truncate(phys(data + frame_offset))) and
        q32(index, 20).* == phys(data + frame_offset) >> 32 and
        q32(index, 24).* == length and q16(index, 28).* == flags and q16(index, 30).* == 0;
}
fn publish(index: usize) void {
    const sequence = queues[index].sequence;
    q16(index, avail + 4 + 2 * @as(usize, sequence % queue_size)).* = 0;
    barrier();
    q16(index, avail + 2).* = sequence +% 1;
    barrier();
    write16(port + 16, @intCast(index));
}
pub fn postRx() i64 {
    const status = active();
    if (status != 0) return status;
    queues[0].begin(q16(0, used + 2).*) catch |err| return if (err == error.Busy) -16 else fail();
    clear(frame(0));
    descriptor(0, ownership.max_frame);
    publish(0);
    return 0;
}
pub fn submitTx(bytes: []const u8) i64 {
    const status = active();
    if (status != 0) return status;
    if (bytes.len < ownership.min_frame or bytes.len > ownership.max_frame) return -22;
    queues[1].begin(q16(1, used + 2).*) catch |err| return if (err == error.Busy) -16 else fail();
    clear(frame(1));
    @memcpy(frame(1)[frame_offset..][0..bytes.len], bytes);
    tx_length = bytes.len;
    descriptor(1, bytes.len);
    publish(1);
    return 0;
}
fn poll(index: usize) i64 {
    const status = active();
    if (status != 0) return status;
    const q = &queues[index];
    const current = q16(index, used + 2).*;
    if (current == q.sequence) return if (q.pending) -11 else -9;
    barrier();
    if (!descriptorsValid(index, if (index == 0) ownership.max_frame else tx_length)) return fail();
    const offset = used + 4 + 8 * @as(usize, q.sequence % queue_size);
    const amount = q.observe(if (index == 0) .receive else .transmit, current, q32(index, offset).*, q32(index, offset + 4).*) catch return fail();
    return @intCast(amount.?);
}
pub fn pollTx() i64 {
    return poll(1);
}
pub fn pollRx(out: []u8) i64 {
    const status = active();
    if (status != 0) return status;
    if (out.len < ownership.max_frame) return -22;
    const result = poll(0);
    if (result < 0) return result;
    barrier();
    const header: *const [10]u8 = @ptrCast(frame(0).ptr);
    if (!ownership.headerValid(header)) return fail();
    const amount: usize = @intCast(result);
    @memcpy(out[0..amount], frame(0)[frame_offset..][0..amount]);
    clear(frame(0));
    return result;
}
pub fn stop() i64 {
    if (lifetime.phase == .retained) return -5;
    if (!lifetime.stop()) return -9;
    // The state transition stops admission before any device action. An RX
    // chain may still be owned by the device until reset acknowledges it.
    const reset_ok = reset();
    const master_off = noMaster();
    const queues_off = noQueues();
    if (!lifetime.confirm(reset_ok, master_off, queues_off)) return -5;
    barrier();
    clear(&dma);
    barrier();
    if (!cleaned()) return fail();
    return 0;
}
// The one-shot queues preserve their last software ownership records
// across reset. No new completion or submission is possible after stop.
pub fn stoppedWithRx() bool {
    return lifetime.phase == .cleaned and queues[0].pending and !queues[1].pending;
}

// No queue was exposed, or confirmed shutdown cleared every DMA byte.
pub fn quiescent() bool {
    return lifetime.phase == .cold or cleaned();
}
pub fn cleaned() bool {
    if (lifetime.phase != .cleaned) return false;
    for (&dma) |*byte| {
        const source: *const volatile u8 = byte;
        if (source.* != 0) return false;
    }
    return true;
}

// Call only at the checked all-worker retirement boundary. No user syscall
// directly rearms DMA. Re-observe all hardware fences before clearing records.
pub fn restartReady() bool {
    return stoppedWithRx() and cleaned();
}
pub fn rearm() bool {
    if (!restartReady()) return false;
    if (!reset() or !noMaster() or !noQueues()) {
        _ = fail();
        return false;
    }
    barrier();
    if (!cleaned() or !lifetime.rearm()) return false;
    queues = .{ .{}, .{} };
    tx_length = 0;
    return true;
}
