// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");
test "native socket client fits the existing loader" {
    const b = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "client.elf", std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
    defer std.testing.allocator.free(b);
    const image = try elf.parseApplication(b);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |s| pages += (s.address % 4096 + s.memsz + 4095) / 4096;
    std.debug.print("socket client: {d} bytes, {d} pages including startup\n", .{ b.len, pages });
    b[0] = 0;
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(b));
}
