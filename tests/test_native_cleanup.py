# SPDX-License-Identifier: BSD-2-Clause
"""Actual cleanup bodies over small host scaffolding; no native timing claim."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from service_runtime_smoke import check_pool_cleanup_trace


def block(source, anchor):
    start = source.index(anchor)
    opening = source.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


def compiler_file_limit(cls):
    """Cap each compiler file live, restoring the caller's original soft limit."""
    import resource
    original = resource.getrlimit(resource.RLIMIT_FSIZE)
    caps = [16 * 1024**2, *[v for v in original if v != resource.RLIM_INFINITY]]
    selected = min(caps)
    resource.setrlimit(resource.RLIMIT_FSIZE, (selected, original[1]))
    cls.addClassCleanup(resource.setrlimit, resource.RLIMIT_FSIZE, original)
    return selected


def ordinary_worker_prelude(native):
    """Keep production defaults when extracting worker stop and exit paths."""
    selectors = ('x11_probe', 'go_clock', 'socket_clock', 'development_clock',
                 'desktop_network', 'desktop_network_peer')
    return '\n'.join(
        next(line for line in native.splitlines() if line.startswith(f'const {name} = '))
        for name in selectors
    ) + """
const DesktopNet = @compileError("OFFLINE_DESKTOP_NETWORK_ACCESS");
comptime { if (desktop_network or desktop_network_peer) @compileError("OFFLINE_DESKTOP_NETWORK"); }
comptime { if (x11_probe or development_clock) @compileError("OFFLINE_DEVELOPMENT_WORKER"); }
"""


def restart_prelude(native):
    """Reclaim-only harnesses keep the production default and have no disk grant."""
    selector = next(line for line in native.splitlines() if line.startswith('const fs_restart = '))
    return selector + """
comptime { if (fs_restart) @compileError("OFFLINE_FS_RESTART"); }
const block_retirement = @compileError("OFFLINE_FS_RETIREMENT");
const restartChannelsClosed = @compileError("OFFLINE_FS_CHANNELS");
const restartClientsGone = @compileError("OFFLINE_FS_CLIENTS");
"""


def non_desktop_halt_prelude(native):
    """Ordinary halt fixtures exclude desktop frames and diskless rescue."""
    selector = next(line for line in native.splitlines() if line.startswith('const desktop_profile = '))
    return selector + """
comptime { if (desktop_profile) @compileError("OFFLINE_DESKTOP"); }
const staged = @compileError("OFFLINE_DESKTOP_IMAGE");
const frames = @compileError("OFFLINE_DESKTOP_FRAMES");
const deferred_pages = @compileError("OFFLINE_DESKTOP_DEFERRED");
const block_count = @compileError("UNEXPECTED_DISKLESS_COUNT");
const block_rights = @compileError("UNEXPECTED_DISKLESS_RIGHTS");
const block_recipient = @compileError("UNEXPECTED_DISKLESS_RECIPIENT");
"""


def af09_prelude(native):
    """Keep real default selection; unavailable enabled hooks fail compilation.

    These older roots model their original profiles and lack AF09's state shape.
    Lazy compile-error declarations resolve Zig lexical names in omitted branches
    without inventing hook implementations. An enabled mode or an accidentally
    unguarded diagnostic call must fail, never silently become a no-op.
    """
    import re
    start = native.index('const Af09 = ')
    state = native.index('var af09:', start)
    end = native.index('\n', state)
    prelude = native[start:end]
    original = '@import("../../native_af09_drain.zig")'
    if prelude.count(original) != 1 or 'const af09_mode =' not in prelude or 'const af09_enabled =' not in prelude:
        raise AssertionError('production AF09 prelude changed')
    hooks = re.findall(r'^fn (af09[A-Z][A-Za-z0-9_]*)\(', native, re.MULTILINE)
    if not hooks or len(hooks) != len(set(hooks)):
        raise AssertionError('production AF09 hook declarations changed')
    guard = '\ncomptime { if (af09_enabled) @compileError("AF09_DEFAULT_ONLY_HARNESS"); }\n'
    sentinels = ''.join('const ' + name + ' = @compileError("AF09_DEFAULT_ONLY_HOOK ' + name + '");\n'
                        for name in hooks)
    # These offline roots also extract launch, close, stop and tick paths.
    # Keep the production defaults and reject any unguarded device access.
    network = ''.join(next(line for line in native.splitlines()
                           if line.startswith('const ' + name + ' = ')) + '\n'
                      for name in ('loopback', 'virtio_net'))
    network += 'const Net = @compileError("OFFLINE_DEVICE_ACCESS");\n'
    network += 'const networkLaunch = @compileError("OFFLINE_NETWORK_LAUNCH");\n'
    return prelude.replace(original, '@import("af09")') + guard + sentinels + network


def af09_command(command):
    """Bind that production prelude to the actual pure module for host roots."""
    roots = [i for i, arg in enumerate(command) if str(arg).startswith('-Mroot=')]
    if not roots:
        return command
    if len(roots) != 1:
        raise AssertionError('expected one Zig root')
    i = roots[0]
    return [*command[:i], '--dep', 'af09', *command[i:],
            '-Maf09=' + str(ROOT / 'kernel/native_af09_drain.zig')]


class Af09DefaultPrelude(unittest.TestCase):
    def test_actual_defaults_and_enabled_unknown_unguarded_rejections(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        prelude = af09_prelude(native)
        with tempfile.TemporaryDirectory(prefix='aether-af09-default-prelude-') as directory:
            out = Path(directory)
            for name, options, call, marker in (
                ('omitted', '', '', None),
                ('none', 'pub const native_af09_drain="none";', '', None),
                ('enabled', 'pub const native_af09_drain="stream";', '', 'AF09_DEFAULT_ONLY_HARNESS'),
                ('unknown', 'pub const native_af09_drain="UNKNOWN";', '', 'unknown native-af09-drain case'),
                ('unguarded', '', 'af09Refresh();', 'AF09_DEFAULT_ONLY_HOOK af09Refresh'),
            ):
                with self.subTest(name=name):
                    (out / 'options.zig').write_text(options)
                    (out / 'actual.zig').write_text(prelude + '\npub fn main() void { ' + call +
                                                  ' if (@sizeOf(@TypeOf(af09)) != 0) @compileError("AF09_DEFAULT_STATE"); }')
                    command = af09_command(['zig', 'build-exe', '-fno-emit-bin', '--cache-dir', str(out / 'cache'),
                                            '--global-cache-dir', str(out / 'global'), '--dep', 'build_options',
                                            '-Mroot=' + str(out / 'actual.zig'), '-Mbuild_options=' + str(out / 'options.zig')])
                    result = subprocess.run(command, capture_output=True, text=True, timeout=180)
                    if marker:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(marker, result.stderr)
                    else:
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class NativeCleanup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='aether-cleanup-host-')
        cls.addClassCleanup(cls.temporary.cleanup)
        out = Path(cls.temporary.name)
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        formatter = block(native, 'fn nativeCleanupTrace(')
        finish = block(native, 'fn finish(')
        tail = finish[finish.index('    stopContexts(s);'):]
        tail = tail[:tail.index('    if (!states[1 - active].terminal)')]
        reclaim = block(native, '        0x20002 => {')
        scaffold = '''const std = @import("std");
const options = @import("build_options");
const FsRoles = @compileError("OFFLINE_FS_ROLES");
const block_closed = @compileError("OFFLINE_FS_BLOCK");
const Frame = struct {};
const Reset = struct {
    value: u8 = 9,
    fn reset(s: *@This()) void { s.value = 0; }
};
const State = struct {
    app_binding: struct { clock: u64 = 0 } = .{},
    root: [1]u64 = .{7},
    backing: [2][4096]u8 align(4096) = @splat(@splat(165)),
    records_storage: [2]struct { value: u64 = 0 } = @splat(.{ .value = 9 }),
    children: [2]Reset = @splat(.{}),
    execution: Reset = .{},
    terminal: bool = true,
    admitted: bool = true,
    count: usize = 2,
    generation: u64 = 1,
    fn payload(s: *@This()) *align(4096) [2][4096]u8 { return &s.backing; }
    fn records(s: *@This()) *@TypeOf(s.records_storage) { return &s.records_storage; }
    fn childRecords(s: *@This()) []Reset { return &s.children; }
};
var states: [3]State = @splat(.{});
var active: usize = 0;
var reclaimed: usize = 0;
var response: i64 = 99;
var stopped: bool = false;
var notified: bool = false;
var detached: bool = false;
var frame: Frame = .{};
const supervised = true;
const serial = struct { fn write(s: []const u8) void { std.debug.print("{s}", .{s}); } };
fn require(ok: bool) void {
    if (!ok) {
        std.debug.print("HOST CLEANUP invariant rejected\\n", .{});
        std.process.exit(91);
    }
}
fn stopContexts(_: *State) void { stopped = true; }
fn notifyParent(_: *State) void { require(stopped); notified = true; }
fn rotate() void { require(stopped and notified); active = 2; }
fn select() *const Frame { return &frame; }
fn aliases(s: *State, detach: bool) void {
    require(s.root[0] == 0 and detach and s.admitted and s.terminal);
    detached = true;
}
fn publishSustained() void { require(!states[0].admitted and reclaimed == 1); }
fn result(_: *State, value: i64) void { response = value; }
'''
        source = scaffold + restart_prelude(native) + af09_prelude(native) + formatter + '\nfn finishTail() *const Frame {\nconst s = &states[0];\n' + tail
        source += 'return select();\n}\nfn reclaim() *const Frame {\n'
        source += 'const slot: usize = 0; const s = &states[slot]; const caller = &states[2];\n'
        source += 'switch (@as(u64, 0x20002)) {\n' + reclaim + ',\nelse => unreachable,\n}\nreturn select();\n}\n'
        source += '''pub fn main() void {
    if (options.live) {
        states[0].terminal = false;
        _ = reclaim();
        require(response == -16 and reclaimed == 0 and !detached);
        require(states[0].admitted and states[0].root[0] == 7);
        for (states[0].backing) |page| for (page) |value| require(value == 165);
    } else {
        _ = finishTail();
        _ = reclaim();
        require(stopped and notified and active == 2 and detached);
        require(response == 0 and reclaimed == 1 and !states[0].admitted);
        require(states[0].count == 0 and states[0].execution.value == 0);
        for (states[0].backing) |page| for (page) |value| require(value == 0);
        for (states[0].records_storage) |record| require(record.value == 0);
        for (states[0].children) |child| require(child.value == 0);
    }
    std.debug.print("HOST CLEANUP PASS\\n", .{});
}
'''
        cls.binaries = {}
        for mode in ('trace', 'disabled', 'live', 'dirty', 'dirty-last'):
            path = out / (mode + '.zig')
            text = source
            if mode in ('dirty', 'dirty-last'):
                anchor = '            for (s.payload()) |*page| require(std.mem.allEqual(u64, std.mem.bytesAsSlice(u64, page), 0));'
                if text.count(anchor) != 1:
                    raise AssertionError('actual reclaim verification context changed')
                dirty = '[0][0]' if mode == 'dirty' else '[1][4095]'
                text = text.replace(anchor, f'            s.payload(){dirty} = 128;\n' + anchor)
            path.write_text(text)
            opts = out / (mode + '-options.zig')
            opts.write_text(f'pub const native_service_cleanup_trace = {str(mode != "disabled").lower()};\n'
                            'pub const native_skip_zero = false;\npub const native_signal_actions = false;\n'
                            f'pub const live = {str(mode == "live").lower()};\n')
            binary = out / mode
            command = ['zig', 'build-exe', '--dep', 'build_options', '-Mroot=' + str(path),
                       '-Mbuild_options=' + str(opts), '-femit-bin=' + str(binary),
                       '--cache-dir', str(out/'cache'), '--global-cache-dir', str(ROOT/'.zig-cache/global')]
            result = subprocess.run(af09_command(command), capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise AssertionError(result.stderr)
            cls.binaries[mode] = binary

        # Actual verification expression; every byte offset covers word/page edges.
        verification = 'for (s.payload()) |*page| require(std.mem.allEqual(u64, std.mem.bytesAsSlice(u64, page), 0));'
        if native.count(verification) != 1:
            raise AssertionError('actual full backing verification context changed')
        expression = verification.replace('require(', 'if (!(').replace('));', '))) return false;')
        for mode in ('coverage', 'omit-last-word', 'omit-last-page'):
            check = expression
            if mode == 'omit-last-word':
                check = check.replace('std.mem.bytesAsSlice(u64, page)', 'std.mem.bytesAsSlice(u64, page)[0..511]')
            if mode == 'omit-last-page':
                check = check.replace('s.payload()', 's.payload()[0..1]')
            text = scaffold + 'fn checked(s: *State) bool { ' + check + ' return true; }\n'
            text += '''pub fn main() void {
    const s = &states[0];
    @memset(std.mem.asBytes(&s.backing), 0);
    require(checked(s));
    for (0..8192) |offset| {
        for ([_]u8{1, 128}) |dirty| {
            s.backing[offset / 4096][offset % 4096] = dirty;
            if (checked(s)) {
                std.debug.print("HOST CLEANUP coverage rejected offset={d}\\n", .{offset});
                std.process.exit(91);
            }
            s.backing[offset / 4096][offset % 4096] = 0;
        }
    }
    require(checked(s));
    std.debug.print("HOST CLEANUP coverage PASS\\n", .{});
}
'''
            path = out / (mode + '.zig')
            path.write_text(text)
            binary = out / mode
            command = ['zig', 'build-exe', '--dep', 'build_options', '-Mroot=' + str(path),
                       '-Mbuild_options=' + str(out/'trace-options.zig'), '-femit-bin=' + str(binary),
                       '--cache-dir', str(out/'cache'), '--global-cache-dir', str(ROOT/'.zig-cache/global')]
            result = subprocess.run(af09_command(command), capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise AssertionError(result.stderr)
            cls.binaries[mode] = binary

    def run_mode(self, mode):
        return subprocess.run(af09_command([str(self.binaries[mode])]), capture_output=True, text=True, timeout=5)

    def test_actual_stop_select_and_reclaim_order_and_complete_reset(self):
        result = self.run_mode('trace')
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [line for line in result.stderr.splitlines() if line.startswith('NATIVE CLEANUP ')]
        self.assertEqual(rows, [f'NATIVE CLEANUP v=1 slot=0 generation=1 phase={phase} '
                              f'selected={0 if phase == 1 else 2} pages=2 reclaimed={int(phase == 7)}'
                              for phase in range(1, 8)])

    def test_disabled_trace_preserves_cleanup_without_output(self):
        result = self.run_mode('disabled')
        self.assertEqual((result.returncode, result.stderr), (0, 'HOST CLEANUP PASS\n'))

    def test_live_owner_is_denied_before_detach_zero_or_trace(self):
        result = self.run_mode('live')
        self.assertEqual((result.returncode, result.stderr), (0, 'HOST CLEANUP PASS\n'))

    def test_dirty_backing_rejects_before_verified_or_reclaimed_markers(self):
        for mode in ('dirty', 'dirty-last'):
            result = self.run_mode(mode)
            self.assertEqual(result.returncode, 91, result.stderr)
            self.assertIn('HOST CLEANUP invariant rejected\n', result.stderr)
            self.assertIn('phase=5 ', result.stderr)
            self.assertNotIn('phase=6 ', result.stderr)
            self.assertNotIn('phase=7 ', result.stderr)

    def test_complete_word_scan_rejects_every_byte_and_truncated_scans(self):
        result = self.run_mode('coverage')
        self.assertEqual((result.returncode, result.stderr), (0, 'HOST CLEANUP coverage PASS\n'))
        for mode, offset in [('omit-last-word', 4088), ('omit-last-page', 4096)]:
            result = self.run_mode(mode)
            self.assertEqual(result.returncode, 91, result.stderr)
            self.assertIn(f'HOST CLEANUP coverage rejected offset={offset}\n', result.stderr)

    def test_native_oracle_rejects_partial_reordered_foreign_or_false_reclaim(self):
        lines = []
        for generation in (1, 2, 3):
            lines.append(f'NATIVE terminal slot=0 generation={generation} kind=1 detail=0')
            lines.extend(f'NATIVE CLEANUP v=1 slot=0 generation={generation} phase={phase} '
                         f'selected={0 if phase == 1 else 2} pages=8192 '
                         f'reclaimed={generation if phase == 7 else generation-1}'
                         for phase in range(1, 8))
        lines.append('NATIVE supervisor result=100 reclaimed=3')
        serial = '\n'.join(lines) + '\n'
        self.assertEqual(check_pool_cleanup_trace(serial)['cleanup_trace_version'], 1)
        broken = [serial.replace('phase=5 ', 'phase=4 ', 1), serial.replace('slot=0', 'slot=1', 1),
                  serial.replace('pages=8192', 'pages=128', 1), serial.replace('v=1', 'v=2', 1),
                  '\n'.join(lines[:-1])+'\n', serial.replace('reclaimed=1', 'reclaimed=0', 1),
                  '\n'.join(lines[1:])+'\n', serial + lines[1]+'\n']
        reordered = lines.copy()
        reordered[8], reordered[7] = reordered[7], reordered[8]
        broken.append('\n'.join(reordered)+'\n')
        for changed in broken:
            with self.assertRaisesRegex(ValueError, 'pool cleanup v1'):
                check_pool_cleanup_trace(changed)
