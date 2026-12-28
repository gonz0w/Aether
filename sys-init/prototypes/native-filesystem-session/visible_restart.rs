// SPDX-License-Identifier: BSD-2-Clause
//! Single offline diagnostic, authenticated by the manager's private channel.
//! The old image blocks in its final RPC. Only a confirmed successor on the
//! new channel may consume the record. No caller supplies a path or argv.
use super::*;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
enum Phase { Live, Writing, Sealed, Draining, Reading, Loaded, Ready, Done }

// Ordered wire values shared with kernel/native_desktop_restart.zig.
#[derive(Clone, Copy)]
#[repr(u8)]
pub(super) enum ModuleStep { Waiting, Stage, Exec, Receipt, Publish, Startup, Greeting, Ready }

#[derive(Clone, Copy)]
#[repr(u8)]
enum Reason { Dispatch, Deadline, Park, Peer, Complete }

pub(super) struct Restart {
    pub(super) step: ModuleStep,
    reason: Reason,
    park_status: Option<i64>,
    phase: Phase,
    pub(super) renewed: bool,
    manager: Option<[u64; 4]>,
    pub(super) module: Option<[u64; 4]>,
    image: u64,
    // The largest ordinary request occupies 608 bytes. Store the last
    // 3072 bytes in the unused tail of the existing owner workspace.
    head: [u8; 1024],
    len: usize,
    at: usize,
    pub(super) deadline: u64,
}

impl Restart {
    pub(super) fn new() -> Self {
        Self { step: ModuleStep::Waiting, reason: Reason::Dispatch, park_status: None,
               phase: Phase::Live, renewed: false, manager: None, module: None,
               image: 0, head: [0; 1024], len: 0, at: 0, deadline: 0 }
    }

    pub(super) fn pending(&self) -> bool {
        !matches!(self.phase, Phase::Live | Phase::Done)
    }

    pub(super) fn park_failure(&mut self, status: i64) {
        self.reason = Reason::Park;
        self.park_status = Some(status);
    }

    fn report(&self, slot: u32, status: i64) -> u64 {
        let status = self.park_status.unwrap_or(status);
        let number = match status {
            -4095..=-1 => (-status) as u64,
            0 if matches!(self.reason, Reason::Complete) => 0,
            _ => 4096,
        };
        self.deadline | (self.phase as u64) << 16 | (self.step as u64) << 20
            | u64::from(slot) << 24 | (self.reason as u64) << 28 | number << 32
    }

    pub(super) fn wipe(&mut self) {
        self.head.fill(0);
        self.at = 0;
        self.len = 0;
    }

    fn transfer(&mut self, raw: &[u8; 32], tail: &mut [u8]) -> Result<[u8; 32]> {
        let offset = word(raw, 8) as usize;
        let count = word(raw, 12) as usize;
        let zero = raw[16..].iter().all(|b| *b == 0);
        check(tail.len() == 3072 && offset <= 4096)?;
        let mut reply = status(0);
        match (word(raw, 4), self.phase) {
            (2, Phase::Writing) => {
                check(offset == self.len && offset.is_multiple_of(16)
                    && (1..=16).contains(&count) && offset + count <= 4096
                    && raw[16+count..].iter().all(|b| *b == 0)
                    && !raw[16..16+count].contains(&0))?;
                let dst = if offset < 1024 { &mut self.head[offset..] }
                          else { &mut tail[offset-1024..] };
                dst[..count].copy_from_slice(&raw[16..16+count]);
                self.len += count;
            }
            (3, Phase::Writing) => {
                check(zero && count == 0 && offset > 0 && offset == self.len)?;
                self.phase = Phase::Sealed;
            }
            (5, Phase::Live) => check(zero && count == 16 && offset == 0)?,
            (5, Phase::Reading) => {
                check(zero && count == 16 && offset == self.at && offset <= self.len)?;
                let n = (self.len - offset).min(16);
                if n == 0 {
                    self.phase = Phase::Loaded;
                } else {
                    let src = if offset < 1024 { &self.head[offset..] }
                              else { &tail[offset-1024..] };
                    reply = status(n as i32);
                    reply[16..16+n].copy_from_slice(&src[..n]);
                    self.at += n;
                }
            }
            (6, Phase::Loaded) => {
                check(zero && count == 0 && offset == 0)?;
                self.wipe();
                tail.fill(0);
                self.phase = Phase::Ready;
            }
            _ => return Err(-13),
        }
        Ok(reply)
    }
}

impl<K: Control> Runtime<K> {
    // Only after the outcome is decided. Never replace a dispatch error
    // with a reporting error or use a fresh clock read to infer its cause.
    pub(super) fn report_restart(&mut self, status: i64) {
        let word = self.restart.report(self.polling, status);
        let _ = self.kernel.ctl(0x1fffe, 0x5253, word);
    }

    fn continuing(&self) -> bool {
        [X_SERVER, SEAT, TERMINAL_A, TERMINAL_B].iter().all(|&i|
            self.peers[i].generation != 0 && !self.peers[i].done)
    }

    pub(super) fn release_reservation(&mut self) -> Result<()> {
        let mut clean = true;
        for ends in [self.restart.manager.take(), self.restart.module.take()].into_iter().flatten() {
            clean &= self.close_unlaunched(ends).is_ok();
        }
        let image = core::mem::take(&mut self.restart.image);
        if image != 0 {
            clean &= self.kernel.desktop_image(0x2300f, image, &[], 0) == 0;
        }
        check(clean)
    }

    // The manager may be frozen, or already replaced with no greeting.
    // Stop each admitted generation directly. Do not interpret an ordinary
    // Quit, repeat a replacement, or require a torn-down stream handshake.
    #[inline(never)]
    pub(super) fn fail_restart(&mut self) -> Result<(i64, u64, u64)> {
        self.restart.wipe();
        self.release_reservation()?;
        for i in [GO_CLIENT, TERMINAL_A, TERMINAL_B, MANAGER, MODULE, SEAT, X_SERVER] {
            let peer = self.peers[i];
            if peer.generation == 0 { continue; }
            let h = self.handle(i);
            check(self.kernel.ctl(0x20007, h, 0).0 == 0)?;
            let (status, _, kind) = self.kernel.ctl(0x20001, h, 0);
            check(status > 0 && (1..=3).contains(&kind))?;
            for end in [peer.read, peer.write] {
                if end != 0 { check(self.kernel.close(end) == 0)?; }
            }
            check(self.kernel.ctl(0x20002, h, 0).0 == 0)?;
            check(self.kernel.ctl(0x20001, h, 0).0 == -9)?;
            self.peers[i] = Peer::default();
        }
        Ok(self.kernel.ctl(0x28018, 0xa001, 1))
    }

    fn reserve_restart(&mut self) -> Result<bool> {
        if self.epoch != 1 || self.restart.phase != Phase::Live || self.left < 8192
            || !self.continuing() || !self.peers[GO_CLIENT].done
            || self.output_at != COMMAND_OUTPUT.len() || !self.socket.committed
            || !self.socket.listening(MODULE) || self.peers[MODULE].done
            || self.parent.is_none() || self.module_eof || self.module_unlinked {
            return Ok(false);
        }
        let now = self.observe()?.tick;
        if now >= 16500 { return Ok(false); }
        let admission: Result<()> = (|| {
            self.restart.manager = Some(self.pair()?);
            self.restart.module = Some(self.pair()?);
            self.restart.image = desktop_program::stage_visible(&mut self.kernel, Role::Manager)?;
            Ok(())
        })();
        if admission.is_err() {
            self.release_reservation()?;
            return Ok(false);
        }
        self.restart.deadline = now + 1500;
        self.restart.phase = Phase::Writing;
        Ok(true)
    }

    pub(super) fn restart_request(&mut self, i: usize, raw: &[u8; 32],
        tail: &mut [u8]) -> Result<Option<[u8; 32]>> {
        if i != MANAGER || word(raw, 0) != 0x5253 || self.peers[i].done
            || self.peers[i].generation == 0 {
            return Ok(Some(status(-13)));
        }
        match word(raw, 4) {
            1 => {
                let ok = raw[8..].iter().all(|b| *b == 0) && self.reserve_restart()?;
                Ok(Some(status(if ok { 0 } else { -13 })))
            }
            4 => {
                check(self.restart.phase == Phase::Sealed && raw[8..].iter().all(|b| *b == 0))?;
                self.socket.retire(MANAGER);
                self.streams.confirmed_terminal(Caller::Parent)?;
                self.restart.phase = Phase::Draining;
                Ok(None)
            }
            _ => Ok(Some(self.restart.transfer(raw, tail)?)),
        }
    }

    #[inline(never)]
    pub(super) fn drive_restart(&mut self) -> Result<bool> {
        if !self.restart.pending() { return Ok(false); }
        if !self.continuing() {
            self.restart.reason = Reason::Peer;
            return Err(-5);
        }
        if self.observe()?.tick >= self.restart.deadline {
            self.restart.reason = Reason::Deadline;
            return Err(-5);
        }
        if self.restart.phase == Phase::Ready && self.socket.committed
            && self.socket.listening(MODULE) && !self.peers[MODULE].done {
            self.restart.phase = Phase::Done;
            self.restart.reason = Reason::Complete;
            self.report_restart(0);
            return Ok(true);
        }
        if self.restart.phase != Phase::Draining || !self.peers[MODULE].done
            || !self.socket.handoff_ready() { return Ok(false); }
        let token = self.freeze(MANAGER)?;
        self.retire_module()?;
        self.restart.renewed = true;

        let process = self.handle(MANAGER);
        let image = self.restart.image;
        let pair = self.restart.manager.ok_or(-5)?;
        let mut args = [0; 528];
        desktop_exec::manager_arguments((&mut args[..512]).try_into().unwrap());
        args[512..520].copy_from_slice(&pair[0].to_le_bytes());
        args[520..].copy_from_slice(&pair[3].to_le_bytes());
        let old = &mut self.peers[MANAGER];
        for end in [&mut old.read, &mut old.write] {
            check(self.kernel.close(core::mem::take(end)) == 0)?;
        }
        check(self.kernel.restart_manager(process, image, token, &args).0 == 0)?;
        self.restart.manager = None;
        self.install(MANAGER, pair);
        check(self.kernel.receipt(process) == (token as i64, image, 1))?;
        check(self.kernel.publish(process, token) == 0)?;
        check(self.kernel.receipt(process) == (token as i64, image, 0))?;
        self.restart.image = 0;
        check(self.kernel.desktop_image(0x2300f, image, &[], 0) == 0)?;
        self.trace[0] = XTrace::default();
        self.restart.phase = Phase::Reading;
        self.greet(MANAGER)?;
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn outcome_preserves_park_status_and_distinguishes_deadline() {
        let mut state = Restart::new();
        state.deadline = 5000;
        state.phase = Phase::Ready;
        state.step = ModuleStep::Ready;
        assert_eq!(state.report(2, -5), 0x0005_0276_1388);
        assert_eq!(state.report(2, i64::MIN), 0x1000_0276_1388);
        state.reason = Reason::Deadline;
        assert_eq!(state.report(0, -5), 0x0005_1076_1388);
        state.park_failure(-110);
        assert_eq!(state.report(0, -5), 0x006e_2076_1388);
        let mut done = Restart::new();
        done.phase = Phase::Done;
        done.deadline = 5000;
        done.step = ModuleStep::Ready;
        done.reason = Reason::Complete;
        assert_eq!(done.report(0, 0), 0x4077_1388);
    }

    fn frame(op: u32, at: u32, count: u32) -> [u8; 32] {
        let mut bytes = [0; 32];
        for (field, n) in bytes.chunks_mut(4).zip([0x5253, op, at, count]) {
            field.copy_from_slice(&n.to_le_bytes());
        }
        bytes
    }

    #[test]
    fn complete_record_crosses_workspace_boundary_once() {
        for len in [1, 1023, 1024, 1075, 4096] {
            let mut state = Restart::new();
            let mut tail = [0; 3072];
            let mut data = [0; 4096];
            for (i, byte) in data.iter_mut().enumerate() {
                *byte = (i % 251 + 1) as u8;
            }
            state.phase = Phase::Writing;
            for at in (0..len).step_by(16) {
                let count = (len - at).min(16);
                let mut part = frame(2, at as u32, count as u32);
                part[16..16+count].copy_from_slice(&data[at..at+count]);
                assert_eq!(state.transfer(&part, &mut tail), Ok(status(0)));
                assert!(state.transfer(&part, &mut tail).is_err());
            }
            assert!(state.transfer(&frame(3, 0, 0), &mut tail).is_err());
            state.transfer(&frame(3, len as u32, 0), &mut tail).unwrap();
            assert!(state.transfer(&frame(5, 0, 16), &mut tail).is_err());
            state.phase = Phase::Reading;
            assert!(state.transfer(&frame(6, 0, 0), &mut tail).is_err());
            for at in (0..len).step_by(16) {
                let n = (len - at).min(16);
                let reply = state.transfer(&frame(5, at as u32, 16), &mut tail).unwrap();
                assert_eq!(word(&reply, 0), n as u32);
                assert_eq!(reply[16..16+n], data[at..at+n]);
            }
            let eof = frame(5, len as u32, 16);
            assert_eq!(state.transfer(&eof, &mut tail), Ok(status(0)));
            assert!(state.transfer(&eof, &mut tail).is_err());
            state.transfer(&frame(6, 0, 0), &mut tail).unwrap();
            assert!(state.transfer(&frame(6, 0, 0), &mut tail).is_err());
            assert!(state.head.iter().chain(&tail).all(|b| *b == 0));
        }
    }

    #[test]
    fn malformed_requests_leave_no_published_prefix() {
        let mut state = Restart::new();
        let mut tail = [0; 3072];
        assert_eq!(state.transfer(&frame(5, 0, 16), &mut tail), Ok(status(0)));
        state.phase = Phase::Writing;
        for (op, at, count) in [(2, 0, 0), (2, 0, 17), (2, 1, 1), (2, 4097, 1),
                                 (2, 0, 1), (3, 0, 0), (5, 0, 16), (6, 0, 0)] {
            assert!(state.transfer(&frame(op, at, count), &mut tail).is_err());
        }
        let mut bad = frame(2, 0, 1);
        bad[16..].fill(1);
        assert!(state.transfer(&bad, &mut tail).is_err());
        assert_eq!(state.len, 0);
        assert_eq!(state.phase, Phase::Writing);
    }

    #[derive(Clone, Default)]
    struct Trap {
        operations: std::vec::Vec<(u64, u64)>,
        report: Option<u64>,
        tick: u64,
        bad_receipt: bool,
        published: bool,
        startup: std::vec::Vec<u8>,
    }
    impl af07_transport::Kernel for Trap {
        fn transfer(&mut self, end: u64, bytes: &mut [u8], writing: bool) -> i64 {
            assert!(writing && end == 32);
            self.startup.extend_from_slice(bytes);
            bytes.len() as i64
        }
        fn wait(&mut self, _: u64) -> i64 { unreachable!() }
        fn close(&mut self, end: u64) -> i64 {
            assert!(!self.operations.contains(&(0, end)));
            self.operations.push((0, end));
            0
        }
    }
    impl Control for Trap {
        fn ctl(&mut self, op: u64, handle: u64, arg: u64) -> owner_control::Status {
            self.operations.push((op, handle));
            match op {
                0x2a000 => (0, 1, self.tick),
                0x1fffe if handle == 0x5253 => {
                    assert!(self.report.replace(arg).is_none());
                    (-5, 0, 0) // reporting cannot prevent containment
                }
                0x23004 => (23, 0, 0),
                0x20001 if self.operations.contains(&(0x20002, handle)) => (-9, 0, 0),
                0x20001 if self.operations.contains(&(0x20007, handle)) => (144, 0, 3),
                0x20001 => (0, 1, 0),
                0x20002 | 0x20007 => (0, 0, 0),
                0x28018 => { assert_eq!(arg, 1); (1, 0, 0) }
                _ => unreachable!(),
            }
        }
        fn park_events(&mut self, _: u64, _: Option<Deadline>) -> owner_control::Status { unreachable!() }
        fn engine(&mut self, _: u64, _: u64) -> i64 { unreachable!() }
        fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 { unreachable!() }
        fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 { unreachable!() }
        fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 { unreachable!() }
        fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 { unreachable!() }
        fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 { unreachable!() }
        fn restart_manager(&mut self, process: u64, image: u64, token: u64,
                           bytes: &[u8; 528]) -> owner_control::Status {
            assert_eq!((process, image, token), (handle(MANAGER), 42, 23));
            let mut launch = [0; 512];
            desktop_exec::manager_arguments(&mut launch);
            assert_eq!(bytes[..512], launch);
            assert_eq!(&bytes[512..520], &31u64.to_le_bytes());
            assert_eq!(&bytes[520..], &34u64.to_le_bytes());
            self.operations.push((0x23010, process));
            (0, 0, 0)
        }
        fn desktop_image(&mut self, op: u64, grant: u64, _: &[u8], _: u64) -> i64 {
            assert_eq!((op, grant), (0x2300f, 42));
            self.operations.push((op, grant));
            0
        }
        fn receipt(&mut self, process: u64) -> owner_control::Status {
            assert_eq!(process, handle(MANAGER));
            (23, if self.bad_receipt { 99 } else { 42 }, u64::from(!self.published))
        }
        fn publish(&mut self, process: u64, token: u64) -> i64 {
            assert_eq!((process, token), (handle(MANAGER), 23));
            assert!(!self.published);
            self.published = true;
            0
        }
    }

    #[test]
    fn exact_deadline_reports_before_cleanup_without_extending_it() {
        let mut owner = Runtime::new(Trap { tick: 4999, ..Trap::default() }).unwrap();
        for i in [X_SERVER, SEAT, TERMINAL_A, TERMINAL_B] {
            owner.peers[i].generation = 1;
        }
        owner.restart.phase = Phase::Reading;
        owner.restart.step = ModuleStep::Greeting;
        owner.restart.deadline = 5000;
        assert_eq!(owner.drive_restart(), Ok(false));
        assert!(owner.kernel.report.is_none());
        owner.kernel.tick = 5000;
        let error = owner.drive_restart().unwrap_err();
        assert_eq!(error, -5);
        owner.report_restart(error);
        assert_eq!(owner.kernel.report, Some(0x0005_1064_1388));
        assert_eq!(owner.restart.deadline, 5000);
        assert!(owner.restart.pending());
    }

    #[test]
    fn handoff_requires_confirmation_and_never_replays() {
        for bad_receipt in [true, false] {
            let mut owner = Runtime::new(Trap { bad_receipt, tick: 1, ..Trap::default() }).unwrap();
            for i in 0..SEAT {
                let n = 100 + i as u64 * 4;
                owner.install(i, [n, n+1, n+2, n+3]);
            }
            owner.peers[SEAT].generation = 1;
            owner.peers[GO_CLIENT].done = true;
            let mut plan = Plan {
                identity: owner.id(MANAGER).unwrap(), shell: 1, parent: 7, generation: 100,
                bindings: [Binding::default(); 16], sources: [Source::default(); 7], history: [0; 2],
            };
            for n in 0..3 {
                plan.bindings[n] = Binding { kind: 1, selector: n as u8, cloexec: 1 };
                plan.sources[n] = source(n);
            }
            owner.streams.stage_child(10, &plan).unwrap();
            owner.streams.child_ready(10).unwrap();
            owner.streams.confirmed_terminal(Caller::Child(1)).unwrap();
            owner.peers[MODULE].done = true;
            owner.module_eof = true;
            owner.module_unlinked = true;
            owner.socket.exec();
            owner.socket.retire(MODULE);
            owner.restart.phase = Phase::Sealed;
            owner.restart.image = 42;
            owner.restart.deadline = 1501;
            owner.restart.manager = Some([31, 32, 33, 34]);
            owner.restart.module = Some([35, 36, 37, 38]);
            let mut tail = [0; 3072];
            let handoff = frame(4, 0, 0);
            assert_eq!(owner.restart_request(TERMINAL_A, &handoff, &mut tail), Ok(Some(status(-13))));
            assert_eq!(owner.restart_request(MANAGER, &handoff, &mut tail), Ok(None));
            assert!(owner.restart_request(MANAGER, &handoff, &mut tail).is_err());
            if bad_receipt {
                assert!(owner.drive_restart().is_err());
                assert!(!owner.kernel.published);
                assert_eq!(owner.fail_restart(), Ok((1, 0, 0)));
                assert_eq!(owner.kernel.operations.iter().filter(|e| e.0 == 0x20002).count(), 7);
            } else {
                assert_eq!(owner.drive_restart(), Ok(true));
                assert_eq!(owner.drive_restart(), Ok(false));
                assert_eq!(owner.kernel.startup.len(), 304);
                assert_eq!(owner.id(MANAGER).unwrap().pid, 9);
                assert_eq!(owner.id(MODULE).unwrap().pid, 17);
                for i in [X_SERVER, TERMINAL_A, TERMINAL_B] {
                    assert_eq!(owner.peers[i].generation, 100 + i as u64 * 4);
                }
                assert_eq!(owner.restart.phase, Phase::Reading);
            }
            assert_eq!(owner.kernel.operations.iter().filter(|e| e.0 == 0x23010).count(), 1);
        }
    }
}
