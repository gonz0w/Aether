// SPDX-License-Identifier: BSD-2-Clause
//! One connect-only TCP owner over a pinned private Ethernet link.
use crate::ipv4::{LOCAL_IP, LOCAL_MAC, PEER_IP, PEER_MAC};
use smoltcp::iface::{Config, Interface, SocketSet, SocketStorage};
use smoltcp::phy::{self, ChecksumCapabilities, Device, DeviceCapabilities, Medium};
use smoltcp::socket::tcp::{Socket, SocketBuffer, State};
use smoltcp::time::{Duration, Instant};
use smoltcp::wire::{
    EthernetFrame, EthernetProtocol, HardwareAddress, IpAddress, IpCidr, IpProtocol, Ipv4Packet,
    Ipv4Repr, TcpPacket, TcpRepr,
};

#[cfg(feature = "filtered-link")]
pub mod control;
#[cfg(feature = "filtered-link")]
pub mod filter;
#[cfg(feature = "filtered-link")]
use crate::firewall::state::Protocol;
#[cfg(feature = "filtered-link")]
use crate::firewall::state::counters::Reason;
#[cfg(feature = "filtered-link")]
type Request = (filter::Binding, [u8; 32]);
#[cfg(not(feature = "filtered-link"))]
type Request = [u8; 32];

const FRAME: usize = 128;
const MTU: usize = FRAME - 14;
const PEER_PORT: u16 = 42001;
const LOCAL_PORTS: [u16; 2] = [42000, 42002];
const SESSION_TICKS: u64 = 2500;
const CLOSE_TICKS: u64 = 1300;
const STALLED_SAMPLES: u32 = 10_000_000;

// 200 clock/session bound, 201 connection timeout, 202 received reset,
// 203 invalid generated packet, 204 stack operation, 205 incomplete cleanup,
// 206 UDP owner failure, 207 invalid firewall setup or handoff.

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Phase {
    Idle,
    Open,
    Closing,
    Settled,
    Revoking,
    Revoked,
}

struct Session {
    #[cfg(feature = "filtered-link")]
    gate: filter::Gate,
    generation: u8,
    phase: Phase,
    tx_peak: u8,
    rx_peak: u8,
    saw_time_wait: bool,
    close_tick: u64,
}

#[cfg(feature = "demo-link")]
#[cfg_attr(feature = "filtered-link", derive(Clone, Copy))]
struct Demo {
    udp: Option<crate::udp::Socket>,
    bound: bool,
}

#[cfg(feature = "demo-link")]
impl Demo {
    fn new(now: u64) -> Self {
        Self {
            udp: Some(crate::udp::Socket::new(now)),
            bound: false,
        }
    }

    fn tick(&mut self, now: u64) -> Result<(), u8> {
        if self.bound {
            let mut status = [0; 32];
            status[..2].copy_from_slice(&[6, 1]);
            let response = self.udp.as_mut().ok_or(206u8)?.request(now, status).0;
            if i32::from_le_bytes(response[..4].try_into().unwrap()) != 0 {
                return Err(206);
            }
        }
        Ok(())
    }

    fn ingress(&mut self, now: u64, frame: &[u8; FRAME], established: bool) -> Result<bool, u8> {
        let udp_packet = frame[12..14] == [8, 6] || (frame[12..14] == [8, 0] && frame[23] == 17);
        if udp_packet
            && established
            && let Some(owner) = self.udp.as_mut()
        {
            // The existing UDP boundary accepts exactly sixty bytes. A wider
            // transport frame must have zero padding throughout its extension.
            let bytes = if frame[60..].iter().all(|b| *b == 0) {
                &frame[..60]
            } else {
                &[]
            };
            owner.ingress(now, bytes).map_err(|_| 206u8)?;
        }
        Ok(udp_packet)
    }

    fn request(
        &mut self,
        now: u64,
        mut request: [u8; 32],
        established: bool,
    ) -> Result<([u8; 32], Option<[u8; FRAME]>), u8> {
        let denied = |code: i32| {
            let mut response = [0; 32];
            response[..4].copy_from_slice(&code.to_le_bytes());
            (response, None)
        };
        if !established || request[0] == 8 {
            return Ok(denied(-13));
        }
        let Some(owner) = self.udp.as_mut() else {
            return Ok(denied(-9));
        };
        request[3] = 0;
        let (response, output) = owner.request(now, request);
        let result = i32::from_le_bytes(response[..4].try_into().unwrap());
        if matches!(result, -5 | -110) {
            return Err(206);
        }
        let output = output.map(|bytes| {
            let mut frame = [0; FRAME];
            frame[..60].copy_from_slice(&bytes);
            frame
        });
        if request[0] == 1 && result == 0 {
            self.bound = true;
        }
        if request[0] == 7 && result == 0 {
            // UDP has relinquished both queues. Retire its owner before the
            // longer TCP TIME-WAIT, so expired neighbor state cannot revive it.
            self.bound = false;
            self.udp = None;
        }
        Ok((response, output))
    }
}

impl Session {
    fn new(#[cfg(feature = "filtered-link")] gate: filter::Gate) -> Self {
        #[cfg(feature = "filtered-link")]
        let generation = u8::from(gate.restarted());
        #[cfg(not(feature = "filtered-link"))]
        let generation = 0;
        Self {
            #[cfg(feature = "filtered-link")]
            gate,
            generation,
            phase: Phase::Idle,
            tx_peak: 0,
            rx_peak: 0,
            saw_time_wait: false,
            close_tick: 0,
        }
    }

    fn port(&self) -> u16 {
        LOCAL_PORTS[self.generation.saturating_sub(1) as usize]
    }

    fn response(&self, result: i32, data: &[u8]) -> [u8; 32] {
        let mut response = [0; 32];
        response[..4].copy_from_slice(&result.to_le_bytes());
        response[4] = if matches!(self.phase, Phase::Idle | Phase::Revoking | Phase::Revoked) {
            0
        } else {
            self.generation
        };
        response[5] = self.tx_peak;
        response[6] = self.rx_peak;
        response[10..10 + data.len()].copy_from_slice(data);
        response
    }

    fn peaks(&mut self, socket: &Socket<'_>) {
        self.tx_peak = self.tx_peak.max(socket.send_queue() as u8);
        self.rx_peak = self.rx_peak.max(socket.recv_queue() as u8);
    }

    fn request(
        &mut self,
        request: [u8; 32],
        tick: u64,
        iface: &mut Interface,
        socket: &mut Socket<'_>,
    ) -> Result<([u8; 32], bool), u8> {
        let op = request[0];
        let generation = request[1];
        let len = request[2] as usize;
        let mut data = [0; 18];
        if request[3] != 0
            || request[28..].iter().any(|b| *b != 0)
            || (op != 3 && request[10..28].iter().any(|b| *b != 0))
            || (!matches!(op, 1 | 2) && request[4..10].iter().any(|b| *b != 0))
            || (!matches!(op, 3 | 4) && len != 0)
            || (matches!(op, 3 | 4) && !(1..=18).contains(&len))
            || (op == 3 && request[10 + len..28].iter().any(|b| *b != 0))
        {
            return Ok((self.response(-22, &[]), false));
        }
        if op == 2 {
            return Ok((self.response(-13, &[]), false));
        }
        if op == 8 {
            let result = if generation != 0 {
                -22
            } else if self.phase != Phase::Revoked {
                -16
            } else {
                0
            };
            return Ok((self.response(result, &[]), result == 0));
        }
        if op == 1 {
            let result = if generation != 0 {
                -22
            } else if request[4..8] != PEER_IP.octets()
                || u16::from_le_bytes([request[8], request[9]]) != PEER_PORT
            {
                -13
            } else if !matches!(self.phase, Phase::Idle | Phase::Settled | Phase::Revoked) {
                -16
            } else if self.generation == 2 {
                -28
            } else {
                #[cfg(feature = "filtered-link")]
                if !self
                    .gate
                    .open(tick, Protocol::Tcp, LOCAL_PORTS[self.generation as usize])
                {
                    return Ok((self.response(-13, &[]), false));
                }
                self.generation += 1;
                socket
                    .connect(
                        iface.context(),
                        (IpAddress::Ipv4(PEER_IP), PEER_PORT),
                        (IpAddress::Ipv4(LOCAL_IP), self.port()),
                    )
                    .map_err(|_| 204u8)?;
                socket.set_timeout(Some(Duration::from_secs(3)));
                self.phase = Phase::Open;
                self.saw_time_wait = false;
                0
            };
            return Ok((self.response(result, &[]), false));
        }
        if generation != self.generation
            || self.phase == Phase::Idle
            || (!matches!(self.phase, Phase::Open)
                && !(op == 5 && matches!(self.phase, Phase::Closing | Phase::Settled)))
        {
            return Ok((self.response(-9, &[]), false));
        }
        let result = match op {
            3 => {
                if socket.state() == State::SynSent || !socket.can_send() {
                    -11
                } else {
                    socket
                        .send_slice(&request[10..10 + len])
                        .map_err(|_| 204u8)? as i32
                }
            }
            4 => {
                if socket.can_recv() {
                    socket.recv_slice(&mut data[..len]).map_err(|_| 204u8)? as i32
                } else if socket.state() == State::SynSent || socket.may_recv() {
                    -11
                } else {
                    0
                }
            }
            5 => match self.phase {
                Phase::Closing => 2,
                Phase::Settled => 3,
                _ => {
                    if socket.state() == State::Established {
                        1
                    } else {
                        0
                    }
                }
            },
            6 => {
                if socket.state() != State::Established {
                    -11
                } else {
                    self.phase = Phase::Closing;
                    self.close_tick = tick;
                    socket.set_timeout(None); // TIME-WAIT owns its ten-second timer.
                    socket.close();
                    0
                }
            }
            7 => {
                if self.generation != 2 {
                    -13
                } else if socket.state() != State::Established {
                    -11
                } else {
                    self.phase = Phase::Revoking; // Invalidate before RST admission.
                    self.close_tick = tick;
                    socket.abort();
                    0
                }
            }
            _ => -38,
        };
        self.peaks(socket);
        Ok((
            self.response(
                result,
                if op == 4 && result > 0 {
                    &data[..result as usize]
                } else {
                    &[]
                },
            ),
            false,
        ))
    }
}

/// The caller yields in its synchronous callbacks. One iteration checks one
/// frame, performs finite stack polling and handles at most one client request.
/// In filtered builds the trusted adapter supplies the channel binding
/// separately from client bytes and returns only after each handoff settles.
pub fn run(
    seed: u64,
    #[cfg(feature = "filtered-link")] mut control: filter::Control<'_>,
    mut ticks: impl FnMut() -> u64,
    mut poll: impl FnMut() -> Option<[u8; FRAME]>,
    mut transmit: impl FnMut(&[u8; FRAME]),
    mut receive: impl FnMut() -> Option<Request>,
    mut reply: impl FnMut([u8; 32]),
) -> Result<(), u8> {
    let start = ticks();
    let mut previous = start;
    let mut stalled = 0u32;
    let mut device = Link::new();
    let mut config = Config::new(HardwareAddress::Ip);
    config.random_seed = seed;
    let mut iface = Interface::new(config, &mut device, Instant::from_millis(0));
    iface.update_ip_addrs(|ips| {
        ips.push(IpCidr::new(IpAddress::Ipv4(LOCAL_IP), 30))
            .unwrap();
    });
    let mut storage = [SocketStorage::EMPTY];
    let mut sockets = SocketSet::new(&mut storage[..]);
    let mut rx = [0; 64];
    let mut tx = [0; 8];
    let handle = sockets.add(Socket::new(
        SocketBuffer::new(&mut rx[..]),
        SocketBuffer::new(&mut tx[..]),
    ));
    sockets.get_mut::<Socket>(handle).set_nagle_enabled(false);
    sockets.get_mut::<Socket>(handle).set_ack_delay(None);
    let mut session = Session::new(
        #[cfg(feature = "filtered-link")]
        filter::Gate::new(start, &control)?,
    );
    #[cfg(feature = "demo-link")]
    let mut demo = Demo::new(start);
    loop {
        let tick = ticks();
        if tick < previous || tick.saturating_sub(start) >= SESSION_TICKS {
            return Err(200);
        }
        stalled = if tick == previous {
            stalled.saturating_add(1)
        } else {
            0
        };
        if stalled >= STALLED_SAMPLES {
            return Err(200);
        }
        previous = tick;
        #[cfg(feature = "filtered-link")]
        if session.gate.turn(tick, &mut control, &mut demo)? {
            // Abort marks Closed but would send RST on the next poll. Retire
            // the generation without polling it. A new connect on the other
            // port resets smoltcp's tuple, timers and both buffers first.
            session.phase = Phase::Revoked;
            sockets.get_mut::<Socket>(handle).abort();
            device = Link::new();
        }
        #[cfg(feature = "demo-link")]
        demo.tick(tick)?;
        let mut reset = false;
        let active = matches!(
            session.phase,
            Phase::Open | Phase::Closing | Phase::Revoking
        );
        #[cfg(feature = "filtered-link")]
        let poll_link = active || demo.bound;
        #[cfg(not(feature = "filtered-link"))]
        let poll_link = active;
        let incoming = if poll_link { poll() } else { None };
        #[cfg(feature = "filtered-link")]
        let tick = session.gate.after_wait(ticks(), &mut demo)?;
        let now = Instant::from_millis(((tick - start) * 10) as i64);
        if let Some(frame) = incoming {
            #[cfg(all(feature = "demo-link", not(feature = "filtered-link")))]
            demo.ingress(
                tick,
                &frame,
                session.generation == 1
                    && session.phase == Phase::Open
                    && sockets.get::<Socket>(handle).state() == State::Established,
            )?;
            #[cfg(feature = "filtered-link")]
            if frame[12..14] != [8, 0] || frame[23] != 6 {
                if session.gate.udp_reply(tick, &frame) {
                    if demo
                        .udp
                        .as_ref()
                        .is_some_and(crate::udp::Socket::receive_pending)
                    {
                        session.gate.count(Reason::Pressure);
                    }
                    demo.ingress(tick, &frame, true)?;
                }
            } else if !active {
                session.gate.count(Reason::Denied);
            }
            let validated = validate(&frame, true, session.port());
            #[cfg(feature = "filtered-link")]
            if active && frame[12..14] == [8, 0] && frame[23] == 6 && validated.is_none() {
                session.gate.count(Reason::Malformed);
            }
            if active && let Some(len) = validated {
                let packet = TcpPacket::new_unchecked(&frame[34..14 + len]);
                #[cfg(feature = "filtered-link")]
                let allowed = match sockets.get::<Socket>(handle).state() {
                    State::Closed => false,
                    State::SynSent => packet.ack() && (packet.syn() || packet.rst()),
                    _ => !packet.syn(),
                } && session.gate.tcp_reply(tick, session.port());
                #[cfg(not(feature = "filtered-link"))]
                let allowed = true;
                #[cfg(feature = "filtered-link")]
                if !allowed {
                    session.gate.count(Reason::Denied);
                }
                if allowed {
                    reset = packet.rst();
                    device.incoming[..len].copy_from_slice(&frame[14..14 + len]);
                    device.received = Some(len);
                }
            }
        }
        if active {
            iface.poll_maintenance(now);
            iface.poll_ingress_single(now, &mut device, &mut sockets);
            iface.poll_egress(now, &mut device, &mut sockets);
            if let Some(len) = device.queued.take() {
                let mut frame = [0; FRAME];
                let mut ether = EthernetFrame::new_unchecked(&mut frame);
                ether.set_src_addr(LOCAL_MAC);
                ether.set_dst_addr(PEER_MAC);
                ether.set_ethertype(EthernetProtocol::Ipv4);
                frame[14..14 + len].copy_from_slice(&device.outgoing[..len]);
                if validate(&frame, false, session.port()) != Some(len) {
                    return Err(203);
                }
                #[cfg(feature = "filtered-link")]
                session
                    .gate
                    .submit(tick, Some(session.port()), &frame, &mut transmit)?;
                #[cfg(not(feature = "filtered-link"))]
                transmit(&frame);
                device.outgoing.fill(0);
            }
            let socket = sockets.get::<Socket>(handle);
            session.peaks(socket);
            session.saw_time_wait |= socket.state() == State::TimeWait;
            let clean = socket.state() == State::Closed
                && socket.remote_endpoint().is_none()
                && socket.local_endpoint().is_none()
                && device.queued.is_none()
                && device.received.is_none();
            if session.phase == Phase::Open && socket.state() == State::Closed {
                return Err(if reset { 202 } else { 201 });
            }
            if session.phase == Phase::Closing && clean {
                if !session.saw_time_wait {
                    return Err(205);
                }
                session.phase = Phase::Settled;
            }
            if session.phase == Phase::Revoking && clean {
                session.phase = Phase::Revoked;
            }
            #[cfg(feature = "filtered-link")]
            if matches!(session.phase, Phase::Settled | Phase::Revoked) {
                session.gate.close(Protocol::Tcp)?;
            }
            if matches!(session.phase, Phase::Closing | Phase::Revoking)
                && tick - session.close_tick >= CLOSE_TICKS
            {
                return Err(205);
            }
        }
        let Some(request) = receive() else {
            continue;
        };
        #[cfg(feature = "filtered-link")]
        let (caller, request) = request;
        #[cfg(feature = "filtered-link")]
        let tick = session.gate.after_wait(ticks(), &mut demo)?;
        #[cfg(feature = "filtered-link")]
        let needs_handle = if request[3] == 1 {
            demo.bound
        } else {
            matches!(
                session.phase,
                Phase::Open | Phase::Closing | Phase::Revoking
            )
        };
        #[cfg(feature = "filtered-link")]
        if !session
            .gate
            .authenticate(tick, caller, request[3], needs_handle)
        {
            session.gate.count(Reason::Denied);
            let mut denied = [0; 32];
            denied[..4].copy_from_slice(&(-13i32).to_le_bytes());
            reply(denied);
            continue;
        }
        #[cfg(feature = "demo-link")]
        {
            if request[3] == 1 {
                let established = session.generation == 1
                    && session.phase == Phase::Open
                    && sockets.get::<Socket>(handle).state() == State::Established;
                #[cfg(feature = "filtered-link")]
                let (response, output) =
                    session
                        .gate
                        .datagram(tick, &mut demo, request, established)?;
                #[cfg(not(feature = "filtered-link"))]
                let (response, output) = demo.request(tick, request, established)?;
                if let Some(output) = output {
                    #[cfg(feature = "filtered-link")]
                    session.gate.submit(tick, None, &output, &mut transmit)?;
                    #[cfg(not(feature = "filtered-link"))]
                    transmit(&output);
                }
                #[cfg(feature = "filtered-link")]
                session.gate.socket_result(&request, &response);
                reply(response);
                continue;
            }
            if request[3] == 0 && matches!(request[0], 6 | 8) && demo.bound {
                #[cfg(feature = "filtered-link")]
                session.gate.count(Reason::Pressure);
                reply(session.response(-16, &[]));
                continue;
            }
        }
        let (response, stop) =
            session.request(request, tick, &mut iface, sockets.get_mut::<Socket>(handle))?;
        #[cfg(feature = "filtered-link")]
        session.gate.socket_result(&request, &response);
        reply(response);
        if stop {
            return Ok(());
        }
    }
}

/// Default deny applies before stack ingress and before every driver handoff,
/// including retransmissions, acknowledgments, FIN and reset packets.
fn validate(bytes: &[u8; FRAME], incoming: bool, local_port: u16) -> Option<usize> {
    let frame = EthernetFrame::new_checked(bytes).ok()?;
    let (source_mac, source_ip, source_port, target_mac, target_ip, target_port) = if incoming {
        (
            PEER_MAC, PEER_IP, PEER_PORT, LOCAL_MAC, LOCAL_IP, local_port,
        )
    } else {
        (
            LOCAL_MAC, LOCAL_IP, local_port, PEER_MAC, PEER_IP, PEER_PORT,
        )
    };
    if frame.src_addr() != source_mac
        || frame.dst_addr() != target_mac
        || frame.ethertype() != EthernetProtocol::Ipv4
    {
        return None;
    }
    let ip = Ipv4Packet::new_checked(frame.payload()).ok()?;
    let caps = ChecksumCapabilities::default();
    let repr = Ipv4Repr::parse(&ip, &caps).ok()?;
    let len = ip.total_len() as usize;
    if !(40..=MTU).contains(&len)
        || ip.header_len() != 20
        || bytes[14..16] != [0x45, 0]
        || bytes[18..22] != [0, 0, 0x40, 0]
        || repr.src_addr != source_ip
        || repr.dst_addr != target_ip
        || repr.next_header != IpProtocol::Tcp
        || repr.hop_limit != 64
        || bytes[14 + len..].iter().any(|b| *b != 0)
    {
        return None;
    }
    let packet = TcpPacket::new_checked(ip.payload()).ok()?;
    let repr = TcpRepr::parse(
        &packet,
        &IpAddress::Ipv4(source_ip),
        &IpAddress::Ipv4(target_ip),
        &caps,
    )
    .ok()?;
    if repr.src_port != source_port
        || repr.dst_port != target_port
        || bytes[46] & 15 != 0
        || bytes[47] & 0xe0 != 0
        || (packet.syn() && (packet.fin() || packet.rst()))
        || (packet.fin() && packet.rst())
        || (!packet.syn() && !packet.rst() && !packet.ack())
    {
        return None;
    }
    Some(len)
}

struct Link {
    incoming: [u8; MTU],
    outgoing: [u8; MTU],
    received: Option<usize>,
    queued: Option<usize>,
}

impl Link {
    fn new() -> Self {
        Self {
            incoming: [0; MTU],
            outgoing: [0; MTU],
            received: None,
            queued: None,
        }
    }
}

struct Reader<'a>(&'a [u8]);
struct Writer<'a> {
    bytes: &'a mut [u8; MTU],
    queued: &'a mut Option<usize>,
}

impl Device for Link {
    type RxToken<'a> = Reader<'a>;
    type TxToken<'a> = Writer<'a>;
    fn capabilities(&self) -> DeviceCapabilities {
        let mut caps = DeviceCapabilities::default();
        caps.medium = Medium::Ip;
        caps.max_transmission_unit = MTU;
        caps.max_burst_size = Some(1);
        caps
    }
    fn receive(&mut self, _: Instant) -> Option<(Reader<'_>, Writer<'_>)> {
        if self.queued.is_some() {
            return None;
        }
        let len = self.received.take()?;
        Some((
            Reader(&self.incoming[..len]),
            Writer {
                bytes: &mut self.outgoing,
                queued: &mut self.queued,
            },
        ))
    }
    fn transmit(&mut self, _: Instant) -> Option<Writer<'_>> {
        if self.queued.is_some() {
            return None;
        }
        Some(Writer {
            bytes: &mut self.outgoing,
            queued: &mut self.queued,
        })
    }
}

impl phy::RxToken for Reader<'_> {
    fn consume<R, F: FnOnce(&[u8]) -> R>(self, consume: F) -> R {
        consume(self.0)
    }
}

impl phy::TxToken for Writer<'_> {
    fn consume<R, F: FnOnce(&mut [u8]) -> R>(self, len: usize, produce: F) -> R {
        // The pinned provider respects the advertised MTU. Rust bounds checks
        // terminate this owner if that provider contract is violated.
        self.bytes.fill(0);
        let result = produce(&mut self.bytes[..len]);
        *self.queued = Some(len);
        result
    }
}

#[cfg(test)]
mod tests;
