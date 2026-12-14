// SPDX-License-Identifier: BSD-2-Clause
//! One BSP-local region-v2 transfer. No whole-device grant exists in this profile.
const std = @import("std");
const Claim = @import("native_storage_claim.zig");
const Metadata = @import("native_metadata_claim.zig");
const Inventory = @import("arch/x86_64/storage_inventory.zig");
const Block = @import("arch/x86_64/block.zig");

const first = 526336;
const count = 520192;
const sectors = 1048576;
const Plan = [168 + Metadata.payload]u8;
pub const Caller = Claim.Caller;
pub const Observation = Inventory.Observation;

pub const Driver = struct {
    device: Metadata.Driver,

    fn observe(_: Driver) ?Observation {
        return Inventory.read();
    }
    fn approved(_: Driver, plan: *Plan) bool {
        return Inventory.rootApproval(plan);
    }
    fn bound(self: Driver, bar: u32) bool {
        return Block.bindingCurrentMode(6, bar, sectors, self.device.readonly);
    }
};

fn number(bytes: *const [8]u8) u64 {
    return std.mem.readInt(u64, bytes, .little);
}

// The launcher validates the canonical GPT and either blank creation bytes or
// the stopped export receipt, then holds the descriptors through this boot.
fn matches(plan: *const Plan, raw: *const Inventory.Snapshot, readonly: bool) bool {
    if (!Claim.directTarget(raw, sectors * 512) or
        !std.mem.eql(u8, raw[104..112], &.{ 6, 8, 2, 0, 0, 0, 0, 0 }) or
        !std.mem.eql(u8, plan[0..8], if (readonly) "AEZFR001" else "AEZFS001") or !std.mem.eql(u8, plan[8..120], raw))
        return false;
    const disk = plan[120..136];
    const esp = plan[136..152];
    const zfs = plan[152..168];
    for ([_]*const [16]u8{ disk, esp, zfs }) |id| {
        if (id[7] >> 4 != 4 or id[8] >> 6 != 2) return false;
    }
    if (std.mem.eql(u8, disk, esp) or std.mem.eql(u8, disk, zfs) or std.mem.eql(u8, esp, zfs)) return false;
    const entries = plan[168..680];
    return std.mem.eql(u8, entries, plan[1192..1704]) and
        std.mem.eql(u8, entries[16..32], esp) and std.mem.eql(u8, entries[144..160], zfs) and
        number(entries[32..40]) == 2048 and number(entries[40..48]) == first - 1 and
        number(entries[160..168]) == first and number(entries[168..176]) == first + count - 1 and
        std.mem.eql(u8, plan[680 + 56 ..][0..16], disk) and std.mem.eql(u8, plan[1704 + 56 ..][0..16], disk);
}

fn sameMetadata(device: anytype, plan: *const Plan) bool {
    var bytes: [512]u8 = undefined;
    for (Metadata.locations, 0..) |lba, i| {
        device.read(lba, &bytes);
        if (!std.mem.eql(u8, &bytes, plan[168 + i * 512 ..][0..512])) return false;
        if (i == 0 or i == 2) {
            for (1..32) |offset| {
                device.read(lba + offset, &bytes);
                if (!std.mem.allEqual(u8, &bytes, 0)) return false;
            }
        }
    }
    return true;
}

pub const Owner = struct {
    readonly: bool = false,
    phase: enum { available, retired, attached, held, closed } = .available,
    plan: Plan = undefined,
    bar: u32 = 0,

    pub fn revoke(self: *Owner, driver: anytype) void {
        const attached = self.phase == .attached or self.phase == .held;
        if (self.phase != .closed) self.phase = .retired;
        if (attached) {
            // Never send a reset to a replacement device. Retain all DMA
            // backing and stop on a lost transport or uncertain shutdown.
            if (!driver.bound(self.bar)) @panic("partition binding lost; DMA retained");
            driver.device.stop();
        }
    }

    fn acquire(self: *Owner, driver: anytype) i64 {
        self.phase = .retired;
        const review = driver.observe() orelse return -116;
        if (!driver.approved(&self.plan) or !matches(&self.plan, &review.snapshot, self.readonly)) return -13;
        if (!driver.device.current(&review, false)) return -116;
        self.bar = review.pci.bars[1];
        driver.device.start(self.bar);
        self.phase = .attached;
        if (!driver.device.current(&review, true) or !sameMetadata(driver.device, &self.plan) or
            !driver.device.current(&review, true))
        {
            self.revoke(driver);
            return -116;
        }
        self.phase = .held;
        return 0;
    }

    // Caller and recipient are reconstructed from the active domain and a
    // live kernel handle. Memory is a synchronous checked user-copy adapter.
    pub fn call(self: *Owner, caller: Caller, recipient: ?Caller, op: u64, cap: u64, a: u64, b: u64, length: u64, memory: anytype, driver: anytype) i64 {
        if (!caller.live or cap != 0xf101) return -13;
        if (op == 0x27005) {
            if (caller.slot != 2) return -13;
            if (self.phase != .available) return -9;
            const engine = recipient orelse return -9;
            if (engine.slot != 0 or engine.generation != 1 or !engine.live) return -13;
            if (length != 24) return -22;
            var record: [24]u8 = undefined;
            if (!memory.read(b, &record)) return -14;
            if (number(record[0..8]) != 0 or number(record[8..16]) != count or number(record[16..24]) != (if (self.readonly) @as(u64, 1) else 7)) return -22;
            return self.acquire(driver);
        }
        if (caller.slot != 0 or caller.generation != 1 or op == 0x27003) return -13;
        if (self.phase == .available) return -13;
        if (self.phase != .held) return -9;
        if (!driver.bound(self.bar)) @panic("partition binding lost; DMA retained");
        if (self.readonly and (op == 0x27001 or op == 0x27002)) return -13;
        switch (op) {
            0x27006 => {
                if (b != 32 or length != 0) return -22;
                if (!memory.writable(a, 32)) return -14;
                var info: [32]u8 = @splat(0);
                std.mem.writeInt(u64, info[0..8], 512, .little);
                std.mem.writeInt(u64, info[8..16], count, .little);
                std.mem.writeInt(u64, info[16..24], if (self.readonly) 1 else 7, .little);
                memory.publish(a, &info);
                return 0;
            },
            0x27004, 0x27002 => {
                if (a != 0 or b != 0 or length != 0) return -22;
                if (op == 0x27004) {
                    self.revoke(driver);
                    self.phase = .closed;
                } else if (!driver.device.flush()) return self.fail(driver);
                return 0;
            },
            0x27000, 0x27001 => {
                if (a >= count or length != 512) return -22;
                var bytes: [512]u8 = undefined;
                if (op == 0x27000) {
                    if (!memory.writable(b, 512)) return -14;
                    driver.device.read(first + a, &bytes);
                    memory.publish(b, &bytes);
                } else {
                    if (!memory.read(b, &bytes)) return -14;
                    if (!driver.device.write(first + a, &bytes)) return self.fail(driver);
                }
                return 512;
            },
            else => return -22,
        }
    }

    fn fail(self: *Owner, driver: anytype) i64 {
        self.revoke(driver);
        return -5;
    }
};
