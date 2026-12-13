// SPDX-License-Identifier: BSD-2-Clause
use super::*;
use Error::{Clock, Denied, Exhausted, Full, Stale};

const INSTANCE: Instance = Instance {
    service: 7,
    link: 3,
};
const TCP: Grant = Grant {
    instance: INSTANCE,
    protocol: Protocol::Tcp,
    generation: 21,
};
const UDP: Grant = Grant {
    instance: INSTANCE,
    protocol: Protocol::Udp,
    generation: 22,
};
const LOCAL: SocketAddrV4 = SocketAddrV4::new(LOCAL_IP, 42000);
const SECOND: SocketAddrV4 = SocketAddrV4::new(LOCAL_IP, 42002);
const PEER: SocketAddrV4 = SocketAddrV4::new(PEER_IP, 42001);
const PAIR: Endpoints = Endpoints::Flow {
    local: LOCAL,
    peer: PEER,
};
type Service = Owner<u32>;

fn rules() -> [Rule; 9] {
    let mut id = 0;
    [
        TcpConnect,
        TcpTransmit,
        TcpReply,
        UdpBind,
        UdpSend,
        UdpTransmit,
        UdpReply,
        ArpRequest,
        ArpReply,
    ]
    .map(|operation| {
        id += 1;
        Rule {
            id,
            operation,
            action: Action::Allow,
            local_port: None,
        }
    })
}

fn active(until: u64) -> (Service, Handle, Handle) {
    let mut s = Service::new(INSTANCE, TCP.generation, UDP.generation, 0).unwrap();
    assert_eq!(s.open(0, TCP, LOCAL, PEER, until), Err(Denied));
    s.replace(0, s.revision(), &rules()).unwrap();
    let tcp = s.open(0, TCP, LOCAL, PEER, until).unwrap();
    let udp = s.open(0, UDP, LOCAL, PEER, until).unwrap();
    (s, tcp, udp)
}

fn exchange(s: &mut Service, h: Handle, tx: Operation, rx: Operation) {
    s.queue(0, h, tx, PAIR, 10).unwrap();
    assert_eq!(s.transmit(0, h, |v| v == 10), Ok(true));
    s.queue(0, h, rx, PAIR, 20).unwrap();
    s.queue(0, h, tx, PAIR, 30).unwrap();
    assert_eq!(s.transmit(0, h, |_| false), Ok(false));
}

fn pending() -> (Service, Handle, Handle) {
    let (mut s, tcp, udp) = active(2000);
    exchange(&mut s, tcp, TcpTransmit, TcpReply);
    s.solicit(0, udp, || true).unwrap();
    s.learn(0, udp, LINK).unwrap();
    exchange(&mut s, udp, UdpTransmit, UdpReply);
    (s, tcp, udp)
}

fn preserved(s: &mut Service, h: Handle, now: u64) {
    assert_eq!(s.receive(now, h), Ok(Some(20)));
    assert_eq!(s.transmit(now, h, |v| v == 30), Ok(true));
    assert_eq!(s.receive(now, h), Ok(None));
}

fn retired(s: &mut Service, h: Handle, now: u64) {
    assert_eq!(s.receive(now, h), Err(Stale));
    assert_eq!(s.transmit(now, h, |_| panic!("retired retry")), Err(Stale));
    assert_eq!(s.close(h), Err(Stale));
}

#[test]
fn policy_changes_retire_only_the_affected_flow() {
    for index in 0..rules().len() {
        let (mut s, tcp, udp) = pending();
        let mut changed = rules();
        changed[index].action = Action::Deny;
        for rule in &mut changed {
            rule.id += 100;
        }
        let next = s.replace(1, s.revision(), &changed).unwrap();
        let (dead, live, tx_id) = if index < 3 {
            (tcp, udp, 106)
        } else {
            (udp, tcp, 102)
        };
        retired(&mut s, dead, 1);
        let approval = s.approval(1, live).unwrap();
        assert_eq!(approval.revision, next);
        assert_eq!(approval.transmit, tx_id);
        preserved(&mut s, live, 1);
    }
}

#[test]
fn rollback_is_a_new_commit_and_never_restores_old_work() {
    let (mut s, tcp, udp) = pending();
    let old = s.revision();
    let denied = s.replace(1, old, &[]).unwrap();
    assert_eq!(s.replace(1, old, &rules()), Err(Stale));
    let restored = s.replace(2, denied, &rules()).unwrap();
    assert_eq!(restored.number, old.number + 2);
    let fresh = s.open(2, TCP, SECOND, PEER, 100).unwrap();
    retired(&mut s, tcp, 2);
    retired(&mut s, udp, 2);
    assert_eq!(s.receive(2, fresh), Ok(None));
    assert_eq!(s.transmit(2, fresh, |_| panic!("revived work")), Ok(false));
    assert_eq!(s.open(2, UDP, LOCAL, PEER, 100), Err(Exhausted));
}

#[test]
fn rejected_updates_leave_both_queues_and_revision_intact() {
    let (mut s, tcp, udp) = pending();
    let rev = s.revision();
    let mut bad = rules();
    bad[8].id = 1;
    assert_eq!(
        s.replace(1, rev, &bad),
        Err(Error::Invalid(Invalid::DuplicateId(1)))
    );
    let foreign = Revision {
        instance: Instance {
            service: 8,
            ..INSTANCE
        },
        ..rev
    };
    assert_eq!(s.replace(1, foreign, &[]), Err(Stale));
    assert_eq!(s.revision(), rev);
    preserved(&mut s, tcp, 1);
    preserved(&mut s, udp, 1);
}

#[test]
fn revision_exhaustion_cannot_wrap_or_disable_cleanup() {
    let (mut s, tcp, udp) = pending();
    s.revision.number = u64::MAX - 1;
    let last = s.replace(1, s.revision(), &rules()).unwrap();
    assert_eq!(last.number, u64::MAX);
    assert_eq!(s.replace(1, last, &[]), Err(Exhausted));
    assert_eq!(s.revision(), last);
    preserved(&mut s, tcp, 1);
    assert_eq!(s.close(udp), Ok(()));
}

#[test]
fn only_solicited_resolution_and_successful_submission_enable_udp_replies() {
    let (mut s, tcp, udp) = active(2000);
    assert_eq!(s.learn(0, udp, LINK), Err(Denied));
    assert_eq!(s.solicit(0, tcp, || panic!("TCP solicit")), Err(Denied));
    assert_eq!(s.solicit(0, udp, || false), Ok(false));
    assert_eq!(s.learn(0, udp, LINK), Err(Denied));
    s.queue(0, udp, UdpTransmit, PAIR, 5).unwrap();
    assert_eq!(s.transmit(0, udp, |_| panic!("unresolved")), Err(Denied));
    s.solicit(0, udp, || true).unwrap();
    let wrong = Endpoints::Link {
        local: PEER_IP,
        peer: LOCAL_IP,
    };
    assert_eq!(s.learn(1, udp, wrong), Err(Denied));
    s.learn(2, udp, LINK).unwrap();
    assert_eq!(s.transmit(2, udp, |_| false), Ok(false));
    assert_eq!(s.queue(2, udp, UdpReply, PAIR, 6), Err(Denied));
    assert_eq!(s.transmit(2, udp, |v| v == 5), Ok(true));
    s.queue(3, udp, UdpReply, PAIR, 7).unwrap();
    assert_eq!(s.learn(100, udp, LINK), Err(Denied));
    s.replace(1001, s.revision(), &rules()).unwrap();
    retired(&mut s, udp, 1002);
    assert!(s.approval(1002, tcp).is_ok());
}

#[test]
fn resolution_binding_and_session_deadlines_are_exclusive() {
    let (mut s, _, udp) = active(2000);
    s.solicit(0, udp, || true).unwrap();
    assert_eq!(s.learn(300, udp, LINK), Err(Stale));
    let (mut s, tcp, udp) = active(20);
    s.solicit(0, udp, || true).unwrap();
    s.learn(0, udp, LINK).unwrap();
    exchange(&mut s, udp, UdpTransmit, UdpReply);
    assert!(s.approval(19, udp).is_ok());
    retired(&mut s, udp, 20);
    retired(&mut s, tcp, 20);
    let next = s.open(2499, TCP, SECOND, PEER, u64::MAX).unwrap();
    retired(&mut s, next, 2500);
}

#[test]
fn identity_direction_and_capacity_are_checked_before_effects() {
    let (mut s, tcp, udp) = active(100);
    let foreign = Instance {
        link: 9,
        ..INSTANCE
    };
    for grant in [
        Grant {
            instance: foreign,
            ..TCP
        },
        Grant {
            generation: 22,
            ..TCP
        },
    ] {
        assert_eq!(s.revoke(grant), Err(Stale));
        assert_eq!(s.approval(0, Handle { grant, ..tcp }), Err(Stale));
    }
    assert_eq!(s.approval(0, Handle { socket: 2, ..tcp }), Err(Stale));
    assert_eq!(s.open(0, TCP, SECOND, PEER, 100), Err(Full));
    assert_eq!(s.queue(0, tcp, UdpTransmit, PAIR, 3), Err(Denied));
    assert_eq!(s.queue(0, udp, TcpReply, PAIR, 4), Err(Denied));
    let other = Endpoints::Flow {
        local: SECOND,
        peer: PEER,
    };
    assert_eq!(s.queue(0, tcp, TcpTransmit, other, 1), Err(Denied));
    exchange(&mut s, tcp, TcpTransmit, TcpReply);
    assert_eq!(s.queue(0, tcp, TcpTransmit, PAIR, 8), Err(Full));
    assert_eq!(s.queue(0, tcp, TcpReply, PAIR, 9), Err(Full));
    s.close(tcp).unwrap();
    assert_eq!(s.open(0, TCP, LOCAL, PEER, 100), Err(Exhausted));
    let second = s.open(0, TCP, SECOND, PEER, 100).unwrap();
    s.close(second).unwrap();
    assert_eq!(s.open(0, TCP, LOCAL, PEER, 100), Err(Exhausted));
}

#[test]
fn explicit_grant_revocation_survives_policy_replacement() {
    let (mut s, tcp, udp) = pending();
    s.revoke(TCP).unwrap();
    s.replace(1, s.revision(), &rules()).unwrap();
    retired(&mut s, tcp, 1);
    assert_eq!(s.open(1, TCP, SECOND, PEER, 100), Err(Stale));
    preserved(&mut s, udp, 1);
}

#[test]
fn clock_loss_is_terminal_even_after_time_recovers() {
    for backward in [false, true] {
        let (mut s, tcp, udp) = pending();
        s.advance(5).unwrap();
        if backward {
            assert_eq!(s.advance(4), Err(Clock));
        } else {
            s.clock_failed();
        }
        assert_eq!(s.replace(6, s.revision(), &rules()), Err(Clock));
        assert_eq!(s.transmit(7, tcp, |_| panic!("clock lost")), Err(Clock));
        assert_eq!(s.receive(8, udp), Err(Clock));
        assert!(s.tcp.flow.is_none() && s.udp.flow.is_none());
        s.revoke(UDP).unwrap();
    }
}
