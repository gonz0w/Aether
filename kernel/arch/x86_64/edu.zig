// SPDX-License-Identifier: BSD-2-Clause
//! One-shot Q35 fixture. No memory or device is handed back after the test.
const std = @import("std");
const serial = @import("serial.zig");
const Page = [512]u64;
var cpu: [4]Page align(4096) = @splat(@splat(0));
var iommu: [5]Page align(4096) = @splat(@splat(0));
var buffer: [4096]u8 align(4096) = @splat(0);
var guard: [4096]u8 align(4096) = @splat(0);
var idt: [256]u128 align(16) = @splat(0);
var physical: u64 = 0;
var virtual: u64 = 0;
const sid = 5 << 3;
const bar = 0x400000;
const vtd = 0x401000;
const apic = 0x402000;
const iova = 0x1000;
const local = 0x40000;
const count: *volatile u32 = &edu_count;
const status: *volatile u32 = &edu_status;
export var edu_count: u32 = 0;
export var edu_status: u32 = 0;
extern fn edu_tables(*const [10]u8) void;
extern fn edu_msi() void;
extern fn edu_spurious() void;

fn pa(ptr: anytype) u64 {
    return physical + (@intFromPtr(ptr) - virtual);
}
fn out32(port: u16, value: u32) void {
    asm volatile ("outl %[v], %[p]"
        :
        : [v] "{eax}" (value),
          [p] "{dx}" (port),
    );
}
fn select(offset: u8) u16 {
    out32(0xcf8, 0x80000000 | (sid << 8) | @as(u32, offset & 0xfc));
    return 0xcfc + @as(u16, offset & 2);
}
fn config(offset: u8) u32 {
    return asm volatile ("inl %[p], %[v]"
        : [v] "={eax}" (-> u32),
        : [p] "{dx}" (select(offset)),
    );
}
fn set16(offset: u8, value: u16) void {
    asm volatile ("outw %[v], %[p]"
        :
        : [v] "{ax}" (value),
          [p] "{dx}" (select(offset)),
    );
}
fn finish(code: u32) noreturn {
    asm volatile ("cli");
    if (config(0) == 0x11e81234) set16(4, 0x400);
    out32(0xf4, code);
    serial.halt();
}
fn check(ok: bool, message: []const u8) void {
    if (!ok) {
        serial.write("EDU FAIL ");
        serial.write(message);
        serial.write("\n");
        finish(0x11);
    }
}
fn dword(addr: usize) *volatile u32 {
    return @ptrFromInt(addr);
}
fn quad(addr: usize) *volatile u64 {
    return @ptrFromInt(addr);
}
fn msr(index: u32) u32 {
    return asm volatile ("rdmsr"
        : [lo] "={eax}" (-> u32),
        : [i] "{ecx}" (index),
        : .{ .edx = true });
}
fn map(hhdm: u64, address: u32) void {
    const cr4 = asm volatile ("mov %%cr4, %[v]"
        : [v] "=r" (-> u64),
    );
    check(cr4 & 0x21000 == 0 and msr(0xc0000080) & 0x800 != 0 and msr(0x277) >> 24 == 0, "paging/NX/UC");
    check(msr(0x1b) & 0xfffffc00 == 0xfee00800, "xAPIC");
    const cr3 = asm volatile ("mov %%cr3, %[v]"
        : [v] "=r" (-> u64),
    );
    const inherited: *const Page = @ptrFromInt(hhdm + (cr3 & 0x000ffffffffff000));
    for (256..512) |i| cpu[0][i] = inherited[i] & ~@as(u64, 4);
    cpu[0][0] = pa(&cpu[1]) | 3;
    cpu[1][0] = pa(&cpu[2]) | 3;
    cpu[2][2] = pa(&cpu[3]) | 3;
    // Supervisor, writable, uncacheable PAT index 3, NX.
    for ([_]u64{ address, 0xfed90000, 0xfee00000 }, 0..) |base, i| cpu[3][i] = base | 0x800000000000001b;
    asm volatile ("mov %[v], %%cr3"
        :
        : [v] "r" (pa(&cpu)),
        : .{ .memory = true });
}
fn wait(reg: *volatile u32, mask: u32, expected: u32, message: []const u8) void {
    for (0..10_000_000) |_| {
        if (reg.* & mask == expected) return;
        asm volatile ("pause");
    }
    check(false, message);
}
fn fence() void {
    asm volatile ("mfence" ::: .{ .memory = true });
}
fn isolate() void {
    check(dword(vtd).* != 0 and dword(vtd + 0x1c).* == 0, "VT-d reset");
    const cap = quad(vtd + 8).*;
    check(cap & 0x200 != 0 and (cap >> 24) & 0x3ff == 0x22 and (cap >> 40) & 0xff == 0 and (quad(vtd + 16).* >> 8) & 0x3ff == 15, "VT-d layout");
    check(pa(&buffer) != iova and pa(&guard) != iova and pa(&guard) < 1 << 28, "DMA addresses");
    // Bus 0, device 5 function 0, domain 1, AW=1 (three levels).
    iommu[0][0] = pa(&iommu[1]) | 1;
    iommu[1][2 * sid] = pa(&iommu[2]) | 1;
    iommu[1][2 * sid + 1] = 0x101;
    iommu[2][0] = pa(&iommu[3]) | 3;
    iommu[3][0] = pa(&iommu[4]) | 3;
    iommu[4][iova >> 12] = pa(&buffer) | 3;
    fence();
    quad(vtd + 0x20).* = pa(&iommu);
    dword(vtd + 0x18).* = 1 << 30;
    wait(dword(vtd + 0x1c), 1 << 30, 1 << 30, "root");
    dword(vtd + 0x18).* = 1 << 31;
    wait(dword(vtd + 0x1c), 1 << 31, 1 << 31, "translation");
    check(dword(vtd + 0x34).* == 0, "initial fault");
}
fn gate(handler: *const fn () callconv(.c) void) u128 {
    const addr: u128 = @intFromPtr(handler);
    return (addr & 0xffff) | 0x8e0000080000 | ((addr & 0xffff0000) << 32) | ((addr >> 32) << 64);
}
fn interrupts() void {
    serial.out(0x21, 255);
    serial.out(0xa1, 255);
    idt[0x51] = gate(edu_msi);
    idt[255] = gate(edu_spurious);
    var desc: [10]u8 = undefined;
    std.mem.writeInt(u16, desc[0..2], 4095, .little);
    std.mem.writeInt(u64, desc[2..10], @intFromPtr(&idt), .little);
    edu_tables(&desc);
    check(dword(apic + 0x20).* == 0, "APIC ID");
    dword(apic + 0x320).* = 1 << 16;
    dword(apic + 0x80).* = 0;
    dword(apic + 0xf0).* = 0x1ff;
    const m: u8 = @truncate(config(0x34));
    check(m >= 0x40 and m <= 0xf0 and m & 3 == 0 and config(m) & 0x018100ff == 0x00800005, "64-bit MSI");
    out32(select(m + 4), 0xfee00000);
    out32(select(m + 8), 0);
    set16(m + 12, 0x51);
    set16(m + 2, 1);
    set16(4, 0x406);
    check(config(4) & 0x406 == 0x406 and config(m) & 0x10000 != 0, "enable MSI/master");
}
fn transfer(src: u64, dst: u64, command: u32) void {
    fence();
    quad(bar + 0x80).* = src;
    quad(bar + 0x88).* = dst;
    quad(bar + 0x90).* = 256;
    quad(bar + 0x98).* = command;
    wait(dword(bar + 0x98), 1, 0, "DMA timeout");
    fence();
}
fn denied(target: u64, page: *[4096]u8) void {
    @memset(page, 0xa5);
    transfer(local, target, 3);
    const info = quad(vtd + 0x228).*;
    check(dword(vtd + 0x34).* == 2 and quad(vtd + 0x220).* == target and info >> 62 == 2 and info & 0xffff == sid, "VT-d write fault");
    const bytes: *volatile [4096]u8 = page;
    for (0..4096) |i| check(bytes[i] == 0xa5, "denied DMA changed RAM");
    dword(vtd + 0x22c).* = 1 << 31;
    check(dword(vtd + 0x34).* == 0, "fault clear");
}
pub fn experiment(hhdm: u64, base: u64, va: u64) noreturn {
    asm volatile ("cli");
    physical = base;
    virtual = va;
    check(config(0) == 0x11e81234, "PCI identity");
    set16(4, 0x402);
    const address = config(0x10);
    check(config(4) & 6 == 2 and address >= 0x10000000 and address < 0xfec00000 and address & 0xfffff == 0, "PCI BAR0");
    serial.write("EDU PCI 00:05.0\n");
    map(hhdm, address);
    check(dword(bar).* == 0x010000ed, "EDU ID");
    dword(bar + 4).* = 0x12345678;
    check(dword(bar + 4).* == 0xedcba987, "MMIO inversion");
    serial.write("EDU MMIO PASS\n");
    isolate();
    serial.write("EDU VTD ON\n");
    interrupts();
    for (0..256) |i| buffer[i] = @intCast(i);
    transfer(iova, local, 1);
    @memset(&buffer, 0);
    asm volatile ("sti" ::: .{ .memory = true });
    transfer(local, iova, 7);
    wait(count, 0xffffffff, 1, "MSI timeout");
    asm volatile ("cli" ::: .{ .memory = true });
    check(status.* == 0x100 and count.* == 1 and dword(bar + 0x24).* == 0 and dword(apic + 0x120).* & (1 << 17) == 0, "MSI ack/EOI");
    serial.write("EDU MSI PASS\n");
    const bytes: *volatile [4096]u8 = &buffer;
    for (0..256) |i| check(bytes[i] == i, "round trip");
    check(dword(vtd + 0x34).* == 0, "allowed DMA fault");
    serial.write("EDU DMA PASS\n");
    denied(pa(&guard), &guard);
    serial.write("EDU UNMAPPED PASS\n");
    iommu[4][iova >> 12] = 0;
    fence();
    quad(vtd + 0xf8).* = (1 << 63) | (1 << 60);
    wait(dword(vtd + 0xfc), 0x86000000, 0x02000000, "IOTLB invalidate");
    denied(iova, &buffer);
    serial.write("EDU REVOKED PASS\n");
    set16(4, 0x400);
    set16(@as(u8, @truncate(config(0x34))) + 2, 0);
    check(config(4) & 6 == 0, "master off");
    serial.write("EDU PASS\n");
    finish(0x10);
}
