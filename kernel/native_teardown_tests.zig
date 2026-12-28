// SPDX-License-Identifier: BSD-2-Clause
// Keep native_c's transitive imports inside the kernel module.
test "native teardown, native lifecycle, native pool, native fault, native fork, native restart and native router imports" {
    _ = @import("arch/x86_64/native_c.zig");
}

// Static ABI check only. The host never enters the x86 interrupt stubs.
test "native router assembly saves and restores the general registers in Frame order" {
    const std = @import("std");
    const Frame = @import("arch/x86_64/context.zig").Frame;
    const assembly = @embedFile("arch/x86_64/protection.S");
    const entry = std.mem.indexOf(u8, assembly, "exception_common:") orelse return error.MissingEntry;
    const fields = std.meta.fields(Frame);
    const count = @offsetOf(Frame, "vector") / @sizeOf(u64);
    var lines = std.mem.tokenizeAny(u8, assembly[entry..], " \t\r\n");
    try std.testing.expectEqualStrings("exception_common:", lines.next().?);
    try std.testing.expectEqualStrings("cld", lines.next().?);
    inline for (0..count) |i| {
        try std.testing.expectEqualStrings("pushq", lines.next().?);
        try std.testing.expectEqualStrings("%" ++ fields[count - 1 - i].name, lines.next().?);
    }
    // The incoming stack becomes the argument. The returned frame becomes
    // the restore stack, which may belong to a different task.
    for ([_][]const u8{ "movq", "%rsp,", "%rdi", "andq", "$-16,", "%rsp", "call", "protection_exception", "movq", "%rax,", "%rsp", ".global", "restore_registers", "restore_registers:" }) |token| {
        try std.testing.expectEqualStrings(token, lines.next().?);
    }
    inline for (fields[0..count]) |field| {
        try std.testing.expectEqualStrings("popq", lines.next().?);
        try std.testing.expectEqualStrings("%" ++ field.name, lines.next().?);
    }
    for ([_][]const u8{ "addq", "$16,", "%rsp", "iretq" }) |token| {
        try std.testing.expectEqualStrings(token, lines.next().?);
    }
}
