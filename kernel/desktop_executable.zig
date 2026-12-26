// SPDX-License-Identifier: BSD-2-Clause
// Supervisor-private upload into the reserved desktop cache. A generation
// selects a single immutable snapshot once the last byte has been checked.
const std = @import("std");
const elf = @import("native_elf.zig");
const launch = @import("native_launch.zig");

pub const Upload = struct {
    generation: u32 = 0,
    size: usize = 0,
    used: usize = 0,
    sealed: bool = false,

    pub fn matches(self: Upload, grant: u64) bool {
        return self.size != 0 and grant == (@as(u64, 1) << 32) | self.generation;
    }
    pub fn begin(self: *Upload, length: u64) i64 {
        if (length == 0 or length > elf.desktop_limits.file_bytes) return -22;
        if (self.size != 0) return -16;
        if (self.generation == std.math.maxInt(u32)) return -28;
        self.generation += 1;
        self.size = @intCast(length);
        return (@as(i64, 1) << 32) | self.generation;
    }
    pub fn accepts(self: Upload, offset: u64, length: u64) bool {
        return !self.sealed and offset == self.used and length != 0 and length <= 65536 and length <= self.size - self.used;
    }
    pub fn seal(self: *Upload, bytes: []const u8) error{InvalidImage}!elf.Image {
        if (self.sealed or self.size == 0 or self.used != self.size or bytes.len != self.size) return error.InvalidImage;
        const image = try elf.parseDesktop(bytes);
        launch.layout(&image) catch return error.InvalidImage;
        self.sealed = true;
        return image;
    }
    pub fn revoke(self: *Upload, bytes: []u8) void {
        @memset(bytes[0..self.size], 0);
        self.* = .{ .generation = self.generation };
    }
};

test "only sequential complete snapshots seal and a retired grant never revives" {
    var upload = Upload{};
    var buffer = [_]u8{7} ** 128;
    try std.testing.expectEqual(-22, upload.begin(0));
    try std.testing.expectEqual(-22, upload.begin(elf.desktop_limits.file_bytes + 1));
    const grant: u64 = @intCast(upload.begin(buffer.len));
    try std.testing.expect(upload.matches(grant));
    try std.testing.expectEqual(-16, upload.begin(1));
    try std.testing.expect(!upload.accepts(0, 0) and !upload.accepts(1, 128));
    try std.testing.expect(upload.accepts(0, 32));
    upload.used += 32;
    try std.testing.expect(!upload.accepts(32, 97) and !upload.accepts(31, 1));
    try std.testing.expectError(error.InvalidImage, upload.seal(&buffer));
    upload.used = buffer.len;
    try std.testing.expectError(error.InvalidImage, upload.seal(&buffer));
    try std.testing.expect(!upload.sealed);
    upload.revoke(&buffer);
    try std.testing.expect(!upload.matches(grant) and std.mem.allEqual(u8, &buffer, 0));
    try std.testing.expect(upload.begin(80000) > 0 and !upload.matches(grant));
    try std.testing.expect(!upload.accepts(0, 65537) and upload.accepts(0, 65536));
    upload = .{ .generation = std.math.maxInt(u32) };
    try std.testing.expectEqual(-28, upload.begin(32));
}
