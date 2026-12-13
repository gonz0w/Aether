// SPDX-License-Identifier: BSD-2-Clause
use super::Action::{Allow, Deny};
use super::Operation::*;
use super::*;

const DEFAULT: Decision = Decision {
    action: Deny,
    rule_id: None,
};
const LOCAL: Ipv4Addr = Ipv4Addr::new(192, 0, 2, 1);
const PEER: Ipv4Addr = Ipv4Addr::new(192, 0, 2, 2);

fn rule(id: u16, operation: Operation, local_port: Option<u16>, action: Action) -> Rule {
    Rule {
        id,
        operation,
        local_port,
        action,
    }
}

fn flow(port: u16) -> Endpoints {
    Endpoints::Flow {
        local: SocketAddrV4::new(LOCAL, port),
        peer: SocketAddrV4::new(PEER, 42001),
    }
}

#[test]
fn first_terminal_match_and_explicit_deny_are_observable() {
    assert_eq!(
        Policy::validate(&[])
            .unwrap()
            .evaluate(TcpConnect, flow(42000)),
        DEFAULT
    );
    let rules = [
        rule(9, TcpConnect, Some(42000), Deny),
        rule(3, TcpConnect, None, Allow),
    ];
    let policy = Policy::validate(&rules).unwrap();
    assert_eq!(
        policy.evaluate(TcpConnect, flow(42000)),
        Decision {
            action: Deny,
            rule_id: Some(9)
        }
    );
    assert_eq!(
        policy.evaluate(TcpConnect, flow(42002)),
        Decision {
            action: Allow,
            rule_id: Some(3)
        }
    );
    assert_eq!(policy.evaluate(TcpTransmit, flow(42002)), DEFAULT);
    assert_eq!(policy.evaluate(TcpReply, flow(42002)), DEFAULT);
}

#[test]
fn each_operation_matches_only_its_direction_protocol_and_endpoint_shape() {
    let arp = Endpoints::Link {
        local: LOCAL,
        peer: PEER,
    };
    let bind = Endpoints::Bind(SocketAddrV4::new(LOCAL, 42000));
    let pair = flow(42000);
    let cases = [
        (ArpRequest, arp),
        (ArpReply, arp),
        (UdpBind, bind),
        (UdpSend, pair),
        (UdpTransmit, pair),
        (UdpReply, pair),
        (TcpConnect, pair),
        (TcpTransmit, pair),
        (TcpReply, pair),
    ];
    for (selected, expected) in cases {
        let rules = [rule(7, selected, None, Allow)];
        let policy = Policy::validate(&rules).unwrap();
        for (operation, _) in cases {
            for ep in [arp, bind, pair] {
                let result = if operation == selected && ep == expected {
                    Decision {
                        action: Allow,
                        rule_id: Some(7),
                    }
                } else {
                    DEFAULT
                };
                assert_eq!(
                    policy.evaluate(operation, ep),
                    result,
                    "{selected:?} {operation:?} {ep:?}"
                );
            }
        }
    }
}

#[test]
fn wildcard_cannot_expand_the_fixed_link() {
    let rules = [
        rule(1, TcpTransmit, None, Allow),
        rule(2, UdpReply, None, Allow),
        rule(3, UdpBind, None, Allow),
        rule(4, ArpReply, None, Allow),
    ];
    let policy = Policy::validate(&rules).unwrap();
    let wrong = Ipv4Addr::new(192, 0, 2, 9);
    for op in [TcpTransmit, UdpReply] {
        for (local, peer, port) in [
            (wrong, PEER, 42001),
            (LOCAL, wrong, 42001),
            (LOCAL, PEER, 42000),
        ] {
            assert_eq!(
                policy.evaluate(
                    op,
                    Endpoints::Flow {
                        local: SocketAddrV4::new(local, 42000),
                        peer: SocketAddrV4::new(peer, port)
                    }
                ),
                DEFAULT
            );
        }
        assert_eq!(policy.evaluate(op, flow(0)), DEFAULT);
    }
    assert_eq!(policy.evaluate(UdpReply, flow(42002)), DEFAULT);
    assert_eq!(
        policy.evaluate(UdpBind, Endpoints::Bind(SocketAddrV4::new(wrong, 42000))),
        DEFAULT
    );
    assert_eq!(
        policy.evaluate(UdpBind, Endpoints::Bind(SocketAddrV4::new(LOCAL, 42002))),
        DEFAULT
    );
    assert_eq!(
        policy.evaluate(
            ArpReply,
            Endpoints::Link {
                local: PEER,
                peer: LOCAL
            }
        ),
        DEFAULT
    );
}

#[test]
fn invalid_candidates_are_rejected_whole() {
    let allow = rule(1, TcpReply, None, Allow);
    let original = [allow];
    let live = Policy::validate(&original).unwrap();
    assert_eq!(
        Policy::validate(&[allow; 17]).unwrap_err(),
        Invalid::TooManyRules
    );
    for (bad, error) in [
        (rule(0, UdpBind, None, Deny), Invalid::ZeroId),
        (rule(1, UdpBind, None, Deny), Invalid::DuplicateId(1)),
        (
            rule(2, ArpRequest, Some(42000), Allow),
            Invalid::InvalidPort(2),
        ),
        (rule(3, UdpSend, Some(42002), Deny), Invalid::InvalidPort(3)),
        (rule(4, TcpConnect, Some(0), Allow), Invalid::InvalidPort(4)),
        (rule(5, TcpReply, Some(42002), Deny), Invalid::Shadowed(5)),
    ] {
        assert_eq!(Policy::validate(&[allow, bad]).unwrap_err(), error);
    }
    assert_eq!(
        Policy::validate(&[
            rule(2, TcpReply, Some(42000), Allow),
            rule(3, TcpReply, Some(42002), Deny),
            allow,
        ])
        .unwrap_err(),
        Invalid::Shadowed(1)
    );
    assert_eq!(
        live.evaluate(TcpReply, flow(42002)),
        Decision {
            action: Allow,
            rule_id: Some(1)
        }
    );
}
