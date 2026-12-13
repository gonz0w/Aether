// SPDX-License-Identifier: BSD-2-Clause
use super::*;
use smoltcp::iface::SocketStorage;
use smoltcp::phy::{RxToken, TxToken};
use smoltcp::socket::{tcp, udp};

const START: Instant = Instant::from_millis_const(0);
const SEED: u64 = 0xa37e;
const MESSAGE: &[u8] = b"Aether\0\xff";

#[test]
fn full_link_preserves_input_during_reply() {
    let mut network = Loopback::new(START, SEED);
    let link = &mut network.link;
    link.transmit(START).unwrap().consume(MTU, |b| b.fill(7));
    assert!(link.transmit(START).is_none());
    let (rx, tx) = link.receive(START).unwrap();
    rx.consume(|input| {
        tx.consume(1, |reply| reply[0] = 42);
        assert_eq!(input, [7; MTU]);
    });
    link.receive(START)
        .unwrap()
        .0
        .consume(|b| assert_eq!(b, [42]));
    assert!(link.receive(START).is_none());
}

#[test]
fn udp_backpressure_then_delivery_and_rebind() {
    let mut network = Loopback::new(START, SEED);
    let mut storage = [SocketStorage::EMPTY];
    let mut sockets = SocketSet::new(&mut storage[..]);
    let mut rx_meta = [udp::PacketMetadata::EMPTY];
    let mut tx_meta = [udp::PacketMetadata::EMPTY];
    let mut rx = [0; 32];
    let mut tx = [0; 32];
    let handle = sockets.add(udp::Socket::new(
        udp::PacketBuffer::new(&mut rx_meta[..], &mut rx[..]),
        udp::PacketBuffer::new(&mut tx_meta[..], &mut tx[..]),
    ));
    let endpoint = (LOCAL, 1234);
    for _ in 0..2 {
        let socket = sockets.get_mut::<udp::Socket>(handle);
        socket.bind(endpoint).unwrap();
        socket.send_slice(MESSAGE, endpoint).unwrap();
        assert_eq!(
            socket.send_slice(b"extra", endpoint),
            Err(udp::SendError::BufferFull)
        );
        network.step(START, &mut sockets);
        assert!(!sockets.get::<udp::Socket>(handle).can_recv());
        network.step(START, &mut sockets);
        let socket = sockets.get_mut::<udp::Socket>(handle);
        let (data, meta) = socket.recv().unwrap();
        assert_eq!(data, MESSAGE);
        assert_eq!(meta.endpoint, endpoint.into());
        assert!(!socket.can_recv());
        socket.close();
        assert!(!socket.is_open());
        assert!(network.link.queued.is_none());
    }
}

#[test]
fn tcp_handshake_data_and_orderly_close() {
    let mut network = Loopback::new(START, SEED);
    let mut storage = [SocketStorage::EMPTY, SocketStorage::EMPTY];
    let mut sockets = SocketSet::new(&mut storage[..]);
    let mut buffers = [[0; 256]; 4];
    let [a, b, c, d] = &mut buffers;
    let client = sockets.add(tcp::Socket::new(
        tcp::SocketBuffer::new(&mut a[..]),
        tcp::SocketBuffer::new(&mut b[..]),
    ));
    let server = sockets.add(tcp::Socket::new(
        tcp::SocketBuffer::new(&mut c[..]),
        tcp::SocketBuffer::new(&mut d[..]),
    ));
    sockets.get_mut::<tcp::Socket>(server).listen(1234).unwrap();
    sockets
        .get_mut::<tcp::Socket>(client)
        .connect(network.context(), (LOCAL, 1234), 5678)
        .unwrap();

    let mut sent = false;
    let mut saw_time_wait = false;
    let mut received = [0; MESSAGE.len()];
    let mut used = 0;
    // Include the provider's TIME-WAIT interval without sleeping on the host.
    for tick in 1..=160 {
        network.step(Instant::from_millis(tick * 100), &mut sockets);
        let sender = sockets.get_mut::<tcp::Socket>(client);
        if !sent && sender.can_send() {
            assert_eq!(sender.send_slice(MESSAGE).unwrap(), MESSAGE.len());
            sender.close();
            sent = true;
        }
        let listener = sockets.get_mut::<tcp::Socket>(server);
        if listener.can_recv() {
            assert!(used < received.len());
            used += listener.recv_slice(&mut received[used..]).unwrap();
        }
        if listener.state() == tcp::State::CloseWait {
            listener.close();
        }
        // is_open() is already false in TIME-WAIT. Keep driving the timer
        // until the connection really closes before considering reuse.
        saw_time_wait |= sockets.get::<tcp::Socket>(client).state() == tcp::State::TimeWait;
    }
    assert!(sent && saw_time_wait);
    assert_eq!(&received[..used], MESSAGE);
    for handle in [server, client] {
        assert_eq!(
            sockets.get::<tcp::Socket>(handle).state(),
            tcp::State::Closed
        );
    }
    assert!(network.link.queued.is_none());
}
