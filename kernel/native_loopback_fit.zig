// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const launch = @import("native_launch.zig");
const elf = @import("native_elf.zig");

test "native loopback admission" {
    const raw = @embedFile("bundle");
    const restart = std.mem.eql(u8, raw[0..8], "AENFW002");
    const firewall = restart or std.mem.eql(u8, raw[0..8], "AENFW001");
    const udp = std.mem.eql(u8, raw[0..8], "AENPG001");
    if (!udp and !firewall) try std.testing.expectEqualStrings("AENIN001", raw[0..8]);
    const bundle = try if (restart) launch.firewallRestartBundle(raw) else if (firewall) launch.firewallBundle(raw) else launch.bundle(raw);
    for (bundle.images[0..if (udp or firewall) 3 else 2], 0..) |bytes, slot| {
        const image = try elf.parse(bytes);
        try launch.layout(&image);
        const pages = try launch.backingPages(&image);
        try std.testing.expect(pages <= 128);
        std.debug.print("slot {d} has {d} bytes and uses {d}/128 pages\n", .{ slot, bytes.len, pages });
    }
    if (firewall) {
        for ([_]usize{ 3, 4 }) |slot| {
            const image = try elf.parse(bundle.images[2]);
            const pages = try launch.backingPages(&image);
            try std.testing.expect(pages <= 128);
            std.debug.print("slot {d} has {d} bytes and uses {d}/128 pages\n", .{ slot, bundle.images[2].len, pages });
        }
    }
}
