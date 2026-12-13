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

fn cross_grants(start: &Startup) {
    for index in 0..8 {
        for end in 1..=2 {
            let cap = 0xd1000100 | (index << 16) | end;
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

fn administrator(input: &mut Input, writer: u64) {
    let query = exchange(input, writer, command(4, 0));
    revision(query, 0);
    check(query[1] == 0, 191);
    let mut begin = command(1, 0);
    begin[1] = 9;
    revision(exchange(input, writer, begin), 0);
    for index in 0..9 {
        revision(exchange(input, writer, rule(index)), 0);
    }
    revision(exchange(input, writer, command(3, 0)), 1);
    // The committed revision can be queried independently of the update reply.
    let query = exchange(input, writer, command(4, 0));
    revision(query, 1);
    check(query[1..8] == [0; 7], 191);
}

fn observer(input: &mut Input, writer: u64) {
    for op in 1..=3 {
        check(exchange(input, writer, command(op, 0))[0] == 1, 192);
    }
    let query = exchange(input, writer, command(4, 0));
    revision(query, 1);
    check(query[1] == 9, 192);
    for index in 0..9 {
        let mut request = command(5, 1);
        request[1] = index;
        let mut expected = rule(index);
        expected[0] = 0;
        expected[8] = 1;
        check(exchange(input, writer, request) == expected, 192);
        request[0] = 6;
        let mut counts = [0; 16];
        counts[1] = index;
        check(exchange(input, writer, request) == counts, 192);
    }
}

/// Only the fixed kernel-delegated pair selects a control role. Application
/// holders continue into the existing socket client after denial probes.
pub(super) fn dispatch(start: &Startup) {
    cross_grants(start);
    let status = match (start.reader, start.writer) {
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
        administrator(&mut input, start.writer);
    } else {
        observer(&mut input, start.writer);
    }
    close(start.reader);
    close(start.writer);
    denied_channel(start.reader);
    denied_channel(start.writer);
    exit(status)
}
