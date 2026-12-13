// SPDX-License-Identifier: BSD-2-Clause
//! The opt-in combined service owns all policy and transport effects.
use super::control::{Channels, Management};
use super::{Demo, FRAME, LOCAL_IP, LOCAL_PORTS, PEER_IP, PEER_PORT};
use crate::firewall::state::counters::Reason;
use crate::firewall::state::{Grant, Handle, Instance, Owner, Protocol, Revision};
use crate::firewall::{Action, Endpoints, Operation::*, Rule};
use crate::ipv4::arp_reply;
use core::net::SocketAddrV4;

/// Supplied by the adapter after an authenticated channel read. Both protocol
/// grants belong to this single reader for the lifetime of the pilot.
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct Binding {
    pub instance: Instance,
    pub reader: u64,
}

const fn allow(id: u16, operation: crate::firewall::Operation) -> Rule {
    Rule {
        id,
        operation,
        local_port: None,
        action: Action::Allow,
    }
}

/// Explicitly permit the fixed demo dialogue within the evaluator's domain.
pub const DEMO: [Rule; 9] = [
    allow(1, TcpConnect),
    allow(2, TcpTransmit),
    allow(3, TcpReply),
    allow(4, UdpBind),
    allow(5, UdpSend),
    allow(6, UdpTransmit),
    allow(7, UdpReply),
    allow(8, ArpRequest),
    allow(9, ArpReply),
];

/// The native control profile starts denied. Fixed and synthetic inputs
/// remain separate from channel administration.
pub struct Control<'a> {
    pub binding: Binding,
    pub initial: &'a [Rule],
    pub update: Option<&'a mut Update<'a>>,
    pub channels: Option<&'a mut dyn Channels>,
}

pub type Update<'a> = dyn FnMut(Revision) -> Option<(Revision, &'a [Rule])> + 'a;

impl<'a> Control<'a> {
    pub fn managed(binding: Binding, channels: &'a mut dyn Channels) -> Self {
        Self {
            binding,
            initial: &[],
            update: None,
            channels: Some(channels),
        }
    }

    pub fn fixed(binding: Binding) -> Self {
        Self {
            binding,
            initial: &DEMO,
            update: None,
            channels: None,
        }
    }
}

const PEER: SocketAddrV4 = SocketAddrV4::new(PEER_IP, PEER_PORT);
const UDP: u16 = LOCAL_PORTS[0];

fn pair(port: u16) -> Endpoints {
    Endpoints::Flow {
        local: SocketAddrV4::new(LOCAL_IP, port),
        peer: PEER,
    }
}

// Bytes stay in the existing bounded transport queues. A unit token covers
// just one validated frame, consumed within the same exclusive service turn.
pub(super) struct Gate {
    owner: Owner<()>,
    management: Management,
    binding: Binding,
    start: u64,
    tcp: Option<Handle>,
    udp: Option<Handle>,
}

impl Gate {
    pub(super) fn new(now: u64, control: &Control<'_>) -> Result<Self, u8> {
        let binding = control.binding;
        let mut owner =
            Owner::new(binding.instance, binding.reader, binding.reader, now).map_err(|_| 207u8)?;
        if control.channels.is_some() {
            if !matches!(
                (binding.reader, binding.instance.link),
                (0xd1020101, 0xd1010101) | (0xd1020201, 0xd1010201)
            ) || control.update.is_some()
                || !control.initial.is_empty()
            {
                return Err(207);
            }
        } else {
            owner
                .replace(now, owner.revision(), control.initial)
                .map_err(|_| 207u8)?;
        }
        Ok(Self {
            owner,
            management: Management::new(control.channels.is_some() && binding.reader == 0xd1020201),
            binding,
            start: now,
            tcp: None,
            udp: None,
        })
    }

    pub(super) fn restarted(&self) -> bool {
        self.management.restarted()
    }

    // All previous callbacks have settled. Only a committed revision or
    // expiry can invalidate a live handle. A rejected candidate leaves the
    // revision unchanged for the source to observe on its next turn.
    pub(super) fn turn(
        &mut self,
        now: u64,
        control: &mut Control<'_>,
        demo: &mut Demo,
    ) -> Result<bool, u8> {
        self.owner.advance(now).map_err(|_| 200u8)?;
        if let Some(io) = &mut control.channels {
            self.management.turn(now, &mut self.owner, *io);
        } else if let Some(update) = &mut control.update
            && let Some((expected, rules)) = update(self.owner.revision())
        {
            let _ = self.owner.replace(now, expected, rules);
        }
        self.expire_udp(now, demo);
        let blocked = self
            .tcp
            .is_some_and(|h| self.owner.approval(now, h).is_err());
        if blocked {
            self.tcp = None;
        }
        Ok(blocked)
    }

    // A callback can yield while reading a frame or assembling a record.
    // Expiry during that wait must precede any use of the returned bytes.
    pub(super) fn after_wait(&mut self, now: u64, demo: &mut Demo) -> Result<u64, u8> {
        self.owner.advance(now).map_err(|_| 200u8)?;
        if now - self.start >= super::SESSION_TICKS {
            return Err(200);
        }
        self.expire_udp(now, demo);
        Ok(now)
    }

    fn expire_udp(&mut self, now: u64, demo: &mut Demo) {
        if self
            .udp
            .is_some_and(|h| self.owner.approval(now, h).is_err())
        {
            self.udp = None;
            demo.udp = None;
            demo.bound = false;
        }
    }

    pub(super) fn count(&mut self, reason: Reason) {
        self.owner.counters.count(reason);
    }

    pub(super) fn socket_result(&mut self, request: &[u8; 32], reply: &[u8; 32]) {
        let code = i32::from_le_bytes(reply[..4].try_into().unwrap());
        match code {
            -9 | -13 => self.count(Reason::Denied),
            -22 | -38 | -90 => self.count(Reason::Malformed),
            -16 | -28 => self.count(Reason::Pressure),
            -11 if matches!((request[3], request[0]), (0, 3) | (1, 2)) => {
                self.count(Reason::Pressure)
            }
            _ => (),
        }
    }

    pub(super) fn authenticate(
        &mut self,
        now: u64,
        caller: Binding,
        tag: u8,
        active: bool,
    ) -> bool {
        if caller != self.binding {
            return false;
        }
        // Missing handles can only open a new socket or query terminal state.
        // The transport rejects stale generations before any queue access.
        let handle = if tag == 1 { self.udp } else { self.tcp };
        match handle {
            Some(h) => self.owner.approval(now, h).is_ok(),
            None => !active,
        }
    }

    pub(super) fn datagram(
        &mut self,
        now: u64,
        demo: &mut Demo,
        request: [u8; 32],
        established: bool,
    ) -> Result<([u8; 32], Option<[u8; FRAME]>), u8> {
        if self.restarted() {
            // The first incarnation owns the pilot's only UDP tuple. A fresh
            // policy cannot turn delayed packets on it into new authority.
            let mut denied = [0; 32];
            denied[..4].copy_from_slice(&(-9i32).to_le_bytes());
            return Ok((denied, None));
        }
        if request[0] == 1 && !demo.bound {
            // Validate the complete bind on a private value. Neither the new
            // socket nor its ARP request can escape before policy admission.
            let mut staged = *demo;
            let result = staged.request(now, request, established)?;
            if staged.bound {
                if !self.open(now, Protocol::Udp, UDP) {
                    let mut denied = [0; 32];
                    denied[..4].copy_from_slice(&(-13i32).to_le_bytes());
                    return Ok((denied, None));
                }
                *demo = staged;
            }
            return Ok(result);
        }
        // A previously admitted binding survives a TCP-only hard block.
        let result = demo.request(now, request, established || demo.bound)?;
        if request[0] == 2 && i32::from_le_bytes(result.0[..4].try_into().unwrap()) >= 0 {
            let approval = self
                .owner
                .approval(now, self.udp.ok_or(207u8)?)
                .map_err(|_| 207u8)?;
            self.owner
                .hit(approval.udp.ok_or(207u8)?.send, request[2] as usize);
        }
        if self.udp.is_some() && !demo.bound {
            self.close(Protocol::Udp)?;
        }
        Ok(result)
    }

    pub(super) fn open(&mut self, now: u64, protocol: Protocol, port: u16) -> bool {
        let grant = Grant {
            instance: self.binding.instance,
            generation: self.binding.reader,
            protocol,
        };
        let local = SocketAddrV4::new(LOCAL_IP, port);
        let Ok(h) = self.owner.open(now, grant, local, PEER, u64::MAX) else {
            return false;
        };
        match protocol {
            Protocol::Tcp => self.tcp = Some(h),
            Protocol::Udp => self.udp = Some(h),
        }
        true
    }

    pub(super) fn close(&mut self, protocol: Protocol) -> Result<(), u8> {
        let handle = match protocol {
            Protocol::Tcp => self.tcp.take(),
            Protocol::Udp => self.udp.take(),
        };
        self.owner.close(handle.ok_or(207u8)?).map_err(|_| 207)
    }

    /// TCP already passed the exact link, IP, port and checksum checks.
    pub(super) fn tcp_reply(&mut self, now: u64, port: u16) -> bool {
        let Some(h) = self.tcp else { return false };
        let Ok(approval) = self.owner.approval(now, h) else {
            return false;
        };
        if self.owner.queue(now, h, TcpReply, pair(port), ()).is_ok()
            && self.owner.receive(now, h) == Ok(Some(()))
        {
            self.owner.hit(approval.reply, FRAME);
            return true;
        }
        false
    }

    pub(super) fn udp_reply(&mut self, now: u64, frame: &[u8; FRAME]) -> bool {
        let bytes = &frame[..60];
        let arp = arp_reply(bytes, true) == Some(true);
        if frame[60..].iter().any(|&b| b != 0) || (!arp && crate::udp::parse(bytes, true).is_none())
        {
            self.count(Reason::Malformed);
            return false;
        }
        let Some(h) = self.udp else {
            self.count(Reason::Denied);
            return false;
        };
        let Ok(approval) = self.owner.approval(now, h) else {
            return false;
        };
        if arp {
            let link = Endpoints::Link {
                local: LOCAL_IP,
                peer: PEER_IP,
            };
            if let Some(rules) = approval.udp
                && self.owner.learn(now, h, link).is_ok()
            {
                self.owner.hit(rules.reply_arp, FRAME);
                return true;
            }
        } else if self.owner.queue(now, h, UdpReply, pair(UDP), ()).is_ok()
            && self.owner.receive(now, h) == Ok(Some(()))
        {
            self.owner.hit(approval.reply, FRAME);
            return true;
        }
        self.count(Reason::Denied);
        false
    }

    /// The driver callback must settle submission or terminate the service.
    pub(super) fn submit(
        &mut self,
        now: u64,
        tcp_port: Option<u16>,
        frame: &[u8; FRAME],
        transmit: &mut impl FnMut(&[u8; FRAME]),
    ) -> Result<(), u8> {
        let mut send = || {
            transmit(frame);
            true
        };
        let (handle, op, port) = if let Some(port) = tcp_port {
            (self.tcp.ok_or(207u8)?, TcpTransmit, port)
        } else {
            let h = self.udp.ok_or(207u8)?;
            let bytes = &frame[..60];
            if frame[60..].iter().any(|&b| b != 0) {
                return Err(203);
            }
            if arp_reply(bytes, false) == Some(false) {
                let rules = self
                    .owner
                    .approval(now, h)
                    .map_err(|_| 207u8)?
                    .udp
                    .ok_or(207u8)?;
                return match self.owner.solicit(now, h, send) {
                    Ok(true) => {
                        self.owner.hit(rules.request_arp, FRAME);
                        Ok(())
                    }
                    _ => Err(207),
                };
            }
            if crate::udp::parse(bytes, false).is_none() {
                return Err(203);
            }
            (h, UdpTransmit, UDP)
        };
        self.owner
            .queue(now, handle, op, pair(port), ())
            .map_err(|_| 207u8)?;
        let approval = self.owner.approval(now, handle).map_err(|_| 207u8)?;
        match self.owner.transmit(now, handle, |()| send()) {
            Ok(true) => {
                self.owner.hit(approval.transmit, FRAME);
                Ok(())
            }
            _ => Err(207),
        }
    }
}
