// SPDX-License-Identifier: BSD-2-Clause
//! Independent TCP listener for the private QEMU stream. No host IP sockets.
#![forbid(unsafe_code)]

use smoltcp::iface::{Config, Interface, SocketSet, SocketStorage};
use smoltcp::phy::{self, Device, DeviceCapabilities, Medium};
use smoltcp::socket::tcp::{Socket, SocketBuffer, State};
use smoltcp::time::Instant;
use smoltcp::wire::{HardwareAddress, IpAddress, IpCidr, IpProtocol, Ipv4Packet, TcpPacket};
use std::io::{Read, Write};
use std::time::Instant as Clock;

#[cfg(feature = "demo-link")]
#[path = "tcp_peer/datagrams.rs"]
mod datagrams;

const GUEST: IpAddress = IpAddress::v4(192, 0, 2, 1);
const PEER: IpAddress = IpAddress::v4(192, 0, 2, 2);
const ETH: [u8; 14] = [2, 0, 0, 0, 0, 1, 0x52, 0x54, 0, 0x12, 0x34, 0x56, 8, 0];
type Frame = [u8; 128];

struct Link<'a> {
    input: Option<&'a [u8]>,
    output: Option<Frame>,
}

struct Rx<'a>(&'a [u8]);
struct Tx<'a>(&'a mut Option<Frame>);

impl phy::RxToken for Rx<'_> {
    fn consume<R, F: FnOnce(&[u8]) -> R>(self, f: F) -> R {
        f(self.0)
    }
}

impl phy::TxToken for Tx<'_> {
    fn consume<R, F: FnOnce(&mut [u8]) -> R>(self, len: usize, f: F) -> R {
        let frame = self.0.insert([0; 128]);
        frame[..6].copy_from_slice(&ETH[6..12]);
        frame[6..12].copy_from_slice(&ETH[..6]);
        frame[12] = 8;
        f(&mut frame[14..14 + len])
    }
}

impl Device for Link<'_> {
    type RxToken<'a>
        = Rx<'a>
    where
        Self: 'a;
    type TxToken<'a>
        = Tx<'a>
    where
        Self: 'a;

    fn capabilities(&self) -> DeviceCapabilities {
        let mut caps = DeviceCapabilities::default();
        caps.medium = Medium::Ip;
        caps.max_transmission_unit = 114;
        caps.max_burst_size = Some(1);
        caps
    }

    fn receive(&mut self, _: Instant) -> Option<(Rx<'_>, Tx<'_>)> {
        Some((Rx(self.input.take()?), Tx(&mut self.output)))
    }

    fn transmit(&mut self, _: Instant) -> Option<Tx<'_>> {
        self.output.is_none().then_some(Tx(&mut self.output))
    }
}

// Run a real listener through FIN and final ACK, then require a reset of a
// second established connection. No reply is manufactured from a script.
fn serve(
    seed: u64,
    challenge: [u8; 24],
    #[cfg(feature = "demo-link")] udp_challenge: [u8; 18],
    #[cfg(feature = "filtered-link")] block_reset: bool,
    #[cfg(feature = "filtered-link")] live_port: Option<u16>,
    mut read: impl FnMut() -> Frame,
    mut write: impl FnMut(Frame),
) {
    let mut config = Config::new(HardwareAddress::Ip);
    config.random_seed = seed;
    let mut iface = Interface::new(
        config,
        &mut Link {
            input: None,
            output: None,
        },
        Instant::from_millis(0),
    );
    iface.update_ip_addrs(|ips| ips.push(IpCidr::new(PEER, 30)).unwrap());
    let mut storage = [SocketStorage::EMPTY];
    let mut sockets = SocketSet::new(&mut storage[..]);
    let (mut rx, mut tx) = ([0; 64], [0; 64]);
    let mut listener = Socket::new(
        SocketBuffer::new(&mut rx[..]),
        SocketBuffer::new(&mut tx[..]),
    );
    listener.set_ack_delay(None);
    listener.set_nagle_enabled(false);
    let handle = sockets.add(listener);
    let mut dropped = None;
    let mut retried = false;
    let mut sent = false;
    let mut used = 0;
    let mut first = None;
    let mut round_trip = None;
    let mut peak = 0;
    let mut frames = 0;
    #[cfg(feature = "filtered-link")]
    let mut replies = 0;
    #[cfg(feature = "filtered-link")]
    let mut next_sequence = None;
    #[cfg(feature = "filtered-link")]
    let mut next_ack = None;
    let start = Clock::now();
    #[cfg(not(feature = "filtered-link"))]
    let live_port: Option<u16> = None;
    #[cfg(feature = "filtered-link")]
    let live = live_port.is_some();
    for port in [live_port.unwrap_or(42000), 42002] {
        sockets
            .get_mut::<Socket>(handle)
            .listen((PEER, 42001))
            .unwrap();
        let mut connected = false;
        let mut closing = false;
        loop {
            frames += 1;
            assert!(frames <= 128);
            let frame = read();
            assert_eq!(frame[..14], ETH);
            let ip = Ipv4Packet::new_checked(&frame[14..]).unwrap();
            assert_eq!(ip.version(), 4);
            assert!(ip.verify_checksum() && !ip.more_frags() && ip.frag_offset() == 0);
            assert_eq!(ip.header_len(), 20);
            assert_eq!(ip.next_header(), IpProtocol::Tcp);
            assert_eq!(IpAddress::from(ip.src_addr()), GUEST);
            assert_eq!(IpAddress::from(ip.dst_addr()), PEER);
            let end = 14 + ip.total_len() as usize;
            assert!(frame[end..].iter().all(|&b| b == 0));
            let tcp = TcpPacket::new_checked(ip.payload()).unwrap();
            assert!(tcp.verify_checksum(&GUEST, &PEER));
            assert_eq!((tcp.src_port(), tcp.dst_port()), (port, 42001));
            if sockets.get::<Socket>(handle).state() == State::Listen {
                assert!(tcp.syn() && !tcp.ack());
                if port == 42000 || live_port.is_some() {
                    first = Some(Clock::now());
                }
            }
            #[cfg(feature = "filtered-link")]
            if live {
                assert_eq!(Some(port), live_port);
                assert!(!tcp.fin() && !tcp.rst());
                if let Some(sequence) = next_sequence {
                    assert!(!tcp.syn() && tcp.ack());
                    assert_eq!(tcp.seq_number(), sequence);
                    assert_eq!(Some(tcp.ack_number()), next_ack);
                } else {
                    assert!(tcp.syn() && !tcp.ack() && tcp.payload().is_empty());
                    next_sequence = Some(tcp.seq_number() + 1);
                }
                if used == 48 && !tcp.payload().is_empty() {
                    assert!(tcp.ack() && !tcp.syn() && retried && sent);
                    assert_eq!(tcp.payload(), b"pending!");
                    // SYN-ACK, two data ACKs, challenge with the third ACK,
                    // and three ACKs of the echoed challenge.
                    assert_eq!((frames, replies), (11, 7));
                    // Deliberately leave these bytes unacknowledged. Returning
                    // leaves any retry, reset or reconnect for the outer oracle.
                    eprintln!("FIREWALL TCP PASS tx=11 rx=7 echo=24 unacked=8");
                    return;
                }
            }
            if port == 42000 || live_port.is_some() {
                assert!(!tcp.rst());
                if !tcp.payload().is_empty() && !retried {
                    assert_eq!(tcp.payload(), &[0, 1, 2, 3, 4, 5, 6, 7]);
                    if let Some(seq) = dropped {
                        assert_eq!(tcp.seq_number(), seq);
                        retried = true;
                    } else {
                        dropped = Some(tcp.seq_number());
                        continue;
                    }
                }
            } else {
                assert!(tcp.payload().is_empty() && !tcp.fin());
            }
            #[cfg(feature = "filtered-link")]
            if live && !tcp.payload().is_empty() {
                next_sequence = Some(tcp.seq_number() + tcp.payload().len());
            }
            let now = Instant::from_millis(start.elapsed().as_millis() as i64);
            let mut link = Link {
                input: Some(&frame[14..end]),
                output: None,
            };
            #[cfg(not(feature = "filtered-link"))]
            let send = |output: Frame, write: &mut dyn FnMut(Frame)| write(output);
            #[cfg(feature = "filtered-link")]
            let mut send = |output: Frame, write: &mut dyn FnMut(Frame)| {
                replies += 1;
                if live {
                    let ip = Ipv4Packet::new_checked(&output[14..]).unwrap();
                    let packet = TcpPacket::new_checked(ip.payload()).unwrap();
                    if !packet.payload().is_empty() {
                        assert_eq!(packet.payload(), challenge);
                        assert_eq!(packet.ack_number(), next_sequence.unwrap());
                    }
                    next_ack = Some(
                        packet.seq_number()
                            + packet.payload().len()
                            + usize::from(packet.syn())
                            + usize::from(packet.fin()),
                    );
                }
                write(output);
            };
            iface.poll_maintenance(now);
            iface.poll_ingress_single(now, &mut link, &mut sockets);
            if let Some(output) = link.output.take() {
                send(output, &mut write);
            }
            let socket = sockets.get_mut::<Socket>(handle);
            if !connected && socket.state() == State::Established {
                connected = true;
                #[cfg(feature = "filtered-link")]
                if port == 42002 && block_reset {
                    // No more submissions are expected after this ACK.
                    assert!(tcp.ack() && !tcp.rst());
                    return;
                }
                if port == 42000 {
                    eprintln!("TCP handshake {} us", first.unwrap().elapsed().as_micros());
                    #[cfg(feature = "demo-link")]
                    {
                        assert!(tcp.payload().is_empty() && used == 0 && dropped.is_none());
                        datagrams::exchange(&mut read, &mut write, &udp_challenge);
                    }
                }
            }
            peak = peak.max(socket.recv_queue());
            if socket.can_recv() {
                assert!((port == 42000 || live_port.is_some()) && connected);
                let mut data = [0; 64];
                let n = socket.recv_slice(&mut data).unwrap();
                for &byte in &data[..n] {
                    assert!(used < 48);
                    assert_eq!(
                        byte,
                        if used < 24 {
                            used as u8
                        } else {
                            challenge[used - 24]
                        }
                    );
                    used += 1;
                }
                if used == 24 && !sent {
                    assert_eq!(socket.send_slice(&challenge).unwrap(), 24);
                    sent = true;
                }
                if used == 48 {
                    round_trip = Some(first.unwrap().elapsed());
                }
            }
            if socket.state() == State::CloseWait {
                assert!(port == 42000 && retried && sent && used == 48 && tcp.fin());
                socket.close();
                closing = true;
            }
            if socket.state() == State::Closed {
                assert!(connected && socket.remote_endpoint().is_none());
                if port == 42000 {
                    assert!(closing && tcp.ack());
                    eprintln!("TCP FIN acknowledged, 48 received, 24 sent, one loss recovered");
                } else {
                    assert!(tcp.rst());
                }
                break;
            }
            iface.poll_egress(now, &mut link, &mut sockets);
            if let Some(output) = link.output {
                send(output, &mut write);
            }
        }
    }
    eprintln!(
        "TCP established reset, guest TCP frames {frames}, peer RX peak {peak}, SYN to echo {} us",
        round_trip.unwrap().as_micros()
    );
}

fn main() {
    #[cfg(feature = "filtered-link")]
    let restart = std::env::args().nth(1).as_deref() == Some("--restart");
    exchange_peer(
        #[cfg(feature = "filtered-link")]
        42000,
    );
    #[cfg(feature = "filtered-link")]
    if restart {
        // Keep the very same input stream across loss. Even one trailing
        // old frame fails the new tuple and initial SYN checks.
        exchange_peer(42002);
        eprintln!("FIREWALL RESTART PASS ports=42000,42002");
    }
    eprintln!("TCP PEER PASS");
}

fn exchange_peer(#[cfg(feature = "filtered-link")] port: u16) {
    let mut random = [0; if cfg!(feature = "demo-link") { 50 } else { 32 }];
    std::fs::File::open("/dev/urandom")
        .unwrap()
        .read_exact(&mut random)
        .unwrap();
    let seed = u64::from_le_bytes(random[..8].try_into().unwrap());
    let challenge = random[8..32].try_into().unwrap();
    eprintln!("TCP challenge {:02x?}", &random[8..32]);
    let mut input = std::io::stdin().lock();
    let mut output = std::io::stdout().lock();
    serve(
        seed,
        challenge,
        #[cfg(feature = "demo-link")]
        random[32..].try_into().unwrap(),
        #[cfg(feature = "filtered-link")]
        false,
        #[cfg(feature = "filtered-link")]
        Some(port),
        || {
            let mut packet = [0; 132];
            input.read_exact(&mut packet).unwrap();
            assert_eq!(packet[..4], 128u32.to_be_bytes());
            packet[4..].try_into().unwrap()
        },
        |frame| {
            output.write_all(&128u32.to_be_bytes()).unwrap();
            output.write_all(&frame).unwrap();
            output.flush().unwrap();
        },
    );
}

// A synchronous rendezvous lets the guest's simulated clock advance through
// retransmission and TIME-WAIT without depending on host thread scheduling.
#[test]
fn exchange_over_copied_frames() {
    exchange(false);
}

#[cfg(feature = "filtered-link")]
#[test]
fn selective_blocks_over_copied_frames() {
    exchange(true);
}

#[cfg(test)]
fn exchange(changes: bool) {
    exchange_mode(changes, false);
}

#[cfg(feature = "filtered-link")]
#[test]
fn live_block_with_unacknowledged_bytes_over_copied_frames() {
    exchange_mode(true, true);
}

#[cfg(test)]
fn exchange_mode(changes: bool, live: bool) {
    #[cfg(not(feature = "filtered-link"))]
    assert!(!changes);
    use std::sync::mpsc::sync_channel;
    let (tx, input) = sync_channel(0);
    let (output, rx) = sync_channel(0);
    let peer = std::thread::spawn(move || {
        serve(
            421,
            [0xaf; 24],
            #[cfg(feature = "demo-link")]
            [0xb3; 18],
            #[cfg(feature = "filtered-link")]
            changes,
            #[cfg(feature = "filtered-link")]
            live.then_some(42000),
            || {
                output.send(None).unwrap();
                input.recv().unwrap()
            },
            |frame| output.send(Some(frame)).unwrap(),
        );
    });
    let mut tick = 0;
    let mut queue = std::collections::VecDeque::new();
    let mut connect = [0; 32];
    connect[0] = 1;
    connect[4..8].copy_from_slice(&[192, 0, 2, 2]);
    connect[8..10].copy_from_slice(&42001u16.to_le_bytes());
    queue.push_back((connect, 0));
    let op = |code, generation, len| {
        let mut record = [0; 32];
        record[..3].copy_from_slice(&[code, generation, len]);
        record
    };
    queue.push_back((op(5, 1, 0), 1));
    #[cfg(feature = "demo-link")]
    {
        let udp = |code, generation, len| {
            let mut req = op(code, generation, len);
            req[3] = 1;
            req
        };
        let mut bind = udp(1, 0, 0);
        bind[4..8].copy_from_slice(&[192, 0, 2, 1]);
        bind[8..10].copy_from_slice(&42000u16.to_le_bytes());
        queue.push_back((bind, 0));
        for (data, expected) in [(&b"\0udp\xff"[..], 18), (&[0xb3; 18][..], 3)] {
            let mut send = udp(2, 1, data.len() as u8);
            send[4..10].copy_from_slice(&connect[4..10]);
            send[10..10 + data.len()].copy_from_slice(data);
            queue.extend([
                (send, data.len() as i32),
                (udp(3, 1, 0), 0),
                (udp(5, 1, 18), expected),
            ]);
        }
        if changes {
            // Leave the last reply unread and queue another send. Both must
            // disappear before flush, even after the rules are restored.
            queue.pop_back();
            let mut pending = udp(2, 1, 0);
            pending[4..10].copy_from_slice(&connect[4..10]);
            queue.extend([
                (pending, 0),
                (udp(3, 1, 0), -9),
                (udp(5, 1, 18), -9),
                (bind, -9),
            ]);
        } else {
            queue.push_back((udp(7, 1, 0), 0));
        }
    }
    for part in 0..6 {
        if part == 3 {
            for _ in 0..3 {
                queue.push_back((op(4, 1, 8), 8));
            }
        }
        let mut write = op(3, 1, 8);
        for (i, b) in write[10..18].iter_mut().enumerate() {
            *b = if part < 3 { part * 8 + i as u8 } else { 0xaf };
        }
        queue.push_back((write, 8));
    }
    if live {
        let mut pending = op(3, 1, 8);
        pending[10..18].copy_from_slice(b"pending!");
        queue.extend([
            (pending, 8),
            (op(5, 1, 0), 1),
            (op(4, 1, 8), -9),
            (op(8, 0, 0), 0),
        ]);
    } else {
        queue.extend([
            (op(6, 1, 0), 0),
            (op(5, 1, 0), 3),
            (connect, 0),
            (op(5, 2, 0), 1),
            (op(7, 2, 0), 0),
            (op(8, 0, 0), 0),
        ]);
    }
    let queue = std::cell::RefCell::new(queue);
    let pending = std::cell::RefCell::new(std::collections::VecDeque::new());
    let mut full = false;
    assert_eq!(rx.recv().unwrap(), None);
    #[cfg(feature = "filtered-link")]
    use aether_network::firewall::state::{Instance, Revision};
    #[cfg(feature = "filtered-link")]
    use aether_network::tcp::filter::{Binding, Control, DEMO};
    #[cfg(feature = "filtered-link")]
    let binding = Binding {
        instance: Instance {
            service: 17,
            link: 2,
        },
        reader: 7,
    };
    #[cfg(feature = "filtered-link")]
    let mut change = |revision: Revision| {
        if !changes {
            return None;
        }
        let (req, expected) = *queue.borrow().front().unwrap();
        let rules: &[aether_network::firewall::Rule] =
            match (revision.number, req[3], req[0], expected) {
                (1, 1, 3, -9) => &DEMO[..3],  // remove UDP
                (2, 1, 5, -9) => &DEMO,       // rollback cannot resurrect it
                (3, 0, 4, -9) if live => &[], // suppress the unacknowledged retry
                (3, 0, 5, 3) => &DEMO[..3],   // preserve FIN and TIME-WAIT
                (4, 0, 8, 0) => &[],          // suppress the pending authorized reset
                _ => return None,
            };
        Some((revision, rules))
    };
    let result = aether_network::tcp::run(
        17,
        #[cfg(feature = "filtered-link")]
        Control {
            channels: None,
            binding,
            initial: &DEMO,
            update: Some(&mut change),
        },
        || {
            tick += 1;
            tick
        },
        || pending.borrow_mut().pop_front(),
        |frame| {
            tx.send(*frame).unwrap();
            while let Ok(Some(response)) = rx.recv() {
                pending.borrow_mut().push_back(response);
            }
        },
        || {
            let request = queue.borrow().front().unwrap().0;
            #[cfg(feature = "filtered-link")]
            let request = (binding, request);
            Some(request)
        },
        |reply| {
            let mut queue = queue.borrow_mut();
            let (req, expected) = *queue.front().unwrap();
            let result = i32::from_le_bytes(reply[..4].try_into().unwrap());
            #[cfg(feature = "demo-link")]
            if req[3] == 1 {
                assert_eq!(result, expected, "UDP request {req:?}");
                if result < 0 {
                    assert_eq!(reply[10..], [0; 22]);
                } else if req[0] == 5 {
                    match result {
                        18 => assert_eq!(reply[10..28], [0xb3; 18]),
                        3 => assert_eq!(reply[10..13], [254, 0, 127]),
                        _ => unreachable!(),
                    }
                }
                queue.pop_front();
                return;
            }
            if req[0] == 5 && (result == 0 || result == 2) {
                return;
            }
            if matches!(req[0], 3 | 4) && result == -11 {
                if req[0] == 3 {
                    full = true;
                }
                return;
            }
            assert_eq!(result, expected, "request {req:?}");
            if req[0] == 4 && result > 0 {
                assert_eq!(reply[10..18], [0xaf; 8]);
            }
            if req[0] == 8 {
                assert_eq!(reply[5..7], [8, 24]);
            }
            queue.pop_front();
        },
    );
    assert_eq!(result, Ok(()));
    assert!(full && queue.into_inner().is_empty());
    peer.join().unwrap();
}
