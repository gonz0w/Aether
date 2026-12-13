// SPDX-License-Identifier: BSD-2-Clause
//! Fixed administration and observation dialogues on independently held channels.
use super::ipv4::{get, put};
use super::{Input, Startup, call, check, close, denied, exit};

const ADMIN_READER: u64 = 0xd1050101;
const ADMIN_WRITER: u64 = 0xd1040102;
const OBSERVER_READER: u64 = 0xd1070101;
const OBSERVER_WRITER: u64 = 0xd1060102;

fn denied_channel(cap: u64) {
    let mut bytes = [0; 16];
    check(
        call(0x24001, cap, bytes.as_mut_ptr() as u64, 16) == -13,
        190,
    );
    check(call(0x24002, cap, bytes.as_ptr() as u64, 16) == -13, 190);
}

fn cross_grants(start: &Startup, offset: u64) {
    for index in 0..8 {
        for end in 1..=2 {
            let cap = 0xd1000100 | (index << 16) | end;
            if offset != 0 {
                // The previous grant is unusable even by the same role.
                denied_channel(cap);
            }
            let cap = cap + offset;
            denied(cap);
            check(call(0x25000, cap, 0, 0) == -13, 190);
            if cap != start.reader && cap != start.writer {
                denied_channel(cap);
            }
        }
    }
    for cap in [0xe001, 0xd001, 0xa001] {
        denied(cap);
        check(call(0x25000, cap, 0, 0) == -13, 190);
    }
}

fn command(op: u8, revision: u64) -> [u8; 16] {
    let mut request = [0; 16];
    request[0] = op;
    request[8..].copy_from_slice(&revision.to_le_bytes());
    request
}

fn rule(index: u8) -> [u8; 16] {
    let mut request = command(2, 0);
    request[1] = index;
    request[2..4].copy_from_slice(&(index as u16 + 1).to_le_bytes());
    request[4] = index + 1;
    request[5] = 1;
    request
}

fn exchange(input: &mut Input, writer: u64, request: [u8; 16]) -> [u8; 16] {
    put(writer, request);
    get(input)
}

fn revision(reply: [u8; 16], expected: u64) {
    check(reply[0] == 0, 191);
    check(
        u64::from_le_bytes(reply[8..].try_into().unwrap()) == expected,
        191,
    );
}

// The top revision bit names the second incarnation, even for records
// with no numeric revision. Channel ownership still authenticates the peer.
const SECOND: u64 = 1 << 63;

fn administrator(input: &mut Input, writer: u64, epoch: u64) {
    let first = [
        (0, 9, false),
        (1, 1, true),
        (1, 3, false),
        (2, u8::from(cfg!(firewall_restart)), false),
    ];
    let second = [(0, 3, false), (1, 0, false)];
    let changes = if epoch == SECOND {
        // Replay old records on a valid replacement channel. A stale
        // Commit must fail even when a complete empty candidate is staged.
        for old in [command(1, 0), rule(0), command(3, 0)] {
            revision(exchange(input, writer, command(1, epoch)), epoch);
            check(exchange(input, writer, old) == command(3, epoch), 224);
        }
        &second[..]
    } else {
        &first[..]
    };
    for &(base, count, incomplete) in changes {
        let query = exchange(input, writer, command(4, epoch));
        revision(query, epoch | base);
        check(query[1..8] == [0; 7], 191);
        let mut begin = command(1, epoch | base);
        begin[1] = count;
        revision(exchange(input, writer, begin), epoch | base);
        if !incomplete {
            for index in 0..count {
                let mut append = rule(index);
                append[8..].copy_from_slice(&epoch.to_le_bytes());
                revision(exchange(input, writer, append), epoch | base);
            }
        }
        if cfg!(firewall_restart) && epoch == 0 && base == 2 {
            put(writer, command(3, 0));
            super::socket::expect_loss(input, writer);
            return;
        }
        let reply = exchange(input, writer, command(3, epoch));
        if incomplete {
            check(reply == command(2, base), 194);
        } else {
            revision(reply, epoch | (base + 1));
        }
    }
}

fn observer(input: &mut Input, writer: u64, epoch: u64) {
    for op in 1..=3 {
        check(
            exchange(input, writer, command(op, epoch)) == command(1, epoch),
            192,
        );
    }
    // Totals exclude the queued UDP send from the wire, but include the
    // dropped TCP segment and its retry. Each Ethernet frame costs 128 bytes.
    let both = [
        (1, 0),
        (2, 256),
        (1, 128),
        (1, 0),
        (3, 30),
        (2, 256),
        (2, 256),
        (1, 128),
        (1, 128),
    ];
    let tcp = [(0, 0), (9, 1152), (6, 768)];
    let original = [
        (0, [0, 0], &[][..]),
        (1, [1, 1], &both[..]),
        (2, [1, 0], &tcp[..]),
        (3, [0, 0], &[][..]),
    ];
    let fresh_tcp = [(1, 0), (11, 1408), (7, 896)];
    let replacement = [
        (0, [0, 0], &[][..]),
        (1, [1, 0], &fresh_tcp[..]),
        (2, [0, 0], &[][..]),
    ];
    let snapshots = if epoch == SECOND {
        &replacement[..]
    } else if cfg!(firewall_restart) {
        &original[..3]
    } else {
        &original[..]
    };
    for &(rev, occupancy, totals) in snapshots {
        let wire = epoch | rev;
        for (i, &(hits, bytes)) in totals.iter().enumerate() {
            let index = i as u8;
            let mut request = command(5, wire);
            request[1] = index;
            let mut expected = rule(index);
            expected[0] = 0;
            expected[8..].copy_from_slice(&wire.to_le_bytes());
            check(exchange(input, writer, request) == expected, 195);
            request[0] = 6;
            let mut counts = command(0, bytes);
            counts[1] = index;
            counts[4] = hits;
            check(exchange(input, writer, request) == counts, 196 + index);
        }
        let revoked = rev.saturating_sub(1);
        let (malformed, rejected) = match (epoch, rev) {
            (_, 0) => (0, 0),
            (SECOND, _) => (0, 3),
            _ => (1, 1),
        };
        for (reason, total) in [
            (1, 1 + revoked),
            (3, 0),
            (4, malformed),
            (5, rev),
            (6, rejected),
            (7, revoked),
        ] {
            let mut request = command(7, wire);
            request[1] = reason;
            let mut expected = command(0, total);
            expected[1] = reason;
            check(exchange(input, writer, request) == expected, 210 + reason);
        }
        // Finish each inspection with the effective count, both occupancy
        // bits and the ingress and egress default-deny flags.
        let mut expected = command(0, wire);
        expected[1] = totals.len() as u8;
        expected[2..4].copy_from_slice(&occupancy);
        check(
            exchange(input, writer, command(4, epoch)) == expected,
            220 + rev as u8,
        );
    }
}

/// Only the fixed kernel-delegated pair selects a control role. Application
/// holders continue into the existing socket client after denial probes.
pub(super) fn dispatch(start: &Startup) {
    let offset = super::generation_offset(start);
    let epoch = if offset == 0 { 0 } else { SECOND };
    cross_grants(start, offset);
    let status = match (start.reader - offset, start.writer - offset) {
        (ADMIN_READER, ADMIN_WRITER) => {
            check(start.mode == b'a', 193);
            46
        }
        (OBSERVER_READER, OBSERVER_WRITER) => {
            check(start.mode == b'o', 193);
            47
        }
        (0xd1030101, 0xd1020102) => return,
        _ => exit(193),
    };
    let mut wrong = [0; 16];
    check(
        call(0x24002, start.reader, wrong.as_ptr() as u64, 16) == -9,
        193,
    );
    check(
        call(0x24001, start.writer, wrong.as_mut_ptr() as u64, 16) == -9,
        193,
    );
    check(call(0x20004, 0, 0, 0) == 0, 193);
    let mut input = Input::new(start.reader);
    if status == 46 {
        administrator(&mut input, start.writer, epoch);
    } else {
        observer(&mut input, start.writer, epoch);
    }
    close(start.reader);
    close(start.writer);
    denied_channel(start.reader);
    denied_channel(start.writer);
    exit(status)
}
