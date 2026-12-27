// SPDX-License-Identifier: BSD-2-Clause
//! Workstation resources owned by one dispatcher. Identities come from
//! authenticated channels and native observations. Labels grant nothing.
use super::pipe as pipes;
#[path = "development_pty.rs"]
mod pty;
use pipes::{Caller, Outcome, SESSION_PEERS, SessionPipe};
use pty::Pty;

pub const TERMINALS: usize = 16;
pub const PIPES: usize = 32;
pub const PROCESS_GENERATIONS: u32 = 15;
const EACCES: i32 = -13;
const EBADF: i32 = -9;
const EBUSY: i32 = -16;
const EINVAL: i32 = -22;
const ENOSPC: i32 = -28;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Identity {
    domain: u8,
    generation: u32,
    handle: u64,
}
impl Identity {
    /// Canonical representation only. The owner must already hold its channel.
    pub fn observed(domain: u8, generation: u32, handle: u64) -> Result<Self, i32> {
        if domain == 0
            || domain == 6
            || domain >= 128
            || generation == 0
            || generation > PROCESS_GENERATIONS
        {
            return Err(EINVAL);
        }
        if handle != 0xb0000000 | (u64::from(generation) << 8) | (u64::from(domain) + 1) {
            return Err(EBADF);
        }
        Ok(Self {
            domain,
            generation,
            handle,
        })
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Session {
    ordinal: usize,
    generation: u32,
}
impl Session {
    pub fn ordinal(self) -> usize {
        self.ordinal
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Pipe {
    object: usize,
    session: Session,
    generation: u32,
    reader: u32,
    writer: u32,
}
impl Pipe {
    pub fn object(self) -> usize {
        self.object
    }
    pub fn reader(self) -> u32 {
        self.reader
    }
    pub fn writer(self) -> u32 {
        self.writer
    }
}
#[derive(Clone, Debug, PartialEq, Eq)]
struct Slot {
    session: Option<Session>,
    shell: Option<Identity>,
    master: Option<Identity>,
    generations: u32,
    last_shell: u32,
    last_master: u32,
    pty: Pty,
    input: [u8; 128],
    input_len: usize,
}
impl Slot {
    const NEW: Self = Self {
        session: None,
        shell: None,
        master: None,
        generations: 0,
        last_shell: 0,
        last_master: 0,
        pty: Pty::NEW,
        input: [0; 128],
        input_len: 0,
    };
}
#[derive(Clone, Debug, PartialEq, Eq)]
struct PipeCell {
    owner: Option<Session>,
    pipe: SessionPipe,
}
#[cfg_attr(test, derive(Clone, Debug, PartialEq, Eq))]
pub struct Bank {
    slots: [Slot; TERMINALS],
    pipes: [PipeCell; PIPES],
}
impl Default for Bank {
    fn default() -> Self {
        Self::new()
    }
}
impl Bank {
    pub fn new() -> Self {
        Self {
            slots: core::array::from_fn(|_| Slot::NEW),
            pipes: core::array::from_fn(|_| PipeCell {
                owner: None,
                pipe: SessionPipe::new(),
            }),
        }
    }
    fn slot(&self, session: Session) -> Result<&Slot, i32> {
        self.slots
            .get(session.ordinal)
            .filter(|slot| slot.session == Some(session))
            .ok_or(EBADF)
    }
    fn shell(&self, session: Session, caller: Identity) -> Result<(), i32> {
        if self.slot(session)?.shell == Some(caller) {
            Ok(())
        } else {
            Err(EACCES)
        }
    }
    fn master(&self, session: Session, caller: Identity) -> Result<(), i32> {
        if self.slot(session)?.master == Some(caller) {
            Ok(())
        } else {
            Err(EACCES)
        }
    }
    fn cell(&self, session: Session, pipe: Pipe) -> Result<usize, i32> {
        self.slot(session)?;
        if pipe.session != session {
            return Err(EACCES);
        }
        self.pipes
            .get(pipe.object)
            .filter(|cell| {
                cell.owner == Some(session) && cell.pipe.generations() == pipe.generation
            })
            .map(|_| pipe.object)
            .ok_or(EBADF)
    }
    fn free_pipe(&self) -> Result<usize, i32> {
        self.pipes
            .iter()
            .position(|cell| {
                cell.owner.is_none() && cell.pipe.generations() < SessionPipe::creation_limit()
            })
            .ok_or(ENOSPC)
    }
    fn prepare_pipe(&self, object: usize, session: Session) -> Result<(PipeCell, Pipe), i32> {
        let mut cell = self.pipes[object].clone();
        let mut frame = [0; 32];
        frame[..4].copy_from_slice(&82u32.to_le_bytes());
        frame[4..8].copy_from_slice(&pipes::FACTORY.to_le_bytes());
        frame[8..12].copy_from_slice(&1u32.to_le_bytes());
        let Outcome::Reply(reply) = cell.pipe.request(Caller::Parent, &frame) else {
            return Err(EBUSY);
        };
        let word = |i| u32::from_le_bytes(reply[i..i + 4].try_into().unwrap());
        if word(0) != 0 {
            return Err(word(0) as i32);
        }
        cell.owner = Some(session);
        let token = Pipe {
            object,
            session,
            generation: word(4),
            reader: word(8),
            writer: word(12),
        };
        Ok((cell, token))
    }
    /// Bind the exact kernel-selected pair. Ordinals map to master domain
    /// 7+2*n and shell domain 8+2*n, after the five services and supervisor.
    pub fn admit(
        &mut self,
        ordinal: usize,
        shell: Identity,
        master: Identity,
        dimensions: u64,
    ) -> Result<(Session, Pipe), i32> {
        let slot = self.slots.get(ordinal).ok_or(ENOSPC)?;
        if slot.session.is_some() {
            return Err(EBUSY);
        }
        if master.domain as usize != 7 + 2 * ordinal || shell.domain as usize != 8 + 2 * ordinal {
            return Err(EACCES);
        }
        if slot.generations == PROCESS_GENERATIONS {
            return Err(ENOSPC);
        }
        if shell.generation <= slot.last_shell || master.generation <= slot.last_master {
            return Err(EBADF);
        }
        let object = self.free_pipe()?;
        let session = Session {
            ordinal,
            generation: slot.generations + 1,
        };
        let mut pty = Pty::NEW;
        pty.attach(dimensions).map_err(|e| e as i32)?;
        let (cell, pipe) = self.prepare_pipe(object, session)?;
        // Every failure precedes publication of either resource.
        self.pipes[object] = cell;
        self.slots[ordinal] = Slot {
            session: Some(session),
            shell: Some(shell),
            master: Some(master),
            generations: session.generation,
            last_shell: shell.generation,
            last_master: master.generation,
            pty,
            input: [0; 128],
            input_len: 0,
        };
        Ok((session, pipe))
    }
    pub fn allocate_pipe(&mut self, session: Session, shell: Identity) -> Result<Pipe, i32> {
        self.shell(session, shell)?;
        let object = self.free_pipe()?;
        let (cell, pipe) = self.prepare_pipe(object, session)?;
        self.pipes[object] = cell;
        Ok(pipe)
    }
    pub fn write_output(
        &mut self,
        session: Session,
        shell: Identity,
        input: &[u8],
    ) -> Result<usize, i32> {
        self.shell(session, shell)?;
        let result = self.slots[session.ordinal].pty.write(input);
        if result < 0 {
            Err(result as i32)
        } else {
            Ok(result as usize)
        }
    }
    pub fn peek_output(&self, session: Session, master: Identity) -> Result<(u64, usize), i32> {
        self.master(session, master)?;
        Ok(self.slots[session.ordinal].pty.packet(false))
    }
    /// Call after this master accepted the returned packet.
    pub fn accept_output(
        &mut self,
        session: Session,
        master: Identity,
        count: usize,
    ) -> Result<(), i32> {
        self.master(session, master)?;
        let pty = &mut self.slots[session.ordinal].pty;
        if count > pty.len.min(7) {
            return Err(EINVAL);
        }
        pty.accepted(count);
        Ok(())
    }
    pub fn write_input(
        &mut self,
        session: Session,
        master: Identity,
        input: &[u8],
    ) -> Result<usize, i32> {
        self.master(session, master)?;
        let slot = &mut self.slots[session.ordinal];
        let n = input.len().min(slot.input.len() - slot.input_len);
        if n == 0 && !input.is_empty() {
            return Err(-11);
        }
        slot.input[slot.input_len..slot.input_len + n].copy_from_slice(&input[..n]);
        slot.input_len += n;
        Ok(n)
    }
    pub fn read_input(
        &mut self,
        session: Session,
        shell: Identity,
        output: &mut [u8],
    ) -> Result<usize, i32> {
        self.shell(session, shell)?;
        let slot = &mut self.slots[session.ordinal];
        if slot.input_len == 0 && !output.is_empty() {
            return Err(-11);
        }
        let n = output.len().min(slot.input_len);
        output[..n].copy_from_slice(&slot.input[..n]);
        slot.input.copy_within(n..slot.input_len, 0);
        slot.input_len -= n;
        slot.input[slot.input_len..].fill(0);
        Ok(n)
    }
    pub fn resize(
        &mut self,
        session: Session,
        master: Identity,
        dimensions: u64,
    ) -> Result<(), i32> {
        self.master(session, master)?;
        if !Pty::valid_size(dimensions) {
            return Err(EINVAL);
        }
        self.slots[session.ordinal].pty.size = dimensions as u32;
        Ok(())
    }
    pub fn dimensions(&self, session: Session, shell: Identity) -> Result<u32, i32> {
        self.shell(session, shell)?;
        Ok(self.slots[session.ordinal].pty.size)
    }
    /// Resolve the opaque Pipe from the owner's descriptor table. The raw
    /// reader/writer words are local to that object, never lookup keys.
    /// Authenticated channel identity only. The dispatcher retains pending
    /// frames and completed replies. Never replay a Reply after lost delivery.
    pub fn pipe_request(
        &mut self,
        session: Session,
        caller: Identity,
        pipe: Pipe,
        frame: &[u8; 32],
    ) -> Result<Outcome, i32> {
        let object = self.cell(session, pipe)?;
        self.shell(session, caller)?;
        Ok(self.pipes[object].pipe.request(Caller::Parent, frame))
    }
    // Only the permanent parent participates. No other holders can be
    // staged. A valid cell always has a live parent and an active pipe,
    // including after both ends close, until we retire the object here.
    fn release_cell(cell: &mut PipeCell) {
        let (generation, held) = cell.pipe.view_v1(Caller::Parent).unwrap();
        cell.pipe
            .commit_exec(Caller::Parent, generation, held, [false; 2])
            .unwrap();
        assert!(cell.pipe.retire_if_idle([false; SESSION_PEERS]));
        cell.owner = None;
    }
    /// Transport must have no pending frame or undelivered reply.
    pub fn release_pipe(
        &mut self,
        session: Session,
        shell: Identity,
        pipe: Pipe,
        transport_pending: bool,
    ) -> Result<(), i32> {
        self.shell(session, shell)?;
        let object = self.cell(session, pipe)?;
        if transport_pending {
            return Err(EBUSY);
        }
        Self::release_cell(&mut self.pipes[object]);
        Ok(())
    }
    /// Both exact clients have confirmed terminal observations. Pending
    /// transport keeps the entire session unreclaimed.
    pub fn confirmed_terminal(
        &mut self,
        session: Session,
        shell: Identity,
        master: Identity,
        transport_pending: [bool; PIPES],
    ) -> Result<(), i32> {
        self.shell(session, shell)?;
        self.master(session, master)?;
        for (cell, pending) in self.pipes.iter().zip(transport_pending) {
            if cell.owner == Some(session) && pending {
                return Err(EBUSY);
            }
        }
        for cell in &mut self.pipes {
            if cell.owner == Some(session) {
                Self::release_cell(cell);
            }
        }
        let old = &self.slots[session.ordinal];
        self.slots[session.ordinal] = Slot {
            generations: old.generations,
            last_shell: old.last_shell,
            last_master: old.last_master,
            ..Slot::NEW
        };
        Ok(())
    }
    pub fn occupancy(&self) -> (usize, usize) {
        (
            self.slots
                .iter()
                .filter(|slot| slot.session.is_some())
                .count(),
            self.pipes
                .iter()
                .filter(|cell| cell.owner.is_some())
                .count(),
        )
    }
}

#[cfg(test)]
#[path = "workstation_terminal_tests.rs"]
mod tests;
