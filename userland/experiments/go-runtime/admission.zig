// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");

fn read(name: []const u8) ![]u8 {
    return std.Io.Dir.cwd().readFileAlloc(std.testing.io, name, std.testing.allocator, .limited(elf.application_limits.file_bytes + 1));
}

test "freestanding Go fits the unchanged application profile only with mapped TLS" {
    const raw = try read("raw");
    defer std.testing.allocator.free(raw);
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(raw));

    const bytes = try read("aether.elf");
    defer std.testing.allocator.free(bytes);
    const image = try elf.parseApplication(bytes);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |s| {
        pages += (s.address % 4096 + s.memsz + 4095) / 4096;
    }
    // No runtime mappings or secondary stacks outside these loads and startup.
    try std.testing.expect(pages <= 640);
    std.debug.print("Go: {d} file bytes, {d} pages including startup, entry 0x{x}\n", .{ bytes.len, pages, image.entry });
    // Moving the template outside all LOADs must invalidate the image.
    const tls = 64 + 5 * 56;
    std.mem.writeInt(u64, bytes[tls + 16 ..][0..8], 0x500000, .little);
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(bytes));
}
