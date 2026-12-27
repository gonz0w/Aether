// SPDX-License-Identifier: BSD-2-Clause
//! One synchronous frame request at a time over the delegated channel pair.
use super::super::yield_now;
use super::Input;
#[cfg(not(socket_client))]
use super::Startup;
#[cfg(all(service, not(network_demo)))]
use super::stop;
#[cfg(service)]
use super::{RX_POLL, RX_POST, TX_POLL, TX_SUBMIT, initialize};
#[cfg(all(not(service), not(socket_client), not(network_demo)))]
use super::{SERVICE_READER, denied};
use super::{call, check, exit};

const LIMIT: usize = if cfg!(tcp_link) { 10_000_000 } else { 100_000 };
#[cfg(not(socket_client))]
const FRAME_BYTES: usize = if cfg!(tcp_link) { 128 } else { 60 };

pub(super) fn put(cap: u64, frame: [u8; 16]) {
    let mut used = 0;
    for _ in 0..LIMIT {
        let count = call(
            0x24002,
            cap,
            frame[used..].as_ptr() as u64,
            (frame.len() - used) as u64,
        );
        if count == -11 {
            yield_now();
            continue;
        }
        check(count > 0 && count as usize <= frame.len() - used, 150);
        used += count as usize;
        if used == frame.len() {
            return;
        }
    }
    exit(150)
}

pub(super) fn get(input: &mut Input) -> [u8; 16] {
    for _ in 0..LIMIT {
        if let Some(frame) = input.receive() {
            return frame;
        }
    }
    exit(151)
}

#[cfg(not(socket_client))]
fn marker(frame: [u8; 16]) -> u8 {
    check(frame[1..] == [0; 15], 152);
    frame[0]
}

#[cfg(not(socket_client))]
fn signal(cap: u64, op: u8) {
    let mut frame = [0; 16];
    frame[0] = op;
    put(cap, frame);
}

#[cfg(all(not(socket_client), any(not(service), not(network_demo))))]
fn expect(input: &mut Input, op: u8) {
    check(marker(get(input)) == op, 152);
}

#[cfg(not(socket_client))]
fn send_frame(cap: u64, frame: &[u8; FRAME_BYTES]) {
    for chunk in frame.chunks(16) {
        let mut word = [0; 16];
        word[..chunk.len()].copy_from_slice(chunk);
        put(cap, word);
    }
}

#[cfg(not(socket_client))]
fn receive_frame(input: &mut Input) -> [u8; FRAME_BYTES] {
    let mut frame = [0; FRAME_BYTES];
    for chunk in frame.chunks_mut(16) {
        let word = get(input);
        check(word[chunk.len()..].iter().all(|byte| *byte == 0), 152);
        chunk.copy_from_slice(&word[..chunk.len()]);
    }
    frame
}

#[cfg(service)]
pub(super) fn driver(start: &Startup, input: &mut Input) {
    for cap in [start.reader, 0xe001, super::super::channel(1, 1)] {
        check(call(0x25000, cap, 0, 0) == -13, 153);
    }
    initialize(start);
    #[cfg(network_demo)]
    let (mut saw_tx, mut saw_rx) = (false, false);
    for _ in 0..LIMIT {
        #[cfg(not(network_demo))]
        let request = get(input);
        #[cfg(network_demo)]
        let request = {
            let mut next = None;
            for _ in 0..LIMIT {
                match input.receive_or_eof() {
                    Ok(Some(frame)) => {
                        next = Some(frame);
                        break;
                    }
                    Ok(None) => (),
                    Err(()) => {
                        check(saw_tx && saw_rx, 153);
                        for op in [
                            super::START,
                            RX_POST,
                            TX_SUBMIT,
                            TX_POLL,
                            RX_POLL,
                            super::STOP,
                        ] {
                            check(call(op, start.reader, 0, 0) == -9, 153);
                        }
                        return;
                    }
                }
            }
            match next {
                Some(frame) => frame,
                None => exit(151),
            }
        };
        match marker(request) {
            b'T' => {
                #[cfg(network_demo)]
                {
                    saw_tx = true;
                }
                let frame = receive_frame(input);
                check(
                    call(
                        TX_SUBMIT,
                        start.reader,
                        frame.as_ptr() as u64,
                        FRAME_BYTES as u64,
                    ) == 0,
                    155,
                );
                check(
                    call(
                        TX_SUBMIT,
                        start.reader,
                        frame.as_ptr() as u64,
                        FRAME_BYTES as u64,
                    ) == -16,
                    155,
                );
                let mut completed = false;
                for _ in 0..LIMIT {
                    let result = call(TX_POLL, start.reader, 0, 0);
                    check(result == 0 || result == -11, 155);
                    if result == 0 {
                        completed = true;
                        break;
                    }
                    yield_now();
                }
                check(completed, 155);
                signal(start.writer, b'A');
            }
            b'R' => {
                #[cfg(network_demo)]
                {
                    saw_rx = true;
                }
                let mut frame = [0; 1514];
                let count = call(
                    RX_POLL,
                    start.reader,
                    frame.as_mut_ptr() as u64,
                    frame.len() as u64,
                );
                check(count == -11 || (60..=1514).contains(&count), 156);
                if count > 0 {
                    check(call(RX_POST, start.reader, 0, 0) == 0, 156);
                }
                if count == FRAME_BYTES as i64 {
                    signal(start.writer, b'D');
                    send_frame(start.writer, frame[..FRAME_BYTES].try_into().unwrap());
                } else {
                    signal(start.writer, b'N');
                }
            }
            #[cfg(network_demo)]
            b'S' => exit(152),
            #[cfg(not(network_demo))]
            b'S' => {
                // Every RX completion was reposted, including the final reply.
                stop(start);
                signal(start.writer, b'P');
                expect(input, b'A');
                return;
            }
            _ => exit(152),
        }
    }
    exit(151)
}

#[cfg(all(not(service), not(socket_link)))]
pub(super) fn peer(start: &Startup, input: &mut Input) {
    denied(SERVICE_READER);
    denied(start.reader);
    for cap in [0xe001, SERVICE_READER, start.reader ^ 3] {
        check(call(0x25000, cap, 0, 0) == -13, 158);
    }
    check(call(0x25001, start.reader, 0, 0) == -13, 158);
    for field in 0..5 {
        check(
            super::super::raw(
                0x25000,
                start.reader,
                (field == 0) as u64,
                (field == 1) as u64,
                (field == 2) as u64,
                (field == 3) as u64,
                (field == 4) as u64,
            ) == -22,
            158,
        );
    }
    let sample = |previous: u64| {
        let now = call(0x25000, start.reader, 0, 0);
        check(now >= 0 && now as u64 >= previous, 158);
        now as u64
    };
    let mut previous = sample(0);
    let mut link = aether_network::ipv4::Link::new(previous);
    check(call(0x20004, 0, 0, 0) == 0, 158);
    let mut received = None;
    for _ in 0..LIMIT {
        previous = sample(previous);
        let output = match link.step(
            previous,
            received.as_ref().map(|frame: &[u8; 60]| &frame[..]),
        ) {
            Ok(frame) => frame,
            Err(_) => exit(159),
        };
        if let Some(frame) = output {
            transmit(start, input, &frame);
        }
        if link.complete() {
            check(link.denied() == 1, 159);
            shutdown(start, input);
            return;
        }
        received = poll(start, input);
        yield_now();
    }
    exit(151)
}

#[cfg(all(not(service), not(socket_client)))]
pub(super) fn transmit(start: &Startup, input: &mut Input, frame: &[u8; FRAME_BYTES]) {
    signal(start.writer, b'T');
    send_frame(start.writer, frame);
    expect(input, b'A');
}

#[cfg(all(not(service), not(socket_client)))]
pub(super) fn poll(start: &Startup, input: &mut Input) -> Option<[u8; FRAME_BYTES]> {
    signal(start.writer, b'R');
    match marker(get(input)) {
        b'D' => Some(receive_frame(input)),
        b'N' => None,
        _ => exit(152),
    }
}

#[cfg(all(not(service), not(socket_client), not(network_demo)))]
pub(super) fn shutdown(start: &Startup, input: &mut Input) {
    signal(start.writer, b'S');
    expect(input, b'P');
    denied(SERVICE_READER);
    signal(start.writer, b'A');
}
