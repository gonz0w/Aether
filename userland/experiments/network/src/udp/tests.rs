// SPDX-License-Identifier: BSD-2-Clause
use super::*;

fn req(op: u8, generation: u8, count: u8) -> [u8; 32] {
    let mut r = [0; 32];
    r[..3].copy_from_slice(&[op, generation, count]);
    r
}

fn bind() -> [u8; 32] {
    let mut r = req(1, 0, 0);
    r[4..8].copy_from_slice(&LOCAL_IP.octets());
    r[8..10].copy_from_slice(&LOCAL_PORT.to_le_bytes());
    r
}

fn send(generation: u8, data: &[u8]) -> [u8; 32] {
    let mut r = req(2, generation, data.len() as u8);
    r[4..8].copy_from_slice(&PEER_IP.octets());
    r[8..10].copy_from_slice(&PEER_PORT.to_le_bytes());
    r[10..10 + data.len()].copy_from_slice(data);
    r
}

fn result(r: [u8; 32]) -> i32 {
    i32::from_le_bytes(r[..4].try_into().unwrap())
}

fn ready() -> Socket {
    let mut socket = Socket::new(0);
    let (reply, frame) = socket.request(0, bind());
    assert_eq!(result(reply), 0);
    assert_eq!(&reply[4..9], &[1, 0, 0, 0, 0]);
    assert_eq!(frame, Some(arp(false, false)));
    socket.ingress(1, &arp(true, true)).unwrap();
    socket
}

#[test]
fn bind_send_flush_and_empty_datagram_are_bounded() {
    let mut socket = Socket::new(0);
    assert_eq!(result(socket.request(0, req(6, 0, 0)).0), -9);
    assert!(!socket.closed());
    let (reply, frame) = socket.request(0, bind());
    assert_eq!(result(reply), 0);
    assert_eq!(frame, Some(arp(false, false)));
    assert_eq!(result(socket.request(0, bind()).0), -16);
    assert_eq!(result(socket.request(0, send(1, &[0, 255, 18])).0), 3);
    let before = socket;
    assert_eq!(
        socket.request(0, req(3, 1, 0)),
        (socket.reply(-11, None), None)
    );
    assert_eq!(socket, before);
    socket.ingress(1, &arp(true, true)).unwrap();
    let (reply, frame) = socket.request(1, req(3, 1, 0));
    assert_eq!(result(reply), 0);
    assert_eq!(parse(&frame.unwrap(), false), Some([0, 255, 18].as_slice()));
    assert_eq!(result(socket.request(1, req(3, 1, 0)).0), -11);
    assert_eq!(result(socket.request(1, send(1, &[])).0), 0);
    let frame = socket.request(1, req(3, 1, 0)).1.unwrap();
    assert_eq!(parse(&frame, false), Some([].as_slice()));
    assert_eq!(&frame[42..], &[0; 18]);
    assert!(core::mem::size_of::<Socket>() <= 128);
}

#[test]
fn queue_pressure_cancel_and_short_receive_preserve_datagrams() {
    let mut socket = ready();
    assert_eq!(result(socket.request(1, send(1, b"first")).0), 5);
    let before = socket;
    assert_eq!(result(socket.request(1, send(1, b"lost")).0), -11);
    assert_eq!(socket, before);
    assert_eq!(result(socket.request(1, req(4, 1, 0)).0), 0);
    assert_eq!(result(socket.request(1, req(4, 1, 0)).0), -11);
    assert_eq!(result(socket.request(1, req(3, 1, 0)).0), -11);
    socket
        .ingress(1, &encode(b"first", true, LOCAL_MAC))
        .unwrap();
    socket
        .ingress(1, &encode(b"lost", true, LOCAL_MAC))
        .unwrap();
    let status = socket.request(1, req(6, 1, 0)).0;
    assert_eq!(&status[4..9], &[1, 1, 1, 1, 0]);
    let before = socket;
    assert_eq!(result(socket.request(1, req(5, 1, 4)).0), -90);
    assert_eq!(socket, before);
    let reply = socket.request(1, req(5, 1, 18)).0;
    assert_eq!(result(reply), 5);
    assert_eq!(&reply[10..15], b"first");
    assert_eq!(reply[6], 0);
    assert_eq!(result(socket.request(1, req(5, 1, 18)).0), -11);
    socket.ingress(1, &encode(&[], true, LOCAL_MAC)).unwrap();
    assert_eq!(socket.request(1, req(6, 1, 0)).0[6], 1);
    assert_eq!(result(socket.request(1, req(5, 1, 0)).0), 0);
    assert_eq!(socket.request(1, req(6, 1, 0)).0[6], 0);
}

#[test]
fn close_retires_handles_clears_queues_and_reuses_only_live_neighbor() {
    let mut socket = ready();
    socket.request(1, send(1, b"old"));
    socket.ingress(1, &encode(b"old", true, LOCAL_MAC)).unwrap();
    assert_eq!(result(socket.request(1, req(7, 1, 0)).0), 0);
    assert!(socket.tx.is_none() && socket.rx.is_none());
    let (reply, frame) = socket.request(1, bind());
    assert_eq!(result(reply), 0);
    assert_eq!(&reply[4..9], &[2, 1, 0, 0, 0]);
    assert_eq!(frame, None);
    for op in 2..=7 {
        let before = socket;
        assert_eq!(result(socket.request(1, req(op, 1, 0)).0), -9);
        assert_eq!(socket, before);
    }
    assert_eq!(result(socket.request(1, req(5, 2, 18)).0), -11);
    assert_eq!(result(socket.request(1, req(7, 2, 0)).0), 0);
    assert!(socket.closed());
    assert_eq!(result(socket.request(1, bind()).0), -28);
    assert!(socket.closed());
}

#[test]
fn request_validation_is_atomic_before_queue_and_binding_effects() {
    let mut socket = ready();
    let mut oversized = send(1, &[0; 18]);
    oversized[2] = 19;
    let mut wrong_peer = send(1, b"a");
    wrong_peer[7] = 99;
    let mut wrong_port = send(1, b"a");
    wrong_port[8] ^= 1;
    let mut padding = send(1, b"a");
    padding[11] = 1;
    for (bad, code) in [
        (oversized, -90),
        (wrong_peer, -13),
        (wrong_port, -13),
        (padding, -22),
    ] {
        let before = socket;
        assert_eq!(result(socket.request(1, bad).0), code);
        assert_eq!(socket, before);
    }
    for index in [3, 28, 29, 30, 31] {
        let mut bad = req(7, 1, 0);
        bad[index] = 1;
        let before = socket;
        assert_eq!(result(socket.request(1, bad).0), -22);
        assert_eq!(socket, before);
    }
    assert_eq!(result(socket.request(1, req(99, 1, 0)).0), -38);
    let mut unbound = Socket::new(0);
    let mut wrong_bind = bind();
    wrong_bind[7] = 99;
    assert_eq!(result(unbound.request(0, wrong_bind).0), -13);
    assert_eq!(unbound.issued, 0);
}

#[test]
fn ingress_policy_rejects_checksum_lengths_spoofs_and_non_udp() {
    let mut socket = ready();
    let good = encode(b"binary\0\xff", true, LOCAL_MAC);
    let mut cases = [good; 9];
    cases[0][6] ^= 1;
    cases[1][30] ^= 1;
    cases[2][36] ^= 1;
    cases[3][38..40].copy_from_slice(&7u16.to_be_bytes());
    cases[4][40..42].fill(0); // IPv4 permits omission, this profile requires it.
    cases[5][40] ^= 1;
    cases[6][20] = 0x20;
    cases[7][23] = 1;
    cases[8][59] = 1;
    for mut bad in cases {
        Ipv4Packet::new_unchecked(&mut bad[14..]).fill_checksum();
        let before = socket.rx;
        socket.ingress(1, &bad).unwrap();
        assert_eq!(socket.rx, before);
    }
    for length in [0, 14, 27, 41, 59] {
        socket.ingress(1, &good[..length]).unwrap();
    }
    socket.ingress(1, &[0; 61]).unwrap();
    socket.ingress(1, &arp(true, true)).unwrap(); // Unsolicited refresh denied.
    assert_eq!(socket.policy_drops, 16);
    assert_eq!(socket.full_drops, 0);
    assert_eq!(socket.neighbor.unwrap().at, 1);
    socket.ingress(1, &good).unwrap();
    let reply = socket.request(1, req(5, 1, 18)).0;
    assert_eq!(result(reply), 8);
    assert_eq!(&reply[10..18], b"binary\0\xff");
    let mut resolving = Socket::new(0);
    resolving.request(0, bind());
    let mut spoof = arp(true, true);
    spoof[31] = 99;
    resolving.ingress(1, &spoof).unwrap();
    assert!(resolving.neighbor.is_none());
    assert_eq!(resolving.resolving, Some(0));
}

#[test]
fn expiry_clock_and_resolution_failure_clear_queues_and_latch() {
    let mut unresolved = Socket::new(0);
    unresolved.request(0, bind());
    unresolved.request(0, send(1, b"queued"));
    assert_eq!(
        result(unresolved.request(RESOLVE_TICKS, req(3, 1, 0)).0),
        -110
    );
    assert!(unresolved.tx.is_none() && unresolved.generation.is_none());
    assert_eq!(result(unresolved.request(RESOLVE_TICKS, bind()).0), -110);
    let mut socket = ready();
    socket.request(1, send(1, b"queued"));
    socket
        .ingress(1, &encode(b"received", true, LOCAL_MAC))
        .unwrap();
    assert_eq!(
        socket.ingress(NEIGHBOR_TICKS + 1, &arp(true, true)),
        Err(Error::NeighborExpired)
    );
    assert!(socket.tx.is_none() && socket.rx.is_none() && socket.neighbor.is_none());
    assert_eq!(result(socket.request(NEIGHBOR_TICKS + 1, bind()).0), -110);
    let mut backward = ready();
    assert_eq!(result(backward.request(0, req(6, 1, 0)).0), -5);
    assert_eq!(backward.ingress(2, &arp(true, true)), Err(Error::Clock));
    let mut closed = ready();
    closed.request(1, req(7, 1, 0));
    assert_eq!(result(closed.request(NEIGHBOR_TICKS + 1, bind()).0), -110);
    let mut session = Socket::new(u64::MAX - SESSION_TICKS);
    assert_eq!(result(session.request(u64::MAX, bind()).0), -110);
}
