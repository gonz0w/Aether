// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! Owned candidate stream state. Actual native grants/close observations external.
use fd_startup::{ForkStreams, PEER_COUNT, PIPE_COUNT, Plan, SOURCE_COUNT, Source};
#[path = "fork_pipe.rs"]
mod pipe;
#[cfg(all(native_development, native_package_import))]
pub mod workstation_terminal;
pub use pipe::{Caller, Outcome, SessionPipe};
/// The owner's actual cores and live parent console records, not a mirror of
/// another dispatcher. All mutation/access must remain inside Owner admission.
pub struct State {
    console: [Option<Source>; 3],
    pipes: [SessionPipe; PIPE_COUNT],
    console_held: [[bool; 3]; PEER_COUNT],
    peers: [Option<u32>; PEER_COUNT],
    ready: [bool; PEER_COUNT],
    #[cfg(native_package_hash)]
    factory_held: [bool; PEER_COUNT],
    #[cfg(native_package_hash)]
    seen_history: [[u8; PIPE_COUNT]; PEER_COUNT],
}
impl State {
    /// Sources must come from actual owned console endpoints, never client text.
    /// Pipe cores are moved in, not copied from another live dispatcher.
    pub fn new(
        console: [Option<Source>; 3],
        pipes: [SessionPipe; PIPE_COUNT],
    ) -> Result<Self, i32> {
        let held = Self::validate_console(&console)?;
        Ok(Self {
            console,
            pipes,
            console_held: core::array::from_fn(|i| if i == 0 { held } else { [false; 3] }),
            peers: core::array::from_fn(|i| if i == 0 { Some(0) } else { None }),
            ready: core::array::from_fn(|i| i == 0),
            #[cfg(native_package_hash)]
            factory_held: core::array::from_fn(|i| i == 0),
            #[cfg(native_package_hash)]
            seen_history: [[0; PIPE_COUNT]; PEER_COUNT],
        })
    }

    fn validate_console(console: &[Option<Source>; 3]) -> Result<[bool; 3], i32> {
        for (i, source) in console.iter().enumerate() {
            if let Some(s) = source
                && (s.reference == 0
                    || s.selector != i as u32
                    || s.rights != if i == 0 { 1 } else { 2 }
                    || s.bound != 16
                    || console[..i]
                        .iter()
                        .flatten()
                        .any(|old| old.reference == s.reference))
            {
                return Err(-22);
            }
        }
        Ok(console.map(|s| s.is_some()))
    }

    /// Initialize fresh stream state without copying the whole pipe array.
    ///
    /// # Safety
    /// `slot` must be exclusive, aligned, and writable for one uninitialized State.
    #[cfg(native_package_import)]
    pub unsafe fn initialize_at(slot: *mut Self, console: [Option<Source>; 3]) -> Result<(), i32> {
        use core::ptr::addr_of_mut;
        let held = Self::validate_console(&console)?;
        // SAFETY: the caller owns the uninitialized slot. Each raw projection
        // initializes its field without forming a reference to partial state.
        unsafe {
            addr_of_mut!((*slot).console).write(console);
            let pipes = addr_of_mut!((*slot).pipes).cast::<SessionPipe>();
            for i in 0..PIPE_COUNT {
                pipes.add(i).write(SessionPipe::new());
            }
            addr_of_mut!((*slot).console_held).write(core::array::from_fn(|i| {
                if i == 0 { held } else { [false; 3] }
            }));
            addr_of_mut!((*slot).peers)
                .write(core::array::from_fn(|i| if i == 0 { Some(0) } else { None }));
            addr_of_mut!((*slot).ready).write(core::array::from_fn(|i| i == 0));
            addr_of_mut!((*slot).factory_held).write(core::array::from_fn(|i| i == 0));
            addr_of_mut!((*slot).seen_history).write([[0; PIPE_COUNT]; PEER_COUNT]);
        }
        Ok(())
    }
    /// Caller first confirms actual endpoint closure; this records its result.
    /// Unknown native close must retain the record and fail-stop instead.
    pub fn console_closed(&mut self, selector: usize) -> Result<(), i32> {
        let held = self.console_held[0].get_mut(selector).ok_or(-9)?;
        if !*held {
            return Err(-9);
        }
        *held = false;
        Ok(())
    }
    /// Sole owner operations: transport routing/authenticated caller is external.
    /// Existing core uses local 0x7800 references; tagged 0x7900 routing remains
    /// an owner responsibility. No external frame is silently normalized here.
    pub fn pipe_mut(&mut self, object: usize) -> Result<&mut SessionPipe, i32> {
        self.pipes.get_mut(object).ok_or(-9)
    }
}
impl ForkStreams for State {
    fn validate_fork(&self, plan: &Plan) -> Result<(), i32> {
        self.validate_context(Caller::Parent, plan)
    }
    fn child_ready(&mut self, pid: u32) -> Result<(), i32> {
        let (who, epoch) = target(pid)?;
        if self.peers[who].is_some_and(|g| g != epoch) || self.ready[who] {
            return Err(-9);
        }
        self.change_pipes(|pipe| pipe.finish_participant_copy(who, epoch, true))?;
        self.peers[who] = Some(epoch);
        self.ready[who] = true;
        #[cfg(native_package_hash)]
        {
            #[cfg(not(native_package_import))]
            {
                self.factory_held[who] = true;
            }
        }
        Ok(())
    }
}
impl State {
    /// Caller is authenticated by the live native process/channel owner.
    pub fn validate_context(&self, caller: Caller, plan: &Plan) -> Result<(), i32> {
        let who = self.caller(caller)?;
        let mut used = [false; SOURCE_COUNT];
        for b in &plan.bindings {
            // The gate also checks complete binding shape before invoking us.
            match b.kind {
                0 | 3 => {}
                5 if cfg!(native_development) && (1..=16).contains(&b.selector) => {
                    used[..2].fill(true);
                }
                6 if cfg!(native_package_hash) && (1..=3).contains(&b.selector) => {}
                1 | 4 if b.selector <= 2 && (b.kind == 1 || cfg!(native_package_hash)) => {
                    used[b.selector as usize] = true
                }
                2 if (3..SOURCE_COUNT as u8).contains(&b.selector) => {
                    used[b.selector as usize] = true
                }
                _ => return Err(-22),
            }
        }
        for (i, source) in self.console.iter().enumerate() {
            let expected = if self.console_held[who][i] {
                *source
            } else {
                None
            };
            if used[i] != expected.is_some() || plan.sources[i] != expected.unwrap_or_default() {
                return Err(-9);
            }
        }
        for object in 0..PIPE_COUNT {
            let (history, held) = self.pipes[object].view_v1(caller)?;
            #[cfg(native_package_hash)]
            let expected_history = u32::from(self.seen_history[who][object]);
            #[cfg(not(native_package_hash))]
            let expected_history = history;
            if plan.history[object] != expected_history
                || held.iter().any(|owns| *owns) && expected_history != history
            {
                return Err(-9);
            }
            for (end, owns) in held.iter().enumerate() {
                let selector = 3 + object * 2 + end;
                if used[selector] != *owns {
                    return Err(-9);
                }
                let expected = if *owns {
                    Source {
                        reference: 0x79000000
                            | (object as u32) << 16
                            | history << 8
                            | (end as u32 + 1),
                        selector: selector as u32,
                        rights: if end == 0 { 1 } else { 2 },
                        bound: 16,
                    }
                } else {
                    Source::default()
                };
                if plan.sources[selector] != expected {
                    return Err(-9);
                }
            }
        }
        Ok(())
    }
    fn caller(&self, caller: Caller) -> Result<usize, i32> {
        let (who, epoch) = match caller {
            Caller::Parent => (0, 0),
            Caller::Child(g) => (1, g),
            Caller::Participant { slot, generation } if slot > 0 && slot < PEER_COUNT => {
                (slot, generation)
            }
            _ => return Err(-13),
        };
        if self.peers[who] != Some(epoch) || !self.ready[who] {
            return Err(-13);
        }
        Ok(who)
    }
    fn change_pipes(
        &mut self,
        mut change: impl FnMut(&mut SessionPipe) -> Result<(), i32>,
    ) -> Result<(), i32> {
        // Private atomic plan over these two owned cores, never a second live ledger.
        let mut next = self.pipes.clone();
        for pipe in &mut next {
            change(pipe)?;
        }
        self.pipes = next;
        Ok(())
    }
    /// Stage only after full decoded FILE/stream preflight under Owner capture.
    pub fn stage_child(&mut self, pid: u32, plan: &Plan) -> Result<(), i32> {
        self.stage_from(Caller::Parent, pid, plan)
    }
    /// Hash-profile callers supply the authenticated actual copying parent.
    pub fn stage_from(&mut self, parent: Caller, pid: u32, plan: &Plan) -> Result<(), i32> {
        self.validate_context(parent, plan)?;
        #[cfg(native_package_hash)]
        let inherited_history = {
            let parent = self.caller(parent)?;
            #[cfg(not(native_package_import))]
            if !self.factory_held[parent] {
                return Err(-13);
            }
            self.seen_history[parent]
        };
        #[cfg(not(native_package_hash))]
        if parent != Caller::Parent {
            return Err(-13);
        }
        #[cfg(native_package_import)]
        let inherited_factory = self.factory_held[self.caller(parent)?];
        let (who, epoch) = target(pid)?;
        if self.peers[who].is_some() {
            return Err(-16);
        }
        let mut held = [false; SOURCE_COUNT];
        for b in &plan.bindings {
            if cfg!(native_development) && b.kind == 5 {
                held[..2].fill(true);
            } else if b.kind == 1 || b.kind == 2 || cfg!(native_package_hash) && b.kind == 4 {
                held[b.selector as usize] = true;
            }
        }
        let mut object = 0;
        self.change_pipes(|pipe| {
            let i = object;
            object += 1;
            pipe.stage_participant_from(parent, who, epoch, [held[3 + i * 2], held[4 + i * 2]])
        })?;
        self.console_held[who].copy_from_slice(&held[..3]);
        self.peers[who] = Some(epoch);
        self.ready[who] = false;
        #[cfg(native_package_hash)]
        {
            self.seen_history[who] = inherited_history;
            #[cfg(native_package_import)]
            {
                self.factory_held[who] = inherited_factory;
            }
        }
        Ok(())
    }
    #[cfg(native_package_import)]
    pub fn graphical(&mut self, pid: u32) -> Result<(), i32> {
        let (who, epoch) = target(pid)?;
        if !(1..=2).contains(&who) || self.peers[who].is_some() || self.console.iter().any(Option::is_none) {
            return Err(-13);
        }
        // Fresh endpoints. Never inherit the parked shell's open pipes.
        self.change_pipes(|pipe| pipe.stage_participant_from(Caller::Parent, who, epoch, [false; 2]))?;
        self.console_held[who] = [true; 3];
        self.peers[who] = Some(epoch);
        self.factory_held[who] = true;
        self.seen_history[who] = [0; PIPE_COUNT];
        self.child_ready(pid)
    }
    /// Only after confirmed no child; never use for an unknown copy outcome.
    pub fn cancel_stage(&mut self, pid: u32) -> Result<(), i32> {
        let (who, epoch) = target(pid)?;
        if self.peers[who] != Some(epoch) || self.ready[who] {
            return Err(-9);
        }
        self.change_pipes(|pipe| pipe.finish_participant_copy(who, epoch, false))?;
        self.console_held[who] = [false; 3];
        self.peers[who] = None;
        #[cfg(native_package_hash)]
        {
            self.seen_history[who] = [0; PIPE_COUNT];
            #[cfg(native_package_import)]
            {
                self.factory_held[who] = false;
            }
        }
        Ok(())
    }
    /// A matched native terminal is required, not merely a stop acknowledgment.
    pub fn confirmed_terminal(&mut self, caller: Caller) -> Result<(), i32> {
        let (who, epoch) = match caller {
            Caller::Parent => (0, 0),
            Caller::Child(g) => (1, g),
            Caller::Participant { slot, generation } if slot > 0 && slot < PEER_COUNT => {
                (slot, generation)
            }
            _ => return Err(-9),
        };
        if self.peers[who] != Some(epoch) {
            return Err(-9);
        }
        self.change_pipes(|pipe| pipe.confirmed_terminal(caller))?;
        self.console_held[who] = [false; 3];
        #[cfg(not(native_package_hash))]
        {
            self.peers[who] = None;
        }
        #[cfg(native_package_hash)]
        {
            self.factory_held[who] = false;
        }
        self.ready[who] = false;
        Ok(())
    }
    #[cfg(native_package_hash)]
    pub fn release_reclaimed(&mut self, pid: u32) -> Result<(), i32> {
        let (who, epoch) = target(pid)?;
        if self.peers[who] != Some(epoch) || self.ready[who] || self.factory_held[who] {
            return Err(-9);
        }
        self.peers[who] = None;
        self.seen_history[who] = [0; PIPE_COUNT];
        Ok(())
    }
    #[cfg(native_package_hash)]
    pub fn retire_factory(&mut self, caller: Caller) -> Result<(), i32> {
        let who = self.caller(caller)?;
        if !self.factory_held[who] {
            return Err(-13);
        }
        self.factory_held[who] = false;
        Ok(())
    }
    /// The successor greeting uses the same creation counters as the cores.
    #[cfg(native_desktop_restart)]
    pub fn desktop_history(&self) -> [u8; PIPE_COUNT] {
        core::array::from_fn(|i| self.pipes[i].generations() as u8)
    }
    /// Confirm old manager/module termination first. Restore only the
    /// replacement manager's original console and factory, preserving limits.
    #[cfg(all(native_desktop_restart, native_package_hash))]
    pub fn renew_desktop_parent(&mut self) -> Result<(), i32> {
        if self.peers[0] != Some(0) || self.peers[1..].iter().any(Option::is_some)
            || self.ready != [false; PEER_COUNT]
            || self.console_held != [[false; 3]; PEER_COUNT]
            || self.factory_held != [false; PEER_COUNT]
        { return Err(-16); }
        let held = Self::validate_console(&self.console)?;
        self.change_pipes(|pipe| pipe.renew_desktop_parent())?;
        self.ready[0] = true;
        self.console_held[0] = held;
        self.factory_held[0] = true;
        Ok(())
    }
    /// Only a confirmed sealed callback Shell commit may restore this right.
    #[cfg(native_package_import)]
    pub fn restore_factory(&mut self, caller: Caller) -> Result<(), i32> {
        let who = self.caller(caller)?;
        if self.factory_held[who] {
            return Err(-13);
        }
        self.factory_held[who] = true;
        Ok(())
    }
    pub fn retire_idle(&mut self, pending: [bool; PEER_COUNT]) {
        for pipe in &mut self.pipes {
            pipe.retire_if_idle(pending);
        }
    }
    #[cfg(native_package_query)]
    pub fn finish_session(&mut self, pending: [bool; PEER_COUNT]) -> Result<(), i32> {
        if pending != [false; PEER_COUNT]
            || self.console_held != [[false; 3]; PEER_COUNT]
            || self.ready != [false; PEER_COUNT]
            || self.factory_held != [false; PEER_COUNT]
        {
            return Err(-16);
        }
        self.retire_idle(pending);
        if self.pipes.iter().all(|pipe| pipe.released()) {
            Ok(())
        } else {
            Err(-16)
        }
    }
    /// Actual image commit must precede this destructive holder change. Only
    /// retain sources in the prevalidated old context; never add a new holder.
    pub fn commit_exec(&mut self, caller: Caller, plan: &mut Plan) -> Result<(), i32> {
        self.validate_context(caller, plan)?;
        let who = self.caller(caller)?;
        let mut held = [[false; SOURCE_COUNT]; 2];
        for binding in &plan.bindings {
            if cfg!(native_development) && binding.kind == 5 {
                held[0][..2].fill(true);
                if binding.cloexec == 0 {
                    held[1][..2].fill(true);
                }
            } else if binding.kind == 1
                || binding.kind == 2
                || (cfg!(native_package_hash) && binding.kind == 4)
            {
                let selector = binding.selector as usize;
                held[0][selector] = true;
                if binding.cloexec == 0 {
                    held[1][selector] = true;
                }
            }
        }
        let mut object = 0;
        self.change_pipes(|pipe| {
            let i = object;
            object += 1;
            let old = [held[0][3 + i * 2], held[0][4 + i * 2]];
            if old == [false; 2] {
                return Ok(());
            }
            pipe.commit_exec(
                caller,
                plan.history[i],
                old,
                [held[1][3 + i * 2], held[1][4 + i * 2]],
            )
        })?;
        self.console_held[who].copy_from_slice(&held[1][..3]);
        for b in &mut plan.bindings {
            if b.cloexec == 1 {
                *b = fd_startup::Binding::default();
            }
        }
        for (i, source) in plan.sources.iter_mut().enumerate() {
            if !held[1][i] {
                *source = Source::default();
            }
        }
        Ok(())
    }
    /// Actual tagged pipe/console request. Pending guarantees no effects. The
    /// owner retains that frame; a Reply may have effects and must never replay.
    pub fn request(
        &mut self,
        caller: Caller,
        frame: &[u8; 32],
        mut serial: impl FnMut(bool, &mut [u8]) -> i64,
    ) -> Outcome {
        let who = match self.caller(caller) {
            Ok(w) => w,
            Err(e) => return reply(e),
        };
        let op = word(frame, 0);
        if op == 82 {
            #[cfg(not(native_package_hash))]
            if who != 0 {
                return reply(-13);
            }
            #[cfg(native_package_hash)]
            if !self.factory_held[who] {
                return reply(-13);
            }
            let mut order = core::array::from_fn::<_, PIPE_COUNT, _>(|i| i);
            if cfg!(native_package_query) {
                order.sort_unstable_by_key(|i| self.pipes[*i].generations());
            }
            for object in order {
                #[cfg(native_package_hash)]
                let outcome = self.pipes[object].create_for(caller, frame);
                #[cfg(not(native_package_hash))]
                let outcome = self.pipes[object].request(caller, frame);
                match outcome {
                    Outcome::Reply(mut raw) if word(&raw, 0) == 0 => {
                        let generation = word(&raw, 4);
                        #[cfg(native_package_hash)]
                        {
                            // The fixed pipe core caps generations at nine.
                            // Only this successful create reply was observed.
                            self.seen_history[who][object] = generation as u8;
                        }
                        for end in 0..2 {
                            put(
                                &mut raw,
                                8 + 4 * end,
                                0x79000000
                                    | (object as u32) << 16
                                    | generation << 8
                                    | (end as u32 + 1),
                            );
                            put(&mut raw, 16 + 4 * end, (3 + object * 2 + end) as u32);
                        }
                        return Outcome::Reply(raw);
                    }
                    Outcome::Reply(raw) if word(&raw, 0) as i32 == -23 => {}
                    other => return other,
                }
            }
            return reply(-23);
        }
        let selector = word(frame, 8) as usize;
        if selector >= SOURCE_COUNT {
            return reply(-13);
        }
        if selector >= 3 {
            let object = (selector - 3) / 2;
            let end = (selector - 3) % 2;
            let reference = word(frame, 4);
            let generation = (reference >> 8) & 255;
            if reference
                != (0x79000000 | (object as u32) << 16 | generation << 8 | (end as u32 + 1))
            {
                return reply(-13);
            }
            let mut local = *frame;
            put(
                &mut local,
                4,
                0x78000000 | generation << 8 | (end as u32 + 1),
            );
            put(&mut local, 8, (end + 3) as u32);
            return self.pipes[object].request(caller, &local);
        }
        let Some(source) = self.console[selector] else {
            return reply(-13);
        };
        if !self.console_held[who][selector] || word(frame, 4) != source.reference {
            return reply(-13);
        }
        let n = word(frame, 12) as usize;
        if !(1..=3).contains(&op)
            || n > 16
            || (op == 3 && n != 0)
            || frame[16 + if op == 2 { n } else { 0 }..]
                .iter()
                .any(|b| *b != 0)
        {
            return reply(-22);
        }
        if op == 3 {
            self.console_held[who][selector] = false;
            return reply(0);
        }
        if (op == 1 && source.rights != 1) || (op == 2 && source.rights != 2) {
            return reply(-13);
        }
        if n == 0 {
            return reply(0);
        }
        let mut response = [0; 32];
        if op == 2 {
            response[16..16 + n].copy_from_slice(&frame[16..16 + n]);
        }
        let raw = serial(op == 2, &mut response[16..16 + n]);
        if raw == -11 {
            return Outcome::Pending;
        }
        if raw < -4095 || raw > n as i64 {
            return reply(-5);
        }
        if op == 2 || raw < 0 {
            response[16..].fill(0);
        } else {
            response[16 + raw as usize..].fill(0);
        }
        put(&mut response, 0, raw as i32 as u32);
        Outcome::Reply(response)
    }
}
fn target(pid: u32) -> Result<(usize, u32), i32> {
    let suffix = pid.checked_sub(1).ok_or(-9)?;
    let (slot, epoch) = (
        suffix % fd_startup::PID_STRIDE,
        suffix / fd_startup::PID_STRIDE,
    );
    if !(2..=PEER_COUNT as u32).contains(&slot)
        || !(1..=fd_startup::PROCESS_GENERATIONS).contains(&epoch)
    {
        return Err(-9);
    }
    Ok(((slot - 1) as usize, epoch))
}
fn word(raw: &[u8; 32], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn put(raw: &mut [u8; 32], at: usize, value: u32) {
    raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
}
fn reply(error: i32) -> Outcome {
    let mut raw = [0; 32];
    put(&mut raw, 0, error as u32);
    Outcome::Reply(raw)
}

// Keep the existing serial dispatcher live across workstation saturation.
// No identity, pipe selector or console reference is shared between owners.
#[cfg(all(test, native_development, native_package_import))]
#[test]
fn workstation_exhaustion_preserves_serial_recovery() {
    use workstation_terminal::{Bank, Identity, PIPES, TERMINALS};
    assert_eq!((PEER_COUNT, PIPE_COUNT), (9, 7));
    let console = Source {
        reference: 0x100,
        selector: 0,
        rights: 1,
        bound: 16,
    };
    let mut serial = State::new(
        [Some(console), None, None],
        core::array::from_fn(|_| SessionPipe::new()),
    )
    .unwrap();
    let mut create = [0; 32];
    put(&mut create, 0, 82);
    put(&mut create, 4, pipe::FACTORY);
    put(&mut create, 8, 1);
    let Outcome::Reply(first) = serial.request(Caller::Parent, &create, |_, _| unreachable!())
    else {
        panic!()
    };
    assert_eq!(word(&first, 0), 0);
    let before = serial.pipes.clone();

    let identity = |slot: u8| Identity::observed(slot, 1, 0xb0000101 + u64::from(slot)).unwrap();
    let mut bank = Bank::new();
    let mut last = None;
    for i in 0..TERMINALS {
        let master = 7 + 2 * i as u8;
        let shell = identity(master + 1);
        let (session, _) = bank
            .admit(i, shell, identity(master), 80 | (24 << 16))
            .unwrap();
        last = Some((session, shell));
    }
    let (session, shell) = last.unwrap();
    for _ in TERMINALS..PIPES {
        bank.allocate_pipe(session, shell).unwrap();
    }
    assert_eq!(bank.allocate_pipe(session, shell), Err(-28));
    assert_eq!(
        bank.admit(TERMINALS, identity(40), identity(39), 80 | (24 << 16)),
        Err(-28)
    );
    assert_eq!(serial.pipes, before);

    let mut read = [0; 32];
    put(&mut read, 0, 1);
    put(&mut read, 4, console.reference);
    put(&mut read, 12, 1);
    let Outcome::Reply(response) = serial.request(Caller::Parent, &read, |writing, bytes| {
        assert!(!writing);
        bytes[0] = 0x1d;
        1
    }) else {
        panic!()
    };
    assert_eq!((word(&response, 0), response[16]), (1, 0x1d));
    let Outcome::Reply(next) = serial.request(Caller::Parent, &create, |_, _| unreachable!())
    else {
        panic!()
    };
    assert_eq!(word(&next, 0), 0);
    assert_ne!(word(&first, 8), word(&next, 8));
}

#[test]
#[cfg(all(native_desktop_restart, native_package_hash))]
fn desktop_renewal_requires_reclaim_and_preserves_pipe_history() {
    use abi29_dispatch_core::startup::Identity;
    let mut state = State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())).unwrap();
    assert_eq!(state.renew_desktop_parent(), Err(-16));
    let plan = Plan {
        identity: Identity::admitted(1, 1, 0xb0000102).unwrap(), shell: 1,
        parent: 7, generation: 1, bindings: [fd_startup::Binding::default(); 16],
        sources: [Source::default(); SOURCE_COUNT], history: [0; PIPE_COUNT],
    };
    state.stage_child(10, &plan).unwrap();
    state.child_ready(10).unwrap();
    let mut create = [0; 32];
    put(&mut create, 0, 82);
    put(&mut create, 4, pipe::FACTORY);
    put(&mut create, 8, 1);
    let Outcome::Reply(first) = state.request(Caller::Parent, &create, |_, _| unreachable!())
        else { panic!() };
    assert_eq!(word(&first, 4), 1);
    state.confirmed_terminal(Caller::Parent).unwrap();
    assert_eq!(state.renew_desktop_parent(), Err(-16));
    state.confirmed_terminal(Caller::Participant { slot: 1, generation: 1 }).unwrap();
    assert_eq!(state.renew_desktop_parent(), Err(-16));
    state.release_reclaimed(10).unwrap();
    state.renew_desktop_parent().unwrap();
    assert_eq!(state.desktop_history(), [1, 0]);
    let Outcome::Reply(next) = state.request(Caller::Parent, &create, |_, _| unreachable!())
        else { panic!() };
    assert_eq!(word(&next, 4), 2);
    assert_ne!(word(&first, 8), word(&next, 8));
    assert_eq!(state.caller(Caller::Participant { slot: 1, generation: 1 }), Err(-13));
}
