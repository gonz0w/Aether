// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");
test "actual MFL peer and Go channel client fit existing application limits" {
    for ([_][]const u8{ "peer.elf", "go.elf" }) |name| {
        const b = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, name, std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
        defer std.testing.allocator.free(b);
        const image = try elf.parseApplication(b);
        var pages: usize = 16;
        for (image.segments[0..image.count]) |seg| {
            pages += (seg.address % 4096 + seg.memsz + 4095) / 4096;
        }
        try std.testing.expect(pages <= 640);
        std.debug.print("MFL {s}: {d} bytes {d} pages\n", .{ name, b.len, pages });
        b[0] = 0;
        try std.testing.expectError(error.InvalidImage, elf.parseApplication(b));
    }
}
