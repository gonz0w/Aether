// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const desktop = @import("desktop");

test "the packaged server and client fit their actual worker slots" {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, "native-c.bin", std.testing.allocator, .limited(3 * 1024 * 1024));
    defer std.testing.allocator.free(bytes);
    const pair = try desktop.bundle(bytes);
    const pages = try desktop.measure(pair);
    std.debug.print("Xvfb {d} pages with heap, client {d} pages, owner {d} bytes\n", .{ pages[0], pages[1], pair.supervisor.len });
    for (pair.images[0..2]) |image| {
        const offset = @intFromPtr(image.ptr) - @intFromPtr(bytes.ptr);
        const old = bytes[offset];
        bytes[offset] = 0;
        try std.testing.expectError(error.InvalidImage, desktop.measure(pair));
        bytes[offset] = old;
    }
}
