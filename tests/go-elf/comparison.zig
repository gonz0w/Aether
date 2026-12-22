// SPDX-License-Identifier: BSD-2-Clause
// Inspect only the local compiler outputs specified in README.md. Never run them.
const std = @import("std");
const elf = @import("native_elf");
const expect = std.testing.expect;

fn compare(name: []const u8, relocated: bool) !void {
    const data = try std.Io.Dir.cwd().readFileAlloc(std.testing.io, name, std.testing.allocator, .limited(4 * 1024 * 1024));
    defer std.testing.allocator.free(data);

    var reader = std.Io.Reader.fixed(data);
    const h = try std.elf.Header.read(&reader);
    try expect(h.is_64 and h.endian == .little and h.type == .EXEC and h.machine == .X86_64);
    var headers = h.iterateProgramHeadersBuffer(data);
    var pages: u64 = 16; // startup pages charged by parseWithLimits
    var low: u64 = std.math.maxInt(u64);
    var high: u64 = 0;
    var tls = false;
    while (try headers.next()) |p| {
        switch (p.p_type) {
            std.elf.PT_LOAD => {
                low = @min(low, p.p_vaddr);
                high = @max(high, p.p_vaddr + p.p_memsz);
                pages += (p.p_vaddr % 4096 + p.p_memsz + 4095) / 4096;
            },
            std.elf.PT_TLS => tls = true,
            std.elf.PT_INTERP, std.elf.PT_DYNAMIC => return error.UnexpectedDynamicLink,
            else => {},
        }
    }
    std.debug.print("{s} bytes={d} pages={d} entry=0x{x} load=[0x{x},0x{x}) tls={}\n", .{
        name, data.len, pages, h.entry, low, high, tls,
    });
    try expect(high > low and data.len <= elf.application_limits.file_bytes);
    try expect(!tls);
    try expect((low >= elf.application_low and high <= elf.application_end) == relocated);
    // Isolate format rejection before the application window check.
    try std.testing.expectError(error.InvalidImage, elf.parseWithLimits(data, elf.application_limits));
    try std.testing.expectError(error.InvalidImage, elf.parseApplication(data));
}

test "stock Linux Go images fail Aether admission even after text relocation" {
    try compare("zig-out/probe/empty.elf", false);
    try compare("zig-out/probe/write.elf", false);
    try compare("zig-out/probe/baseline.elf", false);
    try compare("zig-out/probe/direct.elf", true);
}
