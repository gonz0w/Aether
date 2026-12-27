// SPDX-License-Identifier: BSD-2-Clause
//! Host admission for the proposed workstation. Never starts a guest.
const std = @import("std");
const boot = @import("boot_backing.zig");
const storage = @import("arch/x86_64/desktop_storage.zig");
const roles = @import("arch/x86_64/desktop_roles.zig");
const serial = @import("arch/x86_64/native_import_roles.zig");
const mib = 1024 * 1024;
const page = 4096;

const target = .{
    .name = "workstation",
    .ram_mib = 16 * 1024,
    .vcpus = 8,
    .width = 2560,
    .height = 1440,
    .terminals = 16,
    .editors = 1,
    .builds = 2,
};
// Leave a GiB for firmware, kernel and holes. This is a model input,
// never an observation of a firmware map or the CPUs brought online.
const usable_mib = target.ram_mib - 1024;
const display_bytes = target.width * target.height * 4 * 2;
// Admission observations from the #574 serial trace. These are lower
// bounds on startup, not whole-session peaks. The two graphical shells
// each had the same mapping as the serial one.
const baseline = .{
    .cpus = 1,
    .usable_bytes = 437424128,
    .ram_mib = 512,
    .width = 800,
    .height = 600,
    .terminals = 2,
    .engine_pages = 1343,
    .serial_owner_pages = 354,
    .service_image_pages = 999 + 18 + 383 + 94 + 58,
    .terminal_pages = 64,
    .zsh_pages = 326,
    .cc_pages = 120,
    .runner_pages = 76,
};
// Reserve the first five application domains for services. Desktop domain
// six belongs to the supervisor. Only the graphics pool supplies these pairs.
// Placement never grants a handle or proves that a domain is live.
const Pair = struct {
    master: usize,
    shell: usize,
    first_channel: usize,

    fn place(index: usize, capacity: Resources) !Pair {
        if (index >= target.terminals or index >= capacity.ptys) return error.PtyCapacity;
        const master = roles.owner_slot + 1 + 2 * index;
        const shell = master + 1;
        const first = (roles.ordinal(master) - 1) * 2;
        if (roles.ordinal(shell) > capacity.processes or first + 4 > capacity.channels)
            return error.InsufficientResources;
        return .{ .master = master, .shell = shell, .first_channel = first };
    }
};

const Kind = enum { terminal, editor, build };

const Resources = struct {
    processes: usize = 0,
    workers: usize = 0,
    descriptors: usize = 0,
    pipes: usize = 0,
    ptys: usize = 0,
    x_clients: usize = 0,
    channels: usize = 0,
    mapped_pages: usize = 0,
    resident_pages: usize = 0,
    package_mib: usize = 0,
    home_mib: usize = 0,

    fn plus(a: Resources, b: Resources) Resources {
        var sum: Resources = undefined;
        inline for (std.meta.fields(Resources)) |field| {
            @field(sum, field.name) = @field(a, field.name) + @field(b, field.name);
        }
        return sum;
    }

    fn fits(need: Resources, capacity: Resources) bool {
        inline for (std.meta.fields(Resources)) |field| {
            if (@field(need, field.name) > @field(capacity, field.name)) return false;
        }
        return true;
    }
};

// Per-role planning allowances. Charge private pages including stacks and TLS.
// The two shared display surfaces are charged once, outside the process rows.
fn group(processes: usize, workers: usize, pipes: usize, ptys: usize, clients: usize, mapped_mib: usize, resident_mib: usize) Resources {
    return .{
        .processes = processes,
        .workers = workers,
        .descriptors = processes * 16,
        .pipes = pipes,
        .ptys = ptys,
        .x_clients = clients,
        .channels = processes * 2,
        .mapped_pages = mapped_mib * (mib / page),
        .resident_pages = resident_mib * (mib / page),
    };
}

// X server, manager, module, display and command client at startup overlap.
const services = group(5, 32, 4, 0, 2, 256, 128).plus(.{
    .mapped_pages = display_bytes / page,
    .resident_pages = display_bytes / page,
    .package_mib = 128,
});
fn demand(kind: Kind) Resources {
    return switch (kind) {
        .terminal => group(2, 2, 1, 1, 1, 32, 16), // terminal and Zsh
        .editor => group(1, 4, 1, 0, 1, 128, 64),
        .build => group(3, 8, 3, 0, 0, 256, 128).plus(.{ .home_mib = 128 }), // coordinator, compiler and runner
    };
}

const Budget = struct {
    capacity: Resources,
    used: Resources = services,
    pairs: [target.terminals]?Pair = @splat(null),
    builds: usize = 0,
    editors: usize = 0,

    fn init(layout: *const storage.Layout) !Budget {
        const limits = roles.limits(layout.processes);
        const capacity = Resources{
            .processes = limits.processes,
            .workers = limits.processes * limits.workers_per_process,
            .descriptors = limits.processes * 16,
            .pipes = 32,
            .ptys = target.terminals,
            .x_clients = 24,
            .channels = limits.channels - 2, // supervisor pair
            .mapped_pages = layout.total,
            .resident_pages = layout.total,
            .package_mib = 256,
            .home_mib = 512,
        };
        return start(capacity);
    }

    fn start(capacity: Resources) !Budget {
        if (!services.fits(capacity)) return error.ServiceCapacity;
        return .{ .capacity = capacity };
    }

    fn admit(self: *Budget, kind: Kind) !void {
        if (kind == .build and self.builds >= target.builds) return error.BuildCapacity;
        if (kind == .editor and self.editors >= target.editors) return error.EditorCapacity;
        const next = self.used.plus(demand(kind));
        if (next.ptys > self.capacity.ptys) return error.PtyCapacity;
        if (!next.fits(self.capacity)) return error.InsufficientResources;
        if (kind == .terminal) self.pairs[self.used.ptys] = try Pair.place(self.used.ptys, self.capacity);
        self.used = next;
        if (kind == .build) self.builds += 1;
        if (kind == .editor) self.editors += 1;
    }

    fn fill(self: *Budget) !void {
        var next = self.*;
        for (0..target.terminals) |_| try next.admit(.terminal);
        for (0..target.editors) |_| try next.admit(.editor);
        for (0..target.builds) |_| try next.admit(.build);
        self.* = next;
    }
};

fn workstationPlan() !storage.VisiblePlan {
    const low = 3072 * mib;
    const plan = try storage.planVisible(&.{
        .{ .base = mib, .length = low, .kind = 0 },
        .{ .base = 1 << 32, .length = usable_mib * mib - low, .kind = 0 },
    });
    // The private serial region includes the engine, supervisor, recovery
    // shell and its child slots. Never borrow from it for desktop admission.
    if (plan.serial.bytes / page < @import("native_memory.zig").visible_engine_pages +
        serial.process_count * serial.application_pages + baseline.serial_owner_pages)
        return error.SerialReserve;
    return plan;
}

pub fn main(init: std.process.Init) !void {
    const plan = try workstationPlan();
    var budget = try Budget.init(&plan.graphics);
    try budget.fill();
    const snapshot = budget;
    if (budget.admit(.terminal)) return error.UnexpectedAdmission else |err| {
        if (err != error.PtyCapacity) return err;
    }
    if (!std.meta.eql(snapshot, budget)) return error.RefusalChangedState;
    const report = .{
        .requested = target,
        .model_usable_mib = usable_mib,
        .host_admission = "pass",
        .excess_terminal = "refused",
        .guest_verified = false,
        .observed_personal_vm = baseline,
        .workstation_online_cpus = null,
        .workstation_usable_bytes = null,
        .permanent = .{
            .serial_reserved_pages = plan.serial.bytes / page,
            .serial_engine_pages = @import("native_memory.zig").visible_engine_pages,
            .serial_application_slots = serial.process_count,
            .serial_channels = serial.channel_count,
            .graphics_supervisor_pages = plan.graphics.scatter.supervisor.bytes / page,
            .graphics_metadata_pages = plan.graphics.storage_pages,
            .workers_per_process = roles.threadLimit(plan.graphics.processes),
            .display_bytes_in_services = display_bytes,
        },
        .terminal_pairs = budget.pairs,
        .application_pool_pages = plan.graphics.total,
        .services = services,
        .per_terminal = demand(.terminal),
        .per_build = demand(.build),
        .editor = demand(.editor),
        .planned_including_services = budget.used,
        .proposed_budget = budget.capacity,
        .missing = .{ "SMP for the visible image", "1440p display", "16 PTYs and shell slots", "editor", "concurrent builds", "measured resident and writable storage peaks" },
    };
    const bytes = try std.json.Stringify.valueAlloc(init.arena.allocator(), report, .{ .whitespace = .indent_2 });
    try std.Io.File.stdout().writeStreamingAll(init.io, bytes);
    try std.Io.File.stdout().writeStreamingAll(init.io, "\n");
}

test "workstation fits with the serial and supervisor reservations excluded" {
    const plan = try workstationPlan();
    const pool = plan.graphics;
    try std.testing.expectEqual(88 * mib, plan.serial.bytes);
    try std.testing.expectEqual(roles.max_processes, pool.processes);
    try std.testing.expectEqual(roles.channel_count, roles.limits(pool.processes).channels);
    try std.testing.expect(pool.total + pool.storage_pages <= pool.scatter.total / 2);
    var budget = try Budget.init(&pool);
    try budget.fill();
    try std.testing.expectEqualDeep(Resources{
        .processes = 44,
        .ptys = 16,
        .workers = 84,
        .descriptors = 704,
        .pipes = 27,
        .channels = 88,
        .x_clients = 19,
        .mapped_pages = 367648,
        .resident_pages = 187424,
        .package_mib = 128,
        .home_mib = 256,
    }, budget.used);
    const before = budget;
    try std.testing.expectError(error.PtyCapacity, budget.admit(.terminal));
    try std.testing.expectEqualDeep(before, budget);
    try std.testing.expectError(error.BuildCapacity, budget.admit(.build));
    try std.testing.expectEqualDeep(before, budget);
}

test "each exhausted resource rejects a whole request before publication" {
    const plan = try workstationPlan();
    inline for (std.meta.fields(Resources)) |field| {
        var budget = try Budget.init(&plan.graphics);
        const kind: Kind = if (@field(demand(.terminal), field.name) > 0) .terminal else .build;
        // Package space belongs to startup, not to a new session.
        if (@field(demand(kind), field.name) > 0) {
            @field(budget.capacity, field.name) = @field(budget.used, field.name) + @field(demand(kind), field.name) - 1;
            const before = budget;
            const denied = if (std.mem.eql(u8, field.name, "ptys")) error.PtyCapacity else error.InsufficientResources;
            try std.testing.expectError(denied, budget.admit(kind));
            try std.testing.expectEqualDeep(before, budget);
        } else {
            budget.capacity.package_mib = services.package_mib - 1;
            try std.testing.expectError(error.ServiceCapacity, Budget.start(budget.capacity));
        }
    }
}

test "small visible memory retains its own geometry and refuses workstation demand" {
    const small = try storage.planVisible(&.{.{ .base = mib, .length = baseline.usable_bytes, .kind = 0 }});
    try std.testing.expectEqual(88 * mib, small.serial.bytes);
    try std.testing.expect(small.graphics.processes >= 7 and small.graphics.processes < 44);
    try std.testing.expectEqual(roles.threadLimit(small.graphics.processes), roles.threadLimit(roles.max_processes));
    try std.testing.expectError(error.ServiceCapacity, Budget.init(&small.graphics));
    try std.testing.expect(small.graphics.total >= baseline.service_image_pages + 2 * baseline.terminal_pages);
    try std.testing.expect(serial.application_pages >= baseline.zsh_pages);
}

test "target includes measured images, stack and TLS space and storage margin" {
    const plan = try workstationPlan();
    var budget = try Budget.init(&plan.graphics);
    try std.testing.expect(services.resident_pages >= baseline.service_image_pages + display_bytes / page);
    try std.testing.expect(demand(.terminal).resident_pages >= baseline.terminal_pages + baseline.zsh_pages);
    try std.testing.expect(demand(.build).resident_pages >= baseline.cc_pages + baseline.runner_pages);
    for ([_]Resources{ services, demand(.terminal), demand(.editor), demand(.build) }) |cost| {
        try std.testing.expect(cost.workers <= roles.workers_per_process);
        try std.testing.expect(cost.resident_pages >= cost.workers * 2);
        try std.testing.expect(cost.mapped_pages >= cost.resident_pages + cost.workers);
    }
    // The final build cannot take a partial allocation.
    budget.capacity.home_mib = 255;
    const before = budget;
    try std.testing.expectError(error.InsufficientResources, budget.fill());
    try std.testing.expectEqualDeep(before, budget);
}

test "a short domain or channel table cannot publish a partial terminal pair" {
    const plan = try workstationPlan();
    const full = try Budget.init(&plan.graphics);
    for ([_]bool{ false, true }) |short_domains| {
        var budget = full;
        if (short_domains) budget.capacity.processes = 36 else budget.capacity.channels = 73;
        for (0..15) |_| try budget.admit(.terminal);
        const before = budget;
        try std.testing.expectError(error.InsufficientResources, budget.admit(.terminal));
        try std.testing.expectEqualDeep(before, budget);
    }
}

test "sixteen terminal pairs have private backing and channels outside serial recovery" {
    const Channel = @import("native_channel.zig").Channel;
    const Frames = @import("arch/x86_64/desktop_frames.zig").Frames;
    const plan = try workstationPlan();
    var budget = try Budget.init(&plan.graphics);
    try budget.fill();
    const pool = &plan.graphics;
    // Bind just the observed startup demand in a compact host ledger.
    const pages = target.terminals * (baseline.terminal_pages + baseline.zsh_pages);
    const allocator = std.testing.allocator;
    const leaves = try allocator.alloc(u64, std.mem.alignForward(usize, pages, 512) * pool.processes);
    defer allocator.free(leaves);
    @memset(leaves, 0);
    var refs: [pages]u16 = @splat(0);
    var unused: [pages]u32 = undefined;
    var frames: Frames = .{};
    frames.init(pages, &unused, &refs, leaves);
    var channels: [roles.channel_count]Channel = @splat(.{});
    for (&channels, 0..) |*ch, i| ch.identity = i;
    const owner = roles.owner_slot;
    for (budget.pairs) |entry| {
        const pair = entry.?;
        for ([_]usize{ pair.master, pair.shell }, 0..) |domain, side| {
            const count: usize = if (side == 0) baseline.terminal_pages else baseline.zsh_pages;
            for (0..count) |i| {
                frames.claim(pool, domain, i);
                const physical = frames.frame(domain, i);
                try std.testing.expect(physical < plan.serial.physical or physical >= plan.serial.physical + plan.serial.bytes);
                try std.testing.expectEqual(1, frames.count(pool, domain, i));
            }
            const first = pair.first_channel + 2 * side;
            for (channels[first..][0..2], 0..) |*ch, end| {
                try std.testing.expect(ch.createSession(owner) > 0);
                try std.testing.expect(ch.transfer(owner, ch.cap(1 - end), domain));
                try std.testing.expectEqual(0, ch.stream.push(@intCast(domain)));
            }
        }
    }
    try std.testing.expectEqual(0, frames.free);
    // Retire one session with pending bytes. Siblings retain their own
    // endpoints, data and pages. A reused domain cannot use the old cap.
    for (budget.pairs) |entry| {
        const pair = entry.?;
        for ([_]usize{ pair.master, pair.shell }, 0..) |domain, side| {
            const first = pair.first_channel + 2 * side;
            for (channels[first..][0..2], 0..) |*ch, end| {
                const old = ch.cap(1 - end);
                try std.testing.expectEqual(1 - end, ch.lookup(domain, old).?);
                try std.testing.expect(ch.lookup(if (domain == 7) 8 else 7, old) == null);
                try std.testing.expectEqual(domain, ch.stream.bytes[0]);
                ch.closeOwner(domain);
                ch.closeOwner(owner);
                try std.testing.expectEqualDeep(@import("byte_stream.zig").Stream{}, ch.stream);
                try std.testing.expect(ch.createSession(owner) > 0);
                try std.testing.expect(ch.transfer(owner, ch.cap(1 - end), domain));
                try std.testing.expect(ch.lookup(domain, old) == null);
                ch.closeOwner(domain);
                ch.closeOwner(owner);
            }
            const count: usize = if (side == 0) baseline.terminal_pages else baseline.zsh_pages;
            for (0..count) |i| {
                try std.testing.expectEqual(1, frames.count(pool, domain, i));
                frames.release(pool, domain, i);
                try std.testing.expectEqual(0, frames.entry(domain, i).*);
            }
        }
    }
    try std.testing.expectEqual(pages, frames.free);
    for (channels[0..10]) |ch| try std.testing.expectEqual(0, ch.generation);
    for (channels[74..]) |ch| try std.testing.expectEqual(0, ch.generation);
}
