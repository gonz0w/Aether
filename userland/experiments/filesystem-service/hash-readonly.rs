// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! Closed hash-leaf filesystem custody. Applications never receive engine grants.
use core::mem::MaybeUninit;
use filesystem_client::{Client, Handle, Kind, NamespaceMutation};
pub use filesystem_client::{ConnectFailure, Error};
use filesystem_service::Channel;
#[path = "../../../sys-init/prototypes/native-filesystem-session/hash_assets.rs"]
pub mod assets;
#[path = "file-descriptions.rs"]
#[allow(dead_code)]
mod descriptions;
#[path = "hash-paths.rs"]
pub mod paths;
pub use assets::Payload;
use descriptions::{Descriptions, Failure, Seek, Store};
use paths::Node;
pub const MAGIC: &[u8; 8] = b"AEFP0008";
pub const SNAPSHOT_BYTES: usize = assets::TOOL_BYTES;
#[cfg(not(any(fs_package_mawk, native_package_mawk)))]
pub const ARGUMENT_BYTES: usize = 272;
#[cfg(any(fs_package_mawk, native_package_mawk))]
pub const ARGUMENT_BYTES: usize = 400;
#[cfg(any(fs_package_mawk, native_package_mawk))]
#[derive(Clone, Copy, PartialEq, Eq)]
enum Role {
    Record,
    View,
}
#[cfg(any(fs_package_mawk, native_package_mawk))]
impl Role {
    fn permits(self, node: Node) -> bool {
        match self {
            Self::Record => matches!(node, Node::Schema | Node::Record),
            Self::View => matches!(node, Node::View | Node::Database),
        }
    }
}
pub const FRAME: usize = 64;
pub const PAYLOAD: usize = 4096;
pub const SHUTDOWN_REQUESTS: u32 = 7;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Binding {
    pub slot: u8,
    pub process_generation: u8,
    pub handle: u64,
    pub map_generation: u64,
}
impl Binding {
    fn index(self) -> Result<usize, Error> {
        if !(1..=4).contains(&self.slot)
            || !(1..=15).contains(&self.process_generation)
            || self.map_generation == 0
            || self.handle
                != 0xb0000000 | u64::from(self.process_generation) << 8 | u64::from(self.slot + 1)
        {
            return Err(Error::Invalid);
        }
        Ok(self.slot as usize - 1)
    }
}
fn word(raw: &[u8], n: usize) -> u64 {
    u64::from_le_bytes(raw[n * 8..n * 8 + 8].try_into().unwrap())
}
fn put(raw: &mut [u8], n: usize, v: u64) {
    raw[n * 8..n * 8 + 8].copy_from_slice(&v.to_le_bytes());
}
#[cfg(any(fs_package_mawk, native_package_mawk))]
#[inline(never)]
fn mawk_equal(actual: &[u8], expected: &[u8]) -> bool {
    if actual.len() != expected.len() {
        return false;
    }
    // Bounded byte reduction keeps a direct Rust call in the stack graph;
    // variable slice equality otherwise hoists memcmp into an indirect call.
    let mut difference = 0u8;
    for (a, b) in actual.iter().zip(expected) {
        difference |= a ^ b;
    }
    difference == 0
}
#[cfg(any(fs_package_mawk, native_package_mawk))]
pub fn mawk_command(arguments: &[u8; ARGUMENT_BYTES]) -> Option<usize> {
    if word(arguments, 0) != 8 || word(arguments, 1) != 4 {
        return None;
    }
    let string = |index: usize| -> Option<&[u8]> {
        let bytes = &arguments[16 + index * 32..48 + index * 32];
        let end = bytes.iter().position(|b| *b == 0)?;
        if bytes[end..].iter().any(|b| *b != 0) {
            return None;
        }
        Some(&bytes[..end])
    };
    let role = match string(2)? {
        b"mode=record" => Role::Record,
        b"mode=list" => Role::View,
        _ => return None,
    };
    let (expected, schema, data) = match role {
        Role::Record => (
            &b"expected=bytecount"[..],
            &b"/pkg/state-schema.awk"[..],
            &b"/pkg/package.tsv"[..],
        ),
        Role::View => (
            &b"query="[..],
            &b"/pkg/state-views.awk"[..],
            &b"/pkg/database"[..],
        ),
    };
    let values: [&[u8]; 11] = [
        b"-v",
        string(2)?,
        b"-v",
        expected,
        b"-f",
        schema,
        data,
        b"PATH=/pkg",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ];
    let name = string(0)?;
    if !mawk_equal(name, b"awk") && !mawk_equal(name, b"/pkg/awk") {
        return None;
    }
    for (at, expected) in values.iter().enumerate() {
        if !mawk_equal(string(at + 1)?, expected) {
            return None;
        }
    }
    Some(match role {
        Role::Record => 0,
        Role::View => 1,
    })
}
fn permissions(metadata: &[u8; 112]) -> u64 {
    let shift = if word(metadata, 3) == 1000 {
        6
    } else if word(metadata, 4) == 1000 {
        3
    } else {
        0
    };
    (word(metadata, 1) >> shift) & 7
}
fn error(error: Error) -> i64 {
    match error {
        Error::Remote(n) | Error::Transport(n) => n,
        Error::Full => -24,
        Error::Invalid => -22,
        _ => -5,
    }
}
fn failure(error: Failure<Error>) -> i64 {
    match error {
        Failure::BadFd => -9,
        Failure::Full => -24,
        Failure::Invalid => -22,
        Failure::Overflow => -75,
        Failure::Source(e) => self::error(e),
        _ => -5,
    }
}
struct Source<T: Channel> {
    client: Client<T>,
    held: [Option<Handle>; 8],
    metadata: [[u8; 112]; 8],
    payload: Payload<'static>,
    authenticated: bool,
}
impl<T: Channel> Store for Source<T> {
    type Handle = Node;
    type Error = Error;
    type Cleanup = [i64; 2];
    fn open_read(&mut self, name: &[u8]) -> Result<Node, Error> {
        let node = paths::resolve(Node::Root, name).map_err(Error::Remote)?;
        if !self.authenticated || node.directory() || self.held[node as usize].is_none() {
            return Err(Error::Remote(-13));
        }
        Ok(node)
    }
    fn read(
        &mut self,
        node: Node,
        offset: u64,
        length: usize,
        out: &mut [u8; 4096],
    ) -> Result<usize, Error> {
        out.fill(0);
        if !self.authenticated || length > 4096 {
            return Err(Error::Invalid);
        }
        if paths::replay(node) {
            let bytes = self
                .payload
                .bytes(node.asset().ok_or(Error::Invalid)?)
                .map_err(|_| Error::Protocol)?;
            let at = usize::try_from(offset)
                .map_err(|_| Error::Invalid)?
                .min(bytes.len());
            let n = length.min(bytes.len() - at);
            out[..n].copy_from_slice(&bytes[at..at + n]);
            Ok(n)
        } else {
            self.client.read(
                self.held[node as usize].ok_or(Error::Closed)?,
                offset,
                length,
                out,
            )
        }
    }
    fn size(&mut self, node: Node) -> Result<u64, Error> {
        Ok(word(&self.metadata[node as usize], 0))
    }
    // A description owns a local lease of a bootstrap-held immutable handle.
    // Its last close releases that lease; only disconnect consumes the held RPC
    // reference. Fork aliases therefore share offsets without duplicating grants.
    fn close(&mut self, node: Node) -> Result<(), Error> {
        self.held[node as usize].map(|_| ()).ok_or(Error::Closed)
    }
    fn failure_is_fatal(&self, _: Error) -> bool {
        self.client.cleanup().is_some()
    }
    fn retire(&mut self) {
        self.client.abort();
        self.authenticated = false;
    }
    fn disconnect(&mut self) -> Result<[i64; 2], Error> {
        self.client.disconnect_checked(|_| Ok(()))
    }
}
pub struct Files<T: Channel> {
    descriptions: Descriptions<Source<T>, 4>,
    views: [Option<Binding>; 4],
    cwd: [Node; 4],
    shell: [bool; 4],
    #[cfg(any(fs_package_mawk, native_package_mawk))]
    roles: [Option<Role>; 4],
    sequence: [u64; 4],
    pending: [bool; 4],
    ticket: Option<(Binding, Node)>,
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
        // SAFETY: exclusive aligned destination, raw disjoint projections only.
        // Every non-client field is initialized without constructing a large Self
        // temporary; Client publishes only after both exact greetings validate.
        let client = unsafe {
            core::ptr::addr_of_mut!((*pointer).views).write([None; 4]);
            core::ptr::addr_of_mut!((*pointer).cwd).write([Node::Pkg; 4]);
            core::ptr::addr_of_mut!((*pointer).shell).write([false; 4]);
            #[cfg(any(fs_package_mawk, native_package_mawk))]
            core::ptr::addr_of_mut!((*pointer).roles).write([None; 4]);
            core::ptr::addr_of_mut!((*pointer).sequence).write([1; 4]);
            core::ptr::addr_of_mut!((*pointer).pending).write([false; 4]);
            core::ptr::addr_of_mut!((*pointer).ticket).write(None);
            core::ptr::addr_of_mut!((*pointer).retired).write(false);
            let desc = &mut *core::ptr::addr_of_mut!((*pointer).descriptions)
                .cast::<MaybeUninit<Descriptions<Source<T>, 4>>>();
            let source = Descriptions::prepare_in_place(desc).as_mut_ptr();
            core::ptr::addr_of_mut!((*source).held).write([None; 8]);
            core::ptr::addr_of_mut!((*source).metadata).write([[0; 112]; 8]);
            core::ptr::addr_of_mut!((*source).payload).write(payload);
            core::ptr::addr_of_mut!((*source).authenticated).write(false);
            &mut *core::ptr::addr_of_mut!((*source).client).cast::<MaybeUninit<Client<T>>>()
        };
        Client::connect_home_in_place(client, channel, epoch)?;
        // SAFETY: all fields, including the sole Client, are now initialized.
        let files = unsafe { slot.assume_init_mut() };
        let source = &mut files.descriptions.source;
        source.held[0] = Some(source.client.root().map_err(|error| ConnectFailure {
            error,
            cleanup: source.client.abort(),
        })?);
        source.held[1] = Some(source.client.home().map_err(|error| ConnectFailure {
            error,
            cleanup: source.client.abort(),
        })?);
        Ok(files)
    }
    pub fn configure(&mut self, f: impl FnOnce(&mut T) -> Result<(), Error>) -> Result<(), Error> {
        self.descriptions.source.client.configure_channel(f)
    }
    pub fn cleanup(&self) -> Option<[i64; 2]> {
        self.descriptions.source.client.cleanup()
    }
    pub fn abort(&mut self) -> [i64; 2] {
        self.retired = true;
        self.descriptions.source.authenticated = false;
        self.descriptions.source.client.abort()
    }
    fn handle(&self, node: Node) -> Result<Handle, Error> {
        self.descriptions.source.held[node as usize].ok_or(Error::Closed)
    }
    fn bind(&mut self, node: Node, rights: u8) -> Result<(), Error> {
        let parent = self.handle(node.parent())?;
        let name = node
            .path()
            .rsplit(|b| *b == b'/')
            .next()
            .ok_or(Error::Invalid)?;
        let entry = self
            .descriptions
            .source
            .client
            .lookup(parent, name, rights)?;
        if (entry.kind == Kind::Directory) != node.directory() {
            return Err(Error::Protocol);
        }
        self.descriptions.source.held[node as usize] = Some(entry.handle);
        Ok(())
    }
    fn metadata(&mut self, node: Node) -> Result<(), Error> {
        let raw = self
            .descriptions
            .source
            .client
            .hash_metadata(self.handle(node)?)?;
        let expected_mode = if node.directory() {
            0o040700
        } else if paths::executable(node) {
            0o100700
        } else {
            0o100600
        };
        if node != Node::Root
            && (word(&raw, 1) != expected_mode
                || word(&raw, 3) != 1000
                || word(&raw, 4) != 1000
                || (!node.directory() && word(&raw, 2) != 1))
        {
            return Err(Error::Protocol);
        }
        if node == Node::Root && word(&raw, 1) & 0o170000 != 0o040000 {
            return Err(Error::Protocol);
        }
        if let Some(id) = node.asset() {
            if word(&raw, 0)
                != self
                    .descriptions
                    .source
                    .payload
                    .bytes(id)
                    .map_err(|_| Error::Protocol)?
                    .len() as u64
            {
                return Err(Error::Protocol);
            }
        }
        self.descriptions.source.metadata[node as usize] = raw;
        Ok(())
    }
    fn compare(&mut self, node: Node, workspace: &mut [u8; 4096]) -> Result<(), Error> {
        let expected = self
            .descriptions
            .source
            .payload
            .bytes(node.asset().ok_or(Error::Invalid)?)
            .map_err(|_| Error::Protocol)?;
        let handle = self.handle(node)?;
        // This profile has already checked lookup kind and full held metadata.
        // Keep the historical hash sequence unchanged.
        #[cfg(not(any(fs_package_mawk, native_package_mawk)))]
        {
            let entry = self.descriptions.source.client.stat(handle)?;
            if entry.kind != Kind::File || entry.size != expected.len() as u64 {
                return Err(Error::Protocol);
            }
        }
        for (i, chunk) in expected.chunks(4096).enumerate() {
            let n = self.descriptions.source.client.read(
                handle,
                (i * 4096) as u64,
                chunk.len(),
                workspace,
            )?;
            if n != chunk.len() || workspace[..n] != *chunk {
                workspace.fill(0);
                return Err(Error::Protocol);
            }
        }
        if self
            .descriptions
            .source
            .client
            .read(handle, expected.len() as u64, 1, workspace)?
            != 0
        {
            return Err(Error::Protocol);
        }
        workspace.fill(0);
        Ok(())
    }
    /// Cold boot authenticates actual objects/metadata/EOF before exposing views.
    /// CWD strings below are accepted only after the held-directory paths match.
    pub fn cold(&mut self, workspace: &mut [u8; 4096]) -> Result<(), Error> {
        for &node in paths::DIRECTORIES[2..].iter().chain(paths::FILES.iter()) {
            self.bind(node, if node.directory() { 19 } else { 18 })?;
        }
        for &node in paths::DIRECTORIES.iter().chain(paths::FILES.iter()) {
            self.metadata(node)?;
        }
        for &node in paths::DIRECTORIES {
            let mut path = [0; 256];
            let n = self
                .descriptions
                .source
                .client
                .directory_path(self.handle(node)?, &mut path)?;
            if n != node.path().len() + 1 || path[..n - 1] != *node.path() || path[n - 1] != 0 {
                return Err(Error::Protocol);
            }
        }
        for &node in paths::FILES {
            self.compare(node, workspace)?;
        }
        self.descriptions.source.authenticated = true;
        Ok(())
    }
    pub fn seed(&mut self, workspace: &mut [u8; 4096]) -> Result<usize, Error> {
        for &node in &paths::DIRECTORIES[2..] {
            let parent = self.handle(Node::Pkg)?;
            let name = node.path().rsplit(|b| *b == b'/').next().unwrap();
            self.descriptions
                .source
                .client
                .namespace(parent, NamespaceMutation::MakeDirectory(name))
                .map_err(|f| f.error)?;
            self.bind(node, 31)?;
        }
        for &node in paths::FILES {
            let parent = self.handle(node.parent())?;
            let name = node.path().rsplit(|b| *b == b'/').next().unwrap();
            self.descriptions
                .source
                .client
                .namespace(parent, NamespaceMutation::Create(name))
                .map_err(|f| f.error)?;
            self.bind(node, 22)?;
        }
        for &node in paths::FILES {
            let bytes = self
                .descriptions
                .source
                .payload
                .bytes(node.asset().unwrap())
                .map_err(|_| Error::Protocol)?;
            for (i, chunk) in bytes.chunks(4096).enumerate() {
                workspace.fill(0);
                workspace[..chunk.len()].copy_from_slice(chunk);
                self.descriptions
                    .source
                    .client
                    .write(
                        self.handle(node)?,
                        (i * 4096) as u64,
                        &workspace[..chunk.len()],
                    )
                    .map_err(|f| f.error)?;
            }
        }
        workspace.fill(0);
        Ok(self.descriptions.source.payload.seed_mutations())
    }
    pub fn admit_root(&mut self, binding: Binding) -> Result<(), Error> {
        if binding.index()? != 0
            || binding.process_generation != 1
            || self.views[0].is_some()
            || !self.descriptions.source.authenticated
        {
            return Err(Error::Invalid);
        }
        self.views[0] = Some(binding);
        self.shell[0] = true;
        self.cwd[0] = Node::Pkg;
        Ok(())
    }
    fn view(&self, binding: Binding) -> Result<usize, Error> {
        let i = binding.index()?;
        if self.retired || self.views[i] != Some(binding) {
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
    pub fn cwd_path(&self, binding: Binding) -> Result<&'static [u8], Error> {
        Ok(self.cwd[self.view(binding)?].path())
    }
    pub fn body_length(&self, binding: Binding, raw: &[u8; 64]) -> Result<usize, Error> {
        let i = self.view(binding)?;
        if self.pending[i]
            || raw[..8] != MAGIC[..]
            || word(raw, 2) != binding.map_generation
            || word(raw, 3) != self.sequence[i]
            || word(raw, 7) != 0
        {
            return Err(Error::Protocol);
        }
        let op = word(raw, 1);
        let n = word(raw, 5);
        if matches!(op, 1 | 8 | 10 | 13) {
            if !(1..=255).contains(&n) {
                return Err(Error::Invalid);
            }
            Ok((n as usize).div_ceil(64) * 64)
        } else if matches!(op, 2..=7 | 9 | 14) {
            Ok(0)
        } else {
            Err(Error::Invalid)
        }
    }
    /// Validate the complete fixed exec request before lookup, snapshot or kernel effects.
    #[cfg(not(any(fs_package_mawk, native_package_mawk)))]
    pub fn validate_exec(
        &self,
        binding: Binding,
        path: &[u8],
        arguments: &[u8; ARGUMENT_BYTES],
    ) -> Result<(), Error> {
        let i = self.view(binding)?;
        if binding.slot == 1 || !self.shell[i] || word(arguments, 0) != 2 || word(arguments, 1) != 4
        {
            return Err(Error::Remote(-13));
        }
        let dirname = path == b"/pkg/bin/dirname";
        if !dirname && path != b"/pkg/bin/sha256sum" {
            return Err(Error::Remote(-13));
        }
        let strings = |index: usize| -> Result<&[u8], Error> {
            let bytes = &arguments[16 + index * 32..48 + index * 32];
            let end = bytes.iter().position(|b| *b == 0).ok_or(Error::Invalid)?;
            if bytes[end..].iter().any(|b| *b != 0) {
                return Err(Error::Invalid);
            }
            Ok(&bytes[..end])
        };
        let name = if dirname {
            &b"dirname"[..]
        } else {
            &b"sha256sum"[..]
        };
        if ![name, path].contains(&strings(0)?)
            || strings(1)?
                != if dirname {
                    &b"mk/verify-metadata.sh"[..]
                } else {
                    &b"/pkg/input"[..]
                }
            || !strings(2)?.is_empty()
            || !strings(3)?.is_empty()
            || strings(4)? != b"PATH=/pkg/bin"
            || strings(5)? != b"LC_ALL=C"
            || strings(6)? != b"HOME=/pkg"
        {
            return Err(Error::Remote(-13));
        }
        let pwd = strings(7)?;
        let cwd = self.cwd[i].path();
        if pwd.len() != 4 + cwd.len() || &pwd[..4] != b"PWD=" || &pwd[4..] != cwd {
            return Err(Error::Remote(-13));
        }
        Ok(())
    }
    #[cfg(any(fs_package_mawk, native_package_mawk))]
    fn exec_role(
        &self,
        binding: Binding,
        path: &[u8],
        arguments: &[u8; ARGUMENT_BYTES],
    ) -> Result<Role, Error> {
        let i = self.view(binding)?;
        if binding.slot == 1
            || !self.shell[i]
            || path != b"/pkg/awk"
            || word(arguments, 0) != 8
            || word(arguments, 1) != 4
            || self.cwd[i] != Node::Pkg
        {
            return Err(Error::Remote(-13));
        }
        match mawk_command(arguments) {
            Some(0) => Ok(Role::Record),
            Some(1) => Ok(Role::View),
            _ => Err(Error::Remote(-13)),
        }
    }
    #[cfg(any(fs_package_mawk, native_package_mawk))]
    pub fn validate_exec(
        &self,
        binding: Binding,
        path: &[u8],
        arguments: &[u8; ARGUMENT_BYTES],
    ) -> Result<(), Error> {
        self.exec_role(binding, path, arguments).map(|_| ())
    }
    pub fn file_view(&self, binding: Binding) -> Result<(u16, u16), Error> {
        self.descriptions
            .file_view_in(self.view(binding)?)
            .map_err(|_| Error::Protocol)
    }
    pub fn settle(&mut self, binding: Binding) -> Result<(), Error> {
        let i = self.view(binding)?;
        self.descriptions
            .settle_view(i)
            .map_err(|_| Error::Protocol)?;
        self.views[i] = None;
        self.pending[i] = false;
        self.shell[i] = false;
        #[cfg(any(fs_package_mawk, native_package_mawk))]
        {
            self.roles[i] = None;
        }
        Ok(())
    }
    /// Fresh full persisted comparison on each execution attempt. This creates
    /// one private ticket, never a reusable executable validation certificate.
    pub fn snapshot_tool(
        &mut self,
        binding: Binding,
        path: &[u8],
        image: &mut [u8; SNAPSHOT_BYTES],
        workspace: &mut [u8; 4096],
        remaining: u32,
    ) -> Result<usize, Error> {
        image.fill(0);
        let i = self.view(binding)?;
        let node = paths::resolve(self.cwd[i], path).map_err(Error::Remote)?;
        if !self.shell[i] || !paths::executable(node) || self.ticket.is_some() {
            return Err(Error::Remote(-13));
        }
        let bytes = self
            .descriptions
            .source
            .payload
            .bytes(node.asset().unwrap())
            .map_err(|_| Error::Protocol)?;
        if remaining < (bytes.len().div_ceil(4096) + 6) as u32 + SHUTDOWN_REQUESTS {
            return Err(Error::Remote(-28));
        }
        self.ticket = Some((binding, node));
        let parent = self.handle(node.parent())?;
        let name = node.path().rsplit(|b| *b == b'/').next().unwrap();
        let entry = match self.descriptions.source.client.lookup(parent, name, 18) {
            Ok(entry) => entry,
            Err(error) => {
                self.ticket = None;
                return Err(error);
            }
        };
        let handle = entry.handle;
        let result = (|| {
            if entry.kind != Kind::File || entry.size != bytes.len() as u64 {
                return Err(Error::Protocol);
            }
            let first = self.descriptions.source.client.stat(handle)?;
            let meta = self.descriptions.source.client.hash_metadata(handle)?;
            if first.kind != Kind::File
                || first.size != bytes.len() as u64
                || meta[..48] != self.descriptions.source.metadata[node as usize][..48]
            {
                return Err(Error::Protocol);
            }
            for (index, chunk) in bytes.chunks(4096).enumerate() {
                let at = index * 4096;
                let n = self.descriptions.source.client.read(
                    handle,
                    at as u64,
                    chunk.len(),
                    workspace,
                )?;
                if n != chunk.len() || workspace[..n] != *chunk {
                    return Err(Error::Protocol);
                }
                image[at..at + n].copy_from_slice(&workspace[..n]);
            }
            if self
                .descriptions
                .source
                .client
                .read(handle, bytes.len() as u64, 1, workspace)?
                != 0
            {
                return Err(Error::Protocol);
            }
            let last = self.descriptions.source.client.stat(handle)?;
            if last.kind != Kind::File || last.size != bytes.len() as u64 {
                return Err(Error::Protocol);
            }
            Ok(bytes.len())
        })();
        let closed = if self.cleanup().is_none() {
            self.descriptions.source.client.close(handle)
        } else {
            Err(Error::Closed)
        };
        workspace.fill(0);
        match (result, closed) {
            (Ok(n), Ok(())) => Ok(n),
            (a, b) => {
                image.fill(0);
                self.ticket = None;
                Err(a.err().or(b.err()).unwrap_or(Error::Protocol))
            }
        }
    }
    pub fn exec_refused(&mut self, binding: Binding) -> Result<(), Error> {
        self.view(binding)?;
        if self.ticket.is_none() || self.ticket.is_some_and(|(b, _)| b == binding) {
            self.ticket = None;
            Ok(())
        } else {
            Err(Error::Invalid)
        }
    }
    pub fn exec_committed(
        &mut self,
        binding: Binding,
        generation: u64,
        #[cfg(any(fs_package_mawk, native_package_mawk))] arguments: &[u8; ARGUMENT_BYTES],
    ) -> Result<Binding, Error> {
        let i = self.view(binding)?;
        if !self.ticket.is_some_and(|(b, _)| b == binding)
            || binding.map_generation.checked_add(1) != Some(generation)
        {
            return Err(Error::Invalid);
        }
        #[cfg(any(fs_package_mawk, native_package_mawk))]
        let role = self.exec_role(binding, b"/pkg/awk", arguments)?;
        self.ticket = None;
        self.descriptions
            .commit_exec_close_in(i)
            .map_err(|_| Error::Protocol)?;
        for fd in 3..16 {
            if let Ok((_, slot)) = self.descriptions.binding_in(i, fd) {
                if self.descriptions.descriptions[slot.description as usize].is_some_and(|d| {
                    #[cfg(not(any(fs_package_mawk, native_package_mawk)))]
                    {
                        d.handle != Node::Input
                    }
                    #[cfg(any(fs_package_mawk, native_package_mawk))]
                    {
                        !role.permits(d.handle)
                    }
                }) {
                    self.descriptions
                        .close_in(i, fd)
                        .map_err(|_| Error::Protocol)?;
                }
            }
        }
        let next = Binding {
            map_generation: generation,
            ..binding
        };
        self.views[i] = Some(next);
        self.sequence[i] = 1;
        self.shell[i] = false;
        #[cfg(any(fs_package_mawk, native_package_mawk))]
        {
            self.roles[i] = Some(role);
        }
        Ok(next)
    }
    fn node(&self, view: usize, name: &[u8]) -> Result<Node, i64> {
        let node = paths::resolve(self.cwd[view], name)?;
        if !self.shell[view] {
            #[cfg(not(any(fs_package_mawk, native_package_mawk)))]
            let permitted = node == Node::Input;
            #[cfg(any(fs_package_mawk, native_package_mawk))]
            let permitted = self.roles[view].is_some_and(|role| role.permits(node));
            if !permitted {
                return Err(-13);
            }
        }
        Ok(node)
    }
    pub fn prepare(
        &mut self,
        binding: Binding,
        raw: &[u8; 64],
        workspace: &mut [u8; 4096],
    ) -> Result<([u8; 64], usize), Error> {
        let i = self.view(binding)?;
        if self.pending[i]
            || raw[..8] != MAGIC[..]
            || word(raw, 2) != binding.map_generation
            || word(raw, 3) != self.sequence[i]
            || word(raw, 7) != 0
        {
            return Err(Error::Protocol);
        }
        let (op, a, b, c) = (word(raw, 1), word(raw, 4), word(raw, 5), word(raw, 6));
        let shape = match op {
            1 => a <= 1 && (1..=255).contains(&b) && c == 0,
            2 => b <= 4096 && c == 0,
            3 => c <= 2,
            4 => b <= 15 && c <= 1,
            5 => b == 0 && c == 0,
            6 => b <= 1 && c == 0,
            7 => c == 0,
            8 => a <= 7 && (1..=255).contains(&b) && c == 0,
            9 => a == 0 && b == 0 && c == 0,
            10 | 13 => a == 0 && (1..=255).contains(&b) && c == 0,
            14 => b == 0 && c == 0,
            _ => false,
        };
        if !shape {
            return Err(Error::Invalid);
        }
        let mut body = 0;
        let result = (|| -> Result<u64, i64> {
            match op {
                1 => {
                    let node = self.node(i, &workspace[..b as usize])?;
                    if node.directory() {
                        return Err(-21);
                    }
                    self.descriptions
                        .open_read_in(i, node.path(), a != 0)
                        .map(|fd| fd as u64)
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
                    .map(|fd| fd as u64)
                    .map_err(failure),
                5 => self
                    .descriptions
                    .close_in(i, a as i32)
                    .map(|()| 0)
                    .map_err(failure),
                6 => self
                    .descriptions
                    .set_close_on_exec_in(i, a as i32, b != 0)
                    .map(|()| 0)
                    .map_err(failure),
                7 => self
                    .descriptions
                    .replace_in(i, a as i32, b as i32)
                    .map(|fd| fd as u64)
                    .map_err(failure),
                8 | 10 => {
                    let node = self.node(i, &workspace[..b as usize])?;
                    let metadata = self.descriptions.source.metadata[node as usize];
                    if op == 8 {
                        let permissions = permissions(&metadata);
                        if a & 2 != 0 || permissions & a != a {
                            return Err(-13);
                        }
                        Ok(0)
                    } else {
                        workspace.fill(0);
                        workspace[..112].copy_from_slice(&metadata);
                        body = 112;
                        Ok(node as u64 + 1)
                    }
                }
                9 => {
                    let path = self.cwd[i].path();
                    workspace.fill(0);
                    workspace[..path.len()].copy_from_slice(path);
                    body = path.len() + 1;
                    Ok(0)
                }
                13 => {
                    if !self.shell[i] {
                        return Err(-13);
                    }
                    let node = self.node(i, &workspace[..b as usize])?;
                    if !node.directory() {
                        return Err(-20);
                    }
                    if permissions(&self.descriptions.source.metadata[node as usize]) & 1 == 0 {
                        return Err(-13);
                    }
                    self.cwd[i] = node;
                    Ok(0)
                }
                14 => {
                    let (_, slot) = self.descriptions.binding_in(i, a as i32).map_err(failure)?;
                    let node = self.descriptions.descriptions[slot.description as usize]
                        .ok_or(-9)?
                        .handle;
                    workspace.fill(0);
                    workspace[..112]
                        .copy_from_slice(&self.descriptions.source.metadata[node as usize]);
                    body = 112;
                    Ok(node as u64 + 1)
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
    pub fn delivered(&mut self, binding: Binding) -> Result<(), Error> {
        let i = self.view(binding)?;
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
            || self.pending.iter().any(|v| *v)
            || self.ticket.is_some()
        {
            return Err(Error::Invalid);
        }
        for index in (2..8).rev() {
            if let Some(handle) = self.descriptions.source.held[index].take() {
                self.descriptions.source.client.close(handle)?;
            }
        }
        self.retired = true;
        self.descriptions.source.authenticated = false;
        self.descriptions.source.client.disconnect_checked(verify)
    }
}

#[cfg(test)]
mod binding_tests {
    use super::*;
    #[test]
    fn kernel_generation_is_independent_of_file_epoch() {
        for slot in 2..=4 {
            let b = Binding {
                slot,
                process_generation: 1,
                handle: 0xb0000100 | u64::from(slot + 1),
                map_generation: u64::from(slot) + 8,
            };
            assert_eq!(b.index(), Ok(slot as usize - 1));
            assert_eq!(
                Binding {
                    process_generation: 2,
                    ..b
                }
                .index(),
                Err(Error::Invalid)
            );
            assert_eq!(
                Binding {
                    handle: b.handle ^ 0x100,
                    ..b
                }
                .index(),
                Err(Error::Invalid)
            );
        }
    }
    #[test]
    fn readonly_permissions_use_actual_identity_classes() {
        let mut raw = [0; 112];
        put(&mut raw, 1, 0o040755);
        put(&mut raw, 3, 0);
        put(&mut raw, 4, 0);
        assert_eq!(permissions(&raw), 5);
        put(&mut raw, 3, 1000);
        assert_eq!(permissions(&raw), 7);
        put(&mut raw, 1, 0o100600);
        assert_eq!(permissions(&raw), 6);
    }
}
#[cfg(all(test, not(any(fs_package_mawk, native_package_mawk))))]
#[path = "hash-readonly-tests.rs"]
mod consumer_tests;

#[cfg(all(test, any(fs_package_mawk, native_package_mawk)))]
#[path = "mawk-readonly-tests.rs"]
mod mawk_tests;
