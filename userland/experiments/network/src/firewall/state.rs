// SPDX-License-Identifier: BSD-2-Clause
//! Single-owner authorization for the isolated, outbound-initiated pilot.
//! The service supplies trusted binding identities, validated endpoints and
//! monotonic ticks. No identifier in this module authenticates a caller.

use super::Operation::*;
use super::{Action, Endpoints, Invalid, MAX_RULES, Operation, Policy, Rule};
use crate::ipv4::{LOCAL_IP, NEIGHBOR_TICKS, PEER_IP, RESOLVE_TICKS, SESSION_TICKS};
use core::net::SocketAddrV4;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Instance {
    pub service: u64,
    pub link: u64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Revision {
    pub instance: Instance,
    pub number: u64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Protocol {
    Tcp,
    Udp,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Grant {
    pub instance: Instance,
    pub protocol: Protocol,
    pub generation: u64,
}

/// A local reference, valid only while its authenticated grant remains live.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Handle {
    grant: Grant,
    socket: u8,
    local: SocketAddrV4,
    peer: SocketAddrV4,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Clock,
    Stale,
    Denied,
    Full,
    Exhausted,
    Invalid(Invalid),
}

/// The rule IDs that must still agree with the active policy for this flow.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Approval {
    pub revision: Revision,
    pub open: u16,
    pub transmit: u16,
    pub reply: u16,
    pub udp: Option<UdpRules>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct UdpRules {
    pub send: u16,
    pub request_arp: u16,
    pub reply_arp: u16,
}

const LINK: Endpoints = Endpoints::Link {
    local: LOCAL_IP,
    peer: PEER_IP,
};

fn approve(
    policy: &Policy<'_>,
    revision: Revision,
    handle: Handle,
) -> Result<Approval, Option<u16>> {
    let allowed = |op, endpoints| {
        let d = policy.evaluate(op, endpoints);
        match (d.action, d.rule_id) {
            (Action::Allow, Some(id)) => Ok(id),
            _ => Err(d.rule_id),
        }
    };
    let pair = Endpoints::Flow {
        local: handle.local,
        peer: handle.peer,
    };
    Ok(match handle.grant.protocol {
        Protocol::Tcp => Approval {
            revision,
            open: allowed(TcpConnect, pair)?,
            transmit: allowed(TcpTransmit, pair)?,
            reply: allowed(TcpReply, pair)?,
            udp: None,
        },
        Protocol::Udp => Approval {
            revision,
            open: allowed(UdpBind, Endpoints::Bind(handle.local))?,
            transmit: allowed(UdpTransmit, pair)?,
            reply: allowed(UdpReply, pair)?,
            udp: Some(UdpRules {
                send: allowed(UdpSend, pair)?,
                request_arp: allowed(ArpRequest, LINK)?,
                reply_arp: allowed(ArpReply, LINK)?,
            }),
        },
    })
}

enum Neighbor {
    Unresolved,
    Solicited(u64),
    Resolved(u64),
}

struct Flow<W> {
    handle: Handle,
    approval: Approval,
    expires: u64,
    sent: bool,
    tx: Option<W>,
    rx: Option<W>,
    neighbor: Neighbor,
}

struct Slot<W> {
    grant: Option<Grant>,
    issued: u8,
    last_port: Option<u16>,
    flow: Option<Flow<W>>,
}

impl<W> Slot<W> {
    fn new(grant: Grant) -> Self {
        Self {
            grant: Some(grant),
            issued: 0,
            last_port: None,
            flow: None,
        }
    }

    fn expire(&mut self, now: u64) {
        if self.flow.as_ref().is_some_and(|f| {
            now >= f.expires
                || match f.neighbor {
                    Neighbor::Unresolved => false,
                    Neighbor::Solicited(end) | Neighbor::Resolved(end) => now >= end,
                }
        }) {
            self.flow = None;
        }
    }

    fn refresh(&mut self, policy: &Policy<'_>, revision: Revision) -> Result<(), Option<u16>> {
        if let Some(flow) = &mut self.flow {
            match approve(policy, revision, flow.handle) {
                Ok(approval) => flow.approval = approval,
                Err(id) => {
                    self.flow = None;
                    return Err(id);
                }
            }
        }
        Ok(())
    }
}

#[cfg(feature = "filtered-link")]
pub(crate) mod counters;

/// W is one bounded service work item, such as a pending datagram or retry.
/// Work stays here until synchronous handoff or retirement of the entire slot.
pub struct Owner<W: Copy> {
    revision: Revision,
    rules: [Rule; MAX_RULES],
    count: usize,
    #[cfg(feature = "filtered-link")]
    pub(crate) counters: counters::Counters,
    previous: Option<u64>,
    session_end: u64,
    tcp: Slot<W>,
    udp: Slot<W>,
}

impl<W: Copy> Owner<W> {
    /// Start denied. The launcher must assign fresh nonzero identities.
    pub fn new(
        instance: Instance,
        tcp_grant: u64,
        udp_grant: u64,
        now: u64,
    ) -> Result<Self, Error> {
        if [instance.service, instance.link, tcp_grant, udp_grant].contains(&0) {
            return Err(Error::Denied);
        }
        let slot = |protocol, generation| {
            Slot::new(Grant {
                instance,
                protocol,
                generation,
            })
        };
        Ok(Self {
            revision: Revision {
                instance,
                number: 0,
            },
            rules: [Rule {
                id: 0,
                operation: TcpConnect,
                action: Action::Deny,
                local_port: None,
            }; MAX_RULES],
            count: 0,
            #[cfg(feature = "filtered-link")]
            counters: counters::Counters::default(),
            previous: Some(now),
            session_end: now.saturating_add(SESSION_TICKS),
            tcp: slot(Protocol::Tcp, tcp_grant),
            udp: slot(Protocol::Udp, udp_grant),
        })
    }

    pub fn revision(&self) -> Revision {
        self.revision
    }

    #[cfg(feature = "filtered-link")]
    pub(crate) fn rules(&self) -> &[Rule] {
        &self.rules[..self.count]
    }

    #[cfg(feature = "filtered-link")]
    pub(crate) fn occupancy(&self) -> (u8, u8) {
        (self.tcp.flow.is_some() as u8, self.udp.flow.is_some() as u8)
    }

    #[cfg(feature = "filtered-link")]
    pub(crate) fn hit(&mut self, id: u16, bytes: usize) {
        self.counters.hit(&self.rules[..self.count], id, bytes);
    }

    fn slot(&mut self, protocol: Protocol) -> &mut Slot<W> {
        match protocol {
            Protocol::Tcp => &mut self.tcp,
            Protocol::Udp => &mut self.udp,
        }
    }

    /// Call on loss of the tick source, including a detected stall.
    pub fn clock_failed(&mut self) {
        self.previous = None;
        self.tcp.flow = None;
        self.udp.flow = None;
    }

    /// Also run on idle turns. Equal tick samples are normal.
    pub fn advance(&mut self, now: u64) -> Result<(), Error> {
        if now < self.previous.ok_or(Error::Clock)? {
            self.clock_failed();
            return Err(Error::Clock);
        }
        self.previous = Some(now);
        for slot in [&mut self.tcp, &mut self.udp] {
            #[cfg(feature = "filtered-link")]
            let live = slot.flow.is_some();
            slot.expire(now);
            #[cfg(feature = "filtered-link")]
            if live && slot.flow.is_none() {
                self.counters.count(counters::Reason::Expired);
            }
        }
        Ok(())
    }

    /// Run only between settled handoffs. No callback or fallible step occurs
    /// during publication. Both slots and the revision change under one borrow.
    pub fn replace(
        &mut self,
        now: u64,
        expected: Revision,
        rules: &[Rule],
    ) -> Result<Revision, Error> {
        self.advance(now)?;
        if expected != self.revision {
            return Err(Error::Stale);
        }
        let number = expected.number.checked_add(1).ok_or(Error::Exhausted)?;
        let policy = Policy::validate(rules).map_err(Error::Invalid)?;
        let next = Revision { number, ..expected };
        #[cfg(feature = "filtered-link")]
        self.counters.new_revision();
        for slot in [&mut self.tcp, &mut self.udp] {
            if let Err(_id) = slot.refresh(&policy, next) {
                #[cfg(feature = "filtered-link")]
                {
                    self.counters.count(counters::Reason::Revoked);
                    self.counters.deny(rules, _id);
                }
            }
        }
        self.rules[..rules.len()].copy_from_slice(rules);
        self.count = rules.len();
        self.revision = next;
        Ok(next)
    }

    /// Admit a complete bidirectional flow before the transport has effects.
    /// The caller may impose a shorter deadline than the fixed session limit.
    pub fn open(
        &mut self,
        now: u64,
        grant: Grant,
        local: SocketAddrV4,
        peer: SocketAddrV4,
        until: u64,
    ) -> Result<Handle, Error> {
        self.advance(now)?;
        let slot = self.slot(grant.protocol);
        if slot.grant != Some(grant) {
            return Err(Error::Stale);
        }
        if slot.flow.is_some() {
            return Err(Error::Full);
        }
        let limit = if grant.protocol == Protocol::Tcp {
            2
        } else {
            1
        };
        if slot.issued >= limit || slot.last_port == Some(local.port()) {
            return Err(Error::Exhausted);
        }
        let handle = Handle {
            grant,
            socket: slot.issued + 1,
            local,
            peer,
        };
        let policy = Policy(&self.rules[..self.count]);
        let approval = approve(&policy, self.revision, handle).map_err(|_id| {
            #[cfg(feature = "filtered-link")]
            self.counters.deny(&self.rules[..self.count], _id);
            Error::Denied
        })?;
        let expires = until.min(self.session_end);
        if expires <= now {
            return Err(Error::Denied);
        }
        #[cfg(feature = "filtered-link")]
        self.hit(approval.open, 0);
        let slot = self.slot(grant.protocol);
        slot.issued = handle.socket;
        slot.last_port = Some(local.port());
        slot.flow = Some(Flow {
            handle,
            approval,
            expires,
            sent: false,
            tx: None,
            rx: None,
            neighbor: Neighbor::Unresolved,
        });
        Ok(handle)
    }

    fn flow(&mut self, now: u64, handle: Handle) -> Result<&mut Flow<W>, Error> {
        self.advance(now)?;
        let revision = self.revision;
        let slot = self.slot(handle.grant.protocol);
        if slot.grant != Some(handle.grant) {
            return Err(Error::Stale);
        }
        slot.flow
            .as_mut()
            .filter(|f| f.handle == handle && f.approval.revision == revision)
            .ok_or(Error::Stale)
    }

    /// For inspection only. Returned IDs are never reusable authorization.
    pub fn approval(&mut self, now: u64, handle: Handle) -> Result<Approval, Error> {
        Ok(self.flow(now, handle)?.approval)
    }

    /// Cleanup needs neither spare capacity nor a functioning clock.
    pub fn close(&mut self, handle: Handle) -> Result<(), Error> {
        let slot = self.slot(handle.grant.protocol);
        if slot.flow.as_ref().is_none_or(|f| f.handle != handle) {
            return Err(Error::Stale);
        }
        slot.flow = None;
        Ok(())
    }

    pub fn revoke(&mut self, grant: Grant) -> Result<(), Error> {
        let slot = self.slot(grant.protocol);
        if slot.grant != Some(grant) {
            return Err(Error::Stale);
        }
        slot.grant = None;
        slot.flow = None;
        Ok(())
    }

    /// Only successful synchronous ARP submission starts resolution.
    pub fn solicit(
        &mut self,
        now: u64,
        handle: Handle,
        send: impl FnOnce() -> bool,
    ) -> Result<bool, Error> {
        let f = self.flow(now, handle)?;
        if f.approval.udp.is_none() || !matches!(f.neighbor, Neighbor::Unresolved) {
            return Err(Error::Denied);
        }
        let sent = send();
        if sent {
            f.neighbor = Neighbor::Solicited(now.saturating_add(RESOLVE_TICKS));
        }
        Ok(sent)
    }

    /// The adapter must already have validated the ARP frame and MACs.
    pub fn learn(&mut self, now: u64, handle: Handle, link: Endpoints) -> Result<(), Error> {
        let f = self.flow(now, handle)?;
        if link != LINK || !matches!(f.neighbor, Neighbor::Solicited(_)) {
            return Err(Error::Denied);
        }
        f.neighbor = Neighbor::Resolved(now.saturating_add(NEIGHBOR_TICKS));
        Ok(())
    }

    /// Reserve one outbound item or one validated inbound reply. No direction
    /// can borrow the other direction's capacity or the other protocol's grant.
    pub fn queue(
        &mut self,
        now: u64,
        handle: Handle,
        op: Operation,
        endpoints: Endpoints,
        item: W,
    ) -> Result<(), Error> {
        let f = self.flow(now, handle)?;
        if endpoints
            != (Endpoints::Flow {
                local: handle.local,
                peer: handle.peer,
            })
        {
            return Err(Error::Denied);
        }
        let pending = match (handle.grant.protocol, op) {
            (Protocol::Tcp, TcpTransmit) | (Protocol::Udp, UdpTransmit) => &mut f.tx,
            (Protocol::Tcp, TcpReply) | (Protocol::Udp, UdpReply) if f.sent => &mut f.rx,
            _ => return Err(Error::Denied),
        };
        if pending.is_some() {
            return Err(Error::Full);
        }
        *pending = Some(item);
        Ok(())
    }

    /// False means no submission. Retain the item for a later authorized retry.
    pub fn transmit(
        &mut self,
        now: u64,
        handle: Handle,
        send: impl FnOnce(W) -> bool,
    ) -> Result<bool, Error> {
        let f = self.flow(now, handle)?;
        if f.approval.udp.is_some() && !matches!(f.neighbor, Neighbor::Resolved(_)) {
            return Err(Error::Denied);
        }
        if let Some(item) = f.tx
            && send(item)
        {
            f.tx = None;
            f.sent = true;
            return Ok(true);
        }
        Ok(false)
    }

    pub fn receive(&mut self, now: u64, handle: Handle) -> Result<Option<W>, Error> {
        Ok(self.flow(now, handle)?.rx.take())
    }
}

#[cfg(test)]
mod tests;
