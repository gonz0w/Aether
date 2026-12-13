// SPDX-License-Identifier: BSD-2-Clause
//! Fixed UDP requests between the one granted client and protocol owner.
use super::super::yield_now;
#[cfg(not(socket_client))]
use super::ipv4::{get, poll, shutdown, transmit};
#[cfg(socket_client)]
use super::socket::{Client, begin, command, finish};
#[cfg(not(socket_client))]
use super::socket::{REPLY_WRITER, REQUEST_READER, record, result, ticks};
#[cfg(not(socket_client))]
use super::{Input, call, close};
use super::{Startup, check, exit};

const LIMIT: usize = 100_000;

#[cfg(not(socket_client))]
pub(super) fn protocol(start: &Startup, driver: &mut Input) {
    let mut sample = ticks(start);
    let mut previous = sample();
    let mut socket = aether_network::udp::Socket::new(previous);
    let mut client = Input::new(REQUEST_READER);
    let mut generation = 0;
    check(call(0x20004, 0, 0, 0) == 0, 141);
    for _ in 0..LIMIT {
        if let Some(frame) = poll(start, driver) {
            previous = sample();
            check(socket.ingress(previous, &frame).is_ok(), 142);
        }
        previous = sample();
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
                previous = sample();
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

#[cfg(socket_client)]
fn wait(client: &mut Client, generation: u8, full: bool) {
    for _ in 0..LIMIT {
        let reply = client.expect(command(6, generation), 0);
        if reply[6] == 1 && (!full || (reply[7] == 1 && reply[8] == 1)) {
            return;
        }
        yield_now();
    }
    exit(144)
}

#[cfg(socket_client)]
fn bind() -> [u8; 32] {
    let mut request = command(1, 0);
    request[4..8].copy_from_slice(&[192, 0, 2, 1]);
    request[8..10].copy_from_slice(&42000u16.to_le_bytes());
    request
}

#[cfg(socket_client)]
fn send(generation: u8, bytes: &[u8]) -> [u8; 32] {
    check(bytes.len() <= 18, 143);
    let mut request = command(2, generation);
    request[2] = bytes.len() as u8;
    request[4..8].copy_from_slice(&[192, 0, 2, 2]);
    request[8..10].copy_from_slice(&42001u16.to_le_bytes());
    request[10..10 + bytes.len()].copy_from_slice(bytes);
    request
}

#[cfg(socket_client)]
fn receive(generation: u8, capacity: u8) -> [u8; 32] {
    let mut request = command(5, generation);
    request[2] = capacity;
    request
}

#[cfg(socket_client)]
pub(super) fn client(start: Startup) -> ! {
    let mut client = begin(&start);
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
    wait(&mut client, generation, true);
    check(client.expect(receive(generation, 17), -90)[6] == 1, 144);
    let reply = client.expect(receive(generation, 18), 18);
    let mut challenge = [0; 18];
    challenge.copy_from_slice(&reply[10..28]);
    client.expect(receive(generation, 0), -11);
    client.expect(send(generation, &challenge), 18);
    client.expect(command(3, generation), 0);
    wait(&mut client, generation, false);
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
    wait(&mut client, generation, false);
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
    finish(&start)
}
