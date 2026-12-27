// SPDX-License-Identifier: BSD-2-Clause
//! Fixed private network roles for the explicitly selected desktop image.
const std = @import("std");
pub const driver: usize = 9;
pub const protocol: usize = 10;
pub const client: usize = 11;
pub const channel_first: usize = 12;
pub const channel_end: usize = 16;
pub fn role(slot: usize) bool {
    return slot >= driver and slot <= client;
}
pub fn reserved(index: usize) bool {
    return index >= channel_first and index < channel_end;
}
pub fn endpoint(index: usize, end: usize) u64 {
    return 0xd1000000 | (@as(u64, @intCast(index)) << 16) | 0x100 | (end + 1);
}
pub fn pair(slot: usize) ?[2]u64 {
    return switch (slot) {
        driver => .{ endpoint(12, 0), endpoint(13, 1) },
        protocol => .{ endpoint(13, 0), endpoint(12, 1) },
        client => .{ endpoint(15, 0), endpoint(14, 1) },
        else => null,
    };
}
// The complete pair is checked before transferring either endpoint.
pub fn owns(channels: anytype, slot: usize, reader: u64, writer: u64) bool {
    const p = pair(slot) orelse return false;
    if (reader != p[0] or writer != p[1] or channels.len < channel_end) return false;
    const a: usize = @intCast((reader >> 16) & 255);
    const b: usize = @intCast((writer >> 16) & 255);
    return channels[a].lookup(slot, reader) == 0 and channels[b].lookup(slot, writer) == 1;
}
pub fn launch(channels: anytype, states: anytype, owner: usize, epoch: u64, slot: usize, reader: u64, writer: u64) bool {
    if (epoch != 1 or !role(slot) or states.len <= client or states[slot].generation != 0 or states[slot].admitted) return false;
    const p = pair(slot).?;
    if (reader != p[0] or writer != p[1]) return false;
    if (channels.len < channel_end) return false;
    for ([_]u64{ reader, writer }, 0..) |cap, end| {
        const index: usize = @intCast((cap >> 16) & 255);
        if (channels[index].lookup(owner, cap) != end) return false;
    }
    if (slot == driver) {
        if (states[protocol].admitted or states[client].admitted) return false;
    } else {
        const d = &states[driver];
        if (!d.admitted or d.terminal or d.generation != 1 or !owns(channels, driver, d.channel_cap, d.channel_reply_cap)) return false;
    }
    if (slot == protocol) {
        for ([_]u64{ endpoint(14, 0), endpoint(15, 1) }) |cap| {
            const index: usize = @intCast((cap >> 16) & 255);
            if (channels[index].lookup(owner, cap) == null) return false;
        }
    }
    if (slot == client) {
        const service = &states[protocol];
        if (!service.admitted or service.terminal or service.generation != 1 or
            !owns(channels, protocol, service.channel_cap, service.channel_reply_cap) or
            channels[14].lookup(protocol, endpoint(14, 0)) != 0 or
            channels[15].lookup(protocol, endpoint(15, 1)) != 1) return false;
    }
    return true;
}
// Every admitted role contributes exactly one confirmed reclaim. An unused
// role contributes none, allowing checked partial-startup cleanup.
pub fn retired(states: anytype) ?u64 {
    var count: u64 = 0;
    for (driver..client + 1) |slot| {
        if (slot >= states.len) continue;
        const s = states[slot];
        if (s.generation > 1 or s.admitted) return null;
        count += s.generation;
    }
    return count;
}

pub const Created = struct { status: i64, writer: u64 = 0 };
// A reserved channel may be admitted once for the entire boot. Closing it
// never makes its generation available to another network or desktop worker.
pub fn create(channels: anytype, owner: usize) Created {
    if (channels.len < channel_end) return .{ .status = -28 };
    for (channels[channel_first..channel_end]) |*c| {
        if (c.generation != 0) continue;
        const rc = c.createSession(owner);
        return .{ .status = rc, .writer = if (rc >= 0) c.cap(1) else 0 };
    }
    return .{ .status = -28 };
}

pub fn configPage(network: bool, slate: bool, selector: u64, offset: u64, staging: bool, loaned: bool, manager_admitted: bool) bool {
    if (offset != 0 or staging or loaned or manager_admitted) return false;
    return if (network) slate and selector == 10 else !slate and selector == 7;
}
