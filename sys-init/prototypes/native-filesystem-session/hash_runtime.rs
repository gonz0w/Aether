// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! One closed hash-leaf Owner. Kernel and channel observations supply authority.
#[cfg(all(native_rescue_diskless, any(not(native_rescue), not(native_base_development),
    native_serial_boot, native_engine_restart, native_engine_loss, native_development_terminal)))]
compile_error!("diskless rescue requires the dedicated rescue Owner");

#[cfg(all(native_rescue_tools, not(any(native_rescue_diskless, native_rescue_storage))))]
compile_error!("rescue tools require diskless or storage rescue");

#[cfg(all(native_rescue_storage, any(not(native_rescue), not(native_rescue_set),
    not(native_rescue_tools), not(native_base_development), native_rescue_diskless,
    native_serial_boot, native_engine_restart, native_engine_loss, native_development_terminal)))]
compile_error!("storage rescue requires its exclusive base rescue set Owner");

#[cfg(all(native_rescue_paths, not(native_rescue_storage)))]
compile_error!("path rescue requires the storage rescue Owner");

#[cfg(all(native_rescue_names, not(native_rescue_paths)))]
compile_error!("name rescue requires the path rescue Owner");

#[cfg(all(native_rescue_inspect, not(native_rescue_names)))]
compile_error!("inspection rescue requires the named rescue Owner");

#[cfg(all(native_rescue_transform, not(native_rescue_inspect)))]
compile_error!("transformation rescue requires the inspection rescue Owner");

#[cfg(all(native_rescue_dirs, not(native_rescue_transform)))]
compile_error!("directory rescue requires transformation rescue Owner");

use abi29_dispatch_core::startup::Identity;
use core::{mem::MaybeUninit, ptr};
use fd_startup::{Binding, ForkStreams, PEER_COUNT, PIPE_COUNT, Plan, SOURCE_COUNT, Source};
#[cfg(all(native_rescue_tr, any(not(native_rescue_tools), fs_development_make,
    fs_development_disk, fs_development_cc)))]
compile_error!("rescue tr requires the base diskless tools Owner");
#[cfg(all(native_rescue_set, any(not(native_rescue_tools), native_rescue_tr,
    fs_development_make, fs_development_disk, fs_development_cc)))]
compile_error!("rescue set requires the exclusive base rescue tools Owner");
use filesystem_readonly::{Binding as FileBinding, Files, Payload, SHUTDOWN_REQUESTS};
use filesystem_service::{
    Channel, Message,
    channel::{Framed, Io},
};
use fork_streams::{Caller, Outcome, SessionPipe, State};
use owner_control::{AppControl, Control, Deadline, Observation, Status};
#[path = "hash_frames.rs"]
pub mod hash_frames;
#[path = "hash_process.rs"]
pub mod hash_process;
#[path = "stream_transport.rs"]
mod stream_transport;
// Only private baseline restoration is selected; public MODE remains unsupported.
#[allow(dead_code)]
#[path = "tty_mode.rs"]
mod tty_mode;
use hash_process::{Phase, Role, Settlement, Tree};
#[cfg(native_package_removal)]
mod removal_client;
#[cfg(native_development)]
#[path = "development_runtime.rs"]
mod development;
#[cfg(native_development_terminal)]
mod development_terminal;
#[cfg(all(
    native_development_terminal,
    any(
        all(not(native_base_development), not(fs_development_cc)),
        all(native_installed, not(native_development_desktop)),
        native_engine_loss,
        native_engine_restart,
        native_serial_boot
    )
))]
compile_error!("framed terminal requires a dedicated development image");
#[cfg(any(native_engine_restart, all(test, native_base_development)))]
mod development_restart;
#[cfg(all(native_engine_restart, any(not(native_base_development), native_engine_loss, native_installed)))]
compile_error!("filesystem restart requires its own base development image");
#[cfg(all(native_serial_boot, any(not(native_base_development), native_installed, native_engine_loss)))]
compile_error!("serial boot requires the base development profile");
#[cfg(native_installed)]
#[path = "first_boot.rs"]
mod first_boot;
#[cfg(all(native_installed, not(native_development)))]
compile_error!("Installed startup requires the dedicated interactive service");
#[cfg(all(native_development_desktop, any(
    not(native_base_development), not(native_development_terminal), native_engine_restart,
    all(any(fs_development_make, fs_development_cc),
        not(all(native_interactive, fs_development_make, fs_development_cc))),
)))]
compile_error!("desktop console requires the base or interactive compiler terminal");
#[cfg(all(fs_visible_roles, any(not(native_development_desktop), native_installed)))]
compile_error!("visible role reads require the base desktop console");
#[cfg(all(native_interactive, any(not(fs_visible_roles), not(native_development_desktop), native_engine_loss, native_engine_restart)))]
compile_error!("interactive lifetime requires the visible development desktop");
#[cfg(native_interactive)]
#[path = "interactive_lifetime.rs"]
mod interactive_lifetime;
const TRACE_EVENT_BYTES: usize = if cfg!(native_package_import) { 5 } else { 3 };
#[cfg(native_package_import)]
type TraceCount = u16;
#[cfg(not(native_package_import))]
type TraceCount = u8;
const SNAPSHOT: usize = if cfg!(native_package_query) {
    0
} else {
    filesystem_readonly::SNAPSHOT_BYTES
};
// Import's measured direct command uses931 events. Keep a finite1024-slot
// ledger; query/legacy retain their existing lifetime-derived capacities.
const TRACE_EVENTS: usize = if cfg!(native_package_import) {
    1024
} else if cfg!(native_package_query) {
    3 * 4 * 15 + 4 * 15
} else {
    3 * 15 * 3 + 2 * 9
};
#[cfg(native_package_mawk)]
const OUTPUT: &[u8] = b"bytecount\t0.1\tdependency\n";
#[cfg(not(any(native_package_mawk, native_package_query)))]
const OUTPUT: &[u8] = b"bef57ec7f53a6d40beb640a780a639c83bc29ac8a9816f1fc6c5c6dcd93c4721\n";
fn zero(n: i64) -> Result<(), i64> {
    if n == 0 {
        Ok(())
    } else {
        Err(if n < 0 { n } else { -5 })
    }
}
fn fs(e: filesystem_readonly::Error) -> i64 {
    match e {
        filesystem_readonly::Error::Remote(n) | filesystem_readonly::Error::Transport(n) => n,
        filesystem_readonly::Error::Invalid => -22,
        filesystem_readonly::Error::Full => -28,
        _ => -5,
    }
}
fn tty_errno(error: serial_tty::Error) -> i64 {
    if !cfg!(native_development) { return -5; }
    match error {
        serial_tty::Error::WouldBlock => -11,
        serial_tty::Error::Interrupted => -4,
        serial_tty::Error::Denied => -13,
        serial_tty::Error::Stale => -9,
        serial_tty::Error::HungUp => -32,
        serial_tty::Error::Backend(value) => i64::from(value),
        _ => -5,
    }
}
fn word(raw: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn source(selector: u32) -> Source {
    Source {
        reference: 0x7a000001 | selector << 16,
        selector,
        rights: if selector == 0 { 1 } else { 2 },
        bound: 16,
    }
}
fn caller(id: Identity) -> Caller {
    if id.slot == 1 {
        Caller::Parent
    } else {
        Caller::Participant {
            slot: id.slot as usize - 1,
            generation: id.epoch,
        }
    }
}
fn binding(id: Identity, generation: u64) -> FileBinding {
    FileBinding {
        slot: id.slot as u8,
        process_generation: id.epoch as u8,
        handle: id.handle,
        map_generation: generation,
    }
}
fn record_trace_event(
    trace: &mut [u8; TRACE_EVENTS * TRACE_EVENT_BYTES],
    count: &mut TraceCount,
    kind: u8,
    pid: u32,
    value: u32,
) -> Result<(), i64> {
    if usize::from(*count) >= TRACE_EVENTS {
        return Err(-28);
    }
    #[cfg(native_package_import)]
    {
        if !(1..=4).contains(&kind) {
            return Err(-22);
        }
        let pid = u16::try_from(pid).map_err(|_| -5)?;
        let value = u16::try_from(value).map_err(|_| -5)?;
        let at = usize::from(*count) * TRACE_EVENT_BYTES;
        trace[at] = kind;
        trace[at + 1..at + 3].copy_from_slice(&pid.to_le_bytes());
        trace[at + 3..at + 5].copy_from_slice(&value.to_le_bytes());
    }
    #[cfg(not(native_package_import))]
    {
        let pid = u8::try_from(pid).map_err(|_| -5)?;
        let value = u8::try_from(value).map_err(|_| -5)?;
        let at = usize::from(*count) * TRACE_EVENT_BYTES;
        trace[at..at + 3].copy_from_slice(&[kind, pid, value]);
    }
    *count = count.checked_add(1).ok_or(-28)?;
    Ok(())
}
#[cfg(all(native_package_import, not(native_development)))]
#[cfg_attr(native_package_removal, allow(dead_code))]
fn import_trace_chunk(
    trace: &[u8; TRACE_EVENTS * TRACE_EVENT_BYTES],
    events: TraceCount,
    work: &mut [u8; 4096],
    offset: usize,
    count: usize,
) -> Result<usize, i64> {
    let total = usize::from(events);
    if total > TRACE_EVENTS {
        return Err(-22);
    }
    let end = offset
        .checked_add(count)
        .filter(|end| *end <= total)
        .ok_or(-22)?;
    if count > 256 || (count == 0 && (total != 0 || offset != 0)) {
        return Err(-22);
    }
    work.fill(0);
    let mut length = 0;
    append(work, &mut length, b"AETHER IMPORT TRACE v=1 total=")?;
    decimal(work, &mut length, total as u32)?;
    append(work, &mut length, b" offset=")?;
    decimal(work, &mut length, offset as u32)?;
    append(work, &mut length, b" events=")?;
    decimal(work, &mut length, count as u32)?;
    append(work, &mut length, b" data=")?;
    const HEX: &[u8; 16] = b"0123456789abcdef";
    for byte in &trace[offset * TRACE_EVENT_BYTES..end * TRACE_EVENT_BYTES] {
        append(
            work,
            &mut length,
            &[HEX[(byte >> 4) as usize], HEX[(byte & 15) as usize]],
        )?;
    }
    append(work, &mut length, b"\n")?;
    Ok(length)
}
#[cfg(native_package_import)]
#[inline(never)]
fn retire_import_pipe(pipe: &mut SessionPipe, pending: [bool; PEER_COUNT]) {
    // Keep one core's retirement behind a direct call so its stack is auditable.
    pipe.retire_if_idle(pending);
}
#[derive(Clone, Copy)]
enum CreditKind {
    NamespaceData,
    NamespaceProbe,
    NamespaceWait,
    PeerData,
    PeerProbe,
    PeerWait,
    ControlScan,
}
// Phase4-only, disjoint synchronous leaf charges. Unclassified debits (including
// prepayments) remain the residual of ordinary spent credits minus these fields.
#[cfg(native_package_import)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct CreditTrace {
    counts: [u32; 7],
    origin: u8,
    enabled: bool,
    frozen: bool,
}
#[cfg(native_package_import)]
impl CreditTrace {
    const fn new(enabled: bool) -> Self {
        Self {
            counts: [0; 7],
            origin: 0,
            enabled,
            frozen: false,
        }
    }
    #[inline(never)]
    fn row(&self, out: &mut [u8; 31], full: bool) -> usize {
        if !self.enabled || self.origin == 0 {
            return 0;
        }
        out[..6].copy_from_slice(b"CR0 ?\n");
        out[4] = self.origin;
        if !full || self.counts.iter().any(|n| *n >= 1 << 20) {
            return 6;
        }
        out[..6].copy_from_slice(b"CR1 ? ");
        out[4] = self.origin;
        const BASE64: &[u8; 64] =
            b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        for i in 0..24 {
            let bit = i * 6;
            let field = bit / 20;
            let shift = bit % 20;
            let mut value = self.counts[field] >> shift;
            if shift > 14 && field < 6 {
                value |= self.counts[field + 1] << (20 - shift);
            }
            out[6 + i] = BASE64[(value & 63) as usize];
        }
        out[30] = b'\n';
        31
    }
}
struct Budget {
    #[cfg(native_package_import)]
    credit: CreditTrace,
    #[cfg(native_package_import)]
    last_namespace_op: u8,
    #[cfg(native_package_import)]
    rmdir_reply: [u8; 6],
    #[cfg(native_package_import)]
    rmdir_epoch: u64,
    left: u32,
    reserve: u32,
    deadline: Deadline,
    sequence: u64,
    tick: u64,
    failed: i64,
    #[cfg(native_interactive)]
    lifetime: interactive_lifetime::Clock,
}
impl Budget {
    fn timeout(&mut self, origin: u8, status: i64) {
        #[cfg(native_package_import)]
        if self.credit.enabled && !self.credit.frozen && self.credit.origin == 0 && status == -110 {
            self.credit.origin = origin;
        }
        let _ = (origin, status);
    }
    fn account(&mut self, start: u32, kind: CreditKind) {
        #[cfg(native_package_import)]
        if self.credit.enabled && !self.credit.frozen {
            self.credit.counts[kind as usize] += start - self.left;
        }
        let _ = (start, kind);
    }
    fn freeze(&mut self, status: i64) {
        self.timeout(b'F', status);
        #[cfg(native_package_import)]
        {
            self.credit.frozen = true;
        }
    }
    fn spend(&mut self, count: u32) -> Result<(), i64> {
        if self.failed != 0 {
            self.timeout(b'I', self.failed);
            return Err(self.failed);
        }
        let Some(left) = self.left.checked_sub(count) else {
            self.timeout(b'C', -110);
            return Err(-110);
        };
        self.left = left;
        Ok(())
    }
    fn observe(&mut self, k: &mut impl Control) -> Result<(), i64> {
        self.spend(1)?;
        #[cfg(native_interactive)]
        self.lifetime.observe(k.ctl(0x2800f, 0, 0).0)?;
        let raw = k.observe_events();
        self.timeout(b'O', raw.0);
        let seen = Observation::checked(raw)?;
        if seen.tick < self.tick || seen.sequence < self.sequence {
            return Err(-5);
        }
        self.tick = seen.tick;
        let checked = if cfg!(native_interactive) { Ok(seen.sequence) } else { self.deadline.check(raw) };
        self.timeout(b'D', checked.err().unwrap_or(0));
        self.sequence = checked?;
        Ok(())
    }
    fn before(&mut self, k: &mut impl Control) -> Result<(), i64> {
        self.observe(k)?;
        self.spend(1)
    }
    fn park(&mut self, k: &mut impl Control, sequence: u64) -> Result<(), i64> {
        self.before(k)?;
        // Serial input has no SESSION event. Sample it after one clock tick,
        // retaining the absolute session deadline and monotonic history.
        let wake = if cfg!(native_development) {
            Deadline::after(self.tick, 1)?
        } else { self.deadline };
        let raw = k.park_events(sequence, Some(wake));
        #[cfg(native_interactive)]
        self.lifetime.observe(k.ctl(0x2800f, 0, 0).0)?;
        #[cfg(native_development)]
        if raw.0 == -110 {
            return self.observe(k);
        }
        self.timeout(b'K', raw.0);
        let seen = Observation::checked(raw)?;
        if seen.tick < self.tick || seen.sequence < self.sequence || seen.sequence < sequence {
            return Err(-5);
        }
        self.tick = seen.tick;
        let checked = if cfg!(native_interactive) { Ok(seen.sequence) } else { self.deadline.check(raw) };
        self.timeout(b'W', checked.err().unwrap_or(0));
        self.sequence = checked?;
        Ok(())
    }
    fn before_as(&mut self, k: &mut impl Control, kind: CreditKind) -> Result<(), i64> {
        let start = self.left;
        let result = self.before(k);
        self.account(start, kind);
        result
    }
    fn observe_as(&mut self, k: &mut impl Control, kind: CreditKind) -> Result<(), i64> {
        let start = self.left;
        let result = self.observe(k);
        self.account(start, kind);
        result
    }
    fn park_as(
        &mut self,
        k: &mut impl Control,
        sequence: u64,
        kind: CreditKind,
    ) -> Result<(), i64> {
        let start = self.left;
        let result = self.park(k, sequence);
        self.account(start, kind);
        result
    }
    fn transfer(
        &mut self,
        k: &mut impl Control,
        cap: u64,
        bytes: &mut [u8],
        writing: bool,
        namespace: bool,
    ) -> Result<i64, i64> {
        let start = self.left;
        let result = match self.before(k) {
            Ok(()) => Ok(k.transfer(cap, bytes, writing)),
            Err(error) => Err(error),
        };
        let raw = result.unwrap_or_else(|error| error);
        let productive = result.is_ok() && raw > 0 && raw as u64 <= bytes.len() as u64;
        let kind = match (namespace, productive) {
            (true, true) => CreditKind::NamespaceData,
            (true, false) => CreditKind::NamespaceProbe,
            (false, true) => CreditKind::PeerData,
            (false, false) => CreditKind::PeerProbe,
        };
        self.account(start, kind);
        self.timeout(b'F', raw);
        result
    }
}
#[derive(Clone, Copy)]
struct End {
    cap: u64,
    owned: bool,
    attempted: bool,
    status: i64,
}
impl End {
    const EMPTY: Self = Self {
        cap: 0,
        owned: false,
        attempted: false,
        status: -5,
    };
}
#[derive(Clone, Copy)]
struct Peer {
    #[cfg(native_rescue_diskless)]
    file_sequence: u64,
    ends: [End; 4],
    frame: [u8; 32],
    at: usize,
    pending: bool,
    credits: u8,
    #[cfg(native_development)]
    frame_deadline: u64,
}
#[derive(Clone, Copy)]
#[cfg_attr(native_package_removal, allow(dead_code))]
enum RunPhase {
    Ready,
    Greeting,
    #[cfg(not(native_development))]
    Seed,
    ColdAuth,
    Root,
    Dispatch,
    Finish,
}
#[derive(Clone, Copy)]
struct Failure {
    code: i64,
    phase: RunPhase,
    tick: u64,
    requests: u32,
    left: u32,
}
impl Failure {
    fn row(&self, out: &mut [u8; 96]) -> Option<usize> {
        fn text(out: &mut [u8; 96], at: &mut usize, value: &[u8]) -> Option<()> {
            let end = at.checked_add(value.len()).filter(|n| *n <= out.len())?;
            out[*at..end].copy_from_slice(value);
            *at = end;
            Some(())
        }
        fn number(out: &mut [u8; 96], at: &mut usize, mut value: u64) -> Option<()> {
            let mut digits = [0; 20];
            let mut begin = digits.len();
            loop {
                begin -= 1;
                digits[begin] = b'0' + (value % 10) as u8;
                value /= 10;
                if value == 0 {
                    break;
                }
            }
            text(out, at, &digits[begin..])
        }
        let mut at = 0;
        text(out, &mut at, b"AETHER HASH FAIL v=1 c=")?;
        if self.code < 0 {
            text(out, &mut at, b"-")?;
        }
        number(out, &mut at, self.code.unsigned_abs())?;
        text(out, &mut at, b" p=")?;
        text(
            out,
            &mut at,
            match self.phase {
                RunPhase::Ready => b"ready",
                RunPhase::Greeting => b"greeting",
                #[cfg(not(native_development))]
            RunPhase::Seed => b"seed",
                RunPhase::ColdAuth => b"cold-auth",
                RunPhase::Root => b"root",
                RunPhase::Dispatch => b"dispatch",
                RunPhase::Finish => b"finish",
            },
        )?;
        text(out, &mut at, b" t=")?;
        number(out, &mut at, self.tick)?;
        text(out, &mut at, b" n=")?;
        number(out, &mut at, u64::from(self.requests))?;
        text(out, &mut at, b" b=")?;
        number(out, &mut at, u64::from(self.left))?;
        text(out, &mut at, b"\n")?;
        Some(at)
    }
}
impl Peer {
    const EMPTY: Self = Self {
        #[cfg(native_rescue_diskless)]
        file_sequence: 1,
        ends: [End::EMPTY; 4],
        frame: [0; 32],
        at: 0,
        pending: false,
        credits: 0,
        #[cfg(native_development)]
        frame_deadline: 0,
    };
}
fn namespace_import_mutation(phase: u8, op: u64, operand: u64) -> bool {
    matches!(op, 16 | 17)
        && cfg!(all(native_package_import, native_package_hash_cold))
        && (phase == 4
            || cfg!(native_development) && phase == 8
                && (op == 17 || cfg!(native_rescue_dirs) && matches!(operand, 0o700 | 0o755)))
}

#[cfg(all(test, native_development, native_package_import, native_package_hash_cold))]
#[test]
fn development_directory_mode_transport_is_profile_and_phase_scoped() {
    for mode in [0o700, 0o755] {
        assert_eq!(namespace_import_mutation(8, 16, mode), cfg!(native_rescue_dirs));
        assert!(!namespace_import_mutation(5, 16, mode));
    }
    for mode in [0, 0o644, 0o777, 0o4700] {
        assert!(!namespace_import_mutation(8, 16, mode));
    }
    assert!(namespace_import_mutation(8, 17, 1));
    assert!(namespace_import_mutation(4, 16, 0o644));
    assert!(!namespace_import_mutation(8, 15, 0o700));
}

const fn namespace_request_limit(import_phase: u8) -> u32 {
    if cfg!(fs_development_cc) {
        16384
    } else if cfg!(native_development) {
        8192
    } else if cfg!(native_package_import) {
        match import_phase {
            4 => 8192,
            5 | 6 => 512,
            7 => 2048,
            _ => 256,
        }
    } else {
        256
    }
}

#[cfg(all(test, native_development))]
#[test]
fn development_namespace_request_limit_is_compiler_scoped() {
    let expected = if cfg!(fs_development_cc) { 16384 } else { 8192 };
    for phase in 1..=8 {
        assert_eq!(namespace_request_limit(phase), expected);
    }
}
/// Armed only across one exclusive Files call; pointers loan disjoint fixed-slot
/// fields. No pointer to Runtime, workspace, request or application is retained.
pub struct Namespace<K: Control> {
    kernel: K,
    reader: u64,
    writer: u64,
    budget: *mut Budget,
    count: *mut u32,
    ends: *mut [End; 4],
    bodies: usize,
    cleanup: bool,
    import_phase: u8,
    closed: Option<[i64; 2]>,
}
impl<K: Control> Namespace<K> {
    #[cfg(native_installed)]
    fn installed_settings(
        &mut self,
        out: &mut [u8; owner_control::FILE_ARGUMENT_BYTES],
    ) -> Result<(), i64> {
        out.fill(0);
        let mut settings = [0; first_boot::SETTINGS_BYTES];
        let mut frame = [0; 64];
        Channel::receive(self, &mut frame)?;
        settings[..64].copy_from_slice(&frame);
        Channel::receive(self, &mut frame)?;
        if frame[16..].iter().any(|byte| *byte != 0) {
            return Err(-22);
        }
        settings[64..].copy_from_slice(&frame[..16]);
        let expected: &[u8; first_boot::SETTINGS_BYTES] =
            include_bytes!(env!("AETHER_FIRST_BOOT_FILE"));
        if &settings != expected {
            return Err(-22);
        }
        first_boot::prepare(&settings, out).map_err(|_| -22)
    }

    fn disarm(&mut self) {
        self.budget = ptr::null_mut();
        self.count = ptr::null_mut();
        self.ends = ptr::null_mut();
    }
    fn frame_timeout(&mut self, result: Result<(), i64>) {
        if !self.budget.is_null() && self.closed.is_none() && self.import_phase == 4 {
            // SAFETY: same live armed Budget loan as before(). Io observes every
            // returned -110 first; an untagged Framed timeout is POLLS exhaustion.
            unsafe {
                (&mut *self.budget).timeout(b'P', result.err().unwrap_or(0));
            }
        }
    }
    fn before(&mut self) -> Result<(), i64> {
        if self.budget.is_null() || self.closed.is_some() {
            return Err(-9);
        }
        // SAFETY: caller arms exclusive disjoint final-slot loans through this call.
        unsafe { (&mut *self.budget).before(&mut self.kernel) }
    }
    fn verify(&mut self, engine: u64) -> Result<(), filesystem_readonly::Error> {
        loop {
            self.before()
                .map_err(filesystem_readonly::Error::Transport)?;
            // SAFETY: same live exclusive loan, no Runtime access until disarm.
            let sequence = unsafe { (*self.budget).sequence };
            let raw = self.kernel.ctl(0x20001, engine, 0);
            if raw.0 > 0 {
                if raw.0 != 1 || raw.2 != 1 {
                    return Err(filesystem_readonly::Error::Protocol);
                }
                break;
            }
            if raw.0 < 0 {
                return Err(filesystem_readonly::Error::Transport(raw.0));
            }
            // Recheck terminal after preserving the sequence and before parking.
            self.before()
                .map_err(filesystem_readonly::Error::Transport)?;
            let again = self.kernel.ctl(0x20001, engine, 0);
            if again.0 > 0 {
                if again.0 != 1 || again.2 != 1 {
                    return Err(filesystem_readonly::Error::Protocol);
                }
                break;
            }
            if again.0 < 0 {
                return Err(filesystem_readonly::Error::Transport(again.0));
            }
            // SAFETY: same loan; original observation survives both queries.
            unsafe { (&mut *self.budget).park(&mut self.kernel, sequence) }
                .map_err(filesystem_readonly::Error::Transport)?;
        }
        let mut byte = [0];
        self.before()
            .map_err(filesystem_readonly::Error::Transport)?;
        if self.kernel.transfer(self.reader, &mut byte, false) != 0 {
            return Err(filesystem_readonly::Error::Protocol);
        }
        self.before()
            .map_err(filesystem_readonly::Error::Transport)?;
        if self.kernel.transfer(self.writer, &mut byte, true) != -32 {
            return Err(filesystem_readonly::Error::Protocol);
        }
        Ok(())
    }
}
impl<K: Control> Io for &mut Namespace<K> {
    fn transfer(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
        if self.budget.is_null() || self.closed.is_some() {
            return -9;
        }
        // SAFETY: same disjoint armed Budget loan as before().
        unsafe {
            (&mut *self.budget)
                .transfer(
                    &mut self.kernel,
                    if writing { self.writer } else { self.reader },
                    bytes,
                    writing,
                    true,
                )
                .unwrap_or_else(|error| error)
        }
    }
    fn wait(&mut self, _: bool) -> i64 {
        if cfg!(native_package_import) && self.import_phase == 4 {
            if self.budget.is_null() || self.closed.is_some() {
                return -9;
            }
            // SAFETY: the same exclusive live loan as before(). Preserve the
            // observation preceding EAGAIN; park's own observation must not
            // absorb an event published between that transfer and this wait.
            let budget = unsafe { &mut *self.budget };
            let sequence = budget.sequence;
            return match budget.park_as(&mut self.kernel, sequence, CreditKind::NamespaceWait) {
                Ok(()) => 0,
                Err(error) => error,
            };
        }
        match self.before() {
            Err(e) => e,
            Ok(()) => self.kernel.ctl(0x1fffe, 0, 0).0,
        }
    }
    fn close(&mut self) -> [i64; 2] {
        Channel::close(*self)
    }
}
impl<K: Control> Channel for Namespace<K> {
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        if self.budget.is_null() || self.closed.is_some() {
            return Err(-9);
        }
        if self.bodies != 0 {
            self.bodies -= 1;
        } else {
            let q = |at: usize| u64::from_le_bytes(frame[at..at + 8].try_into().unwrap());
            let op = q(8);
            let query_directory =
                op == 15 && cfg!(all(native_package_query, native_package_hash_cold));
            let realtime = op == 18
                && cfg!(all(native_development, fs_development_make, not(fs_development_disk)))
                && frame[24..].iter().all(|&byte| byte == 0);
            let visible = cfg!(fs_visible_roles) && op == 20 && self.import_phase == 8
                && q(40) | q(48) | q(56) == 0
                && if cfg!(native_desktop_network) {
                    ((1..=9).contains(&q(24)) && q(32) < 5 * 1024 * 1024
                        && q(32) % 4096 == 0)
                        || (cfg!(native_desktop_personal) && q(24) == 10 && q(32) == 0)
                } else {
                    match q(24) {
                        1..=6 => q(32) < 5 * 1024 * 1024 && q(32) % 4096 == 0,
                        7 => q(32) == 0, // Single configuration page, never an image.
                        _ => false,
                    }
                };
            let truncate = op == 19
                && cfg!(all(native_development, native_package_import, not(native_installed)))
                && self.import_phase == 8
                && q(24) != 0
                && frame[32..].iter().all(|&byte| byte == 0);
            let import_mutation = namespace_import_mutation(self.import_phase, op, q(32));
            if &frame[..8] != b"AFSRPC09"
                || !(matches!(op, 1..=12 | 14) || query_directory || import_mutation || realtime || truncate || visible)
            {
                return Err(-22);
            }
            // SAFETY: count is a disjoint live monotonic loan. Count attempts
            // before transport effects; data-body frames never mint more credit.
            let count = unsafe { &mut *self.count };
            let limit = namespace_request_limit(self.import_phase)
                - if self.cleanup { 0 } else { SHUTDOWN_REQUESTS };
            if *count >= limit || self.cleanup && !matches!(op, 3 | 4) {
                return Err(-28);
            }
            *count += 1;
            #[cfg(native_package_import)]
            // SAFETY: same exclusive armed loan as before(); the header passed
            // the opcode/role and count checks. Body frames do not change it.
            unsafe {
                let budget = &mut *self.budget;
                budget.last_namespace_op = op as u8;
                if self.import_phase == 4 && !budget.credit.frozen {
                    budget.rmdir_reply[4] &= !1;
                    if op == 11 {
                        budget.rmdir_reply = [0, 0, 0, 0, 3, 0];
                        budget.rmdir_epoch = q(16);
                    }
                }
            }
            let n = match op {
                16 if import_mutation => {
                    if q(24) == 0 || q(32) & !0o777 != 0 || q(40) | q(48) | q(56) != 0 {
                        return Err(-22);
                    }
                    0
                }
                17 if import_mutation => {
                    let from = q(40) & 0xffffffff;
                    let to = q(40) >> 32;
                    if q(24) == 0
                        || q(32) == 0
                        || !(1..=255).contains(&from)
                        || !(1..=255).contains(&to)
                        || q(48) | q(56) != 0
                    {
                        return Err(-22);
                    }
                    8 + from + to
                }
                1 | 5 => q(40),
                7..=11 => (q(40) & 0xffffffff) + (q(40) >> 32),
                _ => 0,
            };
            if n > 4096 {
                return Err(-22);
            }
            self.bodies = (n as usize).div_ceil(64);
        }
        let mut copy = *frame;
        let result = Framed(&mut *self).send(&mut copy);
        self.frame_timeout(result);
        result
    }
    fn receive(&mut self, frame: &mut Message) -> Result<(), i64> {
        let result = Framed(&mut *self).receive(frame);
        self.frame_timeout(result);
        #[cfg(native_package_import)]
        if !self.budget.is_null() && self.import_phase == 4 {
            // SAFETY: the exclusive armed Budget loan is live. Record only the
            // first receive for this op11 header; Client remains the validator.
            let budget = unsafe { &mut *self.budget };
            if !budget.credit.frozen && budget.rmdir_reply[4] & 131 == 3 {
                let mut flags = 131;
                if result.is_ok() {
                    let q = |at: usize| u64::from_le_bytes(frame[at..at + 8].try_into().unwrap());
                    flags |= 4 | (u8::from(q(32) != 0) << 5) | (u8::from(q(40) != 0) << 6);
                    if &frame[..8] == b"AFSRPC09"
                        && q(16) == budget.rmdir_epoch
                        && q(24) == 0
                        && q(56) == 0
                    {
                        flags |= 8;
                    }
                    if let Ok(code) = i32::try_from(q(8) as i64) {
                        budget.rmdir_reply[..4].copy_from_slice(&code.to_le_bytes());
                        flags |= 16;
                    }
                    budget.rmdir_reply[5] = u8::try_from(q(48)).unwrap_or(255);
                }
                budget.rmdir_reply[4] = flags;
            }
        }
        result
    }
    fn close(&mut self) -> [i64; 2] {
        if let Some(value) = self.closed {
            return value;
        }
        if self.ends.is_null() {
            return [-9; 2];
        }
        // SAFETY: exclusive journal loan; each prepaid physical close is marked
        // before its one leaf call. No ordinary deadline or retry is introduced.
        let result = unsafe {
            [self.reader, self.writer].map(|cap| {
                let Some(end) = (&mut *self.ends)
                    .iter_mut()
                    .find(|e| e.cap == cap && e.owned)
                else {
                    return -9;
                };
                if end.attempted {
                    return end.status;
                }
                end.attempted = true;
                end.status = self.kernel.close(cap);
                end.status
            })
        };
        self.closed = Some(result);
        self.disarm();
        result
    }
}
#[cfg(not(native_package_query))]
struct ClearSnapshot<'a>(&'a mut [u8; SNAPSHOT]);
#[cfg(not(native_package_query))]
impl Drop for ClearSnapshot<'_> {
    fn drop(&mut self) {
        self.0.fill(0);
    }
}
// Last observed EPIPE in the active import operation, before containment closes channels.
#[cfg(native_package_import)]
#[derive(Clone, Copy)]
enum ImportFailureSource {
    Peer { slot: u8, writing: bool, family: u8, opcode: u8 },
    NamespaceTransport,
    NamespaceReply,
}
#[cfg(native_package_import)]
impl ImportFailureSource {
    fn peer(slot: usize, writing: bool, peer: &Peer) -> Self {
        let (family, opcode) = if peer.at < 16 {
            (b'?', 0)
        } else {
            match &peer.frame[..8] {
                magic if magic == filesystem_readonly::MAGIC => (b'F', peer.frame[8]),
                magic if magic == hash_frames::EXEC_MAGIC => (b'X', 0),
                magic if magic == hash_frames::FORK_MAGIC => (b'K', 0),
                b"AEZFC001" => (b'C', 0),
                _ => (b'S', peer.frame[0]),
            }
        };
        Self::Peer { slot: slot as u8, writing, family, opcode }
    }
    fn row(source: Option<Self>, last_namespace_op: u8) -> [u8; 16] {
        const HEX: &[u8; 16] = b"0123456789abcdef";
        let mut row = match source {
            Some(Self::NamespaceTransport) => *b"IO FS xport N00\n",
            Some(Self::NamespaceReply) => *b"IO FS reply N00\n",
            None => *b"IO untraced N00\n",
            Some(Self::Peer { slot, writing, family, opcode }) => {
                let mut row = *b"IO P0W S00  N00\n";
                row[4] = b'0' + slot;
                row[5] = if writing { b'W' } else { b'R' };
                row[7] = family;
                row[8] = HEX[usize::from(opcode >> 4)];
                row[9] = HEX[usize::from(opcode & 15)];
                row
            }
        };
        row[13] = HEX[usize::from(last_namespace_op >> 4)];
        row[14] = HEX[usize::from(last_namespace_op & 15)];
        row
    }
}
pub struct Runtime<K: AppControl> {
    #[cfg(native_package_import)]
    failed_io: Option<ImportFailureSource>,
    kernel: K,
    budget: Budget,
    tree: Tree,
    streams: State,
    peers: [Peer; PEER_COUNT],
    engine_ends: [End; 4],
    engine: u64,
    files: MaybeUninit<Files<Namespace<K>>>,
    files_live: bool,
    requests: u32,
    payload: Payload<'static>,
    next_map: u64,
    saved: [u8; hash_frames::EXEC],
    arguments: [u8; owner_control::FILE_ARGUMENT_BYTES],
    #[cfg(native_package_mawk)]
    command_pids: [u32; 2],
    stdout: usize,
    stderr: usize,
    root_status: Option<i32>,
    #[cfg(native_development)]
    recent: [u8; 6],
    #[cfg(native_development_terminal)]
    console: development_terminal::Console,
    #[cfg(native_development_desktop)]
    dual: development_terminal::Dual,
    mutations: usize,
    trace: [u8; TRACE_EVENTS * TRACE_EVENT_BYTES],
    trace_events: TraceCount,
    #[cfg(native_package_import)]
    expected_output: [u8; 512],
    #[cfg(native_package_import)]
    expected_output_len: usize,
    tty: Option<(
        serial_tty::Terminal,
        serial_tty::Bindings,
        serial_tty::Caller,
        tty_mode::State,
    )>,
    contained: bool,
    halt_attempted: bool,
    console_attempted: bool,
    #[cfg(native_package_removal)]
    removal_result: ([u8; 32], u8, u32),
    phase: RunPhase,
    failure: Option<Failure>,
}
impl<K: AppControl> Runtime<K> {
    fn import_phase(&self) -> u8 {
        #[cfg(native_package_import)]
        { self.payload.phase() }
        #[cfg(not(native_package_import))]
        { 0 }
    }

    #[cfg(native_development)]
    fn budget_time(&self) -> u64 {
        #[cfg(native_interactive)]
        { self.budget.lifetime.now() }
        #[cfg(not(native_interactive))]
        { self.budget.tick }
    }
    fn request_limit(&self) -> u32 {
        namespace_request_limit(self.import_phase())
    }

    #[cfg(native_package_import)]
    fn output(&self) -> &[u8] {
        &self.expected_output[..self.expected_output_len]
    }
    #[cfg(not(native_package_import))]
    fn output(&self) -> &'static [u8] {
        #[cfg(native_package_query)]
        {
            if self.payload.phase() == 4 {
                b"usr/local/bin/bytecount\t9be898e042f8770aaf58fd93ce6e1d04acf9b4721e8acf31651634017f6870f7\t42904\t0755\nusr/local/share/licenses/bytecount/LICENSE\t904f4df177e4f135c1c39893a81db4c5199909a3bd9a2f5ad7c449fab7e92c1c\t1286\t0644\n"
            } else {
                b"bytecount\t0.1\tdependency\n"
            }
        }
        #[cfg(not(native_package_query))]
        {
            OUTPUT
        }
    }

    // Release the stream-construction frame before entering the dispatch loop.
    #[cfg_attr(native_package_query, inline(never))]
    pub fn initialize_in_place<'a>(
        slot: &'a mut MaybeUninit<Self>,
        kernel: K,
        payload: Payload<'static>,
    ) -> Result<&'a mut Self, i64> {
        let console = [
            if cfg!(native_development) { Some(source(0)) } else { None },
            Some(source(1)), Some(source(2)),
        ];
        #[cfg(not(native_package_import))]
        let streams = State::new(console, core::array::from_fn(|_| SessionPipe::new()))
            .map_err(i64::from)?;
        let deadline = Deadline::after(0, 6000)?;
        let p = slot.as_mut_ptr();
        // SAFETY: exclusive aligned final slot; project disjoint raw fields only.
        // No whole Runtime or Files temporary, and no reference before all fields
        // are initialized. The owning kernel is moved last after fallible work.
        unsafe {
            #[cfg(native_package_import)]
            State::initialize_at(ptr::addr_of_mut!((*p).streams), console).map_err(i64::from)?;
            macro_rules! put {
                ($field:ident, $value:expr) => {
                    ptr::addr_of_mut!((*p).$field).write($value)
                };
            }
            put!(
                budget,
                Budget {
                    #[cfg(native_package_import)]
                    credit: CreditTrace::new(payload.phase() == 4),
                    #[cfg(native_package_import)]
                    last_namespace_op: 0,
                    #[cfg(native_package_import)]
                    rmdir_reply: [0; 6],
                    #[cfg(native_package_import)]
                    rmdir_epoch: 0,
                    // One million transfer/scan credits covered about 89 s
                    // of the combined serial workload. Bound the whole 330 s
                    // session separately from the per-frame and RPC deadlines.
                    left: if cfg!(native_development) { 4_000_000 } else { 1_000_000 } - 12,
                    reserve: 12,
                    deadline,
                    sequence: 0,
                    tick: 0,
                    failed: 0,
                    #[cfg(native_interactive)]
                    lifetime: interactive_lifetime::Clock::new(),
                }
            );
            put!(tree, Tree::new());
            #[cfg(not(native_package_import))]
            put!(streams, streams);
            put!(peers, [Peer::EMPTY; PEER_COUNT]);
            put!(engine_ends, [End::EMPTY; 4]);
            put!(engine, 0);
            put!(files, MaybeUninit::uninit());
            put!(files_live, false);
            put!(requests, 0);
            put!(payload, payload);
            put!(next_map, 1);
            put!(saved, [0; hash_frames::EXEC]);
            put!(arguments, [0; owner_control::FILE_ARGUMENT_BYTES]);
            #[cfg(native_package_mawk)]
            put!(command_pids, [0; 2]);
            put!(stdout, 0);
            put!(stderr, 0);
            put!(root_status, None);
            #[cfg(native_development)]
            put!(recent, [0; 6]);
            #[cfg(native_development_terminal)]
            put!(console, development_terminal::Console::NEW);
            #[cfg(native_development_desktop)]
            put!(dual, development_terminal::Dual::NEW);
            put!(mutations, 0);
            put!(trace, [0; TRACE_EVENTS * TRACE_EVENT_BYTES]);
            put!(trace_events, 0);
            #[cfg(native_package_import)]
            {
                put!(expected_output, [0; 512]);
                put!(expected_output_len, 0);
            }
            put!(tty, None);
            put!(contained, false);
            put!(halt_attempted, false);
            put!(console_attempted, false);
            #[cfg(native_package_removal)]
            put!(removal_result, ([0; 32], 0, 0));
            put!(phase, RunPhase::Ready);
            put!(failure, None);
            #[cfg(native_package_import)]
            put!(failed_io, None);
            put!(kernel, kernel);
            Ok(slot.assume_init_mut())
        }
    }
    fn ctl(&mut self, op: u64, handle: u64, value: u64) -> Result<Status, i64> {
        self.budget.before_as(&mut self.kernel, CreditKind::ControlScan)?;
        let result = self.kernel.ctl(op, handle, value);
        self.budget.timeout(b'F', result.0);
        Ok(result)
    }
    fn receipt(&mut self, process: u64) -> Result<Status, i64> {
        self.budget.before_as(&mut self.kernel, CreditKind::ControlScan)?;
        let result = self.kernel.receipt(process);
        self.budget.timeout(b'F', result.0);
        Ok(result)
    }
    fn trace_room(&self) -> Result<(), i64> {
        if usize::from(self.trace_events) < TRACE_EVENTS {
            Ok(())
        } else {
            Err(-28)
        }
    }
    fn trace_event(&mut self, kind: u8, pid: u32, value: u32) -> Result<(), i64> {
        record_trace_event(&mut self.trace, &mut self.trace_events, kind, pid, value)
    }
    fn files<R>(
        &mut self,
        f: impl FnOnce(&mut Files<Namespace<K>>) -> Result<R, filesystem_readonly::Error>,
    ) -> Result<R, i64> {
        if !self.files_live {
            return Err(-9);
        }
        // SAFETY: successful in-place construction set files_live. The mutable
        // Files borrow and three disjoint loans cannot escape this synchronous call.
        let files = unsafe { self.files.assume_init_mut() };
        let (budget, count, ends) = (&mut self.budget, &mut self.requests, &mut self.engine_ends);
        files
            .configure(|io| {
                io.budget = budget;
                io.count = count;
                io.ends = ends;
                Ok(())
            })
            .map_err(fs)?;
        #[cfg(all(native_development, not(native_interactive)))]
        let containing_deadline = self.budget.deadline;
        #[cfg(native_interactive)]
        let elapsed_deadline = self.budget.lifetime.operation()?;
        #[cfg(native_interactive)]
        self.budget.before(&mut self.kernel)?;
        #[cfg(all(native_development, not(native_interactive)))]
        {
            self.budget.before(&mut self.kernel)?;
            self.budget.deadline = Deadline::after(0,
                self.budget.tick.checked_add(6000).ok_or(-28)?.min(containing_deadline.get()))?;
        }
        let result = f(files);
        #[cfg(all(native_development, not(native_interactive)))]
        { self.budget.deadline = containing_deadline; }
        #[cfg(native_interactive)]
        self.budget.lifetime.restore(elapsed_deadline);
        #[cfg(native_package_import)]
        if self.failure.is_none() {
            match result {
                Err(filesystem_readonly::Error::Transport(-32)) => {
                    self.failed_io = Some(ImportFailureSource::NamespaceTransport)
                }
                Err(filesystem_readonly::Error::Remote(-32)) => {
                    self.failed_io = Some(ImportFailureSource::NamespaceReply)
                }
                _ => {}
            }
        }
        let result = result.map_err(fs);
        self.budget
            .timeout(b'F', result.as_ref().err().copied().unwrap_or(0));
        let disarmed = files.configure(|io| {
            io.disarm();
            Ok(())
        });
        // A closed client can reject configure after recording both closes.
        if result.is_ok() && disarmed.is_err() && files.cleanup().is_none() {
            return Err(-5);
        }
        result
    }
    fn pair(&mut self, factory: u64, peer: Option<usize>) -> Result<[u64; 4], i64> {
        for pair in 0..2 {
            let got = self.ctl(0x24000, factory, 0)?;
            if got.0 <= 0 {
                return Err(if got.0 < 0 { got.0 } else { -5 });
            }
            for (side, cap) in [got.0 as u64, got.1].into_iter().enumerate() {
                let end = End {
                    cap,
                    owned: true,
                    ..End::EMPTY
                };
                if let Some(i) = peer {
                    self.peers[i].ends[2 * pair + side] = end;
                } else {
                    self.engine_ends[2 * pair + side] = end;
                }
                if cap >> 24 != 0xd1
                    || cap & 255 != side as u64 + 1
                    || (cap >> 8) & 255 == 0
                    || (cap >> 8) & 255
                        > if peer.is_some() {
                            if cfg!(native_package_import) { 96 } else { 15 }
                        } else {
                            3
                        }
                    || if peer.is_some() {
                        (cap >> 16) & 255 >= if cfg!(native_package_import) { 18 } else { 10 }
                    } else {
                        if cfg!(native_package_import) {
                            !matches!((cap >> 16) & 255, 18 | 19)
                        } else {
                            !matches!((cap >> 16) & 255, 10 | 11)
                        }
                    }
                {
                    return Err(-5);
                }
            }
        }
        let caps = if let Some(i) = peer {
            self.peers[i].ends.map(|e| e.cap)
        } else {
            self.engine_ends.map(|e| e.cap)
        };
        if (0..4).any(|i| caps[..i].contains(&caps[i])) {
            return Err(-5);
        }
        Ok(caps)
    }
    // Each connection requires fresh channels and both epoch-bound greetings.
    #[cfg_attr(not(native_engine_restart), inline(always))]
    fn connect_engine(&mut self, generation: i64) -> Result<(), i64> {
        if self.engine != 0 || self.files_live {
            return Err(-16);
        }
        self.budget.spend(4)?; // Prepay all acquired endpoints, including a known launch refusal.
        let caps = self.pair(0xd002, None)?;
        self.budget.before(&mut self.kernel)?;
        // Unknown launch may have transferred these exact endpoints: never retry.
        self.engine_ends[0].owned = false;
        self.engine_ends[3].owned = false;
        let got = self.kernel.engine(caps[0], caps[3]);
        if got != (0xb0000001 | (generation << 8)) {
            if got < 0 {
                self.engine_ends[0].owned = true;
                self.engine_ends[3].owned = true;
            }
            return Err(if got < 0 { got } else { -5 });
        }
        self.engine = got as u64;
        self.budget.before(&mut self.kernel)?;
        let region = if cfg!(native_installed) { [0, 520192, 7] } else { [8, 2097152, 7] };
        zero(self.kernel.delegate(self.engine, &region))?;
        loop {
            let s = self.ctl(0x20001, self.engine, 0)?;
            if s.0 != 0 || s.1 > 1 || s.2 != 0 {
                return Err(-5);
            }
            if s.1 == 1 {
                break;
            }
            self.ctl(0x1fffe, 0, 0)?;
        }
        let import_phase = self.import_phase();
        #[allow(unused_mut)]
        let mut io = Namespace {
            kernel: self.kernel.clone(),
            reader: caps[2],
            writer: caps[1],
            budget: &mut self.budget,
            count: &mut self.requests,
            ends: &mut self.engine_ends,
            bodies: 0,
            cleanup: false,
            import_phase,
            closed: None,
        };
        self.phase = RunPhase::Greeting;
        #[cfg(native_installed)]
        io.installed_settings(&mut self.arguments)?;
        #[cfg(native_package_removal)]
        {
            let request = &removal_client::AETHER_REMOVAL_REQUEST;
            let pin: &[u8; 32] = include_bytes!(env!("AETHER_REMOVAL_DIGEST"));
            self.removal_result = removal_client::exchange(&mut &mut io, request, pin)?;
            io.verify(self.engine).map_err(fs)?;
            if Channel::close(&mut io) != [0; 2] { return Err(-5); }
            self.phase = RunPhase::Finish;
        }
        #[cfg(not(native_package_removal))]
        {
            let files = Files::connect_in_place(&mut self.files, io, caps[0], self.payload)
                .map_err(|e| fs(e.error))?;
            files
                .configure(|io| {
                    io.disarm();
                    Ok(())
                })
                .map_err(fs)?;
            self.files_live = true;
        }
        Ok(())
    }
    // Mounting and verifying the disk finishes before any application is polled.
    #[cfg_attr(native_package_query, inline(never))]
    fn provision(
        &mut self,
        work: &mut [u8; 4096],
        #[cfg(native_package_query)] caches: filesystem_readonly::Caches<'static>,
    ) -> Result<(), i64> {
        self.connect_engine(1)?;
        #[cfg(native_package_removal)]
        let _ = (work, caches);
        #[cfg(not(native_package_removal))]
        {
            if cfg!(native_package_hash_cold) {
                self.phase = RunPhase::ColdAuth;
                #[cfg(not(native_package_query))]
                self.files(|f| f.cold(work))?;
                #[cfg(native_package_query)]
                self.files(|f| f.cold(work, caches))?;
                #[cfg(native_package_import)]
                {
                    #[cfg(not(native_development))]
                    { self.expected_output_len = self
                        .payload
                        .expected_output(&mut self.expected_output)
                        .map_err(|_| -22)?; }
                }
            } else {
                #[cfg(not(native_development))]
                {
                let effects = self.payload.seed_mutations();
                // Bootstrap /pkg is engine-local; six other creates, all payload
                // writes and six held-reference lookups precede seven shutdown RPCs.
                #[cfg(not(native_package_query))]
                let rpc = u32::try_from(effects - 1 + 6).map_err(|_| -28)?;
                #[cfg(native_package_query)]
                let rpc = u32::try_from(effects + 32).map_err(|_| -28)?;
                if self
                    .requests
                    .checked_add(rpc + SHUTDOWN_REQUESTS)
                    .is_none_or(|n| n > self.request_limit())
                {
                    return Err(-28);
                }
                self.start_seed()?;
                self.mutations = self.files(|f| f.seed(work))?;
                self.finish_seed()?;
                }
            }
            work.fill(0);
        }
        Ok(())
    }
    #[cfg(not(native_development))]
    #[cfg_attr(native_package_removal, allow(dead_code))]
    fn start_seed(&mut self) -> Result<(), i64> {
        if cfg!(native_package_hash_cold)
            || !matches!(self.phase, RunPhase::Greeting)
            || self.budget.deadline.get() != 6000
            || !self.files_live
            || self.engine == 0
            || self.mutations != 0
        {
            return Err(-9);
        }
        // Both greetings are already published. A fresh successful check under
        // startup's outgoing bound must precede the absolute workload deadline.
        self.budget.observe(&mut self.kernel)?;
        self.budget.deadline = Deadline::after(0, 24000)?;
        self.phase = RunPhase::Seed;
        Ok(())
    }
    #[cfg(not(native_development))]
    #[cfg_attr(native_package_removal, allow(dead_code))]
    fn finish_seed(&mut self) -> Result<(), i64> {
        if cfg!(native_package_hash_cold)
            || !matches!(self.phase, RunPhase::Seed)
            || self.budget.deadline.get() != 24000
            || !self.files_live
            || self.engine == 0
        {
            return Err(-9);
        }
        if self.mutations != self.payload.seed_mutations()
            || self.mutations
                > if cfg!(any(native_package_mawk, native_package_query)) {
                    80
                } else {
                    67
                }
        {
            return Err(-5);
        }
        // Never reuse a cached tick or extend an already expired seed phase.
        self.budget.observe(&mut self.kernel)?;
        let deadline = self.budget.tick.checked_add(6000).ok_or(-22)?.min(30000);
        self.budget.deadline = Deadline::after(0, deadline)?;
        self.phase = RunPhase::Finish;
        Ok(())
    }
    fn id(&self, i: usize) -> Result<Identity, i64> {
        self.tree.at(i).and_then(|p| p.identity).ok_or(-9)
    }
    fn expected(&self, i: usize) -> Result<hash_frames::Expected, i64> {
        let id = self.id(i)?;
        let p = self.tree.peer(id)?;
        Ok(hash_frames::Expected {
            identity: id,
            parent: p.parent,
            generation: p.generation,
            role: p.role,
        })
    }
    fn file_binding(&self, i: usize) -> Result<FileBinding, i64> {
        let e = self.expected(i)?;
        Ok(binding(e.identity, e.generation))
    }
    fn io(&mut self, i: usize, bytes: &mut [u8], writing: bool) -> Result<(), i64> {
        struct Steps<'a, K: Control> {
            k: &'a mut K,
            b: &'a mut Budget,
            cap: u64,
        }
        impl<K: Control> stream_transport::Steps for Steps<'_, K> {
            fn transfer(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
                self.b
                    .transfer(self.k, self.cap, bytes, writing, false)
                    .unwrap_or_else(|error| error)
            }
            fn wait(&mut self, _: bool) -> i64 {
                let result = match self.b.before_as(self.k, CreditKind::PeerWait) {
                    Err(e) => e,
                    Ok(()) => self.k.ctl(0x1fffe, 0, 0).0,
                };
                self.b.timeout(b'F', result);
                result
            }
        }
        let cap = self.peers[i].ends[if writing { 3 } else { 0 }];
        if !cap.owned || cap.attempted {
            return Err(-9);
        }
        #[cfg(all(native_development, not(native_interactive)))]
        let containing_deadline = self.budget.deadline;
        #[cfg(native_interactive)]
        let elapsed_deadline = self.budget.lifetime.operation()?;
        #[cfg(native_interactive)]
        self.budget.before(&mut self.kernel)?;
        #[cfg(all(native_development, not(native_interactive)))]
        {
            self.budget.before(&mut self.kernel)?;
            self.budget.deadline = Deadline::after(0,
                self.budget.tick.checked_add(6000).ok_or(-28)?
                    .min(containing_deadline.get())
                    .min(if self.peers[i].frame_deadline == 0 { u64::MAX } else { self.peers[i].frame_deadline }))?;
        }
        let result = stream_transport::transfer(
            &mut Steps {
                k: &mut self.kernel,
                b: &mut self.budget,
                cap: cap.cap,
            },
            bytes,
            writing,
        );
        #[cfg(all(native_development, not(native_interactive)))]
        { self.budget.deadline = containing_deadline; }
        #[cfg(native_interactive)]
        self.budget.lifetime.restore(elapsed_deadline);
        #[cfg(native_package_import)]
        if result == Err(-32) {
            self.failed_io = Some(ImportFailureSource::peer(i + 1, writing, &self.peers[i]));
        }
        result
    }
    #[cfg_attr(all(fs_development_cc, native_development_desktop), inline(never))]
    fn root(&mut self, work: &mut [u8; 4096]) -> Result<(), i64> {
        if self.budget.left < 40 {
            return Err(-28);
        }
        self.budget.spend(6)?;
        self.peers[0].credits = 6;
        let caps = self.pair(0xd001, Some(0))?;
        work.fill(0);
        #[cfg(native_package_query)]
        {
            const END: usize = 16 + owner_control::FILE_ARGUMENT_BYTES;
            #[cfg(native_package_import)]
            {
                work[..8].copy_from_slice(b"AENAP004");
                work[8..16].copy_from_slice(&1200u64.to_le_bytes());
                #[cfg(not(native_development))]
                self.payload
                    .launch_arguments((&mut work[16..END]).try_into().unwrap())
                    .map_err(|_| -22)?;
                #[cfg(all(native_development, not(native_installed)))]
                development::launch_arguments((&mut work[16..END]).try_into().unwrap())?;
                #[cfg(native_installed)]
                {
                    // Provision prepared these bytes from the verified private
                    // prefix before both grant greetings and cold admission.
                    work[16..END].copy_from_slice(&self.arguments);
                    self.arguments.fill(0);
                }
            }
            #[cfg(not(native_package_import))]
            {
                work[..8].copy_from_slice(b"AENAP003");
                work[8..16].copy_from_slice(&560u64.to_le_bytes());
                query_launch_arguments(
                    (&mut work[16..END]).try_into().unwrap(),
                    self.payload.phase(),
                )?;
            }
            for (at, value) in [
                (END, self.engine),
                (END + 8, self.engine_ends[2].cap),
                (END + 16, self.engine_ends[1].cap),
            ] {
                work[at..at + 8].copy_from_slice(&value.to_le_bytes());
            }
        }
        #[cfg(not(native_package_query))]
        {
            work[..8].copy_from_slice(b"AENAP002");
            work[8..16].copy_from_slice(&320u64.to_le_bytes());
            launch_arguments((&mut work[16..288]).try_into().unwrap());
            for (at, value) in [
                (288, self.engine),
                (296, self.engine_ends[2].cap),
                (304, self.engine_ends[1].cap),
            ] {
                work[at..at + 8].copy_from_slice(&value.to_le_bytes());
            }
        }
        self.budget.before(&mut self.kernel)?;
        self.peers[0].ends[2].owned = false;
        self.peers[0].ends[1].owned = false;
        #[cfg(not(native_package_query))]
        let record: &[u8; 320] = (&work[..320]).try_into().unwrap();
        #[cfg(not(native_package_query))]
        let got = self.kernel.launch_app(record, caps[2], caps[1]);
        #[cfg(native_package_query)]
        let got = self.kernel.launch_query(
            (&work[..if cfg!(native_package_import) {
                1200
            } else {
                560
            }])
                .try_into()
                .unwrap(),
            caps[2],
            caps[1],
        );
        work.fill(0);
        if got != 0xb0000102 {
            if got < 0 {
                self.peers[0].ends[2].owned = true;
                self.peers[0].ends[1].owned = true;
            }
            return Err(if got < 0 { got } else { -5 });
        }
        let id = Identity::admitted(1, 1, got as u64).map_err(i64::from)?;
        self.tree.root(id, self.next_map)?;
        let generation = self.next_map;
        if !cfg!(native_rescue_diskless) {
            self.files(|f| f.admit_root(binding(id, generation)))?;
        }
        let who = serial_tty::Caller {
            identity: id.handle,
            generation: 1,
        };
        let (mut terminal, refs) = serial_tty::Terminal::admit(
            id.handle,
            who,
            [
                serial_tty::Rights::READ.union(serial_tty::Rights::MODE),
                serial_tty::Rights::WRITE,
                serial_tty::Rights::WRITE,
            ],
            serial_tty::Mode::IMMEDIATE,
        )
        .map_err(tty_errno)?;
        let mode = tty_mode::State::admit(&mut terminal, &refs, who)?;
        self.tty = Some((terminal, refs, who, mode));
        let mut plan = Plan {
            identity: id,
            shell: 1,
            parent: fd_startup::SUPERVISOR_PID,
            generation: self.next_map,
            bindings: [Binding::default(); 16],
            sources: [Source::default(); SOURCE_COUNT],
            history: [0; PIPE_COUNT],
        };
        plan.bindings[0] = Binding {
            kind: if cfg!(native_development) { 4 } else { 6 },
            selector: if cfg!(native_development) { 0 } else { 1 },
            cloexec: 0,
        };
        #[cfg(native_development)]
        { plan.sources[0] = source(0); }
        for n in 1..3 {
            plan.bindings[n] = Binding {
                kind: 4,
                selector: n as u8,
                cloexec: 0,
            };
            plan.sources[n] = source(n as u32);
        }
        let raw: &mut [u8; hash_frames::STARTUP] =
            (&mut work[..hash_frames::STARTUP]).try_into().unwrap();
        hash_frames::encode(&plan, Role::Shell, raw)?;
        self.io(0, raw, true)?;
        work.fill(0);
        Ok(())
    }
    fn validate_files(&mut self, i: usize, plan: &Plan) -> Result<(), i64> {
        let b = self.file_binding(i)?;
        let actual = if cfg!(all(native_rescue_tools, not(native_rescue_storage))) { (0, 0) } else { self.files(|f| f.file_view(b))? };
        let mut present = 0;
        let mut cloexec = 0;
        for v in &plan.bindings {
            if v.kind == 3 {
                present |= 1 << v.selector;
                if v.cloexec != 0 {
                    cloexec |= 1 << v.selector;
                }
            }
        }
        if actual != (present, cloexec) {
            return Err(-9);
        }
        Ok(())
    }
    fn frozen(&mut self, id: Identity) -> Result<u64, i64> {
        loop {
            let s = self.ctl(0x23004, id.handle, 0)?;
            if s.0 > 0 {
                return Ok(s.0 as u64);
            }
            if s.0 < 0 {
                return Err(s.0);
            }
            self.ctl(0x1fffe, 0, 0)?;
        }
    }
    fn close_peer(&mut self, i: usize) -> Result<(), i64> {
        let mut error = 0;
        for end in &mut self.peers[i].ends {
            if !end.owned || end.attempted {
                continue;
            }
            if self.peers[i].credits == 0 {
                return Err(-5);
            }
            self.peers[i].credits -= 1;
            end.attempted = true;
            end.status = self.kernel.close(end.cap);
            if end.status != 0 {
                error = end.status;
            }
        }
        zero(error)
    }
    fn allocate_map(&mut self) -> Result<u64, i64> {
        self.next_map = self
            .next_map
            .checked_add(1)
            .filter(|n| *n != u64::MAX)
            .ok_or(-28)?;
        Ok(self.next_map)
    }
    #[cfg(native_package_query)]
    fn exec_map(&mut self, current: u64) -> Result<u64, i64> {
        let next = current
            .checked_add(1)
            .filter(|n| *n != u64::MAX)
            .ok_or(-28)?;
        // A re-entered shell may fork. Its next child must get a newer map
        // than this image, even when exec advanced beyond the last fork.
        self.next_map = self.next_map.max(next);
        Ok(next)
    }
    // The fork transaction's snapshot and copy locals are independent of the
    // exec branch. Release them before the poll loop dispatches another frame.
    #[cfg_attr(native_package_import, inline(never))]
    fn fork(&mut self, i: usize, work: &mut [u8; 4096]) -> Result<(), i64> {
        let expected = self.expected(i)?;
        #[cfg(native_development_desktop)]
        if self.graphical_shell(i) {
            // Authenticate MODE on the fresh shell's own channel, then strip
            // that grant from the fork snapshot before staging any child.
            hash_frames::graphical_fork(&mut work[32..hash_frames::FORK])?;
        }
        let (plan, sequence) = hash_frames::request(
            &work[..hash_frames::FORK],
            hash_frames::FORK_MAGIC,
            expected,
        )?;
        #[cfg(native_package_import)]
        {
            #[cfg(native_development_terminal)]
            self.tree.fork_request(expected.identity)?;
            #[cfg(not(native_development_terminal))]
            {
                self.tree.forker(expected.identity)?;
                if cfg!(any(not(native_rescue_tools), native_rescue_storage)) {
                    self.files(|f| f.fork_allowed(binding(expected.identity, expected.generation)))?;
                }
            }
        }
        #[cfg(not(native_package_import))]
        self.tree.shell(expected.identity)?;
        self.streams
            .validate_context(caller(expected.identity), &plan)
            .map_err(i64::from)?;
        self.validate_files(i, &plan)?;
        #[cfg(not(native_development))]
        self.trace_room()?;
        let freeze = self.frozen(expected.identity)?;
        #[cfg(native_development)]
        if cfg!(native_rescue_tools) && (i != 0 || self.tree.at(1).is_some()) {
            return self.development_refuse_fork(i, sequence, freeze, -11);
        }
        #[cfg(native_development)]
        if self.trace_events as usize > TRACE_EVENTS - 3 {
            return self.development_refuse_fork(i, sequence, freeze, -28);
        }
        #[cfg(native_development_terminal)]
        {
            // A capacity refusal consumes only this validated fork.
            let capacity = self.tree.foreground_capacity(expected.identity)
                || cfg!(fs_development_cc)
                    && expected.identity != self.id(0)?
                    && !self.console.active();
            if self.console.interrupted
                || !capacity
                || self.tree.forker(expected.identity) == Err(-11)
            {
                return self.development_refuse_fork(i, sequence, freeze, -11);
            }
            match self.files(|f| f.fork_allowed(binding(expected.identity, expected.generation))) {
                Ok(()) => (),
                Err(-11) => return self.development_refuse_fork(i, sequence, freeze, -11),
                Err(code) => return Err(code),
            }
        }
        if self.budget.left < 40 || self.requests > self.request_limit() - SHUTDOWN_REQUESTS {
            return Err(-28);
        }
        let generation = self.allocate_map()?;
        let child = match self.tree.stage(expected.identity, sequence, generation) {
            Ok(child) => child,
            #[cfg(native_development)]
            Err(-28) => return self.development_refuse_fork(i, sequence, freeze, -28),
            Err(code) => return Err(code),
        };
        let c = child.slot as usize - 1;
        self.peers[c] = Peer::EMPTY;
        self.budget.spend(6)?;
        self.peers[c].credits = 6;
        let caps = match self.pair(0xd001, Some(c)) {
            Ok(v) => v,
            Err(e) => {
                self.close_peer(c)?;
                self.tree.cancelled(child, e)?;
                zero(self.ctl(0x23005, expected.identity.handle, freeze)?.0)?;
                let mut reply = hash_frames::receipt(b"AEZFR001", sequence, e)?;
                self.io(i, &mut reply, true)?;
                return Ok(());
            }
        };
        self.streams
            .stage_from(caller(expected.identity), child.pid, &plan)
            .map_err(i64::from)?;
        self.budget.before(&mut self.kernel)?;
        self.peers[c].ends[2].owned = false;
        self.peers[c].ends[1].owned = false;
        let result = self.kernel.copy(
            expected.identity.handle,
            child.slot,
            freeze,
            caps[2],
            caps[1],
        );
        if result != child.handle as i64 {
            if !(-4095..=-1).contains(&result) {
                self.tree.poison();
                return Err(-5);
            }
            self.peers[c].ends[2].owned = true;
            self.peers[c].ends[1].owned = true;
            self.streams.cancel_stage(child.pid).map_err(i64::from)?;
            self.close_peer(c)?;
            zero(self.ctl(0x23005, expected.identity.handle, freeze)?.0)?;
            self.tree.cancelled(child, result)?;
            let mut reply = hash_frames::receipt(b"AEZFR001", sequence, result)?;
            self.io(i, &mut reply, true)?;
            return Ok(());
        }
        self.tree.copied(child, result)?;
        #[cfg(native_development_terminal)]
        {
            // A copied shell cannot become a signal target by inheriting FDs.
            self.budget.before(&mut self.kernel)?;
            if self.kernel.terminal_sigint(child.handle, false) != -13 {
                return Err(-5);
            }
        }
        self.trace_event(1, expected.identity.pid, child.pid)?;
        let parent = binding(expected.identity, expected.generation);
        let child_binding = binding(child, self.next_map);
        if cfg!(any(not(native_rescue_tools), native_rescue_storage)) {
            self.files(|f| f.inherit(parent, child_binding))?;
        }
        let mut inherited = plan;
        inherited.identity = child;
        inherited.parent = expected.identity.pid;
        inherited.generation = self.next_map;
        let raw: &mut [u8; hash_frames::STARTUP] =
            (&mut work[..hash_frames::STARTUP]).try_into().unwrap();
        hash_frames::encode(&inherited, expected.role, raw)?;
        self.io(c, raw, true)?;
        Ok(())
    }
    fn child_ready(&mut self, i: usize, raw: &[u8; 32]) -> Result<(), i64> {
        let e = self.expected(i)?;
        let p = *self.tree.peer(e.identity)?;
        if i == 0
            || p.phase != Phase::Starting
            || hash_frames::decode_receipt(raw, b"AEZFC001", p.sequence)? != e.identity.pid as i64
        {
            return Err(-9);
        }
        self.streams
            .child_ready(e.identity.pid)
            .map_err(i64::from)?;
        let parent = (0..PEER_COUNT)
            .find(|n| {
                self.tree
                    .at(*n)
                    .is_some_and(|p| p.identity.is_some_and(|id| id.pid == e.parent))
            })
            .ok_or(-9)?;
        let mut reply = hash_frames::receipt(b"AEZFR001", p.sequence, e.identity.pid as i64)?;
        self.io(parent, &mut reply, true)?;
        self.tree.ready(e.identity)
    }
    fn refuse_exec(
        &mut self,
        i: usize,
        sequence: u64,
        freeze: u64,
        before: Status,
        code: i64,
    ) -> Result<(), i64> {
        // The validation error is being returned to the application. Any
        // supervisor failure during refusal must carry its own observation.
        #[cfg(native_package_import)]
        { self.failed_io = None; }
        if !(-4095..=-1).contains(&code) {
            return Err(-5);
        }
        let id = self.id(i)?;
        if self.receipt(id.handle)? != before {
            return Err(-5);
        }
        let b = self.file_binding(i)?;
        if cfg!(any(not(native_rescue_tools), native_rescue_storage)) {
            self.files(|f| f.exec_refused(b))?;
        }
        zero(self.ctl(0x23005, id.handle, freeze)?.0)?;
        self.tree.exec_refused(id, code)?;
        let mut reply = hash_frames::receipt(b"AEZER001", sequence, code)?;
        self.io(i, &mut reply, true)
    }
    #[cfg(native_package_import)]
    #[inline(never)]
    fn validate_import_exec(
        &mut self,
        binding: FileBinding,
        path: &[u8],
        arguments: &[u8; owner_control::FILE_ARGUMENT_BYTES],
        #[cfg(native_development)] stdin: Binding,
    ) -> Result<filesystem_readonly::Exec, i64> {
        #[cfg(native_rescue_storage)]
        {
            let file = development::stdin_file(stdin);
            if binding.slot != 2 || (file.is_none() && (stdin.kind != 4 || stdin.selector != 0 || stdin.cloexec != 0)) {
                return Err(-13);
            }
            return self.files(|f| f.validate_rescue_exec(binding, path, arguments, file));
        }
        #[cfg(all(native_rescue_tools, not(native_rescue_storage)))]
        {
            if binding.slot != 2 || stdin.kind != 4 || stdin.selector != 0 {
                return Err(-13);
            }
            return filesystem_readonly::rescue_exec(path, arguments, self.payload.tools_image.len())
                .map_err(fs);
        }
        #[cfg(not(native_rescue_tools))]
        self.files(|f| {
            f.validate_exec(
                binding,
                path,
                arguments,
                #[cfg(native_development)]
                development::stdin_file(stdin),
                #[cfg(native_development_terminal)]
                development_terminal::terminal_stdin(stdin),
                #[cfg(native_development_terminal)]
                development_terminal::pipe_stdin(stdin),
            )
        })
    }

    #[cfg(native_package_query)]
    #[cfg_attr(native_development_desktop, inline(never))]
    fn exec(&mut self, i: usize, work: &mut [u8; 4096], _: &mut [u8; SNAPSHOT]) -> Result<(), i64> {
        self.saved.copy_from_slice(&work[..hash_frames::EXEC]);
        self.arguments
            .copy_from_slice(&self.saved[hash_frames::ARGUMENT_OFFSET..]);
        let e = self.expected(i)?;
        let (mut plan, sequence) = hash_frames::request(&self.saved, hash_frames::EXEC_MAGIC, e)?;
        self.streams
            .validate_context(caller(e.identity), &plan)
            .map_err(i64::from)?;
        self.validate_files(i, &plan)?;
        let path: [u8; hash_frames::PATH_BYTES] = self.saved
            [hash_frames::PATH_OFFSET..hash_frames::ARGUMENT_OFFSET]
            .try_into()
            .unwrap();
        let n = path.iter().position(|b| *b == 0).ok_or(-22)?;
        if n == 0 || path[n..].iter().any(|b| *b != 0) {
            return Err(-22);
        }
        let b = binding(e.identity, e.generation);
        #[cfg(native_package_import)]
        let arguments: &[u8; owner_control::FILE_ARGUMENT_BYTES] =
            (&work[hash_frames::ARGUMENT_OFFSET..hash_frames::EXEC])
                .try_into()
                .unwrap();
        #[cfg(not(native_package_import))]
        let arguments = self.arguments;
        self.trace_room()?;
        // Validation owns argument views and path scratch only until it returns.
        // Its frame must not overlap the later irreversible commit/close path.
        #[cfg(native_package_import)]
        let checked = self.validate_import_exec(
            b,
            &path[..n],
            arguments,
            #[cfg(native_development)]
            plan.bindings[0],
        );
        #[cfg(not(native_package_import))]
        let checked = self.files(|f| f.validate_exec(b, &path[..n], &arguments));
        let freeze = self.frozen(e.identity)?;
        self.tree.exec_begin(e.identity, sequence)?;
        let before = self.receipt(e.identity.handle)?;
        if before.0 < 0 || before.2 != 0 {
            return Err(-5);
        }
        let exec = match checked {
            Ok(exec) => exec,
            Err(code) => return self.refuse_exec(i, sequence, freeze, before, code),
        };
        #[cfg(native_development_terminal)]
        let member = development_terminal::Member::from_plan(e.identity, &plan);
        #[cfg(native_development_terminal)]
        let foreground = !cfg!(fs_development_cc)
            || e.parent == self.id(0)?.pid && development_terminal::command(&path[..n]);
        #[cfg(all(native_development_desktop, fs_development_cc))]
        let graphical = matches!(exec, filesystem_readonly::Exec::Tool { .. })
            && self.graphical_command(i, &path[..n], &plan);
        #[cfg(all(native_development_terminal, not(all(native_development_desktop, fs_development_cc))))]
        let graphical = false;
        #[cfg(native_development_terminal)]
        let foreground = foreground || graphical;
        #[cfg(native_development_terminal)]
        {
            let allowed = if graphical {
                self.console.can_join(member)
            } else if foreground {
                self.console.can_join(member)
                    && self.foreground_parent(i, e.parent)?
                    && matches!(exec, filesystem_readonly::Exec::Tool { .. })
                    && (!cfg!(fs_development_cc)
                        || (1..PEER_COUNT).all(|index| {
                            self.tree.at(index).is_none_or(|p| {
                                p.identity == Some(e.identity)
                                    || p.parent == e.parent
                                        && (p.role == Role::Shell || p.foreground)
                            })
                        }))
            } else {
                !self.console.active()
                    && development_terminal::ordinary_streams(&plan)
                    && (1..PEER_COUNT).all(|index| {
                        self.tree.at(index).is_none_or(|p| {
                            p.identity == Some(e.identity)
                                || p.identity.is_some_and(|id| id.pid == e.parent)
                        })
                    })
            };
            if !allowed {
                return self.refuse_exec(i, sequence, freeze, before, -13);
            }
        }
        #[cfg(native_package_import)]
        if e.role == Role::Find
            && !if cfg!(all(fs_development_make, not(fs_development_disk))) {
                matches!(exec, filesystem_readonly::Exec::Tool { .. })
            } else {
                matches!(exec, filesystem_readonly::Exec::Shell)
            }
        {
            return self.refuse_exec(i, sequence, freeze, before, -13);
        }
        self.budget.before(&mut self.kernel)?;
        let (actual, role, tool_id) = match exec {
            filesystem_readonly::Exec::Shell => (
                self.kernel
                    .exec_shell(e.identity.handle, freeze, &arguments),
                Role::Shell,
                6,
            ),
            #[cfg(native_package_import)]
            filesystem_readonly::Exec::Find { address, length } => {
                // Only the trusted validator selects this scoped process image.
                // The workspace view and saved request remain canonical. Mark
                // only the existing private copy for this synchronous call.
                self.arguments[8..10].copy_from_slice(&3u16.to_le_bytes());
                let actual = self.kernel.exec_cached(
                    e.identity.handle,
                    freeze,
                    &self.arguments,
                    address,
                    length,
                );
                self.arguments[8..10].fill(0);
                (actual, Role::Find, 9)
            }
            filesystem_readonly::Exec::Tool { address, length } => (
                self.kernel
                    .exec_cached(e.identity.handle, freeze, &arguments, address, length),
                Role::Tool,
                if address == 0x910000 {
                    7
                } else if cfg!(native_package_import)
                    && address == if cfg!(fs_development_make) { 0xb00000 } else { 0x9c0000 } {
                    10
                } else {
                    8
                },
            ),
        };
        if actual != 0 {
            return self.refuse_exec(i, sequence, freeze, before, actual);
        }
        if self.receipt(e.identity.handle)?
            != (
                freeze as i64,
                if role == Role::Shell {
                    0xc001
                } else if cfg!(native_package_import) && role.may_request() {
                    0xc005
                } else {
                    0xc004
                },
                1,
            )
        {
            self.tree.poison();
            return Err(-5);
        }
        self.trace_event(2, e.identity.pid, tool_id)?;
        self.streams
            .commit_exec(caller(e.identity), &mut plan)
            .map_err(i64::from)?;
        let retire_factory = role != Role::Shell;
        #[cfg(native_package_import)]
        // Make's copied recipe has inherited an already retired factory.
        let retire_factory = retire_factory
            && !(cfg!(all(fs_development_make, not(fs_development_disk)))
                && e.role == Role::Find
                && role == Role::Tool);
        if retire_factory {
            self.streams
                .retire_factory(caller(e.identity))
                .map_err(i64::from)?;
        }
        let next = self.exec_map(e.generation)?;
        #[cfg(any(not(native_rescue_tools), native_rescue_storage))]
        let next_binding = self.files(|f| f.exec_committed(b, next, exec))?;
        if role == Role::Shell {
            self.tree.shell_committed(e.identity, next)?;
            #[cfg(native_package_import)]
            if e.role == Role::Find {
                self.streams
                    .restore_factory(caller(e.identity))
                    .map_err(i64::from)?;
            }
        } else if cfg!(native_package_import) && role.may_request() {
            #[cfg(native_package_import)]
            self.tree.find_committed(e.identity, next)?;
        } else {
            self.tree.exec_committed(e.identity, next)?;
        }
        #[cfg(any(not(native_rescue_tools), native_rescue_storage))]
        let (present, _) = self.files(|f| f.file_view(next_binding))?;
        #[cfg(all(native_rescue_tools, not(native_rescue_storage)))]
        let present = 0u32;
        for v in &mut plan.bindings {
            if v.kind == 3 && present & (1 << v.selector) == 0 {
                *v = Binding::default();
            }
        }
        plan.generation = next;
        let raw: &mut [u8; hash_frames::STARTUP] =
            (&mut work[..hash_frames::STARTUP]).try_into().unwrap();
        hash_frames::encode(&plan, role, raw)?;
        #[cfg(native_development_terminal)]
        if foreground {
            self.tree.foreground_committed(e.identity)?;
            self.console.joined(member);
        }
        self.budget.before(&mut self.kernel)?;
        #[cfg(native_rescue_tools)]
        {
            #[cfg(native_rescue_diskless)]
            { self.peers[i].file_sequence = 1; }
            self.emit(&mut { *core::hint::black_box(b"AETHER RESCUE EXEC v=1\n") })?;
        }
        zero(self.kernel.publish(e.identity.handle, freeze))?;
        self.io(i, raw, true)?;
        #[cfg(native_development_terminal)]
        {
            if self.console.reader(e.identity) {
                self.emit(&mut { *b"AETHER TTY FOREGROUND v=1\n" })?;
            }
        }
        self.saved.fill(0);
        self.arguments.fill(0);
        Ok(())
    }
    #[cfg(not(native_package_query))]
    fn exec(
        &mut self,
        i: usize,
        work: &mut [u8; 4096],
        image: &mut [u8; SNAPSHOT],
    ) -> Result<(), i64> {
        self.saved.copy_from_slice(&work[..hash_frames::EXEC]);
        self.arguments.copy_from_slice(&self.saved[400..]);
        let e = self.expected(i)?;
        let (mut plan, sequence) = hash_frames::request(&self.saved, hash_frames::EXEC_MAGIC, e)?;
        self.streams
            .validate_context(caller(e.identity), &plan)
            .map_err(i64::from)?;
        self.validate_files(i, &plan)?;
        let path: [u8; 32] = self.saved[368..400].try_into().unwrap();
        let n = path.iter().position(|b| *b == 0).ok_or(-22)?;
        if path[n..].iter().any(|b| *b != 0) {
            return Err(-22);
        }
        let b = binding(e.identity, e.generation);
        let arguments = self.arguments;
        self.trace_room()?;
        // Validation is pure and precedes tree, snapshot and native image effects.
        let checked = self.files(|f| f.validate_exec(b, &path[..n], &arguments));
        let freeze = self.frozen(e.identity)?;
        self.tree.exec_begin(e.identity, sequence)?;
        let before = self.receipt(e.identity.handle)?;
        if before.0 < 0 || before.2 != 0 {
            return Err(-5);
        }
        if let Err(code) = checked {
            return self.refuse_exec(i, sequence, freeze, before, code);
        }
        #[cfg(native_package_mawk)]
        let command = {
            let index = filesystem_readonly::mawk_command(&arguments).ok_or(-22)?;
            if index > 1
                || self.command_pids[index] != 0
                || (index == 1
                    && (self.command_pids[0] == 0
                        || (1..4).filter_map(|peer| self.tree.at(peer)).any(|peer| {
                            peer.identity
                                .is_some_and(|id| id.pid == self.command_pids[0])
                        })))
            {
                return self.refuse_exec(i, sequence, freeze, before, -13);
            }
            index
        };
        let clear = ClearSnapshot(image);
        let remaining = self.request_limit().checked_sub(self.requests).ok_or(-28)?;
        let size = match self.files(|f| f.snapshot_tool(b, &path[..n], clear.0, work, remaining)) {
            Ok(n) => n,
            Err(code) => return self.refuse_exec(i, sequence, freeze, before, code),
        };
        self.budget.before(&mut self.kernel)?;
        let actual =
            self.kernel
                .exec_file(e.identity.handle, freeze, &self.arguments, &clear.0[..size]);
        drop(clear); // Clear the complete96KiB on success, refusal and every error.
        if actual != 0 {
            return self.refuse_exec(i, sequence, freeze, before, actual);
        }
        if self.receipt(e.identity.handle)? != (freeze as i64, 0xc004, 1) {
            self.tree.poison();
            return Err(-5);
        }
        #[cfg(native_package_mawk)]
        let tool_id = {
            self.command_pids[command] = e.identity.pid;
            4 + command as u32
        };
        #[cfg(not(native_package_mawk))]
        let tool_id = if &path[..n] == b"/pkg/bin/dirname" {
            2
        } else {
            3
        };
        self.trace_event(2, e.identity.pid, tool_id)?;
        // Actual commit irreversibly retires all Shell authority before any
        // subsequent publication or transport can fail. No committed replay.
        self.streams
            .commit_exec(caller(e.identity), &mut plan)
            .map_err(i64::from)?;
        self.streams
            .retire_factory(caller(e.identity))
            .map_err(i64::from)?;
        let next = e
            .generation
            .checked_add(1)
            .filter(|v| *v != u64::MAX)
            .ok_or(-28)?;
        #[cfg(not(native_package_mawk))]
        let next_binding = self.files(|f| f.exec_committed(b, next))?;
        #[cfg(native_package_mawk)]
        let next_binding = self.files(|f| f.exec_committed(b, next, &arguments))?;
        self.tree.exec_committed(e.identity, next)?;
        let (present, _) = self.files(|f| f.file_view(next_binding))?;
        for v in &mut plan.bindings {
            if v.kind == 3 && present & (1 << v.selector) == 0 {
                *v = Binding::default();
            }
        }
        plan.generation = next;
        let raw: &mut [u8; hash_frames::STARTUP] =
            (&mut work[..hash_frames::STARTUP]).try_into().unwrap();
        hash_frames::encode(&plan, Role::Tool, raw)?;
        self.budget.before(&mut self.kernel)?;
        zero(self.kernel.publish(e.identity.handle, freeze))?;
        self.io(i, raw, true)?;
        self.saved.fill(0);
        self.arguments.fill(0);
        Ok(())
    }
    fn terminal(&mut self, i: usize) -> Result<bool, i64> {
        let Some(p) = self.tree.at(i) else {
            return Ok(false);
        };
        let id = p.identity.ok_or(-9)?;
        if matches!(p.phase, Phase::Terminal | Phase::Settled) {
            return Ok(false);
        }
        let actual = self.ctl(0x20001, id.handle, 0)?;
        if actual.0 < 0 {
            return Err(actual.0);
        }
        if actual.0 == 0 {
            if actual.1 > 1 || actual.2 != 0 {
                return Err(-5);
            }
            #[cfg(native_development_terminal)]
            if actual.1 == 1 && self.console.ready(id) {
                self.emit(&mut { *b"AETHER TTY PIPELINE v=1\n" })?;
            }
            return Ok(false);
        }
        #[cfg(native_development_terminal)]
        let forced = self.console.closed && actual.2 == 3 && actual.0 == 144
            || self.console.contains(id) && self.console.interrupted && actual.2 == 4 && actual.0 == 3;
        #[cfg(not(native_development_terminal))]
        let forced = false;
        if !forced && (actual.2 != 1 || self.peers[i].at != 0 && !self.peers[i].pending) {
            return Err(-5);
        }
        self.tree.terminal(id, actual)?;
        self.peers[i].at = 0;
        self.peers[i].pending = false;
        self.streams
            .confirmed_terminal(caller(id))
            .map_err(i64::from)?;
        self.tree.settled(id, Settlement::Streams, 0)?;
        let b = binding(id, p.generation);
        if !cfg!(native_rescue_diskless) {
            self.files(|f| f.settle(b))?;
        }
        self.tree.settled(id, Settlement::Files, 0)?;
        self.close_peer(i)?;
        self.tree.settled(id, Settlement::Endpoints, 0)?;
        self.peer_leaf(i, 0x20002, id.handle)?;
        if self.peer_leaf(i, 0x20001, id.handle)?.0 != -9 {
            return Err(-5);
        }
        self.tree.settled(id, Settlement::NativeReclaim, 0)?;
        #[cfg(native_development_terminal)]
        {
            if i != 0 {
                self.budget.before(&mut self.kernel)?;
                if self.kernel.terminal_sigint(id.handle, false) != -3 {
                    return Err(-5);
                }
            }
            self.console.detached(id);
            if actual.2 == 4 {
                self.emit(&mut { *b"AETHER TTY SIGINT v=1\n" })?;
            }
        }
        if i == 0 {
            self.root_status = Some(self.tree.peer(id)?.status);
        } else {
            self.streams.release_reclaimed(id.pid).map_err(i64::from)?;
        }
        Ok(true)
    }
    fn peer_leaf(&mut self, i: usize, op: u64, handle: u64) -> Result<Status, i64> {
        if self.peers[i].credits == 0 {
            return Err(-5);
        }
        self.peers[i].credits -= 1;
        let raw = self.kernel.ctl(op, handle, 0);
        if op == 0x20002 {
            zero(raw.0)?;
        }
        Ok(raw)
    }
    #[cfg(native_package_query)]
    fn retire_query_pipes(&mut self) {
        let mut debt = [[false; PEER_COUNT]; PIPE_COUNT];
        for (who, peer) in self.peers.iter().enumerate() {
            if peer.at == 0 && !peer.pending {
                continue;
            }
            // Channel slots authenticate callers. Partial or unknown frames
            // may still refer to any object, so retain every object for them.
            let mut objects = [true; PIPE_COUNT];
            if peer.at == 32 {
                let raw = &peer.frame;
                let op = word(raw, 0);
                if (op == 68 && word(raw, 8) & !11 == 0 && raw[12..].iter().all(|b| *b == 0))
                    || (op == 82
                        && word(raw, 4) == 0x76050001
                        && word(raw, 8) == 1
                        && raw[12..].iter().all(|b| *b == 0))
                {
                    // Wait and factory requests contain no old pipe reference,
                    // including the current same-scan factory request.
                    objects.fill(false);
                } else if matches!(op, 1..=3) {
                    let selector = word(raw, 8) as usize;
                    let n = word(raw, 12) as usize;
                    if (3..SOURCE_COUNT).contains(&selector)
                        && n <= 16
                        && (op != 3 || n == 0)
                        && raw[16 + if op == 2 { n } else { 0 }..]
                            .iter()
                            .all(|b| *b == 0)
                    {
                        let object = (selector - 3) / 2;
                        let end = (selector - 3) % 2;
                        let reference = word(raw, 4);
                        let generation = (reference >> 8) & 255;
                        if (1..=fd_startup::PIPE_GENERATIONS).contains(&generation)
                            && reference
                                == (0x79000000
                                    | (object as u32) << 16
                                    | generation << 8
                                    | (end as u32 + 1))
                            && (op != 1 || end == 0)
                            && (op != 2 || end == 1)
                        {
                            objects.fill(false);
                            objects[object] = true;
                        }
                    }
                }
            }
            for (object, pending) in debt.iter_mut().enumerate() {
                pending[who] = objects[object];
            }
        }
        for (object, pending) in debt.into_iter().enumerate() {
            // Existing holder, buffer and generation checks stay authoritative.
            let pipe = self.streams.pipe_mut(object).unwrap();
            #[cfg(native_package_import)]
            retire_import_pipe(pipe, pending);
            #[cfg(not(native_package_import))]
            pipe.retire_if_idle(pending);
        }
    }
    #[cfg(test)]
    #[allow(dead_code)]
    fn stream(&mut self, i: usize, frame: &[u8; 32]) -> Result<bool, i64> {
        self.stream_request(i, frame, #[cfg(fs_visible_roles)] &mut [0; 4096])
    }
    #[cfg_attr(native_package_import, inline(never))]
    fn stream_request(&mut self, i: usize, frame: &[u8; 32],
                      #[cfg(fs_visible_roles)] work: &mut [u8; 4096]) -> Result<bool, i64> {
        let e = self.expected(i)?;
        let op = word(frame, 0);
        if op == 68 {
            let flags = word(frame, 8);
            // Match the existing child-wait contract. Only terminal status is
            // available; stop/continue flags do not create such events.
            if frame[12..].iter().any(|b| *b != 0) || flags & !11 != 0 {
                return Err(-22);
            }
            let pid = word(frame, 4) as i32;
            let mut settling = false;
            // SIGCHLD can arrive after the dispatch scan. Refresh only this
            // caller's matching direct children before a WNOHANG zero reply.
            for at in 1..PEER_COUNT {
                let Some(peer) = self.tree.at(at) else {
                    continue;
                };
                let child = peer.identity.ok_or(-9)?;
                if peer.parent != e.identity.pid || pid != -1 && child.pid as i32 != pid {
                    continue;
                }
                match peer.phase {
                    Phase::Settled => {}
                    Phase::Terminal => settling = true,
                    _ => {
                        let actual = self.ctl(0x20001, child.handle, 0)?;
                        if actual.0 < 0 {
                            return Err(actual.0);
                        }
                        if actual.0 == 0 {
                            if actual.1 > 1 || actual.2 != 0 {
                                return Err(-5);
                            }
                        } else if (1..=256).contains(&actual.0) && (actual.2 == 1
                            || cfg!(native_development_terminal) && actual.0 == 3 && actual.2 == 4) {
                            settling = true;
                        } else {
                            return Err(-5);
                        }
                    }
                }
            }
            let mut reply = [0; 32];
            let mut reaped = None;
            match self.tree.child(e.identity, pid) {
                Err(code) => reply[..4].copy_from_slice(&(code as i32).to_le_bytes()),
                Ok(child) => match self.tree.status(e.identity, child)? {
                    // Keep the frame cached until the next dispatch scan
                    // completes the existing settlement path. No WNOHANG zero
                    // can consume the sole notification for a known exit.
                    None if settling || flags & 1 == 0 => return Ok(false),
                    None => {}
                    Some(status) => {
                        reply[..4].copy_from_slice(&child.pid.to_le_bytes());
                        reply[4..8].copy_from_slice(&status.to_le_bytes());
                        reaped = Some(child);
                    }
                },
            }
            if reaped.is_some() {
                self.trace_room()?;
            }
            self.io(i, &mut reply, true)?;
            if let Some(child) = reaped {
                self.tree.reaped(e.identity, child)?;
                self.trace_event(4, e.identity.pid, child.pid)?;
                self.peers[child.slot as usize - 1] = Peer::EMPTY;
            }
            return Ok(true);
        }
        #[cfg(native_development)]
        { return self.development_stream(i, frame, #[cfg(fs_visible_roles)] work); }
        #[cfg(not(native_development))]
        {
        if matches!(op, 0x10..=0x1f) || word(frame, 4) == 0x7d000001 {
            let mut reply = [0; 32];
            reply[..4].copy_from_slice(&(-95i32).to_le_bytes());
            self.io(i, &mut reply, true)?;
            return Ok(true);
        }
        if op == 82 {
            self.tree.shell(e.identity)?;
            self.trace_room()?;
            #[cfg(native_package_query)]
            self.retire_query_pipes();
        }
        if !matches!(op, 1..=3 | 82) {
            return Err(-22);
        }
        let selector = word(frame, 8);
        #[cfg(native_package_mawk)]
        let output_holder = e.role == Role::Tool && self.command_pids[1] == e.identity.pid;
        #[cfg(not(native_package_mawk))]
        let output_holder = cfg!(native_package_query) || i == 0;
        #[cfg(native_package_import)]
        let expected = self.expected_output;
        #[cfg(native_package_import)]
        let output = &expected[..self.expected_output_len];
        #[cfg(not(native_package_import))]
        let output = self.output();
        let (kernel, budget, stdout, stderr) = (
            &mut self.kernel,
            &mut self.budget,
            &mut self.stdout,
            &mut self.stderr,
        );
        let mut unknown = false;
        let outcome = self
            .streams
            .request(caller(e.identity), frame, |writing, bytes| {
                if let Err(code) = budget.before(kernel) {
                    return code;
                }
                if !writing {
                    return -13;
                }
                if selector == 2 {
                    #[cfg(not(any(native_package_mawk, native_package_query)))]
                    {
                        *stderr = stderr.saturating_add(bytes.len());
                        return -5;
                    }
                    #[cfg(any(native_package_mawk, native_package_query))]
                    {
                        let raw = kernel.serial(true, bytes);
                        if raw < -4095 || raw > bytes.len() as i64 {
                            unknown = true;
                        } else if raw > 0 {
                            *stderr = stderr.saturating_add(raw as usize);
                        }
                        return raw;
                    }
                }
                if !output_holder
                    || selector != 1
                    || stdout
                        .checked_add(bytes.len())
                        .is_none_or(|n| n > output.len())
                    || bytes != &output[*stdout..*stdout + bytes.len()]
                {
                    if cfg!(any(native_package_mawk, native_package_query)) {
                        unknown = true;
                    }
                    return -5;
                }
                let raw = kernel.serial(true, bytes);
                if raw < -4095 || raw > bytes.len() as i64 {
                    unknown = true;
                }
                if raw > 0 && raw as usize <= bytes.len() {
                    *stdout += raw as usize;
                }
                raw
            });
        if unknown {
            return Err(-5);
        }
        match outcome {
            Outcome::Pending => Ok(false),
            Outcome::Reply(mut reply) => {
                if op == 82 && word(&reply, 0) == 0 {
                    let selector = word(&reply, 16);
                    let generation = word(&reply, 4);
                    if !(3..SOURCE_COUNT as u32).contains(&selector)
                        || selector % 2 != 1
                        || !(1..=fd_startup::PIPE_GENERATIONS).contains(&generation)
                    {
                        return Err(-5);
                    }
                    self.trace_event(
                        3,
                        e.identity.pid,
                        ((selector - 3) / 2) * if cfg!(native_package_import) { 256 } else { 16 }
                            + generation,
                    )?;
                }
                self.io(i, &mut reply, true)?;
                Ok(true)
            }
        }
        }
    }
    fn poll(
        &mut self,
        i: usize,
        work: &mut [u8; 4096],
        image: &mut [u8; SNAPSHOT],
    ) -> Result<bool, i64> {
        let Some(p) = self.tree.at(i) else {
            return Ok(false);
        };
        if matches!(
            p.phase,
            Phase::Terminal | Phase::Settled | Phase::Staged | Phase::Frozen
        ) {
            return Ok(false);
        }
        let at = self.peers[i].at;
        #[cfg(native_interactive)]
        self.budget.lifetime.constrain(self.peers[i].frame_deadline);
        #[cfg(native_development)]
        if self.peers[i].frame_deadline != 0 && self.budget_time() >= self.peers[i].frame_deadline {
            return Err(-110);
        }
        if at < 16 {
            let raw = self.budget.transfer(
                &mut self.kernel,
                self.peers[i].ends[0].cap,
                &mut self.peers[i].frame[at..16],
                false,
                false,
            )?;
            if raw == -11 {
                return Ok(false);
            }
            if raw == 0 && at == 0 {
                return Ok(false);
            } // Terminal is rechecked before any park.
            if raw <= 0 || raw as usize > 16 - at {
                #[cfg(native_package_import)]
                if raw == -32 {
                    self.failed_io = Some(ImportFailureSource::peer(i + 1, false, &self.peers[i]));
                }
                return Err(if raw < 0 { raw } else { -5 });
            }
            #[cfg(native_development)]
            if self.peers[i].frame_deadline == 0 {
                self.peers[i].frame_deadline = if cfg!(native_interactive) {
                    self.budget_time().checked_add(60_000_000_000).ok_or(-28)?
                } else {
                    self.budget.tick.checked_add(6000).ok_or(-28)?.min(self.budget.deadline.get())
                };
            }
            #[cfg(native_interactive)]
            self.budget.lifetime.constrain(self.peers[i].frame_deadline);
            self.peers[i].at += raw as usize;
            if self.peers[i].at < 16 {
                return Ok(true);
            }
        }
        let frame = self.peers[i].frame;
        if self.peers[i].at == 16 {
            let large = if &frame[..8] == hash_frames::FORK_MAGIC {
                hash_frames::FORK
            } else if &frame[..8] == hash_frames::EXEC_MAGIC {
                hash_frames::EXEC
            } else {
                0
            };
            if large != 0 {
                if cfg!(all(native_rescue_diskless, not(native_rescue_tools))) {
                    return Err(-13);
                }
                if !p.role.may_request() || p.phase != Phase::Ready {
                    return Err(-13);
                }
                work.fill(0);
                work[..16].copy_from_slice(&frame[..16]);
                self.io(i, &mut work[16..large], false)?;
                let result = if large == hash_frames::FORK {
                    self.fork(i, work)
                } else {
                    self.exec(i, work, image)
                };
                work.fill(0);
                self.peers[i].at = 0;
                #[cfg(native_development)]
                { self.peers[i].frame_deadline = 0; }
                result?;
                return Ok(true);
            }
            if &frame[..8] == filesystem_readonly::MAGIC {
                if p.phase != Phase::Ready {
                    return Err(-13);
                }
                let mut raw = [0; 64];
                raw[..16].copy_from_slice(&frame[..16]);
                self.io(i, &mut raw[16..], false)?;
                let b = self.file_binding(i)?;
                #[cfg(not(native_rescue_diskless))]
                let n = self.files(|f| f.body_length(b, &raw))?;
                #[cfg(native_rescue_diskless)]
                let n = {
                    if (i == 0 && (b.handle != 0xb0000102 || b.map_generation != 1))
                        || (i != 0 && !(cfg!(native_rescue_tools) && i == 1))
                        || self.requests >= self.request_limit()
                    {
                        return Err(-13);
                    }
                    filesystem_readonly::rescue_request(&raw, b.map_generation, self.peers[i].file_sequence)
                        .map_err(fs)?
                };
                work.fill(0);
                self.io(i, &mut work[..n], false)?;
                if n != 0 {
                    let length = u64::from_le_bytes(raw[40..48].try_into().unwrap()) as usize;
                    if length > n || work[length..n].iter().any(|v| *v != 0) {
                        return Err(-22);
                    }
                }
                #[cfg(not(native_rescue_diskless))]
                let (mut reply, n) = self.files(|f| f.prepare(b, &raw, work))?;
                #[cfg(native_rescue_diskless)]
                let (mut reply, n) = filesystem_readonly::rescue_reply(&raw, work);
                #[cfg(native_development)]
                self.note_request(0x80 | raw[8], word(&reply, 8));
                let padded = n.div_ceil(64) * 64;
                work[n..padded].fill(0);
                self.io(i, &mut reply, true)?;
                self.io(i, &mut work[..padded], true)?;
                if cfg!(native_rescue_diskless) {
                    self.requests += 1;
                    #[cfg(native_rescue_diskless)]
                    { self.peers[i].file_sequence += 1; }
                } else {
                    self.files(|f| f.delivered(b))?;
                }
                work.fill(0);
                self.peers[i].at = 0;
                #[cfg(native_development)]
                { self.peers[i].frame_deadline = 0; }
                return Ok(true);
            }
            let mut tail = [0; 16];
            self.io(i, &mut tail, false)?;
            self.peers[i].frame[16..].copy_from_slice(&tail);
            self.peers[i].at = 32;
        }
        #[cfg(native_development)]
        { self.peers[i].frame_deadline = 0; }
        let frame = self.peers[i].frame;
        if &frame[..8] == b"AEZFC001" {
            self.child_ready(i, &frame)?;
            self.peers[i].at = 0;
            return Ok(true);
        }
        if p.phase != Phase::Ready {
            return Err(-13);
        }
        #[cfg(native_development)]
        if !self.peers[i].pending {
            self.note_request(frame[0], 0);
        }
        if self.stream_request(i, &frame, #[cfg(fs_visible_roles)] work)? {
            self.peers[i].at = 0;
            self.peers[i].pending = false;
            Ok(true)
        } else {
            self.peers[i].pending = true;
            Ok(false)
        }
    }
    #[cfg(native_development_desktop)]
    #[inline(never)]
    fn start_graphical_shells(&mut self, work: &mut [u8; 4096]) -> Result<(), i64> {
        if self.dual.started || !self.dual.active || self.budget.left < 80 { return Err(-28); }
        self.tree.graphical = true;
        for i in 1..=2 {
            let generation = self.allocate_map()?;
            self.budget.spend(6)?;
            self.peers[i] = Peer::EMPTY;
            self.peers[i].credits = 6;
            let caps = match self.pair(0xd001, Some(i)) {
                Ok(caps) => caps,
                Err(code) => { self.close_peer(i)?; return Err(code); }
            };
            let record: &mut [u8; 1200] = (&mut work[..1200]).try_into().unwrap();
            record.fill(0);
            record[..8].copy_from_slice(b"AENAP004");
            record[8..16].copy_from_slice(&1200u64.to_le_bytes());
            const END: usize = 16 + owner_control::FILE_ARGUMENT_BYTES;
            development::shell_arguments((&mut record[16..END]).try_into().unwrap(), b"TERM=dumb")?;
            for (at, cap) in [(END, self.engine), (END+8, self.engine_ends[2].cap), (END+16, self.engine_ends[1].cap)] {
                record[at..at+8].copy_from_slice(&cap.to_le_bytes());
            }
            self.budget.before(&mut self.kernel)?;
            let got = self.kernel.launch_graphical((i+1) as u64, record, caps[2], caps[1]);
            if got < 0 { self.close_peer(i)?; return Err(got); }
            self.peers[i].ends[2].owned = false;
            self.peers[i].ends[1].owned = false;
            let id = self.tree.graphical_root(i, generation)?;
            if got != id.handle as i64 { return Err(-5); }
            self.files(|f| f.admit_graphical_shell(binding(id, generation)))?;
            self.streams.graphical(id.pid).map_err(i64::from)?;
            self.open_graphical_tty(i-1, id)?;
            let mut plan = Plan {
                identity: id, shell: 1, parent: fd_startup::ROOT_PID, generation,
                bindings: [Binding::default(); 16], sources: [Source::default(); SOURCE_COUNT],
                history: [0; PIPE_COUNT],
            };
            for n in 0..3 {
                plan.bindings[n] = Binding { kind: 4, selector: n as u8, cloexec: 0 };
                plan.sources[n] = source(n as u32);
            }
            let raw: &mut [u8; hash_frames::STARTUP] = (&mut work[..hash_frames::STARTUP]).try_into().unwrap();
            hash_frames::encode(&plan, Role::Shell, raw)?;
            hash_frames::graphical_mode(raw, true);
            self.io(i, raw, true)?;
            work.fill(0);
        }
        self.dual.started = true;
        Ok(())
    }
    #[cfg(native_development_desktop)]
    fn graphical_shell(&self, i: usize) -> bool {
        self.dual.active && (1..=2).contains(&i)
    }
    #[cfg(native_development_desktop)]
    fn graphical_index(&self, i: usize) -> Option<usize> {
        let peer = self.tree.at(i)?;
        if self.graphical_shell(i) { return Some(i-1); }
        (1..=2).find(|&slot| self.tree.at(slot).and_then(|p| p.identity).is_some_and(|id| id.pid == peer.parent)).map(|slot| slot-1)
    }
    #[cfg(all(native_development_desktop, fs_development_cc))]
    fn graphical_command(&self, i: usize, path: &[u8], plan: &Plan) -> bool {
        // The two original shells stay live. Serialize tools across both PTYs.
        self.dual.active && (3..5).contains(&i)
            && self.graphical_index(i).is_some()
            && self.tree.at(i).is_some_and(|p| p.parent == plan.parent)
            && (development_terminal::command(path)
                || matches!(path, b"/bin/cc" | b"/bin/run")
                    && development_terminal::ordinary_streams(plan)
                    && development::stdin_file(plan.bindings[0]).is_some())
            && (3..PEER_COUNT).all(|slot| slot == i || self.tree.at(slot).is_none())
    }
    #[cfg(native_development_terminal)]
    fn foreground_parent(&self, _i: usize, parent: u32) -> Result<bool, i64> {
        #[cfg(native_development_desktop)]
        if self.dual.active {
            return Ok(_i >= 3 && self.graphical_index(_i).is_some());
        }
        Ok(parent == self.id(0)?.pid)
    }
    #[cfg(native_development_desktop)]
    #[inline(never)]
    fn stop_graphical_shell(&mut self, index: usize) -> Result<(), i64> {
        if index >= 2 || !self.dual.active || self.dual.swapped { return Err(-13); }
        if self.dual.exited & (1 << index) != 0 { return Ok(()); }
        self.swap_graphical(index);
        let stopped = (|| {
            self.console.closed = true;
            for i in (1..5).rev() {
                if self.graphical_index(i) != Some(index) { continue; }
                let id = self.id(i)?;
                if self.tree.peer(id)?.phase != Phase::Settled {
                    if self.ctl(0x20001, id.handle, 0)?.0 == 0 {
                        zero(self.ctl(0x20007, id.handle, 0)?.0)?;
                    }
                    if !self.terminal(i)? { return Err(-5); }
                }
                let parent = if i < 3 { self.id(0)? } else { self.id(index+1)? };
                self.tree.reaped(parent, id)?;
                self.peers[i] = Peer::EMPTY;
            }
            self.dual.exited |= 1 << index;
            Ok(())
        })();
        self.swap_graphical(index);
        stopped
    }
    fn scan(&mut self, i: usize, io: Option<(&mut [u8; 4096], &mut [u8; SNAPSHOT])>) -> Result<bool, i64> {
        #[cfg(native_development_desktop)]
        let index = if self.dual.active {
            if !self.dual.started || i == 0 || self.tree.at(i).is_none() { return Ok(false); }
            let index = self.graphical_index(i).ok_or(-13)?;
            self.swap_graphical(index);
            Some(index)
        } else { None };
        #[cfg(native_interactive)]
        let elapsed_deadline = self.budget.lifetime.deadline();
        let progress = match io {
            Some((work, image)) => self.poll(i, work, image),
            None => self.terminal(i),
        };
        #[cfg(native_interactive)]
        self.budget.lifetime.restore(elapsed_deadline);
        #[cfg(native_development_desktop)]
        if let Some(index) = index {
            self.swap_graphical(index);
            if self.graphical_shell(i) && self.tree.at(i).is_some_and(|p| p.phase == Phase::Settled) {
                self.stop_graphical_shell(index)?;
            }
        }
        progress
    }
    fn dispatch(&mut self, work: &mut [u8; 4096], image: &mut [u8; SNAPSHOT]) -> Result<(), i64> {
        #[cfg(native_development)]
        self.budget.observe(&mut self.kernel)?;
        self.budget.deadline = Deadline::after(0, if cfg!(native_development) { 120000 } else { 24000 })?;
        #[cfg(native_interactive)]
        self.budget.lifetime.active();
        loop {
            #[cfg(native_interactive)]
            if self.peers.iter().all(|peer| peer.frame_deadline == 0) {
                // Full pending reads wait for human input. No partial request,
                // namespace RPC or unsettled transfer is live at this boundary.
                self.budget.lifetime.replenish(self.budget.failed)?;
                self.budget.left = 4_000_000 - 12;
                self.requests = 0;
            }
            self.budget.observe_as(&mut self.kernel, CreditKind::ControlScan)?;
            let sequence = self.budget.sequence;
            #[cfg(native_development_desktop)]
            let mut progress = if self.dual.active {
                let changed = if self.dual.started {
                    self.poll_dual(#[cfg(native_desktop_restart)] work)?
                } else {
                    match self.start_graphical_shells(work) {
                        Ok(()) => self.poll_dual(#[cfg(native_desktop_restart)] work)?,
                        Err(code) => {
                            // Retire both masters and wait for seat reclamation
                            // before settling a partially launched pair.
                            let result = self.ctl(0x2801b, 0xa001, u64::MAX)?;
                            if !matches!(result.0, 0 | 1 | 130 | -32) { return Err(-5); }
                            if !matches!(code, -11 | -12 | -28) { return Err(code); }
                            self.finish_dual((if result.0 == -32 { -32 } else { 1 }, if cfg!(native_interactive) { result.1 } else { 0 }, if cfg!(native_interactive) { result.2 } else { 0 }))?
                        }
                    }
                };
                if !self.dual.active { self.tree.graphical = false; }
                changed
            } else { self.poll_console()? };
            #[cfg(all(native_development_terminal, not(native_development_desktop)))]
            let mut progress = self.poll_console()?;
            #[cfg(not(native_development_terminal))]
            let mut progress = false;
            for i in (0..PEER_COUNT).rev() {
                progress |= self.scan(i, None)?;
            }
            if self.root_status.is_some() {
                #[cfg(native_development_desktop)]
                if self.console.pty.attached {
                    // At most 128 queued bytes plus the TTY's three-byte output
                    // expansion remain after the shell stops. Drain before close.
                    for _ in 0..20 {
                        if !self.console.pty.attached || self.console.pty.len == 0 && !self.tty.as_ref().ok_or(-9)?.0.output_pending() { break; }
                        self.poll_pty()?;
                    }
                    if self.console.pty.attached && (self.console.pty.len != 0 || self.tty.as_ref().ok_or(-9)?.0.output_pending()) { return Err(-5); }
                }
                #[cfg(native_development_desktop)]
                if self.console.pty.attached {
                    let result = self.ctl(0x2801b, 0xa001, u64::MAX)?;
                    if result.1 != 0 || result.2 != 0 || !matches!(result.0, 0 | 1 | 130 | -32) { return Err(-5); }
                    self.console.pty.attached = false;
                }
                break;
            }
            for i in 0..PEER_COUNT {
                progress |= self.scan(i, Some((work, image)))?;
            }
            #[cfg(native_package_query)]
            self.retire_query_pipes();
            #[cfg(not(native_package_query))]
            self.streams.retire_idle(self.peers.map(|p| p.pending));
            if !progress {
                // Preserve the observation made before scanning. Recheck native
                // terminal and every cached frame before registering the park;
                // a later observation must never absorb an intervening event.
                for i in (0..PEER_COUNT).rev() {
                    progress |= self.scan(i, None)?;
                }
                for i in 0..PEER_COUNT {
                    progress |= self.scan(i, Some((work, image)))?;
                }
                if !progress && self.root_status.is_none() {
                    #[cfg(native_development_desktop)]
                    if self.console.pty.attached || self.dual.active { continue; }
                    self.budget.park_as(&mut self.kernel, sequence, CreditKind::ControlScan)?;
                }
            }
        }
        let (admitted, reclaimed) = self.tree.counts()?;
        #[cfg(native_development_terminal)]
        let stopped = self.console.closed && self.root_status == Some(15);
        #[cfg(not(native_development_terminal))]
        let stopped = false;
        if !stopped && self.root_status != Some(0)
            || !cfg!(native_development) && (self.stdout != self.output().len() || self.stderr != 0)
            || !cfg!(native_development) && admitted == 0
            || admitted != reclaimed
            || (1..PEER_COUNT).any(|i| self.tree.at(i).is_some())
        {
            return Err(-5);
        }
        #[cfg(native_package_query)]
        self.streams
            .finish_session(self.peers.map(|p| p.pending))
            .map_err(i64::from)?;
        self.budget.observe(&mut self.kernel)?;
        let deadline = self.budget.tick.checked_add(6000).ok_or(-22)?
            .min(if cfg!(native_development) { 126000 } else { 30000 });
        self.budget.deadline = Deadline::after(0, deadline)?;
        #[cfg(native_interactive)]
        self.budget.lifetime.export()?;
        let (terminal, refs, who, mode) = self.tty.as_mut().ok_or(-9)?;
        for reference in [refs.stdin, refs.stdout, refs.stderr] {
            terminal.close(*who, reference).map_err(tty_errno)?;
        }
        mode.cleanup(terminal, *who, true)?;
        Ok(())
    }
    #[cfg_attr(not(native_engine_restart), inline(always))]
    fn reclaim_engine(&mut self) -> Result<(), i64> {
        let engine = self.engine;
        #[cfg(not(native_package_removal))]
        self.files(|f| {
            f.configure(|io| {
                io.cleanup = true;
                Ok(())
            })?;
            if f.shutdown(|io| io.verify(engine))? != [0; 2] {
                return Err(filesystem_readonly::Error::Protocol);
            }
            Ok(())
        })?;
        // Export and terminal are established before independently reclaiming the
        // engine. A successful root or namespace acknowledgment cannot replace it.
        if self.ctl(0x20001, engine, 0)?.0 != 1 {
            return Err(-5);
        }
        zero(self.ctl(0x20002, engine, 0)?.0)?;
        Ok(())
    }
    #[inline(always)]
    fn confirm_retired(&mut self) -> Result<(), i64> {
        if self.ctl(0x20001, self.engine, 0)?.0 != -9 {
            return Err(-5);
        }
        self.engine = 0;
        #[cfg(native_engine_restart)]
        { self.files_live = false; }
        Ok(())
    }
    fn finish(&mut self, work: &mut [u8; 4096]) -> Result<(), i64> {
        #[cfg(all(native_package_import, native_package_hash_cold, not(native_development), not(native_package_removal)))]
        {
            self.mutations = self.files(|f| f.verify_outcome(work))?;
        }
        #[cfg(native_serial_boot)]
        self.emit(&mut { *b"sys-init: Zsh stopped. Terminal restored.\n" })?;
        #[cfg(native_engine_restart)]
        self.exercise_restarts()?;
        if !cfg!(native_rescue_diskless) {
            self.reclaim_engine()?;
            self.confirm_retired()?;
        }
        #[cfg(native_serial_boot)]
        self.emit(&mut { *b"sys-init: Filesystem exported and reclaimed.\n" })?;
        #[cfg(all(not(native_development), not(native_package_removal)))]
        self.oracle(work)?;
        #[cfg(native_package_removal)]
        self.removal_receipt(work)?;
        #[cfg(native_development)]
        self.development_receipt(work)?;
        if self.console_attempted {
            return Err(-9);
        }
        self.console_attempted = true;
        self.reserved()?;
        zero(self.kernel.ctl(0x26002, 0xf001, 0).0)?;
        self.reserved()?;
        self.halt_attempted = true;
        self.kernel.ctl(0x2a002, 0xf002, 0);
        Err(-5) // A returning halt is contained, never replayed.
    }
    #[cfg(not(native_development))]
    #[cfg_attr(native_package_removal, allow(dead_code))]
    fn oracle(&mut self, work: &mut [u8; 4096]) -> Result<(), i64> {
        let (admitted, reclaimed) = self.tree.counts()?;
        let cold = cfg!(native_package_hash_cold);
        let cold_mutations_ok = match self.import_phase() {
            4 => (1..=80).contains(&self.mutations),
            8 => matches!(self.mutations, 1 | 2),
            _ => self.mutations == 0,
        };
        if self.engine != 0
            || admitted != reclaimed
            || self.requests > self.request_limit()
            || cold
                && (self.root_status != Some(0)
                    || self.stdout != self.output().len()
                    || self.stderr != 0
                    || !cold_mutations_ok
                    || self.tty.as_ref().and_then(|t| t.3.cleanup_result()) != Some(0))
            || !cold
                && (self.root_status.is_some()
                    || self.trace_events != 0
                    || admitted != 0
                    || self.mutations != self.payload.seed_mutations())
        {
            return Err(-5);
        }
        #[cfg(native_package_mawk)]
        if cold && (admitted != 2 || self.command_pids.contains(&0)) {
            return Err(-5);
        }
        #[cfg(not(native_package_import))]
        {
            let length = self.trace_row(work)?;
            self.emit(&mut work[..length])?;
        }
        #[cfg(native_package_import)]
        {
            let total = usize::from(self.trace_events);
            for offset in (0..total.max(1)).step_by(256) {
                let count = (total - offset).min(256);
                let length = self.import_trace_row(work, offset, count)?;
                self.emit(&mut work[..length])?;
            }
        }
        work.fill(0);
        let mut length = 0;
        append(
            work,
            &mut length,
            if cfg!(native_package_import) {
                b"AETHER IMPORT OWNER v=1 phase="
            } else if cfg!(native_package_query) {
                b"AETHER QUERY OWNER v=1 role="
            } else if cfg!(native_package_mawk) {
                b"AETHER MAWK OWNER v=1 role="
            } else {
                b"AETHER HASH OWNER v=1 role="
            },
        )?;
        #[cfg(native_package_import)]
        decimal(work, &mut length, u32::from(self.import_phase()))?;
        #[cfg(not(native_package_import))]
        append(work, &mut length, if cold { b"cold" } else { b"seed" })?;
        append(work, &mut length, b" requests=")?;
        decimal(work, &mut length, self.requests)?;
        append(work, &mut length, b" mutations=")?;
        decimal(work, &mut length, self.mutations as u32)?;
        append(work, &mut length, b" root_status=")?;
        append(work, &mut length, if cold { b"0" } else { b"unused" })?;
        append(work, &mut length, b" descendants=")?;
        decimal(work, &mut length, reclaimed)?;
        append(
            work,
            &mut length,
            if cfg!(any(native_package_mawk, native_package_query)) {
                b" view_verified="
            } else {
                b" digest_verified="
            },
        )?;
        append(work, &mut length, if cold { b"1" } else { b"0" })?;
        #[cfg(native_package_query)]
        append(work, &mut length, b" pipe_cleanup=0")?;
        append(work, &mut length, b" mode_cleanup=0\n")?;
        self.emit(&mut work[..length])?;
        work.fill(0);
        Ok(())
    }
    #[cfg(not(native_package_import))]
    fn trace_row(&self, work: &mut [u8; 4096]) -> Result<usize, i64> {
        work.fill(0);
        let mut length = 0;
        append(
            work,
            &mut length,
            if cfg!(native_package_query) {
                b"AETHER QUERY TRACE v=1 events="
            } else if cfg!(native_package_mawk) {
                b"AETHER MAWK TRACE v=1 events="
            } else {
                b"AETHER HASH TRACE v=1 events="
            },
        )?;
        decimal(work, &mut length, u32::from(self.trace_events))?;
        append(work, &mut length, b" data=")?;
        const HEX: &[u8; 16] = b"0123456789abcdef";
        for byte in &self.trace[..usize::from(self.trace_events) * 3] {
            append(
                work,
                &mut length,
                &[HEX[(byte >> 4) as usize], HEX[(byte & 15) as usize]],
            )?;
        }
        append(work, &mut length, b"\n")?;
        Ok(length)
    }
    #[cfg(all(native_package_import, not(native_development)))]
    #[cfg_attr(native_package_removal, allow(dead_code))]
    fn import_trace_row(
        &self,
        work: &mut [u8; 4096],
        offset: usize,
        count: usize,
    ) -> Result<usize, i64> {
        import_trace_chunk(&self.trace, self.trace_events, work, offset, count)
    }
    fn emit(&mut self, bytes: &mut [u8]) -> Result<(), i64> {
        for chunk in bytes.chunks_mut(16) {
            let mut at = 0;
            while at < chunk.len() {
                self.budget.before(&mut self.kernel)?;
                let raw = self.kernel.serial(true, &mut chunk[at..]);
                if raw == -11 {
                    self.ctl(0x1fffe, 0, 0)?;
                    continue;
                }
                if raw <= 0 || raw as usize > chunk.len() - at {
                    return Err(-5);
                }
                at += raw as usize;
            }
        }
        Ok(())
    }
    #[cfg(not(native_package_query))]
    pub fn run(&mut self, work: &mut [u8; 4096], image: &mut [u8; SNAPSHOT]) -> Result<(), i64> {
        self.run_inner(work, image)
    }
    #[cfg(native_package_query)]
    pub fn run(
        &mut self,
        work: &mut [u8; 4096],
        caches: filesystem_readonly::Caches<'static>,
    ) -> Result<(), i64> {
        self.run_inner(work, &mut [], caches)
    }
    fn run_inner(
        &mut self,
        work: &mut [u8; 4096],
        image: &mut [u8; SNAPSHOT],
        #[cfg(native_package_query)] caches: filesystem_readonly::Caches<'static>,
    ) -> Result<(), i64> {
        let result = (|| {
            #[cfg(native_serial_boot)]
            {
                let mut start = *core::hint::black_box(b"sys-init: Starting filesystem.\n");
                self.emit(&mut start)?;
            }
            #[cfg(not(native_package_query))]
            self.provision(work)?;
            #[cfg(native_package_query)]
            if cfg!(native_rescue_diskless) {
                if self.engine != 0 || self.files_live || self.engine_ends.iter().any(|end| end.owned || end.cap != 0) {
                    return Err(-13);
                }
                self.emit(&mut { *core::hint::black_box(b"AETHER DISKLESS RESCUE v=1\n") })?;
                #[cfg(native_rescue_tools)]
                {
                    #[cfg(not(native_rescue_set))]
                    {
                        let image = self.payload.tools_image;
                        caches.0.get_mut(..image.len()).ok_or(-28)?.copy_from_slice(image);
                    }
                    #[cfg(native_rescue_set)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER RESCUE SET v=1\n") })?;
                    #[cfg(native_rescue_tr)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER RESCUE TR v=1\n") })?;
                    #[cfg(not(any(native_rescue_tr, native_rescue_set)))]
                    self.emit(&mut { *core::hint::black_box(b"AETHER RESCUE TOOLS v=1\n") })?;
                }
            } else {
                self.provision(work, caches)?;
                #[cfg(native_rescue_storage)]
                {
                    self.emit(&mut { *core::hint::black_box(b"AETHER STORAGE RESCUE v=1\n") })?;
                    self.emit(&mut { *core::hint::black_box(b"AETHER RESCUE SET v=1\n") })?;
                    #[cfg(native_rescue_paths)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER PATH RESCUE v=1\n") })?;
                    #[cfg(native_rescue_names)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER NAME RESCUE v=1\n") })?;
                    #[cfg(native_rescue_inspect)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER INSPECT RESCUE v=1\n") })?;
                    #[cfg(native_rescue_transform)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER TRANSFORM RESCUE v=1\n") })?;
                    #[cfg(native_rescue_dirs)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER DIRS RESCUE v=1\n") })?;
                    #[cfg(native_rescue_backup)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER BACKUP RESCUE v=1\n") })?;
                    #[cfg(native_rescue_select)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER SELECT RESCUE v=1\n") })?;
                    #[cfg(native_rescue_move)]
                    self.emit(&mut { *core::hint::black_box(b"AETHER MOVE RESCUE v=1\n") })?;
                }
            }
            if cfg!(native_package_hash_cold) && !cfg!(native_package_removal) {
                self.phase = RunPhase::Root;
                #[cfg(native_engine_loss)]
                {
                    // Test-only Owner, after the real filesystem handshake and cold checks.
                    let mut marker = *core::hint::black_box(b"AETHER FS STOP\n");
                    self.emit(&mut marker)?;
                    zero(self.ctl(0x20007, self.engine, 0)?.0)?;
                }
                // The greeting and cache are complete. Recheck liveness after
                // serial output, immediately before admission.
                #[cfg(native_serial_boot)]
                self.emit(&mut { *b"sys-init: Filesystem ready for Zsh.\n" })?;
                #[cfg(native_base_development)]
                if !cfg!(native_rescue_diskless) {
                    development::admit_shell(self.ctl(0x20001, self.engine, 0)?)?;
                }
                #[cfg(native_development_terminal)]
                self.emit(&mut { *core::hint::black_box(b"AETHER TTY SESSION v=1\n") })?;
                self.root(work)?;
                self.phase = RunPhase::Dispatch;
                self.dispatch(work, image)?;
                self.phase = RunPhase::Finish;
            }
            self.finish(work)
        })();
        work.fill(0);
        image.fill(0);
        self.saved.fill(0);
        self.arguments.fill(0);
        if let Err(code) = result {
            self.budget.freeze(code);
            self.failure = Some(Failure {
                code,
                phase: self.phase,
                tick: self.budget.tick,
                requests: self.requests,
                left: self.budget.left,
            });
            self.budget.failed = code;
            self.tree.poison();
        }
        result
    }
    #[cfg(native_package_removal)]
    fn removal_receipt(&mut self, work: &mut [u8; 4096]) -> Result<(), i64> {
        const HEX: &[u8;16] = b"0123456789abcdef";
        let digest: &[u8;32] = include_bytes!(env!("AETHER_REMOVAL_DIGEST"));
        let mut at = 0;
        append(work, &mut at, b"AETHER REMOVAL v=1 request=")?;
        for value in digest { append(work, &mut at, &[HEX[(value >> 4) as usize], HEX[(value & 15) as usize]])?; }
        append(work, &mut at, b" pin=")?;
        for value in self.removal_result.0 { append(work, &mut at, &[HEX[(value >> 4) as usize], HEX[(value & 15) as usize]])?; }
        append(work, &mut at, b" checkpoint=")?;
        decimal(work, &mut at, u32::from(self.removal_result.1))?;
        append(work, &mut at, b" requests=")?;
        decimal(work, &mut at, self.removal_result.2)?;
        append(work, &mut at, b"\n")?;
        self.emit(&mut work[..at])
    }
    fn reserved(&mut self) -> Result<(), i64> {
        self.budget.reserve = self.budget.reserve.checked_sub(1).ok_or(-5)?;
        Ok(())
    }
    fn failure_diagnostic(&mut self, #[cfg(native_base_development)] reclaimed: Option<bool>) {
        let Some(failure) = self.failure else {
            return;
        };
        let mut row = [0; 96];
        let Some(length) = failure.row(&mut row) else {
            return;
        };
        // Engine cleanup used at most four of twelve prepaid credits. Preserve
        // the final console-close (if still owed) and fault before any logging.
        let mandatory = 1 + u32::from(!self.console_attempted);
        let chunks = length.div_ceil(16) as u32;
        if self.budget.reserve.saturating_sub(mandatory) < chunks {
            return;
        }
        for chunk in row[..length].chunks_mut(16) {
            if self.reserved().is_err() {
                break;
            }
            // Optional output is one attempt per chunk: no observation, wait,
            // retry or ordinary budget, even on short/unknown serial results.
            if self.kernel.serial(true, chunk) != chunk.len() as i64 {
                return;
            }
        }
        #[cfg(native_package_import)]
        let mut diagnostic_bytes = length;
        #[cfg(native_base_development)]
        if let Some(confirmed) = reclaimed {
            let mut status = if confirmed { *b"FS RECLAIMED\n" } else { *b"FS UNCERTAIN\n" };
            if self.budget.reserve <= mandatory || diagnostic_bytes + status.len() > 112
                || self.reserved().is_err()
                || self.kernel.serial(true, &mut status) != status.len() as i64
            {
                return;
            }
            diagnostic_bytes += status.len();
        }
        #[cfg(native_package_import)]
        if (failure.code == -32
            || failure.code == -5 && matches!(failure.phase, RunPhase::Dispatch))
            && diagnostic_bytes + 16 <= 112
            && self.budget.reserve > mandatory
            && self.reserved().is_ok()
        {
            // Optional one-shot observation, using one spare cleanup credit.
            // Dispatch EIO proves no particular IO endpoint failed. Preserve
            // EPIPE attribution only for the original EPIPE diagnostic path.
            let source = if failure.code == -32 {
                self.failed_io
            } else {
                None
            };
            let mut row = ImportFailureSource::row(source, self.budget.last_namespace_op);
            if failure.code == -5
                && self.payload.phase() == 4
                && self.budget.rmdir_reply[4] & 2 != 0
            {
                // Raw header facts, not a second Client validator or retry grant.
                const HEX: &[u8; 16] = b"0123456789abcdef";
                row = *b"N1 000000000000\n";
                for (byte, out) in self
                    .budget
                    .rmdir_reply
                    .iter()
                    .zip(row[3..15].chunks_exact_mut(2))
                {
                    out[0] = HEX[usize::from(byte >> 4)];
                    out[1] = HEX[usize::from(byte & 15)];
                }
            }
            #[cfg(native_development)]
            if failure.code == -5 {
                // Last three operation/status pairs, no paths or typed input.
                row = *b"IO 000000000000\n";
                const HEX: &[u8; 16] = b"0123456789abcdef";
                for (byte, out) in self.recent.iter().zip(row[3..15].chunks_exact_mut(2)) {
                    out[0] = HEX[usize::from(byte >> 4)];
                    out[1] = HEX[usize::from(byte & 15)];
                }
            }
            if self.kernel.serial(true, &mut row) != row.len() as i64 {
                return;
            }
            diagnostic_bytes += row.len();
        }
        #[cfg(native_package_import)]
        if self.budget.reserve > mandatory && diagnostic_bytes + 6 <= 112 {
            let full =
                self.budget.reserve.saturating_sub(mandatory) >= 2 && diagnostic_bytes + 31 <= 112;
            let mut row = [0; 31];
            let length = self.budget.credit.row(&mut row, full);
            for chunk in row[..length].chunks_mut(16) {
                if self.reserved().is_err() {
                    return;
                }
                if self.kernel.serial(true, chunk) != chunk.len() as i64 {
                    return;
                }
            }
        }
    }
    pub fn contain(&mut self) -> Result<(), i64> {
        if self.contained || self.halt_attempted {
            return Err(-5);
        }
        self.contained = true;
        self.tree.poison();
        if self.files_live {
            let _ = self.files(|f| {
                f.abort();
                Ok(())
            });
        }
        for i in (0..PEER_COUNT).rev() {
            let _ = self.close_peer(i);
            let Some(p) = self.tree.at(i) else {
                continue;
            };
            let Some(id) = p.identity else {
                continue;
            };
            if matches!(p.phase, Phase::Settled) {
                continue;
            }
            let _ = self.peer_leaf(i, 0x20007, id.handle);
            if let Ok(s) = self.peer_leaf(i, 0x20001, id.handle) {
                if s.0 > 0 && matches!(s.2, 1..=4) {
                    if i == 0 {
                        if let Some((terminal, _, who, mode)) = self.tty.as_mut() {
                            let _ = mode.cleanup(terminal, *who, true);
                        }
                    }
                    if self.peer_leaf(i, 0x20002, id.handle).is_ok() {
                        let _ = self.peer_leaf(i, 0x20001, id.handle);
                    }
                }
            }
        }
        for end in &mut self.engine_ends {
            if end.owned && !end.attempted {
                end.attempted = true;
                end.status = self.kernel.close(end.cap);
            }
        }
        #[cfg(native_base_development)]
        let mut reclaimed = None;
        if self.engine != 0 {
            #[cfg(native_base_development)]
            { reclaimed = Some(false); }
            self.reserved()?;
            self.kernel.ctl(0x20007, self.engine, 0);
            self.reserved()?;
            let raw = self.kernel.ctl(0x20001, self.engine, 0);
            if raw.0 > 0 && matches!(raw.2, 1..=4) {
                self.reserved()?;
                if self.kernel.ctl(0x20002, self.engine, 0).0 == 0 {
                    self.reserved()?;
                    let _stale = self.kernel.ctl(0x20001, self.engine, 0);
                    #[cfg(native_base_development)]
                    { reclaimed = Some(_stale.0 == -9); }
                }
            }
        }
        self.failure_diagnostic(#[cfg(native_base_development)] reclaimed);
        if !self.console_attempted {
            self.reserved()?;
            self.console_attempted = true;
            self.kernel.ctl(0x26002, 0xf001, 0);
        }
        self.reserved()?;
        self.halt_attempted = true;
        self.kernel.ctl(0x100e7, 125, 0);
        Err(-5)
    }
}
fn append(output: &mut [u8; 4096], at: &mut usize, bytes: &[u8]) -> Result<(), i64> {
    let end = at
        .checked_add(bytes.len())
        .filter(|n| *n <= output.len())
        .ok_or(-5)?;
    output[*at..end].copy_from_slice(bytes);
    *at = end;
    Ok(())
}
fn decimal(output: &mut [u8; 4096], at: &mut usize, mut value: u32) -> Result<(), i64> {
    let mut digits = [0; 10];
    let mut begin = 10;
    loop {
        begin -= 1;
        digits[begin] = b'0' + (value % 10) as u8;
        value /= 10;
        if value == 0 {
            break;
        }
    }
    append(output, at, &digits[begin..])
}

#[cfg(not(native_package_query))]
fn launch_arguments(raw: &mut [u8; 272]) {
    raw.fill(0);
    raw[..8].copy_from_slice(
        &(if cfg!(native_package_mawk) {
            2u64
        } else {
            4u64
        })
        .to_le_bytes(),
    );
    raw[8..16].copy_from_slice(&4u64.to_le_bytes());
    #[cfg(native_package_mawk)]
    let fields: [&[u8]; 8] = [
        b"sh",
        b"/pkg/check.sh",
        b"",
        b"",
        b"PATH=/pkg",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ];
    #[cfg(not(native_package_mawk))]
    let fields = [
        b"sh".as_slice(),
        b"mk/verify-metadata.sh",
        b"hash-file",
        b"/pkg/input",
        b"PATH=/pkg/bin",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ];
    for (i, value) in fields.iter().enumerate() {
        raw[16 + 32 * i..16 + 32 * i + value.len()].copy_from_slice(value);
    }
}
#[cfg(test)]
extern crate std;
#[cfg(all(test, not(any(native_package_mawk, native_package_query))))]
#[path = "hash_runtime_tests.rs"]
mod tests;

#[cfg(all(test, native_package_mawk))]
#[test]
fn mawk_root_launch_and_file_exec_frames_use_distinct_layouts() {
    let mut launch = [0xff; 272];
    launch_arguments(&mut launch);
    assert_eq!(&launch[..8], &2u64.to_le_bytes());
    assert_eq!(&launch[8..16], &4u64.to_le_bytes());
    let fields: [&[u8]; 8] = [
        b"sh",
        b"/pkg/check.sh",
        b"",
        b"",
        b"PATH=/pkg",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ];
    for (slot, value) in launch[16..].chunks_exact(32).zip(fields) {
        assert_eq!(&slot[..value.len()], value);
        assert!(slot[value.len()..].iter().all(|byte| *byte == 0));
    }
    assert_eq!(hash_frames::EXEC, 800);
    assert_eq!(hash_frames::EXEC_MAGIC, b"AEZEX002");
    assert_eq!(SNAPSHOT, 272 * 1024);
}

#[cfg(all(native_package_query, not(native_package_import)))]
fn query_launch_arguments(raw: &mut [u8; 512], phase: u8) -> Result<(), i64> {
    if phase != 3 && phase != 4 {
        return Err(-22);
    }
    raw.fill(0);
    let args: &[&[u8]] = if phase == 3 {
        &[b"sh", b"/pm/mk/state.sh", b"list", b"/pkg"]
    } else {
        &[b"sh", b"/pm/mk/state.sh", b"files", b"/pkg", b"bytecount"]
    };
    let env: &[&[u8]] = &[
        b"PATH=/pm/bin",
        b"LC_ALL=C",
        b"HOME=/pm",
        b"PWD=/pm",
        b"ROOT=/pkg",
        b"TMPDIR=/tmp",
    ];
    let mut used = 0usize;
    for (which, fields) in [args, env].iter().enumerate() {
        raw[which * 2..which * 2 + 2].copy_from_slice(&(fields.len() as u16).to_le_bytes());
        let offsets = if which == 0 { 16 } else { 56 };
        for (i, value) in fields.iter().enumerate() {
            let end = used
                .checked_add(value.len() + 1)
                .filter(|n| *n <= 384)
                .ok_or(-7)?;
            raw[offsets + i * 2..offsets + i * 2 + 2].copy_from_slice(&(used as u16).to_le_bytes());
            raw[128 + used..128 + end - 1].copy_from_slice(value);
            used = end;
        }
    }
    raw[4..6].copy_from_slice(&(used as u16).to_le_bytes());
    raw[6..8].copy_from_slice(&1u16.to_le_bytes());
    Ok(())
}

#[cfg(all(test, native_package_query, not(native_development)))]
#[path = "query_runtime_tests.rs"]
mod query_tests;

#[cfg(all(test, native_installed))]
#[path = "installed_runtime_tests.rs"]
mod development_installed_tests;

#[cfg(all(test, native_base_development))]
#[path = "development_containment_tests.rs"]
mod development_containment_tests;
