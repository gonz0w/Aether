// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! One query session owns verified persisted inputs and its volatile scratch.
use core::mem::MaybeUninit;
use filesystem_client::{Client, Handle, Kind, NamespaceMutation};
pub use filesystem_client::{ConnectFailure, Error};
use filesystem_service::Channel;
#[path = "../../../sys-init/prototypes/native-filesystem-session/query_assets.rs"]
pub mod assets;
pub use assets::Payload;
#[path = "file-descriptions.rs"]
#[allow(dead_code)]
mod descriptions;
use descriptions::{Descriptions, Failure, Seek, Store};
#[path = "query-store.rs"]
mod source;
pub use source::Caches;
use source::{Open, Source};
pub const MAGIC: &[u8; 8] = b"AEFP0009";
pub const SNAPSHOT_BYTES: usize = 0;
pub const SHUTDOWN_REQUESTS: u32 = 6;
const VIEWS: usize = 5;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Binding {
    pub slot: u8,
    pub process_generation: u8,
    pub handle: u64,
    pub map_generation: u64,
}
impl Binding {
    fn index(self) -> Result<usize, Error> {
        if !(1..=5).contains(&self.slot)
            || !(1..=15).contains(&self.process_generation)
            || self.map_generation == 0
            || self.map_generation == u64::MAX
            || self.handle
                != 0xb0000000 | u64::from(self.process_generation) << 8 | u64::from(self.slot + 1)
        {
            return Err(Error::Invalid);
        }
        Ok(self.slot as usize - 1)
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Exec {
    Shell,
    Tool { address: usize, length: usize },
}
fn word(raw: &[u8], n: usize) -> u64 {
    u64::from_le_bytes(raw[n * 8..n * 8 + 8].try_into().unwrap())
}
fn put(raw: &mut [u8], n: usize, v: u64) {
    raw[n * 8..n * 8 + 8].copy_from_slice(&v.to_le_bytes());
}
fn error(e: Error) -> i64 {
    match e {
        Error::Remote(n) | Error::Transport(n) => n,
        Error::Full => -24,
        Error::Invalid => -22,
        _ => -5,
    }
}
fn failure(e: Failure<Error>) -> i64 {
    match e {
        Failure::BadFd => -9,
        Failure::Full => -24,
        Failure::Invalid => -22,
        Failure::Overflow => -75,
        Failure::Source(e) => error(e),
        _ => -5,
    }
}
fn permissions(m: &[u8; 112]) -> u64 {
    let shift = if word(m, 3) == 1000 {
        6
    } else if word(m, 4) == 1000 {
        3
    } else {
        0
    };
    word(m, 1) >> shift & 7
}
struct Arguments<'a> {
    args: [&'a [u8]; 20],
    env: [&'a [u8]; 10],
    argc: usize,
    envc: usize,
}
impl<'a> Arguments<'a> {
    fn parse(raw: &'a [u8; 512]) -> Result<Self, Error> {
        let short = |at| u16::from_le_bytes([raw[at], raw[at + 1]]) as usize;
        let (argc, envc, used) = (short(0), short(2), short(4));
        if !(1..=20).contains(&argc)
            || envc > 10
            || used > 384
            || short(6) != 1
            || raw[8..16]
                .iter()
                .chain(raw[76..128].iter())
                .any(|b| *b != 0)
        {
            return Err(Error::Invalid);
        }
        let mut result = Self {
            args: [&[]; 20],
            env: [&[]; 10],
            argc,
            envc,
        };
        let mut position = 0;
        for which in 0..2 {
            let (count, slots, base, bound) = if which == 0 {
                (argc, 20, 16, 160)
            } else {
                (envc, 10, 56, 32)
            };
            for i in 0..slots {
                let offset = short(base + i * 2);
                if i >= count {
                    if offset != 0 {
                        return Err(Error::Invalid);
                    }
                    continue;
                }
                if offset != position || position >= used {
                    return Err(Error::Invalid);
                }
                let length = raw[128 + position..128 + used]
                    .iter()
                    .position(|b| *b == 0)
                    .ok_or(Error::Invalid)?;
                if length + 1 > bound || which == 0 && i == 0 && length == 0 {
                    return Err(Error::Invalid);
                }
                let value = &raw[128 + position..128 + position + length];
                if which == 0 {
                    result.args[i] = value;
                } else {
                    result.env[i] = value;
                }
                position += length + 1;
            }
        }
        if position != used || raw[128 + used..].iter().any(|b| *b != 0) {
            return Err(Error::Invalid);
        }
        Ok(result)
    }
}
pub struct Files<T: Channel> {
    descriptions: Descriptions<Source<T>, VIEWS>,
    views: [Option<Binding>; VIEWS],
    cwd: [u8; VIEWS],
    shell: [bool; VIEWS],
    sequence: [u64; VIEWS],
    pending: [bool; VIEWS],
    ticket: Option<(Binding, Exec)>,
    retired: bool,
}
impl<T: Channel> Files<T> {
    pub fn connect_in_place<'a>(
        slot: &'a mut MaybeUninit<Self>,
        channel: T,
        epoch: u64,
        payload: Payload<'static>,
    ) -> Result<&'a mut Self, ConnectFailure> {
        let pointer = slot.as_mut_ptr();
        // SAFETY: unique final storage. Initialize disjoint fields and then the
        // only Client in place, with no whole Source/Files stack temporary.
        let client = unsafe {
            core::ptr::addr_of_mut!((*pointer).views).write([None; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).cwd).write([source::PM; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).shell).write([false; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).sequence).write([1; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).pending).write([false; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).ticket).write(None);
            core::ptr::addr_of_mut!((*pointer).retired).write(false);
            let desc = &mut *core::ptr::addr_of_mut!((*pointer).descriptions)
                .cast::<MaybeUninit<Descriptions<Source<T>, VIEWS>>>();
            let source = Descriptions::prepare_in_place(desc).as_mut_ptr();
            Source::initialize(source, payload);
            &mut *core::ptr::addr_of_mut!((*source).client).cast::<MaybeUninit<Client<T>>>()
        };
        Client::connect_home_in_place(client, channel, epoch)?;
        // SAFETY: all fields, including Client, are initialized on success.
        Ok(unsafe { slot.assume_init_mut() })
    }
    pub fn configure(&mut self, f: impl FnOnce(&mut T) -> Result<(), Error>) -> Result<(), Error> {
        self.descriptions.source.client.configure_channel(f)
    }
    pub fn cleanup(&self) -> Option<[i64; 2]> {
        self.descriptions.source.client.cleanup()
    }
    pub fn abort(&mut self) -> [i64; 2] {
        self.retired = true;
        self.descriptions.source.ready = false;
        self.descriptions.source.client.abort()
    }
    pub fn seed(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        self.descriptions.source.seed(work)
    }
    pub fn cold(&mut self, work: &mut [u8; 4096], caches: Caches<'static>) -> Result<(), Error> {
        self.descriptions.source.cold(work, caches)
    }
    pub fn admit_root(&mut self, b: Binding) -> Result<(), Error> {
        if b.index() != Ok(0)
            || b.process_generation != 1
            || self.views[0].is_some()
            || !self.descriptions.source.ready
        {
            return Err(Error::Invalid);
        }
        self.views[0] = Some(b);
        self.shell[0] = true;
        Ok(())
    }
    fn view(&self, b: Binding) -> Result<usize, Error> {
        let i = b.index()?;
        if self.retired || self.views[i] != Some(b) {
            Err(Error::Invalid)
        } else {
            Ok(i)
        }
    }
    pub fn inherit(&mut self, parent: Binding, child: Binding) -> Result<(), Error> {
        let p = self.view(parent)?;
        let c = child.index()?;
        if !self.shell[p]
            || c == 0
            || self.views[c].is_some()
            || self.pending[p]
            || self.ticket.is_some()
            || child.map_generation == parent.map_generation
        {
            return Err(Error::Invalid);
        }
        self.descriptions
            .inherit_view(p, c)
            .map_err(|_| Error::Protocol)?;
        self.views[c] = Some(child);
        self.cwd[c] = self.cwd[p];
        self.shell[c] = true;
        self.sequence[c] = 1;
        self.pending[c] = false;
        Ok(())
    }
    pub fn file_view(&self, b: Binding) -> Result<(u16, u16), Error> {
        self.descriptions
            .file_view_in(self.view(b)?)
            .map_err(|_| Error::Protocol)
    }
    pub fn settle(&mut self, b: Binding) -> Result<(), Error> {
        let i = self.view(b)?;
        self.descriptions
            .settle_view(i)
            .map_err(|_| Error::Protocol)?;
        self.pending[i] = false;
        self.views[i] = None;
        self.shell[i] = false;
        self.cwd[i] = source::PM;
        if self.ticket.is_some_and(|t| t.0 == b) {
            self.ticket = None;
        }
        Ok(())
    }
    fn authenticate(&self, b: Binding, raw: &[u8; 64]) -> Result<usize, Error> {
        let i = self.view(b)?;
        if self.pending[i]
            || raw[..8] != MAGIC[..]
            || word(raw, 2) != b.map_generation
            || word(raw, 3) != self.sequence[i]
            || word(raw, 7) != 0
            || self.sequence[i] == u64::MAX
        {
            return Err(Error::Protocol);
        }
        Ok(i)
    }
    pub fn body_length(&self, b: Binding, raw: &[u8; 64]) -> Result<usize, Error> {
        self.authenticate(b, raw)?;
        let op = word(raw, 1);
        let n = word(raw, 5);
        if matches!(op, 1 | 8 | 10 | 13 | 16 | 19..=22) {
            if !(1..=255).contains(&n) {
                return Err(Error::Invalid);
            }
            Ok((n as usize).div_ceil(64) * 64)
        } else if op == 17 {
            if n > 4096 {
                return Err(Error::Invalid);
            }
            Ok((n as usize).div_ceil(64) * 64)
        } else if matches!(op, 2..=7 | 9 | 14 | 18 | 23 | 24) {
            Ok(0)
        } else {
            Err(Error::Invalid)
        }
    }
    pub fn validate_exec(
        &mut self,
        b: Binding,
        path: &[u8],
        raw: &[u8; 512],
    ) -> Result<Exec, Error> {
        let i = self.view(b)?;
        if i == 0
            || !self.shell[i]
            || self.pending[i]
            || self.ticket.is_some()
            || !self.descriptions.source.ready
        {
            return Err(Error::Invalid);
        }
        let a = Arguments::parse(raw)?;
        let node = Source::<T>::called_tool(path).ok_or(Error::Remote(-13))?;
        let name = path.strip_prefix(b"/pm/bin/").ok_or(Error::Invalid)?;
        if a.args[0] != name && a.args[0] != path {
            return Err(Error::Remote(-13));
        }
        let mut actual_cwd = [0; 256];
        let n = self
            .descriptions
            .source
            .path(self.cwd[i], &mut actual_cwd)
            .map_err(Error::Remote)?;
        let names: [&[u8]; 10] = [
            b"PATH=",
            b"LC_ALL=",
            b"HOME=",
            b"PWD=",
            b"ROOT=",
            b"TMPDIR=",
            b"SHLVL=",
            b"OLDPWD=",
            b"_=",
            b"LOGNAME=",
        ];
        let mut seen = 0u16;
        for entry in &a.env[..a.envc] {
            let k = names
                .iter()
                .position(|name| entry.starts_with(name))
                .ok_or(Error::Invalid)?;
            if seen & (1 << k) != 0 {
                return Err(Error::Invalid);
            }
            seen |= 1 << k;
            let v = &entry[names[k].len()..];
            let okay = match k {
                0 => v == b"/pm/bin",
                1 => v == b"C",
                2 => v == b"/pm",
                3 => v == &actual_cwd[..n - 1],
                4 => v == b"/pkg",
                5 => v == b"/tmp",
                6 => !v.is_empty() && v.iter().all(u8::is_ascii_digit),
                7 => self
                    .descriptions
                    .source
                    .resolve(self.cwd[i], v)
                    .is_ok_and(Source::<T>::directory),
                _ => v.iter().all(|c| (32..=126).contains(c)),
            };
            if !okay {
                return Err(Error::Remote(-13));
            }
        }
        if seen & 63 != 63 {
            return Err(Error::Invalid);
        }
        let exec = if node == source::SHELL {
            let args = &a.args[..a.argc];
            let check =
                args.len() == 3 && args[1] == b"/pm/mk/check-root.sh" && args[2] == b"state";
            let hash = args.len() == 4
                && args[1] == b"/pm/mk/verify-metadata.sh"
                && args[2] == b"hash-file"
                && self
                    .descriptions
                    .source
                    .resolve(self.cwd[i], args[3])
                    .is_ok_and(|n| n == source::SCRATCH_START || n == source::SCRATCH_START + 1);
            if !check && !hash {
                return Err(Error::Remote(-13));
            }
            Exec::Shell
        } else {
            let member = if node == source::FILES_START { 0 } else { 4 };
            let bytes = self.descriptions.source.contents[member];
            if bytes.is_empty() {
                return Err(Error::Protocol);
            }
            Exec::Tool {
                address: bytes.as_ptr() as usize,
                length: bytes.len(),
            }
        };
        self.ticket = Some((b, exec));
        Ok(exec)
    }
    pub fn exec_refused(&mut self, b: Binding) -> Result<(), Error> {
        self.view(b)?;
        if self.ticket.is_some_and(|t| t.0 != b) {
            return Err(Error::Invalid);
        }
        self.ticket = None;
        Ok(())
    }
    pub fn exec_committed(
        &mut self,
        b: Binding,
        generation: u64,
        exec: Exec,
    ) -> Result<Binding, Error> {
        let i = self.view(b)?;
        if self.ticket != Some((b, exec)) || b.map_generation.checked_add(1) != Some(generation) {
            return Err(Error::Invalid);
        }
        self.descriptions
            .commit_exec_close_in(i)
            .map_err(|_| Error::Protocol)?;
        let next = Binding {
            map_generation: generation,
            ..b
        };
        self.views[i] = Some(next);
        self.shell[i] = exec == Exec::Shell;
        self.sequence[i] = 1;
        self.ticket = None;
        Ok(next)
    }
    fn handle(&self, view: usize, fd: u64) -> Result<(usize, Open, u64), i64> {
        let fd = i32::try_from(fd).map_err(|_| -9i64)?;
        let (_, binding) = self.descriptions.binding_in(view, fd).map_err(failure)?;
        let d = binding.description as usize;
        let description = self.descriptions.descriptions[d].ok_or(-9i64)?;
        Ok((d, description.handle, description.offset))
    }
    fn directory(&self, view: usize, fd: u64) -> Result<u8, i64> {
        if fd == 16 {
            return Ok(self.cwd[view]);
        }
        let (_, handle, _) = self.handle(view, fd)?;
        if Source::<T>::directory(handle.node) {
            Ok(handle.node)
        } else {
            Err(-20)
        }
    }
    fn open_node(&self, node: u8) -> bool {
        self.descriptions
            .descriptions
            .iter()
            .flatten()
            .any(|d| d.handle.node == node)
    }
    fn access(&self, node: u8, mode: u64) -> Result<u64, i64> {
        let m = self.descriptions.source.metadata(node);
        if permissions(&m) & mode != mode {
            Err(-13)
        } else {
            Ok(0)
        }
    }
    pub fn prepare(
        &mut self,
        binding: Binding,
        raw: &[u8; 64],
        workspace: &mut [u8; 4096],
    ) -> Result<([u8; 64], usize), Error> {
        let i = self.authenticate(binding, raw)?;
        let (op, a, b, c) = (word(raw, 1), word(raw, 4), word(raw, 5), word(raw, 6));
        let shape = match op {
            1 => a <= 1 && (1..=255).contains(&b) && c == 0,
            2 | 17 | 18 => a <= 15 && b <= 4096 && c == 0,
            3 => a <= 15 && c <= 2,
            4 => a <= 15 && b <= 15 && c <= 1,
            5 | 14 | 23 | 24 => a <= 15 && b == 0 && c == 0,
            6 => a <= 15 && b <= 1 && c == 0,
            7 => a <= 15 && b <= 15 && c == 0,
            8 => a <= 7 && (1..=255).contains(&b) && c == 0,
            9 => a == 0 && b == 0 && c == 0,
            10 | 13 => a == 0 && (1..=255).contains(&b) && c == 0,
            16 => a <= 16 && (1..=255).contains(&b) && c & !(255 | (0o777 << 16)) == 0,
            19 => a <= 16 && (1..=255).contains(&b) && c & !0o777 == 0,
            20 | 21 => a <= 16 && (1..=255).contains(&b) && c <= 1,
            22 => a <= 16 && (1..=255).contains(&b) && c <= 7,
            _ => false,
        };
        if !shape {
            return Err(Error::Invalid);
        }
        let mut body = 0;
        let result = (|| -> Result<u64, i64> {
            match op {
                1 | 16 => {
                    let dir = if op == 1 {
                        self.cwd[i]
                    } else {
                        self.directory(i, a)?
                    };
                    let (flags, mode) = if op == 1 {
                        (1 | (a << 6), 0)
                    } else {
                        (c & 255, c >> 16)
                    };
                    self.descriptions
                        .open_read_using(i, flags & 64 != 0, |s| {
                            s.open(dir, &workspace[..b as usize], flags, mode)
                                .map_err(Error::Remote)
                        })
                        .map(|n| n as u64)
                        .map_err(failure)
                }
                2 => self
                    .descriptions
                    .read_in(i, a as i32, b as usize, workspace)
                    .map(|n| {
                        body = n;
                        n as u64
                    })
                    .map_err(failure),
                3 => {
                    let seek = match c {
                        0 => Seek::Set(b as i64),
                        1 => Seek::Current(b as i64),
                        _ => Seek::End(b as i64),
                    };
                    self.descriptions
                        .seek_in(i, a as i32, seek)
                        .map_err(failure)
                }
                4 => self
                    .descriptions
                    .duplicate_in(i, a as i32, b as i32, c != 0)
                    .map(|n| n as u64)
                    .map_err(failure),
                5 => self
                    .descriptions
                    .close_in(i, a as i32)
                    .map(|_| 0)
                    .map_err(failure),
                6 => self
                    .descriptions
                    .set_close_on_exec_in(i, a as i32, b != 0)
                    .map(|_| 0)
                    .map_err(failure),
                7 => self
                    .descriptions
                    .replace_in(i, a as i32, b as i32)
                    .map(|n| n as u64)
                    .map_err(failure),
                8 | 10 | 21 | 22 => {
                    let dir = if op <= 10 {
                        self.cwd[i]
                    } else {
                        self.directory(i, a)?
                    };
                    let node = self
                        .descriptions
                        .source
                        .resolve(dir, &workspace[..b as usize])?;
                    if op == 8 || op == 22 {
                        self.access(node, if op == 8 { a } else { c })
                    } else {
                        workspace.fill(0);
                        workspace[..112].copy_from_slice(&self.descriptions.source.metadata(node));
                        body = 112;
                        Ok(u64::from(node) + 1)
                    }
                }
                9 => {
                    workspace.fill(0);
                    body = self.descriptions.source.path(self.cwd[i], workspace)?;
                    Ok(0)
                }
                13 | 23 => {
                    let node = if op == 13 {
                        self.descriptions
                            .source
                            .resolve(self.cwd[i], &workspace[..b as usize])?
                    } else {
                        self.handle(i, a)?.1.node
                    };
                    if !Source::<T>::directory(node) {
                        return Err(-20);
                    }
                    self.access(node, 1)?;
                    self.cwd[i] = node;
                    Ok(0)
                }
                14 => {
                    let (_, handle, _) = self.handle(i, a)?;
                    workspace.fill(0);
                    workspace[..112]
                        .copy_from_slice(&self.descriptions.source.metadata(handle.node));
                    body = 112;
                    Ok(u64::from(handle.node) + 1)
                }
                24 => {
                    let (_, handle, _) = self.handle(i, a)?;
                    Ok(u64::from(handle.read)
                        | u64::from(handle.write) << 1
                        | if handle.append { 32 } else { 0 }
                        | if Source::<T>::directory(handle.node) {
                            128
                        } else {
                            0
                        })
                }
                17 => {
                    let (d, handle, offset) = self.handle(i, a)?;
                    if b == 0 {
                        return Ok(0);
                    }
                    let next =
                        self.descriptions
                            .source
                            .write(handle, offset, &workspace[..b as usize])?;
                    self.descriptions.descriptions[d]
                        .as_mut()
                        .ok_or(-9i64)?
                        .offset = next;
                    Ok(b)
                }
                18 => {
                    let (d, handle, offset) = self.handle(i, a)?;
                    if !handle.read {
                        return Err(-9);
                    }
                    let (n, next) = self.descriptions.source.getdents(
                        handle.node,
                        offset,
                        &mut workspace[..b as usize],
                    )?;
                    self.descriptions.descriptions[d]
                        .as_mut()
                        .ok_or(-9i64)?
                        .offset = next;
                    body = n;
                    Ok(n as u64)
                }
                19 => {
                    let dir = self.directory(i, a)?;
                    // A removed directory keeps its identity until the last open
                    // description closes. The single scratch slot cannot be reused yet.
                    if !self.descriptions.source.scratch_exists && self.open_node(source::PRIVATE) {
                        return Err(-16);
                    }
                    self.descriptions
                        .source
                        .mkdir(dir, &workspace[..b as usize], c)?;
                    Ok(0)
                }
                20 => {
                    let dir = self.directory(i, a)?;
                    let node = self
                        .descriptions
                        .source
                        .resolve(dir, &workspace[..b as usize])?;
                    if c == 0 && self.open_node(node)
                        || c == 1
                            && self
                                .views
                                .iter()
                                .zip(self.cwd)
                                .any(|(v, cwd)| v.is_some() && cwd == node)
                    {
                        return Err(-16);
                    }
                    self.descriptions
                        .source
                        .unlink(dir, &workspace[..b as usize], c != 0)?;
                    Ok(0)
                }
                _ => Err(-38),
            }
        })();
        if self.cleanup().is_some() {
            return Err(Error::Closed);
        }
        let mut reply = [0; 64];
        reply[..8].copy_from_slice(MAGIC);
        put(&mut reply, 2, binding.map_generation);
        put(&mut reply, 3, self.sequence[i]);
        match result {
            Ok(value) => {
                put(&mut reply, 4, value);
                put(&mut reply, 5, body as u64);
            }
            Err(code) => {
                workspace.fill(0);
                body = 0;
                put(&mut reply, 1, code as u64);
            }
        }
        if body == 0 {
            workspace.fill(0);
        }
        self.pending[i] = true;
        Ok((reply, body))
    }
    pub fn delivered(&mut self, b: Binding) -> Result<(), Error> {
        let i = self.view(b)?;
        if !self.pending[i] {
            return Err(Error::Invalid);
        }
        self.sequence[i] = self.sequence[i]
            .checked_add(1)
            .filter(|n| *n != u64::MAX)
            .ok_or(Error::Full)?;
        self.pending[i] = false;
        Ok(())
    }
    pub fn shutdown(
        &mut self,
        verify: impl FnOnce(&mut T) -> Result<(), Error>,
    ) -> Result<[i64; 2], Error> {
        if self.views.iter().any(Option::is_some)
            || self.pending.iter().any(|p| *p)
            || self.ticket.is_some()
            || !self.descriptions.source.clean_scratch()
        {
            return Err(Error::Invalid);
        }
        self.descriptions.source.release()?;
        self.retired = true;
        self.descriptions.source.client.disconnect_checked(verify)
    }
}

#[cfg(test)]
#[path = "query-files-tests.rs"]
mod tests;
