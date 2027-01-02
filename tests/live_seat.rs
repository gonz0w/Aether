// SPDX-License-Identifier: BSD-2-Clause
//! Host connection of the live producer helper to the unchanged seat service.
//! Stage this module alongside desktop.rs. Grant revocation remains a kernel
//! acceptance check; the arrays here represent the reviewed mapping extents.
use super::*;
use std::ffi::c_void;

#[repr(C)]
#[derive(Default)]
struct Producer {
    words: [u32; 6],
}
#[repr(C)]
struct Peer {
    producer: Producer,
    input: [u8; 263],
}
impl Default for Peer {
    fn default() -> Self {
        Self {
            producer: Producer::default(),
            input: [0; 263],
        }
    }
}
unsafe extern "C" {
    fn live_seat_peer_bytes() -> usize;
    fn live_seat_start(peer: *mut Peer, request: *const AtomicU32) -> i32;
    fn live_seat_publish(
        peer: *mut Peer,
        request: *const AtomicU32,
        pixels: *const AtomicU32,
        response: *const AtomicU32,
        image: *const u8,
        stride: usize,
    ) -> i32;
    fn live_seat_events(
        peer: *mut Peer,
        request: *const AtomicU32,
        response: *const AtomicU32,
        emit: extern "C" fn(*mut c_void, i32, i32, i32),
        context: *mut c_void,
    ) -> i32;
    fn live_seat_inject(request: *const AtomicU32, fault: i32) -> i32;
}

extern "C" fn event(context: *mut c_void, kind: i32, a: i32, b: i32) {
    // SAFETY: events() supplies its exclusively borrowed Vec for this call.
    unsafe { &mut *context.cast::<Vec<(i32, i32, i32)>>() }.push((kind, a, b));
}

struct Connection {
    peer: Peer,
    request: [AtomicU32; 8],
    response: [AtomicU32; 80],
    pixels: Vec<AtomicU32>,
    image: Vec<u32>,
    guarded: Vec<u32>,
}
impl Connection {
    fn new(generation: u32) -> Self {
        // The C peer layout is checked before it is passed across the FFI.
        assert_eq!(
            unsafe { live_seat_peer_bytes() },
            std::mem::size_of::<Peer>()
        );
        let mut out = Self {
            peer: Peer::default(),
            request: [const { AtomicU32::new(0) }; 8],
            response: [const { AtomicU32::new(0) }; 80],
            pixels: (0..scanout::PIXELS).map(|_| AtomicU32::new(0)).collect(),
            image: (0..scanout::PIXELS)
                .map(|i| 0xff000000 | i as u32)
                .collect(),
            guarded: vec![0xdeadbeef; scanout::SCREEN + 2],
        };
        out.request[1].store(generation, Release);
        assert_eq!(
            unsafe { live_seat_start(&mut out.peer, out.request.as_ptr()) },
            0
        );
        out
    }
    fn publish(&mut self) -> i32 {
        // SAFETY: Synchronous call with exclusive peer state, fixed atomic
        // extents and a live, aligned 320x240 source with a 1280-byte stride.
        unsafe {
            live_seat_publish(
                &mut self.peer,
                self.request.as_ptr(),
                self.pixels.as_ptr(),
                self.response.as_ptr(),
                self.image.as_ptr().cast(),
                1280,
            )
        }
    }
    fn events(&mut self) -> (i32, Vec<(i32, i32, i32)>) {
        let mut events = Vec::with_capacity(64);
        // SAFETY: event receives this exclusive vector only during the call.
        let status = unsafe {
            live_seat_events(
                &mut self.peer,
                self.request.as_ptr(),
                self.response.as_ptr(),
                event,
                (&mut events as *mut Vec<_>).cast(),
            )
        };
        (status, events)
    }
    fn serve(&mut self, seat: &mut Seat, input: &[i64]) -> Result<(), u64> {
        let mut bytes = input.iter().copied();
        seat.service(
            &self.request,
            &self.pixels,
            &self.response,
            &mut self.guarded[1..=scanout::SCREEN],
            || bytes.next().unwrap_or(-11),
        )
    }
    fn guards(&self) {
        assert_eq!(self.guarded[0], 0xdeadbeef);
        assert_eq!(self.guarded[scanout::SCREEN + 1], 0xdeadbeef);
    }
}

#[test]
fn pixels_repaint_and_busy_frame_keep_the_complete_device_in_bounds() {
    let mut c = Connection::new(1);
    assert_eq!(c.publish(), 1);
    c.image[0] = 0x123456;
    assert_eq!(c.publish(), 0);
    let mut seat = Seat::attach(1, &c.request, &c.response).unwrap();
    c.serve(&mut seat, &[]).unwrap();
    for (at, value) in c.guarded[1..=scanout::SCREEN].iter().copied().enumerate() {
        let (x, y) = (at % 800, at / 800);
        let expected = if (80..720).contains(&x) && (60..540).contains(&y) {
            ((y - 60) / 2 * 320 + (x - 80) / 2) as u32
        } else {
            0x211e19
        };
        assert_eq!(value, expected);
    }
    c.image[scanout::PIXELS - 1] = 0xab9876;
    assert_eq!(c.publish(), 1);
    c.serve(&mut seat, &[]).unwrap();
    assert_eq!(
        &c.guarded[1 + 60 * 800 + 80..1 + 60 * 800 + 82],
        &[0x123456; 2]
    );
    assert_eq!(
        &c.guarded[1 + 539 * 800 + 718..1 + 539 * 800 + 720],
        &[0xab9876; 2]
    );
    assert_eq!(c.response[0].load(Acquire), 2);
    c.guards();
}

#[test]
fn source_stride_and_mapping_extents_fail_before_buffer_access() {
    let mut c = Connection::new(1);
    for stride in [0, 1276, 1281, usize::MAX] {
        assert_eq!(
            unsafe {
                live_seat_publish(
                    &mut c.peer,
                    c.request.as_ptr(),
                    c.pixels.as_ptr(),
                    c.response.as_ptr(),
                    c.image.as_ptr().cast(),
                    stride,
                )
            },
            -1
        );
        assert_eq!(c.request[0].load(Acquire), 0);
        assert!(c.pixels.iter().all(|n| n.load(Relaxed) == 0));
    }
    assert_eq!(c.publish(), 1);
    let mut seat = Seat::attach(1, &c.request, &c.response).unwrap();
    assert_eq!(
        seat.service(
            &c.request,
            &c.pixels[1..],
            &c.response,
            &mut c.guarded[1..=scanout::SCREEN],
            || panic!("short pixels read input")
        ),
        Err(33)
    );
    assert_eq!(
        seat.service(
            &c.request,
            &c.pixels,
            &c.response,
            &mut c.guarded[1..scanout::SCREEN],
            || panic!("short screen read input")
        ),
        Err(33)
    );
    assert_eq!(c.response[0].load(Acquire), 0);
    assert!(c.guarded.iter().all(|&n| n == 0xdeadbeef));
}

#[test]
fn malformed_publications_stop_before_acknowledgment_or_input() {
    for (fault, expected) in [
        (0, 33),
        (1, 33),
        (2, 33),
        (3, 33),
        (4, 33),
        (5, 31),
        (6, 32),
    ] {
        let mut c = Connection::new(1);
        let mut seat = Seat::attach(1, &c.request, &c.response).unwrap();
        assert_eq!(unsafe { live_seat_inject(c.request.as_ptr(), 7) }, -1);
        assert_eq!(unsafe { live_seat_inject(c.request.as_ptr(), 8) }, -1);
        assert_eq!(unsafe { live_seat_inject(c.request.as_ptr(), fault) }, 0);
        assert_eq!(unsafe { live_seat_inject(c.request.as_ptr(), fault) }, -1);
        assert_eq!(
            seat.service(
                &c.request,
                &c.pixels,
                &c.response,
                &mut c.guarded[1..=scanout::SCREEN],
                || panic!("fault read input")
            ),
            Err(expected)
        );
        assert!(c.guarded.iter().all(|&n| n == 0xdeadbeef));
        assert_eq!(c.response[0].load(Acquire), 0);
        assert_eq!(c.response[2].load(Acquire), 0);
    }
    let mut c = Connection::new(1);
    assert_eq!(c.publish(), 1);
    let mut seat = Seat::attach(1, &c.request, &c.response).unwrap();
    c.serve(&mut seat, &[]).unwrap();
    let before = c.guarded.clone();
    assert_eq!(unsafe { live_seat_inject(c.request.as_ptr(), 7) }, 0);
    assert_eq!(
        seat.service(
            &c.request,
            &c.pixels,
            &c.response,
            &mut c.guarded[1..=scanout::SCREEN],
            || panic!("bad ack read input")
        ),
        Err(34)
    );
    assert_eq!(c.guarded, before);
    let header: Vec<_> = c.request.iter().map(|n| n.load(Relaxed)).collect();
    assert_eq!(unsafe { live_seat_inject(c.request.as_ptr(), 8) }, -1);
    assert_eq!(
        c.request
            .iter()
            .map(|n| n.load(Relaxed))
            .collect::<Vec<_>>(),
        header
    );
}

#[test]
fn decoded_keys_pointer_and_buttons_follow_the_live_ring_and_validate_batches() {
    let mut c = Connection::new(1);
    assert_eq!(c.publish(), 1);
    let mut seat = Seat::attach(1, &c.request, &c.response).unwrap();
    c.serve(
        &mut seat,
        &[
            0x12a, 0x11e, 0x19e, 0x1aa, 0x228, 0x203, 0x2fc, 0x209, 0x200, 0x200, 0x208, 0x200,
            0x200,
        ],
    )
    .unwrap();
    assert_eq!(
        c.events(),
        (
            1,
            vec![
                (1, 50, 1),
                (1, 38, 1),
                (1, 38, 0),
                (1, 50, 0),
                (2, 3, 4),
                (3, 1, 1),
                (3, 1, 0)
            ]
        )
    );
    assert_eq!(c.request[7].load(Acquire), 13);
    c.serve(&mut seat, &[]).unwrap();
    assert_eq!(c.events(), (1, vec![]));
    c.serve(&mut seat, &[0x11e, 0x19e]).unwrap();
    c.response[INPUT + 14].store(0x300, Relaxed);
    let consumed = c.request[7].load(Acquire);
    assert_eq!(c.events(), (-1, vec![]));
    assert_eq!(c.request[7].load(Acquire), consumed);
    c.guards();
}

#[test]
fn overflow_disconnect_and_generation_replacement_do_not_replay_input() {
    let mut c = Connection::new(1);
    assert_eq!(c.publish(), 1);
    let mut seat = Seat::attach(1, &c.request, &c.response).unwrap();
    c.serve(&mut seat, &[0x11e; 64]).unwrap();
    assert_eq!(c.response[2].load(Acquire), 64);
    assert_eq!(c.serve(&mut seat, &[0x19e]), Err(36));
    assert_eq!(c.response[2].load(Acquire), 64);
    // The service owner retires the session after a terminal fault. Revoking
    // the grant is tested by the kernel; here the peer sees the retired tag.
    c.response[1].store(0, Release);
    assert_eq!(c.events(), (-1, vec![]));
    assert_eq!(c.publish(), -1);

    let mut replacement = Connection::new(2);
    assert_eq!(
        Seat::attach(2, &replacement.request, &c.response).err(),
        Some(31)
    );
    assert_eq!(replacement.publish(), 1);
    let mut next = Seat::attach(2, &replacement.request, &replacement.response).unwrap();
    assert_eq!(
        next.service(
            &c.request,
            &c.pixels,
            &replacement.response,
            &mut replacement.guarded[1..=scanout::SCREEN],
            || panic!("old frame read input")
        ),
        Err(31)
    );
    assert_eq!(replacement.response[2].load(Acquire), 0);
    replacement.serve(&mut next, &[]).unwrap();
    assert_eq!(replacement.events(), (1, vec![]));
    replacement.serve(&mut next, &[0x11e, 0x19e]).unwrap();
    assert_eq!(replacement.events(), (1, vec![(1, 38, 1), (1, 38, 0)]));
    c.response[1].store(2, Release);
    assert_eq!(c.events(), (-1, vec![]));
    replacement.guards();
}

#[test]
fn input_failure_then_reuse_drops_partial_events_and_repaints_the_same_screen() {
    let mut c = Connection::new(1);
    c.image.fill(0x123456);
    assert_eq!(c.publish(), 1);
    let mut old = Seat::attach(1, &c.request, &c.response).unwrap();
    // Shift and button 1 down, two bytes of a movement packet, Ctrl pending.
    c.serve(&mut old, &[0x12a, 0x209, 0x200, 0x200, 0x208, 0x203, 0x11d])
        .unwrap();
    assert_eq!(c.events(), (1, vec![(1, 50, 1), (3, 1, 1)]));
    assert_eq!(c.request[7].load(Acquire), 6);
    assert_eq!(c.guarded[1 + 60 * 800 + 80], 0x123456);
    assert_eq!(c.serve(&mut old, &[-5]), Err(35));
    c.guards();

    // Model the kernel clearing shared pages. Keep the peer allocation and
    // the entire old framebuffer, including a conspicuous stale border pixel.
    for word in c.request.iter().chain(&c.response).chain(&c.pixels) {
        word.store(0, Relaxed);
    }
    c.guarded[1] = 0x123456;
    c.request[1].store(2, Release);
    // SAFETY: the old peer is no longer in use. The same exclusive peer and
    // eight-word request mapping remain live for this synchronous reset.
    assert_eq!(
        unsafe { live_seat_start(&mut c.peer, c.request.as_ptr()) },
        0
    );
    let mut next = Seat::attach(2, &c.request, &c.response).unwrap();
    c.image.fill(0xabcdef);
    assert_eq!(c.publish(), 1);
    c.serve(&mut next, &[]).unwrap();
    assert_eq!(c.events(), (1, vec![]));
    for (at, &value) in c.guarded[1..=scanout::SCREEN].iter().enumerate() {
        let inside = (80..720).contains(&(at % 800)) && (60..540).contains(&(at / 800));
        assert_eq!(value, if inside { 0xabcdef } else { 0x211e19 });
    }
    // A stray packet tail cannot complete the old motion. A bare ] must
    // reach X, and the same Shift and button presses must register again.
    c.serve(
        &mut next,
        &[0x200, 0x11b, 0x19b, 0x12a, 0x209, 0x200, 0x200],
    )
    .unwrap();
    assert!(!next.escape.take_request());
    assert_eq!(
        c.events(),
        (1, vec![(1, 35, 1), (1, 35, 0), (1, 50, 1), (3, 1, 1)])
    );
    c.serve(&mut next, &[0x11d, 0x11b]).unwrap();
    assert!(next.escape.take_request());
    assert!(!next.escape.take_request());
    assert_eq!(c.events(), (1, vec![]));
    c.guards();
}
