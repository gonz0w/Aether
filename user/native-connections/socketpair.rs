// SPDX-License-Identifier: BSD-2-Clause
//! Owner-local connected stream core. Caller must come from the authenticated
//! dispatcher. This module has no application wire format or descriptor table.
use super::pipe::Caller;

const CAPACITY: usize = 32;
const TRANSFER: usize = 16;
const REFERENCES: usize = 4;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Access,
    Again,
    Pipe,
    Busy,
    Full,
    Exhausted,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Io {
    Ready(usize),
    /// Blocking mode needs dispatcher waiting. No bytes or pending request are retained.
    Wait,
}

/// Owner-issued reference. Private fields prevent construction outside this module.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Reference {
    object: u64,
    slot: usize,
    serial: u64,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Binding {
    caller: Caller,
    endpoint: usize,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Slot {
    serial: u64,
    binding: Option<Binding>,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Queue {
    bytes: [u8; CAPACITY],
    head: usize,
    len: usize,
}
const EMPTY: Queue = Queue {
    bytes: [0; CAPACITY],
    head: 0,
    len: 0,
};

/// One pair within the existing connection owner. The owner serializes access.
/// `object` must be a unique nonzero identity for this owner's lifetime. Never
/// copy an active Pair into another authoritative owner or reset retired serials.
#[cfg_attr(test, derive(Clone))]
#[derive(Debug, PartialEq, Eq)]
pub struct Pair {
    object: u64,
    slots: [Slot; REFERENCES],
    // Queue n holds data sent by endpoint n for its peer.
    queues: [Queue; 2],
    nonblocking: [bool; 2],
}

impl Pair {
    pub const fn new(object: u64) -> Self {
        assert!(object != 0);
        Self {
            object,
            slots: [Slot {
                serial: 0,
                binding: None,
            }; REFERENCES],
            queues: [EMPTY; 2],
            nonblocking: [true; 2],
        }
    }
    fn lookup(&self, caller: Caller, reference: Reference) -> Result<usize, Error> {
        if reference.object != self.object {
            return Err(Error::Access);
        }
        let slot = self.slots.get(reference.slot).ok_or(Error::Access)?;
        let binding = slot.binding.ok_or(Error::Access)?;
        if slot.serial != reference.serial || binding.caller != caller {
            return Err(Error::Access);
        }
        Ok(binding.endpoint)
    }
    fn retain(&mut self, caller: Caller, endpoint: usize) -> Result<Reference, Error> {
        let index = self
            .slots
            .iter()
            .position(|s| s.binding.is_none() && s.serial < u64::MAX)
            .ok_or(if self.slots.iter().any(|s| s.binding.is_none()) {
                Error::Exhausted
            } else {
                Error::Full
            })?;
        let slot = &mut self.slots[index];
        slot.serial += 1;
        slot.binding = Some(Binding { caller, endpoint });
        Ok(Reference {
            object: self.object,
            slot: index,
            serial: slot.serial,
        })
    }
    /// Called only by the owner after admitting both authenticated peers.
    /// Each endpoint starts nonblocking. The application cannot create a pair.
    pub fn connect(&mut self, callers: [Caller; 2]) -> Result<[Reference; 2], Error> {
        if self.slots.iter().any(|s| s.binding.is_some()) {
            return Err(Error::Busy);
        }
        // Preflight both allocations before changing state, including retirement.
        if self.slots.iter().filter(|s| s.serial < u64::MAX).count() < 2 {
            return Err(Error::Exhausted);
        }
        self.queues = [EMPTY; 2];
        self.nonblocking = [true; 2];
        let a = self.retain(callers[0], 0)?;
        let b = self.retain(callers[1], 1)?;
        Ok([a, b])
    }
    fn live(&self, endpoint: usize) -> bool {
        self.slots
            .iter()
            .any(|s| s.binding.is_some_and(|b| b.endpoint == endpoint))
    }
    pub fn duplicate(&mut self, caller: Caller, reference: Reference) -> Result<Reference, Error> {
        let endpoint = self.lookup(caller, reference)?;
        self.retain(caller, endpoint)
    }
    pub fn nonblocking(&self, caller: Caller, reference: Reference) -> Result<bool, Error> {
        Ok(self.nonblocking[self.lookup(caller, reference)?])
    }
    pub fn set_nonblocking(
        &mut self,
        caller: Caller,
        reference: Reference,
        value: bool,
    ) -> Result<(), Error> {
        let endpoint = self.lookup(caller, reference)?;
        self.nonblocking[endpoint] = value;
        Ok(())
    }
    fn unavailable(&self, endpoint: usize) -> Result<Io, Error> {
        if self.nonblocking[endpoint] {
            Err(Error::Again)
        } else {
            Ok(Io::Wait)
        }
    }
    pub fn write(
        &mut self,
        caller: Caller,
        reference: Reference,
        data: &[u8],
    ) -> Result<Io, Error> {
        let endpoint = self.lookup(caller, reference)?;
        if data.is_empty() {
            return Ok(Io::Ready(0));
        }
        if !self.live(1 - endpoint) {
            return Err(Error::Pipe);
        }
        if self.queues[endpoint].len == CAPACITY {
            return self.unavailable(endpoint);
        }
        let q = &mut self.queues[endpoint];
        let count = data.len().min(TRANSFER).min(CAPACITY - q.len);
        for byte in &data[..count] {
            q.bytes[(q.head + q.len) % CAPACITY] = *byte;
            q.len += 1;
        }
        Ok(Io::Ready(count))
    }
    pub fn read(
        &mut self,
        caller: Caller,
        reference: Reference,
        data: &mut [u8],
    ) -> Result<Io, Error> {
        let endpoint = self.lookup(caller, reference)?;
        if data.is_empty() {
            return Ok(Io::Ready(0));
        }
        if self.queues[1 - endpoint].len == 0 {
            return if !self.live(1 - endpoint) {
                Ok(Io::Ready(0))
            } else {
                self.unavailable(endpoint)
            };
        }
        let q = &mut self.queues[1 - endpoint];
        let count = data.len().min(TRANSFER).min(q.len);
        for byte in &mut data[..count] {
            *byte = q.bytes[q.head];
            q.bytes[q.head] = 0;
            q.head = (q.head + 1) % CAPACITY;
            q.len -= 1;
        }
        Ok(Io::Ready(count))
    }
    /// Advisory readiness in the private wire bit vocabulary, independent of
    /// host poll constant values. It never consumes data or retains a waiter.
    pub fn readable_bytes(&self, caller: Caller, reference: Reference) -> Result<usize, Error> {
        let e = self.lookup(caller, reference)?;
        Ok(self.queues[1 - e].len)
    }
    pub fn readiness(&self, caller: Caller, reference: Reference) -> Result<u32, Error> {
        let e = self.lookup(caller, reference)?;
        let peer = self.live(1 - e);
        Ok(u32::from(self.queues[1 - e].len > 0 || !peer)
            | (u32::from(peer && self.queues[e].len < CAPACITY) << 1)
            | (u32::from(!peer) << 2))
    }
    pub fn close(&mut self, caller: Caller, reference: Reference) -> Result<(), Error> {
        let endpoint = self.lookup(caller, reference)?;
        self.slots[reference.slot].binding = None;
        if !self.live(endpoint) {
            // Discard data addressed to the dead endpoint. Its outgoing bytes
            // remain available for the surviving peer to drain before EOF.
            self.queues[1 - endpoint] = EMPTY;
            self.nonblocking[endpoint] = true;
        }
        Ok(())
    }
    pub fn close_caller(&mut self, caller: Caller) {
        for index in 0..REFERENCES {
            if self.slots[index]
                .binding
                .is_some_and(|b| b.caller == caller)
            {
                let reference = Reference {
                    object: self.object,
                    slot: index,
                    serial: self.slots[index].serial,
                };
                let _ = self.close(caller, reference);
            }
        }
    }
    pub fn is_clean(&self) -> bool {
        self.slots.iter().all(|s| s.binding.is_none()) && self.queues == [EMPTY; 2]
    }
}

#[cfg(test)]
mod retirement_tests {
    use super::*;
    #[test]
    fn exhausted_reference_serials_refuse_atomically() {
        let mut pair = Pair::new(6);
        for slot in &mut pair.slots {
            slot.serial = u64::MAX;
        }
        pair.slots[0].serial -= 1;
        let before = pair.clone();
        assert_eq!(
            pair.connect([Caller::Parent, Caller::Child(1)]),
            Err(Error::Exhausted)
        );
        assert_eq!(pair, before);
    }
}
