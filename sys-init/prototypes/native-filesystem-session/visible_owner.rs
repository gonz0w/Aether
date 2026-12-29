// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! One installed graphical session. The serial owner retains the pool and
//! all FILE endpoints. Only the live manager may copy into the module slot.
use abi29_dispatch_core::startup::Identity;
use desktop_program::Role;
use fd_startup::{Binding, ForkStreams, Plan, Source};
use fork_streams::{Caller, Outcome, SessionPipe, State};
use owner_control::{Control, Deadline, Observation};
#[cfg(test)]
extern crate std;
mod desktop_socket;
#[cfg(native_desktop_restart)]
mod visible_restart;
#[cfg(native_desktop_restart)]
use visible_restart::{Event, ModuleStep};
#[cfg(native_desktop_restart)]
mod visible_renew;
#[cfg(any(test, native_interactive))]
mod interactive_lifecycle;
#[cfg(any(test, native_command_faults))]
mod command_fault;
use desktop_socket::{GO_CLIENT, Socket, TERMINAL_A, TERMINAL_B, X_SERVER};

// Private stdout sink for the closed, provider-free session. Consume only
// the precise sorted CLI result. No peer receives a serial write capability.
const COMMAND_OUTPUT: &[u8] = br#"{
    "reply": {
        "id": "one",
        "result": {
            "file_mutation": false,
            "provider_limit": 8,
            "providers": [],
            "query_only": false,
            "version": 1
        },
        "status": "ok",
        "version": 1
    }
}
"#;

const MANAGER: usize = 0;
const MODULE: usize = 1;
const SEAT: usize = 6;
#[cfg(native_desktop_network)]
mod desktop_network;
#[cfg(native_desktop_network)]
const SLOTS: [u32; 10] = [1, 2, 3, 4, 5, 7, 8, 9, 10, 11];
#[cfg(not(native_desktop_network))]
const SLOTS: [u32; 7] = [1, 2, 3, 4, 5, 7, 8];
type Result<T> = core::result::Result<T, i64>;
fn check(ok: bool) -> Result<()> {
    if ok { Ok(()) } else { Err(-5) }
}
fn handle_at(i: usize, epoch: u32) -> u64 {
    0xb0000000 | (u64::from(epoch) << 8) | (SLOTS[i] as u64 + 1)
}
#[cfg(test)]
fn handle(i: usize) -> u64 { handle_at(i, 1) }
fn id_at(i: usize, epoch: u32) -> Result<Identity> {
    Ok(Identity::admitted(SLOTS[i], epoch, handle_at(i, epoch))?)
}
fn caller_at(i: usize, epoch: u32) -> Caller {
    if i == MANAGER {
        Caller::Parent
    } else {
        Caller::Participant {
            slot: 1,
            generation: epoch,
        }
    }
}
fn word(raw: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn status(value: i32) -> [u8; 32] {
    let mut out = [0; 32];
    out[..4].copy_from_slice(&value.to_le_bytes());
    out
}

#[derive(Clone, Copy, Default)]
struct Peer {
    generation: u64,
    read: u64,
    write: u64,
    done: bool,
}
// Passive framing for the pinned little-endian X11 connections. Only
// lengths and request/event classes survive a fragment, never key details or payloads.
#[derive(Default)]
struct Framing {
    setup: bool,
    offset: usize,
    skip: usize,
    kind: u8,
    replay: bool,
    length: usize,
}
impl Framing {
    fn feed(&mut self, request: bool, bytes: &[u8]) -> u64 {
        let mut flags = 0;
        for &byte in bytes {
            if self.skip != 0 {
                self.skip -= 1;
                continue;
            }
            let i = self.offset;
            if i == 0 {
                self.kind = byte;
                self.length = 0;
            }
            self.offset += 1;
            if !self.setup && request {
                if i == 0 && byte != b'l' {
                    self.skip = usize::MAX;
                }
                if matches!(i, 6 | 8) {
                    self.length += (byte as usize + 3) & !3;
                } else if matches!(i, 7 | 9) {
                    self.length += (byte as usize) << 8;
                }
                if i != 11 {
                    continue;
                }
                self.skip = self.length;
            } else if request {
                if i == 1 {
                    self.replay = self.kind == 35 && byte == 2;
                }
                if i == 2 {
                    self.length = byte as usize;
                }
                if i != 3 {
                    continue;
                }
                self.length |= (byte as usize) << 8;
                // BIG-REQUESTS are outside this diagnostic.
                self.skip = (4 * self.length).checked_sub(4).unwrap_or(usize::MAX);
                flags |= match (self.kind, self.length) {
                    (42, 3) => 1,
                    (27, 2) => 0x80,              // UngrabPointer
                    (26, 6) => 0x100,             // GrabPointer
                    (35, 2) if self.replay => 0x200,
                    (35, 2) => 0x400,             // Other AllowEvents
                    _ => 0,
                };
            } else {
                let start = if self.setup { 4 } else { 6 };
                if i >= start {
                    self.length |= (byte as usize) << (8 * (i - start));
                }
                if i != 7 {
                    continue;
                }
                if !self.setup {
                    self.skip = 4 * self.length;
                } else {
                    self.skip = 24;
                    flags |= match self.kind {
                        1 | 35 => {
                            self.skip += 4 * self.length;
                            0
                        }
                        4 => 2,   // ButtonPress
                        5 => 4,   // ButtonRelease
                        9 => 8,   // FocusIn
                        10 => 16, // FocusOut
                        2 => 32,  // KeyPress
                        12 => 64, // Expose
                        _ => 0,
                    };
                }
            }
            self.setup = true;
            self.offset = 0;
        }
        flags
    }
}

#[derive(Default)]
struct XTrace {
    handle: Option<u32>,
    send: Framing,
    receive: Framing,
    keyed: bool,
}
impl XTrace {
    fn reply(&mut self, raw: &[u8], out: &[u8]) -> u64 {
        if word(raw, 0) != 0x534b {
            return 0;
        }
        let op = word(raw, 4);
        let fd = word(raw, 8);
        let n = word(out, 0) as usize;
        if op == 4 && n == 0 && word(raw, 12) == 7 && &raw[16..23] == b"/tmp/X0" {
            *self = Self {
                handle: Some(fd),
                ..Self::default()
            };
        }
        if self.handle != Some(fd) {
            return 0;
        }
        if op == 8 && n == 0 {
            self.handle = None;
        }
        if !(1..=16).contains(&n) {
            return 0;
        }
        match op {
            6 => self.send.feed(true, &raw[16..16 + n]),
            7 => {
                let mut flags = self.receive.feed(false, &out[16..16 + n]);
                if flags & 8 != 0 {
                    self.keyed = false;
                }
                if self.keyed {
                    flags &= !32;
                }
                self.keyed |= flags & 32 != 0;
                flags
            }
            _ => 0,
        }
    }
}

#[test]
fn fragmented_pointer_requests() {
    for width in 1..=16 {
        let mut tx = Framing::default();
        let mut request = [0; 68];
        request[0] = b'l';
        request[12..16].copy_from_slice(&[26, 1, 6, 0]);
        request[16..20].copy_from_slice(&[42, 0, 3, 0]); // inside grab
        request[36..40].copy_from_slice(&[35, 2, 2, 0]);
        request[44..48].copy_from_slice(&[35, 0, 2, 0]);
        request[52..56].copy_from_slice(&[27, 0, 2, 0]);
        request[60..64].copy_from_slice(&[27, 0, 1, 0]); // malformed
        for (range, expected) in [(0..36, 0x100), (36..44, 0x200),
            (44..52, 0x400), (52..60, 0x80), (60..68, 0)] {
            assert_eq!(request[range].chunks(width)
                .fold(0, |flags, bytes| flags | tx.feed(true, bytes)), expected);
        }
    }
}

#[test]
fn fragmented_focus_and_key() {
    for width in 1..=16 {
        let mut tx = Framing::default();
        let mut request = [0; 28];
        request[0] = b'l';
        request[6] = 3;
        request[16] = 42;
        request[18] = 3;
        assert_eq!(
            request.chunks(width).map(|b| tx.feed(true, b)).sum::<u64>(),
            1
        );
        let mut rx = Framing::default();
        let mut response = [0; 112];
        response[0] = 1;
        response[6] = 1;
        response[12] = 1;
        response[16] = 1;
        response[44] = 4; // reply body, not ButtonPress
        response[48] = 9;
        response[80] = 2;
        assert_eq!(
            response
                .chunks(width)
                .map(|b| rx.feed(false, b))
                .sum::<u64>(),
            40
        );
    }
}

pub struct Runtime<K> {
    epoch: u32,
    trace: [XTrace; 3],
    events: u64,
    kernel: K,
    left: u32,
    polling: u32,
    peers: [Peer; SLOTS.len()],
    streams: State,
    socket: Socket,
    parent: Option<Plan>,
    module_eof: bool,
    module_unlinked: bool,
    output_at: usize,
    #[cfg(native_desktop_restart)]
    restart: visible_restart::Restart,
    #[cfg(native_interactive)]
    lifecycle: interactive_lifecycle::Lifecycle,
    #[cfg(native_command_faults)]
    fault: (usize, command_fault::Fault),
}
fn source(i: usize) -> Source {
    Source {
        reference: 0x7a000001 | (i as u32) << 16,
        selector: i as u32,
        rights: if i == 0 { 1 } else { 2 },
        bound: 16,
    }
}

impl<K: Control> Runtime<K> {
    fn generation(&self, _i: usize) -> u32 {
        #[cfg(native_desktop_restart)]
        if _i == MODULE && self.restart.renewed { return 2; }
        self.epoch
    }
    fn handle(&self, i: usize) -> u64 { handle_at(i, self.generation(i)) }
    fn caller(&self, i: usize) -> Caller { caller_at(i, self.generation(i)) }
    fn id(&self, i: usize) -> Result<Identity> { id_at(i, self.generation(i)) }
    // The kernel returns only when a cleanly retired session is explicitly
    // entered again by the serial owner. Keep all lifetime budgets and the
    // original region claim while replacing per-session protocol state.
    fn restart(&mut self, response: (i64, u64, u64), work: &mut [u8; 4096]) -> Result<()> {
        check(response == (2, 0, 0) && self.epoch == 1)?;
        check(self.peers.iter().all(|peer| peer.done))?;
        self.socket.restart()?;
        self.streams = State::new(
            core::array::from_fn(|i| Some(source(i))),
            [SessionPipe::new(), SessionPipe::new()],
        )?;
        self.peers = [Peer::default(); SLOTS.len()];
        self.trace = Default::default();
        self.events = 0;
        self.polling = 0;
        self.parent = None;
        self.module_eof = false;
        self.module_unlinked = false;
        self.output_at = 0;
        self.epoch = 2;
        work.fill(0);
        Ok(())
    }
    pub fn new(kernel: K) -> Result<Self> {
        Ok(Self {
            kernel,
            epoch: 1,
            trace: Default::default(),
            events: 0,
            left: 1_000_000,
            polling: 0,
            peers: [Peer::default(); SLOTS.len()],
            streams: State::new(
                core::array::from_fn(|i| Some(source(i))),
                [SessionPipe::new(), SessionPipe::new()],
            )?,
            socket: Socket::default(),
            parent: None,
            module_eof: false,
            module_unlinked: false,
            output_at: 0,
            #[cfg(native_desktop_restart)]
            restart: visible_restart::Restart::new(),
            #[cfg(native_interactive)]
            lifecycle: interactive_lifecycle::Lifecycle::new(),
            #[cfg(native_command_faults)]
            fault: (0, command_fault::Fault::new(0)),
        })
    }
    // The fault bridge only receives bounded counters and a slot, never a frame.
    pub fn fault_context(&self) -> (u32, u32) {
        (self.left, self.polling)
    }
    fn read_personal_page(&mut self, page: &mut [u8; 4096]) -> Result<usize> {
        page.fill(0);
        let selector = if cfg!(all(native_desktop_network, native_desktop_personal)) { 10 } else { 7 };
        let count = self.kernel.visible_page(selector, 0, page);
        let result = if !(1..=4096).contains(&count) {
            Err(if count < 0 { count } else { -5 })
        } else {
            let count = count as usize;
            if page[0] != 1 || page[count..].iter().any(|&byte| byte != 0)
                || page[1..count].contains(&0)
            {
                Err(-5)
            } else {
                Ok(count)
            }
        };
        if result.is_err() { page.fill(0); }
        result
    }
    fn personal_reply(&self, i: usize, raw: &[u8; 32], personal: Option<&[u8]>) -> [u8; 32] {
        let Some(personal) = personal else { return status(-13); };
        if i != MANAGER || self.peers[MANAGER].generation == 0
            || self.peers[MANAGER].done
        {
            return status(-13);
        }
        let offset = word(raw, 8) as usize;
        if word(raw, 0) != 0x534b || word(raw, 4) != 18 || word(raw, 12) != 16
            || raw[16..].iter().any(|&byte| byte != 0) || offset > personal.len()
        {
            return status(-22);
        }
        let count = (personal.len() - offset).min(16);
        let mut reply = status(count as i32);
        reply[16..16 + count].copy_from_slice(&personal[offset..offset + count]);
        reply
    }
    #[cfg(native_interactive)]
    fn now(&mut self) -> Result<u64> {
        let raw = self.kernel.ctl(0x2800f, 0, 0);
        check(raw.0 >= 0 && raw.1 == 0 && raw.2 == 0)?;
        Ok(raw.0 as u64)
    }
    #[cfg(native_interactive)]
    fn checkpoint(&mut self) -> Result<()> {
        let now = self.now()?;
        self.lifecycle.check(now)?;
        if self.lifecycle.phase != interactive_lifecycle::Phase::Stopping {
            let escaped = self.kernel.ctl(0x2801e, 0xa001, 0);
            check(escaped.1 == 0 && escaped.2 == 0 && (0..=1).contains(&escaped.0))?;
            if escaped.0 == 1 { return Err(-125); }
            let serial = self.kernel.ctl(0x2801d, 0xa001, 0);
            check(serial.1 == 0 && serial.2 == 0
                && (serial.0 == -11 || (0..=255).contains(&serial.0)))?;
            if serial.0 == 0x1d { return Err(-125); }
            #[cfg(native_interactive_rescue_probe)]
            if serial.0 == 0x14 {
                check(self.epoch == 2 && self.lifecycle.phase == interactive_lifecycle::Phase::Active)?;
                check(self.kernel.ctl(0x2801f, 0xa001, 0) == (0, 0, 0))?;
            }
        }
        Ok(())
    }
    #[cfg(native_interactive)]
    fn begin_request(&mut self) -> Result<()> {
        let now = self.now()?;
        if self.lifecycle.request(now)? { self.left = 65_536; }
        self.checkpoint()
    }
    #[cfg(native_interactive)]
    fn complete_request(&mut self) -> Result<()> {
        let now = self.now()?;
        self.lifecycle.complete(now)
    }
    fn spend(&mut self) -> Result<()> {
        #[cfg(native_interactive)]
        {
            if !self.lifecycle.charged() { return Ok(()); }
            if self.left & 255 == 0 { self.checkpoint()?; }
        }
        self.left = self.left.checked_sub(1).ok_or(-110)?;
        Ok(())
    }
    fn observe(&mut self) -> Result<Observation> {
        #[cfg(native_interactive)]
        self.checkpoint()?;
        self.spend()?;
        Observation::checked(self.kernel.observe_events())
    }
    fn park(&mut self, sequence: u64, deadline: Option<Deadline>) -> Result<()> {
        self.spend()?;
        #[cfg(native_interactive)]
        let deadline = {
            let seen = Observation::checked(self.kernel.observe_events())?;
            let next = Deadline::after(seen.tick, 1)?;
            Some(deadline.map_or(next, |old| if old.get() < next.get() { old } else { next }))
        };
        #[cfg(native_desktop_restart)]
        let deadline = if self.restart.pending() && deadline.is_none() {
            Some(Deadline::after(0, self.restart.deadline)?)
        } else { deadline };
        let result = self.kernel.park_events(sequence, deadline).0;
        #[cfg(native_desktop_restart)]
        if result != 0 && self.restart.pending() {
            self.restart.park_failure(result);
        }
        #[cfg(native_desktop_order)]
        if self.restart.pending() && result < 0 { return Err(result); }
        #[cfg(not(native_interactive))]
        return check(result == 0);
        #[cfg(native_interactive)]
        {
            check(result == 0 || result == -110)?;
            self.checkpoint()
        }
    }
    fn close_unlaunched(&mut self, ends: [u64; 4]) -> Result<()> {
        let mut result = Ok(());
        for (index, end) in ends.into_iter().enumerate() {
            if end != 0 && !ends[..index].contains(&end) && self.kernel.close(end) != 0 {
                result = Err(-5);
            }
        }
        result
    }
    fn pair(&mut self) -> Result<[u64; 4]> {
        let (a, b, _) = self.kernel.ctl(0x24000, 0xd001, 0);
        check(a > 0)?;
        let (c, d, _) = self.kernel.ctl(0x24000, 0xd001, 0);
        if c <= 0 {
            self.close_unlaunched([a as u64, b, 0, 0])?;
            return Err(if c < 0 { c } else { -5 });
        }
        let ends = [a as u64, b, c as u64, d];
        for (i, e) in ends.iter().enumerate() {
            if *e == 0 || ends[..i].contains(e) {
                self.close_unlaunched(ends)?;
                return Err(-5);
            }
        }
        Ok(ends)
    }
    fn io(&mut self, i: usize, data: &mut [u8], writing: bool) -> Result<()> {
        let p = self.peers[i];
        #[cfg(native_interactive)]
        {
            self.begin_request()?;
            let mut offset = 0;
            while offset < data.len() {
                self.spend()?;
                let seen = Observation::checked(self.kernel.observe_events())?;
                let count = (data.len() - offset).min(16);
                let n = self.kernel.transfer(if writing { p.write } else { p.read },
                    &mut data[offset..offset + count], writing);
                if n == -11 { self.park(seen.sequence, None)?; }
                else if n <= 0 || n as usize > count { return Err(if n < 0 { n } else { -5 }); }
                else { offset += n as usize; }
            }
            return self.checkpoint();
        }
        #[cfg(not(native_interactive))]
        fork_transport::transfer(
            &mut self.kernel,
            if writing { p.write } else { p.read },
            data,
            &mut self.left,
            writing,
        )
    }
    fn ready(&mut self, i: usize) -> Result<()> {
        loop {
            let seen = self.observe()?;
            let (state, ready, _) = self.kernel.ctl(0x20001, self.handle(i), 0);
            check(state == 0 && ready <= 1)?;
            if ready == 1 {
                return Ok(());
            }
            self.park(seen.sequence, None)?;
        }
    }
    fn freeze(&mut self, i: usize) -> Result<u64> {
        loop {
            let seen = self.observe()?;
            let token = self.kernel.ctl(0x23004, self.handle(i), 0).0;
            if token < 0 {
                return Err(token);
            }
            if token != 0 {
                return Ok(token as u64);
            }
            self.park(seen.sequence, None)?;
        }
    }
    fn install(&mut self, i: usize, pair: [u64; 4]) {
        self.peers[i] = Peer {
            generation: pair[0],
            read: pair[2],
            write: pair[1],
            done: false,
        };
    }
    #[inline(never)]
    fn launch(&mut self, i: usize) -> Result<()> {
        check(self.peers[i].generation == 0)?;
        let mut args = [0; 512];
        let role = match i {
            MANAGER => {
                desktop_exec::manager_arguments(&mut args);
                Role::Manager
            }
            X_SERVER => {
                desktop_exec::pack(&[b"/usr/libexec/aether/Xvfb", b":0"], &mut args);
                Role::XServer
            }
            GO_CLIENT => {
                desktop_exec::command_arguments(&mut args);
                Role::GoClient
            }
            TERMINAL_A | TERMINAL_B => {
                desktop_exec::terminal_arguments(SLOTS[i], &mut args)?;
                Role::Terminal
            }
            SEAT => {
                desktop_exec::pack(&[b"aether-display"], &mut args);
                Role::Display
            }
            _ => return Err(-13),
        };
        let pair = if i == SEAT { [0; 4] } else { self.pair()? };
        let grant = match desktop_program::stage_visible(&mut self.kernel, role) {
            Ok(grant) => grant,
            Err(error) => { self.close_unlaunched(pair)?; return Err(error); }
        };
        let dest = if i == MANAGER { 0 } else { SLOTS[i] as u64 };
        let result = self
            .kernel
            .launch_desktop_image(dest, grant, &args, pair[0], pair[3]);
        // Record an admitted child before a later revoke/admission can fail.
        let closed = if result.0 > 0 {
            if i == SEAT { self.peers[i].generation = u64::from(self.epoch); }
            else { self.install(i, pair); }
            Ok(())
        } else {
            self.close_unlaunched(pair)
        };
        let revoked = self.kernel.desktop_image(0x2300f, grant, &[], 0);
        check(revoked == 0)?;
        closed?;
        check(result.0 == self.handle(i) as i64)?;
        if i >= X_SERVER && i != SEAT { self.socket.admit(i, pair[0])?; }
        Ok(())
    }
    #[inline(never)]
    fn greet(&mut self, i: usize) -> Result<()> {
        let mut frame = [0; 304];
        let generation = self.peers[i].generation;
        if i == TERMINAL_A || i == TERMINAL_B {
            desktop_exec::terminal_startup(SLOTS[i], self.handle(i), generation, &mut frame)?;
        } else {
            let mut plan = Plan {
                identity: self.id(i)?,
                shell: self.epoch,
                parent: if i == MANAGER { 7 } else { self.id(MANAGER)?.pid },
                generation,
                bindings: [Binding::default(); 16],
                sources: [Source::default(); 7],
                #[cfg(not(native_desktop_restart))]
                history: [0; 2],
                #[cfg(native_desktop_restart)]
                history: if i == MANAGER {
                    self.streams.desktop_history().map(u32::from)
                } else { [0; 2] },
            };
            if i == MANAGER {
                for n in 0..3 {
                    plan.bindings[n] = Binding {
                        kind: 1,
                        selector: n as u8,
                        cloexec: 1,
                    };
                    plan.sources[n] = source(n);
                }
            }
            fd_startup::encode(&plan, &mut frame)?;
        }
        self.io(i, &mut frame, true)?;
        self.ready(i)?;
        #[cfg(native_interactive)]
        self.complete_request()?;
        Ok(())
    }
    // No polling or second admission between capturing the manager and
    // delivering the child's confirmed PID. A failed copy ends this session.
    #[inline(never)]
    fn fork(&mut self, raw: &[u8; 304]) -> Result<()> {
        check(self.parent.is_none() && self.peers[MODULE].generation == 0)?;
        let mut startup = [0; 304];
        let (plan, seq) =
            fork_frames::request(raw, self.id(MANAGER)?, 7, self.peers[0].generation, &mut startup)?;
        let child = self.id(MODULE)?;
        let token = self.freeze(MANAGER)?;
        #[cfg(native_desktop_restart)]
        let pair = if self.restart.renewed {
            self.restart.module.ok_or(-13)?
        } else { self.pair()? };
        #[cfg(not(native_desktop_restart))]
        let pair = self.pair()?;
        self.streams.stage_child(child.pid, &plan)?;
        check(self.kernel.copy(handle_at(0, self.epoch), 2, token, pair[0], pair[3]) == child.handle as i64)?;
        #[cfg(native_desktop_restart)]
        { self.restart.module = None; }
        self.install(MODULE, pair);
        self.socket.inherit();
        let copied = Plan {
            identity: child,
            shell: self.epoch,
            parent: self.id(MANAGER)?.pid,
            generation: pair[0],
            bindings: plan.bindings,
            sources: plan.sources,
            history: plan.history,
        };
        self.parent = Some(plan);
        fd_startup::encode(&copied, &mut startup)?;
        self.io(MODULE, &mut startup, true)?;
        let mut ack = [0; 32];
        self.io(MODULE, &mut ack, false)?;
        check(fork_frames::ready(&ack, seq, child.pid))?;
        self.streams.child_ready(child.pid)?;
        self.io(
            MANAGER,
            &mut fork_frames::disposition(seq, child.pid as i64)?,
            true,
        )
    }
    #[inline(never)]
    fn replace(&mut self, raw: &[u8; 608]) -> Result<()> {
        check(!self.socket.committed)?;
        let mut startup = [0; 304];
        let (mut old, _) = exec_frames::request(
            raw,
            (self.id(MODULE)?, self.id(MANAGER)?.pid, self.peers[MODULE].generation),
            &mut startup,
        )?;
        let (write, read, window, context) = desktop_exec::request(raw[304..].try_into().unwrap())?;
        self.streams.validate_context(self.caller(MODULE), &old)?;
        let freeze = self.freeze(MODULE)?;
        let parent = self.parent.as_ref().ok_or(-9)?;
        let module_handle = self.handle(MODULE);
        let k = &mut self.kernel;
        let before = k.receipt(module_handle);
        check(before.0 >= 0 && before.2 == 0)?;
        old.generation = old.generation.checked_add(1).ok_or(-75)?;
        let next = old.generation;
        #[cfg(native_desktop_restart)]
        if self.restart.renewed { self.restart.step = ModuleStep::Stage; }
        let image = desktop_program::stage_visible(k, Role::Module)?;
        let replaced = desktop_exec::execute_image_context(
            image,
            &mut self.streams,
            parent,
            &mut old,
            write,
            read,
            freeze,
            Some((window, context)),
            &mut [0; 512],
            &mut startup,
            |_| Ok(()),
            |op| {
                #[cfg(native_desktop_restart)]
                if self.restart.renewed {
                    self.restart.step = match &op {
                        desktop_exec::Operation::Exec { .. } => ModuleStep::Exec,
                        desktop_exec::Operation::Receipt(_) => ModuleStep::Receipt,
                        desktop_exec::Operation::Publish { .. } => ModuleStep::Publish,
                    };
                }
                match op {
                    desktop_exec::Operation::Exec {
                        process,
                        token,
                        arguments,
                    } => k.exec_desktop_image(process, image, token, arguments),
                    desktop_exec::Operation::Receipt(process) => k.receipt(process),
                    desktop_exec::Operation::Publish { process, token } => {
                        (k.publish(process, token), 0, 0)
                    }
                }
            },
        );
        check(k.desktop_image(0x2300f, image, &[], 0) == 0 && replaced.is_ok())?;
        self.peers[MODULE].generation = next;
        self.socket.exec();
        #[cfg(native_desktop_restart)]
        if self.restart.renewed { self.restart.step = ModuleStep::Startup; }
        #[cfg(native_desktop_restart)]
        if self.restart.pending() { self.trace_restart(Event::ModuleExec, 0)?; }
        self.io(MODULE, &mut startup, true)?;
        #[cfg(native_desktop_restart)]
        if self.restart.renewed { self.restart.step = ModuleStep::Greeting; }
        #[cfg(native_desktop_restart)]
        if self.restart.pending() { self.trace_restart(Event::ModuleGreeting, 0)?; }
        self.ready(MODULE)?;
        #[cfg(native_desktop_restart)]
        if self.restart.renewed { self.restart.step = ModuleStep::Ready; }
        #[cfg(native_desktop_restart)]
        if self.restart.pending() { self.trace_restart(Event::ModuleReady, 0)?; }
        Ok(())
    }
    fn stream(&mut self, i: usize, raw: &[u8; 32], personal: Option<&[u8]>) -> Result<[u8; 32]> {
        // No output or request from the fixture may escape to the real peer.
        #[cfg(native_command_faults)]
        if i == GO_CLIENT && self.epoch == 1 {
            check(self.socket.current(i, self.peers[i].generation))?;
            let (case, peer) = &mut self.fault;
            if peer.finished() {
                *case += 1;
                check(*case < command_fault::CASES)?;
                *peer = command_fault::Fault::new(*case);
            }
            return peer.request(raw);
        }
        let op = word(raw, 0);
        if i == GO_CLIENT && op == 2 {
            let n = word(raw, 12) as usize;
            check(self.socket.current(i, self.peers[i].generation)
                && word(raw, 4) == 1 && word(raw, 8) == 0 && (1..=16).contains(&n)
                && raw[16+n..].iter().all(|b| *b == 0)
                && COMMAND_OUTPUT.get(self.output_at..self.output_at+n) == Some(&raw[16..16+n]))?;
            self.output_at += n;
            return Ok(status(n as i32));
        }
        if op == 0x534b {
            if word(raw, 4) == 18 {
                return Ok(if desktop_exec::personal_config() {
                    self.personal_reply(i, raw, personal)
                } else {
                    status(-13)
                });
            }
            if i >= X_SERVER {
                check(self.socket.current(i, self.peers[i].generation))?;
            }
            if word(raw, 4) == 10 {
                let selector = word(raw, 8) as usize;
                if i > MODULE || !(3..=6).contains(&selector) || raw[16..].iter().any(|b| *b != 0) {
                    return Ok(status(-13));
                }
                let caller = self.caller(i);
                let ready = self
                    .streams
                    .pipe_mut((selector - 3) / 2)?
                    .readiness(caller, word(raw, 12), (selector - 3) % 2)
                    .unwrap_or_else(|e| e);
                return Ok(status(ready));
            }
            let reply = self.socket.request(i, raw);
            #[cfg(native_desktop_restart)]
            if i == MODULE && self.restart.renewed && self.restart.pending()
                && word(raw, 4) == 3 && word(&reply, 0) == 0 && self.socket.listening(MODULE)
            {
                self.trace_restart(Event::Listener, 0)?;
            }
            if i == MODULE
                && word(raw, 4) == 16
                && word(&reply, 0) == 0
                && word(raw, 12) == 6
                && &raw[16..22] == b"/tmp/f"
            {
                self.module_unlinked = true;
            }
            return Ok(reply);
        }
        if i > MODULE {
            return Err(-13);
        }
        if op == 68 {
            check(i == MANAGER && raw[12..].iter().all(|b| *b == 0) && word(raw, 8) <= 1)?;
            // The only child must remain live until controlled retirement.
            let target = word(raw, 4) as i32;
            if self.parent.is_none() || target != -1 && target != self.id(MODULE)?.pid as i32 {
                return Ok(status(-10));
            }
            return if word(raw, 8) == 1 {
                Ok(status(0))
            } else {
                Err(-16)
            };
        }
        check(matches!(op, 1..=3 | 82))?;
        let caller = self.caller(i);
        let reply = match self.streams.request(caller, raw, |writing, bytes| {
            if writing {
                self.kernel.serial(true, bytes)
            } else {
                -13
            }
        }) {
            Outcome::Reply(reply) => reply,
            Outcome::Pending => status(-11),
        };
        // FvwmMFL may observe pipe EOF before FVWM publishes its exit.
        // Only a nonempty read of an authenticated pipe can witness EOF.
        if i == MODULE && op == 1 && word(raw, 8) >= 3 && word(raw, 12) != 0 && word(&reply, 0) == 0
        {
            self.module_eof = true;
        }
        if i == MANAGER && op == 3 && word(&reply, 0) == 0 {
            if let Some(plan) = self.parent.as_mut() {
                let index = word(raw, 8) as usize;
                if let Some(source) = plan.sources.get_mut(index) {
                    for binding in &mut plan.bindings {
                        if binding.kind != 0 && binding.selector as usize == index {
                            *binding = Binding::default();
                        }
                    }
                    *source = Source::default();
                }
            }
        }
        Ok(reply)
    }
    fn normal_exit(&self, i: usize) -> bool {
        match i {
            GO_CLIENT => self.output_at == COMMAND_OUTPUT.len(),
            TERMINAL_A | TERMINAL_B => true,
            MANAGER | MODULE => {
                self.socket.committed
                    && self.peers[GO_CLIENT].done
                    && self.peers[TERMINAL_A].generation != 0
                    && self.peers[TERMINAL_B].generation != 0
                    && (i == MANAGER || (self.module_eof && self.module_unlinked))
            }
            _ => false,
        }
    }
    fn exited(&mut self, i: usize, stopping: bool) -> Result<bool> {
        let p = self.peers[i];
        if p.done {
            return Ok(true);
        }
        let (code, _, kind) = self.kernel.ctl(0x20001, self.handle(i), 0);
        if code == 0 {
            return Ok(false);
        }
        let accepted = (stopping && kind == 3 && code == 144)
            || (kind == 1 && code == 1 && self.normal_exit(i));
        #[cfg(native_command_faults)]
        let accepted = if i == GO_CLIENT && self.epoch == 1 {
            // Status is encoded as exit + 1. The last read can expire
            // mid-frame. Only terminal process retirement can then close it.
            let (case, peer) = &self.fault;
            !stopping && kind == 1 && code == 2 && self.output_at == 0
                && *case + 1 == command_fault::CASES && (peer.finished() || peer.stalled())
        } else {
            accepted
        };
        #[cfg(native_interactive)]
        let accepted = accepted || ((stopping || i == SEAT) && code > 0 && (1..=3).contains(&kind));
        #[cfg(native_desktop_network)]
        let accepted = if i > SEAT && !stopping {
            desktop_network::normal(i, code, kind)
        } else { accepted };
        check(accepted)?;
        if i < SEAT {
            self.socket.retire(i);
        }
        if i <= MODULE {
            self.streams.confirmed_terminal(self.caller(i))?;
        }
        self.peers[i].done = true;
        #[cfg(native_interactive)]
        if i == SEAT && !stopping { return Err(-32); }
        Ok(true)
    }
    #[inline(never)]
    fn poll(&mut self, i: usize, empty: u64, work: &mut [u8; 4096],
        personal: Option<&[u8]>) -> Result<bool> {
        let p = self.peers[i];
        if p.generation == 0 || p.done {
            return Ok(false);
        }
        if self.exited(i, false)? {
            return Ok(true);
        }
        // Always check termination, even when the FIFO was empty. A write
        // after the snapshot changes the sequence used for compare-and-park.
        if i >= SEAT || empty & (1 << SLOTS[i]) != 0 {
            return Ok(false);
        }
        self.spend()?;
        let n = self.kernel.transfer(p.read, &mut work[..16], false);
        if n == -11 {
            return Ok(false);
        }
        if n == 0 {
            check(self.exited(i, false)?)?;
            return Ok(true);
        }
        check((1..=16).contains(&n))?;
        #[cfg(native_interactive)]
        self.begin_request()?;
        self.io(i, &mut work[n as usize..16], false)?;
        if i == MANAGER && fork_frames::header(&work[..16]) {
            self.io(i, &mut work[16..304], false)?;
            self.fork(work[..304].try_into().unwrap())?;
        } else if i == MODULE && exec_frames::header(&work[..16]) {
            self.io(i, &mut work[16..608], false)?;
            self.replace(work[..608].try_into().unwrap())?;
        } else {
            self.io(i, &mut work[16..32], false)?;
            #[cfg(native_desktop_restart)]
            if word(work, 0) == 0x5253 {
                let (wire, tail) = work.split_at_mut(1024);
                let raw = (&wire[..32]).try_into().unwrap();
                if let Some(mut out) = self.restart_request(i, raw, tail)? {
                    self.io(i, &mut out, true)?;
                }
                wire.fill(0);
                return Ok(true);
            }
            let mut out = self.stream(i, work[..32].try_into().unwrap(), personal)?;
            #[cfg(native_desktop_order)]
            self.restart.classify(work, &out);
            self.io(i, &mut out, true)?;
            if let Some(index) = [MANAGER, TERMINAL_A, TERMINAL_B]
                .iter()
                .position(|&role| role == i)
            {
                let flags = self.trace[index].reply(work, &out);
                // Keep manager pointer requests separate from both terminal lanes.
                self.events |= if index == 0 {
                    (flags & 0xff) | ((flags & 0x700) << 16)
                } else {
                    (flags & 0x7f) << (8 * index)
                };
            }
        }
        #[cfg(native_desktop_restart)]
        work[..1024].fill(0);
        #[cfg(not(native_desktop_restart))]
        work.fill(0);
        #[cfg(native_interactive)]
        self.complete_request()?;
        Ok(true)
    }
    fn settle(&mut self, roles: &[usize]) -> Result<()> {
        #[cfg(not(native_interactive))]
        let deadline = Deadline::after(self.observe()?.tick, 1500)?;
        for &i in roles {
            #[cfg(not(native_interactive))]
            deadline.check(self.kernel.observe_events())?;
            #[cfg(native_interactive)]
            if self.peers[i].generation == 0 { continue; }
            #[cfg(native_interactive)]
            self.checkpoint()?;
            if !self.exited(i, cfg!(native_interactive))? {
                check(self.kernel.ctl(0x20007, self.handle(i), 0).0 == 0)?;
                loop {
                    let seen = self.observe()?;
                    #[cfg(not(native_interactive))]
                    check(seen.tick < deadline.get())?;
                    if self.exited(i, true)? {
                        break;
                    }
                    #[cfg(not(native_interactive))]
                    self.park(seen.sequence, Some(deadline))?;
                    #[cfg(native_interactive)]
                    self.park(seen.sequence, None)?;
                }
            }
            if i < SEAT {
                let p = self.peers[i];
                let closed = [self.kernel.close(p.read), self.kernel.close(p.write)];
                check(closed == [0, 0])?;
            }
            check(self.kernel.ctl(0x20002, self.handle(i), 0).0 == 0)?;
            check(self.kernel.ctl(0x20001, self.handle(i), 0).0 == -9)?;
        }
        #[cfg(not(native_interactive))]
        deadline.check(self.kernel.observe_events())?;
        #[cfg(native_interactive)]
        self.checkpoint()?;
        Ok(())
    }
    #[cfg(native_interactive)]
    fn activate_if_ready(&mut self) -> Result<()> {
        if self.lifecycle.phase != interactive_lifecycle::Phase::Starting
            || self.lifecycle.pending()
            || self.peers[TERMINAL_A].generation == 0
            || self.peers[TERMINAL_B].generation == 0 { return Ok(()); }
        let ready = self.kernel.ctl(0x2801e, 0xa001, 4);
        check(ready.1 == 0 && ready.2 == 0 && (0..=70).contains(&ready.0))?;
        if ready.0 >= 12 {
            let now = self.now()?;
            self.lifecycle.active(now)?;
        }
        Ok(())
    }
    fn dispatch(&mut self, work: &mut [u8; 4096], personal: Option<&[u8]>) -> Result<bool> {
        #[cfg(native_interactive)]
        self.checkpoint()?;
        // The visible dispatch selector returns a slot mask instead of
        // ticks. Only the sequence may be passed to the ordinary park.
        #[cfg(native_desktop_order)]
        let resumed = self.restart.resumed.take();
        #[cfg(not(native_desktop_order))]
        let resumed = None;
        let snapshot = match resumed {
            Some(value) if self.left != 0 => value,
            Some(_) => return Err(-110),
            None => {
                self.spend()?;
                Observation::checked(self.kernel.ctl(0x2a000, 0xe002, 1))?
            }
        };
        let sequence = snapshot.sequence;
        let empty = snapshot.tick;
        let mut progress = false;
        for (i, slot) in SLOTS.into_iter().enumerate() {
            // A status sampled at resume is usable only with its own
            // empty FIFO bit. Never carry it over a park or confirmation.
            #[cfg(native_desktop_order)]
            if resumed.is_some() && self.restart.recapturing()
                && matches!(i, MANAGER | X_SERVER | TERMINAL_A | TERMINAL_B)
                && self.generation(i) == 1 && !self.peers[i].done
                && empty & (empty >> 16) & (1 << slot) != 0
            {
                continue;
            }
            self.polling = slot;
            #[cfg(native_desktop_order)]
            let before = { self.restart.kind = 4; self.left };
            let polled = self.poll(i, empty, work, personal);
            #[cfg(native_desktop_order)]
            self.restart.charge(i, before - self.left);
            match polled {
                #[cfg(native_command_faults)]
                Err(-32 | -5) if i == GO_CLIENT && self.epoch == 1 && self.fault.1.stalled() => {
                    // Require the terminal receipt now, never retry the frame.
                    check(self.exited(i, false)?)?;
                    progress = true;
                }
                result => progress |= result?,
            }
            // Quit closes the display before the manager exits. Once its
            // clean exit is confirmed, retire the masters without waiting
            // for shell input. The serial owner reaps both slave sessions
            // before acknowledging the desktop command.
            if i == MANAGER && self.peers[i].done {
                #[cfg(native_desktop_restart)]
                {
                    check(!self.restart.pending())?;
                    #[cfg(native_desktop_order)]
                    self.report_costs(true)?;
                }
                self.polling = 0;
                return Ok(true);
            }
        }
        self.polling = 0;
        #[cfg(native_desktop_restart)]
        {
            progress |= self.drive_restart()?;
            #[cfg(native_desktop_order)]
            self.report_costs(false)?;
        }
        self.streams.retire_idle([false; 4]);
        if self.socket.committed
            && self.socket.listening(MODULE)
            && self.peers[GO_CLIENT].generation == 0
        {
            // Finish all reads before either master can start a shell.
            for i in [GO_CLIENT, TERMINAL_A, TERMINAL_B] {
                self.launch(i)?;
            }
            #[cfg(native_desktop_network)]
            self.launch_network()?;
            for i in [GO_CLIENT, TERMINAL_A, TERMINAL_B] {
                self.greet(i)?;
            }
            progress = true;
        }
        #[cfg(native_interactive)]
        self.activate_if_ready()?;
        if self.peers[GO_CLIENT].done && self.peers[TERMINAL_A].done && self.peers[TERMINAL_B].done
        {
            return Ok(true);
        }
        if progress {
            // A reply wakes a producer but does not switch to it. Rescanning
            // immediately spends a full empty sweep before that peer can run.
            self.spend()?;
            let events = core::mem::take(&mut self.events);
            let report = (u64::from(self.left) << 32) | events;
            #[cfg(native_desktop_order)]
            {
                // The one paid yield returns the next snapshot on resume.
                // Consume it once, never across park or another sweep.
                self.restart.resumed = Some(Observation::checked(
                    self.kernel.ctl(0x1fffe, 0x5832, report))?);
            }
            #[cfg(not(native_desktop_order))]
            check(self.kernel.ctl(0x1fffe, 0x5831, report).0 == 0)?;
        } else {
            self.park(sequence, None)?;
        }
        Ok(false)
    }
    #[cfg(not(native_interactive))]
    fn session_inner(&mut self, work: &mut [u8; 4096],
        personal: Option<&[u8]>) -> Result<(i64, u64, u64)> {
        self.launch(MANAGER)?;
        self.launch(SEAT)?;
        self.launch(X_SERVER)?;
        self.greet(X_SERVER)?;
        while !self.socket.listening(X_SERVER) {
            let seen = self.observe()?;
            if !self.poll(X_SERVER, 0, work, personal)? {
                self.park(seen.sequence, None)?;
            }
        }
        // The probe removes the real reader. It must still exercise the
        // ordinary greeting and prove the manager's terminal status.
        #[cfg(native_desktop_manager_loss)]
        {
            check(self.kernel.ctl(0x20001, handle_at(MANAGER, self.epoch), 0).0 == 0)?;
            check(self.kernel.ctl(0x20007, handle_at(MANAGER, self.epoch), 0).0 == 0)?;
        }
        match self.greet(MANAGER) {
            Err(-32) => {
                check(self.exited(MANAGER, true)?)?;
                self.settle(&[MANAGER, SEAT, X_SERVER])?;
                return Ok(self.kernel.ctl(0x28018, 0xa001, 1));
            }
            Ok(()) if !cfg!(native_desktop_manager_loss) => {
                loop {
                    match self.dispatch(work, personal) {
                        Ok(true) => break,
                        Ok(false) => {}
                        #[cfg(native_desktop_restart)]
                        Err(code) if self.restart.pending() => {
                            let _ = self.trace_restart(Event::Failed, code);
                            self.report_restart(code);
                            return self.fail_restart();
                        }
                        Err(code) => return Err(code),
                    }
                }
                self.settle(&[
                    GO_CLIENT, TERMINAL_A, TERMINAL_B, MANAGER, MODULE, SEAT, X_SERVER,
                ])?;
                return Ok(self.kernel.ctl(0x28018, 0xa001, 0));
            }
            Ok(()) => return Err(-5),
            Err(code) => return Err(code),
        }
    }
    #[cfg(native_interactive)]
    fn session_inner(&mut self, work: &mut [u8; 4096],
        personal: Option<&[u8]>) -> Result<(i64, u64, u64)> {
        let now = self.now()?;
        self.lifecycle.start(now)?;
        self.left = 1_000_000;
        let result: Result<()> = (|| {
            self.launch(MANAGER)?;
            self.launch(SEAT)?;
            self.launch(X_SERVER)?;
            self.greet(X_SERVER)?;
            while !self.socket.listening(X_SERVER) {
                let seen = self.observe()?;
                if !self.poll(X_SERVER, 0, work, personal)? { self.park(seen.sequence, None)?; }
            }
            self.greet(MANAGER)?;
            while !self.dispatch(work, personal)? {}
            Ok(())
        })();
        // No interrupted frame is retried. Child exit closes it before reuse.
        let now = self.now()?;
        self.lifecycle.stop(now)?;
        self.left = 1_000_000;
        work.fill(0);
        let reason = match result { Ok(()) => 1, Err(-125) => 2, Err(_) => 3 };
        check(self.kernel.ctl(0x2801e, 0xa001, reason) == (0, 0, 0))?;
        // Give pending producers a turn after withdrawing input. Reaping below
        // accepts completed exits before enforcing stop on remaining workers.
        check(self.kernel.ctl(0x1fffe, 0x5831, u64::from(self.left) << 32).0 == 0)?;
        #[cfg(native_desktop_network)]
        let interrupted = self.network_interrupted();
        #[cfg(native_desktop_network)]
        self.settle(&[desktop_network::CLIENT, desktop_network::PROTOCOL, desktop_network::DRIVER])?;
        self.settle(&[GO_CLIENT, TERMINAL_A, TERMINAL_B, MANAGER, MODULE, SEAT, X_SERVER])?;
        self.checkpoint()?;
        // The kernel checks the matching complete or partial generation set.
        let status = if result.is_err() && reason != 2 { 1 } else { 0 };
        #[cfg(native_desktop_network)]
        let status = if interrupted { 1 } else { status };
        Ok(self.kernel.ctl(0x28018, 0xa001, status))
    }
    fn session(&mut self, work: &mut [u8; 4096]) -> Result<(i64, u64, u64)> {
        // The snapshot lives only in this session's stack frame. It never
        // enlarges the ABI31 Runtime region or aliases ordinary IO scratch.
        let mut page = [0; 4096];
        let result = (|| {
            let personal = if desktop_exec::personal_config() {
                let count = self.read_personal_page(&mut page)?;
                Some(&page[1..count])
            } else { None };
            self.session_inner(work, personal)
        })();
        page.fill(0);
        work.fill(0);
        result
    }
    pub fn run(&mut self, work: &mut [u8; 4096]) -> Result<()> {
        loop {
            let response = self.session(work)?;
            self.restart(response, work)?;
        }
    }
}

#[cfg(test)]
mod scheduling {
    use super::*;
    use owner_control::Status;

    // One complete socket request per turn. The producer cannot refill
    // its request channel until the supervisor yields or parks.
    #[derive(Clone)]
    struct Client {
        ready: usize,
        empty: u64,
        replies: usize,
        yields: usize,
        parks: usize,
        manager: Status,
        command: Status,
        personal_page: std::vec::Vec<u8>,
        personal_count: i64,
        personal_reads: usize,
        #[cfg(native_interactive)]
        now: u64,
        #[cfg(native_interactive)]
        escape: i64,
        #[cfg(native_interactive)]
        serial: i64,
        #[cfg(native_interactive)]
        escape_on_park: bool,
        #[cfg(native_interactive)]
        park_result: i64,
        #[cfg(native_interactive)]
        prompt: i64,
        #[cfg(native_interactive)]
        seat: Status,
        #[cfg(native_interactive)]
        created: usize,
        #[cfg(native_interactive)]
        fail_pair: bool,
        #[cfg(native_interactive)]
        closed: std::vec::Vec<u64>,
    }
    impl af07_transport::Kernel for Client {
        fn transfer(&mut self, _: u64, bytes: &mut [u8], writing: bool) -> i64 {
            if writing {
                self.replies += bytes.len();
            } else if self.ready == 0 {
                return -11;
            } else {
                bytes.fill(0);
                if self.ready == 32 {
                    bytes[..4].copy_from_slice(&0x534bu32.to_le_bytes());
                    bytes[4..8].copy_from_slice(&9u32.to_le_bytes());
                }
                self.ready -= bytes.len();
            }
            bytes.len() as i64
        }
        fn wait(&mut self, _: u64) -> i64 {
            unreachable!()
        }
        fn close(&mut self, endpoint: u64) -> i64 {
            #[cfg(native_interactive)]
            { self.closed.push(endpoint); return 0; }
            #[cfg(not(native_interactive))]
            { let _ = endpoint; unreachable!() }
        }
    }
    impl Control for Client {
        fn visible_page(&mut self, role: u64, offset: u64, out: &mut [u8; 4096]) -> i64 {
            let selector = if cfg!(all(native_desktop_network, native_desktop_personal)) { 10 } else { 7 };
            assert_eq!((role, offset), (selector, 0));
            self.personal_reads += 1;
            out[..self.personal_page.len()].copy_from_slice(&self.personal_page);
            self.personal_count
        }
        fn ctl(&mut self, op: u64, target: u64, arg: u64) -> Status {
            match op {
                #[cfg(native_interactive)]
                0x2800f => (self.now as i64, 0, 0),
                #[cfg(native_interactive)]
                0x2801e if arg == 4 => (self.prompt, 0, 0),
                #[cfg(native_interactive)]
                0x2801e => (self.escape, 0, 0),
                #[cfg(native_interactive)]
                0x2801d => { let byte = self.serial; self.serial = -11; (byte, 0, 0) },
                #[cfg(all(native_interactive, native_interactive_rescue_probe))]
                0x2801f => (0, 0, 0),
                #[cfg(native_interactive)]
                0x20001 if target == handle(SEAT) => self.seat,
                #[cfg(native_interactive)]
                0x24000 => {
                    self.created += 1;
                    if self.fail_pair && self.created == 2 { (-28, 0, 0) }
                    else { (self.created as i64 * 2 + 1, self.created as u64 * 2 + 2, 0) }
                },
                0x20001 if target == handle(MANAGER) => self.manager,
                0x20001 if target == handle(GO_CLIENT) => self.command,
                0x20001 => (0, 1, 0),
                0x2a000 if arg == 1 => (0, 17, self.empty),
                0x2a000 => (0, 17, 2),
                0x1fffe => {
                    assert_eq!(self.ready, 0);
                    self.yields += 1;
                    self.ready = 32;
                    if target == 0x5832 { (0, 17, self.empty) } else { (0, 0, 0) }
                }
                _ => unreachable!(),
            }
        }
        fn park_events(&mut self, seq: u64, deadline: Option<Deadline>) -> Status {
            assert_eq!(seq, 17);
            #[cfg(not(native_interactive))]
            assert!(deadline.is_none());
            #[cfg(native_interactive)]
            {
                assert_eq!(deadline.unwrap().get(), 3);
                self.now += 10_000_000;
                if self.escape_on_park { self.escape = 1; }
            }
            self.parks += 1;
            self.ready = 32;
            #[cfg(native_interactive)]
            return (self.park_result, 0, 0);
            #[cfg(not(native_interactive))]
            (0, 0, 0)
        }
        fn engine(&mut self, _: u64, _: u64) -> i64 {
            unreachable!()
        }
        fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 {
            unreachable!()
        }
        fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
            unreachable!()
        }
        fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 {
            unreachable!()
        }
        fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 {
            unreachable!()
        }
        fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
            unreachable!()
        }
        fn receipt(&mut self, _: u64) -> Status {
            unreachable!()
        }
        fn publish(&mut self, _: u64, _: u64) -> i64 {
            unreachable!()
        }
    }
    fn session() -> Runtime<Client> {
        let mut owner = Runtime::new(Client {
            ready: 32,
            empty: 0,
            replies: 0,
            yields: 0,
            parks: 0,
            manager: (0, 1, 0),
            command: (0, 1, 0),
            personal_page: std::vec::Vec::new(),
            personal_count: -38,
            personal_reads: 0,
            #[cfg(native_interactive)]
            now: 0,
            #[cfg(native_interactive)]
            escape: 0,
            #[cfg(native_interactive)]
            serial: -11,
            #[cfg(native_interactive)]
            escape_on_park: false,
            #[cfg(native_interactive)]
            park_result: 0,
            #[cfg(native_interactive)]
            prompt: 0,
            #[cfg(native_interactive)]
            seat: (0, 1, 0),
            #[cfg(native_interactive)]
            created: 0,
            #[cfg(native_interactive)]
            fail_pair: false,
            #[cfg(native_interactive)]
            closed: std::vec::Vec::new(),
        })
        .unwrap();
        owner.install(X_SERVER, [1, 2, 3, 4]);
        owner.socket.admit(X_SERVER, 1).unwrap();
        owner
    }
    fn personal_request(offset: u32) -> [u8; 32] {
        let mut request = [0; 32];
        for (i, value) in [0x534b, 18, offset, 16].into_iter().enumerate() {
            request[i * 4..i * 4 + 4].copy_from_slice(&value.to_le_bytes());
        }
        request
    }
    #[test]
    fn personal_snapshot_is_bounded_and_only_the_current_manager_reads_it() {
        let mut owner = session();
        owner.install(MANAGER, [7, 8, 9, 10]);
        owner.kernel.personal_page = [std::vec![1], (0..4095).map(|n| b'a' + (n % 26) as u8).collect()].concat();
        owner.kernel.personal_count = 4096;
        let mut page = [0xaa; 4096];
        let length = owner.read_personal_page(&mut page).unwrap();
        let personal = Some(&page[1..length]);
        assert_eq!(owner.kernel.personal_reads, 1);
        for offset in (0..4095).step_by(16) {
            let reply = owner.personal_reply(MANAGER, &personal_request(offset), personal);
            let count = (4095 - offset).min(16) as usize;
            assert_eq!(word(&reply, 0), count as u32);
            assert!(reply[4..16].iter().all(|&b| b == 0));
            assert_eq!(&reply[16..16 + count], &page[1 + offset as usize..1 + offset as usize + count]);
            assert!(reply[16 + count..].iter().all(|&b| b == 0));
        }
        assert_eq!(owner.personal_reply(MANAGER, &personal_request(4095), personal), [0; 32]);
        assert_eq!(owner.personal_reply(MANAGER, &personal_request(4096), personal), status(-22));
        for i in 1..=8 {
            assert_eq!(owner.personal_reply(i, &personal_request(0), personal), status(-13));
        }
        owner.peers[MANAGER].done = true;
        assert_eq!(owner.personal_reply(MANAGER, &personal_request(0), personal), status(-13));
        owner.peers[MANAGER].done = false;
        owner.peers[MANAGER].generation = 0;
        assert_eq!(owner.personal_reply(MANAGER, &personal_request(0), personal), status(-13));
        page.fill(0);
    }
    #[test]
    fn personal_snapshot_refuses_bad_page_frames_and_clears_all_scratch() {
        for (page, count, error) in [
            (std::vec![1], 0, -5), (std::vec![1], 4097, -5),
            (std::vec![1], -13, -13), (std::vec![0], 1, -5),
            (std::vec![1, 42], 1, -5),
            (std::vec![1, b'a', 0, b'b'], 4, -5),
        ] {
            let mut owner = session();
            owner.kernel.personal_page = page;
            owner.kernel.personal_count = count;
            let mut work = [0xaa; 4096];
            assert_eq!(owner.read_personal_page(&mut work), Err(error));
            assert_eq!(work, [0; 4096]);
        }
    }
    #[test]
    fn personal_rpc_rejects_malformed_requests_and_empty_snapshot_has_exact_eof() {
        let mut owner = session();
        owner.install(MANAGER, [7, 8, 9, 10]);
        owner.kernel.personal_page = std::vec![1];
        owner.kernel.personal_count = 1;
        let mut page = [0; 4096];
        let count = owner.read_personal_page(&mut page).unwrap();
        let personal = Some(&page[1..count]);
        let request = personal_request(0);
        assert_eq!(owner.personal_reply(MANAGER, &request, personal), [0; 32]);
        for at in [0, 4, 12, 16, 31] {
            let mut bad = request;
            bad[at] ^= 1;
            assert_eq!(owner.personal_reply(MANAGER, &bad, personal), status(-22));
        }
        assert_eq!(owner.personal_reply(MANAGER, &personal_request(u32::MAX), personal), status(-22));
        for i in 0..7 {
            let reply = owner.stream(i, &request, personal).unwrap();
            assert_eq!(reply, if i == MANAGER && desktop_exec::personal_config() {
                [0; 32]
            } else { status(-13) });
        }
        for peer in &mut owner.peers { peer.done = true; }
        owner.restart((2, 0, 0), &mut [0; 4096]).unwrap();
        owner.install(MANAGER, [7, 8, 9, 10]);
        assert_eq!(owner.personal_reply(MANAGER, &request, None), status(-13));
        assert_eq!(owner.stream(MANAGER, &request, None), Ok(status(-13)));
        page.fill(0);
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_failed_staging_and_second_pair_refusal_close_unlaunched_ends() {
        let mut owner = session();
        assert_eq!(owner.launch(GO_CLIENT), Err(-38));
        assert_eq!(owner.kernel.closed, [3, 4, 5, 6]);
        assert_eq!(owner.peers[GO_CLIENT].generation, 0);
        let mut refused = session();
        refused.kernel.fail_pair = true;
        assert_eq!(refused.pair(), Err(-28));
        assert_eq!(refused.kernel.closed, [3, 4]);
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_seat_death_records_terminal_then_stops_active_dispatch() {
        for terminal in [(1, 1, 1), (135, 1, 2), (144, 1, 3)] {
            let mut owner = session();
            owner.lifecycle.start(0).unwrap();
            owner.lifecycle.active(0).unwrap();
            owner.peers[SEAT].generation = 1;
            owner.kernel.empty = u64::MAX;
            owner.kernel.seat = terminal;
            assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-32));
            assert!(owner.peers[SEAT].done);
            assert_eq!(owner.exited(SEAT, true), Ok(true));
            assert_eq!(owner.kernel.yields, 0);
            assert_eq!(owner.kernel.parks, 0);
        }
        let mut stopped = session();
        stopped.peers[SEAT].generation = 1;
        stopped.kernel.seat = (144, 1, 3);
        assert_eq!(stopped.exited(SEAT, true), Ok(true));
        assert!(stopped.peers[SEAT].done);
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_startup_covers_both_prompts_and_preserves_partial_deadline() {
        let mut owner = session();
        owner.lifecycle.start(0).unwrap();
        owner.kernel.prompt = 12;
        owner.activate_if_ready().unwrap();
        assert!(owner.lifecycle.phase == interactive_lifecycle::Phase::Starting);
        owner.peers[TERMINAL_A].generation = 1;
        owner.peers[TERMINAL_B].generation = 1;
        owner.kernel.prompt = 11;
        owner.activate_if_ready().unwrap();
        assert!(owner.lifecycle.phase == interactive_lifecycle::Phase::Starting);
        owner.begin_request().unwrap();
        owner.kernel.prompt = 12;
        owner.activate_if_ready().unwrap();
        assert!(owner.lifecycle.pending());
        assert!(owner.lifecycle.phase == interactive_lifecycle::Phase::Starting);
        owner.complete_request().unwrap();
        owner.activate_if_ready().unwrap();
        assert!(owner.lifecycle.phase == interactive_lifecycle::Phase::Active);
        let mut late = session();
        late.lifecycle.start(0).unwrap();
        late.peers[TERMINAL_A].generation = 1;
        late.peers[TERMINAL_B].generation = 1;
        late.kernel.now = 120_000_000_000;
        late.kernel.prompt = 12;
        assert_eq!(late.activate_if_ready(), Err(-110));
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_idle_outlives_180s_and_preserves_operation_fuel() {
        let mut owner = session();
        owner.lifecycle.start(0).unwrap();
        owner.lifecycle.active(0).unwrap();
        owner.kernel.empty = u64::MAX;
        owner.kernel.ready = 0;
        owner.left = 23;
        for _ in 0..18_001 { assert_eq!(owner.dispatch(&mut [0; 4096], None), Ok(false)); }
        assert!(owner.kernel.now > 180_000_000_000);
        assert_eq!(owner.left, 23);
        owner.begin_request().unwrap();
        assert_eq!(owner.left, 65_536);
        owner.left = 1;
        owner.spend().unwrap();
        assert_eq!(owner.spend(), Err(-110));
        assert_eq!(owner.left, 0);
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_escape_and_serial_rescue_interrupt_partial_request() {
        let mut owner = session();
        owner.lifecycle.start(0).unwrap();
        owner.lifecycle.active(0).unwrap();
        owner.begin_request().unwrap();
        owner.kernel.escape = 1;
        assert_eq!(owner.io(X_SERVER, &mut [0; 32], false), Err(-125));
        owner.kernel.escape = 0;
        owner.kernel.serial = 0x1d;
        assert_eq!(owner.io(X_SERVER, &mut [0; 32], false), Err(-125));
        assert_eq!(owner.kernel.serial, -11);
        owner.kernel.serial = b'x' as i64;
        owner.checkpoint().unwrap();
        assert_eq!(owner.kernel.serial, -11);
        owner.kernel.now = 60_000_000_000;
        assert_eq!(owner.checkpoint(), Err(-110));
        owner.lifecycle.stop(owner.kernel.now).unwrap();
        owner.kernel.escape = 1;
        owner.checkpoint().unwrap();
        owner.kernel.now += 30_000_000_000;
        assert_eq!(owner.checkpoint(), Err(-110));
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_half_frame_escape_wakes_at_tick_timeout_without_a_reply() {
        let mut owner = session();
        owner.lifecycle.start(0).unwrap();
        owner.lifecycle.active(0).unwrap();
        owner.kernel.ready = 16;
        owner.kernel.escape_on_park = true;
        owner.kernel.park_result = -110;
        assert_eq!(owner.io(X_SERVER, &mut [0; 32], false), Err(-125));
        assert_eq!(owner.kernel.parks, 1);
        assert_eq!(owner.kernel.replies, 0);
        owner.kernel.escape = 0;
        owner.kernel.escape_on_park = false;
        assert_eq!(owner.park(17, None), Ok(()));
    }
    #[cfg(native_interactive)]
    #[test]
    fn interactive_dripping_request_does_not_rearm_and_completed_one_does() {
        let mut owner = session();
        owner.lifecycle.start(0).unwrap();
        owner.lifecycle.active(0).unwrap();
        owner.begin_request().unwrap();
        owner.left = 5;
        owner.kernel.now = 59_000_000_000;
        owner.begin_request().unwrap();
        assert_eq!(owner.left, 5);
        owner.complete_request().unwrap();
        owner.begin_request().unwrap();
        assert_eq!(owner.left, 65_536);
        owner.kernel.now = 118_000_000_000;
        owner.checkpoint().unwrap();
        owner.kernel.now = 119_000_000_000;
        assert_eq!(owner.checkpoint(), Err(-110));
    }
    #[cfg(native_command_faults)]
    #[test]
    fn command_fault_requires_terminal_receipt_after_final_read() {
        let mut owner = session();
        owner.install(GO_CLIENT, [5, 6, 7, 8]);
        owner.socket.admit(GO_CLIENT, 5).unwrap();
        owner.kernel.command = (2, 1, 1);
        assert_eq!(owner.exited(GO_CLIENT, false), Err(-5));
        let mut stdout = [0; 32];
        stdout[0] = 2;
        stdout[4] = 1;
        stdout[12] = 1;
        stdout[16] = b'{';
        assert!(owner.stream(GO_CLIENT, &stdout, None).is_err());
        assert_eq!(owner.output_at, 0);
        owner.fault = (4, command_fault::tests::pending_timeout());
        for bad in [(1, 1, 1), (144, 1, 3), (75, 1, 1)] {
            owner.kernel.command = bad;
            assert_eq!(owner.exited(GO_CLIENT, false), Err(-5));
            assert!(owner.socket.current(GO_CLIENT, 5));
        }
        owner.kernel.command = (2, 1, 1);
        assert_eq!(owner.exited(GO_CLIENT, false), Ok(true));
        assert!(!owner.socket.current(GO_CLIENT, 5));
    }
    #[test]
    fn command_output_is_private_exact_and_complete() {
        let mut owner = session();
        owner.epoch = 2;
        owner.install(GO_CLIENT, [5, 6, 7, 8]);
        owner.socket.admit(GO_CLIENT, 5).unwrap();
        let mut raw = [0; 32];
        raw[0] = 2;
        raw[4] = 1;
        raw[12] = 1;
        assert!(owner.stream(GO_CLIENT, &raw, None).is_err());
        raw[16] = b'{';
        assert!(owner.stream(X_SERVER, &raw, None).is_err());
        assert!(!owner.normal_exit(GO_CLIENT));
        for chunk in COMMAND_OUTPUT.chunks(16) {
            raw[12] = chunk.len() as u8;
            raw[16..].fill(0);
            raw[16..16 + chunk.len()].copy_from_slice(chunk);
            assert_eq!(owner.stream(GO_CLIENT, &raw, None), Ok(status(chunk.len() as i32)));
        }
        assert!(owner.normal_exit(GO_CLIENT));
        assert!(owner.stream(GO_CLIENT, &raw, None).is_err());
    }
    #[cfg(native_desktop_network)]
    #[test]
    fn interactive_network_requires_live_receipts_before_withdrawal() {
        let mut owner = session();
        for i in desktop_network::DRIVER..=desktop_network::CLIENT {
            assert!(owner.network_interrupted());
            owner.peers[i].done = true;
        }
        assert!(!owner.network_interrupted());
        owner.epoch = 2;
        owner.peers[desktop_network::CLIENT].done = false;
        assert!(!owner.network_interrupted());
    }
    #[test]
    fn restart_requires_clean_resume_and_preserves_budget() {
        let mut owner = session();
        let mut work = [0xa5; 4096];
        let left = owner.left;
        assert_eq!(owner.restart((2, 0, 0), &mut work), Err(-5));
        assert_eq!(owner.epoch, 1);
        for peer in &mut owner.peers { peer.done = true; }
        for rejected in [(0, 0, 0), (1, 0, 0), (2, 1, 0), (2, 0, 1), (-32, 0, 0)] {
            assert_eq!(owner.restart(rejected, &mut work), Err(-5));
            assert_eq!(owner.epoch, 1);
            assert_eq!(work, [0xa5; 4096]);
        }
        owner.left = 123;
        owner.module_eof = true;
        owner.module_unlinked = true;
        owner.restart((2, 0, 0), &mut work).unwrap();
        assert_eq!(owner.left, 123);
        assert!(owner.left < left);
        assert_eq!(owner.epoch, 2);
        assert_eq!(owner.id(MANAGER).unwrap().pid, 16);
        assert_eq!(owner.id(MODULE).unwrap().pid, 17);
        assert_eq!(owner.handle(TERMINAL_B), 0xb0000208);
        assert_ne!(owner.handle(MANAGER), handle(MANAGER));
        assert!(owner.peers.iter().all(|p| !p.done && p.generation == 0));
        assert!(!owner.module_eof && !owner.module_unlinked);
        assert_eq!(work, [0; 4096]);
        assert_eq!(owner.restart((2, 0, 0), &mut work), Err(-5));
    }
    #[test]
    fn quit_requires_an_established_session_and_module_cleanup_is_not_quit() {
        let mut owner = session();
        assert!(!owner.normal_exit(MANAGER));
        owner.socket.committed = true;
        owner.peers[TERMINAL_A].generation = 1;
        owner.peers[TERMINAL_B].generation = 1;
        assert!(!owner.normal_exit(MANAGER));
        owner.peers[GO_CLIENT].done = true;
        assert!(owner.normal_exit(MANAGER));
        assert!(!owner.normal_exit(MODULE));
        owner.module_eof = true;
        assert!(!owner.normal_exit(MODULE));
        owner.module_unlinked = true;
        assert!(owner.normal_exit(MODULE));
        assert!(!owner.normal_exit(SEAT));
        assert!(!owner.normal_exit(X_SERVER));
        owner.peers[TERMINAL_A].generation = 0;
        assert!(!owner.normal_exit(MANAGER));
        assert!(!owner.normal_exit(MODULE));
    }
    #[test]
    fn only_clean_manager_exit_ends_dispatch_with_two_open_terminals() {
        let mut owner = session();
        owner.install(MANAGER, [5, 6, 7, 8]);
        owner.socket.committed = true;
        owner.peers[GO_CLIENT].done = true;
        owner.peers[TERMINAL_A].generation = 1;
        owner.peers[TERMINAL_B].generation = 1;
        for rejected in [(2, 1, 1), (144, 1, 3), (1, 1, 2)] {
            owner.kernel.manager = rejected;
            assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-5));
        }
        owner.kernel.manager = (1, 1, 1);
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Ok(true));
        assert!(owner.peers[MANAGER].done);
        assert!(!owner.peers[TERMINAL_A].done && !owner.peers[TERMINAL_B].done);
        assert_eq!(owner.kernel.replies, 0);
    }
    #[test]
    fn idle_readers_cost_no_probes_and_park_on_the_original_sequence() {
        let mut owner = session();
        owner.install(MANAGER, [5, 6, 7, 8]);
        owner.kernel.ready = 0;
        owner.kernel.empty = (1 << 1) | (1 << 3);
        owner.left = 2; // One observation, one compare-and-park.
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Ok(false));
        assert_eq!(owner.kernel.parks, 1);
        assert_eq!(owner.left, 0);
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-110));
    }
    #[test]
    fn idle_manager_does_not_mask_an_x_request_or_a_bad_exit() {
        let mut owner = session();
        owner.install(MANAGER, [5, 6, 7, 8]);
        owner.kernel.empty = 1 << 1;
        owner.left = 7;
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Ok(false));
        assert_eq!(owner.kernel.replies, 32);
        assert_eq!(owner.left, 1);
        owner.kernel.manager = (2, 1, 1);
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-5));
        assert_eq!(owner.left, u32::from(cfg!(native_desktop_order)));
    }
    #[cfg(native_desktop_order)]
    #[test]
    fn resumed_empty_hint_is_consumed_once_before_park() {
        let mut owner = session();
        owner.restart.resumed = Some(Observation { sequence: 17, tick: 1 << 3 });
        owner.left = 7;
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Ok(false));
        assert_eq!((owner.kernel.parks, owner.kernel.replies, owner.left), (1, 0, 6));
        assert!(owner.restart.resumed.is_none());
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Ok(false));
        assert_eq!((owner.kernel.yields, owner.kernel.replies, owner.left), (1, 32, 0));
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-110));
    }

    #[test]
    fn busy_replies_do_not_require_empty_scans_before_the_producer_runs() {
        let mut owner = session();
        owner.left = if cfg!(native_desktop_order) { 51 } else { 60 };
        for _ in 0..10 {
            assert!(!owner.dispatch(&mut [0; 4096], None).unwrap());
        }
        assert_eq!(owner.kernel.replies, 320);
        assert_eq!(owner.kernel.yields, 10);
        assert_eq!(owner.kernel.parks, 0);
        assert_eq!(owner.left, 0);
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-110));
    }
    #[test]
    fn incomplete_request_retains_the_failing_slot_and_never_replies() {
        let mut owner = session();
        owner.left = 2;
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-110));
        assert_eq!(owner.fault_context(), (0, 3));
        assert_eq!(owner.kernel.replies, 0);
        assert_eq!(owner.kernel.yields, 0);
    }
    #[test]
    fn idle_parks_against_pre_scan_sequence_and_exhaustion_stays_terminal() {
        let mut owner = session();
        owner.kernel.ready = 0;
        owner.left = 3;
        assert!(!owner.dispatch(&mut [0; 4096], None).unwrap());
        assert_eq!(owner.kernel.parks, 1);
        assert_eq!(owner.kernel.yields, 0);
        assert_eq!(owner.dispatch(&mut [0; 4096], None), Err(-110));
    }
}
