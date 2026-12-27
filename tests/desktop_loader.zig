// SPDX-License-Identifier: BSD-2-Clause
// check_desktop_loader.py appends the actual loader and lifecycle bodies.
// Host storage replaces CR3 and privileged aliases. No guest entry is executed.
const std = @import("std");
const elf = @import("kernel/native_elf.zig");
const launch = @import("kernel/native_launch.zig");
const session = @import("kernel/native_fs_session.zig");
const Channel = @import("kernel/native_channel.zig").Channel;
const memory = @import("kernel/native_memory.zig");
const FsRoles = @import("kernel/arch/x86_64/native_fs_roles.zig");
const DesktopRoles = @import("kernel/arch/x86_64/desktop_roles.zig");
var staged: @import("kernel/desktop_executable.zig").Upload = .{};
const arena = memory.Arena(8192);
const service_memory = true;
const supervised = true;
var deferred_pages: usize = 0;
const Desktop = @import("kernel/arch/x86_64/desktop_frames.zig");
const Storage = struct {
    pub fn frame(_: *@This(), ordinal: usize) u64 {
        return 0x100000 + ordinal * 4096;
    }
    pub fn index(_: *@This(), physical: u64) !usize {
        if (physical < 0x100000 or physical % 4096 != 0) return error.Invalid;
        return (physical - 0x100000) / 4096;
    }
};
var storage: Storage = .{};
var anon_leaves: []u64 = undefined;
var anon_stride: usize = 0;
var frames: Desktop.Frames = .{};
const vm_probe = false;
const installed_probe = true;
const development_clock = false;
const GoClock = @compileError("development clock disabled");
// This harness loads the manager and module without a graphical seat.
const visible_peer = false;
var visible_epoch: u64 = 1;
const bindSeat = @compileError("visible seat disabled");
const x11_probe = false;
const X11Probe = @compileError("diskless X11 disabled");
const nx = memory.nx;
const combined_profile = true;
const combined_application_profile = true;
const program_profile = true;
const desktop_profile = @import("build_options").native_desktop;
const make_development = false;
const disk_development = false;
const external_backing = false;
const af09_enabled = false;
const af09 = @compileError("AF09 disabled");
const af09Bind = af09;
const af09Fail = af09;
const firewall = false;
const firewall_restart = false;
const virtio_net = false;
const loopback = false;
const Net = @compileError("network disabled");
const networkLaunch = Net;
const hashProcessValid = @compileError("package profile disabled");
const appBindingValid = hashProcessValid;
const App = @import("kernel/native_app.zig");
const serial = struct {
    fn write(text: []const u8) void {
        std.debug.print("{s}", .{text});
    }
};
const Frame = struct {
    rcx: u64 = 0,
    rax: u64 = 0,
    rdi: u64 = 0,
    rsi: u64 = 0,
    rdx: u64 = 0,
    r10: u64 = 0,
    r12: u64 = 0,
    r8: u64 = 0,
    r9: u64 = 0,
    rip: u64 = 0,
    rsp: u64 = 0,
    cs: u64 = 0,
    ss: u64 = 0,
    flags: u64 = 0,
};
const Execution = struct {
    clear_tid: usize = 0,
    wait: struct { address: usize = 0 } = .{},
    frame: Frame = .{},
    fp: [512]u8 = @splat(0),
    fs: u64 = 0,
    tls_base: u64 = 0,
    tls_bytes: usize = 0,
    signal_mask: u64 = 0,
    fn forImage(_: *const Execution, entry: usize, stack: usize) Execution {
        return .{ .frame = .{ .rip = entry, .rsp = stack } };
    }
};
const State = struct {
    children: [0]struct { running: bool, execution: Execution, stack: usize, stack_bytes: usize } = .{},
    memory_protect_denied: bool = false,
    pages: []memory.Page,
    backing: []align(4096) [4096]u8,
    root: [1]u64 = .{0},
    pdpt: [1]u64 = .{0},
    pd: [512]u64 = @splat(0),
    pts: [memory.table_capacity][512]u64 = @splat(@splat(0)),
    pt_index: [memory.table_capacity]usize = @splat(0),
    pt_count: usize = 0,
    count: usize = 0,
    execution: Execution = .{},
    generation: u64 = 0,
    parent_pid: u64 = 0,
    terminal: bool = false,
    frozen: bool = false,
    ready: bool = false,
    admitted: bool = false,
    freeze_sequence: u64 = 0,
    memory_cap: u64 = 0,
    channel_cap: u64 = 0,
    channel_reply_cap: u64 = 0,
    thread_cap: u64 = 0,
    import_callback: bool = false,
    import_find: bool = false,
    image_commit: struct { sequence: u64 = 0, image: u64 = 0, pending: bool = false } = .{},
    app_binding: App.Binding = .{},
    fn contexts(_: *State) [0]*Execution {
        return .{};
    }
    fn shared(s: *const State) bool {
        return FsRoles.process(backingOwner(s));
    }
    fn committed(s: *const State) usize {
        return arena.used(s.pages);
    }
    fn available(_: *const State) usize {
        return frames.free - deferred_pages - frames.duplicates;
    }
    fn claim(s: *State, slot: usize) void {
        if (s.shared()) {
            frames.claim(&storage, backingOwner(s), slot);
            @memset(&s.backing[slot], 0);
        }
    }
    fn release(s: *State, slot: usize) void {
        frames.release(&storage, backingOwner(s), slot);
    }
    fn anonLeaf(s: *State, address: usize) *u64 {
        const owner = backingOwner(s);
        return &anon_leaves[(owner - 1) * anon_stride + (address - memory.base) / 4096];
    }
    fn attachAnon(_: *State, _: usize) void {}
    fn invalidate(_: *[4096]u8) void {}
    fn snapshot(s: *State, source: *const State, i: usize) void {
        @memcpy(&s.backing[i], &source.backing[i]);
    }
    // DESKTOP_METHODS
    fn records(s: *State) []memory.Page {
        return s.pages;
    }
    fn payloadBytes(s: *State) []u8 {
        return std.mem.sliceAsBytes(s.backing);
    }
    fn recordBytes(s: *State) []u8 {
        return std.mem.sliceAsBytes(s.pages);
    }
    fn context(s: *State) *Execution {
        return &s.execution;
    }
};
var states: [7]State = undefined;
var channels: [FsRoles.channel_count]Channel = @splat(.{});
var active: usize = 6;
const total_ticks: u64 = 0;
var response: i64 = 0;
var service_image: elf.Image = undefined;
var second_image: elf.Image = undefined;
var third_image: elf.Image = undefined;
var service_bytes: []const u8 = undefined;
var second_bytes: []const u8 = undefined;
var third_bytes: [elf.desktop_limits.file_bytes]u8 = undefined;
var third_len: usize = 0;
var second_len: usize = 0;
var service_len: usize = 0;
const bootstrap = [_]u8{1} ** 80;
const sustained = false;
const Sustained = @import("kernel/native_sustained.zig");
fn supervisorSlot() usize {
    return 6;
}
fn workerCount() usize {
    return 6;
}
fn channelCount() usize {
    return channels.len;
}
fn lifetimeLimit() u64 {
    return 15;
}
fn require(ok: bool) void {
    if (!ok) @panic("desktop loader invariant");
}
fn backingOwner(s: *const State) usize {
    for (&states, 0..) |*p, i| if (p == s) return i;
    unreachable;
}
fn phys(p: anytype) u64 {
    return @intFromPtr(p);
}
fn backingFrame(s: *const State, i: usize) u64 {
    return if (s.shared()) frames.frame(backingOwner(s), i) else phys(&s.backing[i]);
}
fn memoryAlias(_: *State, _: usize, _: bool) void {}
fn flushMemory() void {}
fn contextView(list: *const [0]*Execution) []const *Execution {
    return list;
}
fn importMmapFailure(_: *State, _: u64, _: memory.Error, _: bool) void {}
fn setBackingAlias(_: *State, _: *State, _: usize, _: bool) void {}
const backingAliasEntry = @compileError("host has no hardware aliases");
fn mapKernel(_: *State) void {}
fn aliases(_: *State, _: bool) void {}
fn publishSustained() void {}
fn resetState(s: *State) void {
    s.* = .{ .pages = s.pages, .backing = s.backing };
}
fn result(s: *State, v: i64) void {
    response = v;
    s.execution.frame.rax = @bitCast(v);
}
fn select() *const Frame {
    return &states[active].execution.frame;
}
fn readWord(s: *State, i: usize) u64 {
    var bytes: [8]u8 = undefined;
    require(readUserBytes(s, launch.launch_stack_pointer + 8 * i, &bytes));
    return std.mem.readInt(u64, &bytes, .little);
}
// A fork copies the parent stack verbatim. The child's new capabilities
// arrive in the fork return registers until exec constructs a fresh auxv.
fn checkFork(parent: *State, child: *State) void {
    require(parent.count == child.count and parent.backing.ptr != child.backing.ptr);
    require(std.mem.eql(u8, parent.payloadBytes(), child.payloadBytes()));
    const regs = child.execution.frame;
    require(regs.rdi == child.memory_cap and regs.rsi == child.channel_cap and regs.rdx == child.channel_reply_cap);
    require(regs.rdi != parent.memory_cap and regs.rsi != parent.channel_cap and regs.rdx != parent.channel_reply_cap);
}
fn checkConsoleStat(s: *State) void {
    const address = launch.launch_stack_pointer;
    const reader = ownedChannel(1, s.channel_cap).?;
    const writer = ownedChannel(1, s.channel_reply_cap).?;
    var original: [144]u8 = undefined;
    require(readUserBytes(s, address, &original));
    require(desktopConsoleStat(1, 0, address) == -38);
    s.ready = true;
    require(desktopConsoleStat(1, 0, address) == -38);
    reader.read_started = true;
    require(desktopConsoleStat(2, 0, address) == -38);
    require(desktopConsoleStat(1, 3, address) == -9);
    require(desktopConsoleStat(1, 0, std.math.maxInt(usize)) == -14);
    require(desktopConsoleStat(1, 0, service_image.entry) == -14);
    const last = launch.desktop_stack_start + 16 * 4096 - 1;
    const prior = byte(s, last, true).?.*;
    byte(s, last, true).?.* = 0xaa;
    require(desktopConsoleStat(1, 0, last) == -14 and byte(s, last, true).?.* == 0xaa);
    byte(s, last, true).?.* = prior;
    writer.write_started = true;
    require(desktopConsoleStat(1, 0, address) == -38);
    writer.write_started = false;
    s.generation += 1;
    require(desktopConsoleStat(1, 0, address) == -38);
    s.generation -= 1;
    writer.stream.sealed = true;
    require(desktopConsoleStat(1, 0, address) == -38);
    writer.stream.sealed = false;
    var stat: [144]u8 = undefined;
    require(readUserBytes(s, address, &stat) and std.mem.eql(u8, &stat, &original));
    for (0..3) |fd| {
        require(desktopConsoleStat(1, fd, address) == 0);
        require(readUserBytes(s, address, &stat));
        require(std.mem.readInt(u32, stat[24..28], .little) == 0o020600);
        require(std.mem.readInt(u32, stat[28..32], .little) == 1000);
        require(std.mem.allEqual(u8, stat[36..], 0));
    }
    // Reacquisition replaces both channel generations and the manager.
    visible_epoch = 2;
    s.generation = 2;
    reader.generation += 1;
    writer.generation += 1;
    require(desktopConsoleStat(1, 0, address) == -38);
    s.channel_cap = reader.cap(0);
    require(desktopConsoleStat(1, 0, address) == -38);
    s.channel_reply_cap = writer.cap(1);
    for (0..3) |fd| {
        const rc = desktopConsoleStat(1, fd, address);
        std.debug.print("replacement manager fstat({d}) = {d}\n", .{ fd, rc });
        require(rc == 0);
    }
    writer.write_started = true;
    require(desktopConsoleStat(1, 0, address) == -38);
    writer.write_started = false;
    reader.generation -= 1;
    writer.generation -= 1;
    s.channel_cap = reader.cap(0);
    s.channel_reply_cap = writer.cap(1);
    s.generation = 1;
    require(desktopConsoleStat(1, 0, address) == -38);
    visible_epoch = 1;
    copy(s, address, &original);
    reader.read_started = false;
    s.ready = false;
    std.debug.print("PASS initial desktop console fstat, stale and partial-copy refusals\n", .{});
}

fn checkStack(s: *State, raw: *const [512]u8, image: *const elf.Image, growth: usize) !void {
    const args = try launch.queryArguments(raw);
    const expected = try launch.queryStack(&args, image, .{ .memory = s.memory_cap, .reader = s.channel_cap, .writer = s.channel_reply_cap, .thread = if (s.thread_cap != 0) s.thread_cap else null });
    require(s.execution.frame.rip == image.entry and s.execution.frame.rsp == launch.launch_stack_pointer);
    for (expected.words[0..expected.len], 0..) |value, i| require(readWord(s, i) == value);
    var strings: [384]u8 = undefined;
    require(readUserBytes(s, launch.package_launch_strings_address, &strings));
    require(std.mem.eql(u8, &strings, &args.strings));
    require(s.committed() == (try launch.backingPages(image)) + growth);
    for (image.segments[0..image.count]) |segment| {
        const original = if (image == &service_image) service_bytes else second_bytes;
        var at: usize = 0;
        var bytes: [4096]u8 = undefined;
        while (at < segment.memsz) {
            const n = @min(bytes.len, segment.memsz - at);
            require(readUserBytes(s, segment.address + at, bytes[0..n]));
            const used = @min(n, segment.filesz -| at);
            if (used > 0) require(std.mem.eql(u8, bytes[0..used], original[segment.offset + at ..][0..used]));
            require(std.mem.allEqual(u8, bytes[used..n], 0));
            at += n;
        }
    }
}
const first_touch = launch.desktop_stack_start - 1;
fn checkGrowth(parent: *State) void {
    const low = launch.desktop_stack_low;
    const before = parent.count;
    const tables = parent.pt_count;
    const saved = active;
    defer active = saved;
    require(!desktopPageFault(6, first_touch)); // supervisor
    active = 0;
    require(!desktopPageFault(6, first_touch)); // engine
    active = 1;
    require(byte(parent, first_touch, false) == null and byte(parent, low, false) == null);
    @memset(&parent.backing[before], 0xa5);
    for ([_]u64{ 0, 2, 5, 7, 12, 20, 36, 68 }) |code| require(!desktopPageFault(code, first_touch));
    for ([_]usize{ low - 1, launch.desktop_stack_start, 0x08010000, memory.base, 0 }) |addr|
        require(!desktopPageFault(6, addr));
    parent.frozen = true;
    require(!desktopPageFault(6, first_touch));
    parent.frozen = false;
    parent.terminal = true;
    require(!desktopPageFault(6, first_touch));
    parent.terminal = false;
    parent.admitted = false;
    require(!desktopPageFault(6, first_touch));
    parent.admitted = true;
    parent.generation += 1;
    require(!desktopPageFault(6, first_touch));
    parent.generation -= 1;

    // Simulate no spare backing, then no spare leaf table. Denials must
    // leave the candidate backing and directory untouched.
    const slots = parent.pages;
    parent.pages = slots[0..before];
    require(!desktopPageFault(6, first_touch));
    parent.pages = slots;
    const indices = parent.pt_index;
    for (tables..indices.len) |i| parent.pt_index[i] = 200 + i;
    parent.pt_count = indices.len;
    require(!desktopPageFault(6, first_touch));
    parent.pt_index = indices;
    parent.pt_count = tables;
    require(parent.count == before and parent.pd[first_touch / memory.leaf_span] == 0);
    require(std.mem.allEqual(u8, &parent.backing[before], 0xa5));

    // Write and read faults, sparse access, fresh and existing directories.
    for ([_]usize{ first_touch, first_touch - 4096, low }, 0..) |addr, i| {
        const slot = before + i;
        require(desktopPageFault(if (i == 0) 6 else 4, addr));
        require(parent.count == slot + 1 and arena.used(parent.records()) == slot + 1);
        require(std.mem.allEqual(u8, &parent.backing[slot], 0));
        const page = parent.pages[slot];
        require(!page.anonymous and page.flags == 7 | nx);
        const plan = memory.tables(parent.pt_index[0..parent.pt_count], parent.pts.len, page.address, 1, false) catch unreachable;
        const t = plan.slot(page.address);
        require(parent.pd[addr / memory.leaf_span] == phys(&parent.pts[t]) | 7);
        require(parent.pts[t][addr / 4096 % 512] == backingFrame(parent, slot) | 7 | nx);
        byte(parent, addr, true).?.* = 0x5a;
        require(!desktopPageFault(6, addr) and byte(parent, addr, false).?.* == 0x5a);
    }
    require(parent.pt_count == tables + 2 and byte(parent, low + 4096, false) == null);
}

fn checkAnonymous(s: *State) void {
    const saved = active;
    defer active = saved;
    active = 1;
    const before = frames.free;
    const base = memory.base;
    var request = Frame{ .rax = 0x22001, .rdi = s.memory_cap, .rsi = 3 * 4096, .rdx = 1 };
    _ = memoryOperation(&request);
    require(response == base and frames.free == before and deferred_pages == 3);
    require(byte(s, base, false) == null and !desktopPageFault(6, base));
    const slot = s.count - 3;
    const leaf = s.anonLeaf(base);
    const hint = leaf.*;
    leaf.* = hint + 4096;
    require(!desktopPageFault(4, base));
    leaf.* = hint;
    require(desktopPageFault(4, base) and byte(s, base, false).?.* == 0);
    require(!desktopPageFault(6, base) and byte(s, base, true) == null);
    request = .{ .rax = 0x22002, .rdi = s.memory_cap, .rsi = base, .rdx = 3 * 4096, .r10 = 3 };
    _ = memoryOperation(&request);
    require(response == 0 and frames.free == before - 1 and deferred_pages == 2);
    byte(s, base, true).?.* = 0x41;
    require(s.pages[slot + 1].deferred and byte(s, base + 4096, true) == null);
    // Partial unmap of an untouched page leaves its neighbors intact.
    request = .{ .rax = 0x22003, .rdi = s.memory_cap, .rsi = base + 8192, .rdx = 4096 };
    _ = memoryOperation(&request);
    require(response == 0 and deferred_pages == 1 and frames.free == before - 1);
    require(!desktopPageFault(4, base + 8192));
}

fn imageCall(op: u64, grant: u64, address: u64, count: u64, offset: u64) i64 {
    const request = Frame{ .rax = op, .rdi = 0xa001, .rsi = grant, .rdx = address, .r10 = count, .r8 = offset };
    _ = imageOperation(&request);
    return response;
}
fn stageFile(owner: *State, source: []const u8) u64 {
    const grant: u64 = @intCast(imageCall(0x2300c, source.len, 0, 0, 0));
    var offset: usize = 0;
    while (offset < source.len) {
        const amount = @min(@as(usize, 4096), source.len - offset);
        copy(owner, 0x1000, source[offset..][0..amount]);
        require(imageCall(0x2300d, grant, 0x1000, amount, offset) == 0);
        offset += amount;
    }
    require(imageCall(0x2300e, grant, 0, 0, 0) == 0 and State.runtimeImage(grant));
    return grant;
}
fn checkImages(owner: *State, module: *const [512]u8) !void {
    const saved = active;
    defer active = saved;
    active = 1;
    require(imageCall(0x2300c, 64, 0, 0, 0) == -13);
    active = supervisorSlot();
    var wrong = Frame{ .rax = 0x2300c, .rdi = 0xa002, .rsi = 64 };
    _ = imageOperation(&wrong);
    require(response == -13);
    wrong.rdi = 0xa001;
    wrong.rdx = 1;
    _ = imageOperation(&wrong);
    require(response == -22);
    require(imageCall(0x2300c, 0, 0, 0, 0) == -22);
    const invalid = [_]u8{0} ** 64;
    copy(owner, 0x1000, &invalid);
    const bad: u64 = @intCast(imageCall(0x2300c, invalid.len, 0, 0, 0));
    require(bad > 0xffffffff);
    require(imageCall(0x2300d, bad, 0x1000, 32, 1) == -22 and staged.used == 0);
    require(imageCall(0x2300d, bad, 0x1000, 63, 0) == 0);
    require(imageCall(0x2300e, bad, 0, 0, 0) == -8);
    require(imageCall(0x2300d, bad, 0x1000, 2, 63) == -22 and staged.used == 63);
    require(imageCall(0x2300d, bad, 0x1000, 1, 63) == 0);
    require(imageCall(0x2300e, bad, 0, 0, 0) == -8);
    require(imageCall(0x2300f, bad, 0, 0, 0) == 0);
    require(imageCall(0x2300e, bad, 0, 0, 0) == -9);
    const grant: u64 = @intCast(imageCall(0x2300c, second_len, 0, 0, 0));
    require(grant != bad and State.runtimeImage(grant) == false);
    require(imageCall(0x2300d, bad, 0x1000, 1, 0) == -9);
    var offset: usize = 0;
    while (offset < second_len) {
        const amount = @min(@as(usize, 4096), second_len - offset);
        copy(owner, 0x1000, second_bytes[offset..][0..amount]);
        require(imageCall(0x2300d, grant, 0x1000, amount, offset) == 0);
        offset += amount;
    }
    require(imageCall(0x2300e, grant, 0, 0, 0) == 0 and State.runtimeImage(grant));
    require(std.mem.eql(u8, third_bytes[0..third_len], second_bytes));
    require(imageCall(0x2300e, grant, 0, 0, 0) == -16);
    require(imageCall(0x2300d, grant, 0x1000, 1, second_len) == -22);
    const snapshot = third_image;
    copy(owner, 0x1000, module);
    const start = Frame{ .rax = 0x23002, .rdi = 0xa001, .rsi = grant, .rdx = 0, .r10 = 0x1000, .r8 = channels[4].cap(0), .r9 = channels[5].cap(1) };
    var fixed = start;
    fixed.rdx = 1;
    require(!desktopOperationAllowed(&fixed));
    require(desktopOperationAllowed(&start));
    if (states[0].ready) {
        fixed.rdx = 3;
        require(desktopOperationAllowed(&fixed));
        _ = launchOperation(&fixed);
        require(states[3].parent_pid == 9 and !desktopOperationAllowed(&fixed));
    } else {
        _ = launchOperation(&start);
        require(states[3].parent_pid == 0);
    }
    require(response == handle(3) and states[3].admitted);
    try checkStack(&states[3], module, &snapshot, 0);
    var flags: [states.len]bool = undefined;
    for (&states, 0..) |*s, i| {
        flags[i] = s.admitted;
        if (processSlot(i)) s.admitted = true;
    }
    require(State.desktopDestination() == null);
    for (&states, 0..) |*s, i| s.admitted = flags[i];
    require(imageCall(0x2300f, grant, 0, 0, 0) == 0);
    require(imageCall(0x2300e, grant, 0, 0, 0) == -9 and !State.runtimeImage(grant));
    require(!desktopOperationAllowed(&start));
    require(std.mem.allEqual(u8, third_bytes[0..second_len], 0));
    try checkStack(&states[3], module, &snapshot, 0);
    states[3].releaseImage();
    require(frames.free == frames.total and deferred_pages == 0);
    std.debug.print("PASS runtime module staging, immutable seal, dynamic launch, exhaustion and stale grants\n", .{});
}
fn arguments(init: std.process.Init, name: []const u8) ![512]u8 {
    const bytes = try std.Io.Dir.cwd().readFileAlloc(init.io, name, init.arena.allocator(), .limited(513));
    require(bytes.len == 512);
    return bytes[0..512].*;
}
pub fn main(init: std.process.Init) !void {
    const alloc = init.arena.allocator();
    const total = 45500;
    anon_stride = (total + 511) / 512 * 512;
    const unused = try alloc.alloc(u32, total);
    const refs = try alloc.alloc(u16, total);
    @memset(refs, 0);
    const leaves = try alloc.alloc(u64, anon_stride * FsRoles.process_count);
    @memset(leaves, 0);
    anon_leaves = try alloc.alloc(u64, anon_stride * FsRoles.process_count);
    @memset(anon_leaves, 0);
    frames.init(total, unused, refs, leaves);
    const bundle = try std.Io.Dir.cwd().readFileAlloc(init.io, "test-envelope", alloc, .limited(session.desktop_envelope_limit));
    const parsed = try session.parseDesktop(bundle);
    if (session.parseApplication(bundle)) |_| return error.OrdinaryAccepted else |_| {}
    service_bytes = parsed.session.images[0];
    second_bytes = parsed.session.images[1];
    service_len = service_bytes.len;
    second_len = second_bytes.len;
    service_image = try elf.parseDesktop(service_bytes);
    second_image = try elf.parseDesktop(second_bytes);
    if (elf.parseApplication(service_bytes)) |_| return error.ExpectedOversizeManager else |_| {}
    _ = try elf.parseApplication(second_bytes);
    const manager = try arguments(init, "manager-arguments.bin");
    const module = try arguments(init, "module-arguments.bin");
    const owner = &states[6];
    const parent = &states[1];
    const child = &states[2];
    for (&states, 0..) |*s, i| {
        const count: usize = if (i >= 1 and i <= 3) frames.total else 1;
        s.* = .{ .pages = try alloc.alloc(memory.Page, count), .backing = try alloc.alignedAlloc([4096]u8, .fromByteUnits(4096), count) };
        @memset(s.pages, .{});
        @memset(s.payloadBytes(), 0);
    }
    owner.admitted = true;
    addPage(owner, 0x1000, 7 | nx);
    for (&channels, 0..) |*c, i| {
        c.identity = i;
        require(c.createSession(active) > 0);
    }
    const start = Frame{ .rax = 0x23002, .rdi = 0xa001, .rsi = 0xc001, .rdx = 1, .r10 = 0x1000, .r8 = channels[0].cap(0), .r9 = channels[1].cap(1) };
    var invalid = start;
    invalid.r9 = channels[0].cap(1);
    require(!desktopOperationAllowed(&invalid));
    invalid.r9 = channels[10].cap(1);
    require(!desktopOperationAllowed(&invalid));
    invalid = start;
    invalid.rsi = 0xc002;
    require(!desktopOperationAllowed(&invalid));
    parent.generation = 1;
    require(!desktopOperationAllowed(&start));
    parent.generation = 0;
    require(desktopOperationAllowed(&start));
    _ = launchOperation(&start);
    require(response == -22 and !parent.admitted and desktopOperationAllowed(&start));
    var initial = start;
    const from_file = init.minimal.args.vector.len == 2;
    if (from_file) {
        // Model the real filesystem engine before the Owner starts the session.
        require(State.desktopDestination() == 2);
        states[0].admitted = true;
        states[0].generation = 1;
        require(State.desktopDestination() == 2);
        states[0].ready = true;
        states[0].terminal = true;
        require(State.desktopDestination() == 2);
        states[0].terminal = false;
        states[2].generation = 1;
        require(State.desktopDestination() == 2);
        states[2].generation = 0;
        require(State.desktopDestination() == 1);
        initial.rdx = 0;
        initial.rsi = stageFile(owner, service_bytes);
        require(desktopOperationAllowed(&initial));
    }
    copy(owner, 0x1000, &manager);
    _ = launchOperation(&initial);
    if (from_file and response != handle(1)) return error.StagedManagerMisplaced;
    require(response == handle(1) and parent.admitted and !desktopOperationAllowed(&start));
    if (from_file) {
        var request = initial;
        for ([_]usize{ 1, 2, 3, 4, 5 }) |slot| {
            request.rdx = slot;
            require((State.launchDestination(&request) != null) == (slot == 3 or slot == 4));
        }
        request.rdx = 3;
        states[3].generation = 1;
        require(State.launchDestination(&request) == null);
        states[3].generation = 0;
        require(imageCall(0x2300f, initial.rsi, 0, 0, 0) == 0);
        std.debug.print("PASS staged first-generation manager in slot 1\n", .{});
    }
    try checkStack(parent, &manager, &service_image, 0);
    checkConsoleStat(parent);
    checkGrowth(parent);
    checkAnonymous(parent);
    parent.frozen = true;
    parent.freeze_sequence = 1;
    const fork = Frame{ .rax = 0x23006, .rdi = 0xa001, .rsi = handle(1), .rdx = 0, .r10 = 1, .r8 = channels[2].cap(0), .r9 = channels[3].cap(1) };
    require(desktopOperationAllowed(&fork));
    const remaining = frames.free;
    frames.free = parent.committed() - 1 + deferred_pages;
    _ = copyOperation(&fork);
    require(response == -12 and !child.admitted and child.generation == 0 and parent.frozen);
    require(parent.available() == parent.committed() - 1);
    frames.free = remaining;
    _ = copyOperation(&fork);
    require(deferred_pages == 2 and frames.free == remaining);
    require(frames.duplicates == parent.committed() - 1);
    for (parent.pages[0..parent.count], 0..) |page, i| {
        if (page.address == 0 or page.deferred) continue;
        require(backingFrame(parent, i) == backingFrame(child, i));
        require(frames.count(&storage, 1, i) == 2);
        require(frames.count(&storage, 2, i) == 2);
        if (page.flags & 2 != 0) {
            require(parent.userLeaf(page).* & 2 == 0);
            require(child.userLeaf(page).* & 2 == 0);
        }
    }
    // Actual user write faults split sharing before instruction retry.
    active = 1;
    require(!desktopPageFault(7, service_image.entry));
    require(desktopPageFault(7, first_touch));
    require(frames.free == remaining - 1 and frames.duplicates == parent.committed() - 2);
    require(byte(child, first_touch, false).?.* == 0x5a);
    active = 6;
    require(byte(child, memory.base, false).?.* == 0x41);
    require(byte(child, memory.base + 4096, false) == null);
    require(response == handle(2) and child.admitted and !parent.frozen);
    checkFork(parent, child);
    child.frozen = true;
    child.freeze_sequence = 2;
    var exec = Frame{ .rax = 0x23007, .rdi = 0xa001, .rsi = handle(2), .rdx = 0xc002, .r10 = 2, .r8 = 0x1000 };
    invalid = exec;
    invalid.rdx = 0xc001;
    require(!desktopOperationAllowed(&invalid));
    child.parent_pid += 1;
    require(!desktopOperationAllowed(&exec));
    child.parent_pid -= 1;
    if (from_file) {
        exec.rdx = stageFile(owner, second_bytes);
        require(exec.rdx != initial.rsi and !State.runtimeImage(initial.rsi));
    }
    require(desktopOperationAllowed(&exec));
    copy(owner, 0x1000, &module);
    invalid = exec;
    invalid.r10 = 1;
    _ = execOperation(&invalid);
    require(response == -9 and child.frozen and child.image_commit.sequence == 0);
    checkFork(parent, child);
    const before_kernel_write = frames.free;
    byte(child, memory.base, true).?.* = 0x99;
    require(frames.free == before_kernel_write - 1);
    require(byte(parent, memory.base, false).?.* == 0x41);
    require(byte(child, memory.base, false).?.* == 0x99);
    byte(child, first_touch, true).?.* = 0x99;
    require(byte(parent, first_touch, false).?.* == 0x5a);
    _ = execOperation(&exec);
    require(response == 0 and child.frozen);
    if (from_file) {
        _ = execOperation(&exec);
        require(response == -16 and child.image_commit.pending);
    } else require(!desktopOperationAllowed(&exec));
    require(frames.free == remaining - child.count);
    try checkStack(child, &module, &second_image, 0);
    require(deferred_pages == 1 and byte(child, memory.base, false) == null);
    try checkStack(parent, &manager, &service_image, 5);
    require(byte(child, first_touch, false) == null and byte(parent, first_touch, false).?.* == 0x5a);
    active = 2;
    require(!desktopPageFault(6, first_touch));
    active = 6;
    const receipt = Frame{ .rax = 0x23008, .rdi = 0xa001, .rsi = handle(2) };
    require(desktopOperationAllowed(&receipt));
    _ = execOperation(&receipt);
    require(response == 2 and owner.execution.frame.rdx == exec.rdx and owner.execution.frame.r8 == 1);
    const publish = Frame{ .rax = 0x23009, .rdi = 0xa001, .rsi = handle(2), .rdx = 2 };
    require(desktopOperationAllowed(&publish));
    _ = execOperation(&publish);
    require(response == 0 and !child.frozen and !child.image_commit.pending and !desktopOperationAllowed(&publish));
    if (from_file) {
        require(imageCall(0x2300f, exec.rdx, 0, 0, 0) == 0);
        require(!desktopOperationAllowed(&exec));
        try checkStack(child, &module, &second_image, 0);
        std.debug.print("PASS file-backed FvwmMFL exec receipt, publication and revocation\n", .{});
    }
    active = 2;
    require(desktopPageFault(4, first_touch));
    require(byte(child, first_touch, false).?.* == 0 and byte(parent, first_touch, false).?.* == 0x5a);
    require(frames.free == remaining - child.count);
    child.releaseImage();
    require(frames.free == remaining);
    parent.releaseImage();
    require(frames.free == frames.total and deferred_pages == 0);
    try checkImages(owner, &module);
    std.debug.print("PASS demand-zero stack, guards, quotas, private fork and clean exec\n", .{});
    std.debug.print("PASS desktop launch, private copy, module exec, image bytes, stacks, receipt and publish\n", .{});
}
