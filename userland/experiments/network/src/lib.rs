// SPDX-License-Identifier: BSD-2-Clause
//! Private IPv4 loopback experiment. No hardware, host sockets or allocator.
#![no_std]
#![forbid(unsafe_code)]

use smoltcp::iface::{Config, Context, Interface, SocketSet};
use smoltcp::phy::{self, Device, DeviceCapabilities, Medium};
use smoltcp::time::Instant;
use smoltcp::wire::{HardwareAddress, IpAddress, IpCidr};

pub mod client;
#[cfg(feature = "firewall")]
pub mod firewall;
#[cfg(feature = "ipv4-link")]
pub mod ipv4;
pub mod service;
#[cfg(feature = "tcp-link")]
pub mod tcp;
#[cfg(feature = "udp-link")]
pub mod udp;

const MTU: usize = 1500;
pub const LOCAL: IpAddress = IpAddress::v4(127, 0, 0, 1);

/// One owner supplies a fixed socket set, a monotonic clock and a per-boot seed.
pub struct Loopback {
    interface: Interface,
    link: Link,
}

impl Loopback {
    pub fn new(now: Instant, seed: u64) -> Self {
        let mut link = Link {
            frames: [[0; MTU]; 2],
            next: 0,
            queued: None,
        };
        let mut config = Config::new(HardwareAddress::Ip);
        config.random_seed = seed;
        let mut interface = Interface::new(config, &mut link, now);
        interface.update_ip_addrs(|addresses| {
            addresses
                .push(IpCidr::new(LOCAL, 8))
                .expect("one IPv4 address fits");
        });
        Self { interface, link }
    }

    pub fn context(&mut self) -> &mut Context {
        self.interface.context()
    }

    /// Service at most one incoming packet, including any immediate reply.
    /// Return to the caller even when another packet is ready.
    pub fn step(&mut self, now: Instant, sockets: &mut SocketSet<'_>) {
        self.interface.poll_maintenance(now);
        self.interface
            .poll_ingress_single(now, &mut self.link, sockets);
        self.interface.poll_egress(now, &mut self.link, sockets);
    }
}

// One queued packet. During receive, smoltcp can emit a reply while it
// still borrows the input. Give those tokens disjoint frames, then swap
// their roles by index. No buffer outlives the owner's exclusive borrow.
struct Link {
    frames: [[u8; MTU]; 2],
    next: usize,
    queued: Option<usize>,
}

struct Packet<'a>(&'a [u8]);
struct Writer<'a> {
    frame: &'a mut [u8; MTU],
    queued: &'a mut Option<usize>,
}

impl Device for Link {
    type RxToken<'a> = Packet<'a>;
    type TxToken<'a> = Writer<'a>;

    fn capabilities(&self) -> DeviceCapabilities {
        let mut caps = DeviceCapabilities::default();
        caps.medium = Medium::Ip;
        caps.max_transmission_unit = MTU;
        caps.max_burst_size = Some(1);
        caps
    }

    fn receive(&mut self, _: Instant) -> Option<(Packet<'_>, Writer<'_>)> {
        let len = self.queued.take()?;
        let [a, b] = &mut self.frames;
        let (input, frame) = if self.next == 0 { (a, b) } else { (b, a) };
        self.next ^= 1;
        Some((
            Packet(&input[..len]),
            Writer {
                frame,
                queued: &mut self.queued,
            },
        ))
    }

    fn transmit(&mut self, _: Instant) -> Option<Writer<'_>> {
        if self.queued.is_some() {
            return None;
        }
        Some(Writer {
            frame: &mut self.frames[self.next],
            queued: &mut self.queued,
        })
    }
}

impl phy::RxToken for Packet<'_> {
    fn consume<R, F: FnOnce(&[u8]) -> R>(self, consume: F) -> R {
        consume(self.0)
    }
}

impl phy::TxToken for Writer<'_> {
    fn consume<R, F: FnOnce(&mut [u8]) -> R>(self, len: usize, produce: F) -> R {
        // The pinned stack is the sole producer and respects the advertised MTU.
        let bytes = &mut self.frame[..len];
        bytes.fill(0);
        let result = produce(bytes);
        *self.queued = Some(len);
        result
    }
}

#[cfg(test)]
mod tests;
