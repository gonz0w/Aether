// SPDX-License-Identifier: BSD-2-Clause
//! Exact fixed-peer dialogue on the same Ethernet stream as the listener.
use super::{ETH, Frame};
use smoltcp::phy::ChecksumCapabilities;
use smoltcp::wire::{IpProtocol, Ipv4Address, Ipv4Packet, Ipv4Repr, UdpPacket, UdpRepr};

const LOCAL: Ipv4Address = Ipv4Address::new(192, 0, 2, 1);
const REMOTE: Ipv4Address = Ipv4Address::new(192, 0, 2, 2);

fn arp(reply: bool) -> Frame {
    let mut frame = [0; 128];
    let (peer, guest) = ETH.split_at(6);
    let guest = &guest[..6];
    let (sender, source, target) = if reply {
        frame[..6].copy_from_slice(guest);
        frame[32..38].copy_from_slice(guest);
        (peer, REMOTE, LOCAL)
    } else {
        frame[..6].fill(255);
        (guest, LOCAL, REMOTE)
    };
    frame[6..12].copy_from_slice(sender);
    frame[12..22].copy_from_slice(&[8, 6, 0, 1, 8, 0, 6, 4, 0, if reply { 2 } else { 1 }]);
    frame[22..28].copy_from_slice(sender);
    frame[28..32].copy_from_slice(&source.octets());
    frame[38..42].copy_from_slice(&target.octets());
    frame
}

fn datagram(reply: bool, data: &[u8]) -> Frame {
    let mut frame = [0; 128];
    frame[..14].copy_from_slice(&ETH);
    let (src_addr, dst_addr, src_port, dst_port) = if reply {
        let (dst, src) = frame.split_at_mut(6);
        dst.swap_with_slice(&mut src[..6]);
        (REMOTE, LOCAL, 42001, 42000)
    } else {
        (LOCAL, REMOTE, 42000, 42001)
    };
    let caps = ChecksumCapabilities::default();
    Ipv4Repr {
        src_addr,
        dst_addr,
        next_header: IpProtocol::Udp,
        payload_len: 8 + data.len(),
        hop_limit: 64,
    }
    .emit(&mut Ipv4Packet::new_unchecked(&mut frame[14..34]), &caps);
    UdpRepr { src_port, dst_port }.emit(
        &mut UdpPacket::new_unchecked(&mut frame[34..42 + data.len()]),
        &src_addr.into(),
        &dst_addr.into(),
        data.len(),
        |out| out.copy_from_slice(data),
        &caps,
    );
    frame
}

pub(super) fn exchange(
    read: &mut impl FnMut() -> Frame,
    write: &mut impl FnMut(Frame),
    challenge: &[u8; 18],
) {
    assert_eq!(read(), arp(false));
    write(arp(true));
    assert_eq!(read(), datagram(false, b"\0udp\xff"));
    write(datagram(true, challenge));
    assert_eq!(read(), datagram(false, challenge));
    write(datagram(true, &[254, 0, 127]));
    eprintln!("UDP PASS during TCP, 23 received, 21 sent");
}
