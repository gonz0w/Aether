// SPDX-License-Identifier: BSD-2-Clause
// Immutable local profile geometry; numeric labels alone never authorize.
const std = @import("std");
pub const domain_count = 11;
pub const engine_slot = 0;
pub const owner_slot = 10;
pub const process_count = 9;
pub const backing_pages = 8192 + process_count * application_pages + mawk_owner_pages;
pub const channel_count = 20;
pub const process_channels = 18;
pub const controller_limit = 8192;
// Selected only by the separate ABI30 boot owner; no dynamic allocation grant.
pub const owner_data_base = 0x900000;
pub const owner_data_bytes = 8192;
pub const bytecount_snapshot_base = 0x904000;
pub const bytecount_snapshot_bytes = 48 * 1024;
pub const owner_code_limit = 132 * 1024;
pub const cc_owner_code_limit = 168 * 1024;
pub const owner_stack_pages = 4;
pub const owner_stack_base = 0x7fe000;
pub const owner_stack_top = 0x802000;
// Complete ABI31 owner measured at39,376 bytes; twelve RX pages give about25% headroom.
// Old profile limits remain in their exact selectors.
pub const owner_stack_code_limit = 49152;
// Closed native-zsh-external capacity; old selectors above stay exact.
pub const zsh_external_owner_code_limit = 73728;
// Closed issue158 writer/reader selection; never inferred from envelope bytes.
pub const zsh_home_redirection_owner_code_limit = 81920;
pub const zsh_operator_note_owner_code_limit = 90112;
pub const zsh_external_owner_stack_pages = 3;
pub const zsh_external_owner_stack_base = 0x7ff000;
pub const Error = error{InvalidComposition};

pub fn process(slot: usize) bool {
    return slot > engine_slot and slot < owner_slot;
}
pub fn threaded(slot: usize) bool {
    return slot == engine_slot;
}
pub fn pages(slot: usize) Error!usize {
    if (slot >= domain_count) return error.InvalidComposition;
    return if (slot == engine_slot) 8192 else 128;
}
pub fn firstPage(slot: usize) Error!usize {
    _ = try pages(slot);
    return if (slot == engine_slot) 0 else 8192 + (slot - 1) * 128;
}
// One selected composition, not a global ordinary-process quota change.
pub const application_pages = 640;
pub const application_backing_pages = 8192 + process_count * application_pages + 128;
pub const owner_pages = 208;
pub const make_owner_pages = 320;
pub const cc_owner_pages = 392;
pub const cc_backing_pages = 8192 + process_count * application_pages + cc_owner_pages;
pub const make_backing_pages = 8192 + process_count * application_pages + make_owner_pages;
pub const mawk_owner_pages = owner_pages;
pub const mawk_application_backing_pages = application_backing_pages + mawk_owner_pages - 128;
pub fn applicationPages(slot: usize) Error!usize {
    _ = try pages(slot);
    return if (process(slot)) application_pages else try pages(slot);
}
pub fn applicationFirstPage(slot: usize) Error!usize {
    _ = try applicationPages(slot);
    return if (slot == engine_slot) 0 else if (slot == owner_slot) 8192 + process_count * application_pages else 8192 + (slot - 1) * application_pages;
}
pub fn mawkApplicationPages(slot: usize) Error!usize {
    return if (slot == owner_slot) mawk_owner_pages else try applicationPages(slot);
}
pub const ChannelRange = struct { first: usize, end: usize };
// A format/role restriction only: the enforcing operation must also check the
// current owner, live generation and actual endpoint holder/direction.
pub fn channelRange(factory: u64) ?ChannelRange {
    return switch (factory) {
        0xd001 => .{ .first = 0, .end = process_channels },
        0xd002 => .{ .first = process_channels, .end = channel_count },
        else => null,
    };
}
test "import partitions and channel ranges fit the fixed pool" {
    var stop: usize = 0;
    for (0..domain_count) |slot| {
        try std.testing.expectEqual(stop, try applicationFirstPage(slot));
        stop += try mawkApplicationPages(slot);
    }
    try std.testing.expectEqual(@as(usize, 14160), stop);
    try std.testing.expect(stop <= 16384);
    try std.testing.expectEqual(@as(usize, 18), channelRange(0xd001).?.end);
    try std.testing.expectEqual(@as(usize, 18), channelRange(0xd002).?.first);
    try std.testing.expectEqual(@as(usize, 20), channelRange(0xd002).?.end);
    try std.testing.expectError(error.InvalidComposition, applicationPages(domain_count));
}
test "import guarded stack fits the unchanged Owner backing" {
    try std.testing.expectEqual(@as(usize, 4), owner_stack_pages);
    try std.testing.expectEqual(@as(usize, 0x7fe000), owner_stack_base);
    try std.testing.expectEqual(@as(usize, 0x802000), owner_stack_top);
    try std.testing.expectEqual(owner_stack_top, owner_stack_base + owner_stack_pages * 4096);
    const maximum_mapped = owner_code_limit / 4096 + owner_stack_pages + 8 + 1 + 1 + 2 * 68 + 24;
    try std.testing.expectEqual(@as(usize, 207), maximum_mapped);
    try std.testing.expect(maximum_mapped <= owner_pages);
    try std.testing.expectEqual(@as(usize, 3), zsh_external_owner_stack_pages);
    try std.testing.expectEqual(@as(usize, 0x7ff000), zsh_external_owner_stack_base);
}

test "Make development capacity keeps 318 mappings and two slack pages in the same pool" {
    const mapped = owner_code_limit / 4096 + owner_stack_pages + 8 + 1 + 192 + 80;
    try std.testing.expectEqual(@as(usize, 318), mapped);
    try std.testing.expectEqual(@as(usize, 2), make_owner_pages - mapped);
    try std.testing.expectEqual(@as(usize, 14272), make_backing_pages);
    try std.testing.expectEqual(@as(usize, 2112), 16384 - make_backing_pages);
}

test "compiler development capacity fits its expanded reference in the same pool" {
    const mapped = cc_owner_code_limit / 4096 + owner_stack_pages + 8 + 1 + 240 + 80;
    try std.testing.expectEqual(@as(usize, 375), mapped);
    try std.testing.expectEqual(@as(usize, 32), cc_owner_pages - 360);
    try std.testing.expectEqual(@as(usize, 17), cc_owner_pages - mapped);
    try std.testing.expectEqual(@as(usize, 14344), cc_backing_pages);
    try std.testing.expectEqual(@as(usize, 2040), 16384 - cc_backing_pages);
}
