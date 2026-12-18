// SPDX-License-Identifier: BSD-2-Clause
//! One serial session. One foreground command or connected pair of tools.
use super::*;
// A stream reference includes both the object and generation. Only compare
// opposite ends after validate_context verified the caller's actual holdings.
#[derive(Clone, Copy)]
pub(super) struct Member {
    id: Identity,
    terminal: bool,
    ready: bool,
    read: u32,
    write: u32,
}
pub(super) fn command(path: &[u8]) -> bool {
    matches!(path, b"/pkg/bytecount" | b"/pkg/wc")
        || !cfg!(fs_development_cc) && matches!(path, b"/pkg/grep" | b"/pkg/cut")
}
pub(super) fn ordinary_streams(plan: &Plan) -> bool {
    plan.bindings[..3].iter().all(|b| b.kind != 2)
}
pub(super) fn pipe_stdin(b: Binding) -> bool {
    b.kind == 2 && b.selector >= 3 && b.selector % 2 == 1 && b.cloexec == 0
}
impl Member {
    pub(super) fn from_plan(id: Identity, plan: &Plan) -> Self {
        let [input, output, ..] = plan.bindings;
        Self {
            id,
            terminal: terminal_stdin(input),
            ready: false,
            read: if pipe_stdin(input) {
                plan.sources[input.selector as usize].reference
            } else {
                0
            },
            write: if output.kind == 2
                && output.selector >= 4
                && output.selector % 2 == 0
                && output.cloexec == 0
            {
                plan.sources[output.selector as usize].reference
            } else {
                0
            },
        }
    }
    fn feeds(self, other: Self) -> bool {
        self.write != 0 && other.read != 0 && self.write == other.read + 1
    }
}
pub(super) struct Console {
    group: [Option<Member>; 2],
    pub(super) interrupted: bool,
    waiting: bool,
    escaped: bool,
    pub(super) closed: bool,
    bytes: [u8; 128],
    len: usize,
}
pub(super) fn terminal_stdin(b: Binding) -> bool {
    b.kind == 4 && b.selector == 0 && b.cloexec == 0
}
impl Console {
    pub(super) const NEW: Self = Self {
        group: [None; 2],
        interrupted: false,
        waiting: false,
        escaped: false,
        closed: false,
        bytes: [0; 128],
        len: 0,
    };
    pub(super) fn active(&self) -> bool {
        self.group[0].is_some()
    }
    pub(super) fn contains(&self, id: Identity) -> bool {
        self.group.iter().flatten().any(|m| m.id == id)
    }
    pub(super) fn can_join(&self, member: Member) -> bool {
        if self.closed || self.interrupted || self.waiting || self.group[1].is_some() {
            return false;
        }
        match self.group[0] {
            None => true,
            Some(first) => first.id != member.id && (first.feeds(member) ^ member.feeds(first)),
        }
    }
    pub(super) fn joined(&mut self, member: Member) {
        self.group[usize::from(self.active())] = Some(member);
    }
    // The startup write precedes the tool's kernel-ready call. Announce
    // the pair only once, after both exact generations acknowledge startup.
    pub(super) fn ready(&mut self, id: Identity) -> bool {
        let Some(member) = self.group.iter_mut().flatten().find(|m| m.id == id) else {
            return false;
        };
        if member.ready {
            return false;
        }
        member.ready = true;
        self.group.iter().all(|m| m.is_some_and(|m| m.ready))
    }
    fn latch_interrupt(&mut self) {
        // Keep group interrupts out of the single-reader line discipline
        // while a sibling is still starting.
        self.waiting = true;
        self.len = 0;
    }
    pub(super) fn detached(&mut self, id: Identity) {
        if self.group[0].is_some_and(|m| m.id == id) {
            self.group[0] = self.group[1].take();
        } else if self.group[1].is_some_and(|m| m.id == id) {
            self.group[1] = None;
        }
        if !self.active() {
            self.interrupted = false;
            self.waiting = false;
        }
    }
    pub(super) fn reader(&self, id: Identity) -> bool {
        !self.closed
            && if self.active() {
                self.group
                    .iter()
                    .flatten()
                    .any(|m| m.terminal && m.id == id)
            } else {
                id.slot == 1 && id.epoch == 1
            }
    }
    pub(super) fn read(&mut self, out: &mut [u8]) -> i64 {
        if self.waiting || self.len == 0 {
            return -11;
        }
        out[0] = self.bytes[0];
        self.bytes.copy_within(1..self.len, 0);
        self.len -= 1;
        1
    }
    // Only incoming frames are decoded. Output cannot issue a disconnect.
    fn receive(&mut self, data: &[u8]) -> Result<(), i64> {
        if self.closed {
            return Err(-28);
        }
        for &b in data {
            if self.escaped {
                self.escaped = false;
                match b {
                    0 => {
                        self.closed = true;
                        self.len = 0;
                        self.bytes.fill(0);
                        break;
                    }
                    255 => (),
                    _ => return Err(-22),
                }
            } else if b == 255 {
                self.escaped = true;
                continue;
            }
            if self.len == self.bytes.len() {
                // One further control byte can always interrupt a full tool
                // queue. Never drop ordinary input or silently wedge the link.
                if b != 3 || !self.active() {
                    return Err(-75);
                }
                self.len = 0;
            }
            self.bytes[self.len] = b;
            self.len += 1;
        }
        Ok(())
    }
}

impl<K: AppControl> Runtime<K> {
    // Sample between complete IPC operations, including when a tool computes.
    pub(super) fn poll_console(&mut self) -> Result<bool, i64> {
        let mut bytes = [0; 16];
        let room = bytes
            .len()
            .min(self.console.bytes.len() - self.console.len)
            .max(1);
        let mut progress = false;
        if self.console.active() || self.console.len == 0 {
            self.budget.before(&mut self.kernel)?;
            let n = self.kernel.serial(false, &mut bytes[..room]);
            if n > 0 && n as usize <= room {
                self.console.receive(&bytes[..n as usize])?;
                progress = true;
            } else if n != -11 && n != 0 {
                return Err(if n < 0 { n } else { -5 });
            }
        }
        if self.console.closed {
            self.tty.as_mut().ok_or(-9)?.0.disconnect();
            // Confirm stop, settlement and stale handles before retirement.
            let root = self.id(0)?;
            for _ in 0..PEER_COUNT {
                let (id, parent) = self.tree.disconnect_next(root)?;
                let i = id.slot as usize - 1;
                let p = self.tree.peer(id)?;
                if p.phase != Phase::Settled {
                    zero(self.ctl(0x20007, id.handle, 0)?.0)?;
                    if !self.terminal(i)? {
                        return Err(-5);
                    }
                }
                let Some(parent) = parent else {
                    return Ok(true);
                };
                self.tree.reaped(parent, id)?;
                self.peers[i] = Peer::EMPTY;
            }
            return Err(-5);
        }
        if !self.console.active()
            || self.console.interrupted
            || !self.console.waiting && !self.console.bytes[..self.console.len].contains(&3)
        {
            return Ok(progress);
        }

        let (tty, refs, caller, _) = self.tty.as_ref().ok_or(-9)?;
        if !self.console.waiting
            && !tty
                .mode_state(*caller, &refs.stdin)
                .map_err(tty_errno)?
                .0
                .signals
        {
            return Ok(progress);
        }
        if !self.console.waiting {
            self.console.latch_interrupt();
            // Retain the last control step in the bounded dispatch diagnostic.
            self.note_request(0xf0, 0);
        }
        // Preflight the entire group before any post. The snapshot survives
        // synchronous terminal settlement and removal of the first member.
        let group = self.console.group;
        let mut live = [false; 2];
        for (i, member) in group.iter().enumerate() {
            let Some(Member { id, .. }) = *member else {
                continue;
            };
            let peer = self.tree.peer(id)?;
            if peer.phase != Phase::Ready
                || peer.role != Role::Tool
                || peer.parent != self.id(0)?.pid
            {
                return Err(-13);
            }
            match self.ctl(0x20001, id.handle, 0)? {
                (0, 1, 0) => live[i] = true,
                (0, 0, 0) => return Ok(progress),
                (n, _, _) if n > 0 => (),
                _ => return Err(-5),
            }
        }
        self.console.waiting = false;
        self.tty.as_mut().ok_or(-9)?.0.retire_buffered_io();
        for (member, ready) in group.into_iter().zip(live) {
            let Some(Member { id, .. }) = member else {
                continue;
            };
            if !ready {
                continue;
            }
            self.budget.before(&mut self.kernel)?;
            let post = self.kernel.terminal_sigint(id.handle, true);
            self.note_request(0xf1, post as u32);
            match post {
                0 | -3 => (),
                1..=3 => self.console.interrupted = true,
                n => return Err(if n < 0 { n } else { -5 }),
            }
            if matches!(post, 3 | -3) && !self.terminal(id.slot as usize - 1)? {
                return Err(-5);
            }
        }
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn member(id: Identity) -> Member {
        Member {
            id,
            terminal: false,
            ready: false,
            read: 0,
            write: 0,
        }
    }

    #[test]
    fn ordinary_build_commands_cannot_inherit_pipeline_stdio() {
        let mut plan = Plan {
            identity: Identity::admitted(1, 1, 0xb0000102).unwrap(),
            shell: 0,
            parent: 0,
            generation: 1,
            bindings: [Binding::default(); 16],
            sources: [Source::default(); SOURCE_COUNT],
            history: [0; PIPE_COUNT],
        };
        assert!(ordinary_streams(&plan));
        for index in 0..3 {
            plan.bindings[index].kind = 2;
            assert!(!ordinary_streams(&plan));
            plan.bindings[index].kind = 3;
            assert!(ordinary_streams(&plan));
        }
        // Zsh synchronization pipe aliases outside stdio remain usable.
        plan.bindings[3].kind = 2;
        assert!(ordinary_streams(&plan));
    }
    #[test]
    fn development_terminal_commands_preserve_compiler_scope() {
        for path in [b"/pkg/bytecount".as_slice(), b"/pkg/wc"] {
            assert!(command(path));
        }
        for path in [b"/pkg/grep".as_slice(), b"/pkg/cut"] {
            assert_eq!(command(path), !cfg!(fs_development_cc));
        }
        for path in [
            b"/bin/cc".as_slice(),
            b"/pkg/make",
            b"/bin/run",
            b"/home/wc",
        ] {
            assert!(!command(path));
        }
    }
    #[test]
    fn development_pipeline_requires_opposite_current_ends_and_reclaims_in_either_order() {
        let mut c = Console::NEW;
        let a = Member {
            terminal: true,
            write: 0x79000102,
            ..member(Identity::admitted(2, 1, 0xb0000103).unwrap())
        };
        let b = Member {
            read: 0x79000101,
            ..member(Identity::admitted(3, 1, 0xb0000104).unwrap())
        };
        assert!(c.can_join(b));
        c.joined(b);
        assert!(!c.can_join(Member {
            write: 0x79000202,
            ..a
        }));
        assert!(!c.can_join(Member {
            write: 0x79010102,
            ..a
        }));
        assert!(!c.can_join(Member { write: 0, ..a }));
        assert!(c.can_join(a));
        c.joined(a);
        assert!(c.reader(a.id));
        assert!(!c.reader(b.id));
        assert!(!c.ready(a.id));
        c.receive(&[3]).unwrap();
        c.latch_interrupt();
        c.receive(b"z").unwrap();
        assert_eq!(c.read(&mut [0]), -11);
        assert!(c.waiting);
        assert!(c.ready(b.id));
        assert!(!c.ready(a.id));
        assert!(!c.ready(b.id));
        c.waiting = false;
        assert!(!c.can_join(a));
        c.interrupted = true;
        c.detached(b.id);
        assert!(c.interrupted && c.contains(a.id) && !c.can_join(b));
        c.detached(a.id);
        assert!(!c.active() && !c.interrupted);
        c.joined(a);
        assert!(c.can_join(b));
        c.joined(b);
        c.detached(b.id);
        assert!(c.reader(a.id));
    }

    #[test]
    fn development_console_escapes_and_latches_disconnect() {
        let mut console = Console::NEW;
        console.receive(&[4, 255]).unwrap();
        console.receive(&[255, 0]).unwrap();
        let mut byte = [0];
        for expected in [4, 255, 0] {
            assert_eq!(console.read(&mut byte), 1);
            assert_eq!(byte, [expected]);
        }
        assert_eq!(console.read(&mut byte), -11);
        console.receive(&[1, 255, 0, 9]).unwrap();
        assert!(console.closed);
        assert_eq!(console.read(&mut byte), -11);
        assert!(console.receive(&[3]).is_err());
        let mut fresh = Console::NEW;
        assert!(fresh.receive(&[255, 6]).is_err());
    }

    #[test]
    fn development_full_foreground_queue_observes_interrupt_disconnect_or_overflow() {
        let mut c = Console::NEW;
        c.joined(member(Identity::admitted(2, 1, 0xb0000103).unwrap()));
        c.receive(&[1; 128]).unwrap();
        assert_eq!(c.receive(&[2]), Err(-75));
        c.receive(&[3]).unwrap();
        assert_eq!(&c.bytes[..c.len], &[3]);
        c.receive(&[1; 127]).unwrap();
        c.receive(&[255]).unwrap();
        c.receive(&[0]).unwrap();
        assert!(c.closed);
    }

    #[test]
    fn development_terminal_input_requires_the_current_group_and_grant() {
        let mut console = Console::NEW;
        let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
        let child = Identity::admitted(2, 1, 0xb0000103).unwrap();
        let next = Identity::admitted(2, 2, 0xb0000203).unwrap();
        assert!(console.reader(root));
        assert!(!console.reader(child));
        console.joined(member(child));
        assert!(!console.reader(child));
        console.detached(child);
        console.joined(Member {
            terminal: true,
            ..member(next)
        });
        console.detached(child);
        assert!(console.reader(next));
        assert!(!console.reader(root));
        assert!(!console.reader(child));
        console.detached(next);
        assert!(console.reader(root));
    }
}
