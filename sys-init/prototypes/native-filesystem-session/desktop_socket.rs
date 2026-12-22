// SPDX-License-Identifier: BSD-2-Clause
//! Bounded local streams. The Owner supplies authenticated process identities.
const ENDS: usize = 6;
const FREE: u8 = 0;
const OPEN: u8 = 1;
const LISTENING: u8 = 2;
const CONNECTED: u8 = 3;
const PENDING: u8 = 4;
#[derive(Default)]
struct Endpoint {
    handle: u32,
    name: [u8; 16],
    bytes: [u8; 16],
    len: u8,
    role: u8,
    peer: u8,
    listener: u8,
    state: u8,
    backlog: u8,
}
#[derive(Default)]
pub struct Socket {
    pub committed: bool,
    retired: [bool; 2],
    sequence: u32,
    ends: [Endpoint; ENDS],
}
impl Socket {
    fn allocate(&mut self, role: usize) -> Result<usize, i32> {
        let at = self.ends.iter().position(|e| e.state == FREE).ok_or(-24)?;
        let next = self
            .sequence
            .checked_add(1)
            .filter(|n| *n <= i32::MAX as u32)
            .ok_or(-24)?;
        self.sequence = next;
        self.ends[at] = Endpoint {
            handle: next,
            role: role as u8,
            state: OPEN,
            peer: ENDS as u8,
            listener: ENDS as u8,
            ..Endpoint::default()
        };
        Ok(at)
    }
    fn close(&mut self, at: usize) {
        if self.ends[at].state == LISTENING {
            for pending in 0..ENDS {
                if self.ends[pending].state == PENDING && self.ends[pending].listener as usize == at
                {
                    self.close_one(pending);
                }
            }
        }
        self.close_one(at);
    }
    fn close_one(&mut self, at: usize) {
        let peer = self.ends[at].peer as usize;
        if peer < ENDS {
            self.ends[peer].peer = ENDS as u8;
        }
        self.ends[at] = Endpoint::default();
    }
    pub fn retire(&mut self, role: usize) {
        if role < 2 {
            self.retired[role] = true;
            for at in 0..ENDS {
                if self.ends[at].state != FREE && self.ends[at].role as usize == role {
                    self.close(at);
                }
            }
        }
    }
    pub fn request(&mut self, role: usize, raw: &[u8; 32]) -> [u8; 32] {
        let mut out = [0; 32];
        let result = self.apply(role, raw, &mut out).unwrap_or_else(|e| e);
        out[..4].copy_from_slice(&result.to_le_bytes());
        out
    }
    fn apply(&mut self, role: usize, raw: &[u8; 32], out: &mut [u8; 32]) -> Result<i32, i32> {
        let word = |at| u32::from_le_bytes(raw[at..at + 4].try_into().unwrap());
        let (op, handle, count) = (word(4), word(8), word(12) as usize);
        if role > 1 || self.retired[role] || (role == 1 && !self.committed) {
            return Err(-13);
        }
        if word(0) != 0x534b || (op != 11 && count > 16) {
            return Err(-22);
        }
        let data = if matches!(op, 2 | 4 | 6) { count } else { 0 };
        if raw[16 + data..].iter().any(|b| *b != 0) {
            return Err(-22);
        }
        if op == 1 {
            if handle != 0 || count != 0 {
                return Err(-22);
            }
            let at = self.allocate(role)?;
            return Ok(self.ends[at].handle as i32);
        }
        let at = self
            .ends
            .iter()
            .position(|e| {
                e.state != FREE
                    && e.state != PENDING
                    && e.handle == handle
                    && e.role as usize == role
            })
            .ok_or(-9)?;
        if matches!(op, 5 | 8 | 9) && count != 0 {
            return Err(-22);
        }
        match op {
            11 => {
                let other = self
                    .ends
                    .iter()
                    .position(|e| {
                        e.state == OPEN && e.handle == count as u32 && e.role as usize == role
                    })
                    .ok_or(-9)?;
                if at == other
                    || self.ends[at].state != OPEN
                    || self.ends[at].name[0] != 0
                    || self.ends[other].name[0] != 0
                {
                    return Err(-22);
                }
                self.ends[at].state = CONNECTED;
                self.ends[at].peer = other as u8;
                self.ends[other].state = CONNECTED;
                self.ends[other].peer = at as u8;
                Ok(0)
            }
            2 | 4 => {
                if self.ends[at].state != OPEN {
                    return Err(if op == 4 { -106 } else { -22 });
                }
                if count < 2 || raw[16] != b'/' || raw[16..16 + count].contains(&0) {
                    return Err(-22);
                }
                let mut name = [0; 16];
                name[..count].copy_from_slice(&raw[16..16 + count]);
                if op == 2 {
                    if self.ends[at].name[0] != 0 {
                        return Err(-22);
                    }
                    if self.ends.iter().any(|e| e.state != FREE && e.name == name) {
                        return Err(-98);
                    }
                    self.ends[at].name = name;
                } else {
                    let listener = self
                        .ends
                        .iter()
                        .position(|e| e.state == LISTENING && e.name == name)
                        .ok_or(-111)?;
                    let pending = self
                        .ends
                        .iter()
                        .filter(|e| e.state == PENDING && e.listener as usize == listener)
                        .count();
                    if pending >= self.ends[listener].backlog as usize {
                        return Err(-11);
                    }
                    let remote = self.allocate(self.ends[listener].role as usize)?;
                    self.ends[remote].state = PENDING;
                    self.ends[remote].listener = listener as u8;
                    self.ends[remote].peer = at as u8;
                    self.ends[at].state = CONNECTED;
                    self.ends[at].peer = remote as u8;
                }
                Ok(0)
            }
            3 => {
                if self.ends[at].state != OPEN || self.ends[at].name[0] == 0 || count == 0 {
                    return Err(-22);
                }
                self.ends[at].state = LISTENING;
                self.ends[at].backlog = count.min(2) as u8;
                Ok(0)
            }
            5 => {
                if self.ends[at].state != LISTENING {
                    return Err(-22);
                }
                let pending = self
                    .ends
                    .iter()
                    .enumerate()
                    .filter(|(_, e)| e.state == PENDING && e.listener as usize == at)
                    .min_by_key(|(_, e)| e.handle)
                    .map(|(i, _)| i)
                    .ok_or(-11)?;
                self.ends[pending].state = CONNECTED;
                Ok(self.ends[pending].handle as i32)
            }
            6 | 7 => {
                if self.ends[at].state != CONNECTED {
                    return Err(-107);
                }
                if count == 0 {
                    return Ok(0);
                }
                let peer = self.ends[at].peer as usize;
                if op == 6 {
                    if peer >= ENDS {
                        return Err(-32);
                    }
                    let e = &mut self.ends[peer];
                    let n = count.min(e.bytes.len() - e.len as usize);
                    if n == 0 {
                        return Err(-11);
                    }
                    e.bytes[e.len as usize..e.len as usize + n].copy_from_slice(&raw[16..16 + n]);
                    e.len += n as u8;
                    Ok(n as i32)
                } else {
                    let e = &mut self.ends[at];
                    let n = count.min(e.len as usize);
                    if n == 0 && peer < ENDS {
                        return Err(-11);
                    }
                    out[16..16 + n].copy_from_slice(&e.bytes[..n]);
                    e.bytes.copy_within(n..e.len as usize, 0);
                    e.len -= n as u8;
                    e.bytes[e.len as usize..].fill(0);
                    Ok(n as i32)
                }
            }
            8 => {
                self.close(at);
                Ok(0)
            }
            9 => {
                let e = &self.ends[at];
                if e.state == LISTENING {
                    return Ok(i32::from(
                        self.ends
                            .iter()
                            .any(|p| p.state == PENDING && p.listener as usize == at),
                    ));
                }
                if e.state != CONNECTED {
                    return Ok(0);
                }
                let peer = e.peer as usize;
                Ok(i32::from(e.len != 0 || peer >= ENDS)
                    | if peer >= ENDS {
                        16
                    } else if self.ends[peer].len < 16 {
                        4
                    } else {
                        0
                    })
            }
            _ => Err(-95),
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn call(
        s: &mut Socket,
        role: usize,
        op: u32,
        handle: u32,
        bytes: &[u8],
        count: usize,
    ) -> [u8; 32] {
        let mut raw = [0; 32];
        for (at, v) in [(0, 0x534b), (4, op), (8, handle), (12, count as u32)] {
            raw[at..at + 4].copy_from_slice(&v.to_le_bytes());
        }
        raw[16..16 + bytes.len()].copy_from_slice(bytes);
        s.request(role, &raw)
    }
    fn code(r: [u8; 32]) -> i32 {
        i32::from_le_bytes(r[..4].try_into().unwrap())
    }
    fn socket(s: &mut Socket, r: usize) -> u32 {
        code(call(s, r, 1, 0, b"", 0)) as u32
    }
    #[test]
    fn multiple_names_connections_readiness_and_retirement() {
        let mut s = Socket::default();
        assert_eq!(code(call(&mut s, 1, 1, 0, b"", 0)), -13);
        s.committed = true;
        let l = socket(&mut s, 1);
        let l2 = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 1, 2, l, b"/one", 4)), 0);
        assert_eq!(code(call(&mut s, 1, 3, l, b"", 2)), 0);
        assert_eq!(code(call(&mut s, 0, 2, l2, b"/two", 4)), 0);
        assert_eq!(code(call(&mut s, 0, 3, l2, b"", 1)), 0);
        let a = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 0, 4, a, b"/one", 4)), 0);
        let unpublished = s.ends.iter().find(|e| e.state == PENDING).unwrap().handle;
        for op in [5, 7, 8, 9] {
            assert_eq!(code(call(&mut s, 1, op, unpublished, b"", 0)), -9);
        }
        assert_eq!(code(call(&mut s, 1, 9, l, b"", 0)), 1);
        let b = code(call(&mut s, 1, 5, l, b"", 0)) as u32;
        let c = socket(&mut s, 1);
        assert_eq!(code(call(&mut s, 1, 4, c, b"/two", 4)), 0);
        let d = code(call(&mut s, 0, 5, l2, b"", 0)) as u32;
        assert_eq!(code(call(&mut s, 1, 5, l, b"", 0)), -11);
        for (r, w, rr, rd) in [(0, a, 1, b), (1, c, 0, d)] {
            assert_eq!(code(call(&mut s, r, 9, w, b"", 0)), 4);
            assert_eq!(code(call(&mut s, r, 6, w, b"abcdefghijklmnop", 16)), 16);
            assert_eq!(code(call(&mut s, r, 6, w, b"x", 1)), -11);
            assert_eq!(code(call(&mut s, r, 9, w, b"", 0)), 0);
            for _ in 0..2 {
                assert_eq!(code(call(&mut s, rr, 9, rd, b"", 0)), 5);
            }
            let reply = call(&mut s, rr, 7, rd, b"", 5);
            assert_eq!(code(reply), 5);
            assert_eq!(&reply[16..21], b"abcde");
            assert_eq!(code(call(&mut s, r, 8, w, b"", 0)), 0);
            assert_eq!(code(call(&mut s, rr, 9, rd, b"", 0)), 17);
            assert_eq!(code(call(&mut s, rr, 6, rd, b"x", 1)), -32);
            assert_eq!(code(call(&mut s, rr, 7, rd, b"", 16)), 11);
            assert_eq!(code(call(&mut s, rr, 7, rd, b"", 1)), 0);
            assert_eq!(code(call(&mut s, rr, 8, rd, b"", 0)), 0);
            assert_eq!(code(call(&mut s, r, 9, w, b"", 0)), -9);
        }
        let fresh = socket(&mut s, 0);
        assert!(fresh > a);
        assert_eq!(code(call(&mut s, 1, 9, fresh, b"", 0)), -9);
        s.retire(0);
        assert_eq!(code(call(&mut s, 0, 1, 0, b"", 0)), -13);
    }
    #[test]
    fn socketpair_uses_two_owned_unbound_sockets() {
        let mut s = Socket::default();
        s.committed = true;
        let a = socket(&mut s, 1);
        let b = socket(&mut s, 1);
        assert_eq!(code(call(&mut s, 0, 11, a, b"", b as usize)), -9);
        assert_eq!(code(call(&mut s, 1, 11, a, b"", a as usize)), -22);
        assert_eq!(code(call(&mut s, 1, 11, a, b"", b as usize)), 0);
        assert_eq!(code(call(&mut s, 1, 6, a, b"signal", 6)), 6);
        assert_eq!(code(call(&mut s, 1, 9, b, b"", 0)), 5);
        assert_eq!(code(call(&mut s, 1, 7, b, b"", 16)), 6);
        s.retire(1);
        assert!(s.ends.iter().all(|e| e.state == FREE));
    }
    #[test]
    fn malformed_and_cancelled_pending_connections() {
        let mut s = Socket::default();
        s.committed = true;
        let l = socket(&mut s, 1);
        let a = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 1, 2, l, b"relative", 8)), -22);
        assert_eq!(code(call(&mut s, 1, 2, l, b"/x", 2)), 0);
        assert_eq!(code(call(&mut s, 1, 3, l, b"", 1)), 0);
        assert_eq!(code(call(&mut s, 0, 4, a, b"/missing", 8)), -111);
        assert_eq!(code(call(&mut s, 0, 4, a, b"/x", 2)), 0);
        assert_eq!(code(call(&mut s, 1, 8, l, b"", 0)), 0);
        assert_eq!(code(call(&mut s, 0, 9, a, b"", 0)), 17);
        assert_eq!(code(call(&mut s, 0, 7, a, b"", 1)), 0);
        assert_eq!(code(call(&mut s, 0, 6, a, b"x", 1)), -32);
        assert_eq!(code(call(&mut s, 0, 8, a, b"", 0)), 0);
        let mut bad = [0; 32];
        bad[..4].copy_from_slice(&0x534bu32.to_le_bytes());
        bad[4] = 1;
        bad[31] = 1;
        assert_eq!(code(s.request(0, &bad)), -22);
        assert_eq!(code(call(&mut s, 2, 1, 0, b"", 0)), -13);
    }
}
