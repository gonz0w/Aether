// SPDX-License-Identifier: BSD-2-Clause
#[path = "../../../user/native-connections/pipe.rs"]
mod pipe;
#[path = "../../../user/native-connections/socket_dispatch.rs"]
mod socket_dispatch;
#[path = "../../../user/native-connections/socketpair.rs"]
mod socketpair;
use pipe::Caller;
use socket_dispatch::Owner;
fn create(owner: &mut Owner, who: Caller) -> [u8; 32] {
    owner.request(who, &[0; 32])
}
#[test]
fn stale_identity_and_terminal_cleanup() {
    let mut owner = Owner::new(415);
    let a = Caller::Participant {
        slot: 0,
        generation: 1,
    };
    let b = Caller::Participant {
        slot: 0,
        generation: 2,
    };
    assert_eq!(create(&mut owner, a)[0], 1);
    assert!(owner.admit(a));
    let first = create(&mut owner, a);
    assert_eq!(first[0], 0);
    assert_eq!(create(&mut owner, b)[0], 1);
    owner.stopped(b);
    assert!(!owner.is_clean());
    let mut write = [0; 32];
    write[0] = 2;
    write[4] = 1;
    write[8..16].copy_from_slice(&first[8..16]);
    write[16] = 42;
    assert_eq!(owner.request(a, &write)[0], 0);
    owner.stopped(a);
    assert!(owner.is_clean());
    assert!(owner.admit(b));
    let second = create(&mut owner, b);
    assert_eq!(second[0], 0);
    assert_ne!(second[8..16], first[8..16]);
    assert_eq!(owner.request(b, &write)[0], 1);
    owner.stopped(b);
    assert!(owner.is_clean());
}
#[test]
fn malformed_request_does_not_mutate() {
    let mut owner = Owner::new(1);
    let who = Caller::Parent;
    assert!(owner.admit(who));
    for (index, value) in [(0, 13), (4, 17), (8, 1), (31, 1)] {
        let mut frame = [0; 32];
        frame[index] = value;
        assert_eq!(owner.request(who, &frame)[0], 6);
        assert!(owner.is_clean());
    }
    assert_eq!(create(&mut owner, who)[0], 0);
}

#[test]
fn private_listener_grants_readiness_and_generation() {
    let mut o = Owner::new(1);
    let server = Caller::Participant {
        slot: 0,
        generation: 1,
    };
    let client = Caller::Participant {
        slot: 1,
        generation: 1,
    };
    let foreign = Caller::Child(99);
    assert!(o.admit(server));
    assert!(o.admit(client));
    assert!(o.grant_listener(server, client));
    fn request(o: &mut Owner, c: Caller, op: u8, h: u64, name: &[u8]) -> [u8; 32] {
        let mut b = [0; 32];
        b[0] = op;
        b[4] = name.len() as u8;
        b[8..16].copy_from_slice(&h.to_le_bytes());
        b[16..16 + name.len()].copy_from_slice(name);
        o.request(c, &b)
    }
    fn handle(b: [u8; 32]) -> u64 {
        assert_eq!(b[0], 0);
        u64::from_le_bytes(b[8..16].try_into().unwrap())
    }
    let s = handle(request(&mut o, server, 7, 0, &[]));
    let c = handle(request(&mut o, client, 7, 0, &[]));
    assert_eq!(request(&mut o, foreign, 8, s, b"x11")[0], 1);
    assert_eq!(request(&mut o, client, 8, c, b"x11")[0], 1);
    assert_eq!(request(&mut o, server, 8, s, b"command")[0], 1);
    assert_eq!(request(&mut o, server, 8, s, b"x11")[0], 0);
    assert_eq!(request(&mut o, client, 10, c, b"x11")[0], 5);
    assert_eq!(request(&mut o, server, 9, s, &[])[0], 0);
    assert_eq!(request(&mut o, server, 11, s, &[])[0], 2);
    assert_eq!(request(&mut o, client, 10, c, b"x11")[0], 0);
    assert_eq!(request(&mut o, server, 6, s, &[])[4], 1);
    let accepted = handle(request(&mut o, server, 11, s, &[]));
    assert_eq!(request(&mut o, server, 6, accepted, &[])[4], 2);
    assert_eq!(request(&mut o, client, 2, c, b"abc")[4], 3);
    assert_eq!(request(&mut o, server, 6, accepted, &[])[4], 3);
    assert_eq!(request(&mut o, client, 3, c, &[])[0], 0);
    assert_eq!(request(&mut o, server, 6, accepted, &[])[4], 5);
    o.stopped(client);
    o.stopped(server);
    assert!(o.is_clean());
    assert!(o.admit(server));
    assert!(o.admit(client));
    assert!(o.grant_listener(server, client));
    assert_eq!(request(&mut o, server, 6, accepted, &[])[0], 1);
}

#[test]
fn abandoned_pending_connection_is_drained_by_owner_cleanup() {
    let mut o = Owner::new(7);
    let server = Caller::Parent;
    let client = Caller::Child(7);
    assert!(o.admit(server) && o.admit(client) && o.grant_listener(server, client));
    fn req(o: &mut Owner, c: Caller, op: u8, h: u64, name: &[u8]) -> [u8; 32] {
        let mut b = [0; 32];
        b[0] = op;
        b[4] = name.len() as u8;
        b[8..16].copy_from_slice(&h.to_le_bytes());
        b[16..16 + name.len()].copy_from_slice(name);
        o.request(c, &b)
    }
    let b = req(&mut o, server, 7, 0, &[]);
    let s = u64::from_le_bytes(b[8..16].try_into().unwrap());
    let b = req(&mut o, client, 7, 0, &[]);
    let c = u64::from_le_bytes(b[8..16].try_into().unwrap());
    assert_eq!(req(&mut o, server, 8, s, b"x11")[0], 0);
    assert_eq!(req(&mut o, server, 9, s, &[])[0], 0);
    assert_eq!(req(&mut o, client, 10, c, b"x11")[0], 0);
    assert_eq!(req(&mut o, client, 2, c, b"queued")[4], 6);
    o.stopped(client);
    assert_eq!(req(&mut o, server, 11, s, &[])[0], 1);
    assert_eq!(req(&mut o, server, 3, s, &[])[0], 0);
    o.stopped(server);
    assert!(o.is_clean());
}
