// SPDX-License-Identifier: BSD-2-Clause
//! Fixed local control channels. The kernel authenticates each endpoint.
//! No peer-provided byte selects a grant, a channel or a service identity.
use crate::firewall::state::{Error, Owner, counters::Reason};
use crate::firewall::{Action, MAX_RULES, Operation, Rule};

/// One nonblocking, kernel-checked transfer per call. Return a byte count,
/// -11 for backpressure, zero for EOF, or a negative terminal error.
pub trait Channels {
    fn read(&mut self, reader: u64, dst: &mut [u8]) -> i64;
    fn write(&mut self, writer: u64, src: &[u8]) -> i64;
}

type Word = [u8; 16];
const DENIED: u8 = 1;
const INVALID: u8 = 2;
const STALE: u8 = 3;
const INCARNATION: u64 = 1 << 63;
const OPERATIONS: [Operation; 9] = [
    Operation::TcpConnect,
    Operation::TcpTransmit,
    Operation::TcpReply,
    Operation::UdpBind,
    Operation::UdpSend,
    Operation::UdpTransmit,
    Operation::UdpReply,
    Operation::ArpRequest,
    Operation::ArpReply,
];

#[derive(Default)]
struct Lane {
    word: Word,
    used: usize,
    replying: bool,
    closed: bool,
}

impl Lane {
    // Consume at most one fragment per turn. Never read ahead over a pending
    // reply. A new acknowledgement can leave only on a subsequent turn,
    // after the service has retired denied transport work.
    fn step(
        &mut self,
        io: &mut dyn Channels,
        reader: u64,
        writer: u64,
    ) -> Result<Option<Word>, ()> {
        if self.closed {
            return Ok(None);
        }
        let tail = &mut self.word[self.used..];
        let n = if self.replying {
            io.write(writer, tail)
        } else {
            io.read(reader, tail)
        };
        if n == -11 {
            return Ok(None);
        }
        if n <= 0 || n as usize > tail.len() {
            self.closed = true;
            return Err(());
        }
        self.used += n as usize;
        if self.used != self.word.len() {
            return Ok(None);
        }
        self.used = 0;
        self.replying = !self.replying;
        Ok(self.replying.then_some(self.word))
    }
}

struct Candidate {
    base: u64,
    count: usize,
    used: usize,
    rules: [Rule; MAX_RULES],
}

fn decode(word: Word) -> Option<Rule> {
    let id = u16::from_le_bytes([word[2], word[3]]);
    if id == 0 || word[8..] != [0; 8] {
        return None;
    }
    let operation = *OPERATIONS.get(word[4].checked_sub(1)? as usize)?;
    let action = match word[5] {
        0 => Action::Deny,
        1 => Action::Allow,
        _ => return None,
    };
    let port = u16::from_le_bytes([word[6], word[7]]);
    Some(Rule {
        id,
        action,
        operation,
        local_port: (port != 0).then_some(port),
    })
}

#[derive(Default)]
pub(super) struct Management {
    admin: Lane,
    observer: Lane,
    staged: Option<Candidate>,
    restarted: bool,
}

fn status(owner: &Owner<()>, code: u8) -> Word {
    let mut reply = [0; 16];
    reply[0] = code;
    reply[8..].copy_from_slice(&owner.revision().number.to_le_bytes());
    reply
}

fn revision(request: Word) -> u64 {
    u64::from_le_bytes(request[8..].try_into().unwrap())
}

impl Management {
    pub(super) fn new(restarted: bool) -> Self {
        Self {
            restarted,
            ..Self::default()
        }
    }

    pub(super) fn restarted(&self) -> bool {
        self.restarted
    }

    fn status(&self, owner: &Owner<()>, code: u8) -> Word {
        let mut reply = status(owner, code);
        if self.restarted {
            reply[15] |= 0x80;
        }
        reply
    }

    fn request(&self, mut word: Word) -> Option<Word> {
        if (word[15] & 0x80 != 0) != self.restarted {
            return None;
        }
        word[15] &= 0x7f;
        Some(word)
    }

    fn observe(&self, owner: &Owner<()>, word: Word) -> Word {
        let Some(request) = self.request(word) else {
            return self.status(owner, STALE);
        };
        let mut reply = observe(owner, request);
        // Totals carry an independent full-width count. Only successful count
        // replies omit the incarnation bit, which was checked on the request.
        if self.restarted && (reply[0] != 0 || !matches!(word[0], 6 | 7)) {
            reply[15] |= 0x80;
        }
        reply
    }

    pub(super) fn turn(&mut self, now: u64, owner: &mut Owner<()>, io: &mut dyn Channels) {
        let generation = if self.restarted { 0x200 } else { 0x100 };
        match self
            .admin
            .step(io, 0xd1040001 | generation, 0xd1050002 | generation)
        {
            Ok(Some(request)) => {
                let result = self.administer(now, owner, request);
                if result != 0 {
                    self.staged = None;
                    owner.counters.count(Reason::Rejected);
                    if result == INVALID {
                        owner.counters.count(Reason::Malformed);
                    } else if result == DENIED {
                        owner.counters.count(Reason::Denied);
                    }
                }
                self.admin.word = self.status(owner, result);
            }
            Err(()) => {
                self.staged = None;
                owner.counters.count(Reason::Disconnected);
            }
            Ok(None) => (),
        }
        match self
            .observer
            .step(io, 0xd1060001 | generation, 0xd1070002 | generation)
        {
            Ok(Some(request)) => {
                let reply = self.observe(owner, request);
                match reply[0] {
                    DENIED => owner.counters.count(Reason::Denied),
                    INVALID => owner.counters.count(Reason::Malformed),
                    _ => (),
                }
                self.observer.word = reply;
            }
            Err(()) => owner.counters.count(Reason::Disconnected),
            Ok(None) => (),
        }
    }

    fn administer(&mut self, now: u64, owner: &mut Owner<()>, word: Word) -> u8 {
        let Some(word) = self.request(word) else {
            self.staged = None;
            return STALE;
        };
        match word[0] {
            1 if word[2..8] == [0; 6] && word[1] as usize <= MAX_RULES => {
                if revision(word) != owner.revision().number {
                    return STALE;
                }
                self.staged = Some(Candidate {
                    base: revision(word),
                    count: word[1] as usize,
                    used: 0,
                    rules: [Rule {
                        id: 0,
                        action: Action::Deny,
                        operation: Operation::TcpConnect,
                        local_port: None,
                    }; MAX_RULES],
                });
            }
            2 => {
                let Some(candidate) = &mut self.staged else {
                    return INVALID;
                };
                if candidate.used >= candidate.count || word[1] as usize != candidate.used {
                    return INVALID;
                }
                let Some(rule) = decode(word) else {
                    return INVALID;
                };
                candidate.rules[candidate.used] = rule;
                candidate.used += 1;
            }
            3 if word[1..] == [0; 15] => {
                let Some(candidate) = self.staged.take() else {
                    return INVALID;
                };
                if candidate.used != candidate.count || candidate.base >= INCARNATION - 1 {
                    return INVALID;
                }
                let mut expected = owner.revision();
                expected.number = candidate.base;
                match owner.replace(now, expected, &candidate.rules[..candidate.count]) {
                    Ok(_) => owner.counters.count(Reason::Committed),
                    Err(Error::Stale) => return STALE,
                    Err(_) => return INVALID,
                }
            }
            4 if word[1..] == [0; 15] => (),
            5..=7 => return DENIED,
            _ => return INVALID,
        }
        0
    }
}

fn observe(owner: &Owner<()>, word: Word) -> Word {
    let mut reply = status(owner, 0);
    match word[0] {
        1..=3 => return status(owner, DENIED),
        4 if word[1..] == [0; 15] => {
            reply[1] = owner.rules().len() as u8;
            (reply[2], reply[3]) = owner.occupancy();
            // Bytes 4 and 5 are the fixed deny defaults for ingress and egress.
        }
        5..=7 if word[2..8] == [0; 6] => {
            if revision(word) != owner.revision().number {
                return status(owner, STALE);
            }
            let i = word[1] as usize;
            reply[1] = word[1];
            if word[0] == 7 {
                let Some(total) = owner.counters.reasons.get(i) else {
                    return status(owner, INVALID);
                };
                reply[8..].copy_from_slice(&total.to_le_bytes());
                return reply;
            }
            let Some(rule) = owner.rules().get(i) else {
                return status(owner, INVALID);
            };
            if word[0] == 5 {
                reply[2..4].copy_from_slice(&rule.id.to_le_bytes());
                reply[4] = OPERATIONS
                    .iter()
                    .position(|op| *op == rule.operation)
                    .unwrap() as u8
                    + 1;
                reply[5] = (rule.action == Action::Allow) as u8;
                reply[6..8].copy_from_slice(&rule.local_port.unwrap_or(0).to_le_bytes());
            } else {
                let (hits, bytes) = owner.counters.rules[i];
                reply[4..8].copy_from_slice(&hits.to_le_bytes());
                reply[8..].copy_from_slice(&bytes.to_le_bytes());
            }
        }
        _ => return status(owner, INVALID),
    }
    reply
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use crate::firewall::state::{Grant, Instance, Protocol};
    use crate::ipv4::{LOCAL_IP, PEER_IP};
    use crate::tcp::filter::DEMO;
    use core::net::SocketAddrV4;

    const INSTANCE: Instance = Instance {
        service: 9,
        link: 10,
    };

    #[test]
    fn invalid_records_incomplete_commits_and_duplicate_ids_are_atomic() {
        let mut owner = Owner::new(INSTANCE, 1, 2, 0).unwrap();
        owner.replace(0, owner.revision(), &DEMO).unwrap();
        let mut m = Management::default();
        let mut begin = status(&owner, 1);
        begin[1] = 2;
        let mut rule = [0; 16];
        rule[..6].copy_from_slice(&[2, 0, 1, 0, 1, 1]);
        let mut commit = [0; 16];
        commit[0] = 3;
        for (i, v) in [(0, 8), (1, 1), (2, 0), (4, 0), (4, 10), (5, 2), (15, 1)] {
            let mut bad = rule;
            bad[i] = v;
            assert_eq!(m.administer(0, &mut owner, begin), 0);
            assert_eq!(m.administer(0, &mut owner, bad), INVALID);
            assert_eq!(m.administer(0, &mut owner, commit), INVALID);
        }
        assert_eq!(m.administer(0, &mut owner, begin), 0);
        assert_eq!(m.administer(0, &mut owner, rule), 0);
        rule[1] = 1;
        assert_eq!(m.administer(0, &mut owner, rule), 0);
        assert_eq!(m.administer(0, &mut owner, commit), INVALID);
        begin[1] = 17;
        assert_eq!(m.administer(0, &mut owner, begin), INVALID);
        assert_eq!(owner.revision().number, 1);
        assert_eq!(owner.rules(), DEMO);
    }

    #[test]
    fn interrupted_record_and_stalled_observer_never_publish_or_block() {
        struct Broken(u8);
        impl Channels for Broken {
            fn read(&mut self, reader: u64, dst: &mut [u8]) -> i64 {
                if reader == 0xd1060101 {
                    dst[0] = 4;
                    return 16;
                }
                assert_eq!(reader, 0xd1040101);
                match self.0 {
                    0 => {
                        dst[0] = 1;
                        16
                    }
                    2 => {
                        dst[0] = 3;
                        15
                    }
                    3 => -11,
                    4 => 0,
                    _ => panic!("read after EOF"),
                }
            }
            fn write(&mut self, writer: u64, src: &[u8]) -> i64 {
                if writer == 0xd1070102 {
                    return -11;
                }
                assert_eq!(writer, 0xd1050102);
                assert_eq!(src, [0; 16]);
                16
            }
        }
        let mut owner = Owner::new(INSTANCE, 1, 2, 0).unwrap();
        let mut m = Management::default();
        for t in 0..6 {
            m.turn(t, &mut owner, &mut Broken(t as u8));
        }
        assert!(m.staged.is_none() && m.admin.closed && m.observer.replying);
        assert_eq!(owner.revision().number, 0);
        assert_eq!(owner.counters.reasons[Reason::Disconnected as usize], 1);
    }

    #[test]
    fn counters_saturate_and_do_not_cross_policy_revisions() {
        let mut owner = Owner::<()>::new(INSTANCE, 1, 2, 0).unwrap();
        let mut rules = DEMO;
        rules[2].action = Action::Deny;
        owner.replace(0, owner.revision(), &rules).unwrap();
        let grant = Grant {
            instance: INSTANCE,
            protocol: Protocol::Tcp,
            generation: 1,
        };
        let local = SocketAddrV4::new(LOCAL_IP, 42000);
        let peer = SocketAddrV4::new(PEER_IP, 42001);
        assert_eq!(owner.open(0, grant, local, peer, 1), Err(Error::Denied));
        assert_eq!(owner.counters.rules[2], (1, 0));
        owner.counters.rules[2] = (u32::MAX, u64::MAX - 1);
        owner.hit(3, 128);
        assert_eq!(owner.counters.rules[2], (u32::MAX, u64::MAX));
        owner.counters.reasons[0] = u64::MAX;
        owner.counters.count(Reason::Denied);
        assert_eq!(owner.counters.reasons[0], u64::MAX);
        owner.replace(0, owner.revision(), &DEMO).unwrap();
        assert_eq!(owner.counters.rules, [(0, 0); MAX_RULES]);
        owner.open(0, grant, local, peer, 1).unwrap();
        owner.advance(1).unwrap();
        assert_eq!(owner.counters.reasons[Reason::Expired as usize], 1);
        owner
            .open(1, grant, SocketAddrV4::new(LOCAL_IP, 42002), peer, 100)
            .unwrap();
        owner.replace(1, owner.revision(), &rules).unwrap();
        assert_eq!(owner.counters.reasons[Reason::Revoked as usize], 1);
        assert_eq!(owner.counters.rules[2], (1, 0));
        assert_eq!(owner.occupancy(), (0, 0));
        std::println!(
            "owner {} staging {} control {}",
            size_of::<Owner<()>>(),
            size_of::<Candidate>(),
            size_of::<Management>()
        );
    }
    fn word(op: u8, index: u8, number: u64, restarted: bool) -> Word {
        let mut word = [0; 16];
        word[..2].copy_from_slice(&[op, index]);
        word[8..]
            .copy_from_slice(&(number | if restarted { INCARNATION } else { 0 }).to_le_bytes());
        word
    }

    fn complete(m: &mut Management, owner: &mut Owner<()>, request: Word) -> Word {
        struct One {
            request: Option<Word>,
            reply: Option<Word>,
        }
        impl Channels for One {
            fn read(&mut self, cap: u64, dst: &mut [u8]) -> i64 {
                if cap == 0xd1060201 {
                    return -11;
                }
                assert_eq!(cap, 0xd1040201);
                dst.copy_from_slice(&self.request.take().unwrap());
                16
            }
            fn write(&mut self, cap: u64, src: &[u8]) -> i64 {
                assert_eq!(cap, 0xd1050202);
                self.reply = Some(src.try_into().unwrap());
                16
            }
        }
        let mut io = One {
            request: Some(request),
            reply: None,
        };
        m.turn(0, owner, &mut io);
        m.turn(0, owner, &mut io);
        io.reply.unwrap()
    }

    #[test]
    fn restart_rejects_old_records_and_discards_each_interrupted_candidate() {
        let mut owner = Owner::<()>::new(INSTANCE, 2, 2, 0).unwrap();
        let mut m = Management::new(true);
        let mut rule = word(2, 0, 0, true);
        rule[2..6].copy_from_slice(&[1, 0, 1, 1]);
        for opcode in 1..=3 {
            assert_eq!(
                complete(&mut m, &mut owner, word(1, 1, 0, true)),
                word(0, 0, 0, true)
            );
            assert_eq!(complete(&mut m, &mut owner, rule), word(0, 0, 0, true));
            let stale = word(opcode, 0, 0, false);
            assert_eq!(complete(&mut m, &mut owner, stale), word(STALE, 0, 0, true));
            assert!(m.staged.is_none());
            assert_eq!(
                complete(&mut m, &mut owner, word(3, 0, 0, true)),
                word(INVALID, 0, 0, true)
            );
            assert!(owner.rules().is_empty());
        }
        assert_eq!(owner.counters.reasons[Reason::Rejected as usize], 6);
        assert_eq!(owner.counters.reasons[Reason::Malformed as usize], 3);
        assert_eq!(owner.revision().number, 0);
        assert_eq!(
            complete(&mut m, &mut owner, word(4, 0, 0, false)),
            word(STALE, 0, 0, true)
        );
        assert_eq!(
            complete(&mut m, &mut owner, word(1, 1, 0, true)),
            word(0, 0, 0, true)
        );
        assert_eq!(complete(&mut m, &mut owner, rule), word(0, 0, 0, true));
        assert_eq!(
            complete(&mut m, &mut owner, word(3, 0, 0, true)),
            word(0, 0, 1, true)
        );
        assert_eq!(owner.rules(), &DEMO[..1]);
        let mut first = Management::default();
        assert_eq!(first.administer(0, &mut owner, word(1, 0, 1, true)), STALE);
        assert!(first.staged.is_none());
    }

    #[test]
    fn restart_inspection_tags_revisions_and_preserves_full_width_counts() {
        let mut owner = Owner::<()>::new(INSTANCE, 2, 2, 0).unwrap();
        owner.replace(0, owner.revision(), &DEMO[..3]).unwrap();
        owner.counters.rules[0] = (u32::MAX, u64::MAX);
        owner.counters.reasons[0] = u64::MAX;
        let m = Management::new(true);
        let query = m.observe(&owner, word(4, 0, 0, true));
        assert_eq!(query, word(0, 3, 1, true));
        let rule = m.observe(&owner, word(5, 0, 1, true));
        assert_eq!(rule[0], 0);
        assert_eq!(&rule[2..6], &[1, 0, 1, 1]);
        assert_eq!(&rule[8..], &(INCARNATION | 1).to_le_bytes());
        let totals = m.observe(&owner, word(6, 0, 1, true));
        assert_eq!(&totals[4..8], &u32::MAX.to_le_bytes());
        assert_eq!(&totals[8..], &u64::MAX.to_le_bytes());
        assert_eq!(
            &m.observe(&owner, word(7, 0, 1, true))[8..],
            &u64::MAX.to_le_bytes()
        );
        for op in 4..=7 {
            assert_eq!(
                m.observe(&owner, word(op, 0, 1, false)),
                word(STALE, 0, 1, true)
            );
        }
        assert_eq!(
            m.observe(&owner, word(5, 15, 1, true)),
            word(INVALID, 0, 1, true)
        );
        assert_eq!(
            m.observe(&owner, word(1, 0, 0, true)),
            word(DENIED, 0, 1, true)
        );
    }

    #[test]
    fn control_revision_cannot_cross_the_incarnation_bit() {
        let mut owner = Owner::<()>::new(INSTANCE, 2, 2, 0).unwrap();
        for restarted in [false, true] {
            let mut m = Management::new(restarted);
            m.staged = Some(Candidate {
                base: INCARNATION - 1,
                count: 0,
                used: 0,
                rules: [DEMO[0]; MAX_RULES],
            });
            assert_eq!(
                m.administer(0, &mut owner, word(3, 0, 0, restarted)),
                INVALID
            );
            assert!(m.staged.is_none());
            assert_eq!(owner.revision().number, 0);
        }
    }
}
