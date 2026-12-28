// SPDX-License-Identifier: BSD-2-Clause
//! Selective retirement for the single pinned manager diagnostic.
use super::*;

impl<K: Control> Runtime<K> {
    // The caller has quiesced the old manager and confirmed its stream closure.
    // Poll all surviving services until handoff_ready, then call exactly once.
    pub(super) fn retire_module(&mut self) -> Result<()> {
        check(self.peers[MODULE].done && self.module_eof && self.module_unlinked)?;
        if !self.socket.handoff_ready() { return Err(-11); }
        let old = self.peers[MODULE];
        let module = self.handle(MODULE);
        let pid = self.id(MODULE)?.pid;
        check(old.generation != 0 && old.read != 0 && old.write != 0)?;
        let closed = [self.kernel.close(old.read), self.kernel.close(old.write)];
        check(closed == [0, 0])?;
        check(self.kernel.ctl(0x20002, module, 0).0 == 0)?;
        check(self.kernel.ctl(0x20001, module, 0).0 == -9)?;
        self.streams.release_reclaimed(pid)?;
        self.streams.renew_desktop_parent()?;
        self.socket.renew_manager_module()?;
        self.peers[MODULE] = Peer::default();
        self.parent = None;
        self.module_eof = false;
        self.module_unlinked = false;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use af07_transport::Kernel;
    use owner_control::Status;
    use std::{cell::RefCell, rc::Rc, vec::Vec};

    #[derive(Clone, Default)]
    struct Reclaim(Rc<RefCell<Vec<(u64, u64)>>>);
    impl Kernel for Reclaim {
        fn transfer(&mut self, _: u64, _: &mut [u8], _: bool) -> i64 { unreachable!() }
        fn wait(&mut self, _: u64) -> i64 { unreachable!() }
        fn close(&mut self, end: u64) -> i64 {
            self.0.borrow_mut().push((0, end));
            0
        }
    }
    impl Control for Reclaim {
        fn ctl(&mut self, op: u64, handle: u64, _: u64) -> Status {
            self.0.borrow_mut().push((op, handle));
            match op { 0x20002 => (0, 0, 0), 0x20001 => (-9, 0, 0), _ => unreachable!() }
        }
        fn park_events(&mut self, _: u64, _: Option<Deadline>) -> Status { unreachable!() }
        fn engine(&mut self, _: u64, _: u64) -> i64 { unreachable!() }
        fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 { unreachable!() }
        fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 { unreachable!() }
        fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 { unreachable!() }
        fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 { unreachable!() }
        fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 { unreachable!() }
        fn receipt(&mut self, _: u64) -> Status { unreachable!() }
        fn publish(&mut self, _: u64, _: u64) -> i64 { unreachable!() }
    }
    fn manager_plan(owner: &Runtime<Reclaim>, generation: u64) -> Plan {
        let mut plan = Plan {
            identity: owner.id(MANAGER).unwrap(), shell: owner.epoch,
            parent: 7, generation, bindings: [Binding::default(); 16],
            sources: [Source::default(); 7],
            history: owner.streams.desktop_history().map(u32::from),
        };
        for i in 0..3 {
            plan.bindings[i] = Binding { kind: 1, selector: i as u8, cloexec: 1 };
            plan.sources[i] = source(i);
        }
        plan
    }
    fn stream_reply(streams: &mut State, caller: Caller, raw: [u8; 32]) -> [u8; 32] {
        let Outcome::Reply(reply) = streams.request(caller, &raw, |_, _| unreachable!())
            else { panic!("unexpected pending stream") };
        assert_eq!(word(&reply, 0), 0);
        reply
    }
    fn add_pipes(streams: &mut State, plan: &mut Plan) {
        for _ in 0..2 {
            let mut raw = [0; 32];
            for (at, value) in [(0, 82u32), (4, 0x76050001), (8, 1)] {
                raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
            }
            let reply = stream_reply(streams, Caller::Parent, raw);
            let first = word(&reply, 16) as usize;
            plan.history[(first - 3) / 2] = word(&reply, 4);
            for end in 0..2 {
                let at = first + end;
                plan.bindings[at] = Binding { kind: 2, selector: at as u8, cloexec: 0 };
                plan.sources[at] = Source {
                    reference: word(&reply, 8 + end * 4), selector: at as u32,
                    rights: if end == 0 { 1 } else { 2 }, bound: 16,
                };
            }
        }
    }
    fn fork_snapshot(plan: &Plan) -> Plan {
        let mut raw = [0; 304];
        fd_startup::encode(plan, &mut raw).unwrap();
        raw[..8].copy_from_slice(fork_frames::MAGIC);
        raw[8..12].copy_from_slice(&1u32.to_le_bytes());
        raw[12..16].copy_from_slice(&304u32.to_le_bytes());
        raw[296..].copy_from_slice(&1u64.to_le_bytes());
        fork_frames::request(&raw, plan.identity, 7, plan.generation, &mut [0; 304]).unwrap().0
    }
    #[test]
    fn selective_reclaim_closes_only_the_confirmed_module_transport() {
        let kernel = Reclaim::default();
        let calls = kernel.0.clone();
        let mut owner = Runtime::new(kernel).unwrap();
        owner.peers[MODULE] = Peer { generation: 11, read: 13, write: 12, done: true };
        owner.module_eof = true;
        owner.module_unlinked = true;
        let mut plan = manager_plan(&owner, 1);
        add_pipes(&mut owner.streams, &mut plan);
        let pid = owner.id(MODULE).unwrap().pid;
        owner.streams.stage_child(pid, &plan).unwrap();
        owner.streams.child_ready(pid).unwrap();
        owner.streams.confirmed_terminal(Caller::Participant { slot: 1, generation: 1 }).unwrap();
        owner.streams.confirmed_terminal(Caller::Parent).unwrap();
        owner.socket.exec();
        owner.socket.retire(MODULE);
        owner.socket.retire(MANAGER);
        let module = owner.handle(MODULE);
        owner.retire_module().unwrap();
        assert_eq!(*calls.borrow(), [(0, 13), (0, 12), (0x20002, module), (0x20001, module)]);
        assert_eq!(owner.peers[MODULE].generation, 0);
        assert!(owner.parent.is_none());
        assert!(!owner.module_eof && !owner.module_unlinked);
        assert!(owner.retire_module().is_err());
        assert_eq!(calls.borrow().len(), 4);

        // Decode the same startup/fork representation the successor emits.
        // The manager retains epoch 1. Only the module advances to epoch 2.
        owner.restart.renewed = true;
        let mut successor = manager_plan(&owner, 31);
        assert_eq!(successor.history, [1, 1]);
        add_pipes(&mut owner.streams, &mut successor);
        assert_eq!(successor.history, [2, 2]);
        let successor = fork_snapshot(&successor);
        let new_module = owner.id(MODULE).unwrap();
        assert_eq!((new_module.pid, new_module.epoch), (17, 2));
        owner.streams.stage_child(new_module.pid, &successor).unwrap();
        owner.streams.child_ready(new_module.pid).unwrap();
        let mut copied = Plan {
            identity: new_module, shell: owner.epoch, parent: successor.identity.pid,
            generation: 41, bindings: successor.bindings, sources: successor.sources,
            history: successor.history,
        };
        for binding in &mut copied.bindings {
            if binding.kind != 0 { binding.cloexec = 1; }
        }
        copied.bindings[4].cloexec = 0;
        copied.bindings[5].cloexec = 0;
        let mut queued = [0; 304];
        assert_eq!(desktop_exec::execute_image_context(
            3, &mut owner.streams, &successor, &mut copied, 4, 5, 91, None,
            &mut [0; 512], &mut [0; 304],
            |bytes| { queued.copy_from_slice(bytes); Ok(()) },
            |op| match op {
                desktop_exec::Operation::Exec { process, .. } => {
                    assert_eq!(process, new_module.handle); (0, 0, 0)
                }
                desktop_exec::Operation::Receipt(process) => {
                    assert_eq!(process, new_module.handle); (91, 3, 1)
                }
                desktop_exec::Operation::Publish { process, .. } => {
                    assert_eq!(process, new_module.handle); (0, 0, 0)
                }
            },
        ), Ok(()));
        owner.streams.validate_context(Caller::Child(2), &copied).unwrap();
        assert_eq!(owner.streams.validate_context(Caller::Child(1), &copied), Err(-13));
        assert_eq!(copied.bindings.iter().filter(|binding| binding.kind != 0).count(), 2);
        assert_eq!(u32::from_le_bytes(queued[36..40].try_into().unwrap()), 2);
        assert!(queued[fd_startup::FACTORY_OFFSET..fd_startup::FACTORY_OFFSET + 4]
            .iter().all(|byte| *byte == 0));
        let transfer = |streams: &mut State, caller, op: u32, endpoint: Source, data: &[u8]| {
            let mut raw = [0; 32];
            for (at, value) in [(0, op), (4, endpoint.reference),
                (8, endpoint.selector), (12, data.len() as u32)] {
                raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
            }
            if op == 2 { raw[16..16 + data.len()].copy_from_slice(data); }
            let Outcome::Reply(reply) = streams.request(caller, &raw, |_, _| unreachable!())
                else { panic!("unexpected pending I/O") };
            reply
        };
        for (caller, op, endpoint, data, expected) in [
            (Caller::Parent, 2, successor.sources[6], b"manager".as_slice(), 7),
            (Caller::Child(2), 2, copied.sources[4], b"module".as_slice(), 6),
            (Caller::Child(1), 1, copied.sources[5], b"?".as_slice(), -13),
            (Caller::Parent, 1, plan.sources[3], b"?".as_slice(), -9),
        ] {
            assert_eq!(word(&transfer(&mut owner.streams, caller, op, endpoint, data), 0) as i32, expected);
        }
        let from_parent = transfer(&mut owner.streams, Caller::Child(2), 1, copied.sources[5], &[0; 7]);
        assert_eq!(word(&from_parent, 0), 7);
        assert_eq!(&from_parent[16..23], b"manager");
        let from_module = transfer(&mut owner.streams, Caller::Parent, 1, successor.sources[3], &[0; 6]);
        assert_eq!(word(&from_module, 0), 6);
        assert_eq!(&from_module[16..22], b"module");
        for endpoint in [successor.sources[4], successor.sources[5], successor.sources[6]] {
            assert_eq!(word(&transfer(&mut owner.streams, Caller::Parent, 3, endpoint, &[]), 0), 0);
        }
        assert_eq!(word(&transfer(&mut owner.streams, Caller::Child(2), 1, copied.sources[5], &[0]), 0), 0);
    }
}
