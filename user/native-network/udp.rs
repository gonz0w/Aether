// SPDX-License-Identifier: BSD-2-Clause
//! Fixed UDP requests between the one granted client and protocol owner.
use super::super::yield_now;
use super::ipv4::{get, put};
#[cfg(not(udp_client))]
use super::ipv4::{poll, shutdown, transmit};
use super::{Input, SERVICE_READER, Startup, call, check, close, denied, exit};

const REQUEST_READER: u64 = 0xd1020101;
#[cfg(udp_client)]
const REQUEST_WRITER: u64 = 0xd1020102;
#[cfg(udp_client)]
const REPLY_READER: u64 = 0xd1030101;
const REPLY_WRITER: u64 = 0xd1030102;
#[cfg(udp_client)]
const DRIVER_WRITER: u64 = 0xd1000102;
#[cfg(udp_client)]
const PROTOCOL_READER: u64 = 0xd1010101;
#[cfg(udp_client)]
const PROTOCOL_WRITER: u64 = 0xd1010102;
const LIMIT: usize = 100_000;

fn record(cap: u64, bytes: [u8; 32]) {
    put(cap, bytes[..16].try_into().unwrap());
    put(cap, bytes[16..].try_into().unwrap());
}

fn result(reply: &[u8; 32]) -> i32 {
    i32::from_le_bytes(reply[..4].try_into().unwrap())
}

#[cfg(udp_client)]
fn no_device_or_ticks() {
    for cap in [
        0xe001,
        SERVICE_READER,
        PROTOCOL_READER,
        REQUEST_READER,
        REQUEST_WRITER,
        REPLY_READER,
        REPLY_WRITER,
    ] {
        denied(cap);
        check(call(0x25000, cap, 0, 0) == -13, 140);
    }
}

#[cfg(udp_client)]
fn denied_channel(cap: u64) {
    let mut bytes = [0; 16];
    check(
        call(0x24002, cap, bytes.as_ptr() as u64, bytes.len() as u64) == -13,
        140,
    );
    check(
        call(0x24001, cap, bytes.as_mut_ptr() as u64, bytes.len() as u64) == -13,
        140,
    );
}

#[cfg(not(udp_client))]
pub(super) fn protocol(start: &Startup, driver: &mut Input) {
    denied(SERVICE_READER);
    denied(start.reader);
    for cap in [0xe001, SERVICE_READER, start.reader ^ 3] {
        check(call(0x25000, cap, 0, 0) == -13, 141);
    }
    check(call(0x25001, start.reader, 0, 0) == -13, 141);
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
            141,
        );
    }
    let sample = |previous: u64| {
        let now = call(0x25000, start.reader, 0, 0);
        check(now >= 0 && now as u64 >= previous, 141);
        now as u64
    };
    let mut previous = sample(0);
    let mut socket = aether_network::udp::Socket::new(previous);
    let mut client = Input::new(REQUEST_READER);
    let mut generation = 0;
    check(call(0x20004, 0, 0, 0) == 0, 141);
    for _ in 0..LIMIT {
        if let Some(frame) = poll(start, driver) {
            previous = sample(previous);
            check(socket.ingress(previous, &frame).is_ok(), 142);
        }
        previous = sample(previous);
        let mut status = [0; 32];
        status[0] = 6;
        status[1] = generation;
        let (state, output) = socket.request(previous, status);
        check(
            output.is_none() && ![-5, -110].contains(&result(&state)),
            142,
        );
        if let Some(first) = client.receive() {
            let mut request = [0; 32];
            request[..16].copy_from_slice(&first);
            request[16..].copy_from_slice(&get(&mut client));
            if request[0] == 8 {
                let mut reply = [0; 32];
                let status: i32 = if request[1..] != [0; 31] {
                    -22
                } else if !socket.closed() {
                    -16
                } else {
                    shutdown(start, driver);
                    record(REPLY_WRITER, reply);
                    close(REQUEST_READER);
                    close(REPLY_WRITER);
                    return;
                };
                reply[..4].copy_from_slice(&status.to_le_bytes());
                record(REPLY_WRITER, reply);
            } else {
                previous = sample(previous);
                let (reply, output) = socket.request(previous, request);
                generation = reply[4];
                if let Some(frame) = output {
                    transmit(start, driver, &frame);
                }
                record(REPLY_WRITER, reply);
                check(![-5, -110].contains(&result(&reply)), 142);
            }
        }
        yield_now();
    }
    exit(142)
}

#[cfg(udp_client)]
struct Client {
    input: Input,
    writer: u64,
}

#[cfg(udp_client)]
impl Client {
    fn exchange(&mut self, request: [u8; 32]) -> [u8; 32] {
        record(self.writer, request);
        let mut reply = [0; 32];
        reply[..16].copy_from_slice(&get(&mut self.input));
        reply[16..].copy_from_slice(&get(&mut self.input));
        check(
            reply[5] <= 1 && reply[6] <= 1 && reply[9] == 0 && reply[28..] == [0; 4],
            143,
        );
        reply
    }

    fn expect(&mut self, request: [u8; 32], expected: i32) -> [u8; 32] {
        let reply = self.exchange(request);
        check(result(&reply) == expected, 144);
        reply
    }

    fn wait(&mut self, generation: u8, full: bool) {
        for _ in 0..LIMIT {
            let reply = self.expect(command(6, generation), 0);
            if reply[6] == 1 && (!full || (reply[7] == 1 && reply[8] == 1)) {
                return;
            }
            yield_now();
        }
        exit(144)
    }
}

#[cfg(udp_client)]
fn command(op: u8, generation: u8) -> [u8; 32] {
    let mut request = [0; 32];
    request[0] = op;
    request[1] = generation;
    request
}

#[cfg(udp_client)]
fn bind() -> [u8; 32] {
    let mut request = command(1, 0);
    request[4..8].copy_from_slice(&[192, 0, 2, 1]);
    request[8..10].copy_from_slice(&42000u16.to_le_bytes());
    request
}

#[cfg(udp_client)]
fn send(generation: u8, bytes: &[u8]) -> [u8; 32] {
    check(bytes.len() <= 18, 143);
    let mut request = command(2, generation);
    request[2] = bytes.len() as u8;
    request[4..8].copy_from_slice(&[192, 0, 2, 2]);
    request[8..10].copy_from_slice(&42001u16.to_le_bytes());
    request[10..10 + bytes.len()].copy_from_slice(bytes);
    request
}

#[cfg(udp_client)]
fn receive(generation: u8, capacity: u8) -> [u8; 32] {
    let mut request = command(5, generation);
    request[2] = capacity;
    request
}

#[cfg(udp_client)]
pub(super) fn client(start: Startup) -> ! {
    no_device_or_ticks();
    if start.mode == b'p' || start.mode == b'x' {
        check(start.reader == 0 && start.writer == 0, 140);
        for cap in [
            SERVICE_READER,
            DRIVER_WRITER,
            PROTOCOL_READER,
            PROTOCOL_WRITER,
            REQUEST_READER,
            REQUEST_WRITER,
            REPLY_READER,
            REPLY_WRITER,
        ] {
            denied_channel(cap);
        }
        exit(if start.mode == b'p' { 33 } else { 43 });
    }
    check(
        start.mode == b'u' && start.reader == REPLY_READER && start.writer == REQUEST_WRITER,
        143,
    );
    for cap in [
        SERVICE_READER,
        DRIVER_WRITER,
        PROTOCOL_READER,
        PROTOCOL_WRITER,
        REQUEST_READER,
        REPLY_WRITER,
    ] {
        denied_channel(cap);
    }
    check(call(0x20004, 0, 0, 0) == 0, 143);
    let mut client = Client {
        input: Input::new(start.reader),
        writer: start.writer,
    };
    let mut bad_bind = bind();
    bad_bind[7] = 9;
    client.expect(bad_bind, -13);
    check(client.expect(bind(), 0)[4] == 1, 144);
    let generation = 1;
    let mut resolved = false;
    for _ in 0..LIMIT {
        if client.expect(command(6, generation), 0)[5] == 1 {
            resolved = true;
            break;
        }
        yield_now();
    }
    check(resolved, 144);
    let mut wrong_peer = send(generation, b"bad");
    wrong_peer[7] = 9;
    client.expect(wrong_peer, -13);
    let mut oversized = send(generation, b"");
    oversized[2] = 19;
    client.expect(oversized, -90);
    client.expect(send(generation, b"cancel"), 6);
    client.expect(command(4, generation), 0);
    client.expect(command(3, generation), -11);
    client.expect(command(4, generation), -11);
    let datagram = [0, 117, 100, 112, 255];
    client.expect(send(generation, &datagram), 5);
    client.expect(send(generation, &datagram), -11);
    client.expect(command(3, generation), 0);
    client.wait(generation, true);
    check(client.expect(receive(generation, 17), -90)[6] == 1, 144);
    let reply = client.expect(receive(generation, 18), 18);
    let mut challenge = [0; 18];
    challenge.copy_from_slice(&reply[10..28]);
    client.expect(receive(generation, 0), -11);
    client.expect(send(generation, &challenge), 18);
    client.expect(command(3, generation), 0);
    client.wait(generation, false);
    let empty = client.expect(receive(generation, 0), 0);
    check(empty[10..28] == [0; 18], 144);
    client.expect(receive(generation, 0), -11);
    check(client.expect(command(7, generation), 0)[4] == 0, 144);
    client.expect(command(6, generation), -9);
    client.expect(send(generation, b"stale"), -9);
    client.expect(receive(generation, 18), -9);
    let rebound = client.expect(bind(), 0);
    check(rebound[4] == 2 && rebound[5] == 1, 144);
    let generation = 2;
    client.expect(send(generation, b""), 0);
    client.expect(command(3, generation), 0);
    client.wait(generation, false);
    let reply = client.expect(receive(generation, 3), 3);
    check(
        reply[10..13] == [254, 0, 127] && reply[13..28] == [0; 15],
        144,
    );
    check(client.expect(command(7, generation), 0)[4] == 0, 144);
    client.expect(command(6, generation), -9);
    client.expect(send(generation, b"stale"), -9);
    client.expect(receive(generation, 18), -9);
    client.expect(command(8, 0), 0);
    close(start.reader);
    close(start.writer);
    denied_channel(start.reader);
    denied_channel(start.writer);
    no_device_or_ticks();
    exit(41)
}
