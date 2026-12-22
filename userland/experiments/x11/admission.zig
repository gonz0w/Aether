// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");

test "native Xauthority consumer passes the existing application loader" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "userland/build/x11/authority.elf", std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
    defer std.testing.allocator.free(bytes);
    const image = try elf.parseApplication(bytes);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |segment| {
        pages += (segment.address % 4096 + segment.memsz + 4095) / 4096;
    }
    std.debug.print("Xauthority: {d} bytes, {d} pages including startup\n", .{ bytes.len, pages });
    bytes[0] = 0;
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(bytes));
}

test "native XCB link witness passes the existing application loader" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "userland/build/x11/xcb-link.elf", std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
    defer std.testing.allocator.free(bytes);
    const image = try elf.parseApplication(bytes);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |segment| {
        pages += (segment.address % 4096 + segment.memsz + 4095) / 4096;
    }
    std.debug.print("XCB link witness: {d} bytes, {d} pages including startup\n", .{ bytes.len, pages });
    bytes[0] = 0;
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(bytes));
}
