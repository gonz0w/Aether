// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const elf = @import("native_elf");

test "ordinary Go image uses existing admission and rejects invalid TLS" {
    const allocator = std.testing.allocator;
    const raw = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "raw", allocator, .limited(1024 * 1024));
    defer allocator.free(raw);
    try std.testing.expectError(error.InvalidImage, elf.parse(raw));
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "aether.elf", allocator, .limited(1024 * 1024));
    defer allocator.free(bytes);
    const image = try elf.parse(bytes);
    var pages: usize = 16;
    for (image.segments[0..image.count]) |segment|
        pages += (segment.address % 4096 + segment.memsz + 4095) / 4096;
    try std.testing.expect(pages <= 128);
    try elf.applicationWindow(&image);
    // Admission itself is stateless. Repeating it consumes no backing or grant.
    try std.testing.expectEqual(image.entry, (try elf.parse(bytes)).entry);
    std.debug.print("Go: ordinary file={d} pages={d} entry=0x{x}\n", .{ bytes.len, pages, image.entry });
    const tls_address = std.mem.readInt(u64, bytes[344 + 16 ..][0..8], .little);
    std.mem.writeInt(u64, bytes[344 + 16 ..][0..8], 0x500000, .little);
    try std.testing.expectError(error.InvalidImage, elf.parse(bytes));
    std.mem.writeInt(u64, bytes[344 + 16 ..][0..8], tls_address, .little);
    var load_end: usize = 0;
    for (image.segments[0..image.count]) |segment|
        load_end = @max(load_end, segment.offset + segment.filesz);
    try std.testing.expectError(error.InvalidImage, elf.parse(bytes[0 .. load_end - 1]));
}
