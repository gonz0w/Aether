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
// The master is the isolated XCB client. Only this owner holds the slave.
// TTY discipline and foreground-group authority stay in Terminal and Console.
#[cfg(native_development_desktop)]
pub(super) struct Pty {
    pub(super) attached: bool,
    pub(super) size: u32,
    #[cfg(fs_visible_roles)]
    pub(super) traced: bool,
    output: [u8; 128],
    pub(super) len: usize,
}
#[cfg(native_development_desktop)]
impl Pty {
    const NEW: Self = Self { attached: false, size: 0, #[cfg(fs_visible_roles)] traced: false, output: [0; 128], len: 0 };
    pub(super) fn attach(&mut self, size: u64) -> Result<(), i64> {
        if self.attached || !Self::valid_size(size) { return Err(-22); }
        *self = Self::NEW;
        self.attached = true;
        self.size = size as u32;
        Ok(())
    }
    fn valid_size(size: u64) -> bool {
        size >> 32 == 0 && (1..=120).contains(&(size & 65535)) && (1..=50).contains(&(size >> 16))
    }
    pub(super) fn write(&mut self, input: &[u8]) -> i64 {
        if !self.attached { return -32; }
        let n = input.len().min(self.output.len() - self.len);
        if n == 0 && !input.is_empty() { return -11; }
        self.output[self.len..self.len+n].copy_from_slice(&input[..n]);
        self.len += n;
        n as i64
    }
    fn packet(&self, refuse: bool) -> (u64, usize) {
        let n = self.len.min(7);
        let mut packet = (n as u64) << 56 | (u64::from(refuse) << 59);
        for i in 0..n { packet |= (self.output[i] as u64) << (8*i); }
        (packet, n)
    }
    fn accepted(&mut self, n: usize) {
        self.output.copy_within(n..self.len, 0);
        self.len -= n;
        self.output[self.len..].fill(0);
    }
}
#[cfg(native_development_desktop)]
type Tty = (serial_tty::Terminal, serial_tty::Bindings, serial_tty::Caller, tty_mode::State);
#[cfg(native_development_desktop)]
pub(super) struct Dual {
    pub(super) active: bool,
    pub(super) started: bool,
    pub(super) exited: u8,
    current: usize,
    pub(super) swapped: bool,
    size: u32,
    ttys: [Option<Tty>; 2],
    consoles: [Console; 2],
}
#[cfg(native_development_desktop)]
impl Dual {
    pub(super) const NEW: Self = Self { active: false, started: false, exited: 0, current: 0,
        swapped: false, size: 0, ttys: [None, None], consoles: [Console::NEW, Console::NEW] };
    fn dimensions(word: u64) -> Result<(usize, u32, u8), i64> {
        let size = word as u32;
        if word >> 35 != 0 || !Pty::valid_size(u64::from(size)) { return Err(-5); }
        Ok((((word >> 32) & 1) as usize, size, ((word >> 33) & 3) as u8))
    }
}
pub(super) struct Console {
    owner: Option<Identity>,
    #[cfg(native_development_desktop)]
    pub(super) pty: Pty,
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
        owner: None,
        #[cfg(native_development_desktop)]
        pty: Pty::NEW,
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
    #[cfg(native_development_desktop)]
    pub(super) fn handoff(&mut self) -> Result<(), i64> {
        if self.pty.attached || self.active() || self.closed || self.interrupted || self.waiting || self.escaped {
            return Err(-16);
        }
        self.bytes.fill(0);
        self.len = 0;
        Ok(())
    }
    fn command_parent(&self, serial: Identity) -> u32 {
        self.owner.unwrap_or(serial).pid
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
                self.owner.map_or(id.slot == 1 && id.epoch == 1, |owner| owner == id)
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
    #[cfg(native_development_desktop)]
    #[inline(never)]
    pub(super) fn begin_dual(&mut self, info: u64) -> Result<(), i64> {
        let (current, size, closed) = Dual::dimensions(info)?;
        if self.dual.active { return Err(-16); }
        if closed != 0 { return Err(-5); }
        self.dual = Dual::NEW;
        self.dual.active = true;
        self.dual.current = current;
        self.dual.size = size;
        Ok(())
    }
    #[cfg(native_development_desktop)]
    #[inline(never)]
    pub(super) fn open_graphical_tty(&mut self, index: usize, id: Identity) -> Result<(), i64> {
        if index >= 2 || !self.dual.active || self.dual.ttys[index].is_some() { return Err(-16); }
        let who = serial_tty::Caller { identity: id.handle, generation: id.epoch as u64 };
        let (mut terminal, refs) = serial_tty::Terminal::admit(id.handle, who,
            [serial_tty::Rights::READ.union(serial_tty::Rights::MODE), serial_tty::Rights::WRITE, serial_tty::Rights::WRITE],
            serial_tty::Mode::IMMEDIATE).map_err(tty_errno)?;
        let mode = tty_mode::State::admit(&mut terminal, &refs, who)?;
        self.dual.ttys[index] = Some((terminal, refs, who, mode));
        self.dual.consoles[index].owner = Some(id);
        self.dual.consoles[index].pty.attach(u64::from(self.dual.size))
    }
    #[cfg(native_development_desktop)]
    #[inline(never)]
    pub(super) fn swap_graphical(&mut self, index: usize) {
        core::mem::swap(&mut self.tty, &mut self.dual.ttys[index]);
        core::mem::swap(&mut self.console, &mut self.dual.consoles[index]);
        self.dual.swapped = !self.dual.swapped;
    }
    #[cfg(native_development_desktop)]
    #[inline(never)]
    pub(super) fn poll_dual(&mut self) -> Result<bool, i64> {
        if !self.dual.active || self.dual.swapped { return Err(-16); }
        let current = self.dual.current;
        // A shell can exit with final output pending. Advertise its exit only
        // after every byte has reached its own master.
        self.swap_graphical(current);
        let flushed = self.flush_current_pty();
        self.swap_graphical(current);
        flushed?;
        let mut advertised = self.dual.exited;
        for index in 0..2 {
            if self.dual.consoles[index].pty.len != 0 ||
                self.dual.ttys[index].as_ref().is_some_and(|t| t.0.output_pending()) {
                advertised &= !(1 << index);
            }
        }
        let console = &self.dual.consoles[current];
        let (packet, count) = console.pty.packet(console.len == console.bytes.len());
        let result = self.ctl(0x2801b, 0xa001, packet | (u64::from(advertised) << 60))?;
        if result.0 == 3 {
            self.dual.consoles[current].pty.accepted(count);
            let (index, size, closed) = Dual::dimensions(result.2)?;
            if result.1 > 256 { return Err(-5); }
            self.dual.current = index;
            self.dual.size = size;
            for i in 0..2 {
                if closed & (1 << i) != 0 && self.dual.exited & (1 << i) == 0 {
                    self.stop_graphical_shell(i)?;
                }
            }
            self.swap_graphical(index);
            let update = (|| {
                if self.dual.exited & (1 << index) != 0 { return Ok(false); }
                self.console.pty.size = size;
                self.flush_current_pty()?;
                if result.1 != 0 {
                    if self.console.len == self.console.bytes.len() { return Err(-5); }
                    self.console.bytes[self.console.len] = (result.1 - 1) as u8;
                    self.console.len += 1;
                }
                self.poll_console()
            })();
            self.swap_graphical(index);
            return update.map(|progress| progress || count != 0 || result.1 != 0);
        }
        self.finish_dual(result)
    }
    #[cfg(native_development_desktop)]
    pub(super) fn finish_dual(&mut self, result: Status) -> Result<bool, i64> {
        #[cfg(native_interactive)]
        let elapsed_deadline = self.budget.lifetime.deadline();
        #[cfg(native_interactive)]
        {
            self.budget.observe(&mut self.kernel)?;
            self.budget.lifetime.stop(result.1)?;
            self.budget.observe(&mut self.kernel)?;
        }
        let finished = (|| {
        if (!cfg!(native_interactive) && result.1 != 0) || result.2 != 0 || !matches!(result.0, 0 | 1 | 130 | -32) { return Err(-5); }
        for index in 0..2 {
            if self.dual.exited & (1 << index) == 0 { self.stop_graphical_shell(index)?; }
        }
        self.dual = Dual::NEW;
        self.console.handoff()?;
        self.tty.as_mut().ok_or(-9)?.0.retire_buffered_io();
        if result.0 == -32 { self.console.closed = true; }
        let mut reply = [0; 32];
        reply[4..8].copy_from_slice(&0x18u32.to_le_bytes());
        if result.0 < 0 { reply[..4].copy_from_slice(&(result.0 as i32).to_le_bytes()); }
        else { reply[8..12].copy_from_slice(&(result.0 as u32).to_le_bytes()); }
        self.io(0, &mut reply, true)?;
        Ok(true)
        })();
        #[cfg(native_interactive)]
        self.budget.lifetime.restore(elapsed_deadline);
        finished
    }
    #[cfg(native_development_desktop)]
    #[inline(never)]
    fn flush_current_pty(&mut self) -> Result<(), i64> {
        let (terminal, _, who, _) = self.tty.as_mut().ok_or(-9)?;
        let pty = &mut self.console.pty;
        match terminal.flush_output(*who, |_, bytes| development::completion(pty.write(bytes), bytes.len())) {
            Ok(()) | Err(serial_tty::Error::WouldBlock) => Ok(()),
            Err(error) => Err(tty_errno(error)),
        }
    }
    #[cfg(native_development_desktop)]
    pub(super) fn poll_pty(&mut self) -> Result<bool, i64> {
        let refuse = self.console.len == self.console.bytes.len();
        let (packet, count) = self.console.pty.packet(refuse);
        let result = self.ctl(0x2801b, 0xa001, packet)?;
        if result.0 == 2 {
            if result.1 > 256 || !Pty::valid_size(result.2) || refuse && result.1 != 0 { return Err(-5); }
            self.console.pty.accepted(count);
            self.console.pty.size = result.2 as u32;
            self.flush_current_pty()?;
            if result.1 != 0 {
                // PTY bytes are unframed and cannot issue serial controls.
                self.console.bytes[self.console.len] = (result.1 - 1) as u8;
                self.console.len += 1;
            }
            return Ok(count != 0 || result.1 != 0);
        }
        if result.1 != 0 || result.2 != 0 || !matches!(result.0, 0 | 1 | 130 | -32) { return Err(-5); }
        self.console.pty = Pty::NEW;
        self.console.len = 0;
        self.console.bytes.fill(0);
        self.tty.as_mut().ok_or(-9)?.0.retire_buffered_io();
        if result.0 == -32 {
            self.console.closed = true;
        } else {
            // Cancel a partial ZLE edit or foreground read before serial resumes.
            self.console.bytes[0] = 3;
            self.console.len = 1;
        }
        Ok(true)
    }
    // Sample between complete IPC operations, including when a tool computes.
    pub(super) fn poll_console(&mut self) -> Result<bool, i64> {
        #[cfg(native_development_desktop)]
        let pty = self.console.pty.attached;
        #[cfg(not(native_development_desktop))]
        let pty = false;
        let mut bytes = [0; 16];
        let room = bytes
            .len()
            .min(self.console.bytes.len() - self.console.len)
            .max(1);
        let mut progress = false;
        #[cfg(native_development_desktop)]
        if pty && !self.dual.active { progress = self.poll_pty()?; }
        if !pty && (self.console.active() || self.console.len == 0) {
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
        let parent_pid = self.console.command_parent(self.id(0)?);
        let mut live = [false; 2];
        for (i, member) in group.iter().enumerate() {
            let Some(Member { id, .. }) = *member else {
                continue;
            };
            let peer = self.tree.peer(id)?;
            if peer.phase != Phase::Ready
                || peer.role != Role::Tool
                || peer.parent != parent_pid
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

    #[cfg(native_development_desktop)]
    #[test]
    fn development_graphical_handoff_preserves_split_hangup_and_clears_plain_input() {
        let mut console = Console::NEW;
        console.receive(b"old input\xff").unwrap();
        assert!(console.len > 0 && console.escaped);
        assert_eq!(console.handoff(), Err(-16));
        assert!(console.len > 0 && console.escaped);
        console.receive(b"\0").unwrap();
        assert!(console.closed);
        assert_eq!(console.handoff(), Err(-16));
        console = Console::NEW;
        console.receive(b"old input").unwrap();
        console.handoff().unwrap();
        assert_eq!(console.read(&mut [0; 1]), -11);
        assert!(!console.escaped && console.bytes.iter().all(|&b| b == 0));
        console.closed = true;
        assert_eq!(console.handoff(), Err(-16));
        console.closed = false;
        console.waiting = true;
        assert_eq!(console.handoff(), Err(-16));
        console.waiting = false;
        console.interrupted = true;
        assert_eq!(console.handoff(), Err(-16));
    }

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

#[cfg(all(test, native_development_desktop))]
mod pty_tests {
    use super::*;
    #[test]
    fn development_first_writes_wait_for_their_own_master() {
        let mut panes = [Pty::NEW, Pty::NEW];
        for p in &mut panes {
            p.attach(42 | (17 << 16)).unwrap();
            assert_eq!(p.packet(false), (0, 0));
        }
        assert_eq!(panes[0].write(b"upper---"), 8);
        assert_eq!(panes[1].write(b"lower"), 5);
        for (i, bytes) in [(1, &b"lower"[..]), (0, b"upper--"), (0, b"-")] {
            let (packet, n) = panes[i].packet(false);
            assert_eq!(n, bytes.len());
            assert_eq!(packet >> 56, n as u64);
            assert_eq!(&packet.to_le_bytes()[..n], bytes);
            panes[i].accepted(n);
        }
        assert!(panes.iter().all(|p| p.len == 0));
    }
    #[test]
    fn pty_preserves_output_order_and_backpressure() {
        let mut console = Console::NEW;
        console.pty.attach(40 | (24 << 16)).unwrap();
        console.pty.write(b"retained");
        assert_eq!(console.handoff(), Err(-16));
        assert_eq!(console.pty.len, 8);
        let mut p = Pty::NEW;
        assert_eq!(p.write(b"x"), -32);
        p.attach(40 | (24 << 16)).unwrap();
        assert_eq!(p.write(&[65; 129]), 128);
        assert_eq!(p.write(b"B"), -11);
        let (packet, count) = p.packet(true);
        assert_eq!(count, 7);
        assert_eq!(packet, 0x0f41414141414141);
        p.accepted(7);
        assert_eq!(p.write(b"BCD"), 3);
        for _ in 0..17 { let (_, n) = p.packet(false); p.accepted(n); }
        let (packet, count) = p.packet(false);
        assert_eq!(count, 5);
        assert_eq!(packet & 0x00ffffffffffffff, u64::from_le_bytes([65,65,66,67,68,0,0,0]));
        p.accepted(count);
        assert_eq!(p.len, 0);
        assert!(p.output.iter().all(|&x| x == 0));
    }
    #[test]
    fn pty_pair_rejects_invalid_or_duplicate_attachment() {
        let mut p = Pty::NEW;
        for size in [0, 121 | (24 << 16), 40 | (51 << 16), (1u64 << 32) | 40 | (24 << 16)] {
            assert!(p.attach(size).is_err());
            assert!(!p.attached);
        }
        p.attach(40 | (24 << 16)).unwrap();
        p.write(b"old");
        assert!(p.attach(40 | (24 << 16)).is_err());
        assert_eq!(p.len, 3);
        p = Pty::NEW;
        p.attach(80 | (25 << 16)).unwrap();
        assert_eq!(p.packet(false), (0, 0));
    }
}

#[cfg(all(test, native_development_desktop))]
mod dual_tests {
    use super::*;

    #[test]
    fn master_metadata_is_bounded_and_each_console_has_its_own_reader() {
        assert_eq!(Dual::dimensions(40 | (24 << 16)), Ok((0, 40 | (24 << 16), 0)));
        assert_eq!(Dual::dimensions(80 | (25 << 16) | (1 << 32) | (3 << 33)),
                   Ok((1, 80 | (25 << 16), 3)));
        for invalid in [0, 121 | (1 << 16), 1 | (51 << 16), (1 << 35) | 40 | (24 << 16)] {
            assert_eq!(Dual::dimensions(invalid), Err(-5));
        }
        let first = Identity::admitted(2, 1, 0xb0000103).unwrap();
        let second = Identity::admitted(3, 1, 0xb0000104).unwrap();
        let mut dual = Dual::NEW;
        for (i, id) in [first, second].into_iter().enumerate() {
            dual.consoles[i].owner = Some(id);
            dual.consoles[i].pty.attach(40 | (24 << 16)).unwrap();
        }
        let serial = Identity::admitted(1, 1, 0xb0000102).unwrap();
        assert_eq!(Console::NEW.command_parent(serial), serial.pid);
        assert_eq!(dual.consoles[0].command_parent(serial), first.pid);
        assert_eq!(dual.consoles[1].command_parent(serial), second.pid);
        assert_ne!(dual.consoles[0].command_parent(serial), serial.pid);
        assert!(dual.consoles[0].reader(first));
        assert!(!dual.consoles[0].reader(second));
        assert!(!dual.consoles[1].reader(first));
        assert!(dual.consoles[1].reader(second));
        dual.consoles[0].receive(b"a").unwrap();
        dual.consoles[1].receive(b"b").unwrap();
        assert_eq!(dual.consoles[0].pty.write(b"one"), 3);
        assert_eq!(dual.consoles[1].pty.write(b"two"), 3);
        assert_ne!(dual.consoles[0].pty.packet(false).0, dual.consoles[1].pty.packet(false).0);
        let mut input = [0];
        assert_eq!(dual.consoles[0].read(&mut input), 1);
        assert_eq!(input, *b"a");
        assert_eq!(dual.consoles[1].read(&mut input), 1);
        assert_eq!(input, *b"b");
    }
}
