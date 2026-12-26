// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");
test "installed X.Org uses the unchanged application admission" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "zig-out/installed/Xvfb", std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
    defer std.testing.allocator.free(bytes);
    const image = try elf.parseApplication(bytes);
    try elf.applicationWindow(&image);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |segment| pages += (segment.address % 4096 + segment.memsz + 4095) / 4096;
    try std.testing.expect(pages <= elf.application_limits.pages);
    try std.testing.expectError(error.InvalidImage, elf.parseWithLimits(bytes, .{ .file_bytes = bytes.len - 1, .pages = elf.application_limits.pages }));
    std.debug.print("installed X.Org {d} bytes, {d} pages including startup, application cap {d}\n", .{ bytes.len, pages, elf.application_limits.pages });
}
