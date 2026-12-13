// SPDX-License-Identifier: BSD-2-Clause
extern crate std;
use super::*;
use smoltcp::wire::{TcpControl, TcpSeqNumber};
use std::cell::{Cell, RefCell};
use std::vec::Vec;

fn connect() -> [u8; 32] {
    let mut request = [0; 32];
    request[0] = 1;
    request[4..8].copy_from_slice(&PEER_IP.octets());
    request[8..10].copy_from_slice(&PEER_PORT.to_le_bytes());
    request
}

fn response_code(response: [u8; 32]) -> i32 {
    i32::from_le_bytes(response[..4].try_into().unwrap())
}

fn lost_syn() -> (Result<(), u8>, Vec<[u8; FRAME]>) {
    let tick = Cell::new(0);
    let request = Cell::new(Some(connect()));
    let output = RefCell::new(Vec::new());
    let result = run(
        17,
        || {
            let value = tick.get();
            tick.set(value + 1);
            value
        },
        || None,
        |frame| output.borrow_mut().push(*frame),
        || request.take(),
        |response| assert_eq!(response_code(response), 0),
    );
    (result, output.into_inner())
}

#[test]
fn lost_syn_retransmits_then_expires_without_an_open_connection() {
    let (result, frames) = lost_syn();
    assert_eq!(result, Err(201));
    let mut syns = 0;
    for frame in frames {
        let len = validate(&frame, false, 42000).unwrap();
        let packet = TcpPacket::new_unchecked(&frame[34..14 + len]);
        if packet.syn() {
            syns += 1;
        }
        assert!(packet.payload().is_empty());
    }
    assert!(syns >= 2, "a lost SYN must be retransmitted before timeout");
}

fn reset_for(syn: &[u8; FRAME]) -> [u8; FRAME] {
    let len = validate(syn, false, 42000).unwrap();
    let original = TcpPacket::new_unchecked(&syn[34..14 + len]);
    let mut response = [0; FRAME];
    let mut ether = EthernetFrame::new_unchecked(&mut response);
    ether.set_src_addr(PEER_MAC);
    ether.set_dst_addr(LOCAL_MAC);
    ether.set_ethertype(EthernetProtocol::Ipv4);
    let caps = ChecksumCapabilities::default();
    Ipv4Repr {
        src_addr: PEER_IP,
        dst_addr: LOCAL_IP,
        next_header: IpProtocol::Tcp,
        payload_len: 20,
        hop_limit: 64,
    }
    .emit(&mut Ipv4Packet::new_unchecked(&mut response[14..34]), &caps);
    TcpRepr {
        src_port: PEER_PORT,
        dst_port: 42000,
        control: TcpControl::Rst,
        seq_number: TcpSeqNumber(0),
        ack_number: Some(original.seq_number() + 1),
        window_len: 0,
        window_scale: None,
        max_seg_size: None,
        sack_permitted: false,
        sack_ranges: [None; 3],
        timestamp: None,
        payload: &[],
    }
    .emit(
        &mut TcpPacket::new_unchecked(&mut response[34..54]),
        &IpAddress::Ipv4(PEER_IP),
        &IpAddress::Ipv4(LOCAL_IP),
        &caps,
    );
    response
}

#[test]
fn authenticated_peer_reset_terminates_the_opening_session() {
    let tick = Cell::new(0);
    let request = Cell::new(Some(connect()));
    let pending = Cell::new(None);
    let emitted = Cell::new(0);
    let result = run(
        19,
        || {
            let value = tick.get();
            tick.set(value + 1);
            value
        },
        || pending.take(),
        |frame| {
            emitted.set(emitted.get() + 1);
            pending.set(Some(reset_for(frame)));
        },
        || request.take(),
        |response| assert_eq!(response_code(response), 0),
    );
    assert_eq!(result, Err(202));
    assert_eq!(emitted.get(), 1);
}

#[test]
fn packet_policy_rejects_other_endpoints_malformed_headers_and_checksums() {
    let (_, frames) = lost_syn();
    let syn = frames[0];
    assert!(validate(&syn, false, 42000).is_some());
    assert!(validate(&syn, false, 42002).is_none());
    let reset = reset_for(&syn);
    assert!(validate(&reset, true, 42000).is_some());
    assert!(validate(&reset, false, 42000).is_none());
    for (index, value) in [
        (0, 9),
        (6, 8),
        (12, 0x86),
        (14, 0x46),
        (16, 0xff),
        (20, 0x20),
        (21, 1),
        (22, 0),
        (23, 17),
        (30, 99),
        (34, 1),
        (46, 0x10),
        (47, 0xff),
        (50, 1),
        (127, 1),
    ] {
        let mut bad = reset;
        bad[index] = value;
        assert!(validate(&bad, true, 42000).is_none(), "packet byte {index}");
    }
    let mut bad_fragment = reset;
    bad_fragment[20] = 0x20;
    Ipv4Packet::new_unchecked(&mut bad_fragment[14..]).fill_checksum();
    assert!(validate(&bad_fragment, true, 42000).is_none());
}

#[test]
fn endpoint_and_record_denials_preserve_idle_state_and_device_pressure() {
    let mut link = Link::new();
    let mut iface = Interface::new(
        Config::new(HardwareAddress::Ip),
        &mut link,
        Instant::from_millis(0),
    );
    let mut rx = [0; 64];
    let mut tx = [0; 8];
    let mut socket = Socket::new(
        SocketBuffer::new(&mut rx[..]),
        SocketBuffer::new(&mut tx[..]),
    );
    let mut owner = Session::new();
    let mut bad = connect();
    bad[7] = 99;
    assert_eq!(
        response_code(owner.request(bad, 0, &mut iface, &mut socket).unwrap().0),
        -13
    );
    let mut listen = [0; 32];
    listen[0] = 2;
    assert_eq!(
        response_code(owner.request(listen, 0, &mut iface, &mut socket).unwrap().0),
        -13
    );
    for index in [1, 2, 3, 10, 28, 31] {
        let mut bad = connect();
        bad[index] = 1;
        assert_eq!(
            response_code(owner.request(bad, 0, &mut iface, &mut socket).unwrap().0),
            -22
        );
    }
    let mut write = [0; 32];
    write[0] = 3;
    write[1] = 1;
    write[2] = 18;
    assert_eq!(
        response_code(owner.request(write, 0, &mut iface, &mut socket).unwrap().0),
        -9
    );
    assert_eq!(owner.phase, Phase::Idle);
    assert_eq!(owner.generation, 0);
    assert_eq!(socket.state(), State::Closed);
    phy::TxToken::consume(
        link.transmit(Instant::from_millis(0)).unwrap(),
        40,
        |bytes| bytes.fill(1),
    );
    assert!(link.transmit(Instant::from_millis(0)).is_none());
    link.received = Some(40);
    assert!(link.receive(Instant::from_millis(0)).is_none());
    assert_eq!(link.queued.take(), Some(40));
    assert!(link.receive(Instant::from_millis(0)).is_some());
    assert!(link.received.is_none());
}

#[cfg(feature = "demo-link")]
mod demo {
    use super::*;

    fn tagged(op: u8, generation: u8) -> [u8; 32] {
        let mut request = [0; 32];
        request[..4].copy_from_slice(&[op, generation, 0, 1]);
        request
    }

    fn bind() -> [u8; 32] {
        let mut request = tagged(1, 0);
        request[4..8].copy_from_slice(&LOCAL_IP.octets());
        request[8..10].copy_from_slice(&42000u16.to_le_bytes());
        request
    }

    fn ready() -> Demo {
        let mut demo = Demo::new(0);
        let (response, frame) = demo.request(0, bind(), true).unwrap();
        assert_eq!(response_code(response), 0);
        assert_eq!(response[4], 1);
        let frame = frame.unwrap();
        assert_eq!(&frame[..60], &crate::ipv4::arp(false, false));
        assert_eq!(&frame[60..], &[0; 68]);
        let mut resolution = [0; FRAME];
        resolution[..60].copy_from_slice(&crate::ipv4::arp(true, true));
        assert!(demo.ingress(1, &resolution, true).unwrap());
        demo
    }

    #[test]
    fn scope_endpoint_and_stop_denials_preserve_udp_lifetime() {
        let mut demo = Demo::new(0);
        assert_eq!(
            response_code(demo.request(0, bind(), false).unwrap().0),
            -13
        );
        assert!(!demo.bound);
        assert_eq!(
            response_code(demo.request(0, tagged(8, 0), true).unwrap().0),
            -13
        );
        let mut wrong_bind = bind();
        wrong_bind[7] = 99;
        assert_eq!(
            response_code(demo.request(0, wrong_bind, true).unwrap().0),
            -13
        );
        assert!(!demo.bound);
        let mut demo = ready();
        let mut send = tagged(2, 1);
        send[4..8].copy_from_slice(&[192, 0, 2, 99]);
        send[8..10].copy_from_slice(&PEER_PORT.to_le_bytes());
        assert_eq!(response_code(demo.request(1, send, true).unwrap().0), -13);
        assert!(demo.request(1, tagged(3, 1), true).unwrap().1.is_none());
        assert_eq!(
            response_code(demo.request(1, tagged(7, 1), true).unwrap().0),
            0
        );
        assert!(!demo.bound);
        assert!(demo.udp.is_none());
        assert_eq!(
            response_code(demo.request(2, tagged(6, 1), true).unwrap().0),
            -9
        );
        assert_eq!(response_code(demo.request(2, bind(), true).unwrap().0), -9);
        // Retired UDP no longer owns a clock or neighbor. TCP can spend its
        // full ten seconds in TIME-WAIT without reviving or expiring that path.
        assert_eq!(demo.tick(2000), Ok(()));
    }

    #[test]
    fn malformed_extension_is_dropped_before_arp_resolution() {
        let mut demo = Demo::new(0);
        demo.request(0, bind(), true).unwrap();
        let mut frame = [0; FRAME];
        frame[..60].copy_from_slice(&crate::ipv4::arp(true, true));
        frame[127] = 1;
        assert!(demo.ingress(1, &frame, true).unwrap());
        let status = demo.request(1, tagged(6, 1), true).unwrap().0;
        assert_eq!(status[5], 0);
        assert_eq!(status[8], 1);
        frame[127] = 0;
        assert!(demo.ingress(2, &frame, true).unwrap());
        let status = demo.request(2, tagged(6, 1), true).unwrap().0;
        assert_eq!(status[5], 1);
        assert_eq!(status[8], 1);
    }

    #[test]
    fn active_udp_expiry_closes_the_shared_session() {
        let mut demo = ready();
        assert_eq!(demo.tick(crate::ipv4::NEIGHBOR_TICKS), Ok(()));
        assert_eq!(demo.tick(crate::ipv4::NEIGHBOR_TICKS + 1), Err(206));
        assert!(matches!(demo.request(1002, tagged(6, 1), true), Err(206)));
    }

    #[test]
    fn unknown_multiplex_tags_cannot_start_transport() {
        let tick = Cell::new(0);
        let mut request = [0; 32];
        request[0] = 6;
        request[3] = 2;
        let request = Cell::new(Some(request));
        let replies = RefCell::new(Vec::new());
        let outcome = run(
            1,
            || {
                let value = tick.get();
                tick.set(value + 1);
                value
            },
            || panic!("idle transport must not poll"),
            |_| panic!("invalid tag cannot produce a packet"),
            || request.take(),
            |response| replies.borrow_mut().push(response_code(response)),
        );
        assert_eq!(outcome, Err(200));
        assert_eq!(*replies.borrow(), [-22]);
    }
}
