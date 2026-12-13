// SPDX-License-Identifier: BSD-2-Clause
//! One private Ethernet peer, one neighbor and a bounded ICMP echo dialogue.
//! The caller owns transport backpressure and must submit each returned frame
//! before calling `step` again. No frame or receive queue is retained here.
use smoltcp::phy::ChecksumCapabilities;
use smoltcp::wire::{
    ArpOperation, ArpPacket, ArpRepr, EthernetAddress, EthernetFrame, EthernetProtocol,
    Icmpv4Packet, Icmpv4Repr, IpProtocol, Ipv4Address, Ipv4Packet, Ipv4Repr,
};

pub const FRAME_BYTES: usize = 60;
pub const RESOLVE_TICKS: u64 = 300;
pub const NEIGHBOR_TICKS: u64 = 1000;
pub const SESSION_TICKS: u64 = 2500;
pub(super) const LOCAL_MAC: EthernetAddress = EthernetAddress([0x52, 0x54, 0, 0x12, 0x34, 0x56]);
pub(super) const PEER_MAC: EthernetAddress = EthernetAddress([2, 0, 0, 0, 0, 1]);
pub(super) const LOCAL_IP: Ipv4Address = Ipv4Address::new(192, 0, 2, 1);
pub(super) const PEER_IP: Ipv4Address = Ipv4Address::new(192, 0, 2, 2);
const GUEST_DATA: [u8; 18] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17];
#[cfg(test)]
const PEER_DATA: [u8; 18] = [
    0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8a, 0x8b, 0x8c, 0x8d, 0x8e, 0x8f,
    0x90, 0x91,
];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Clock,
    Timeout,
    NeighborExpired,
    Policy,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Event {
    ArpRequest,
    ArpReply,
    EchoRequest,
    EchoReply,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Phase {
    Start,
    Resolve,
    Ping,
    PeerArp,
    PeerPing,
    Complete,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Neighbor {
    at: u64,
    mac: EthernetAddress,
}

/// All clocks are monotonic delivered PIT ticks of 10 ms.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Link {
    phase: Phase,
    started: u64,
    previous: u64,
    resolved: Option<Neighbor>,
    denied: u16,
    failed: Option<Error>,
}

impl Link {
    pub fn new(now: u64) -> Self {
        Self {
            phase: Phase::Start,
            started: now,
            previous: now,
            resolved: None,
            denied: 0,
            failed: None,
        }
    }

    pub fn complete(&self) -> bool {
        self.phase == Phase::Complete && self.failed.is_none()
    }

    pub fn denied(&self) -> u16 {
        self.denied
    }

    fn fail(&mut self, error: Error) -> Result<Option<[u8; FRAME_BYTES]>, Error> {
        self.failed = Some(error);
        Err(error)
    }

    /// Inspect at most one ingress frame and return at most one egress frame.
    /// Invalid or out-of-order input cannot refresh the neighbor or the deadline.
    pub fn step(
        &mut self,
        now: u64,
        received: Option<&[u8]>,
    ) -> Result<Option<[u8; FRAME_BYTES]>, Error> {
        if let Some(error) = self.failed {
            return Err(error);
        }
        if now < self.previous {
            return self.fail(Error::Clock);
        }
        self.previous = now;
        if now - self.started >= SESSION_TICKS
            || (self.phase == Phase::Resolve && now - self.started >= RESOLVE_TICKS)
        {
            return self.fail(Error::Timeout);
        }
        if self
            .resolved
            .is_some_and(|entry| now - entry.at >= NEIGHBOR_TICKS)
        {
            self.resolved = None;
            return self.fail(Error::NeighborExpired);
        }

        let event = if let Some(bytes) = received {
            let event = classify(bytes, true);
            if event.is_none() {
                self.denied = self.denied.saturating_add(1);
                return Ok(None);
            }
            event
        } else {
            None
        };
        let mut neighbor = self.resolved;
        let (phase, output) = match (self.phase, event) {
            (Phase::Start, None) => (Phase::Resolve, Some(arp(false, false))),
            (Phase::Resolve, Some(Event::ArpReply)) => {
                let mac = EthernetFrame::new_unchecked(received.unwrap()).src_addr();
                neighbor = Some(Neighbor { at: now, mac });
                (Phase::Ping, Some(echo_data(false, false, &GUEST_DATA, mac)))
            }
            (Phase::Ping, Some(Event::EchoReply)) => (Phase::PeerArp, None),
            (Phase::PeerArp, Some(Event::ArpRequest)) => (Phase::PeerPing, Some(arp(false, true))),
            (Phase::PeerPing, Some(Event::EchoRequest)) => {
                let data = &received.unwrap()[42..60];
                let target = self.resolved.unwrap().mac;
                (Phase::Complete, Some(echo_data(false, true, data, target)))
            }
            (_, None) => return Ok(None),
            _ => {
                self.denied = self.denied.saturating_add(1);
                return Ok(None);
            }
        };
        // Every output, including automatic ARP and echo replies, crosses the
        // same egress boundary before either state or returned bytes advance.
        if output.as_ref().is_some_and(|bytes| !allows_egress(bytes)) {
            return self.fail(Error::Policy);
        }
        self.resolved = neighbor;
        self.phase = phase;
        Ok(output)
    }
}

/// Fixed egress policy for the copied-frame boundary. It grants no socket,
/// listener, observer or administration rights and admits no other protocols.
fn allows_egress(bytes: &[u8]) -> bool {
    classify(bytes, false).is_some()
}

fn classify(bytes: &[u8], incoming: bool) -> Option<Event> {
    if bytes.len() != FRAME_BYTES {
        return None;
    }
    let frame = EthernetFrame::new_checked(bytes).ok()?;
    let (source_mac, source_ip, target_mac, target_ip) = if incoming {
        (PEER_MAC, PEER_IP, LOCAL_MAC, LOCAL_IP)
    } else {
        (LOCAL_MAC, LOCAL_IP, PEER_MAC, PEER_IP)
    };
    if frame.src_addr() != source_mac {
        return None;
    }
    match frame.ethertype() {
        EthernetProtocol::Arp => Some(if arp_reply(bytes, incoming)? {
            Event::ArpReply
        } else {
            Event::ArpRequest
        }),
        EthernetProtocol::Ipv4 if frame.dst_addr() == target_mac => {
            let ip = Ipv4Packet::new_checked(frame.payload()).ok()?;
            let caps = ChecksumCapabilities::default();
            let repr = Ipv4Repr::parse(&ip, &caps).ok()?;
            if ip.header_len() != 20
                || ip.total_len() != 46
                || bytes[14..16] != [0x45, 0]
                || bytes[18..22] != [0, 0, 0x40, 0]
                || repr.src_addr != source_ip
                || repr.dst_addr != target_ip
                || repr.hop_limit != 64
                || repr.next_header != IpProtocol::Icmp
                || repr.payload_len != 26
            {
                return None;
            }
            let packet = Icmpv4Packet::new_checked(ip.payload()).ok()?;
            match Icmpv4Repr::parse(&packet, &caps).ok()? {
                Icmpv4Repr::EchoRequest {
                    ident,
                    seq_no,
                    data,
                } if ident == if incoming { 0x303 } else { 0x202 }
                    && seq_no == if incoming { 2 } else { 1 }
                    && data.len() == 18
                    && (incoming || data == GUEST_DATA) =>
                {
                    Some(Event::EchoRequest)
                }
                Icmpv4Repr::EchoReply {
                    ident,
                    seq_no,
                    data,
                } if ident == if incoming { 0x202 } else { 0x303 }
                    && seq_no == if incoming { 1 } else { 2 }
                    && data.len() == 18
                    && (!incoming || data == GUEST_DATA) =>
                {
                    Some(Event::EchoReply)
                }
                _ => None,
            }
        }
        _ => None,
    }
}

/// Validate the fixed peer's complete ARP frame. Return whether it is a reply.
pub(super) fn arp_reply(bytes: &[u8], incoming: bool) -> Option<bool> {
    if bytes.len() != FRAME_BYTES {
        return None;
    }
    let frame = EthernetFrame::new_checked(bytes).ok()?;
    let (source_mac, source_ip, target_mac, target_ip) = if incoming {
        (PEER_MAC, PEER_IP, LOCAL_MAC, LOCAL_IP)
    } else {
        (LOCAL_MAC, LOCAL_IP, PEER_MAC, PEER_IP)
    };
    if frame.ethertype() != EthernetProtocol::Arp || frame.src_addr() != source_mac {
        return None;
    }
    let packet = ArpPacket::new_checked(frame.payload()).ok()?;
    let ArpRepr::EthernetIpv4 {
        operation,
        source_hardware_addr,
        source_protocol_addr,
        target_hardware_addr,
        target_protocol_addr,
    } = ArpRepr::parse(&packet).ok()?
    else {
        return None;
    };
    if source_hardware_addr != source_mac
        || source_protocol_addr != source_ip
        || target_protocol_addr != target_ip
        || bytes[42..].iter().any(|b| *b != 0)
    {
        return None;
    }
    match operation {
        ArpOperation::Request
            if frame.dst_addr() == EthernetAddress::BROADCAST
                && target_hardware_addr == EthernetAddress([0; 6]) =>
        {
            Some(false)
        }
        ArpOperation::Reply
            if frame.dst_addr() == target_mac && target_hardware_addr == target_mac =>
        {
            Some(true)
        }
        _ => None,
    }
}

fn ethernet(
    bytes: &mut [u8; FRAME_BYTES],
    incoming: bool,
    protocol: EthernetProtocol,
    reply: bool,
) {
    let mut frame = EthernetFrame::new_unchecked(bytes);
    frame.set_src_addr(if incoming { PEER_MAC } else { LOCAL_MAC });
    frame.set_dst_addr(if protocol == EthernetProtocol::Arp && !reply {
        EthernetAddress::BROADCAST
    } else if incoming {
        LOCAL_MAC
    } else {
        PEER_MAC
    });
    frame.set_ethertype(protocol);
}

pub(super) fn arp(incoming: bool, reply: bool) -> [u8; FRAME_BYTES] {
    let mut bytes = [0; FRAME_BYTES];
    ethernet(&mut bytes, incoming, EthernetProtocol::Arp, reply);
    let mut packet = ArpPacket::new_unchecked(&mut bytes[14..42]);
    ArpRepr::EthernetIpv4 {
        operation: if reply {
            ArpOperation::Reply
        } else {
            ArpOperation::Request
        },
        source_hardware_addr: if incoming { PEER_MAC } else { LOCAL_MAC },
        source_protocol_addr: if incoming { PEER_IP } else { LOCAL_IP },
        target_hardware_addr: if !reply {
            EthernetAddress([0; 6])
        } else if incoming {
            LOCAL_MAC
        } else {
            PEER_MAC
        },
        target_protocol_addr: if incoming { LOCAL_IP } else { PEER_IP },
    }
    .emit(&mut packet);
    bytes
}

#[cfg(test)]
fn echo(incoming: bool, reply: bool) -> [u8; FRAME_BYTES] {
    echo_data(
        incoming,
        reply,
        if incoming != reply {
            &PEER_DATA
        } else {
            &GUEST_DATA
        },
        if incoming { LOCAL_MAC } else { PEER_MAC },
    )
}

fn echo_data(
    incoming: bool,
    reply: bool,
    data: &[u8],
    target: EthernetAddress,
) -> [u8; FRAME_BYTES] {
    let mut bytes = [0; FRAME_BYTES];
    ethernet(&mut bytes, incoming, EthernetProtocol::Ipv4, reply);
    EthernetFrame::new_unchecked(&mut bytes).set_dst_addr(target);
    let caps = ChecksumCapabilities::default();
    Ipv4Repr {
        src_addr: if incoming { PEER_IP } else { LOCAL_IP },
        dst_addr: if incoming { LOCAL_IP } else { PEER_IP },
        next_header: IpProtocol::Icmp,
        payload_len: 26,
        hop_limit: 64,
    }
    .emit(&mut Ipv4Packet::new_unchecked(&mut bytes[14..34]), &caps);
    let (ident, seq_no) = if incoming != reply {
        (0x303, 2)
    } else {
        (0x202, 1)
    };
    let repr = if reply {
        Icmpv4Repr::EchoReply {
            ident,
            seq_no,
            data,
        }
    } else {
        Icmpv4Repr::EchoRequest {
            ident,
            seq_no,
            data,
        }
    };
    repr.emit(&mut Icmpv4Packet::new_unchecked(&mut bytes[34..]), &caps);
    bytes
}

#[cfg(test)]
mod tests;
