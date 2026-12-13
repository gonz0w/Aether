// SPDX-License-Identifier: BSD-2-Clause
use super::*;
use control::Channels;
use filter::{Binding, Control};

const CLIENT: Binding = Binding {
    instance: crate::firewall::state::Instance {
        service: 29,
        link: 0xd1010201,
    },
    reader: 0xd1020201,
};

struct Idle;
impl Channels for Idle {
    fn read(&mut self, reader: u64, _: &mut [u8]) -> i64 {
        assert!(matches!(reader, 0xd1040201 | 0xd1060201));
        -11
    }
    fn write(&mut self, _: u64, _: &[u8]) -> i64 {
        panic!("no request, no reply")
    }
}

#[test]
fn restart_starts_denied_and_old_sockets_have_no_transport_effect() {
    let turn = Cell::new(0);
    let mut io = Idle;
    let requests = [
        (connect(), -13),
        (demo::tagged(5, 1), -9),
        (
            [
                4, 1, 7, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
                0, 0, 0, 0,
            ],
            -9,
        ),
    ];
    let outcome = run(
        29,
        Control::managed(CLIENT, &mut io),
        || {
            if turn.get() >= requests.len() {
                SESSION_TICKS
            } else {
                0
            }
        },
        || panic!("denied service must not poll"),
        |_| panic!("denied service must not transmit"),
        || Some((CLIENT, requests[turn.get()].0)),
        |reply| {
            assert_eq!(response_code(reply), requests[turn.get()].1);
            assert_eq!(&reply[10..], &[0; 22]);
            turn.set(turn.get() + 1);
        },
    );
    assert_eq!(outcome, Err(200));
    assert_eq!(turn.get(), requests.len());
}

#[test]
fn mixed_generations_and_a_third_generation_are_refused_before_effects() {
    for (reader, link) in [
        (0xd1020201, 0xd1010101),
        (0xd1020101, 0xd1010201),
        (0xd1020301, 0xd1010301),
    ] {
        let mut binding = CLIENT;
        binding.reader = reader;
        binding.instance.link = link;
        let mut io = Idle;
        assert_eq!(
            run(
                29,
                Control::managed(binding, &mut io),
                || 0,
                || panic!("bad binding polled"),
                |_| panic!("bad binding sent"),
                || panic!("bad binding read client"),
                |_| panic!("bad binding replied")
            ),
            Err(207)
        );
    }
}

#[test]
fn restarted_clock_failure_remains_closed() {
    let tick = Cell::new(1);
    let mut io = Idle;
    assert_eq!(
        run(
            29,
            Control::managed(CLIENT, &mut io),
            || {
                let now = tick.get();
                tick.set(0);
                now
            },
            || panic!("clock failure polled"),
            |_| panic!("clock failure sent"),
            || None,
            |_| panic!("clock failure replied")
        ),
        Err(200)
    );
}

#[test]
fn fresh_policy_admits_only_second_tcp_port_and_old_grants_stay_rejected() {
    struct Install<'a>(&'a Cell<u8>);
    impl Channels for Install<'_> {
        fn read(&mut self, cap: u64, dst: &mut [u8]) -> i64 {
            if cap == 0xd1060201 {
                return -11;
            }
            assert_eq!(cap, 0xd1040201);
            let t = self.0.get();
            let mut request = [0; 16];
            request[15] = 0x80;
            match t {
                0 => request[..2].copy_from_slice(&[1, 3]),
                2 | 4 | 6 => {
                    let i = t / 2;
                    request[..6].copy_from_slice(&[2, i - 1, i, 0, i, 1]);
                }
                8 => request[0] = 3,
                10 => {
                    request[0] = 3;
                    request[15] = 0;
                }
                _ => return -11,
            }
            dst.copy_from_slice(&request);
            16
        }
        fn write(&mut self, cap: u64, bytes: &[u8]) -> i64 {
            assert_eq!(cap, 0xd1050202);
            let mut expected = [0; 16];
            expected[15] = 0x80;
            if self.0.get() >= 9 {
                expected[8] = 1;
            }
            if self.0.get() == 11 {
                expected[0] = 3;
            }
            assert_eq!(bytes, expected);
            16
        }
    }
    let turn = Cell::new(0);
    let mut io = Install(&turn);
    let mut frames = Vec::new();
    let replies = Cell::new(0);
    let result = run(
        29,
        Control::managed(CLIENT, &mut io),
        || if turn.get() >= 13 { SESSION_TICKS } else { 0 },
        || None,
        |frame| frames.push(*frame),
        || {
            let t = turn.get();
            let (binding, request) = match t {
                0 => {
                    let mut old = CLIENT;
                    old.reader = 0xd1020101;
                    old.instance.link = 0xd1010101;
                    (old, connect())
                }
                1 | 8 => (CLIENT, connect()),
                9 | 11 => {
                    let mut write = [0; 32];
                    write[..3].copy_from_slice(&[3, 1, 1]);
                    write[10] = 0xaf;
                    (CLIENT, write)
                }
                10 => (CLIENT, demo::tagged(5, 1)),
                12 => {
                    let mut state = [0; 32];
                    state[..2].copy_from_slice(&[5, 2]);
                    (CLIENT, state)
                }
                _ => {
                    turn.set(t + 1);
                    return None;
                }
            };
            Some((binding, request))
        },
        |reply| {
            let t = turn.get();
            let expected = match t {
                0 | 1 => -13,
                9..=11 => -9,
                _ => 0,
            };
            assert_eq!(response_code(reply), expected, "turn {t}");
            if t == 8 {
                assert_eq!(reply[4], 2);
            }
            replies.set(replies.get() + 1);
            turn.set(t + 1);
        },
    );
    assert_eq!(result, Err(200));
    assert_eq!(replies.get(), 7);
    assert_eq!(frames.len(), 1);
    let len = validate(&frames[0], false, 42002).unwrap();
    let tcp = TcpPacket::new_unchecked(&frames[0][34..14 + len]);
    assert!(tcp.syn() && !tcp.rst() && tcp.payload().is_empty());
}
