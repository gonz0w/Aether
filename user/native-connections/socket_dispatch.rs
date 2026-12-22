// SPDX-License-Identifier: BSD-2-Clause
//! Private 32-byte connection wire. Identity comes from the selected channel.
use super::pipe::Caller;
use super::socketpair::{Error, Io, Pair, Reference};

pub type Frame = [u8; 32];
fn word(b: &Frame, at: usize) -> u32 {
    u32::from_le_bytes(b[at..at + 4].try_into().unwrap())
}
fn wide(b: &Frame, at: usize) -> u64 {
    u64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}
fn error(e: Error) -> u32 {
    match e {
        Error::Access => 1,
        Error::Again => 2,
        Error::Pipe => 3,
        Error::Full | Error::Exhausted => 4,
        Error::Busy => 5,
    }
}
fn reply(status: u32, count: usize) -> Frame {
    let mut b = [0; 32];
    b[..4].copy_from_slice(&status.to_le_bytes());
    b[4..8].copy_from_slice(&(count as u32).to_le_bytes());
    b
}
/// Exclusively owned by one serialized connection service. Never reset serials.
#[derive(Clone, Copy)]
enum Resource {
    Endpoint(Reference),
    Socket,
    Bound,
    Listener,
}
#[derive(Clone, Copy)]
struct Binding {
    serial: u64,
    caller: Caller,
    resource: Resource,
}
pub struct Owner {
    pair: Pair,
    refs: [Option<Binding>; 4],
    serial: u64,
    admitted: [Option<Caller>; 2],
    listener_grant: Option<[Caller; 2]>,
    pending: Option<Reference>,
}
impl Owner {
    pub const fn new(object: u64) -> Self {
        Self {
            pair: Pair::new(object),
            refs: [None; 4],
            serial: 0,
            admitted: [None; 2],
            listener_grant: None,
            pending: None,
        }
    }
    /// Owner policy after launch, before requests from the dedicated channel.
    pub fn admit(&mut self, caller: Caller) -> bool {
        if self.admitted.contains(&Some(caller)) {
            return false;
        }
        let Some(slot) = self.admitted.iter_mut().find(|x| x.is_none()) else {
            return false;
        };
        *slot = Some(caller);
        true
    }
    /// Trusted session setup, never callable from the request wire. Both identities
    /// must be authenticated connection generations already admitted by this owner.
    pub fn grant_listener(&mut self, server: Caller, client: Caller) -> bool {
        if server == client
            || !self.is_clean()
            || self.listener_grant.is_some()
            || !self.admitted.contains(&Some(server))
            || !self.admitted.contains(&Some(client))
        {
            return false;
        }
        self.listener_grant = Some([server, client]);
        true
    }
    /// Called only after terminal confirmation and quiescing that channel.
    pub fn stopped(&mut self, caller: Caller) {
        if !self.admitted.contains(&Some(caller)) {
            return;
        }
        self.pair.close_caller(caller);
        for slot in &mut self.refs {
            if slot.is_some_and(|b| b.caller == caller) {
                *slot = None;
            }
        }
        for slot in &mut self.admitted {
            if *slot == Some(caller) {
                *slot = None;
            }
        }
        if self.listener_grant.is_some_and(|g| g.contains(&caller)) {
            if let (Some(r), Some(g)) = (self.pending.take(), self.listener_grant) {
                let _ = self.pair.close(g[0], r);
            }
            self.listener_grant = None;
        }
    }
    pub fn is_clean(&self) -> bool {
        self.pair.is_clean() && self.refs.iter().all(Option::is_none) && self.pending.is_none()
    }
    fn retain_resource(&mut self, caller: Caller, resource: Resource) -> u64 {
        let at = self.refs.iter().position(Option::is_none).unwrap();
        self.serial += 1;
        self.refs[at] = Some(Binding {
            serial: self.serial,
            caller,
            resource,
        });
        self.serial
    }
    pub fn request(&mut self, caller: Caller, b: &Frame) -> Frame {
        if !self.admitted.contains(&Some(caller)) {
            return reply(1, 0);
        }
        let (op, n, handle) = (word(b, 0), word(b, 4) as usize, wide(b, 8));
        if op > 12
            || n > 16
            || (op != 1 && op != 2 && op != 8 && op != 10 && n != 0)
            || ((op == 0 || op == 7) && handle != 0)
            || b[16 + if op == 2 || op == 8 || op == 10 { n } else { 0 }..]
                .iter()
                .any(|v| *v != 0)
        {
            return reply(6, 0);
        }
        if op == 7 {
            if self.serial == u64::MAX || self.refs.iter().all(Option::is_some) {
                return reply(4, 0);
            }
            let h = self.retain_resource(caller, Resource::Socket);
            let mut out = reply(0, 0);
            out[8..16].copy_from_slice(&h.to_le_bytes());
            return out;
        }
        if op == 0 {
            if self.serial > u64::MAX - 2 {
                return reply(4, 0);
            }
            if self.refs.iter().filter(|r| r.is_none()).count() < 2 {
                return reply(4, 0);
            }
            return match self.pair.connect([caller; 2]) {
                Ok(refs) => {
                    let handles = refs.map(|r| self.retain_resource(caller, Resource::Endpoint(r)));
                    let mut result = reply(0, 0);
                    result[8..16].copy_from_slice(&handles[0].to_le_bytes());
                    result[16..24].copy_from_slice(&handles[1].to_le_bytes());
                    result
                }
                Err(e) => reply(error(e), 0),
            };
        }
        let Some(at) = self
            .refs
            .iter()
            .position(|r| r.is_some_and(|r| r.serial == handle && r.caller == caller))
        else {
            return reply(1, 0);
        };
        let resource = self.refs[at].unwrap().resource;
        if op == 3 && !matches!(resource, Resource::Endpoint(_)) {
            if matches!(resource, Resource::Listener) {
                if let Some(r) = self.pending.take() {
                    let _ = self.pair.close(caller, r);
                }
            }
            self.refs[at] = None;
            return reply(0, 0);
        }
        if op == 5 {
            return reply(0, 1);
        }
        if op == 8
            || op == 9
            || op == 10
            || op == 11
            || (op == 6 && matches!(resource, Resource::Listener))
        {
            return self.listener_request(caller, at, op, &b[16..16 + n]);
        }
        let Resource::Endpoint(reference) = resource else {
            return reply(6, 0);
        };
        match op {
            1 | 2 => {
                let mut data = [0; 16];
                let result = if op == 1 {
                    self.pair.read(caller, reference, &mut data[..n])
                } else {
                    self.pair.write(caller, reference, &b[16..16 + n])
                };
                match result {
                    Ok(Io::Ready(count)) => {
                        let mut result = reply(0, count);
                        if op == 1 {
                            result[16..16 + count].copy_from_slice(&data[..count]);
                        }
                        result
                    }
                    Ok(Io::Wait) => reply(6, 0),
                    Err(e) => reply(error(e), 0),
                }
            }
            3 => match self.pair.close(caller, reference) {
                Ok(()) => {
                    self.refs[at] = None;
                    reply(0, 0)
                }
                Err(e) => reply(error(e), 0),
            },
            4 => {
                if self.serial == u64::MAX || self.refs.iter().all(Option::is_some) {
                    return reply(4, 0);
                }
                match self.pair.duplicate(caller, reference) {
                    Ok(r) => {
                        let handle = self.retain_resource(caller, Resource::Endpoint(r));
                        let mut result = reply(0, 0);
                        result[8..16].copy_from_slice(&handle.to_le_bytes());
                        result
                    }
                    Err(e) => reply(error(e), 0),
                }
            }
            12 => match self.pair.readable_bytes(caller, reference) {
                Ok(n) => reply(0, n),
                Err(e) => reply(error(e), 0),
            },
            6 => match self.pair.readiness(caller, reference) {
                Ok(value) => reply(0, value as usize),
                Err(e) => reply(error(e), 0),
            },
            _ => reply(6, 0),
        }
    }
}

impl Owner {
    fn listener_request(&mut self, caller: Caller, at: usize, op: u32, name: &[u8]) -> Frame {
        let Some([server, client]) = self.listener_grant else {
            return reply(1, 0);
        };
        let resource = self.refs[at].unwrap().resource;
        match op {
            8 => {
                if caller != server
                    || !matches!(resource, Resource::Socket)
                    || name != b"x11"
                    || self
                        .refs
                        .iter()
                        .flatten()
                        .any(|b| matches!(b.resource, Resource::Bound | Resource::Listener))
                {
                    return reply(1, 0);
                }
                // Bind reserves the private name. Listen is a separate step.
                self.refs[at].as_mut().unwrap().resource = Resource::Bound;
                reply(0, 0)
            }
            9 => {
                if caller == server && matches!(resource, Resource::Bound) {
                    self.refs[at].as_mut().unwrap().resource = Resource::Listener;
                    reply(0, 0)
                } else {
                    reply(1, 0)
                }
            }
            10 => {
                if caller != client || !matches!(resource, Resource::Socket) || name != b"x11" {
                    return reply(1, 0);
                }
                if self.pending.is_some()
                    || !self
                        .refs
                        .iter()
                        .flatten()
                        .any(|b| b.caller == server && matches!(b.resource, Resource::Listener))
                {
                    return reply(5, 0);
                }
                match self.pair.connect([client, server]) {
                    Ok([c, s]) => {
                        self.refs[at].as_mut().unwrap().resource = Resource::Endpoint(c);
                        self.pending = Some(s);
                        reply(0, 0)
                    }
                    Err(e) => reply(error(e), 0),
                }
            }
            11 => {
                if caller != server || !matches!(resource, Resource::Listener) {
                    return reply(1, 0);
                }
                if self.serial == u64::MAX || self.refs.iter().all(Option::is_some) {
                    return reply(4, 0);
                }
                let Some(reference) = self.pending.take() else {
                    return reply(2, 0);
                };
                let h = self.retain_resource(server, Resource::Endpoint(reference));
                let mut out = reply(0, 0);
                out[8..16].copy_from_slice(&h.to_le_bytes());
                out
            }
            6 => reply(0, usize::from(self.pending.is_some())),
            _ => reply(6, 0),
        }
    }
}
