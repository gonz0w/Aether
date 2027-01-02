// SPDX-License-Identifier: BSD-2-Clause
//! Bounded local streams. The Owner supplies authenticated process identities.
#[cfg(not(native_desktop_visible))]
// X listener plus manager, panel and worker connections. The panel
// closes its worker listener before connecting to the display.
const ENDS: usize = if cfg!(native_desktop_stock) { 7 } else { 6 };
#[cfg(native_desktop_visible)]
const ENDS: usize = 10;
// The stock namespace admits exactly /tmp/X0 and /tmp/w.
const NODES: usize = if cfg!(native_desktop_stock) { 2 } else { ENDS };
// Indices are supplied by the Owner after checking its live process record.
const MANAGER: usize = 0;
const MODULE: usize = 1;
pub const X_SERVER: usize = 2;
pub const GO_CLIENT: usize = 3;
#[cfg(native_desktop_visible)]
pub const TERMINAL_A: usize = 4;
#[cfg(native_desktop_visible)]
pub const TERMINAL_B: usize = 5;
#[cfg(not(native_desktop_visible))]
const ROLES: usize = 4;
#[cfg(native_desktop_visible)]
const ROLES: usize = 6;
const FREE: u8 = 0;
const OPEN: u8 = 1;
const LISTENING: u8 = 2;
const CONNECTED: u8 = 3;
const PENDING: u8 = 4;
// The visible X server can enqueue one complete core event before
// its reader runs. The per-call payload and all other streams stay at 16.
const CAPACITY: usize = if cfg!(native_desktop_visible) { 32 } else { 16 };
#[derive(Default)]
struct Endpoint {
    handle: u32,
    fds: [u8; ROLES],
    restricted: bool,
    cloexec: u8,
    bound: bool,
    bytes: [u8; CAPACITY],
    x11: bool,
    len: u8,
    peer: u8,
    listener: u8,
    state: u8,
    backlog: u8,
}
impl Endpoint {
    fn space(&self) -> usize {
        (if self.x11 { CAPACITY } else { 16 }) - self.len as usize
    }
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
    services: [u64; ROLES - X_SERVER],
    sequence: u32,
    ends: [Endpoint; ENDS],
    nodes: [Node; NODES],
    inherited: bool,
    #[cfg(native_desktop_restart)]
    renewed: bool,
}
impl Socket {
    #[cfg(native_desktop_visible)]
    pub fn restart(&mut self) -> Result<(), i32> {
        if self.ends.iter().any(|e| e.state != FREE) {
            return Err(-16);
        }
        let sequence = self.sequence;
        *self = Self { sequence, ..Self::default() };
        Ok(())
    }
    // The old manager has closed X and the server has consumed that EOF.
    // Keep service endpoints and their queued bytes owned by their live peers.
    #[cfg(native_desktop_restart)]
    pub fn handoff_ready(&self) -> bool {
        self.committed && !self.renewed && self.retired[MANAGER]
            && self.retired[MODULE]
            && self.ends.iter().all(|e| {
                e.fds[MANAGER] == 0 && e.fds[MODULE] == 0
                    && !(e.x11 && e.state == CONNECTED && e.peer as usize == ENDS)
            })
            && self.ends.iter().filter(|e| e.state == FREE).count() >= 3
            && self.sequence <= i32::MAX as u32 - 4
    }
    // Owner-only and one-shot. Actual process retirement precedes this call.
    #[cfg(native_desktop_restart)]
    pub fn renew_manager_module(&mut self) -> Result<(), i32> {
        if !self.handoff_ready() { return Err(-16); }
        for node in &mut self.nodes {
            if node.inode != 0 && node.owner as usize <= MODULE {
                *node = Node::default();
            }
        }
        self.retired[MANAGER] = false;
        self.retired[MODULE] = false;
        self.committed = false;
        self.inherited = false;
        self.renewed = true;
        Ok(())
    }
    // Only trusted image selection can assign these roles. The wire format
    // contains no operation for registering a service or choosing a slot.
    pub fn admit(&mut self, role: usize, generation: u64) -> Result<(), i32> {
        if !(X_SERVER..ROLES).contains(&role)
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
        (X_SERVER..ROLES).contains(&role)
            && !self.retired[role]
            && generation != 0
            && self.services[role - X_SERVER] == generation
    }
    #[cfg(any(native_desktop_services, native_desktop_visible))]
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
        // Only authenticated participants can even inspect a service
        // name. A name by itself never gives a caller the other service.
        let restricted = if matches!(op, 2 | 4 | 14..=16) {
            let path = &raw[16..16 + count];
            let (server, client) = match path {
                b"/tmp/X0" => (
                    role == X_SERVER,
                    role == MANAGER
                        || (cfg!(native_desktop_visible) && role > GO_CLIENT)
                        || (cfg!(native_desktop_stock) && role == MODULE && self.committed && op == 4),
                ),
                #[cfg(native_desktop_stock)]
                b"/tmp/w" => (role == MODULE && self.committed, role == GO_CLIENT),
                #[cfg(native_desktop_stock)]
                _ => return Err(-13),
                #[cfg(not(native_desktop_stock))]
                b"/tmp/f" => (
                    role == MODULE && self.committed,
                    role == GO_CLIENT || role == MANAGER,
                ),
                #[cfg(not(native_desktop_stock))]
                _ if role >= X_SERVER => return Err(-13),
                #[cfg(not(native_desktop_stock))]
                _ => (true, true),
            };
            if !match op {
                4 => client,
                14 => client || server,
                _ => server,
            } {
                return Err(-13);
            }
            cfg!(native_desktop_stock) || matches!(path, b"/tmp/X0" | b"/tmp/f")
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
                // The installed FIONREAD client validates a single transfer
                // (at most 16 bytes), even with a full X11 event queued.
                Ok(end.len.min(16) as i32)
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
                if cfg!(native_desktop_visible) && role > GO_CLIENT {
                    return Err(-13);
                }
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
                    let x11 = &name[..count] == b"/tmp/X0";
                    self.ends[remote].x11 = x11;
                    self.ends[at].x11 = x11;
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
                    let n = count.min(e.space());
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
                    } else if self.ends[peer].space() != 0 {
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
    #[cfg(native_desktop_stock)]
    #[test]
    fn stock_panel_x11_requires_commit_and_isolates_both_peers() {
        let mut s = Socket::default();
        s.admit(X_SERVER, 11).unwrap();
        let x = socket(&mut s, X_SERVER);
        assert_eq!(code(call(&mut s, X_SERVER, 2, x, b"/tmp/X0", 7)), 0);
        assert_eq!(code(call(&mut s, X_SERVER, 3, x, b"", 1)), 0);
        let wm = socket(&mut s, MANAGER);
        assert_eq!(code(call(&mut s, MANAGER, 4, wm, b"/tmp/X0", 7)), 0);
        let wm_peer = code(call(&mut s, X_SERVER, 5, x, b"", 17)) as u32;
        s.inherit();
        assert_eq!(code(call(&mut s, MODULE, 6, wm, b"x", 1)), -9);
        let panel = socket(&mut s, MODULE);
        assert_eq!(code(call(&mut s, MODULE, 4, panel, b"/tmp/X0", 7)), -13);
        s.exec();
        for op in [2, 14, 15, 16] {
            assert_eq!(code(call(&mut s, MODULE, op, 0, b"/tmp/X0", 7)), -13);
        }
        let listener = socket(&mut s, MODULE);
        assert_eq!(code(call(&mut s, MODULE, 2, listener, b"/tmp/w", 6)), 0);
        assert_eq!(code(call(&mut s, MODULE, 3, listener, b"", 1)), 0);
        s.admit(GO_CLIENT, 15).unwrap();
        let worker = socket(&mut s, GO_CLIENT);
        assert_eq!(code(call(&mut s, GO_CLIENT, 4, worker, b"/tmp/X0", 7)), -13);
        assert_eq!(code(call(&mut s, GO_CLIENT, 4, worker, b"/tmp/w", 6)), 0);
        let service = code(call(&mut s, MODULE, 5, listener, b"", 18)) as u32;
        assert_eq!(code(call(&mut s, MODULE, 8, listener, b"", 0)), 0);
        assert_eq!(code(call(&mut s, MODULE, 4, panel, b"/tmp/X0", 7)), 0);
        let peer = code(call(&mut s, X_SERVER, 5, x, b"", 18)) as u32;
        assert_eq!(code(call(&mut s, GO_CLIENT, 6, panel, b"x", 1)), -9);
        assert_eq!(code(call(&mut s, MODULE, 6, panel, b"draw", 4)), 4);
        assert_eq!(code(call(&mut s, X_SERVER, 7, wm_peer, b"", 4)), -11);
        assert_eq!(&call(&mut s, X_SERVER, 7, peer, b"", 4)[16..20], b"draw");
        assert_eq!(code(call(&mut s, X_SERVER, 6, peer, b"key", 3)), 3);
        assert_eq!(code(call(&mut s, MODULE, 7, service, b"", 3)), -11);
        assert_eq!(&call(&mut s, MODULE, 7, panel, b"", 3)[16..19], b"key");
        assert_eq!(code(call(&mut s, MODULE, 6, service, b"ok", 2)), 2);
        assert_eq!(&call(&mut s, GO_CLIENT, 7, worker, b"", 2)[16..18], b"ok");
        s.retire(MODULE);
        assert_eq!(code(call(&mut s, MODULE, 4, panel, b"/tmp/X0", 7)), -13);
        assert_eq!(code(call(&mut s, X_SERVER, 7, peer, b"", 1)), 0);
        assert_eq!(code(call(&mut s, GO_CLIENT, 7, worker, b"", 1)), 0);
        assert_eq!(code(call(&mut s, MANAGER, 6, wm, b"x", 1)), 1);
    }
    #[cfg(native_desktop_stock)]
    #[test]
    fn stock_listener_is_private_until_retirement() {
        let mut s = Socket::default();
        s.inherit();
        let manager = socket(&mut s, MANAGER);
        assert_eq!(code(call(&mut s, MANAGER, 2, manager, b"/tmp/w", 6)), -13);
        assert!(!s.listening(MODULE));
        s.exec();
        let listener = socket(&mut s, MODULE);
        assert_eq!(code(call(&mut s, MODULE, 2, listener, b"/tmp/f", 6)), -13);
        assert_eq!(code(call(&mut s, MODULE, 2, listener, b"/tmp/w", 6)), 0);
        assert!(!s.listening(MODULE));
        assert_eq!(code(call(&mut s, MODULE, 3, listener, b"", 1)), 0);
        assert!(s.listening(MODULE));
        assert_eq!(code(call(&mut s, MANAGER, 4, manager, b"/tmp/w", 6)), -13);
        assert_eq!(code(call(&mut s, GO_CLIENT, 1, 16, b"", 0)), -13);
        s.admit(GO_CLIENT, 15).unwrap();
        assert!(!s.current(GO_CLIENT, 14));
        let worker = socket(&mut s, GO_CLIENT);
        for path in [b"/tmp/X0".as_slice(), b"/tmp/f", b"/tmp/u"] {
            assert_eq!(
                code(call(&mut s, GO_CLIENT, 4, worker, path, path.len())),
                -13
            );
        }
        assert_eq!(code(call(&mut s, GO_CLIENT, 4, worker, b"/tmp/w", 6)), 0);
        let panel = code(call(&mut s, MODULE, 5, listener, b"", 17)) as u32;
        for (sender, tx, receiver, rx, n) in [
            (MODULE, panel, GO_CLIENT, worker, 52),
            (GO_CLIENT, worker, MODULE, panel, 89),
        ] {
            for part in [42; 89][..n].chunks(16) {
                assert_eq!(
                    code(call(&mut s, sender, 6, tx, part, part.len())),
                    part.len() as i32
                );
                let reply = call(&mut s, receiver, 7, rx, b"", 16);
                assert_eq!(code(reply), part.len() as i32);
                assert_eq!(&reply[16..16 + part.len()], part);
            }
        }
        s.retire(GO_CLIENT);
        assert!(!s.current(GO_CLIENT, 15));
        assert_eq!(code(call(&mut s, MODULE, 7, panel, b"", 16)), 0);
        s.retire(MODULE);
        assert!(!s.listening(MODULE));
    }

    #[test]
    #[cfg(native_desktop_visible)]
    fn restart_requires_closed_ends_and_never_reuses_socket_handles() {
        let mut s = Socket::default();
        let old = socket(&mut s, MANAGER);
        assert_eq!(s.restart(), Err(-16));
        s.retire(MANAGER);
        s.restart().unwrap();
        let fresh = socket(&mut s, MANAGER);
        assert!(fresh > old);
        assert_eq!(code(call(&mut s, MANAGER, 8, old, b"", 0)), -9);
        assert_eq!(code(call(&mut s, MANAGER, 8, fresh, b"", 0)), 0);
        assert!(!s.current(X_SERVER, 1));
        s.admit(X_SERVER, 2).unwrap();
        assert!(s.current(X_SERVER, 2));
        assert!(!s.current(X_SERVER, 1));
    }
    #[test]
    #[cfg(all(native_desktop_restart, native_desktop_visible))]
    fn manager_renewal_preserves_terminal_bytes_and_requires_x_eof() {
        let mut s = Socket::default();
        s.exec();
        for role in X_SERVER..ROLES { s.admit(role, role as u64 + 10).unwrap(); }
        let listener = socket(&mut s, X_SERVER);
        assert_eq!(code(call(&mut s, X_SERVER, 2, listener, b"/tmp/X0", 7)), 0);
        assert_eq!(code(call(&mut s, X_SERVER, 3, listener, b"", 2)), 0);
        let manager = socket(&mut s, MANAGER);
        assert_eq!(code(call(&mut s, MANAGER, 4, manager, b"/tmp/X0", 7)), 0);
        let old = code(call(&mut s, X_SERVER, 5, listener, b"", 17)) as u32;
        let terminal = socket(&mut s, TERMINAL_A);
        assert_eq!(code(call(&mut s, TERMINAL_A, 4, terminal, b"/tmp/X0", 7)), 0);
        let live = code(call(&mut s, X_SERVER, 5, listener, b"", 18)) as u32;
        assert_eq!(code(call(&mut s, X_SERVER, 6, live, b"queued", 6)), 6);
        s.retire(MODULE);
        s.retire(MANAGER);
        assert!(!s.handoff_ready());
        assert_eq!(s.renew_manager_module(), Err(-16));
        assert_eq!(code(call(&mut s, X_SERVER, 7, old, b"", 16)), 0);
        assert_eq!(code(call(&mut s, X_SERVER, 8, old, b"", 0)), 0);
        assert!(s.handoff_ready());
        s.renew_manager_module().unwrap();
        assert!(!s.handoff_ready());
        assert_eq!(s.renew_manager_module(), Err(-16));
        assert!(s.current(TERMINAL_A, TERMINAL_A as u64 + 10));
        assert!(s.listening(X_SERVER));
        let reply = call(&mut s, TERMINAL_A, 7, terminal, b"", 16);
        assert_eq!(code(reply), 6);
        assert_eq!(&reply[16..22], b"queued");
        let fresh = socket(&mut s, MANAGER);
        assert!(fresh > manager);
        assert_eq!(code(call(&mut s, MANAGER, 8, manager, b"", 0)), -9);
        assert_eq!(code(call(&mut s, MANAGER, 4, fresh, b"/tmp/X0", 7)), 0);
        assert_eq!(code(call(&mut s, MODULE, 1, 16, b"", 0)), -13);
        s.inherit();
        s.exec();
        let module = socket(&mut s, MODULE);
        assert_eq!(code(call(&mut s, MODULE, 2, module, b"/tmp/f", 6)), 0);
        assert_eq!(code(call(&mut s, MODULE, 3, module, b"", 1)), 0);
        assert!(s.listening(MODULE));
    }
    #[test]
    #[cfg(native_desktop_restart)]
    fn manager_renewal_rejects_exhausted_handle_space() {
        let mut s = Socket::default();
        s.exec();
        s.retire(MANAGER);
        s.retire(MODULE);
        s.sequence = i32::MAX as u32 - 2;
        assert!(!s.handoff_ready());
        assert_eq!(s.renew_manager_module(), Err(-16));
    }
    #[test]
    #[cfg(not(any(native_desktop_visible, native_desktop_stock)))]
    fn ordinary_owner_keeps_six_endpoints_and_four_roles() {
        let mut s = Socket::default();
        assert_eq!(ENDS, 6);
        assert_eq!(s.admit(4, 1), Err(-13));
        assert!(!s.current(4, 1));
        for fd in 16..22 {
            assert!(code(call(&mut s, MANAGER, 1, fd, b"", 0)) > 0);
        }
        assert_eq!(code(call(&mut s, MANAGER, 1, 22, b"", 0)), -24);
    }
    #[test]
    #[cfg(native_desktop_visible)]
    fn visible_terminals_have_only_their_x11_streams() {
        let mut s = Socket::default();
        s.exec();
        assert_eq!(code(call(&mut s, TERMINAL_A, 1, 16, b"", 0)), -13);
        assert_eq!(s.admit(TERMINAL_A, 0), Err(-13));
        assert_eq!(s.admit(TERMINAL_A, 41), Ok(()));
        assert_eq!(s.admit(TERMINAL_B, 42), Ok(()));
        assert!(!s.current(TERMINAL_A, 42));
        assert!(s.current(TERMINAL_B, 42));
        assert_eq!(s.admit(ROLES, 43), Err(-13));
        for role in [TERMINAL_A, TERMINAL_B] {
            let terminal = socket(&mut s, role);
            for path in [b"/tmp/f".as_slice(), b"/tmp/other"] {
                for op in [2, 4, 14, 15, 16] {
                    assert_eq!(
                        code(call(&mut s, role, op, terminal, path, path.len())),
                        -13
                    );
                }
            }
            for op in [2, 15, 16] {
                assert_eq!(code(call(&mut s, role, op, terminal, b"/tmp/X0", 7)), -13);
            }
            assert_eq!(code(call(&mut s, role, 14, 0, b"/tmp/X0", 7)), -2);
            let other = socket(&mut s, role);
            assert_eq!(
                code(call(&mut s, role, 11, terminal, b"", other as usize)),
                -13
            );
        }
    }
    #[test]
    #[cfg(native_desktop_visible)]
    fn visible_four_connections_fit_together_and_retire_independently() {
        let mut s = Socket::default();
        s.exec();
        for role in X_SERVER..ROLES {
            assert_eq!(s.admit(role, 100 + role as u64), Ok(()));
        }
        let x_listener = socket(&mut s, X_SERVER);
        assert_eq!(
            code(call(&mut s, X_SERVER, 2, x_listener, b"/tmp/X0", 7)),
            0
        );
        assert_eq!(code(call(&mut s, X_SERVER, 3, x_listener, b"", 2)), 0);
        let module_listener = socket(&mut s, MODULE);
        assert_eq!(
            code(call(&mut s, MODULE, 2, module_listener, b"/tmp/f", 6)),
            0
        );
        assert_eq!(code(call(&mut s, MODULE, 3, module_listener, b"", 1)), 0);
        let manager = socket(&mut s, MANAGER);
        assert_eq!(code(call(&mut s, MANAGER, 4, manager, b"/tmp/X0", 7)), 0);
        let wm_peer = code(call(&mut s, X_SERVER, 5, x_listener, b"", 17)) as u32;
        let go = socket(&mut s, GO_CLIENT);
        assert_eq!(code(call(&mut s, GO_CLIENT, 4, go, b"/tmp/f", 6)), 0);
        let go_peer = code(call(&mut s, MODULE, 5, module_listener, b"", 17)) as u32;
        let first = socket(&mut s, TERMINAL_A);
        assert_eq!(code(call(&mut s, TERMINAL_A, 4, first, b"/tmp/X0", 7)), 0);
        let second = socket(&mut s, TERMINAL_B);
        assert_eq!(code(call(&mut s, TERMINAL_B, 4, second, b"/tmp/X0", 7)), 0);
        let first_peer = code(call(&mut s, X_SERVER, 5, x_listener, b"", 18)) as u32;
        let second_peer = code(call(&mut s, X_SERVER, 5, x_listener, b"", 19)) as u32;
        assert_eq!(s.ends.iter().filter(|e| e.state != FREE).count(), 10);
        assert_eq!(code(call(&mut s, TERMINAL_A, 6, second, b"x", 1)), -9);
        assert_eq!(code(call(&mut s, TERMINAL_B, 6, first, b"x", 1)), -9);
        assert_eq!(code(call(&mut s, TERMINAL_A, 1, 17, b"", 0)), -24);
        for (role, writer, reader_role, reader, bytes) in [
            (MANAGER, manager, X_SERVER, wm_peer, b"manager".as_slice()),
            (GO_CLIENT, go, MODULE, go_peer, b"query".as_slice()),
            (TERMINAL_A, first, X_SERVER, first_peer, b"first".as_slice()),
            (
                TERMINAL_B,
                second,
                X_SERVER,
                second_peer,
                b"second".as_slice(),
            ),
        ] {
            assert_eq!(
                code(call(&mut s, role, 6, writer, bytes, bytes.len())),
                bytes.len() as i32
            );
            assert_eq!(code(call(&mut s, TERMINAL_B, 7, reader, b"", 16)), -9);
            let reply = call(&mut s, reader_role, 7, reader, b"", 16);
            assert_eq!(code(reply), bytes.len() as i32);
            assert_eq!(&reply[16..16 + bytes.len()], bytes);
        }
        for byte in [1, 2] {
            assert_eq!(
                code(call(&mut s, X_SERVER, 6, first_peer, &[byte; 16], 16)),
                16
            );
        }
        assert_eq!(code(call(&mut s, TERMINAL_A, 17, first, b"", 0)), 16);
        assert_eq!(code(call(&mut s, X_SERVER, 9, first_peer, b"", 0)) & 4, 0);
        assert_eq!(code(call(&mut s, X_SERVER, 6, first_peer, b"x", 1)), -11);
        for byte in [1, 2] {
            assert_eq!(
                &call(&mut s, TERMINAL_A, 7, first, b"", 16)[16..],
                &[byte; 16]
            );
        }
        assert_eq!(code(call(&mut s, X_SERVER, 9, first_peer, b"", 0)) & 4, 4);
        s.retire(TERMINAL_A);
        assert!(!s.current(TERMINAL_A, 104));
        assert_eq!(s.admit(TERMINAL_A, 204), Err(-13));
        assert_eq!(code(call(&mut s, TERMINAL_A, 9, first, b"", 0)), -13);
        assert_eq!(code(call(&mut s, X_SERVER, 9, first_peer, b"", 0)), 17);
        assert_eq!(code(call(&mut s, X_SERVER, 8, first_peer, b"", 0)), 0);
        assert_eq!(code(call(&mut s, TERMINAL_B, 6, second, b"live", 4)), 4);
        assert_eq!(
            &call(&mut s, X_SERVER, 7, second_peer, b"", 16)[16..20],
            b"live"
        );
        assert_eq!(code(call(&mut s, MANAGER, 6, manager, b"wm", 2)), 2);
        for role in 0..ROLES {
            s.retire(role);
        }
        assert!(
            s.ends
                .iter()
                .all(|e| e.state == FREE && e.bytes == [0; CAPACITY])
        );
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
        // The command service is live. Neither the X server nor the
        // accepted X11 descriptor can confer a command connection.
        assert_eq!(code(call(&mut s, X_SERVER, 4, server, b"/tmp/f", 6)), -13);
        assert_eq!(code(call(&mut s, X_SERVER, 4, x, b"/tmp/f", 6)), -13);
        assert_eq!(code(call(&mut s, GO_CLIENT, 4, go, b"/tmp/f", 6)), 0);
        let command = code(call(&mut s, MODULE, 5, module, b"", 17)) as u32;
        #[cfg(not(native_desktop_visible))]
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
        assert!(
            s.ends
                .iter()
                .all(|e| e.state == FREE && e.bytes == [0; CAPACITY])
        );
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
