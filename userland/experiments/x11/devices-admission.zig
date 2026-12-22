// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");

test "devices Xvfb link is reported against the unchanged application caps" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "userland/build/xvfb-devices/Xvfb.elf", std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
    defer std.testing.allocator.free(bytes);
    const image = try elf.parseApplication(bytes);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |s| pages += (s.address % 4096 + s.memsz + 4095) / 4096;
    std.debug.print("Xvfb link: {d} file bytes, {d} pages including startup; caps {d} bytes/{d} pages\n", .{ bytes.len, pages, elf.application_limits.file_bytes, elf.application_limits.pages });
    try std.testing.expect(bytes.len <= elf.application_limits.file_bytes);
    try std.testing.expect(pages <= elf.application_limits.pages);
    // Exercise the exact size boundaries independently of corrupting the ELF.
    const limits = elf.application_limits;
    try std.testing.expectError(error.InvalidImage, elf.parseWithLimits(bytes, .{ .file_bytes = limits.file_bytes, .pages = pages - 1 }));
    try std.testing.expectError(error.InvalidImage, elf.parseWithLimits(bytes, .{ .file_bytes = bytes.len - 1, .pages = limits.pages }));
    try std.testing.expect(pages + 256 <= 640);
    bytes[0] = 0;
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(bytes));
}
