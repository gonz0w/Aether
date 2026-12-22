// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");

test "software rendering and bitmap fonts fit the unchanged loader" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "userland/build/xvfb-deps/dependency-link.elf", std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
    defer std.testing.allocator.free(bytes);
    const image = try elf.parseApplication(bytes);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |s| pages += (s.address % 4096 + s.memsz + 4095) / 4096;
    std.debug.print("Xvfb dependencies: {d} bytes, {d} pages including startup\n", .{ bytes.len, pages });
    bytes[0] = 0;
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(bytes));
}
