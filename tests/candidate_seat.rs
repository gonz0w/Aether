// SPDX-License-Identifier: BSD-2-Clause
//! Bounded seat preflight for the separate drawing client. Full presentation
//! remains the X.Org client's pixel oracle. Input starts after one modeled
//! completed frame, so the client never allocates a device framebuffer.
use super::*;
use core::ffi::c_void;

#[repr(C)]
struct Producer {
    words: [u32; 6],
}
#[repr(C)]
struct Peer {
    producer: Producer,
    input: [u8; 263],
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

macro_rules! require {
    ($ok:expr, $code:expr) => {
        if !$ok {
            return Err($code);
        }
    };
}

struct Events {
    items: [(i32, i32, i32); 8],
    used: usize,
    overflow: bool,
}
impl Events {
    fn new() -> Self {
        Self {
            items: [(0, 0, 0); 8],
            used: 0,
            overflow: false,
        }
    }
}
extern "C" fn event(context: *mut c_void, kind: i32, a: i32, b: i32) {
    // SAFETY: events() lends this collector exclusively for one synchronous call.
    let out = unsafe { &mut *context.cast::<Events>() };
    if out.used < out.items.len() {
        out.items[out.used] = (kind, a, b);
        out.used += 1;
    } else {
        out.overflow = true;
    }
}
struct Connection {
    peer: Peer,
    request: [AtomicU32; 8],
    response: [AtomicU32; 80],
}
impl Connection {
    fn new(generation: u32) -> Result<Self, i32> {
        require!(
            unsafe { live_seat_peer_bytes() } == core::mem::size_of::<Peer>(),
            1
        );
        let mut out = Self {
            peer: Peer {
                producer: Producer { words: [0; 6] },
                input: [0; 263],
            },
            request: [const { AtomicU32::new(0) }; 8],
            response: [const { AtomicU32::new(0) }; 80],
        };
        out.request[1].store(generation, Release);
        require!(
            unsafe { live_seat_start(&mut out.peer, out.request.as_ptr()) } == 0,
            2
        );
        Ok(out)
    }
    fn events(&mut self, out: &mut Events) -> i32 {
        // SAFETY: all arrays have the producer ABI extents. The callback uses
        // only the exclusive collector, while peer state stays in this call.
        unsafe {
            live_seat_events(
                &mut self.peer,
                self.request.as_ptr(),
                self.response.as_ptr(),
                event,
                (out as *mut Events).cast(),
            )
        }
    }
    fn input_seat(&mut self, generation: u32) -> Seat {
        // One completed frame is a fixture precondition, never a claim that
        // this preflight presented pixels. Only unchanged sequence input paths
        // may use the deliberately short buffers in service().
        self.peer.producer.words[1] = 1;
        self.request[0].store(1, Release);
        self.response[0].store(1, Release);
        self.response[1].store(generation, Release);
        let mut seat = Seat::new(generation);
        seat.completed = 1;
        seat
    }
    fn service(&self, seat: &mut Seat, input: &[i64]) -> Result<(), u64> {
        let mut bytes = input.iter().copied();
        let pixels = [AtomicU32::new(0)];
        let mut guard = [0xdeadbeef];
        let result = seat.service(&self.request, &pixels, &self.response, &mut guard, || {
            bytes.next().unwrap_or(-11)
        });
        if guard != [0xdeadbeef] {
            return Err(99);
        }
        result
    }
}

fn check_frames() -> Result<(), i32> {
    for (fault, code) in [
        (0, 33),
        (1, 33),
        (2, 33),
        (3, 33),
        (4, 33),
        (5, 31),
        (6, 32),
    ] {
        let c = Connection::new(1)?;
        let mut seat = Seat::attach(1, &c.request, &c.response).map_err(|_| 3)?;
        require!(
            unsafe { live_seat_inject(c.request.as_ptr(), fault) } == 0,
            4
        );
        require!(c.service(&mut seat, &[]) == Err(code), 5);
        require!(
            c.response[0].load(Acquire) == 0 && c.response[2].load(Acquire) == 0,
            6
        );
    }
    let mut c = Connection::new(1)?;
    let mut seat = c.input_seat(1);
    require!(unsafe { live_seat_inject(c.request.as_ptr(), 7) } == 0, 7);
    require!(c.service(&mut seat, &[]) == Err(34), 8);
    require!(c.response[2].load(Acquire) == 0, 9);
    Ok(())
}

fn check_input() -> Result<(), i32> {
    let mut c = Connection::new(1)?;
    let mut seat = c.input_seat(1);
    require!(
        c.service(
            &mut seat,
            &[
                0x12a, 0x11e, 0x19e, 0x1aa, 0x228, 0x203, 0x2fc, 0x209, 0x200, 0x200, 0x208, 0x200,
                0x200
            ]
        ) == Ok(()),
        10
    );
    let mut out = Events::new();
    require!(
        c.events(&mut out) == 1 && !out.overflow && out.used == 7,
        11
    );
    require!(
        out.items[..7]
            == [
                (1, 50, 1),
                (1, 38, 1),
                (1, 38, 0),
                (1, 50, 0),
                (2, 3, 4),
                (3, 1, 1),
                (3, 1, 0)
            ],
        12
    );
    require!(c.request[7].load(Acquire) == 13, 13);
    require!(c.service(&mut seat, &[0x11e, 0x19e]) == Ok(()), 14);
    c.response[INPUT + 14].store(0x300, Relaxed);
    let mut rejected = Events::new();
    require!(
        c.events(&mut rejected) == -1 && rejected.used == 0 && c.request[7].load(Acquire) == 13,
        15
    );
    Ok(())
}

fn check_replacement() -> Result<(), i32> {
    let mut old = Connection::new(1)?;
    let mut seat = old.input_seat(1);
    require!(old.service(&mut seat, &[0x11e; 64]) == Ok(()), 16);
    require!(old.service(&mut seat, &[0x19e]) == Err(36), 17);
    require!(old.response[2].load(Acquire) == 64, 18);
    old.response[1].store(0, Release);
    let mut rejected = Events::new();
    require!(old.events(&mut rejected) == -1 && rejected.used == 0, 19);
    let mut next = Connection::new(2)?;
    require!(
        Seat::attach(2, &next.request, &old.response).err() == Some(31),
        20
    );
    let mut replacement = next.input_seat(2);
    require!(old.service(&mut replacement, &[]) == Err(31), 21);
    let mut fresh = Events::new();
    require!(next.events(&mut fresh) == 1 && fresh.used == 0, 22);
    require!(
        next.service(&mut replacement, &[0x11e, 0x19e]) == Ok(()),
        23
    );
    require!(
        next.events(&mut fresh) == 1
            && fresh.used == 2
            && fresh.items[..2] == [(1, 38, 1), (1, 38, 0)],
        24
    );
    require!(next.service(&mut replacement, &[-5]) == Err(35), 25);
    Ok(())
}

#[unsafe(no_mangle)]
pub extern "C" fn candidate_seat() -> i32 {
    match check_frames()
        .and_then(|()| check_input())
        .and_then(|()| check_replacement())
    {
        Ok(()) => 0,
        Err(code) => code,
    }
}
