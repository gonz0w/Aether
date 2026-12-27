// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");

test "the stock backend measurement must never be admitted as an Aether client" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "readonly.elf", std.testing.allocator, .limited(8 * 1024 * 1024));
    defer std.testing.allocator.free(bytes);
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(bytes));
    try std.testing.expect(bytes.len > elf.application_limits.file_bytes);
    std.debug.print("application admission refused {d} bytes (limit {d})\n", .{ bytes.len, elf.application_limits.file_bytes });
}
