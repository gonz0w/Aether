# SPDX-License-Identifier: BSD-2-Clause
"""Actual installed seat lifecycle over host state and substituted hardware.

The live mapping and device helpers are imported unchanged. Physical addresses,
CR3 reload, scheduler selection and PS/2 initialization are host substitutes.
No framebuffer, input port, guest, active profile or native timing is exercised.
"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

from test_native_cleanup import block, compiler_file_limit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_capture import run_capture


SCAFFOLD = r'''
const std = @import("std");
const Device = @import("devices");
const SeatScanout = @import("scanout");
const memory = @import("memory");
const Table = SeatScanout.Table;
const Grant = @typeInfo(@TypeOf(Device.mapping)).@"fn".params[0].type.?;
const Frame = struct {
    rax: u64 = 0, rdi: u64 = 0, rsi: u64 = 0, rdx: u64 = 0,
    r10: u64 = 0, r8: u64 = 0, r9: u64 = 0, r13: u64 = 0,
};
const Context = struct { frame: Frame = .{} };
const State = struct {
    pd: Table = @splat(0), root: Table = @splat(0), generation: u64 = 1,
    admitted: bool = true, terminal: bool = false, on_child: bool = false,
    frozen: bool = false, execution: Context = .{},
    fn context(s: *State) *Context { return &s.execution; }
};
const visible_peer = true;
const interactive = true;
var visible_epoch: u64 = 1;
var active: usize = 8;
var states: [9]State = @splat(.{});
var recovery: struct { withdrawn: bool = false } = .{};
var seat_grant: Grant = undefined;
var seat_captured = true;
var seat_lifetime: SeatScanout.Lifetime = .{};
var seat_pixels: [SeatScanout.pages][4096]u8 align(4096) = @splat(@splat(0));
var seat_scanout_tables: [2]Table align(4096) = @splat(@splat(0));
var seat_device_table: Table align(4096) = @splat(0);
var input_status: u8 = 0;
var input_value: u8 = 0;
var reads: usize = 0;
var initializes: usize = 0;
var reloads: usize = 0;
var notes: usize = 0;
const SeatIO = struct {
    pub fn input(_: *@This(), port: u16) u8 {
        reads += 1;
        require(port == 0x64 or port == 0x60);
        return if (port == 0x64) input_status else input_value;
    }
};
const SeatDevices = struct {
    pub const address = Device.address;
    pub const seatToken = Device.seatToken;
    pub const authorized = Device.authorized;
    pub const mapping = Device.mapping;
    pub const read = Device.read;
    pub fn initialize(_: *SeatIO) !Device.Drain {
        initializes += 1;
        return .{ .disabled = 0, .enabled = 0 };
    }
};
const serial = struct {
    fn write(text: []const u8) void {
        require(std.mem.startsWith(u8, text, "NATIVE PS2 "));
        notes += 1;
    }
};
fn require(ok: bool) void { std.debug.assert(ok); }
fn phys(pointer: anytype) u64 { return @intFromPtr(pointer); }
fn select() *const Frame { return &states[active].context().frame; }
fn reloadHost(address: u64) void {
    require(address == phys(&states[active].root));
    reloads += 1;
}
const shared_index = SeatScanout.address / memory.leaf_span;
const device_index = SeatDevices.address / memory.leaf_span;
fn reset(epoch: u64) void {
    states = @splat(.{});
    for (&states) |*state| state.generation = epoch;
    visible_epoch = epoch;
    active = 8;
    seat_grant = Grant.init(0x80000000, Device.bytes) catch unreachable;
    seat_lifetime = .{};
    seat_captured = true;
    recovery = .{};
    for (&seat_pixels) |*page| @memset(page, 0);
    for (&seat_scanout_tables) |*table| @memset(table, 0);
    @memset(&seat_device_table, 0);
    input_status = 0;
    input_value = 0;
    reads = 0;
    initializes = 0;
    reloads = 0;
    notes = 0;
}
fn expectInput(frame: Frame, value: i64, expected_reads: usize) !void {
    reads = 0;
    const selected = seatInput(&frame);
    try std.testing.expect(selected == &states[active].context().frame);
    try std.testing.expectEqual(value, @as(i64, @bitCast(selected.rax)));
    try std.testing.expectEqual(expected_reads, reads);
}
'''

CASES = r'''
pub fn main() !void {
    // Both binding orders publish the same split permissions and session token.
    for ([_]u64{ 1, 2 }) |epoch| {
        for ([_]usize{ 3, 8 }) |first| {
            reset(epoch);
            try std.testing.expect(!seatClean());
            bindSeat(&states[first], first);
            bindSeat(&states[11 - first], 11 - first);
            try std.testing.expectEqual(phys(&seat_scanout_tables[0]) | 7,
                states[3].pd[shared_index]);
            try std.testing.expectEqual(phys(&seat_scanout_tables[1]) | 7,
                states[8].pd[shared_index]);
            try std.testing.expectEqual(@as(u64, 0), states[3].pd[device_index]);
            try std.testing.expectEqual(phys(&seat_device_table) | 7,
                states[8].pd[device_index]);
            try std.testing.expectEqual(Device.seatToken(epoch), states[8].execution.frame.r13);
            try std.testing.expectEqual(@as(u32, @intCast(epoch)),
                std.mem.readInt(u32, seat_pixels[0][4..8], .little));
            for (0..SeatScanout.pages) |i| {
                try std.testing.expectEqual(i < SeatScanout.producer_pages,
                    seat_scanout_tables[0][i] & 2 != 0);
                try std.testing.expectEqual(i == SeatScanout.producer_pages,
                    seat_scanout_tables[1][i] & 2 != 0);
                try std.testing.expect(seat_scanout_tables[0][i] & SeatScanout.nx != 0);
            }
            try std.testing.expectEqual(@as(usize, @intFromBool(epoch == 2)), initializes);
            try std.testing.expectEqual(initializes, notes);
        }
    }
    std.debug.print("HOST SEAT binding PASS\n", .{});

    // Either retiring peer revokes both views before another input request.
    for ([_]usize{ 3, 8 }) |exiting| {
        for ([_]bool{ false, true }) |terminal| {
            reset(1);
            bindSeat(&states[3], 3);
            bindSeat(&states[8], 8);
            const survivor = 11 - exiting;
            states[survivor].terminal = terminal;
            states[4].pd[shared_index] = 42;
            for (&seat_pixels) |*page| @memset(page, 0xa5);
            retireSeat(exiting);
            try std.testing.expect(seat_lifetime.retired and seatClean());
            try std.testing.expect(!seat_lifetime.admit(0) and !seat_lifetime.admit(1));
            try std.testing.expectEqual(!terminal, states[survivor].frozen);
            try std.testing.expect(!states[exiting].frozen);
            try std.testing.expectEqual(@as(u64, 0), states[8].execution.frame.r13);
            try std.testing.expectEqual(@as(u64, 42), states[4].pd[shared_index]);
            try std.testing.expectEqual(@as(usize, 1), reloads);
            for (seat_pixels) |page| try std.testing.expect(std.mem.allEqual(u8, &page, 0));
            try expectInput(.{ .rdi = Device.seatToken(1) }, -13, 0);
            retireSeat(exiting);
            try std.testing.expect(seatClean());
        }
    }
    reset(1);
    retireSeat(4);
    try std.testing.expect(!seat_lifetime.retired and reloads == 0);
    std.debug.print("HOST SEAT retirement PASS\n", .{});

    // Every rejected caller/argument must avoid the PS/2 sampling boundary.
    for (0..7) |kind| {
        reset(1);
        switch (kind) {
            0 => active = 3,
            1 => states[8].generation = 0,
            2 => states[8].generation = 3,
            3 => states[8].admitted = false,
            4 => states[8].terminal = true,
            5 => states[8].on_child = true,
            6 => seat_lifetime.revoke(),
            else => unreachable,
        }
        try expectInput(.{ .rdi = Device.seatToken(1) }, -13, 0);
    }
    reset(2);
    try expectInput(.{ .rdi = Device.seatToken(1) }, -13, 0);
    var frame: Frame = .{ .rdi = Device.seatToken(2) };
    inline for (.{ "rsi", "rdx", "r10", "r8", "r9" }) |field| {
        @field(frame, field) = 1;
        try expectInput(frame, -22, 0);
        @field(frame, field) = 0;
    }
    recovery.withdrawn = true;
    try expectInput(frame, -11, 0);
    recovery.withdrawn = false;
    try expectInput(frame, -11, 1);
    input_status = 1;
    input_value = 0x1e;
    try expectInput(frame, 0x11e, 2);
    input_status = 0x21;
    try expectInput(frame, 0x21e, 2);
    input_status = 0x81;
    try expectInput(frame, -5, 2);
    std.debug.print("HOST SEAT input PASS\n", .{});

    // Supply the supervisor handoff, but never reset backing or tables between epochs.
    for ([_]usize{ 3, 8 }) |exiting| {
        reset(1);
        bindSeat(&states[3], 3);
        bindSeat(&states[8], 8);
        const old = states[8].execution.frame.r13;
        const mappings = seat_scanout_tables;
        const devices = seat_device_table;
        for (&seat_pixels) |*page| @memset(page, 0xa5);
        input_status = 0x81;
        input_value = 0x1e;
        try expectInput(.{ .rdi = old }, -5, 2);
        retireSeat(exiting);
        try std.testing.expect(seatClean());
        try expectInput(.{ .rdi = old }, -13, 0);

        visible_epoch = 2;
        seat_lifetime = .{};
        recovery = .{};
        for ([_]usize{ exiting, 11 - exiting }) |slot| {
            states[slot].generation = visible_epoch;
            states[slot].frozen = false;
            bindSeat(&states[slot], slot);
        }
        try std.testing.expect(initializes == 1 and notes == 1);
        try std.testing.expectEqualDeep(mappings, seat_scanout_tables);
        try std.testing.expectEqualDeep(devices, seat_device_table);
        var header: [4096]u8 = @splat(0);
        std.mem.writeInt(u32, header[4..8], 2, .little);
        try std.testing.expectEqualSlices(u8, &header, &seat_pixels[0]);
        for (seat_pixels[1..]) |page| try std.testing.expect(std.mem.allEqual(u8, &page, 0));
        input_status = 1;
        input_value = 0x30;
        try expectInput(.{ .rdi = old }, -13, 0);
        const fresh = states[8].execution.frame.r13;
        try expectInput(.{ .rdi = fresh }, 0x130, 2);
        retireSeat(11 - exiting);
        try std.testing.expect(seatClean() and reloads == 2);
        try expectInput(.{ .rdi = fresh }, -13, 0);
    }
    std.debug.print("HOST SEAT replacement PASS\n", .{});

    // The cleanup oracle refuses residual mappings in either view or table.
    reset(1);
    seat_lifetime.revoke();
    try std.testing.expect(seatClean());
    seat_captured = false;
    try std.testing.expect(!seatClean());
    seat_captured = true;
    seat_lifetime.retired = false;
    try std.testing.expect(!seatClean());
    seat_lifetime.revoke();
    for ([_]usize{ 3, 8 }) |slot| {
        states[slot].pd[shared_index] = 1;
        try std.testing.expect(!seatClean());
        states[slot].pd[shared_index] = 0;
    }
    states[8].pd[device_index] = 1;
    try std.testing.expect(!seatClean());
    states[8].pd[device_index] = 0;
    for (0..512) |i| {
        seat_device_table[i] = 1;
        try std.testing.expect(!seatClean());
        seat_device_table[i] = 0;
        for (&seat_scanout_tables) |*table| {
            table[i] = 1;
            try std.testing.expect(!seatClean());
            table[i] = 0;
        }
    }
    try std.testing.expect(seatClean());
    std.debug.print("HOST SEAT cleanup PASS\n", .{});
}
'''


class NativeSeat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.deadline = time.monotonic() + 180
        cls.inputs = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (
            ROOT / 'kernel/arch/x86_64/native_c.zig',
            ROOT / 'kernel/native_desktop_display.zig',
            ROOT / 'kernel/native_desktop_devices.zig',
            ROOT / 'kernel/display_grant.zig', ROOT / 'kernel/native_memory.zig')}
        output = ROOT / 'zig-out'
        output.mkdir(exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix='native-seat-host-', dir=output)
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.out = Path(cls.temporary.name)
        cls.addClassCleanup(cls.unchanged)
        compiler_file_limit(cls)

    @classmethod
    def unchanged(cls):
        for path, digest in cls.inputs.items():
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise AssertionError('seat source changed during check: ' + str(path))

    def test_actual_seat_lifecycle(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        names = ('bindSeat', 'retireSeat', 'seatInput', 'seatClean', 'result', 'denyVisible')
        bodies = []
        flush = '''    asm volatile ("mov %[value], %%cr3"
        :
        : [value] "r" (phys(&states[active].root)),
        : .{ .memory = true });'''
        for name in names:
            anchor = ('pub ' if name == 'seatClean' else '') + 'fn ' + name + '('
            self.assertEqual(native.count(anchor), 1)
            body = block(native, anchor)
            if name == 'retireSeat':
                self.assertEqual(body.count(flush), 1, 'review hardware substitution after drift')
                body = body.replace(flush, '    reloadHost(phys(&states[active].root));')
            bodies.append(body)
        source = self.out / 'seat.zig'
        source.write_text(SCAFFOLD + '\n'.join(bodies) + CASES)
        binary = self.out / 'seat'
        command = ['zig', 'build-exe', '-ODebug', '-fstrip',
                   '--cache-dir', self.out / 'cache', '--global-cache-dir', self.out / 'global',
                   '--dep', 'devices', '--dep', 'scanout', '--dep', 'memory',
                   '-Mroot=' + str(source),
                   '-Mdevices=' + str(ROOT / 'kernel/native_desktop_devices.zig'),
                   '-Mscanout=' + str(ROOT / 'kernel/native_desktop_display.zig'),
                   '-Mmemory=' + str(ROOT / 'kernel/native_memory.zig'),
                   '-femit-bin=' + str(binary)]
        compiled = self.capture(command, 120)
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        result = self.capture([binary], 15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, ''.join(
            'HOST SEAT ' + case + ' PASS\n'
            for case in ('binding', 'retirement', 'input', 'replacement', 'cleanup')))

    def capture(self, command, seconds):
        remaining = self.deadline - time.monotonic()
        self.assertGreater(remaining, 0, 'seat focused 180-second bound')
        result = run_capture([str(arg) for arg in command], cwd=ROOT,
                             timeout=min(seconds, remaining), limit=4 * 1024**2)
        size = 0
        for path in self.out.rglob('*'):
            if path.is_file():
                length = path.stat().st_size
                self.assertLessEqual(length, 16 * 1024**2, 'compiler file bound')
                size += length
        self.assertLessEqual(size, 300 * 1024**2, 'seat scratch budget')
        if result.returncode:
            history = ROOT / 'zig-out/native-seat-host-failures'
            history.mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w', prefix='attempt-', suffix='.json',
                                             dir=history, delete=False) as receipt:
                json.dump(dict(command=[str(arg) for arg in command], exit=result.returncode,
                               stdout=result.stdout[-8192:], stderr=result.stderr[-8192:],
                               inputs={str(path): digest for path, digest in self.inputs.items()}),
                          receipt, indent=2)
        return result


if __name__ == '__main__':
    unittest.main()
