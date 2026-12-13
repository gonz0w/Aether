// SPDX-License-Identifier: BSD-2-Clause
//! UDP dialogue while the same client's first TCP connection is established.
use super::super::yield_now;
use super::socket::{Client, command};
use super::{check, exit};

const GENERATION: u8 = 1;
const LIMIT: usize = 10_000_000;

fn tagged(mut request: [u8; 32]) -> [u8; 32] {
    request[3] = 1;
    request
}

fn bind() -> [u8; 32] {
    let mut request = command(1, 0);
    request[4..8].copy_from_slice(&[192, 0, 2, 1]);
    request[8..10].copy_from_slice(&42000u16.to_le_bytes());
    tagged(request)
}

fn send(bytes: &[u8]) -> [u8; 32] {
    check(bytes.len() <= 18, 137);
    let mut request = command(2, GENERATION);
    request[2] = bytes.len() as u8;
    request[4..8].copy_from_slice(&[192, 0, 2, 2]);
    request[8..10].copy_from_slice(&42001u16.to_le_bytes());
    request[10..10 + bytes.len()].copy_from_slice(bytes);
    tagged(request)
}

fn receive() -> [u8; 32] {
    let mut request = command(5, GENERATION);
    request[2] = 18;
    tagged(request)
}

fn wait(client: &mut Client, field: usize) {
    for _ in 0..LIMIT {
        let reply = client.expect(tagged(command(6, GENERATION)), 0);
        if reply[field] == 1 {
            return;
        }
        yield_now();
    }
    exit(137)
}

pub(super) fn udp(client: &mut Client) {
    let mut wrong_bind = bind();
    wrong_bind[7] = 9;
    client.expect(wrong_bind, -13);
    check(client.expect(bind(), 0)[4] == GENERATION, 137);
    wait(client, 5);
    let mut wrong_peer = send(b"bad");
    wrong_peer[7] = 9;
    client.expect(wrong_peer, -13);
    client.expect(send(&[0, 117, 100, 112, 255]), 5);
    client.expect(tagged(command(3, GENERATION)), 0);
    wait(client, 6);
    let reply = client.expect(receive(), 18);
    let mut challenge = [0; 18];
    challenge.copy_from_slice(&reply[10..28]);
    client.expect(send(&challenge), 18);
    client.expect(tagged(command(3, GENERATION)), 0);
    wait(client, 6);
    #[cfg(firewall_control)]
    {
        // Keep the last inbound reply unread while enqueuing another send.
        check(client.expect(send(b"blocked"), 7)[6] == 1, 138);
        client.expect(tagged(command(3, GENERATION)), -9);
        check(client.expect(receive(), -9)[4..] == [0; 28], 138);
    }
    #[cfg(not(firewall_control))]
    {
        let reply = client.expect(receive(), 3);
        check(
            reply[10..13] == [254, 0, 127] && reply[13..28] == [0; 15],
            137,
        );
        check(
            client.expect(tagged(command(7, GENERATION)), 0)[4] == 0,
            137,
        );
    }
    client.expect(send(b"stale"), -9);
    client.expect(receive(), -9);
    client.expect(tagged(command(6, GENERATION)), -9);
}
