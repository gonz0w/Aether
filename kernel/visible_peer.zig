// SPDX-License-Identifier: BSD-2-Clause
//! Second scheduler instance on the same BSP. No independent IRQ or disk setup.
const std = @import("std");
const native = @import("arch/x86_64/native_c.zig");
const Frame = @import("arch/x86_64/context.zig").Frame;
const limine = @import("limine.zig");

pub const panic = std.debug.FullPanic(fail);
fn fail(message: []const u8, _: ?usize) noreturn {
    const serial = @import("arch/x86_64/serial.zig");
    serial.write("AETHER PANIC: ");
    serial.write(message);
    serial.write("\n");
    serial.halt();
}

export fn visible_prepare(p: u64, v: u64, bytes: [*]const u8, size: usize, fb: *const limine.Framebuffer, hhdm: u64, map: *const limine.MemoryResponse, reserved: u64) void {
    native.prepareVisiblePeer(p, v, bytes[0..size], fb.*, hhdm, map, reserved);
}
export fn visible_interrupt(frame: *const Frame) *const Frame {
    return native.exception(frame);
}
export fn visible_resume(op: u64, word: u64, page: *[4096]u8) *const Frame {
    return native.resumeVisiblePeer(op, word, page);
}
