// SPDX-License-Identifier: BSD-2-Clause
//! Closed #274 secondary device. Four DMA pages remain reserved until reboot.
const std = @import("std");

// The writable fixture has a 4 KiB guard at each end of its 1 GiB region.
const pool_sectors = (1024 * 1024 * 1024 + 2 * 4096) / 512;
pub const sectors = 651;
pub const bytes = sectors * 512;
pub const choice_sectors = 688;
pub const choice_bytes = choice_sectors * 512;
pub const dma_bytes = 4 * 4096;
pub const pool_function = 5 * 8;
pub const package_function = 6 * 8;
const package_device = 0x80000000 | (package_function << 8);
const readonly_bit: u32 = 1 << 5;
const geometry_bits: u32 = (1 << 6) | (1 << 10);
pub const Error = error{ InvalidTopology, InvalidGeometry, InvalidQueue, InvalidDma, InvalidCompletion, TimedOut, DeviceChanged, Reused, InvalidDestination, Quiescence };

pub const Selection = struct {
    pool: u16 = 0,
    package: ?u16 = null,

    pub fn add(self: *Selection, function: usize, bar: u32) Error!void {
        const base = bar & 0xfffffffc;
        if (bar & 3 != 1 or base == 0 or base > 65536 - 64) return error.InvalidTopology;
        switch (function) {
            pool_function => {
                if (self.pool != 0) return error.InvalidTopology;
                self.pool = @intCast(base);
            },
            package_function => {
                if (self.package != null) return error.InvalidTopology;
                self.package = @intCast(base);
            },
            else => return error.InvalidTopology,
        }
    }

    pub fn validate(self: Selection) Error!void {
        if (self.pool == 0) return error.InvalidTopology;
        if (self.package) |other| {
            const low: u32 = @min(self.pool, other);
            const high: u32 = @max(self.pool, other);
            if (high - low < 64) return error.InvalidTopology;
        }
    }
};

pub fn geometry(features: u32, block_size: u32, logical_shift: u8, capacity: u64, readonly: bool) Error!void {
    return geometryFor(sectors, features, block_size, logical_shift, capacity, readonly);
}
pub fn geometryChoices(features: u32, block_size: u32, logical_shift: u8, capacity: u64, readonly: bool) Error!void {
    return geometryFor(choice_sectors, features, block_size, logical_shift, capacity, readonly);
}
fn geometryFor(comptime selected: usize, features: u32, block_size: u32, logical_shift: u8, capacity: u64, readonly: bool) Error!void {
    if ((features & readonly_bit != 0) != readonly or features & geometry_bits != geometry_bits or
        block_size != 512 or logical_shift != 0 or capacity != (if (readonly) @as(u64, selected) else pool_sectors))
        return error.InvalidGeometry;
}

fn completion(observed_index: u16, expected_index: u16, id: u32, length: u32, status: u8) Error!void {
    if (observed_index != expected_index or id != 0 or length != 513 or status != 0)
        return error.InvalidCompletion;
}

/// IO is the kernel's port adapter. Tests simulate its device, including DMA.
pub fn Driver(comptime IO: type) type {
    return DriverFor(IO, sectors);
}
pub fn ChoiceDriver(comptime IO: type) type {
    return DriverFor(IO, choice_sectors);
}
fn DriverFor(comptime IO: type, comptime selected: usize) type {
    return struct {
        const Self = @This();
        // Queue at 0..12288. The fourth page contains the header, sector,
        // status and all control state. None of these pages is user-mapped.
        var dma: [dma_bytes]u8 align(4096) = @splat(0);
        const header_at = 12288;
        const data_at = header_at + 512;
        const status_at = data_at + 512;
        const state_at = status_at + 16;
        const Phase = enum(u8) { empty, absent, ready, spent };
        const State = struct {
            physical: u64,
            virtual: u64,
            port: u16,
            size: u16,
            avail: u16,
            used: u16,
            sequence: u16,
            phase: Phase,
        };
        comptime {
            if (state_at + @sizeOf(State) > dma_bytes) @compileError("package DMA control exceeds four pages");
        }
        fn state() *State {
            return @ptrCast(@alignCast(&dma[state_at]));
        }
        fn q16(offset: usize) *volatile u16 {
            return @ptrCast(@alignCast(&dma[offset]));
        }
        fn q32(offset: usize) *volatile u32 {
            return @ptrCast(@alignCast(&dma[offset]));
        }
        fn physical(offset: usize) u64 {
            const s = state();
            return s.physical + (@intFromPtr(&dma[offset]) - s.virtual);
        }

        pub fn prepare(pbase: u64, vbase: u64, port: u16) Error!void {
            const s = state();
            if (s.phase != .empty) return error.Reused;
            if (IO.config(package_device, 0) != 0x10011af4 or
                IO.config(package_device, 0x10) != @as(u32, port) + 1)
                return error.DeviceChanged;
            var cap: u8 = @truncate(IO.config(package_device, 0x34));
            var remaining: usize = 48;
            while (cap != 0 and remaining != 0) : (remaining -= 1) {
                if (cap < 0x40 or cap & 3 != 0) return error.InvalidTopology;
                const entry = IO.config(package_device, cap);
                if (entry & 255 == 0x11 and entry & 0x80000000 != 0) return error.InvalidTopology;
                cap = @truncate(entry >> 8);
            }
            if (cap != 0) return error.InvalidTopology;
            const old: u16 = @truncate(IO.config(package_device, 4));
            IO.command(package_device, (old | 0x401) & ~@as(u16, 4));
            if (IO.config(package_device, 4) & 0x405 != 0x401) return error.Quiescence;
            IO.out8(port + 18, 0);
            if (IO.in8(port + 18) != 0) return error.Quiescence;
            IO.out8(port + 18, 1);
            IO.out8(port + 18, 3);
            try geometryFor(selected, IO.in32(port), IO.in32(port + 40), IO.in8(port + 44), capacity(port), true);
            IO.out32(port + 4, readonly_bit | geometry_bits);
            IO.out16(port + 14, 0);
            const size = IO.in16(port + 12);
            if (size < 4 or size > 256 or !std.math.isPowerOfTwo(size)) return error.InvalidQueue;
            @memset(&dma, 0);
            const avail = 16 * @as(u16, size);
            const used: u16 = @intCast((@as(usize, avail) + 6 + 2 * @as(usize, size) + 4095) & ~@as(usize, 4095));
            s.* = .{ .physical = pbase, .virtual = vbase, .port = port, .size = size, .avail = avail, .used = used, .sequence = 0, .phase = .spent };
            if (@intFromPtr(&dma) < vbase) return error.InvalidDma;
            const address = physical(0);
            if (address & 4095 != 0 or address >> 12 > std.math.maxInt(u32) or
                address > std.math.maxInt(u64) - dma_bytes) return error.InvalidDma;
            q16(avail).* = 1;
            IO.out32(port + 8, @intCast(address >> 12));
            IO.command(package_device, old | 0x405);
            if (IO.config(package_device, 4) & 0x405 != 0x405) return error.Quiescence;
            IO.out8(port + 18, 7);
            try current();
            s.phase = .ready;
        }

        fn capacity(port: u16) u64 {
            const first = @as(u64, IO.in32(port + 20)) | (@as(u64, IO.in32(port + 24)) << 32);
            const second = @as(u64, IO.in32(port + 20)) | (@as(u64, IO.in32(port + 24)) << 32);
            return if (first == second) first else 0;
        }

        fn current() Error!void {
            const s = state();
            if (IO.config(package_device, 0) != 0x10011af4 or
                IO.config(package_device, 0x10) != @as(u32, s.port) + 1 or
                IO.config(package_device, 4) & 0x405 != 0x405 or IO.in8(s.port + 18) != 7)
                return error.DeviceChanged;
            try geometryFor(selected, IO.in32(s.port), IO.in32(s.port + 40), IO.in8(s.port + 44), capacity(s.port), true);
        }

        fn descriptor(index: usize, offset: usize, length: u32, flags: u16, next: u16) void {
            const entry = dma[index * 16 ..][0..16];
            std.mem.writeInt(u64, entry[0..8], physical(offset), .little);
            std.mem.writeInt(u32, entry[8..12], length, .little);
            std.mem.writeInt(u16, entry[12..14], flags, .little);
            std.mem.writeInt(u16, entry[14..16], next, .little);
        }

        fn one(sector: u64) Error!void {
            const s = state();
            try current();
            @memset(dma[header_at..][0..16], 0); // Read request, reserved zero.
            std.mem.writeInt(u64, dma[header_at + 8 ..][0..8], sector, .little);
            dma[status_at] = 255;
            descriptor(0, header_at, 16, 1, 1);
            descriptor(1, data_at, 512, 3, 2);
            descriptor(2, status_at, 1, 2, 0);
            q16(s.avail + 4 + 2 * @as(usize, s.sequence % s.size)).* = 0;
            IO.barrier();
            q16(s.avail + 2).* = s.sequence +% 1;
            IO.barrier();
            IO.out16(s.port + 16, 0);
            var remaining: usize = 10_000_000;
            while (q16(s.used + 2).* == s.sequence and remaining != 0) : (remaining -= 1) IO.pause();
            if (remaining == 0) return error.TimedOut;
            IO.barrier();
            const last = s.sequence % s.size;
            try completion(q16(s.used + 2).*, s.sequence +% 1, q32(s.used + 4 + 8 * @as(usize, last)).*, q32(s.used + 8 + 8 * @as(usize, last)).*, dma[status_at]);
            s.sequence +%= 1;
        }

        fn stop() Error!void {
            const s = state();
            IO.out8(s.port + 18, 0);
            const reset = IO.in8(s.port + 18) == 0;
            const command: u16 = @truncate(IO.config(package_device, 4));
            IO.command(package_device, command & ~@as(u16, 4));
            if (!reset or IO.config(package_device, 4) & 4 != 0 or IO.in32(s.port + 8) != 0)
                return error.Quiescence;
        }

        pub fn omit() Error!void {
            if (state().phase != .empty) return error.Reused;
            state().phase = .absent;
        }

        pub fn read(destination: []u8) Error!bool {
            const s = state();
            if (s.phase == .absent) return false;
            if (s.phase != .ready) return error.Reused;
            s.phase = .spent;
            if (destination.len != selected * 512) {
                try stop();
                return error.InvalidDestination;
            }
            for (0..selected) |sector| {
                one(sector) catch |err| {
                    try stop();
                    return err;
                };
                @memcpy(destination[sector * 512 ..][0..512], dma[data_at..][0..512]);
            }
            try stop();
            @memset(dma[data_at..][0..512], 0);
            return true;
        }

        // Hardware never calls this. The injected test bus uses actual queue
        // descriptors and modifies the corresponding reserved DMA bytes.
        fn testBytes() []u8 {
            return &dma;
        }
    };
}

test "package topology identifies exact two roles and optional absence" {
    var selection = Selection{};
    try selection.add(pool_function, 0xc001);
    try selection.validate();
    try selection.add(package_function, 0xc081);
    try selection.validate();
    for ([_]usize{ 0, pool_function + 1, package_function + 1, 255 }) |function| {
        var wrong = Selection{};
        try std.testing.expectError(error.InvalidTopology, wrong.add(function, 0xc001));
    }
    var absent = Selection{};
    try std.testing.expectError(error.InvalidTopology, absent.validate());
    try std.testing.expectError(error.InvalidTopology, selection.add(pool_function, 0xc101));
    try std.testing.expectError(error.InvalidTopology, selection.add(package_function, 0xc181));
    for ([_]u32{ 0, 0xc000, 0xc003, 0x10001, 0xffe1 }) |bar| {
        var wrong = Selection{};
        try std.testing.expectError(error.InvalidTopology, wrong.add(pool_function, bar));
    }
    var overlap = Selection{};
    try overlap.add(pool_function, 0xc001);
    try overlap.add(package_function, 0xc021);
    try std.testing.expectError(error.InvalidTopology, overlap.validate());
}

test "package geometry and exact completions fail closed" {
    try geometry(readonly_bit | geometry_bits, 512, 0, 651, true);
    try geometry(geometry_bits, 512, 0, 2097168, false);
    try std.testing.expectError(error.InvalidGeometry, geometry(geometry_bits, 512, 0, 2097152, false));
    for ([_]u32{ 0, geometry_bits, readonly_bit, readonly_bit | (1 << 6) }) |features|
        try std.testing.expectError(error.InvalidGeometry, geometry(features, 512, 0, 651, true));
    try std.testing.expectError(error.InvalidGeometry, geometry(readonly_bit | geometry_bits, 4096, 0, 651, true));
    try std.testing.expectError(error.InvalidGeometry, geometry(readonly_bit | geometry_bits, 512, 1, 651, true));
    try std.testing.expectError(error.InvalidGeometry, geometry(readonly_bit | geometry_bits, 512, 0, 650, true));
    try std.testing.expectError(error.InvalidGeometry, geometry(readonly_bit | geometry_bits, 512, 0, 652, true));
    try std.testing.expectError(error.InvalidGeometry, geometry(readonly_bit | geometry_bits, 512, 0, 2097168, false));
    try completion(1, 1, 0, 513, 0);
    try std.testing.expectError(error.InvalidCompletion, completion(0, 1, 0, 513, 0));
    try std.testing.expectError(error.InvalidCompletion, completion(2, 1, 0, 513, 0));
    try std.testing.expectError(error.InvalidCompletion, completion(1, 1, 1, 513, 0));
    try std.testing.expectError(error.InvalidCompletion, completion(1, 1, 0, 512, 0));
    try std.testing.expectError(error.InvalidCompletion, completion(1, 1, 0, 514, 0));
    try std.testing.expectError(error.InvalidCompletion, completion(1, 1, 0, 513, 1));
}

const TestBus = struct {
    var choice: bool = false;
    var pci_command: u16 = 0;
    var device_status: u8 = 0;
    var pfn: u32 = 0;
    var offered: u32 = readonly_bit | geometry_bits;
    var queue_size: u16 = 4;
    var reads: usize = 0;
    var short: bool = false;
    var changed: bool = false;
    var hold_reset: bool = false;

    fn reset() void {
        choice = false;
        pci_command = 0;
        device_status = 0;
        pfn = 0;
        offered = readonly_bit | geometry_bits;
        queue_size = 4;
        reads = 0;
        short = false;
        changed = false;
        hold_reset = false;
        @memset(TestDriver.testBytes(), 0);
    }
    pub fn config(device: u32, offset: u8) u32 {
        std.debug.assert(device == package_device);
        return switch (offset) {
            0 => if (changed) 0 else 0x10011af4,
            4 => pci_command,
            0x10 => 0xc081,
            0x34 => 0,
            else => unreachable,
        };
    }
    pub fn command(device: u32, value: u16) void {
        std.debug.assert(device == package_device);
        pci_command = value;
    }
    pub fn in32(port: u16) u32 {
        return switch (port - 0xc080) {
            0 => offered,
            8 => pfn,
            20 => if (choice) choice_sectors else sectors,
            24 => 0,
            40 => 512,
            else => unreachable,
        };
    }
    pub fn in16(port: u16) u16 {
        std.debug.assert(port == 0xc080 + 12);
        return queue_size;
    }
    pub fn in8(port: u16) u8 {
        return switch (port - 0xc080) {
            18 => device_status,
            44 => 0,
            else => unreachable,
        };
    }
    pub fn out8(port: u16, value: u8) void {
        std.debug.assert(port == 0xc080 + 18);
        if (value == 0 and hold_reset) return;
        device_status = value;
        if (value == 0) pfn = 0;
    }
    pub fn out32(port: u16, value: u32) void {
        switch (port - 0xc080) {
            4 => std.debug.assert(value == readonly_bit | geometry_bits),
            8 => pfn = value,
            else => unreachable,
        }
    }
    pub fn out16(port: u16, value: u16) void {
        std.debug.assert(value == 0);
        if (port == 0xc080 + 14) return;
        std.debug.assert(port == 0xc080 + 16 and pci_command & 4 != 0 and device_status == 7);
        const raw = if (choice) ChoiceTestDriver.testBytes() else TestDriver.testBytes();
        const header = raw[12288..][0..16];
        std.debug.assert(std.mem.readInt(u32, header[0..4], .little) == 0);
        std.debug.assert(std.mem.readInt(u32, header[4..8], .little) == 0);
        const sector = std.mem.readInt(u64, header[8..16], .little);
        std.debug.assert(sector == reads and sector < (if (choice) @as(usize, choice_sectors) else sectors));
        for (0..3) |i| {
            const d = raw[i * 16 ..][0..16];
            const offset = std.mem.readInt(u64, d[0..8], .little) - 0x100000;
            const expected: u64 = if (i == 0) 12288 else if (i == 1) 12800 else 13312;
            std.debug.assert(offset == expected);
            const flag = std.mem.readInt(u16, d[12..14], .little);
            std.debug.assert(flag == @as(u16, if (i == 0) 1 else if (i == 1) 3 else 2));
        }
        @memset(raw[12800..][0..512], @truncate(sector));
        raw[13312] = 0;
        const avail: usize = 16 * queue_size;
        const used = (avail + 6 + 2 * queue_size + 4095) & ~@as(usize, 4095);
        const n = std.mem.readInt(u16, raw[avail + 2 ..][0..2], .little);
        const index: usize = (n -% 1) % queue_size;
        std.mem.writeInt(u32, raw[used + 4 + 8 * index ..][0..4], 0, .little);
        std.mem.writeInt(u32, raw[used + 8 + 8 * index ..][0..4], if (short) 512 else 513, .little);
        std.mem.writeInt(u16, raw[used + 2 ..][0..2], n, .little);
        reads += 1;
    }
    pub fn barrier() void {}
    pub fn pause() void {}
};
const TestDriver = Driver(TestBus);
const ChoiceTestDriver = ChoiceDriver(TestBus);
fn prepareTest() Error!void {
    try TestDriver.prepare(0x100000, @intFromPtr(TestDriver.testBytes().ptr), 0xc080);
}

test "secondary reader performs one ordered full read with independent queue and confirmed shutdown" {
    TestBus.reset();
    try prepareTest();
    const out = try std.testing.allocator.alloc(u8, bytes);
    defer std.testing.allocator.free(out);
    try std.testing.expect(try TestDriver.read(out));
    try std.testing.expectEqual(@as(usize, 651), TestBus.reads);
    for (0..sectors) |sector| {
        try std.testing.expect(std.mem.allEqual(u8, out[sector * 512 ..][0..512], @truncate(sector)));
    }
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    try std.testing.expectEqual(@as(u8, 0), TestBus.device_status);
    try std.testing.expectEqual(@as(u32, 0), TestBus.pfn);
    try std.testing.expectError(error.Reused, TestDriver.read(out));
    try std.testing.expectError(error.Reused, prepareTest());
}

test "secondary reader denies failed preflight, destination, short transfer and changed device" {
    const out = try std.testing.allocator.alloc(u8, bytes);
    defer std.testing.allocator.free(out);
    TestBus.reset();
    try TestDriver.omit();
    try std.testing.expect(!try TestDriver.read(out));
    try std.testing.expectEqual(@as(usize, 0), TestBus.reads);
    try std.testing.expectError(error.Reused, prepareTest());
    TestBus.reset();
    TestBus.offered &= ~readonly_bit;
    try std.testing.expectError(error.InvalidGeometry, prepareTest());
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    TestBus.reset();
    TestBus.queue_size = 3;
    try std.testing.expectError(error.InvalidQueue, prepareTest());
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    TestBus.reset();
    try prepareTest();
    try std.testing.expectError(error.InvalidDestination, TestDriver.read(out[1..]));
    try std.testing.expectEqual(@as(usize, 0), TestBus.reads);
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    TestBus.reset();
    try prepareTest();
    TestBus.short = true;
    try std.testing.expectError(error.InvalidCompletion, TestDriver.read(out));
    try std.testing.expectEqual(@as(usize, 1), TestBus.reads);
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    TestBus.reset();
    try prepareTest();
    TestBus.changed = true;
    try std.testing.expectError(error.DeviceChanged, TestDriver.read(out));
    try std.testing.expectEqual(@as(usize, 0), TestBus.reads);
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    TestBus.reset();
    try prepareTest();
    TestBus.hold_reset = true;
    try std.testing.expectError(error.Quiescence, TestDriver.read(out));
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
}

test "choice geometry and one-shot read are separate from the fixed disk" {
    try geometryChoices(readonly_bit | geometry_bits, 512, 0, choice_sectors, true);
    try std.testing.expectError(error.InvalidGeometry, geometryChoices(readonly_bit | geometry_bits, 512, 0, sectors, true));
    try std.testing.expectError(error.InvalidGeometry, geometry(readonly_bit | geometry_bits, 512, 0, choice_sectors, true));
    try std.testing.expectError(error.InvalidGeometry, geometryChoices(geometry_bits, 512, 0, choice_sectors, true));
    try std.testing.expectError(error.InvalidGeometry, geometryChoices(readonly_bit | geometry_bits, 4096, 0, choice_sectors, true));
    try std.testing.expectError(error.InvalidGeometry, geometryChoices(readonly_bit | geometry_bits, 512, 1, choice_sectors, true));
    TestBus.reset();
    TestBus.choice = true;
    @memset(ChoiceTestDriver.testBytes(), 0);
    try ChoiceTestDriver.prepare(0x100000, @intFromPtr(ChoiceTestDriver.testBytes().ptr), 0xc080);
    const out = try std.testing.allocator.alloc(u8, choice_bytes);
    defer std.testing.allocator.free(out);
    try std.testing.expect(try ChoiceTestDriver.read(out));
    try std.testing.expectEqual(@as(usize, choice_sectors), TestBus.reads);
    for (0..choice_sectors) |sector| {
        try std.testing.expect(std.mem.allEqual(u8, out[sector * 512 ..][0..512], @truncate(sector)));
    }
    try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    try std.testing.expectEqual(@as(u8, 0), TestBus.device_status);
    try std.testing.expectEqual(@as(u32, 0), TestBus.pfn);
    try std.testing.expectError(error.Reused, ChoiceTestDriver.read(out));
}

test "choice reader preserves absence, failed transfer and shutdown refusal" {
    const out = try std.testing.allocator.alloc(u8, choice_bytes);
    defer std.testing.allocator.free(out);
    TestBus.reset();
    TestBus.choice = true;
    @memset(ChoiceTestDriver.testBytes(), 0);
    try ChoiceTestDriver.omit();
    try std.testing.expect(!try ChoiceTestDriver.read(out));
    try std.testing.expectEqual(@as(usize, 0), TestBus.reads);
    for (0..3) |case| {
        TestBus.reset();
        TestBus.choice = true;
        @memset(ChoiceTestDriver.testBytes(), 0);
        try ChoiceTestDriver.prepare(0x100000, @intFromPtr(ChoiceTestDriver.testBytes().ptr), 0xc080);
        switch (case) {
            0 => try std.testing.expectError(error.InvalidDestination, ChoiceTestDriver.read(out[1..])),
            1 => {
                TestBus.short = true;
                try std.testing.expectError(error.InvalidCompletion, ChoiceTestDriver.read(out));
                try std.testing.expectEqual(@as(usize, 1), TestBus.reads);
            },
            2 => {
                TestBus.hold_reset = true;
                try std.testing.expectError(error.Quiescence, ChoiceTestDriver.read(out));
            },
            else => unreachable,
        }
        try std.testing.expectEqual(@as(u16, 0), TestBus.pci_command & 4);
    }
}
