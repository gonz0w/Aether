// SPDX-License-Identifier: BSD-2-Clause
use super::{
    demo::{bind, tagged},
    *,
};
use control::Channels;
use filter::{Binding, Control};

const CLIENT: Binding = Binding {
    instance: crate::firewall::state::Instance {
        service: 0xaabbccddeeff1122,
        link: 0xd1010101,
    },
    reader: 0xd1020101,
};

fn command(op: u8, index: u8, revision: u64) -> [u8; 16] {
    let mut word = [0; 16];
    word[..2].copy_from_slice(&[op, index]);
    word[8..].copy_from_slice(&revision.to_le_bytes());
    word
}

struct Script<'a> {
    turn: &'a Cell<u8>,
    observed: Vec<[u8; 16]>,
}

impl Channels for Script<'_> {
    fn read(&mut self, reader: u64, dst: &mut [u8]) -> i64 {
        let t = self.turn.get();
        let word = match reader {
            0xd1040101 => match t {
                0 => command(1, 9, 0),
                2..=18 => {
                    let index = t / 2;
                    let mut rule = command(2, index - 1, 0);
                    rule[2..6].copy_from_slice(&[index, 0, index, 1]);
                    rule
                }
                20 => command(3, 0, 0),
                22 => command(4, 0, 0), // recover after losing the commit acknowledgement
                24 => command(1, 0, 0), // stale
                26 => command(5, 0, 1), // inspection denied
                28 => return 0,         // administrator gone, keep the active policy
                _ => panic!("unexpected admin read {t}"),
            },
            0xd1060101 => match t {
                0 => command(1, 0, 0),
                2 => command(4, 0, 0),
                26 => command(4, 0, 0),
                28..=44 => command(6, (t - 28) / 2, 1),
                46 => command(5, 1, 1),
                48 => command(5, 0, 0),
                50..=66 => command(7, (t - 50) / 2, 1),
                _ => return -11,
            },
            _ => panic!("non-control read"),
        };
        dst.copy_from_slice(&word);
        16
    }

    fn write(&mut self, writer: u64, src: &[u8]) -> i64 {
        let t = self.turn.get();
        match writer {
            0xd1050102 => match t {
                21 => (), // accepted, reply discarded by caller
                23 => assert_eq!(src, command(0, 0, 1)),
                25 => assert_eq!(src, command(3, 0, 1)),
                27 => assert_eq!(src, command(1, 0, 1)),
                _ => assert_eq!(src, [0; 16]),
            },
            0xd1070102 => self.observed.push(src.try_into().unwrap()),
            _ => panic!("non-control write"),
        }
        16
    }
}

#[test]
fn service_grants_commit_and_exact_traffic_accounting() {
    let turn = Cell::new(0);
    let mut io = Script {
        turn: &turn,
        observed: Vec::new(),
    };
    let syn = Cell::new([0; FRAME]);
    let mut outputs = Vec::new();
    let mut send = tagged(2, 1);
    send[2] = 3;
    send[4..10].copy_from_slice(&connect()[4..10]);
    send[10..13].copy_from_slice(b"abc");
    let mut read = tagged(5, 1);
    read[2] = 18;
    let mut bad = [0; 32];
    bad[..16].copy_from_slice(&command(3, 0, 0));
    let result = run(
        17,
        Control::managed(CLIENT, &mut io),
        || {
            if turn.get() >= 68 {
                SESSION_TICKS
            } else {
                turn.get() as u64
            }
        },
        || {
            let mut frame = [0; FRAME];
            match turn.get() {
                22 => return Some(answer(&syn.get(), TcpControl::Syn, &[])),
                23 => frame[..60].copy_from_slice(&crate::ipv4::arp(true, true)),
                25 | 26 => {
                    frame[..60].copy_from_slice(&crate::udp::encode(b"private", true, LOCAL_MAC))
                }
                27 => frame[127] = 1,
                _ => return None,
            }
            Some(frame)
        },
        |frame| {
            outputs.push(turn.get());
            if turn.get() == 21 {
                syn.set(*frame);
            }
        },
        || {
            let t = turn.get();
            let req = match t {
                0 | 20 => connect(),
                1 => bad,
                22 => bind(),
                23 => send,
                24 => tagged(3, 1),
                30 => read,
                _ => {
                    turn.set(t + 1);
                    return None;
                }
            };
            Some((CLIENT, req))
        },
        |reply| {
            let t = turn.get();
            let expected = match t {
                0 => -13,
                1 => -22,
                23 => 3,
                30 => 7,
                _ => 0,
            };
            assert_eq!(response_code(reply), expected, "turn {t}");
            if t == 30 {
                assert_eq!(&reply[10..17], b"private");
            }
            turn.set(t + 1);
        },
    );
    assert_eq!(result, Err(200)); // deterministic session deadline
    assert_eq!(outputs, [21, 22, 22, 24]);
    let replies = io.observed;
    assert_eq!(replies.len(), 23);
    assert_eq!(replies[0], command(1, 0, 0));
    assert_eq!(replies[1], [0; 16]);
    let mut live = command(0, 9, 1);
    live[2..4].copy_from_slice(&[1, 1]);
    assert_eq!(replies[2], live);
    for (i, bytes) in [0, 256, 128, 0, 3, 128, 256, 128, 128]
        .into_iter()
        .enumerate()
    {
        let mut counts = command(0, i as u8, bytes);
        counts[4] = if bytes == 256 { 2 } else { 1 };
        assert_eq!(replies[3 + i], counts, "rule {i}");
    }
    let mut rule = command(0, 1, 1);
    rule[2..6].copy_from_slice(&[2, 0, 2, 1]);
    assert_eq!(replies[12], rule);
    assert_eq!(replies[13], command(3, 0, 1));
    for (i, n) in [3, 1, 1, 0, 2, 1, 2, 0, 1].into_iter().enumerate() {
        assert_eq!(replies[14 + i], command(0, i as u8, n), "diagnostic {i}");
    }
}
