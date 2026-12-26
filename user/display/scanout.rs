// SPDX-License-Identifier: BSD-2-Clause
//! Fixed boot layout shared by the desktop display worker and its host controls.
use core::sync::atomic::{AtomicU32, Ordering};

pub const WIDTH: usize = 320;
pub const HEIGHT: usize = 240;
pub const PIXELS: usize = WIDTH * HEIGHT;
pub const SCREEN: usize = 800 * 600;
pub const XRGB8888: u32 = 0x34325258; // XR24

// No producer-controlled dimensions, offsets or pointers enter the blit.
pub fn present(
    layout: [u32; 5],
    source: &[AtomicU32],
    fb: &mut [u32],
    first: bool,
) -> Result<(), ()> {
    if layout
        != [
            WIDTH as u32,
            HEIGHT as u32,
            (WIDTH * 4) as u32,
            XRGB8888,
            (PIXELS * 4) as u32,
        ]
        || source.len() != PIXELS
        || fb.len() != SCREEN
    {
        return Err(());
    }
    if first {
        for pixel in fb.iter_mut() {
            // SAFETY: the exclusive, checked slice covers the mapped device.
            unsafe { core::ptr::write_volatile(pixel, 0x211e19) };
        }
    }
    for (y, row) in source.chunks_exact(WIDTH).enumerate() {
        for (x, pixel) in row.iter().enumerate() {
            let at = (60 + y * 2) * 800 + 80 + x * 2;
            let value = pixel.load(Ordering::Relaxed) & 0xffffff;
            // The service is the only writer. All four pixels were initialized
            // together. The largest index is 539 * 800 + 719.
            unsafe {
                if core::ptr::read_volatile(&fb[at]) != value {
                    for index in [at, at + 1, at + 800, at + 801] {
                        core::ptr::write_volatile(&mut fb[index], value);
                    }
                }
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn full_frame_and_repaint_leave_the_border_and_guards_intact() {
        let src: Vec<_> = (0..PIXELS)
            .map(|i| AtomicU32::new(i as u32 | 0xff000000))
            .collect();
        let mut mem = vec![u32::MAX; SCREEN + 2];
        let layout = [320, 240, 1280, XRGB8888, 307200];
        present(layout, &src, &mut mem[1..=SCREEN], true).unwrap();
        for (i, &value) in mem[1..=SCREEN].iter().enumerate() {
            let (x, y) = (i % 800, i / 800);
            let expected = if (80..720).contains(&x) && (60..540).contains(&y) {
                ((y - 60) / 2 * WIDTH + (x - 80) / 2) as u32
            } else {
                0x211e19
            };
            assert_eq!(value, expected);
        }
        src[PIXELS - 1].store(0xffab1234, Ordering::Relaxed);
        present(layout, &src, &mut mem[1..=SCREEN], false).unwrap();
        for at in [538 * 800 + 718, 539 * 800 + 718] {
            assert_eq!(&mem[at + 1..at + 3], &[0xab1234; 2]);
        }
        assert_eq!((mem[0], mem[SCREEN + 1]), (u32::MAX, u32::MAX));
    }

    #[test]
    fn invalid_frame_never_clears_or_writes_the_device() {
        let src: Vec<_> = (0..PIXELS).map(|_| AtomicU32::new(0)).collect();
        let mut fb = vec![42; SCREEN];
        let layout = [320, 240, 1280, XRGB8888, 307200];
        for i in 0..5 {
            let mut bad = layout;
            bad[i] = u32::MAX;
            assert!(present(bad, &src, &mut fb, true).is_err());
        }
        assert!(present(layout, &src[1..], &mut fb, true).is_err());
        assert!(present(layout, &src, &mut fb[1..], true).is_err());
        assert!(fb.iter().all(|&v| v == 42));
    }
}
