// SPDX-License-Identifier: BSD-2-Clause
// BSP-only legacy virtio-blk bring-up. All DMA storage stays reserved until reboot.
const std = @import("std");
const serial = @import("serial.zig");
var queue: [12288]u8 align(4096) = @splat(0);
var header: [16]u8 align(16) = @splat(0);
var data: [512]u8 align(512) = @splat(0);
var status: u8 = 0;
var physical: u64 = 0;
var virtual: u64 = 0;
var port: u16 = 0;
var size: u16 = 0;
var avail: usize = 0;
var used: usize = 0;
var sequence: u16 = 0;
var capacity: u64 = 0;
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
fn phys(p: anytype) u64 {
    return physical + (@intFromPtr(p) - virtual);
}
fn q16(offset: usize) *volatile u16 {
    return @ptrCast(@alignCast(&queue[offset]));
}
fn q32(offset: usize) *volatile u32 {
    return @ptrCast(@alignCast(&queue[offset]));
}
fn barrier() void {
    asm volatile ("mfence" ::: .{ .memory = true });
}
fn init() void {
    var found: ?u32 = null;
    // Deliberately bounded to bus zero in the documented QEMU topology.
    for (0..256) |function| {
        const device: u32 = 0x80000000 | (@as(u32, @intCast(function)) << 8);
        if (config(device, 0) != 0x10011af4) continue;
        if (found != null) @panic("block duplicate device");
        found = device;
    }
    attach(found orelse @panic("block device absent"), null);
}

fn attach(device: u32, expected_sectors: ?u64) void {
    attachMode(device, expected_sectors, false);
}

fn attachMode(device: u32, expected_sectors: ?u64, readonly: bool) void {
    const bar = config(device, 0x10);
    if (bar & 1 == 0 or bar & 0xfffffffc > 65500 or bar & 0xfffffffc == 0) @panic("block unsupported BAR");
    port = @intCast(bar & 0xfffffffc);
    // MSI-X is not used; reject firmware-enabled MSI-X rather than guessing
    // the legacy device configuration offset. INTx is disabled below.
    var cap: u8 = @truncate(config(device, 0x34));
    var remaining: usize = 48;
    while (cap != 0 and remaining > 0) : (remaining -= 1) {
        if (cap < 0x40 or cap & 3 != 0) @panic("block invalid PCI capability");
        const entry = config(device, cap);
        if (entry & 255 == 0x11 and entry & 0x80000000 != 0) @panic("block MSI-X unsupported");
        cap = @truncate(entry >> 8);
    }
    if (cap != 0) @panic("block PCI capability cycle");
    const command: u16 = @truncate(config(device, 4));
    // A claim inspects the actual geometry with bus mastering off.
    if (expected_sectors != null) {
        write16(0xcfc, (command | 0x401) & ~@as(u16, 4));
        if (config(device, 4) & 0x405 != 0x401) @panic("claim PCI isolation failed");
    } else write16(0xcfc, command | 5 | 0x400); // I/O, bus master; disable INTx.
    serial.out(port + 18, 0);
    if (read8(port + 18) != 0) @panic("block reset failed");
    serial.out(port + 18, 1);
    serial.out(port + 18, 3);
    const features = read32(port);
    if (features & (1 << 5) != 0 and !readonly) @panic("block read-only device");
    if (readonly and features & (1 << 5) == 0) @panic("cold root requires read-only device");
    if (features & (1 << 9) == 0) @panic("block flush unsupported");
    if (expected_sectors != null) {
        const geometry = (1 << 6) | (1 << 10); // BLK_SIZE and TOPOLOGY
        if (features & geometry != geometry or port > 65491) @panic("claim geometry unavailable");
        write32(port + 4, (1 << 9) | geometry | (if (readonly) @as(u32, 1 << 5) else 0));
        if (read32(port + 40) != 512 or read8(port + 44) != 0) @panic("claim sector geometry changed");
    } else write32(port + 4, 1 << 9);
    const first = @as(u64, read32(port + 20)) | (@as(u64, read32(port + 24)) << 32);
    const second = @as(u64, read32(port + 20)) | (@as(u64, read32(port + 24)) << 32);
    if (first != second or first < 9) @panic("block invalid capacity");
    if (expected_sectors) |sectors| {
        if (first != sectors) @panic("claim capacity changed");
    }
    capacity = first;
    write16(port + 14, 0);
    size = read16(port + 12);
    if (size < 4 or size > 256 or !std.math.isPowerOfTwo(size)) @panic("block unsupported queue");
    avail = 16 * @as(usize, size);
    used = (avail + 6 + 2 * @as(usize, size) + 4095) & ~@as(usize, 4095);
    q16(avail).* = 1; // Suppress interrupts; poll used ring.
    const address = phys(&queue);
    if (address & 4095 != 0 or address >> 12 > std.math.maxInt(u32)) @panic("block invalid DMA address");
    write32(port + 8, @intCast(address >> 12));
    if (expected_sectors != null) {
        write32(0xcf8, device | 4);
        write16(0xcfc, command | 0x405);
        if (config(device, 4) & 0x405 != 0x405) @panic("claim PCI enable failed");
    }
    serial.out(port + 18, 7);
}
fn descriptor(index: usize, address: u64, len: u32, flags: u16, next: u16) void {
    const bytes = queue[index * 16 ..][0..16];
    std.mem.writeInt(u64, bytes[0..8], address, .little);
    std.mem.writeInt(u32, bytes[8..12], len, .little);
    std.mem.writeInt(u16, bytes[12..14], flags, .little);
    std.mem.writeInt(u16, bytes[14..16], next, .little);
}

// One serialized BSP queue, one lifetime per boot. Keep the two observations
// independent even when no report consumer is linked into the kernel.
const IoCounts = struct {
    reads: u64 = 0,
    writes: u64 = 0,
    flushes: u64 = 0,

    fn count(self: *volatile IoCounts, kind: u32) void {
        const value = switch (kind) {
            0 => &self.reads,
            1 => &self.writes,
            4 => &self.flushes,
            else => unreachable,
        };
        value.* +|= 1;
    }
};

const PoolCounts = struct {
    submitted: IoCounts = .{},
    completed: IoCounts = .{},

    // Only sample between requests. Reserve saturation as invalid evidence
    // and require both the operation sum and payload byte count to fit.
    fn drained(self: *const PoolCounts) ?IoCounts {
        const done = self.completed;
        if (!std.meta.eql(self.submitted, done)) return null;
        const sectors = std.math.add(u64, done.reads, done.writes) catch return null;
        const max = std.math.maxInt(u64);
        if (sectors > max / 512 or done.flushes >= max - sectors) return null;
        return done;
    }
};

var pool_counts: PoolCounts = .{};

inline fn publishRequest(kind: u32, comptime measure: bool) void {
    q16(avail + 2).* = sequence +% 1;
    if (measure) pool_counts.submitted.count(kind);
}

fn request(kind: u32, sector: u64) error{OutOfRange}!void {
    if (kind != 4 and sector >= capacity) return error.OutOfRange;
    std.mem.writeInt(u32, header[0..4], kind, .little);
    std.mem.writeInt(u64, header[8..16], sector, .little);
    const result: *volatile u8 = &status;
    result.* = 255;
    descriptor(0, phys(&header), 16, 1, if (kind == 4) 2 else 1);
    descriptor(1, phys(&data), 512, if (kind == 0) 3 else 1, 2);
    descriptor(2, phys(&status), 1, 2, 0);
    q16(avail + 4 + 2 * @as(usize, sequence % size)).* = 0;
    barrier();
    publishRequest(kind, disk_profile);
    barrier();
    write16(port + 16, 0);
    var remaining: usize = 10_000_000;
    while (q16(used + 2).* == sequence and remaining > 0) : (remaining -= 1) asm volatile ("pause");
    if (remaining == 0) @panic("block timeout; DMA retained");
    barrier();
    finishRequest(kind, result, disk_profile) catch |err| switch (err) {
        error.InvalidCompletion => @panic("block invalid completion; DMA retained"),
        error.DeviceFailed => @panic("block device I/O failed"),
        error.InvalidLength => @panic("block invalid completion length; DMA retained"),
    };
}

// Called after the DMA barrier, before readSector can copy any data.
fn finishRequest(kind: u32, result: *volatile u8, comptime measure: bool) error{ InvalidCompletion, DeviceFailed, InvalidLength }!void {
    const entry = used + 4 + 8 * @as(usize, sequence % size);
    if (q16(used + 2).* != sequence +% 1 or q32(entry).* != 0) return error.InvalidCompletion;
    if (result.* != 0) return error.DeviceFailed;
    // Only device-written bytes count: data on reads, plus status on all three.
    if (measure and q32(entry + 4).* != (if (kind == 0) @as(u32, 513) else 1))
        return error.InvalidLength;
    if (measure) pool_counts.completed.count(kind);
    sequence +%= 1;
}

// Only kernel-owned buffers are accepted here. Caller serializes all operations.
pub fn initialize(pbase: u64, vbase: u64) void {
    physical = pbase;
    virtual = vbase;
    init();
}
pub fn sectorCount() u64 {
    return capacity;
}
pub fn readSector(sector: u64, destination: *[512]u8) error{OutOfRange}!void {
    try request(0, sector);
    @memcpy(destination, &data);
}
pub fn writeSector(sector: u64, source: *const [512]u8) error{OutOfRange}!void {
    if (sector >= capacity) return error.OutOfRange;
    @memcpy(&data, source);
    try request(1, sector);
}
pub fn flush() void {
    request(4, 0) catch unreachable;
}
fn claimRequest(kind: u32, sector: u64) void {
    request(kind, sector) catch @panic("claim outside device");
    const last = (sequence -% 1) % size;
    const length = q32(used + 8 + 8 * @as(usize, last)).*;
    if (length != (if (kind == 0) @as(u32, 513) else 1)) @panic("claim short completion; DMA retained");
}

// Sole caller holds the exclusive claim with interrupts disabled. This is
// the only queue lifetime in the image. Failure never frees or retries DMA.
pub fn beginClaim(pbase: u64, vbase: u64, slot: u8, bar: u32, sectors: u64) void {
    beginClaimMode(pbase, vbase, slot, bar, sectors, false);
}

// A cold import requires both the native grant and the device to be read-only.
// The same reserved queue and verified reset sequence enforce its lifetime.
pub fn beginClaimMode(pbase: u64, vbase: u64, slot: u8, bar: u32, sectors: u64, readonly: bool) void {
    const device = 0x80000000 | (@as(u32, slot) << 11);
    if (port != 0 or config(device, 0) != 0x10011af4 or config(device, 0x10) != bar) @panic("claim device changed");
    physical = pbase;
    virtual = vbase;
    attachMode(device, sectors, readonly);
}

pub fn bindingCurrent(slot: u8, bar: u32, sectors: u64) bool {
    return bindingCurrentMode(slot, bar, sectors, false);
}

pub fn bindingCurrentMode(slot: u8, bar: u32, sectors: u64, readonly: bool) bool {
    const device = 0x80000000 | (@as(u32, slot) << 11);
    return port != 0 and config(device, 0) == 0x10011af4 and config(device, 0x10) == bar and
        config(device, 4) & 0x405 == 0x405 and read8(port + 18) == 7 and
        (read32(port) & (1 << 5) != 0) == readonly and read32(port + 40) == 512 and read8(port + 44) == 0 and
        (@as(u64, read32(port + 20)) | (@as(u64, read32(port + 24)) << 32)) == sectors;
}

pub fn readClaim(sector: u64, destination: *[512]u8) void {
    claimRequest(0, sector);
    @memcpy(destination, &data);
}

pub fn writeClaim(sector: u64, source: *const [512]u8) void {
    @memcpy(&data, source);
    claimRequest(1, sector);
}

pub fn flushClaim() void {
    claimRequest(4, 0);
}

pub fn endClaim(slot: u8) void {
    const device = 0x80000000 | (@as(u32, slot) << 11);
    serial.out(port + 18, 0);
    const reset = read8(port + 18) == 0;
    const command: u16 = @truncate(config(device, 4));
    write16(0xcfc, command & ~@as(u16, 4));
    if (!reset or config(device, 4) & 4 != 0 or read32(port + 8) != 0)
        @panic("claim shutdown uncertain; DMA retained");
    // Static DMA backing remains reserved even after confirmed shutdown.
}

pub fn applyClaim(pbase: u64, vbase: u64, slot: u8, bar: u32, sectors: u64, sector: u64, value: u8) void {
    beginClaim(pbase, vbase, slot, bar, sectors);
    claimRequest(0, sector);
    for (data) |byte| if (byte != 0) @panic("claim target no longer blank");
    @memset(&data, value);
    claimRequest(1, sector);
    claimRequest(4, 0);
    @memset(&data, 0);
    claimRequest(0, sector);
    for (data) |byte| if (byte != value) @panic("claim readback failed; reconcile media");

    endClaim(slot);
}

pub fn experiment(pbase: u64, vbase: u64, verify: bool) noreturn {
    asm volatile ("cli");
    physical = pbase;
    virtual = vbase;
    init();
    request(0, capacity) catch |err| {
        if (err != error.OutOfRange or sequence != 0) @panic("block range guard failed");
    };
    for (0..300) |_| request(0, 7) catch unreachable; // Wrap queue positions.
    for (data, 0..) |value, i| {
        const expected: u8 = @truncate(i * 17 + (if (verify) @as(usize, 91) else 3));
        if (value != expected) @panic("block seed mismatch");
    }
    if (!verify) {
        for (&data, 0..) |*value, i| value.* = @truncate(i * 17 + 91);
        request(1, 7) catch unreachable;
        request(4, 0) catch unreachable;
        serial.write("AETHER BLOCK WRITE PASS\n");
    } else serial.write("AETHER BLOCK VERIFY PASS\n");
    // No DMA backing is reclaimed. VM teardown is the quiescence boundary.
    serial.halt();
}

// The caller selects this only for the closed #274 profile, before any service
// starts. All validation completes before the pool driver can submit writes.
const package_block = @import("package_block.zig");
const PackageIO = struct {
    pub fn config(device: u32, offset: u8) u32 {
        return configRead(device, offset);
    }
    pub fn command(device: u32, value: u16) void {
        write32(0xcf8, device | 4);
        write16(0xcfc, value);
    }
    pub fn in32(p: u16) u32 {
        return read32(p);
    }
    pub fn in16(p: u16) u16 {
        return read16(p);
    }
    pub fn in8(p: u16) u8 {
        return read8(p);
    }
    pub fn out32(p: u16, value: u32) void {
        write32(p, value);
    }
    pub fn out16(p: u16, value: u16) void {
        write16(p, value);
    }
    pub fn out8(p: u16, value: u8) void {
        serial.out(p, value);
    }
    pub fn barrier() void {
        fence();
    }
    pub fn pause() void {
        asm volatile ("pause");
    }
};
fn configRead(device: u32, offset: u8) u32 {
    return config(device, offset);
}
fn fence() void {
    barrier();
}
const choice_profile = @hasDecl(@import("build_options"), "native_development_choices") and @import("build_options").native_development_choices;
const disk_profile = choice_profile or (@hasDecl(@import("build_options"), "native_development_disk") and @import("build_options").native_development_disk);
const PackageDriver = if (choice_profile) package_block.ChoiceDriver(PackageIO) else package_block.Driver(PackageIO);

pub fn initializeWithPackage(pbase: u64, vbase: u64) void {
    if (port != 0) @panic("package block repeated initialization");
    var selected = package_block.Selection{};
    for (0..256) |function| {
        const device: u32 = 0x80000000 | (@as(u32, @intCast(function)) << 8);
        if (config(device, 0) == 0x10011af4)
            selected.add(function, config(device, 0x10)) catch @panic("package block topology");
    }
    selected.validate() catch @panic("package block roles overlap");
    const pool = selected.pool;
    const pool_device = 0x80000000 | (package_block.pool_function << 8);
    // Firmware may leave I/O decoding disabled. Keep mastering off while
    // inspecting both device roles; no request is submitted in this phase.
    const pool_command: u16 = @truncate(config(pool_device, 4));
    PackageIO.command(pool_device, (pool_command | 0x401) & ~@as(u16, 4));
    if (config(pool_device, 4) & 0x405 != 0x401) @panic("package pool PCI isolation");
    const first = @as(u64, read32(pool + 20)) | (@as(u64, read32(pool + 24)) << 32);
    const second = @as(u64, read32(pool + 20)) | (@as(u64, read32(pool + 24)) << 32);
    if (first != second) @panic("package pool capacity changed");
    package_block.geometry(read32(pool), read32(pool + 40), read8(pool + 44), first, false) catch @panic("package pool geometry");
    if (selected.package) |package| {
        PackageDriver.prepare(pbase, vbase, package) catch @panic("package block preparation");
    } else PackageDriver.omit() catch @panic("package block repeated absence");
    physical = pbase;
    virtual = vbase;
    attach(0x80000000 | (package_block.pool_function << 8), null);
}

/// Exactly one immutable snapshot. Absence never substitutes embedded bytes.
pub fn readPackage(destination: []u8) bool {
    if (destination.len != (if (choice_profile) package_block.choice_bytes else package_block.bytes)) @panic("package block snapshot length");
    return PackageDriver.read(destination) catch @panic("package block read or shutdown failed");
}

test "pool completion checks the current used entry before advancing" {
    defer {
        pool_counts = .{};
        size = 0;
        used = 0;
        sequence = 0;
        status = 0;
        @memset(&queue, 0);
    }
    for ([_]u16{ 4, 256 }) |depth| {
        size = depth;
        used = if (depth == 4) 4096 else 8192;
        for ([_]u16{ 0, depth - 1, depth, 65535 }) |before| {
            for ([_]u32{ 0, 1, 4 }) |kind| {
                sequence = before;
                const entry = used + 4 + 8 * @as(usize, before % depth);
                const expected: u32 = if (kind == 0) 513 else 1;
                q32(entry).* = 0;
                q32(entry + 4).* = expected;
                q16(used + 2).* = before;
                try std.testing.expectError(error.InvalidCompletion, finishRequest(kind, &status, true));
                q16(used + 2).* = before +% 1;
                q32(entry).* = 1;
                try std.testing.expectError(error.InvalidCompletion, finishRequest(kind, &status, true));
                q32(entry).* = 0;
                status = 1;
                try std.testing.expectError(error.DeviceFailed, finishRequest(kind, &status, true));
                status = 0;
                for ([_]u32{ 0, expected - 1, expected + 1, 0xffffffff }) |bad| {
                    q32(entry + 4).* = bad;
                    try std.testing.expectError(error.InvalidLength, finishRequest(kind, &status, true));
                    try std.testing.expectEqual(before, sequence);
                }
                q32(entry + 4).* = expected;
                try finishRequest(kind, &status, true);
                try std.testing.expectEqual(before +% 1, sequence);
                // The separate claim wrapper retains its own length check.
                sequence = before;
                q32(entry + 4).* = 0;
                try finishRequest(kind, &status, false);
                try std.testing.expectEqual(before +% 1, sequence);
            }
        }
    }
}

test "pool counts publication separately from validated completion across ring wrap" {
    defer {
        pool_counts = .{};
        size = 0;
        avail = 0;
        used = 0;
        sequence = 0;
        status = 0;
        @memset(&queue, 0);
    }
    size = 4;
    avail = 64;
    used = 4096;
    sequence = 65535;
    pool_counts = .{ .submitted = .{ .reads = 65535 }, .completed = .{ .reads = 65535 } };
    const totals = [_]IoCounts{
        .{ .reads = 65536 },
        .{ .reads = 65536, .writes = 1 },
        .{ .reads = 65536, .writes = 1, .flushes = 1 },
    };
    for ([_]u32{ 0, 1, 4 }, totals) |kind, expected| {
        const before = pool_counts.completed;
        const entry = used + 4 + 8 * @as(usize, sequence % size);
        publishRequest(kind, true);
        try std.testing.expectEqual(expected, pool_counts.submitted);
        try std.testing.expectEqual(sequence +% 1, q16(avail + 2).*);
        try std.testing.expectEqual(before, pool_counts.completed);
        try std.testing.expect(pool_counts.drained() == null);

        q16(used + 2).* = sequence;
        try std.testing.expectError(error.InvalidCompletion, finishRequest(kind, &status, true));
        q16(used + 2).* = sequence +% 1;
        q32(entry).* = 1;
        try std.testing.expectError(error.InvalidCompletion, finishRequest(kind, &status, true));
        q32(entry).* = 0;
        status = 1;
        try std.testing.expectError(error.DeviceFailed, finishRequest(kind, &status, true));
        status = 0;
        q32(entry + 4).* = 0;
        try std.testing.expectError(error.InvalidLength, finishRequest(kind, &status, true));
        try std.testing.expectEqual(before, pool_counts.completed);
        try std.testing.expect(pool_counts.drained() == null);

        q32(entry + 4).* = if (kind == 0) 513 else 1;
        try finishRequest(kind, &status, true);
        try std.testing.expectEqual(expected, pool_counts.drained().?);
    }
    const expected = totals[2];
    publishRequest(0, false);
    q16(used + 2).* = sequence +% 1;
    try finishRequest(0, &status, false);
    try std.testing.expectEqual(expected, pool_counts.drained().?);
}

test "pool saturated counts cannot certify drain" {
    const last = std.math.maxInt(u64) / 512;
    var boundary = PoolCounts{ .submitted = .{ .reads = last }, .completed = .{ .reads = last } };
    try std.testing.expect(boundary.drained() != null);
    boundary.submitted.writes = 1;
    boundary.completed.writes = 1;
    try std.testing.expect(boundary.drained() == null);
    boundary.submitted = .{ .reads = 1 };
    boundary.completed = .{ .writes = 1 };
    try std.testing.expect(boundary.drained() == null);

    for ([_]u32{ 0, 1, 4 }) |kind| {
        var counts = PoolCounts{};
        const max = std.math.maxInt(u64);
        switch (kind) {
            0 => counts.submitted.reads = max - 1,
            1 => counts.submitted.writes = max - 1,
            4 => counts.submitted.flushes = max - 1,
            else => unreachable,
        }
        counts.submitted.count(kind);
        counts.completed = counts.submitted;
        try std.testing.expect(counts.drained() == null);
        counts.submitted.count(kind);
        try std.testing.expectEqual(counts.completed, counts.submitted);
    }
}
