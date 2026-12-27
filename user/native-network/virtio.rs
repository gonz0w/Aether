// SPDX-License-Identifier: BSD-2-Clause
//! Isolated native driver. Packet storage stays private until the kernel copies
//! it into dedicated DMA backing. IPC carries bounded copied frames or control.
#[cfg(service)]
use super::raw;
#[cfg(not(ipv4_link))]
use super::send;
#[cfg(all(service, not(ipv4_link)))]
use super::yield_now;
use super::{Input, Startup, call, check, close, exit};

#[cfg(ipv4_link)]
#[path = "ipv4.rs"]
mod ipv4;

#[cfg(all(udp_link, not(service)))]
#[path = "udp.rs"]
mod udp;

#[cfg(all(tcp_link, not(service)))]
#[path = "tcp.rs"]
mod tcp;

#[cfg(all(socket_link, not(service)))]
#[path = "socket.rs"]
mod socket;

#[cfg(all(network_demo, socket_client))]
#[path = "demo.rs"]
mod demo;

#[cfg(all(firewall_control, socket_client))]
#[path = "controls.rs"]
mod controls;

const START: u64 = 0x2c000;
const RX_POST: u64 = 0x2c001;
const TX_SUBMIT: u64 = 0x2c002;
const TX_POLL: u64 = 0x2c003;
const RX_POLL: u64 = 0x2c004;
const STOP: u64 = 0x2c005;
const SERVICE_READER: u64 = super::channel(0, 1);

// The startup pair is supplied by the kernel. Only the restart image
// accepts generation two, and every actual operation checks the full cap.
#[cfg(firewall_control)]
fn generation_offset(start: &Startup) -> u64 {
    match ((start.reader >> 8) & 255, (start.writer >> 8) & 255) {
        (1, 1) => 0,
        (2, 2) if cfg!(firewall_restart) => 0x100,
        _ => exit(179),
    }
}

#[cfg(not(ipv4_link))]
fn receive(input: &mut Input, marker: u8) {
    for _ in 0..100_000 {
        if let Some(frame) = input.receive() {
            let mut expected = [0; 16];
            expected[0] = marker;
            check(frame == expected, 161);
            return;
        }
    }
    exit(162)
}

#[cfg(not(ipv4_link))]
fn signal(cap: u64, marker: u8) {
    let mut frame = [0; 16];
    frame[0] = marker;
    send(cap, frame);
}

fn denied(cap: u64) {
    for op in [START, RX_POST, TX_SUBMIT, TX_POLL, RX_POLL, STOP] {
        check(call(op, cap, 0, 0) == -13, 163);
    }
}

#[cfg(service)]
fn initialize(start: &Startup) {
    denied(start.reader ^ 3);
    // Reserved arguments are rejected before touching PCI or queue state.
    for field in 0..5 {
        check(
            raw(
                START,
                start.reader,
                (field == 0) as u64,
                (field == 1) as u64,
                (field == 2) as u64,
                (field == 3) as u64,
                (field == 4) as u64,
            ) == -22,
            164,
        );
    }
    check(call(START, start.reader, 0, 0) == 0, 165);
    check(call(START, start.reader, 0, 0) == -16, 165);
    check(call(TX_SUBMIT, start.reader, 0, 60) == -14, 166);
    check(call(TX_SUBMIT, start.reader, 0, 59) == -22, 166);
    check(call(TX_SUBMIT, start.reader, 0, 1515) == -22, 166);
    check(call(RX_POLL, start.reader, 0, 1514) == -14, 166);
    check(call(RX_POST, start.reader, 0, 0) == 0, 167);
    check(call(RX_POST, start.reader, 0, 0) == -16, 167);
    check(call(0x20004, 0, 0, 0) == 0, 168);
}

#[cfg(all(service, not(network_demo)))]
fn stop(start: &Startup) {
    check(call(STOP, start.reader, 0, 0) == 0, 175);
    for op in [START, RX_POST, TX_SUBMIT, TX_POLL, RX_POLL, STOP] {
        check(call(op, start.reader, 0, 0) == -9, 176);
    }
}

#[cfg(all(service, not(ipv4_link)))]
fn driver(start: &Startup, input: &mut Input) {
    initialize(start);
    // The ordinary peer checks copied device selectors while the grant is live.
    receive(input, b'G');
    for round in 0..2u8 {
        if round != 0 {
            check(call(RX_POST, start.reader, 0, 0) == 0, 167);
        }
        let mut frame = [0; 60];
        frame[..6].copy_from_slice(&[2, 0, 0, 0, 0, 1]);
        frame[6..12].copy_from_slice(&[0x52, 0x54, 0, 0x12, 0x34, 0x56]);
        frame[12..14].copy_from_slice(&[0x88, 0xb5]);
        for (index, byte) in frame[14..].iter_mut().enumerate() {
            *byte = index as u8 ^ round;
        }
        check(
            call(TX_SUBMIT, start.reader, frame.as_ptr() as u64, 60) == 0,
            169,
        );
        check(
            call(TX_SUBMIT, start.reader, frame.as_ptr() as u64, 60) == -16,
            169,
        );
        let mut tx_done = false;
        let mut rx_done = false;
        let mut received = [0; 1514];
        for _ in 0..100_000 {
            if !tx_done {
                let result = call(TX_POLL, start.reader, 0, 0);
                check(result == 0 || result == -11, 170);
                tx_done = result == 0;
            }
            if !rx_done {
                let result = call(
                    RX_POLL,
                    start.reader,
                    received.as_mut_ptr() as u64,
                    received.len() as u64,
                );
                check(result == 60 || result == -11, 171);
                rx_done = result == 60;
            }
            if tx_done && rx_done {
                break;
            }
            yield_now();
        }
        check(tx_done && rx_done, 172);
        check(received[..6] == frame[6..12], 173);
        check(received[6..12] == frame[..6], 173);
        check(received[12..14] == frame[12..14], 173);
        for (index, byte) in received[14..60].iter().enumerate() {
            check(*byte == frame[14 + index] ^ 0xff, 173);
        }
    }
    // A posted receive belongs to the device until reset is confirmed.
    check(call(RX_POST, start.reader, 0, 0) == 0, 174);
    stop(start);
    signal(start.writer, b'P');
    receive(input, b'A');
}

#[cfg(all(not(service), not(ipv4_link)))]
fn peer(start: &Startup, input: &mut Input) {
    denied(SERVICE_READER);
    denied(start.reader);
    check(call(0x20004, 0, 0, 0) == 0, 177);
    signal(start.writer, b'G');
    receive(input, b'P');
    denied(SERVICE_READER);
    signal(start.writer, b'A');
}

#[cfg(all(socket_link, socket_client))]
pub(super) fn run(start: Startup) -> ! {
    #[cfg(firewall_control)]
    controls::dispatch(&start);
    #[cfg(udp_link)]
    udp::client(start);
    #[cfg(tcp_link)]
    tcp::client(start)
}

#[cfg(not(socket_client))]
pub(super) fn run(start: Startup) -> ! {
    if start.mode == b'p' {
        check(start.reader == 0 && start.writer == 0, 178);
        denied(SERVICE_READER);
        #[cfg(ipv4_link)]
        for cap in [0xe001, SERVICE_READER, super::channel(1, 1)] {
            check(call(0x25000, cap, 0, 0) == -13, 178);
        }
        for stale in [
            super::channel(0, 1),
            super::channel(0, 2),
            super::channel(1, 1),
            super::channel(1, 2),
        ] {
            check(call(0x24003, stale, 0, 0) == -13, 178);
        }
        exit(33);
    }
    check(start.reader != 0 && start.writer != 0, 179);
    check(call(0x24003, start.reader ^ 3, 0, 0) == -13, 179);
    check(call(0x24003, start.writer ^ 3, 0, 0) == -13, 179);
    #[cfg(firewall_restart)]
    if generation_offset(&start) != 0 {
        // Old clock, device and transport selectors must fail even where
        // this role again owns the same endpoint indices.
        let old = start.reader - 0x100;
        denied(old);
        check(call(0x25000, old, 0, 0) == -13, 179);
        check(call(0x24003, old, 0, 0) == -13, 179);
        check(call(0x24003, start.writer - 0x100, 0, 0) == -13, 179);
    }
    let mut input = Input::new(start.reader);
    #[cfg(service)]
    {
        check(start.mode == b's', 179);
        #[cfg(not(ipv4_link))]
        driver(&start, &mut input);
        #[cfg(ipv4_link)]
        ipv4::driver(&start, &mut input);
    }
    #[cfg(not(service))]
    {
        check(start.mode == b'c', 179);
        #[cfg(not(ipv4_link))]
        peer(&start, &mut input);
        #[cfg(all(ipv4_link, not(socket_link)))]
        ipv4::peer(&start, &mut input);
        #[cfg(udp_link)]
        udp::protocol(&start, &mut input);
        #[cfg(tcp_link)]
        tcp::protocol(&start, &mut input);
    }
    close(start.reader);
    #[cfg(ipv4_link)]
    {
        denied(start.reader);
        check(call(0x25000, start.reader, 0, 0) == -13, 179);
    }
    close(start.writer);
    exit(if cfg!(all(service, network_demo)) {
        45
    } else if cfg!(service) {
        17
    } else {
        29
    });
}
