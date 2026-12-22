// SPDX-License-Identifier: BSD-2-Clause
//! One private local stream on the joint desktop's authenticated peers.
//! Handles are role labels. Only the caller supplied by the Owner grants access.
#[derive(Default)]
struct Queue {
    bytes: [u8; 32],
    count: usize,
}
impl Queue {
    fn write(&mut self, bytes: &[u8]) -> usize {
        let size = bytes.len().min(32 - self.count);
        self.bytes[self.count..self.count + size].copy_from_slice(&bytes[..size]);
        self.count += size;
        size
    }
    fn read(&mut self, out: &mut [u8]) -> usize {
        let size = out.len().min(self.count);
        out[..size].copy_from_slice(&self.bytes[..size]);
        self.bytes.copy_within(size..self.count, 0);
        self.count -= size;
        self.bytes[self.count..].fill(0);
        size
    }
}
#[derive(Default)]
pub struct Socket {
    pub committed: bool,
    listening: bool,
    connected: bool,
    accepted: bool,
    closed: [bool; 2],
    queues: [Queue; 2],
}
impl Socket {
    pub fn retire(&mut self, role: usize) {
        if role < 2 {
            self.closed[role] = true;
            if role == 1 {
                self.listening = false;
            }
        }
    }
    pub fn request(&mut self, role: usize, raw: &[u8; 32]) -> [u8; 32] {
        let mut out = [0; 32];
        let result = self.apply(role, raw, &mut out);
        out[..4].copy_from_slice(&(result as i32).to_le_bytes());
        out
    }
    fn apply(&mut self, role: usize, raw: &[u8; 32], out: &mut [u8; 32]) -> i64 {
        let word = |at| u32::from_le_bytes(raw[at..at + 4].try_into().unwrap());
        let (op, handle, count) = (word(4), word(8), word(12) as usize);
        if role > 1 || (role == 1 && !self.committed) {
            return -13;
        }
        if word(0) != 0x534b || count > 16 {
            return -22;
        }
        let data = if op == 1 || op == 2 || op == 4 {
            count
        } else {
            0
        };
        if raw[16 + data..].iter().any(|byte| *byte != 0) {
            return -22;
        }
        // A listener and accepted endpoint have separate close obligations.
        if op == 6 && role == 1 && handle == 1 && count == 0 && self.listening {
            self.listening = false;
            return 0;
        }
        if self.closed[role] {
            return -9;
        }
        match op {
            1 | 2 => {
                if handle != 0 || count != 6 || &raw[16..22] != b"/tmp/f" {
                    return -22;
                }
                if op == 1 {
                    if role != 1 {
                        return -13;
                    }
                    if self.listening {
                        return -98;
                    }
                    self.listening = true;
                    1
                } else {
                    if role != 0 {
                        return -13;
                    }
                    if self.connected {
                        return -106;
                    }
                    if !self.listening {
                        return if self.closed[1] { -111 } else { -11 };
                    }
                    self.connected = true;
                    2
                }
            }
            3 => {
                if role != 1 || handle != 1 {
                    return -9;
                }
                if count != 0 {
                    return -22;
                }
                if !self.listening {
                    return -9;
                }
                if self.accepted || !self.connected {
                    return -11;
                }
                self.accepted = true;
                3
            }
            4 | 5 => {
                if handle != if role == 0 { 2 } else { 3 }
                    || !self.connected
                    || (role == 1 && !self.accepted)
                {
                    return -9;
                }
                if count == 0 {
                    return 0;
                }
                let other = 1 - role;
                if op == 4 {
                    if self.closed[other] {
                        return -32;
                    }
                    let size = self.queues[role].write(&raw[16..16 + count]);
                    if size == 0 { -11 } else { size as i64 }
                } else {
                    let size = self.queues[other].read(&mut out[16..16 + count]);
                    if size == 0 && !self.closed[other] {
                        -11
                    } else {
                        size as i64
                    }
                }
            }
            6 => {
                if count != 0 {
                    return -22;
                }
                if handle != if role == 0 { 2 } else { 3 }
                    || !self.connected
                    || (role == 1 && !self.accepted)
                {
                    return -9;
                }
                self.closed[role] = true;
                0
            }
            _ => -95,
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn frame(op: u32, handle: u32, bytes: &[u8], count: usize) -> [u8; 32] {
        let mut f = [0; 32];
        for (at, value) in [(0, 0x534b), (4, op), (8, handle), (12, count as u32)] {
            f[at..at + 4].copy_from_slice(&value.to_le_bytes());
        }
        f[16..16 + bytes.len()].copy_from_slice(bytes);
        f
    }
    fn result(raw: [u8; 32]) -> i32 {
        i32::from_le_bytes(raw[..4].try_into().unwrap())
    }
    #[test]
    fn partial_duplex_drain_and_role_checks() {
        let mut s = Socket::default();
        let listen = frame(1, 0, b"/tmp/f", 6);
        assert_eq!(result(s.request(1, &listen)), -13);
        assert_eq!(result(s.request(0, &listen)), -13);
        s.committed = true;
        assert_eq!(result(s.request(1, &listen)), 1);
        assert_eq!(result(s.request(1, &frame(3, 1, b"", 0))), -11);
        assert_eq!(result(s.request(0, &frame(2, 0, b"/tmp/f", 6))), 2);
        assert_eq!(result(s.request(1, &frame(3, 1, b"", 0))), 3);
        for role in 0..2 {
            let fd = if role == 0 { 2 } else { 3 };
            for _ in 0..2 {
                assert_eq!(
                    result(s.request(role, &frame(4, fd, b"abcdefghijklmnop", 16))),
                    16
                );
            }
            assert_eq!(result(s.request(role, &frame(4, fd, b"x", 1))), -11);
            assert_eq!(result(s.request(role, &frame(4, 5, b"x", 1))), -9);
        }
        for role in 0..2 {
            let fd = if role == 0 { 2 } else { 3 };
            for _ in 0..2 {
                let reply = s.request(role, &frame(5, fd, b"", 16));
                assert_eq!(result(reply), 16);
                assert_eq!(&reply[16..], b"abcdefghijklmnop");
            }
            assert_eq!(result(s.request(role, &frame(5, fd, b"", 1))), -11);
        }
        assert_eq!(result(s.request(0, &frame(4, 2, b"end", 3))), 3);
        assert_eq!(result(s.request(0, &frame(6, 2, b"", 0))), 0);
        assert_eq!(result(s.request(1, &frame(4, 3, b"x", 1))), -32);
        assert_eq!(result(s.request(1, &frame(5, 3, b"", 16))), 3);
        assert_eq!(result(s.request(1, &frame(5, 3, b"", 16))), 0);
        assert_eq!(result(s.request(1, &frame(6, 3, b"", 0))), 0);
        assert_eq!(result(s.request(1, &frame(6, 1, b"", 0))), 0);
        s.retire(1);
        assert_eq!(result(s.request(1, &listen)), -9);
    }
    #[test]
    fn malformed_frames_have_no_effect() {
        let mut s = Socket::default();
        s.committed = true;
        for (at, value) in [(0, 1), (8, 1), (12, 17), (22, 1), (31, 1)] {
            let mut f = frame(1, 0, b"/tmp/f", 6);
            f[at] = value;
            assert_eq!(result(s.request(1, &f)), -22);
            assert!(!s.listening);
        }
        assert_eq!(result(s.request(1, &frame(1, 0, b"/other", 6))), -22);
        assert_eq!(result(s.request(0, &frame(2, 0, b"/tmp/f", 6))), -11);
        assert_eq!(result(s.request(2, &frame(1, 0, b"/tmp/f", 6))), -13);
    }
}
