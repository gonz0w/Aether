// SPDX-License-Identifier: BSD-2-Clause
//! A channel-authenticated caller owns one fixed UDP endpoint and two datagrams.
//! The native adapter submits each returned Ethernet frame before another call.
use super::ipv4::{
    FRAME_BYTES, LOCAL_IP, LOCAL_MAC, NEIGHBOR_TICKS, PEER_IP, PEER_MAC, RESOLVE_TICKS,
    SESSION_TICKS, arp, arp_reply,
};
use smoltcp::phy::ChecksumCapabilities;
use smoltcp::wire::{
    EthernetAddress, EthernetFrame, EthernetProtocol, IpAddress, IpProtocol, Ipv4Packet, Ipv4Repr,
    UdpPacket, UdpRepr,
};

const LOCAL_PORT: u16 = 42000;
const PEER_PORT: u16 = 42001;
const MAX_DATA: usize = 18;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Clock,
    Timeout,
    NeighborExpired,
    Policy,
}

impl Error {
    fn errno(self) -> i32 {
        match self {
            Self::Clock | Self::Policy => -5,
            Self::Timeout | Self::NeighborExpired => -110,
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Datagram {
    bytes: [u8; MAX_DATA],
    len: u8,
}

impl Datagram {
    fn copy(bytes: &[u8]) -> Self {
        let mut data = Self {
            bytes: [0; MAX_DATA],
            len: bytes.len() as u8,
        };
        data.bytes[..bytes.len()].copy_from_slice(bytes);
        data
    }

    fn payload(&self) -> &[u8] {
        &self.bytes[..self.len as usize]
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Neighbor {
    at: u64,
    mac: EthernetAddress,
}

/// Ticks are monotonic delivered PIT ticks of 10 ms. One owner supplies them.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Socket {
    started: u64,
    previous: u64,
    resolving: Option<u64>,
    neighbor: Option<Neighbor>,
    generation: Option<u8>,
    issued: u8,
    tx: Option<Datagram>,
    rx: Option<Datagram>,
    full_drops: u8,
    policy_drops: u8,
    failed: Option<Error>,
}

impl Socket {
    pub fn new(now: u64) -> Self {
        Self {
            started: now,
            previous: now,
            resolving: None,
            neighbor: None,
            generation: None,
            issued: 0,
            tx: None,
            rx: None,
            full_drops: 0,
            policy_drops: 0,
            failed: None,
        }
    }

    #[cfg(feature = "filtered-link")]
    pub(super) fn receive_pending(&self) -> bool {
        self.rx.is_some()
    }

    /// Both admitted generations have closed and no datagram remains owned.
    pub fn closed(&self) -> bool {
        self.issued == 2
            && self.generation.is_none()
            && self.tx.is_none()
            && self.rx.is_none()
            && self.failed.is_none()
    }

    fn clock(&mut self, now: u64) -> Result<(), Error> {
        if let Some(error) = self.failed {
            return Err(error);
        }
        let error = if now < self.previous {
            Some(Error::Clock)
        } else if now - self.started >= SESSION_TICKS
            || self.resolving.is_some_and(|at| now - at >= RESOLVE_TICKS)
        {
            Some(Error::Timeout)
        } else if self
            .neighbor
            .is_some_and(|entry| now - entry.at >= NEIGHBOR_TICKS)
        {
            Some(Error::NeighborExpired)
        } else {
            None
        };
        self.previous = now;
        if let Some(error) = error {
            self.poison(error);
            return Err(error);
        }
        Ok(())
    }

    fn poison(&mut self, error: Error) {
        self.failed = Some(error);
        self.tx = None;
        self.rx = None;
        self.generation = None;
        self.neighbor = None;
        self.resolving = None;
    }

    fn reply(&self, result: i32, received: Option<Datagram>) -> [u8; 32] {
        let mut reply = [0; 32];
        reply[..4].copy_from_slice(&result.to_le_bytes());
        reply[4] = self.generation.unwrap_or(0);
        reply[5] = self.neighbor.is_some() as u8;
        reply[6] = self.rx.is_some() as u8;
        reply[7] = self.full_drops;
        reply[8] = self.policy_drops;
        if let Some(data) = received {
            reply[10..10 + data.len as usize].copy_from_slice(data.payload());
        }
        reply
    }

    /// This record carries operations and data. The native channel authenticates
    /// the caller before entry. A generation byte alone grants no access.
    pub fn request(
        &mut self,
        now: u64,
        request: [u8; 32],
    ) -> ([u8; 32], Option<[u8; FRAME_BYTES]>) {
        if let Err(error) = self.clock(now) {
            return (self.reply(error.errno(), None), None);
        }
        let (result, output, received) = self.operation(now, &request);
        (self.reply(result, received), output)
    }

    fn operation(
        &mut self,
        now: u64,
        r: &[u8; 32],
    ) -> (i32, Option<[u8; FRAME_BYTES]>, Option<Datagram>) {
        let fail = |code| (code, None, None);
        if r[3] != 0 || r[28..].iter().any(|b| *b != 0) {
            return fail(-22);
        }
        if r[0] != 1 && self.generation != Some(r[1]) {
            return fail(-9);
        }
        match r[0] {
            1 => {
                if r[1] != 0 || r[2] != 0 || r[10..28].iter().any(|b| *b != 0) {
                    return fail(-22);
                }
                if r[4..8] != LOCAL_IP.octets() || u16::from_le_bytes([r[8], r[9]]) != LOCAL_PORT {
                    return fail(-13);
                }
                if self.generation.is_some() {
                    return fail(-16);
                }
                if self.issued == 2 {
                    return fail(-28);
                }
                let output = if self.neighbor.is_none() {
                    let bytes = arp(false, false);
                    if arp_reply(&bytes, false) != Some(false) {
                        self.poison(Error::Policy);
                        return fail(-5);
                    }
                    Some(bytes)
                } else {
                    None
                };
                self.issued += 1;
                self.generation = Some(self.issued);
                if output.is_some() {
                    self.resolving = Some(now);
                }
                (0, output, None)
            }
            2 => {
                let len = r[2] as usize;
                if len > MAX_DATA {
                    return fail(-90);
                }
                if r[10 + len..28].iter().any(|b| *b != 0) {
                    return fail(-22);
                }
                if r[4..8] != PEER_IP.octets() || u16::from_le_bytes([r[8], r[9]]) != PEER_PORT {
                    return fail(-13);
                }
                if self.tx.is_some() {
                    return fail(-11);
                }
                self.tx = Some(Datagram::copy(&r[10..10 + len]));
                (len as i32, None, None)
            }
            3..=7 => {
                if r[4..28].iter().any(|b| *b != 0) || (r[0] != 5 && r[2] != 0) {
                    return fail(-22);
                }
                match r[0] {
                    3 => {
                        let (Some(data), Some(neighbor)) = (self.tx, self.neighbor) else {
                            return fail(-11);
                        };
                        let output = encode(data.payload(), false, neighbor.mac);
                        if parse(&output, false).is_none() {
                            self.poison(Error::Policy);
                            return fail(-5);
                        }
                        self.tx = None;
                        (0, Some(output), None)
                    }
                    4 => {
                        if self.tx.take().is_none() {
                            return fail(-11);
                        }
                        (0, None, None)
                    }
                    5 => {
                        let Some(data) = self.rx else {
                            return fail(-11);
                        };
                        if r[2] < data.len {
                            return fail(-90);
                        }
                        self.rx = None;
                        (data.len as i32, None, Some(data))
                    }
                    6 => (0, None, None),
                    7 => {
                        self.tx = None;
                        self.rx = None;
                        self.generation = None;
                        // Closing unresolved work cancels its deadline. A rebind
                        // will start a new bounded resolution if still needed.
                        self.resolving = None;
                        (0, None, None)
                    }
                    _ => unreachable!(),
                }
            }
            _ => fail(-38),
        }
    }

    /// Admit one complete datagram or drop the newest when the receive slot is
    /// occupied. No malformed packet can update the neighbor or an RX slot.
    pub fn ingress(&mut self, now: u64, frame: &[u8]) -> Result<(), Error> {
        self.clock(now)?;
        if self.generation.is_some()
            && self.resolving.is_some()
            && arp_reply(frame, true) == Some(true)
        {
            self.neighbor = Some(Neighbor {
                at: now,
                mac: EthernetFrame::new_unchecked(frame).src_addr(),
            });
            self.resolving = None;
            return Ok(());
        }
        let incoming = if self.generation.is_some() && self.neighbor.is_some() {
            parse(frame, true)
        } else {
            None
        };
        let Some(payload) = incoming else {
            self.policy_drops = self.policy_drops.saturating_add(1);
            return Ok(());
        };
        if self.rx.is_some() {
            self.full_drops = self.full_drops.saturating_add(1);
        } else {
            self.rx = Some(Datagram::copy(payload));
        }
        Ok(())
    }
}

pub(super) fn parse(bytes: &[u8], incoming: bool) -> Option<&[u8]> {
    if bytes.len() != FRAME_BYTES {
        return None;
    }
    let frame = EthernetFrame::new_checked(bytes).ok()?;
    let (source_mac, source_ip, source_port, target_mac, target_ip, target_port) = if incoming {
        (
            PEER_MAC, PEER_IP, PEER_PORT, LOCAL_MAC, LOCAL_IP, LOCAL_PORT,
        )
    } else {
        (
            LOCAL_MAC, LOCAL_IP, LOCAL_PORT, PEER_MAC, PEER_IP, PEER_PORT,
        )
    };
    if frame.src_addr() != source_mac
        || frame.dst_addr() != target_mac
        || frame.ethertype() != EthernetProtocol::Ipv4
    {
        return None;
    }
    let ip = Ipv4Packet::new_checked(frame.payload()).ok()?;
    let caps = ChecksumCapabilities::default();
    let repr = Ipv4Repr::parse(&ip, &caps).ok()?;
    let total = ip.total_len() as usize;
    if ip.header_len() != 20
        || !(28..=46).contains(&total)
        || bytes[14..16] != [0x45, 0]
        || bytes[18..22] != [0, 0, 0x40, 0]
        || repr.src_addr != source_ip
        || repr.dst_addr != target_ip
        || repr.next_header != IpProtocol::Udp
        || repr.hop_limit != 64
        || bytes[14 + total..].iter().any(|b| *b != 0)
    {
        return None;
    }
    let packet = UdpPacket::new_checked(ip.payload()).ok()?;
    let repr = UdpRepr::parse(
        &packet,
        &IpAddress::Ipv4(source_ip),
        &IpAddress::Ipv4(target_ip),
        &caps,
    )
    .ok()?;
    if packet.checksum() == 0
        || packet.len() as usize != total - 20
        || repr.src_port != source_port
        || repr.dst_port != target_port
    {
        return None;
    }
    Some(packet.payload())
}

pub(super) fn encode(data: &[u8], incoming: bool, target: EthernetAddress) -> [u8; FRAME_BYTES] {
    let mut bytes = [0; FRAME_BYTES];
    let (source_mac, source_ip, source_port, target_ip, target_port) = if incoming {
        (PEER_MAC, PEER_IP, PEER_PORT, LOCAL_IP, LOCAL_PORT)
    } else {
        (LOCAL_MAC, LOCAL_IP, LOCAL_PORT, PEER_IP, PEER_PORT)
    };
    let mut frame = EthernetFrame::new_unchecked(&mut bytes);
    frame.set_src_addr(source_mac);
    frame.set_dst_addr(target);
    frame.set_ethertype(EthernetProtocol::Ipv4);
    let caps = ChecksumCapabilities::default();
    Ipv4Repr {
        src_addr: source_ip,
        dst_addr: target_ip,
        next_header: IpProtocol::Udp,
        payload_len: 8 + data.len(),
        hop_limit: 64,
    }
    .emit(&mut Ipv4Packet::new_unchecked(&mut bytes[14..34]), &caps);
    UdpRepr {
        src_port: source_port,
        dst_port: target_port,
    }
    .emit(
        &mut UdpPacket::new_unchecked(&mut bytes[34..42 + data.len()]),
        &IpAddress::Ipv4(source_ip),
        &IpAddress::Ipv4(target_ip),
        data.len(),
        |out| out.copy_from_slice(data),
        &caps,
    );
    bytes
}

#[cfg(test)]
mod tests;
