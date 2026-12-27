// SPDX-License-Identifier: BSD-2-Clause
//! Shared socket channel records, native clock checks and client denials.
#[cfg(socket_client)]
use super::ipv4::get;
use super::ipv4::put;
#[cfg(socket_client)]
use super::{Input, close, exit};
use super::{SERVICE_READER, Startup, call, check, denied};

pub(super) const REQUEST_READER: u64 = super::super::channel(2, 1);
#[cfg(socket_client)]
const REQUEST_WRITER: u64 = super::super::channel(2, 2);
#[cfg(socket_client)]
const REPLY_READER: u64 = super::super::channel(3, 1);
pub(super) const REPLY_WRITER: u64 = super::super::channel(3, 2);
#[cfg(socket_client)]
const DRIVER_WRITER: u64 = super::super::channel(0, 2);
#[cfg(socket_client)]
const PROTOCOL_READER: u64 = super::super::channel(1, 1);
#[cfg(socket_client)]
const PROTOCOL_WRITER: u64 = super::super::channel(1, 2);

pub(super) fn record(cap: u64, bytes: [u8; 32]) {
    put(cap, bytes[..16].try_into().unwrap());
    put(cap, bytes[16..].try_into().unwrap());
}

#[cfg(any(udp_link, socket_client))]
pub(super) fn result(reply: &[u8; 32]) -> i32 {
    i32::from_le_bytes(reply[..4].try_into().unwrap())
}

#[cfg(socket_client)]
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

#[cfg(socket_client)]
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

#[cfg(not(socket_client))]
pub(super) fn ticks(start: &Startup) -> impl FnMut() -> u64 + '_ {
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
    let mut previous = 0;
    move || {
        let now = call(0x25000, start.reader, 0, 0);
        check(now >= 0 && now as u64 >= previous, 141);
        previous = now as u64;
        previous
    }
}

#[cfg(socket_client)]
pub(super) struct Client {
    input: Input,
    writer: u64,
    #[cfg(tcp_link)]
    tx_peak: u8,
    #[cfg(tcp_link)]
    rx_peak: u8,
}

#[cfg(socket_client)]
impl Client {
    pub(super) fn exchange(&mut self, request: [u8; 32]) -> [u8; 32] {
        record(self.writer, request);
        let mut reply = [0; 32];
        reply[..16].copy_from_slice(&get(&mut self.input));
        reply[16..].copy_from_slice(&get(&mut self.input));
        if cfg!(udp_link) || (cfg!(network_demo) && request[3] == 1) {
            check(reply[5] <= 1 && reply[6] <= 1 && reply[9] == 0, 143);
        } else {
            #[cfg(tcp_link)]
            {
                check(
                    reply[5] <= 64 && reply[6] <= 64 && reply[7..10] == [0; 3],
                    143,
                );
                self.tx_peak = self.tx_peak.max(reply[5]);
                self.rx_peak = self.rx_peak.max(reply[6]);
            }
        }
        check(reply[28..] == [0; 4], 143);
        reply
    }

    pub(super) fn expect(&mut self, request: [u8; 32], expected: i32) -> [u8; 32] {
        let reply = self.exchange(request);
        check(result(&reply) == expected, 144);
        reply
    }
}

#[cfg(socket_client)]
pub(super) fn command(op: u8, generation: u8) -> [u8; 32] {
    let mut request = [0; 32];
    request[0] = op;
    request[1] = generation;
    request
}

#[cfg(socket_client)]
pub(super) fn begin(start: &Startup) -> Client {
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
    #[cfg(firewall_control)]
    let offset = super::generation_offset(start);
    #[cfg(not(firewall_control))]
    let offset = 0;
    check(
        start.mode == b'u'
            && start.reader == REPLY_READER + offset
            && start.writer == REQUEST_WRITER + offset,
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
    Client {
        input: Input::new(start.reader),
        writer: start.writer,
        #[cfg(tcp_link)]
        tx_peak: 0,
        #[cfg(tcp_link)]
        rx_peak: 0,
    }
}

#[cfg(socket_client)]
pub(super) fn finish(start: &Startup) -> ! {
    close(start.reader);
    close(start.writer);
    denied_channel(start.reader);
    denied_channel(start.writer);
    no_device_or_ticks();
    exit(41)
}

#[cfg(all(socket_client, tcp_link))]
impl Client {
    pub(super) fn peaks(&self) -> (u8, u8) {
        (self.tx_peak, self.rx_peak)
    }
}

#[cfg(all(socket_client, network_demo))]
impl Client {
    pub(super) fn expect_service_loss(&mut self) {
        expect_loss(&mut self.input, self.writer);
    }
}

#[cfg(all(socket_client, network_demo))]
pub(super) fn expect_loss(input: &mut Input, writer: u64) {
    let mut closed = false;
    for _ in 0..10_000_000 {
        match input.receive_or_eof() {
            Ok(None) => (),
            Ok(Some(_)) => exit(136),
            Err(()) => {
                closed = true;
                break;
            }
        }
    }
    check(closed, 136);
    let message = [0; 16];
    check(
        call(
            0x24002,
            writer,
            message.as_ptr() as u64,
            message.len() as u64,
        ) == -32,
        136,
    );
}
