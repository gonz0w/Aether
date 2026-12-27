// SPDX-License-Identifier: BSD-2-Clause
//! Separate desktop display entry. The earlier M4 display uses a different grant ABI.
#![cfg_attr(not(test), no_std)]
#![cfg_attr(not(test), no_main)]

mod scanout;
#[cfg(native_interactive)]
mod escape;
use core::sync::atomic::{
    AtomicU32,
    Ordering::{Acquire, Relaxed, Release},
};

const RING: u32 = 64;
const INPUT: usize = 16;

struct Seat {
    generation: u32,
    completed: u32,
    produced: u32,
    consumed: u32,
    #[cfg(native_interactive)]
    escape: escape::Escape,
}

impl Seat {
    fn generation(token: u64) -> Result<u32, u64> {
        let epoch = token ^ 0xd001_0000_0000_0000;
        if !(1..=8).contains(&epoch) {
            return Err(30);
        }
        Ok(epoch as u32)
    }

    fn attach(generation: u32, request: &[AtomicU32], reply: &[AtomicU32]) -> Result<Self, u64> {
        if !(1..=8).contains(&generation) {
            return Err(30);
        }
        if request[1].load(Acquire) != generation
            || reply.iter().any(|word| word.load(Relaxed) != 0)
        {
            return Err(31);
        }
        reply[1].store(generation, Release);
        Ok(Self::new(generation))
    }

    fn new(generation: u32) -> Self {
        Self {
            generation,
            completed: 0,
            produced: 0,
            consumed: 0,
            #[cfg(native_interactive)]
            escape: escape::Escape::default(),
        }
    }

    fn service(
        &mut self,
        request: &[AtomicU32],
        pixels: &[AtomicU32],
        reply: &[AtomicU32],
        fb: &mut [u32],
        mut read: impl FnMut() -> i64,
    ) -> Result<(), u64> {
        let sequence = request[0].load(Acquire);
        if sequence == 0 && self.completed == 0 {
            return Ok(());
        }
        if request[1].load(Relaxed) != self.generation {
            return Err(31);
        }
        if sequence != self.completed {
            if self.completed.checked_add(1) != Some(sequence) {
                return Err(32);
            }
            let layout = core::array::from_fn(|index| request[index + 2].load(Relaxed));
            scanout::present(layout, pixels, fb, self.completed == 0).map_err(|_| 33u64)?;
            self.completed = sequence;
            reply[0].store(sequence, Release);
        }

        // Only the service can publish input. Bad acknowledgments, hardware
        // errors or lost bytes terminate the seat instead of replaying a
        // partial packet or leaving a key down across a session boundary.
        let consumed = request[7].load(Acquire);
        if consumed < self.consumed || consumed > self.produced {
            return Err(34);
        }
        self.consumed = consumed;
        for _ in 0..RING {
            let raw = read();
            if raw == -11 {
                break;
            }
            if !(0x100..=0x2ff).contains(&raw) {
                return Err(35);
            }
            #[cfg(native_interactive)]
            {
                let batch = self.escape.filter(raw as u32);
                for &byte in &batch.bytes[..batch.count] {
                    if self.produced - consumed >= RING || self.produced == u32::MAX {
                        return Err(36);
                    }
                    reply[INPUT + (self.produced % RING) as usize].store(byte, Relaxed);
                    self.produced += 1;
                    reply[2].store(self.produced, Release);
                }
            }
            #[cfg(not(native_interactive))]
            {
                if self.produced - consumed >= RING || self.produced == u32::MAX {
                    return Err(36);
                }
                reply[INPUT + (self.produced % RING) as usize].store(raw as u32, Relaxed);
                self.produced += 1;
                reply[2].store(self.produced, Release);
            }
        }
        Ok(())
    }
}

#[cfg(not(test))]
mod native {
    use super::*;
    use core::arch::{asm, global_asm};

    global_asm!(
        ".section .text.entry,\"ax\"",
        ".global _start",
        "_start:",
        "and rsp, -16",
        "mov rdi, r13",
        "call display_main",
        "ud2"
    );

    fn call(op: u64, arg: u64) -> i64 {
        let result;
        // Scalar ABI17 requests. No address or slice crosses this boundary.
        unsafe {
            asm!("int 0x81", inlateout("rax") op => result, in("rdi") arg,
                 in("rsi") 0u64, inlateout("rdx") 0u64 => _, in("r10") 0u64,
                 lateout("rcx") _, inlateout("r8") 0u64 => _, in("r9") 0u64,
                 options(nostack));
        }
        result
    }

    fn exit(code: u64) -> ! {
        call(0x1003c, code);
        unsafe { asm!("ud2", options(noreturn)) }
    }

    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo) -> ! {
        exit(39)
    }

    #[unsafe(no_mangle)]
    extern "C" fn display_main(token: u64) -> ! {
        let generation = Seat::generation(token).unwrap_or_else(|code| exit(code));
        // SAFETY: Only the display role receives this checked framebuffer
        // and the reply page writable. The producer maps the first 76 pages
        // writable. Both views are page-aligned and NX. Peer teardown parks
        // this task before revoking either mapping. The views never overlap.
        let (request, pixels, reply, fb) = unsafe {
            use core::slice::{from_raw_parts, from_raw_parts_mut};
            (
                from_raw_parts(0x02200000 as *const AtomicU32, 8),
                from_raw_parts(0x02201000 as *const AtomicU32, scanout::PIXELS),
                from_raw_parts(0x0224c000 as *const AtomicU32, INPUT + RING as usize),
                from_raw_parts_mut(0x02000000 as *mut u32, scanout::SCREEN),
            )
        };
        let mut seat = Seat::attach(generation, request, reply).unwrap_or_else(|code| exit(code));
        loop {
            if let Err(code) = seat.service(request, pixels, reply, fb, || call(0x28016, token)) {
                exit(code);
            }
            #[cfg(native_interactive)]
            if seat.escape.take_request() {
                if call(0x2801e, 0) != 0 {
                    exit(38);
                }
            }
            if call(0x1fffe, 0) != 0 {
                exit(37);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn device_token_requires_the_complete_display_tag_and_a_live_epoch() {
        for epoch in 1..=8 {
            assert_eq!(
                Seat::generation(0xd001_0000_0000_0000 | epoch),
                Ok(epoch as u32)
            );
        }
        for invalid in [
            0,
            1,
            0xd001_0000_0000_0000,
            0xd001_0000_0000_0009,
            0xd001_0001_0000_0001,
        ] {
            assert_eq!(Seat::generation(invalid), Err(30));
        }
    }

    #[test]
    fn seat_presents_once_and_forwards_tagged_keyboard_and_mouse_in_order() {
        let mut seat = Seat::new(1);
        let header = [0, 1, 320, 240, 1280, scanout::XRGB8888, 307200, 0].map(AtomicU32::new);
        let pixels: Vec<_> = (0..scanout::PIXELS).map(|_| AtomicU32::new(7)).collect();
        let reply = [const { AtomicU32::new(0) }; 80];
        let mut fb = vec![0; scanout::SCREEN];
        seat.service(&header, &pixels, &reply, &mut fb, || panic!())
            .unwrap();
        header[0].store(1, Release);
        let bytes = [0x11e, 0x19e, 0x209, 0x201, 0x200];
        let mut input = bytes.into_iter();
        seat.service(&header, &pixels, &reply, &mut fb, || {
            input.next().unwrap_or(-11)
        })
        .unwrap();
        assert_eq!(reply[0].load(Acquire), 1);
        assert_eq!(reply[2].load(Acquire), 5);
        for (i, byte) in bytes.into_iter().enumerate() {
            assert_eq!(reply[INPUT + i].load(Relaxed), byte as u32);
        }
        pixels[0].store(9, Relaxed);
        header[7].store(5, Release);
        seat.service(&header, &pixels, &reply, &mut fb, || -11)
            .unwrap();
        assert_eq!(fb[60 * 800 + 80], 7);
        header[0].store(2, Release);
        seat.service(&header, &pixels, &reply, &mut fb, || -11)
            .unwrap();
        assert_eq!(fb[60 * 800 + 80], 9);
        assert_eq!(reply[0].load(Acquire), 2);
    }

    #[test]
    fn every_admission_needs_a_clean_ring_and_current_frame_generation() {
        let request = [const { AtomicU32::new(0) }; 8];
        for generation in 1..=8 {
            let reply = [const { AtomicU32::new(0) }; 80];
            request[1].store(generation, Release);
            for index in [0, 1, 2, INPUT, INPUT + 63] {
                reply[index].store(1, Relaxed);
                assert_eq!(Seat::attach(generation, &request, &reply).err(), Some(31));
                reply[index].store(0, Relaxed);
            }
            let mut seat = Seat::attach(generation, &request, &reply).unwrap();
            assert_eq!(reply[1].load(Acquire), generation);
            request[0].store(1, Release);
            for other in (0..=9).filter(|&n| n != generation) {
                request[1].store(other, Release);
                assert_eq!(
                    seat.service(&request, &[], &reply, &mut [], || panic!()),
                    Err(31)
                );
                assert_eq!(reply[2].load(Acquire), 0);
            }
        }
        for invalid in [0, 9, u32::MAX] {
            assert_eq!(Seat::attach(invalid, &[], &[]).err(), Some(30));
        }
    }

    #[test]
    fn new_session_rejects_retired_frames_before_reading_input() {
        let mut seat = Seat::new(2);
        let request = [1, 1, 320, 240, 1280, scanout::XRGB8888, 307200, 0].map(AtomicU32::new);
        let reply = [const { AtomicU32::new(0) }; 80];
        let pixels: Vec<_> = (0..scanout::PIXELS).map(|_| AtomicU32::new(7)).collect();
        let mut fb = vec![42; scanout::SCREEN];
        assert_eq!(
            seat.service(&request, &pixels, &reply, &mut fb, || panic!()),
            Err(31)
        );
        assert_eq!(fb[0], 42);
        request[1].store(2, Release);
        seat.service(&request, &pixels, &reply, &mut fb, || -11)
            .unwrap();
        assert_eq!(reply[0].load(Acquire), 1);
        assert_eq!(reply[2].load(Acquire), 0);
        assert_eq!(fb[60 * 800 + 80], 7);
    }

    #[cfg(native_interactive)]
    #[test]
    fn escape_bypasses_a_full_input_ring_and_never_publishes_chord_bytes() {
        let mut seat = Seat::new(1);
        seat.completed = 1;
        seat.produced = RING;
        let request = [1, 1, 320, 240, 1280, scanout::XRGB8888, 307200, 0].map(AtomicU32::new);
        let reply = [const { AtomicU32::new(0) }; 80];
        let mut raw = [0x11d, 0x11b, 0x19b, 0x19d, -11].into_iter();
        seat.service(&request, &[], &reply, &mut [], || raw.next().unwrap()).unwrap();
        assert_eq!(seat.produced, RING);
        assert_eq!(reply[2].load(Acquire), 0);
        assert!(seat.escape.take_request());
        assert!(!seat.escape.take_request());
    }

    #[test]
    fn refuse_stale_generation_skipped_frame_bad_ack_and_overflow() {
        let mut seat = Seat::new(1);
        let request = [const { AtomicU32::new(0) }; 8];
        let reply = [const { AtomicU32::new(0) }; 80];
        request[0].store(1, Release);
        assert_eq!(
            seat.service(&request, &[], &reply, &mut [], || panic!()),
            Err(31)
        );
        request[1].store(1, Relaxed);
        request[0].store(2, Release);
        assert_eq!(
            seat.service(&request, &[], &reply, &mut [], || panic!()),
            Err(32)
        );
        request[0].store(1, Release);
        assert_eq!(
            seat.service(&request, &[], &reply, &mut [], || panic!()),
            Err(33)
        );
        assert_eq!(reply[0].load(Relaxed), 0);
        seat.completed = 1;
        request[7].store(1, Release);
        assert_eq!(
            seat.service(&request, &[], &reply, &mut [], || panic!()),
            Err(34)
        );
        request[7].store(0, Release);
        assert_eq!(seat.service(&request, &[], &reply, &mut [], || -5), Err(35));
        seat.service(&request, &[], &reply, &mut [], || 0x11e)
            .unwrap();
        assert_eq!(
            seat.service(&request, &[], &reply, &mut [], || 0x19e),
            Err(36)
        );
        assert_eq!(reply[INPUT].load(Relaxed), 0x11e);
        request[7].store(1, Release);
        let mut next = [0x19e, -11].into_iter();
        seat.service(&request, &[], &reply, &mut [], || next.next().unwrap())
            .unwrap();
        assert_eq!(reply[INPUT].load(Relaxed), 0x19e);
        request[7].store(0, Release);
        assert_eq!(
            seat.service(&request, &[], &reply, &mut [], || panic!()),
            Err(34)
        );
    }
}

#[cfg(all(test, x11_peer))]
#[test]
fn x11_roundtrip() {
    unsafe extern "C" {
        fn seat_exchange(
            header: *const AtomicU32,
            pixels: *const AtomicU32,
            reply: *const AtomicU32,
            color: u32,
        ) -> i32;
    }
    let header = [const { AtomicU32::new(0) }; 8];
    header[1].store(2, Release);
    let pixels: Vec<_> = (0..scanout::PIXELS).map(|_| AtomicU32::new(0)).collect();
    let reply = [const { AtomicU32::new(0) }; 80];
    let mut screen = vec![0; scanout::SCREEN];
    let exchange = |color| {
        // SAFETY: The peer only accesses these three arrays of aligned atomic
        // words, synchronously and within the 8, 76800 and 80 word extents.
        unsafe { seat_exchange(header.as_ptr(), pixels.as_ptr(), reply.as_ptr(), color) }
    };
    assert_eq!(exchange(0xff123456), 1);
    assert_eq!(exchange(7), 0);
    let mut seat = Seat::attach(2, &header, &reply).unwrap();
    let mut raw = [0x11e, 0x19e, 0x228, 0x203, 0x2fc].into_iter();
    seat.service(&header, &pixels, &reply, &mut screen, || {
        raw.next().unwrap_or(-11)
    })
    .unwrap();
    assert_eq!(screen[539 * 800 + 719], 0x123456);
    assert_eq!(exchange(8), 31); // Three decoded events and one new frame.
    assert_eq!(header[7].load(Acquire), 5);
    seat.service(&header, &pixels, &reply, &mut screen, || -11)
        .unwrap();
    assert_eq!(screen[539 * 800 + 719], 8);
    reply[1].store(1, Release);
    assert_eq!(exchange(9), -1);
    assert_eq!(header[0].load(Acquire), 2);
}
