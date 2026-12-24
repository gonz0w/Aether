// SPDX-License-Identifier: BSD-2-Clause
//! Bounded local streams. The Owner supplies authenticated process identities.
const ENDS: usize = 6;
// Indices are supplied by the Owner after checking its live process record.
const MANAGER: usize = 0;
const MODULE: usize = 1;
pub const X_SERVER: usize = 2;
pub const GO_CLIENT: usize = 3;
const ROLES: usize = 4;
const FREE: u8 = 0;
const OPEN: u8 = 1;
const LISTENING: u8 = 2;
const CONNECTED: u8 = 3;
const PENDING: u8 = 4;
#[derive(Default)]
struct Endpoint {
    handle: u32,
    fds: [u8; ROLES],
    restricted: bool,
    cloexec: u8,
    bound: bool,
    bytes: [u8; 16],
    len: u8,
    peer: u8,
    listener: u8,
    state: u8,
    backlog: u8,
}
// Directory entries outlive the bound endpoint. A new bind gets a new inode.
#[derive(Default)]
struct Node {
    name: [u8; 16],
    inode: u32,
    endpoint: u32,
    mode: u16,
    owner: u8,
}
#[derive(Default)]
pub struct Socket {
    pub committed: bool,
    retired: [bool; ROLES],
    services: [u64; 2],
    sequence: u32,
    ends: [Endpoint; ENDS],
    nodes: [Node; ENDS],
    inherited: bool,
}
impl Socket {
    // Only trusted image selection can assign these roles. The wire format
    // contains no operation for registering a service or choosing a slot.
    pub fn admit(&mut self, role: usize, generation: u64) -> Result<(), i32> {
        if !(X_SERVER..=GO_CLIENT).contains(&role)
            || self.retired[role]
            || generation == 0
            || self.services[role - X_SERVER] != 0
        {
            return Err(-13);
        }
        self.services[role - X_SERVER] = generation;
        Ok(())
    }
    pub fn current(&self, role: usize, generation: u64) -> bool {
        (X_SERVER..=GO_CLIENT).contains(&role)
            && !self.retired[role]
            && generation != 0
            && self.services[role - X_SERVER] == generation
    }
    #[cfg(native_desktop_services)]
    pub fn listening(&self, owner: usize) -> bool {
        // Only the X server and committed module may bind restricted
        // paths. Each owns exactly one such name. Unlink clears the node.
        self.nodes.iter().any(|node| {
            node.inode != 0
                && node.owner as usize == owner
                && self
                    .ends
                    .iter()
                    .any(|e| e.restricted && e.state == LISTENING && e.handle == node.endpoint)
        })
    }
    fn allocate(&mut self) -> Result<usize, i32> {
        let at = self.ends.iter().position(|e| e.state == FREE).ok_or(-24)?;
        let next = self
            .sequence
            .checked_add(1)
            .filter(|n| *n <= i32::MAX as u32)
            .ok_or(-24)?;
        self.sequence = next;
        self.ends[at] = Endpoint {
            handle: next,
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
    fn release(&mut self, at: usize, role: usize) {
        self.ends[at].fds[role] = 0;
        self.ends[at].cloexec &= !(1 << role);
        if self.ends[at].fds == [0; ROLES] {
            self.close(at);
        }
    }
    // Called only after native copy succeeds and before publishing child startup.
    pub fn inherit(&mut self) {
        self.inherited = true;
        for e in &mut self.ends {
            // The module cannot inherit the manager's X connection.
            if e.restricted || e.fds[MANAGER] == 0 {
                continue;
            }
            e.fds[1] = e.fds[0];
            e.cloexec = (e.cloexec & 1) * 3;
        }
    }
    // The Owner calls this once replacement is committed, before servicing child I/O.
    pub fn exec(&mut self) {
        for at in 0..ENDS {
            if self.ends[at].fds[1] != 0 && self.ends[at].cloexec & 2 != 0 {
                self.release(at, 1);
            }
        }
        self.committed = true;
    }
    pub fn retire(&mut self, role: usize) {
        if role < ROLES {
            self.retired[role] = true;
            for at in 0..ENDS {
                if self.ends[at].fds[role] != 0 {
                    self.release(at, role);
                }
            }
        }
    }
    fn fd(&self, role: usize, fd: usize) -> Result<u8, i32> {
        if !(16..32).contains(&fd) {
            return Err(-22);
        }
        if self.ends.iter().any(|e| e.fds[role] as usize == fd) {
            return Err(-24);
        }
        Ok(fd as u8)
    }
    fn name(raw: &[u8; 32], count: usize) -> Result<[u8; 16], i32> {
        if !(6..=16).contains(&count)
            || &raw[16..21] != b"/tmp/"
            || raw[21..16 + count].iter().any(|c| *c == 0 || *c == b'/')
            || matches!(&raw[21..16 + count], b"." | b"..")
        {
            return Err(-22);
        }
        let mut name = [0; 16];
        name[..count].copy_from_slice(&raw[16..16 + count]);
        Ok(name)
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
        if role >= ROLES
            || self.retired[role]
            || (role == MODULE && !self.committed && !self.inherited)
            || (role >= X_SERVER && self.services[role - X_SERVER] == 0)
        {
            return Err(-13);
        }
        let data = if matches!(op, 2 | 4 | 6 | 14..=16) {
            count
        } else {
            0
        };
        if word(0) != 0x534b || data > 16 || raw[16 + data..].iter().any(|b| *b != 0) {
            return Err(-22);
        }
        // Only the two authenticated participants can even inspect a service
        // name. A name by itself never gives a caller the other service.
        let restricted = if matches!(op, 2 | 4 | 14..=16) {
            let path = &raw[16..16 + count];
            let (server, client) = match path {
                b"/tmp/X0" => (role == X_SERVER, role == MANAGER),
                b"/tmp/f" => (
                    role == MODULE && self.committed,
                    role == GO_CLIENT || role == MANAGER,
                ),
                _ if role >= X_SERVER => return Err(-13),
                _ => (true, true),
            };
            if !match op {
                4 => client,
                14 => client || server,
                _ => server,
            } {
                return Err(-13);
            }
            matches!(path, b"/tmp/X0" | b"/tmp/f")
        } else {
            false
        };
        if op == 13 {
            if count != 0 || !(16..32).contains(&handle) || role != 1 || !self.committed {
                return Err(-22);
            }
            return Ok(self
                .ends
                .iter()
                .find(|e| e.fds[role] as u32 == handle)
                .map_or(0, |e| e.handle as i32));
        }
        if matches!(op, 14..=16) {
            let name = Self::name(raw, count)?;
            if (op != 15 && handle != 0) || (op == 15 && handle > 0o777) {
                return Err(-22);
            }
            let node = self
                .nodes
                .iter_mut()
                .find(|n| n.inode != 0 && n.name == name)
                .ok_or(-2)?;
            if op == 14 {
                out[4..8].copy_from_slice(&(node.mode as u32).to_le_bytes());
                return Ok(node.inode as i32);
            }
            if node.owner as usize != role {
                return Err(-13);
            }
            if op == 15 {
                node.mode = handle as u16;
            } else {
                *node = Node::default();
            }
            return Ok(0);
        }
        if op == 1 {
            if count > 1 {
                return Err(-22);
            }
            let fd = self.fd(role, handle as usize)?;
            let at = self.allocate()?;
            self.ends[at].fds[role] = fd;
            self.ends[at].cloexec = (count as u8) << role;
            return Ok(self.ends[at].handle as i32);
        }
        let at = self
            .ends
            .iter()
            .position(|e| {
                e.state != FREE && e.state != PENDING && e.handle == handle && e.fds[role] != 0
            })
            .ok_or(-9)?;
        if matches!(op, 8 | 9 | 17) && count != 0 {
            return Err(-22);
        }
        match op {
            17 => {
                let end = &self.ends[at];
                if end.state != CONNECTED {
                    return Err(-107);
                }
                Ok(end.len as i32)
            }
            12 => {
                if count > 1 {
                    return Err(-22);
                }
                self.ends[at].cloexec =
                    (self.ends[at].cloexec & !(1 << role)) | ((count as u8) << role);
                Ok(0)
            }
            11 => {
                let other = self
                    .ends
                    .iter()
                    .position(|e| e.state == OPEN && e.handle == count as u32 && e.fds[role] != 0)
                    .ok_or(-9)?;
                if at == other
                    || self.ends[at].state != OPEN
                    || self.ends[at].bound
                    || self.ends[other].bound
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
                let name = Self::name(raw, count)?;
                if restricted && self.ends[at].fds.iter().filter(|fd| **fd != 0).count() != 1 {
                    return Err(-13);
                }
                if op == 2 {
                    if self.ends[at].bound {
                        return Err(-22);
                    }
                    if self.nodes.iter().any(|n| n.inode != 0 && n.name == name) {
                        return Err(-98);
                    }
                    let node = self.nodes.iter_mut().find(|n| n.inode == 0).ok_or(-28)?;
                    self.sequence = self
                        .sequence
                        .checked_add(1)
                        .filter(|n| *n <= i32::MAX as u32)
                        .ok_or(-28)?;
                    *node = Node {
                        name,
                        inode: self.sequence,
                        endpoint: handle,
                        mode: 0o600,
                        owner: role as u8,
                    };
                    self.ends[at].bound = true;
                } else {
                    let node = self
                        .nodes
                        .iter()
                        .find(|n| n.inode != 0 && n.name == name)
                        .ok_or(-2)?;
                    if node.mode & 0o200 == 0 {
                        return Err(-13);
                    }
                    let listener = self
                        .ends
                        .iter()
                        .position(|e| e.state == LISTENING && e.handle == node.endpoint)
                        .ok_or(-111)?;
                    let pending = self
                        .ends
                        .iter()
                        .filter(|e| e.state == PENDING && e.listener as usize == listener)
                        .count();
                    if pending >= self.ends[listener].backlog as usize {
                        return Err(-11);
                    }
                    let remote = self.allocate()?;
                    self.ends[remote].state = PENDING;
                    self.ends[remote].restricted = restricted;
                    self.ends[remote].listener = listener as u8;
                    self.ends[remote].peer = at as u8;
                    self.ends[at].state = CONNECTED;
                    self.ends[at].peer = remote as u8;
                }
                self.ends[at].restricted = restricted;
                Ok(0)
            }
            3 => {
                if self.ends[at].state != OPEN || !self.ends[at].bound || count == 0 || count > 16 {
                    return Err(-22);
                }
                self.ends[at].state = LISTENING;
                self.ends[at].backlog = count.min(2) as u8;
                Ok(0)
            }
            5 => {
                if count & !63 != 0 {
                    return Err(-22);
                }
                let fd = self.fd(role, count & 31)?;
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
                self.ends[pending].fds[role] = fd;
                self.ends[pending].cloexec = (((count >> 5) & 1) as u8) << role;
                Ok(self.ends[pending].handle as i32)
            }
            6 | 7 => {
                if count > 16 {
                    return Err(-22);
                }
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
                self.release(at, role);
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
        {
            let fd = (16..32)
                .find(|fd| !s.ends.iter().any(|e| e.fds[r] == *fd))
                .unwrap();
            code(call(s, r, 1, fd as u32, b"", 0)) as u32
        }
    }
    #[test]
    fn authenticated_roles_cannot_cross_services_or_inherit_x11() {
        let mut s = Socket::default();
        assert_eq!(s.admit(X_SERVER, 0), Err(-13));
        assert_eq!(s.admit(MODULE, 1), Err(-13));
        assert_eq!(s.admit(X_SERVER, 10), Ok(()));
        assert_eq!(s.admit(GO_CLIENT, 11), Ok(()));
        assert_eq!(s.admit(GO_CLIENT, 12), Err(-13));
        assert!(!s.current(X_SERVER, 11));
        assert!(s.current(GO_CLIENT, 11));
        let server = socket(&mut s, X_SERVER);
        let wm = socket(&mut s, MANAGER);
        let go = socket(&mut s, GO_CLIENT);
        assert_eq!(code(call(&mut s, X_SERVER, 17, server, b"", 0)), -107);
        assert_eq!(code(call(&mut s, X_SERVER, 2, server, b"/tmp/f", 6)), -13);
        assert_eq!(code(call(&mut s, X_SERVER, 2, server, b"/tmp/X0", 7)), 0);
        assert_eq!(code(call(&mut s, X_SERVER, 3, server, b"", 1)), 0);
        for op in [2, 4, 14, 15, 16] {
            assert_eq!(code(call(&mut s, GO_CLIENT, op, go, b"/tmp/X0", 7)), -13);
        }
        assert_eq!(code(call(&mut s, MANAGER, 4, wm, b"/tmp/X0", 7)), 0);
        let x = code(call(&mut s, X_SERVER, 5, server, b"", 17)) as u32;
        s.inherit();
        s.exec();
        assert_eq!(code(call(&mut s, MODULE, 17, wm, b"", 0)), -9);
        assert_eq!(code(call(&mut s, MODULE, 13, 16, b"", 0)), 0);
        let module = socket(&mut s, MODULE);
        assert_eq!(code(call(&mut s, MODULE, 2, module, b"/tmp/X0", 7)), -13);
        assert_eq!(code(call(&mut s, MODULE, 2, module, b"/tmp/f", 6)), 0);
        assert_eq!(code(call(&mut s, MODULE, 3, module, b"", 1)), 0);
        assert_eq!(code(call(&mut s, GO_CLIENT, 4, go, b"/tmp/f", 6)), 0);
        let command = code(call(&mut s, MODULE, 5, module, b"", 17)) as u32;
        assert_eq!(code(call(&mut s, GO_CLIENT, 1, 17, b"", 0)), -24);
        assert_eq!(code(call(&mut s, GO_CLIENT, 6, go, b"query", 5)), 5);
        assert_eq!(code(call(&mut s, X_SERVER, 17, command, b"", 0)), -9);
        assert_eq!(code(call(&mut s, X_SERVER, 17, x, b"", 0)), 0);
        assert_eq!(code(call(&mut s, MODULE, 17, command, b"", 1)), -22);
        assert_eq!(code(call(&mut s, MODULE, 17, command, b"", 0)), 5);
        s.retire(GO_CLIENT);
        assert!(!s.current(GO_CLIENT, 11));
        assert_eq!(s.admit(GO_CLIENT, 12), Err(-13));
        assert_eq!(code(call(&mut s, GO_CLIENT, 9, go, b"", 0)), -13);
        assert_eq!(code(call(&mut s, MODULE, 17, command, b"", 0)), 5);
        assert_eq!(&call(&mut s, MODULE, 7, command, b"", 16)[16..21], b"query");
        assert_eq!(code(call(&mut s, MODULE, 17, command, b"", 0)), 0);
        assert_eq!(code(call(&mut s, MANAGER, 6, wm, b"x", 1)), 1);
        for role in [X_SERVER, MODULE, MANAGER] {
            s.retire(role);
        }
        assert!(s.ends.iter().all(|e| e.state == FREE && e.bytes == [0; 16]));
    }
    #[test]
    fn session_instances_do_not_share_names_or_queued_bytes() {
        let mut first = Socket::default();
        let mut second = Socket::default();
        first.committed = true;
        second.committed = true;
        let listener = socket(&mut first, 0);
        assert_eq!(code(call(&mut first, 0, 2, listener, b"/tmp/ok", 7)), 0);
        assert_eq!(code(call(&mut first, 0, 3, listener, b"", 1)), 0);
        let outsider = socket(&mut second, 1);
        assert_eq!(code(call(&mut second, 1, 4, outsider, b"/tmp/ok", 7)), -2);
        let client = socket(&mut first, 1);
        assert_eq!(code(call(&mut first, 1, 4, client, b"/tmp/ok", 7)), 0);
        assert_eq!(code(call(&mut first, 1, 6, client, b"secret", 6)), 6);
        let accepted = code(call(&mut first, 0, 5, listener, b"", 17)) as u32;
        assert_eq!(code(call(&mut second, 1, 7, accepted, b"", 6)), -9);
        let reply = call(&mut first, 0, 7, accepted, b"", 16);
        assert_eq!(code(reply), 6);
        assert_eq!(&reply[16..22], b"secret");
        // Tokens are local to their authenticated Owner context. A pathname
        // never looks up an endpoint in another context, even with equal FDs.
        assert_eq!(code(call(&mut second, 1, 2, outsider, b"/tmp/ok", 7)), 0);
        assert_eq!(code(call(&mut second, 1, 3, outsider, b"", 1)), 0);
        assert_eq!(code(call(&mut second, 1, 9, outsider, b"", 0)), 0);
        assert_eq!(code(call(&mut first, 2, 9, accepted, b"", 0)), -13);
    }
    #[test]
    fn multiple_names_connections_readiness_and_retirement() {
        let mut s = Socket::default();
        assert_eq!(code(call(&mut s, 1, 1, 0, b"", 0)), -13);
        s.committed = true;
        let l = socket(&mut s, 1);
        let l2 = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 1, 2, l, b"/tmp/one", 8)), 0);
        assert_eq!(code(call(&mut s, 1, 3, l, b"", 2)), 0);
        assert_eq!(code(call(&mut s, 0, 2, l2, b"/tmp/two", 8)), 0);
        assert_eq!(code(call(&mut s, 0, 3, l2, b"", 1)), 0);
        let a = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 0, 4, a, b"/tmp/one", 8)), 0);
        let unpublished = s.ends.iter().find(|e| e.state == PENDING).unwrap().handle;
        for op in [5, 7, 8, 9] {
            assert_eq!(code(call(&mut s, 1, op, unpublished, b"", 0)), -9);
        }
        assert_eq!(code(call(&mut s, 1, 9, l, b"", 0)), 1);
        let b = code(call(&mut s, 1, 5, l, b"", 17)) as u32;
        let c = socket(&mut s, 1);
        assert_eq!(code(call(&mut s, 1, 4, c, b"/tmp/two", 8)), 0);
        let d = code(call(&mut s, 0, 5, l2, b"", 18)) as u32;
        assert_eq!(code(call(&mut s, 1, 5, l, b"", 20)), -11);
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
        assert_eq!(code(call(&mut s, 1, 2, l, b"/tmp/x", 6)), 0);
        assert_eq!(code(call(&mut s, 1, 3, l, b"", 1)), 0);
        assert_eq!(code(call(&mut s, 0, 4, a, b"/tmp/missing", 12)), -2);
        assert_eq!(code(call(&mut s, 0, 4, a, b"/tmp/x", 6)), 0);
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
    #[test]
    fn filesystem_names_modes_inode_lifetime_and_rebind() {
        let mut s = Socket::default();
        s.committed = true;
        let a = socket(&mut s, 0);
        let b = socket(&mut s, 1);
        assert_eq!(code(call(&mut s, 0, 2, a, b"/tmp/mfl", 8)), 0);
        let stat = call(&mut s, 1, 14, 0, b"/tmp/mfl", 8);
        let inode = code(stat);
        assert!(inode > 0);
        assert_eq!(u32::from_le_bytes(stat[4..8].try_into().unwrap()), 0o600);
        assert_eq!(code(call(&mut s, 1, 2, b, b"/tmp/mfl", 8)), -98);
        assert_eq!(code(call(&mut s, 1, 15, 0, b"/tmp/mfl", 8)), -13);
        assert_eq!(code(call(&mut s, 1, 16, 0, b"/tmp/mfl", 8)), -13);
        assert_eq!(code(call(&mut s, 0, 3, a, b"", 1)), 0);
        assert_eq!(code(call(&mut s, 0, 15, 0, b"/tmp/mfl", 8)), 0);
        assert_eq!(code(call(&mut s, 1, 4, b, b"/tmp/mfl", 8)), -13);
        assert_eq!(code(call(&mut s, 0, 15, 0o600, b"/tmp/mfl", 8)), 0);
        assert_eq!(code(call(&mut s, 1, 4, b, b"/tmp/mfl", 8)), 0);
        let accepted = code(call(&mut s, 0, 5, a, b"", 17)) as u32;
        assert!(accepted > 0);
        assert_eq!(code(call(&mut s, 0, 16, 0, b"/tmp/mfl", 8)), 0);
        assert_eq!(code(call(&mut s, 1, 14, 0, b"/tmp/mfl", 8)), -2);
        assert_eq!(code(call(&mut s, 1, 6, b, b"live", 4)), 4);
        assert_eq!(code(call(&mut s, 0, 7, accepted, b"", 4)), 4);
        let rebound = socket(&mut s, 1);
        assert_eq!(code(call(&mut s, 1, 2, rebound, b"/tmp/mfl", 8)), 0);
        assert!(code(call(&mut s, 0, 14, 0, b"/tmp/mfl", 8)) > inode);
        assert_eq!(code(call(&mut s, 0, 8, a, b"", 0)), 0);
        assert_eq!(code(call(&mut s, 1, 8, rebound, b"", 0)), 0);
        let c = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 0, 4, c, b"/tmp/mfl", 8)), -111);
        assert_eq!(code(call(&mut s, 0, 2, c, b"/tmp/mfl", 8)), -98);
        assert_eq!(code(call(&mut s, 1, 16, 0, b"/tmp/mfl", 8)), 0);
        assert_eq!(code(call(&mut s, 0, 2, c, b"/tmp/mfl", 8)), 0);
        for path in [b"/tmp/..".as_slice(), b"/tmp/.", b"/tmp/a/b", b"/home/x"] {
            assert_eq!(code(call(&mut s, 0, 14, 0, path, path.len())), -22);
        }
        std::println!("Socket resident bytes {}", core::mem::size_of::<Socket>());
    }
    #[test]
    fn inherited_descriptions_close_on_exec_and_last_close() {
        let mut s = Socket::default();
        let a = socket(&mut s, 0);
        let b = socket(&mut s, 0);
        assert_eq!(code(call(&mut s, 0, 11, a, b"", b as usize)), 0);
        assert_eq!(code(call(&mut s, 0, 12, a, b"", 1)), 0);
        assert_eq!(code(call(&mut s, 0, 13, 16, b"", 0)), -22);
        s.inherit();
        assert_eq!(code(call(&mut s, 1, 13, 17, b"", 0)), -22);
        assert_eq!(code(call(&mut s, 0, 8, b, b"", 0)), 0);
        assert_eq!(code(call(&mut s, 0, 6, a, b"pre", 3)), 3);
        // Changing the parent's flags after fork cannot alter the child's copy.
        assert_eq!(code(call(&mut s, 0, 12, a, b"", 0)), 0);
        s.exec();
        assert_eq!(code(call(&mut s, 1, 13, 16, b"", 0)), 0);
        assert_eq!(code(call(&mut s, 1, 13, 17, b"", 0)), b as i32);
        assert_eq!(code(call(&mut s, 1, 9, a, b"", 0)), -9);
        assert_eq!(code(call(&mut s, 1, 7, b, b"", 3)), 3);
        assert_eq!(code(call(&mut s, 1, 6, b, b"post", 4)), 4);
        let reply = call(&mut s, 0, 7, a, b"", 4);
        assert_eq!(&reply[16..20], b"post");
        s.retire(1);
        assert_eq!(code(call(&mut s, 0, 9, a, b"", 0)), 17);
        assert_eq!(code(call(&mut s, 0, 8, a, b"", 0)), 0);
        assert!(s.ends.iter().all(|e| e.state == FREE));
        let fresh = socket(&mut s, 0);
        assert!(fresh > b);
        assert_eq!(code(call(&mut s, 0, 9, a, b"", 0)), -9);
        assert_eq!(code(call(&mut s, 1, 9, fresh, b"", 0)), -13);
    }
}
