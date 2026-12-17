// SPDX-License-Identifier: BSD-2-Clause
//! One sealed removal exchange before the filesystem protocol is available.
use filesystem_service::channel::{Io, POLLS};

#[cfg(not(test))]
#[used]
#[unsafe(no_mangle)]
pub static AETHER_REMOVAL_REQUEST: [u8; 106] = *include_bytes!(env!("AETHER_REMOVAL_REQUEST"));

fn frame(io: &mut impl Io, raw: &mut [u8; 16], writing: bool) -> Result<(), i64> {
    let mut offset = 0;
    for _ in 0..POLLS {
        let result = io.transfer(writing, &mut raw[offset..]);
        if result == -11 {
            let status = io.wait(writing);
            if status != 0 {
                return Err(if status < 0 { status } else { -5 });
            }
        } else if result <= 0 || result as usize > 16 - offset {
            return Err(if result < 0 { result } else { -5 });
        } else {
            offset += result as usize;
            if offset == 16 {
                return Ok(());
            }
        }
    }
    Err(-110)
}

pub fn exchange(
    io: &mut impl Io,
    request: &[u8; 106],
    digest: &[u8; 32],
) -> Result<([u8; 32], u8, u32), i64> {
    if &request[..8] != b"AERM0001" || request[105] == 0 || request[105] > 13 {
        return Err(-22);
    }
    for part in digest.chunks_exact(16) {
        let mut raw = [0; 16];
        raw.copy_from_slice(part);
        frame(io, &mut raw, true)?;
    }
    let mut pin = [0; 32];
    for part in pin.chunks_exact_mut(16) {
        let mut raw = [0; 16];
        frame(io, &mut raw, false)?;
        part.copy_from_slice(&raw);
    }
    let mut last = [0; 16];
    frame(io, &mut last, false)?;
    let calls = u64::from_le_bytes(last[8..].try_into().unwrap());
    if pin == [0; 32]
        || (request[104] != 0 && pin != request[72..104])
        || last[0] != request[105]
        || last[1..8] != [0; 7]
        || !(1..=8192).contains(&calls)
    {
        return Err(-22);
    }
    let mut ack = *b"AERM-ACK\0\0\0\0\0\0\0\0";
    frame(io, &mut ack, true)?;
    Ok((pin, last[0], calls as u32))
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Fake {
        read: [u8; 48],
        at: usize,
        written: [u8; 48],
        out: usize,
        short: bool,
    }
    impl Io for Fake {
        fn transfer(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
            let n = bytes.len().min(if self.short { 3 } else { 16 });
            if writing {
                self.written[self.out..self.out + n].copy_from_slice(&bytes[..n]);
                self.out += n;
            } else {
                bytes[..n].copy_from_slice(&self.read[self.at..self.at + n]);
                self.at += n;
            }
            n as i64
        }
        fn wait(&mut self, _: bool) -> i64 {
            0
        }
        fn close(&mut self) -> [i64; 2] {
            [0; 2]
        }
    }
    fn fixture() -> (Fake, [u8; 106]) {
        let mut read = [9; 48];
        read[32..].fill(0);
        read[32] = 1;
        read[40] = 99;
        let mut request = [0; 106];
        request[..8].copy_from_slice(b"AERM0001");
        request[105] = 1;
        (
            Fake {
                read,
                at: 0,
                written: [0; 48],
                out: 0,
                short: true,
            },
            request,
        )
    }
    #[test]
    fn short_frames_preserve_pin_and_ack() {
        let (mut io, request) = fixture();
        assert_eq!(exchange(&mut io, &request, &[7; 32]), Ok(([9; 32], 1, 99)));
        assert_eq!(io.written[..32], [7; 32]);
        assert_eq!(&io.written[32..], b"AERM-ACK\0\0\0\0\0\0\0\0");
    }
    #[test]
    fn malformed_or_wrong_result_never_acknowledges() {
        for kind in 0..6 {
            let (mut io, mut request) = fixture();
            match kind {
                0 => io.read[..32].fill(0),
                1 => io.read[33] = 1,
                2 => io.read[32] = 2,
                3 => io.read[40] = 0,
                4 => io.read[41] = 32,
                _ => {
                    request[104] = 1;
                    request[72..104].fill(8);
                }
            }
            assert_eq!(exchange(&mut io, &request, &[7; 32]), Err(-22));
            assert_eq!(io.out, 32);
        }
    }
    #[test]
    fn unavailable_and_invalid_transfers_preserve_failure() {
        struct Blocked(i64);
        impl Io for Blocked {
            fn transfer(&mut self, _: bool, _: &mut [u8]) -> i64 {
                self.0
            }
            fn wait(&mut self, _: bool) -> i64 {
                -110
            }
            fn close(&mut self) -> [i64; 2] {
                [0; 2]
            }
        }
        let (_, request) = fixture();
        for (actual, expected) in [(-11, -110), (-32, -32), (0, -5), (17, -5)] {
            assert_eq!(
                exchange(&mut Blocked(actual), &request, &[7; 32]),
                Err(expected)
            );
        }
    }
}
