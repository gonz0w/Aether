// SPDX-License-Identifier: BSD-2-Clause
//! One serial session. Each foreground group has one generation-bound member.
use super::*;
pub(super) struct Console {
    pub(super) group: Option<Identity>,
    pub(super) input: bool,
    pub(super) interrupted: bool,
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
        group: None,
        input: false,
        interrupted: false,
        escaped: false,
        closed: false,
        bytes: [0; 128],
        len: 0,
    };
    pub(super) fn detached(&mut self, id: Identity) {
        if self.group == Some(id) {
            self.group = None;
            self.input = false;
            self.interrupted = false;
        }
    }
    pub(super) fn reader(&self, id: Identity) -> bool {
        !self.closed
            && match self.group {
                None => id.slot == 1 && id.epoch == 1,
                Some(member) => self.input && member == id,
            }
    }
    pub(super) fn read(&mut self, out: &mut [u8]) -> i64 {
        if self.len == 0 {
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
                if b != 3 || self.group.is_none() {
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
        if self.console.group.is_some() || self.console.len == 0 {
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
            for i in (0..PEER_COUNT).rev() {
                let Some(p) = self.tree.at(i) else { continue };
                let id = p.identity.ok_or(-9)?;
                if p.phase != Phase::Settled {
                    zero(self.ctl(0x20007, id.handle, 0)?.0)?;
                    if !self.terminal(i)? {
                        return Err(-5);
                    }
                }
                if i != 0 {
                    self.tree.reaped(self.id(0)?, id)?;
                    self.peers[i] = Peer::EMPTY;
                }
            }
            return Ok(true);
        }
        let Some(id) = self.console.group else {
            return Ok(progress);
        };
        if self.console.interrupted || !self.console.bytes[..self.console.len].contains(&3) {
            return Ok(progress);
        }

        let peer = self.tree.peer(id)?;
        if peer.phase != Phase::Ready || peer.role != Role::Tool || peer.parent != self.id(0)?.pid {
            return Err(-13);
        }
        let (tty, refs, caller, _) = self.tty.as_ref().ok_or(-9)?;
        if !tty
            .mode_state(*caller, &refs.stdin)
            .map_err(tty_errno)?
            .0
            .signals
        {
            return Ok(progress);
        }
        let state = self.ctl(0x20001, id.handle, 0)?;
        if state.0 > 0 {
            // Exit won the race. Never retarget a child's interrupt to Zsh.
            self.console.len = 0;
            return Ok(true);
        }
        if state != (0, 1, 0) {
            return if state == (0, 0, 0) {
                Ok(progress)
            } else {
                Err(-5)
            };
        }
        self.budget.before(&mut self.kernel)?;
        let post = self.kernel.terminal_sigint(id.handle, true);
        match post {
            0 | -3 => (),
            1..=3 => self.console.interrupted = true,
            n => return Err(if n < 0 { n } else { -5 }),
        }
        self.console.len = 0;
        self.tty.as_mut().ok_or(-9)?.0.retire_buffered_io();
        if matches!(post, 3 | -3) && !self.terminal(id.slot as usize - 1)? {
            return Err(-5);
        }
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
        c.group = Some(Identity::admitted(2, 1, 0xb0000103).unwrap());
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
        console.group = Some(child);
        assert!(!console.reader(child));
        console.detached(child);
        console.group = Some(next);
        console.input = true;
        console.detached(child);
        assert!(console.reader(next));
        assert!(!console.reader(root));
        assert!(!console.reader(child));
        console.detached(next);
        assert!(console.reader(root));
    }
}
