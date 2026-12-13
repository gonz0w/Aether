// SPDX-License-Identifier: BSD-2-Clause
//! Read scheduling for the isolated demonstration only. Do not synthesize
//! requests or replies, change grants, or suspend packet and timer work.
use super::REQUEST_READER;
use Turn::*;
use core::cell::Cell;

#[derive(Clone, Copy, Default)]
enum Turn {
    #[default]
    Deny,
    InspectEmpty,
    Install,
    Open,
    Reject,
    Datagrams,
    InspectBoth,
    RemoveUdp,
    Echo,
    InspectTcp,
    BlockTcp,
    InspectBlocked,
    Quiet,
    Finish,
}

#[derive(Default)]
pub(super) struct Schedule {
    turn: Cell<Turn>,
    opcode: Cell<u8>,
    since: Cell<Option<u64>>,
}

impl Schedule {
    pub(super) fn permits(&self, reader: u64) -> bool {
        let selected = match self.turn.get() {
            Deny | Open | Datagrams | Echo | Finish => REQUEST_READER,
            Install | Reject | RemoveUdp | BlockTcp => 0xd1040101,
            InspectEmpty | InspectBoth | InspectTcp | InspectBlocked => 0xd1060101,
            Quiet => return false,
        };
        reader == selected
    }

    // Administration ends with Commit, inspection with Query. The service
    // consumes the complete record in this turn. Reply writes are never gated.
    pub(super) fn control(&self, tail: &[u8], n: usize) {
        if tail.len() == 16 {
            self.opcode.set(tail[0]);
        }
        if n == tail.len() {
            let next = match (self.turn.get(), self.opcode.get()) {
                (InspectEmpty, 4) => Install,
                (Install, 3) => Open,
                (Reject, 3) => Datagrams,
                (InspectBoth, 4) => RemoveUdp,
                (RemoveUdp, 3) => Echo,
                (InspectTcp, 4) => BlockTcp,
                (BlockTcp, 3) => InspectBlocked,
                (InspectBlocked, 4) => Quiet,
                _ => return,
            };
            self.turn.set(next);
        }
    }

    // These requests are processed before the next control turn. Only the
    // application checks their results. It cannot provide a policy record.
    pub(super) fn application(&self, r: &[u8; 32]) {
        let next = match (self.turn.get(), r[3], r[0]) {
            (Deny, 0, 1) => InspectEmpty,
            (Open, 1, 1) if r[7] == 1 => Reject,
            (Datagrams, 1, 2) if r[2] == 7 => InspectBoth,
            (Echo, 0, 5) => InspectTcp,
            _ => return,
        };
        self.turn.set(next);
    }

    pub(super) fn advance(&self, now: u64) {
        if matches!(self.turn.get(), Quiet) {
            match self.since.get() {
                None => self.since.set(Some(now)),
                // Outlast the live socket's three-second timeout while the
                // ordinary service loop and the peer oracle remain active.
                Some(start) if now.saturating_sub(start) >= 350 => self.turn.set(Finish),
                _ => (),
            }
        }
    }
}
