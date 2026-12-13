// SPDX-License-Identifier: BSD-2-Clause
use super::*;

fn resolved() -> Link {
    let mut link = Link::new(0);
    assert_eq!(link.step(0, None), Ok(Some(arp(false, false))));
    assert_eq!(
        link.step(1, Some(&arp(true, true))),
        Ok(Some(echo(false, false)))
    );
    link
}

#[test]
fn arp_and_echo_both_directions_have_one_output_and_no_replay() {
    let mut link = resolved();
    // The transport can hold the returned frame until it has TX capacity.
    // This owner retains no second frame or retry and cannot advance on replay.
    assert_eq!(link.step(2, None), Ok(None));
    assert_eq!(link.step(3, Some(&arp(true, true))), Ok(None));
    assert_eq!(link.denied(), 1);
    assert_eq!(link.step(4, Some(&echo(true, true))), Ok(None));
    assert!(!link.complete());
    let response = link.step(5, Some(&arp(true, false))).unwrap().unwrap();
    assert_eq!(response, arp(false, true));
    assert!(allows_egress(&response));
    assert_eq!(link.step(6, Some(&arp(true, false))), Ok(None));
    assert_eq!(link.denied(), 2);
    let response = link.step(7, Some(&echo(true, false))).unwrap().unwrap();
    assert_eq!(response, echo(false, true));
    assert!(allows_egress(&response));
    assert!(link.complete());
    assert_eq!(link.step(8, Some(&echo(true, false))), Ok(None));
    assert_eq!(link.denied(), 3);
    for frame in [arp(false, false), echo(false, false), response] {
        assert_eq!(frame.len(), FRAME_BYTES);
        assert!(allows_egress(&frame));
    }
    assert!(core::mem::size_of::<Link>() <= 64);
}

#[test]
fn malformed_spoofed_and_unsupported_frames_preserve_state() {
    let mut link = Link::new(0);
    link.step(0, None).unwrap();
    let previous = link;
    let good = arp(true, true);
    // Same MAC, false IPv4 neighbor claim. This is also the guest peer control.
    let mut spoof = good;
    spoof[31] = 99;
    assert_eq!(link.step(0, Some(&spoof)), Ok(None));
    assert_eq!(link.denied(), 1);
    assert_eq!(link.phase, previous.phase);
    assert_eq!(link.resolved, None);
    for length in 0..60 {
        assert_eq!(link.step(0, Some(&good[..length])), Ok(None));
    }
    assert_eq!(link.step(0, Some(&[0; 61])), Ok(None));
    // Every byte is constrained, including the reserved ARP padding.
    for index in 0..60 {
        let mut bad = good;
        bad[index] ^= 1;
        assert_eq!(link.step(0, Some(&bad)), Ok(None), "ARP byte {index}");
    }
    assert_eq!(link.phase, Phase::Resolve);
    assert_eq!(link.resolved, None);
    assert_eq!(link.step(1, Some(&good)), Ok(Some(echo(false, false))));
    let good = echo(true, true);
    for index in 0..60 {
        let mut bad = good;
        bad[index] ^= 1;
        assert_eq!(link.step(1, Some(&bad)), Ok(None), "IP byte {index}");
    }
    // Recompute checksums so the policy also rejects structurally valid
    // fragments, unsupported transports and non-peer addresses.
    for (offset, value) in [(20, 0x20), (23, 17), (30, 10), (14, 0x46)] {
        let mut bad = good;
        bad[offset] = value;
        if offset != 14 {
            Ipv4Packet::new_unchecked(&mut bad[14..]).fill_checksum();
        }
        assert_eq!(link.step(1, Some(&bad)), Ok(None));
    }
    assert_eq!(link.phase, Phase::Ping);
    assert_eq!(
        link.resolved,
        Some(Neighbor {
            at: 1,
            mac: PEER_MAC
        })
    );
    assert_eq!(link.step(2, Some(&good)), Ok(None));
    assert_eq!(link.phase, Phase::PeerArp);
}

#[test]
fn resolution_expiry_clock_and_session_fail_permanently() {
    let mut unresolved = Link::new(0);
    unresolved.step(0, None).unwrap();
    assert_eq!(unresolved.step(RESOLVE_TICKS - 1, None), Ok(None));
    assert_eq!(
        unresolved.step(RESOLVE_TICKS, Some(&arp(true, true))),
        Err(Error::Timeout)
    );
    assert_eq!(
        unresolved.step(0, Some(&arp(true, true))),
        Err(Error::Timeout)
    );
    let mut expired = resolved();
    assert_eq!(expired.step(NEIGHBOR_TICKS, None), Ok(None));
    assert_eq!(
        expired.step(NEIGHBOR_TICKS + 1, Some(&echo(true, true))),
        Err(Error::NeighborExpired)
    );
    assert_eq!(expired.resolved, None);
    assert_eq!(
        expired.step(NEIGHBOR_TICKS + 2, Some(&arp(true, true))),
        Err(Error::NeighborExpired)
    );
    let mut backward = resolved();
    assert_eq!(backward.step(0, None), Err(Error::Clock));
    assert_eq!(backward.step(2, None), Err(Error::Clock));
    let mut timeout = resolved();
    assert_eq!(timeout.step(SESSION_TICKS, None), Err(Error::Timeout));
    // Large absolute epochs cannot overflow deadline calculations.
    let mut epoch = Link::new(u64::MAX - RESOLVE_TICKS);
    assert!(
        epoch
            .step(u64::MAX - RESOLVE_TICKS, None)
            .unwrap()
            .is_some()
    );
    assert_eq!(epoch.step(u64::MAX, None), Err(Error::Timeout));
}

#[test]
fn egress_rejects_invalid_fields_and_unsupported_traffic() {
    for good in [
        arp(false, false),
        arp(false, true),
        echo(false, false),
        echo(false, true),
    ] {
        assert!(allows_egress(&good));
        for index in 0..60 {
            let mut bad = good;
            bad[index] ^= 1;
            assert!(!allows_egress(&bad), "outbound byte {index}");
        }
        for length in [0, 14, 42, 59] {
            assert!(!allows_egress(&good[..length]));
        }
    }
    assert!(!allows_egress(&[0; 1514]));
    for good in [
        arp(true, false),
        arp(true, true),
        echo(true, false),
        echo(true, true),
    ] {
        assert!(!allows_egress(&good));
    }
}

#[test]
fn peer_echo_returns_the_received_challenge() {
    let mut link = resolved();
    link.step(2, Some(&echo(true, true))).unwrap();
    link.step(3, Some(&arp(true, false))).unwrap();
    let challenge = [
        0x37, 0x92, 3, 0xff, 8, 0, 0x8a, 0x11, 6, 9, 41, 12, 78, 90, 12, 18, 36, 89,
    ];
    let input = echo_data(true, false, &challenge, LOCAL_MAC);
    let output = link.step(4, Some(&input)).unwrap().unwrap();
    assert_eq!(&output[42..60], &challenge);
    assert_eq!(output, echo_data(false, true, &challenge, PEER_MAC));
    assert!(allows_egress(&output));
    assert!(link.complete());
}
