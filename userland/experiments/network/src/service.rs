// SPDX-License-Identifier: BSD-2-Clause
//! One connection authenticated by the caller's transferred channel pair.
use crate::{LOCAL, Loopback};
use smoltcp::iface::{SocketHandle, SocketSet, SocketStorage};
use smoltcp::socket::tcp;
use smoltcp::time::Instant;

pub(crate) const OPEN: u8 = 1;
pub(crate) const CONNECT: u8 = 2;
pub(crate) const SEND: u8 = 3;
pub(crate) const RECV: u8 = 4;
pub(crate) const LISTEN: u8 = 5;
pub(crate) const WAIT: u8 = 6;
pub(crate) const STATUS: u8 = 7;
pub(crate) const CANCEL: u8 = 8;
pub(crate) const ACK: u8 = 9;
pub(crate) const CLOSE: u8 = 10;
pub(crate) const REVOKE: u8 = 11;
pub(crate) const SHUTDOWN: u8 = 12;
const PORT: u16 = 1234;
const BASE: u32 = 0xa100_0001;

struct Wait {
    ticket: u32,
    generation: u32,
    deadline: u64,
    outcome: i32,
}
fn response(result: i32, handle: u32, data: &[u8]) -> [u8; 16] {
    let mut frame = [0; 16];
    frame[..4].copy_from_slice(&result.to_le_bytes());
    frame[4..8].copy_from_slice(&handle.to_le_bytes());
    frame[8..8 + data.len()].copy_from_slice(data);
    frame
}
fn closed(sockets: &SocketSet<'_>, client: SocketHandle, server: SocketHandle) -> bool {
    [client, server].into_iter().all(|handle| {
        let socket = sockets.get::<tcp::Socket>(handle);
        // Abort can leave a reset pending after the transition to CLOSED.
        socket.state() == tcp::State::Closed && socket.remote_endpoint().is_none()
    })
}

/// Own two fixed TCP slots, their buffers, one wait and one delegated connection.
/// All callbacks are synchronous. A reply owns its copied bytes after returning.
/// The launch seed is private and fresh for this single service invocation.
pub fn run(
    seed: u64,
    mut ticks: impl FnMut() -> u64,
    mut receive: impl FnMut() -> Option<[u8; 16]>,
    mut reply: impl FnMut([u8; 16]),
) -> Result<(), u8> {
    let start = ticks();
    let mut previous = start;
    let mut network = Loopback::new(Instant::from_millis(0), seed);
    let mut storage = [SocketStorage::EMPTY, SocketStorage::EMPTY];
    let mut sockets = SocketSet::new(&mut storage[..]);
    let mut buffers = [[0; 4]; 4];
    let [a, b, c, d] = &mut buffers;
    let client = sockets.add(tcp::Socket::new(
        tcp::SocketBuffer::new(&mut a[..]),
        tcp::SocketBuffer::new(&mut b[..]),
    ));
    let server = sockets.add(tcp::Socket::new(
        tcp::SocketBuffer::new(&mut c[..]),
        tcp::SocketBuffer::new(&mut d[..]),
    ));
    for handle in [client, server] {
        sockets
            .get_mut::<tcp::Socket>(handle)
            .set_nagle_enabled(false);
    }
    let mut generation = 0u32;
    let mut active = false;
    let mut closing = false;
    let mut saw_time_wait = false;
    let mut need_time_wait = false;
    let mut wait: Option<Wait> = None;
    let mut next_ticket = 1u32;
    let mut sent = 0usize;
    loop {
        let tick = ticks();
        if tick < previous || tick.saturating_sub(start) >= 2500 {
            return Err(40);
        }
        previous = tick;
        let millis = tick
            .checked_sub(start)
            .and_then(|n| n.checked_mul(10))
            .ok_or(41)?;
        let now = Instant::from_millis(i64::try_from(millis).map_err(|_| 42u8)?);
        network.step(now, &mut sockets);
        let echo = sockets.get_mut::<tcp::Socket>(server);
        let capacity = echo.send_capacity() - echo.send_queue();
        if echo.can_recv() && echo.can_send() && capacity != 0 {
            let mut data = [0; 4];
            let amount = echo.recv_slice(&mut data[..capacity]).map_err(|_| 43u8)?;
            if echo.send_slice(&data[..amount]).map_err(|_| 44u8)? != amount {
                return Err(45);
            }
        }
        if echo.state() == tcp::State::CloseWait && echo.recv_queue() == 0 {
            echo.close();
        }
        saw_time_wait |= sockets.get::<tcp::Socket>(client).state() == tcp::State::TimeWait;
        if closing
            && (!need_time_wait || saw_time_wait)
            && closed(&sockets, client, server)
            && network.link.queued.is_none()
        {
            closing = false;
        }
        if let Some(w) = wait.as_mut()
            && w.outcome == 0
        {
            w.outcome = if tick >= w.deadline {
                2
            } else if !active || w.generation != generation {
                3
            } else if sockets.get::<tcp::Socket>(client).can_recv() {
                1
            } else {
                0
            };
        }
        let Some(frame) = receive() else { continue };
        let op = frame[0];
        let length = usize::from(frame[1]);
        let handle = u32::from_le_bytes(frame[4..8].try_into().unwrap());
        let value = u64::from_le_bytes(frame[8..].try_into().unwrap());
        let expected = BASE | (generation << 8);
        let no_payload = !matches!(op, SEND | WAIT);
        if frame[2..4] != [0; 2]
            || length > 8
            || (!matches!(op, SEND | RECV) && length != 0)
            || (no_payload && value != 0)
            || (op == SEND && frame[8 + length..] != [0; 8][..8 - length])
        {
            reply(response(-22, 0, &[]));
            continue;
        }
        if op == SHUTDOWN {
            if handle != 0
                || active
                || closing
                || wait.is_some()
                || !closed(&sockets, client, server)
                || network.link.queued.is_some()
            {
                reply(response(-16, 0, &[]));
                continue;
            }
            reply(response(0, 0, &[]));
            return Ok(());
        }
        if op == LISTEN {
            reply(response(-13, 0, &[]));
            continue;
        }
        if op == OPEN {
            let result = if handle != 0 {
                -13
            } else if active {
                -24
            } else if closing || wait.is_some() {
                -16
            } else if generation == 2 {
                -28
            } else {
                generation += 1;
                sent = 0;
                saw_time_wait = false;
                sockets
                    .get_mut::<tcp::Socket>(server)
                    .listen((LOCAL, PORT))
                    .map_err(|_| 46u8)?;
                active = true;
                0
            };
            reply(response(
                result,
                if result == 0 {
                    BASE | (generation << 8)
                } else {
                    0
                },
                &[],
            ));
            continue;
        }
        if matches!(op, STATUS | CANCEL | ACK) {
            let Some(w) = wait.as_mut().filter(|w| w.ticket == handle) else {
                reply(response(-9, 0, &[]));
                continue;
            };
            if op == CANCEL && w.outcome == 0 {
                w.outcome = 3;
            }
            let result = w.outcome;
            if op == ACK {
                if result == 0 {
                    reply(response(-16, 0, &[]));
                    continue;
                }
                wait = None;
            }
            reply(response(result, handle, &[]));
            continue;
        }
        if !active || handle != expected {
            reply(response(-9, 0, &[]));
            continue;
        }
        let socket = sockets.get_mut::<tcp::Socket>(client);
        let result = match op {
            CONNECT => {
                if socket.state() != tcp::State::Closed {
                    -16
                } else {
                    socket
                        .connect(network.context(), (LOCAL, PORT), 5678)
                        .map_err(|_| 47u8)?;
                    0
                }
            }
            SEND => {
                if length == 0 {
                    0
                } else if sent + length > 32 {
                    -28
                } else if socket.state() == tcp::State::SynSent {
                    -11
                } else if !socket.may_send() {
                    -107
                } else if !socket.can_send() {
                    -11
                } else {
                    let amount = socket.send_slice(&frame[8..8 + length]).map_err(|_| 48u8)?;
                    sent += amount;
                    amount as i32
                }
            }
            RECV => {
                if length == 0 {
                    0
                } else if socket.can_recv() {
                    let mut data = [0; 8];
                    let amount = socket.recv_slice(&mut data[..length]).map_err(|_| 49u8)?;
                    reply(response(amount as i32, handle, &data[..amount]));
                    continue;
                } else if socket.may_recv() || socket.state() == tcp::State::SynSent {
                    -11
                } else {
                    -107
                }
            }
            WAIT => {
                if wait.is_some() {
                    -16
                } else if value == 0 || value > 100 || next_ticket > 16 {
                    -22
                } else {
                    let ticket = 0xb100_0000 | next_ticket;
                    next_ticket += 1;
                    wait = Some(Wait {
                        ticket,
                        generation,
                        deadline: tick.checked_add(value).ok_or(50)?,
                        outcome: 0,
                    });
                    reply(response(0, ticket, &[]));
                    continue;
                }
            }
            CLOSE | REVOKE => {
                active = false;
                // Retire the generation before transport cleanup. Do not let
                // a pending deadline win after the revocation has committed.
                if let Some(w) = wait.as_mut()
                    && w.outcome == 0
                {
                    w.outcome = 3;
                }
                closing = true;
                if op == CLOSE && socket.state() == tcp::State::Established {
                    need_time_wait = true;
                    socket.close();
                } else {
                    socket.abort();
                    sockets.get_mut::<tcp::Socket>(server).abort();
                    need_time_wait = false;
                }
                0
            }
            _ => -38,
        };
        reply(response(result, handle, &[]));
    }
}
