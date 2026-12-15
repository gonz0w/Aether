// SPDX-License-Identifier: BSD-2-Clause
//! Run with the real package disk and three-row Owner reference. See DEVELOPMENT-IMAGE.md.
const std = @import("std");
const c = @import("contract");
const check = std.testing.expect;
test "real disk, cold executable and legacy rows" {
    const src = @embedFile("media");
    const prefix = @embedFile("baseline");
    try check(c.validDisk(src));
    try check(!c.validDisk(src[0 .. src.len - 1]));
    var raw = src[0..src.len].*;
    const exe = raw[64..][0..296016];
    try check(c.matchesDiskExecutable(prefix, exe));
    try check(!c.matchesDiskExecutable(prefix, exe[0 .. exe.len - 1]));
    try check(!c.matchesDiskExecutable(prefix[0 .. prefix.len - 1], exe));
    for ((try c.parseDiskDevelopment(prefix)).members[16..]) |m| {
        try check(c.matchesDiskExecutable(prefix, prefix[m.offset..][0..m.length]));
    }
    for ([_]usize{ 0, 63, 64, 296079, 296080, 333204, 333205, 333311 }) |i| {
        raw[i] ^= 1;
        try check(!c.validDisk(&raw));
        if (i >= 64 and i < 296080) try check(!c.matchesDiskExecutable(prefix, exe));
        raw[i] ^= 1;
    }
}
