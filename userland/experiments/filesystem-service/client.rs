// SPDX-License-Identifier: BSD-2-Clause
//! Capability-scoped AF07/08/09 client; authenticated provisioning is external.
#![no_std]
use filesystem_service::{put, word, Channel, Message, FRAME, MAGIC};

/// Build selection only; never peer negotiation or native authority.
pub const HOME_GRANTS: bool = cfg!(fs_home_wire);
const _: () = assert!(
    HOME_GRANTS == matches!(MAGIC, b"AFSRPC09"),
    "home client/service selection mismatch"
);
#[cfg(all(fs_home_wire, not(fs_directory_contexts)))]
compile_error!("fs_home_wire requires directory contexts");

#[cfg(all(fs_home_in_place, not(all(fs_home_wire, fs_in_place))))]
compile_error!("home in-place client requires home wire and in-place");

pub const MAX_READ: usize = 4096;
const SLOTS: usize = 16;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Invalid,
    Closed,
    Full,
    Protocol,
    Transport(i64),
    Remote(i64),
}
type Result<T> = core::result::Result<T, Error>;

/// Connection-scoped label, never native authority. Epochs must not be reused.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Handle {
    epoch: u64,
    token: u64,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Directory,
    File,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Entry {
    pub handle: Handle,
    pub kind: Kind,
    pub size: u64,
}
#[derive(Clone, Copy)]
struct Binding {
    entry: Entry,
    rights: u8,
}
#[derive(Debug, PartialEq, Eq)]
pub struct ConnectFailure {
    pub error: Error,
    pub cleanup: [i64; 2],
}

/// Owns both endpoint-close obligations after entry, including bad provisioning.
/// Exclusive synchronous calls; no automatic reconnect, retransmit or live Owner.
/// Channel must bound each operation and close BOTH endpoints independently.
pub struct Client<T: Channel> {
    channel: T,
    epoch: u64,
    bindings: [Option<Binding>; SLOTS],
    next: u64,
    cleanup: Option<[i64; 2]>,
}
#[cfg(fs_package_query)]
fn valid_query_listing(raw: &[u8]) -> bool {
    if raw.len() < 8 || raw[4..8] != [0; 4] { return false; }
    let count = u32::from_le_bytes(raw[..4].try_into().unwrap()) as usize;
    if count > 16 { return false; }
    let mut used = [&[][..]; 16];
    let mut entries = &raw[8..];
    for i in 0..count {
        if entries.len() < 4 { return false; }
        let length = u16::from_le_bytes(entries[..2].try_into().unwrap()) as usize;
        if !(1..=255).contains(&length) || entries.len() < 4 + length
            || !matches!(entries[2], 1 | 2 | 4 | 6 | 8 | 10 | 12) || entries[3] != 0
        { return false; }
        let name = &entries[4..4 + length];
        if name == b"." || name == b".." || name.iter().any(|b| *b == 0 || *b == b'/')
            || used[..i].contains(&name) { return false; }
        used[i] = name;
        entries = &entries[4 + length..];
    }
    entries.is_empty()
}

impl<T: Channel> Client<T> {
    pub fn connect(
        channel: T,
        epoch: u64,
        rights: u8,
    ) -> core::result::Result<Self, ConnectFailure> {
        let mut client = Self {
            channel,
            epoch,
            bindings: [None; SLOTS],
            next: 2,
            cleanup: None,
        };
        client.greet(rights)?;
        Ok(client)
    }

    fn greet(&mut self, rights: u8) -> core::result::Result<(), ConnectFailure> {
        let result = (|| {
            if cfg!(fs_home_wire)
                || self.epoch == 0
                || rights == 0
                || rights & !3 != 0
                || MAGIC
                    != if cfg!(fs_directory_contexts) {
                        b"AFSRPC08"
                    } else {
                        b"AFSRPC07"
                    }
            {
                return Err(Error::Invalid);
            }
            let frame = self.receive()?;
            self.status(&frame)?;
            let entry = self.entry(&frame, 1)?;
            if entry.kind != Kind::Directory {
                return Err(Error::Protocol);
            }
            self.bindings[0] = Some(Binding { entry, rights });
            Ok(())
        })();
        if let Err(error) = result {
            self.shutdown();
            // shutdown always records both close outcomes before returning.
            return Err(ConnectFailure {
                error,
                cleanup: self.cleanup.unwrap_or([-5; 2]),
            });
        }
        Ok(())
    }

    /// Initialize directly in exclusive uninitialized storage. On returned error
    /// both closes are attempted and the channel is dropped; Self is not usable.
    #[cfg(fs_in_place)]
    pub fn connect_in_place(
        slot: &mut core::mem::MaybeUninit<Self>,
        channel: T,
        epoch: u64,
        rights: u8,
    ) -> core::result::Result<&mut Self, ConnectFailure> {
        let client = Self::initialize_in_place(slot, channel, epoch, 2);
        if let Err(error) = client.greet(rights) {
            // SAFETY: every Client field is valid, greet already recorded both
            // close results, and no borrow escapes this failure. Drop T once.
            unsafe { core::ptr::drop_in_place(client) };
            return Err(error);
        }
        Ok(client)
    }

    // All fields are valid before this internal reference exists. Greeting
    // admission remains the public constructor's fallible publication boundary.
    #[cfg(fs_in_place)]
    fn initialize_in_place(
        slot: &mut core::mem::MaybeUninit<Self>,
        channel: T,
        epoch: u64,
        next: u64,
    ) -> &mut Self {
        let pointer = slot.as_mut_ptr();
        // SAFETY: exclusive aligned storage; raw projections form no Self
        // reference. Each array element and field is valid before publication.
        // Channel moves last, after infallible scalar writes; no owning field is
        // abandoned by a returned error. No padding is read as initialized bytes.
        unsafe {
            for index in 0..SLOTS {
                core::ptr::addr_of_mut!((*pointer).bindings)
                    .cast::<Option<Binding>>()
                    .add(index)
                    .write(None);
            }
            core::ptr::addr_of_mut!((*pointer).epoch).write(epoch);
            core::ptr::addr_of_mut!((*pointer).next).write(next);
            core::ptr::addr_of_mut!((*pointer).cleanup).write(None);
            core::ptr::addr_of_mut!((*pointer).channel).write(channel);
            slot.assume_init_mut()
        }
    }

    /// Trusted sole owner configures only its transport under exclusive admission.
    /// The callback cannot return a channel loan. No protocol operation, replay,
    /// authority change or reconnection is performed by this method.
    pub fn configure_channel(
        &mut self,
        configure: impl FnOnce(&mut T) -> Result<()>,
    ) -> Result<()> {
        self.active()?;
        configure(&mut self.channel)
    }
    fn active(&self) -> Result<()> {
        if self.cleanup.is_some() {
            Err(Error::Closed)
        } else {
            Ok(())
        }
    }
    fn shutdown(&mut self) {
        if self.cleanup.is_none() {
            self.bindings.fill(None);
            self.cleanup = Some(self.channel.close());
        }
    }
    fn fatal<R>(&mut self, error: Error) -> Result<R> {
        self.shutdown();
        Err(error)
    }
    /// Consume local endpoint obligations once, without a disconnect/replay.
    /// Does not establish server detach, export or native reclaim.
    pub fn abort(&mut self) -> [i64; 2] {
        self.shutdown();
        self.cleanup.unwrap_or([-5; 2])
    }
    pub fn cleanup(&self) -> Option<[i64; 2]> {
        self.cleanup
    }
    pub fn root(&self) -> Result<Handle> {
        self.active()?;
        self.bindings[0]
            .map(|b| b.entry.handle)
            .ok_or(Error::Closed)
    }
    fn binding(&self, handle: Handle) -> Result<(usize, Binding)> {
        self.active()?;
        self.bindings
            .iter()
            .enumerate()
            .find_map(|(i, b)| b.filter(|b| b.entry.handle == handle).map(|b| (i, b)))
            .ok_or(Error::Invalid)
    }
    fn request(&self, opcode: u64, token: u64) -> Message {
        let mut frame = [0; FRAME];
        frame[..8].copy_from_slice(MAGIC);
        put(&mut frame, 1, opcode);
        put(&mut frame, 2, self.epoch);
        put(&mut frame, 3, token);
        frame
    }
    fn send(&mut self, frame: &Message) -> Result<()> {
        match self.channel.send(frame) {
            Ok(()) => Ok(()),
            Err(code) => self.fatal(Error::Transport(code)),
        }
    }
    fn receive(&mut self) -> Result<Message> {
        let mut frame = [0; FRAME];
        match self.channel.receive(&mut frame) {
            Ok(()) => Ok(frame),
            Err(code) => self.fatal(Error::Transport(code)),
        }
    }
    fn status(&mut self, frame: &Message) -> Result<()> {
        if frame[..8] != MAGIC[..] || word(frame, 2) != self.epoch {
            return self.fatal(Error::Protocol);
        }
        let code = word(frame, 1) as i64;
        if code == 0 {
            return Ok(());
        }
        // The only nonzero error payload valid for these read-only operations
        // is the server's uncertain/invalid-completion marker3 on EIO.
        let uncertain = code == -5
            && word(frame, 6) == 3
            && frame[24..48].iter().all(|&b| b == 0)
            && frame[56..].iter().all(|&b| b == 0);
        if !(-i64::from(i32::MAX)..0).contains(&code)
            || (!uncertain && frame[24..].iter().any(|&b| b != 0))
        {
            return self.fatal(Error::Protocol);
        }
        if code == -5 || code == -9 {
            return self.fatal(Error::Remote(code));
        }
        Err(Error::Remote(code))
    }
    fn exchange(&mut self, frame: &Message) -> Result<Message> {
        self.send(frame)?;
        let reply = self.receive()?;
        self.status(&reply)?;
        Ok(reply)
    }
    fn entry(&mut self, frame: &Message, token: u64) -> Result<Entry> {
        let kind = match word(frame, 4) {
            1 => Kind::Directory,
            2 => Kind::File,
            _ => return self.fatal(Error::Protocol),
        };
        if word(frame, 3) != token || frame[48..].iter().any(|&b| b != 0) {
            return self.fatal(Error::Protocol);
        }
        Ok(Entry {
            handle: Handle {
                epoch: self.epoch,
                token,
            },
            kind,
            size: word(frame, 5),
        })
    }

    /// Pure local admission for a following lookup; sends no request and reserves nothing.
    pub fn preflight_lookup(&self, directory: Handle, name: &[u8], rights: u8) -> Result<()> {
        let (_, parent) = self.binding(directory)?;
        if parent.entry.kind != Kind::Directory
            || parent.rights & 1 == 0
            || rights == 0
            || rights & !parent.rights != 0
            || name.is_empty()
            || name.len() > 255
            || name == b"."
            || name == b".."
            || name.iter().any(|&b| b == 0 || b == b'/')
        {
            return Err(Error::Invalid);
        }
        if !self.bindings.iter().any(Option::is_none) || self.next.checked_add(1).is_none() {
            return Err(Error::Full);
        }
        Ok(())
    }

    /// One component relative to a retained directory, attenuated to its grant.
    /// Old roots permit LOOKUP1/READ2; AF09 home also permits WRITE4/MUTATE_DIR8.
    pub fn lookup(&mut self, directory: Handle, name: &[u8], rights: u8) -> Result<Entry> {
        self.preflight_lookup(directory, name, rights)?;
        let slot = self
            .bindings
            .iter()
            .position(Option::is_none)
            .ok_or(Error::Full)?;
        let next = self.next.checked_add(1).ok_or(Error::Full)?;
        let mut request = self.request(1, directory.token);
        put(&mut request, 4, u64::from(rights));
        put(&mut request, 5, name.len() as u64);
        self.send(&request)?;
        for chunk in name.chunks(FRAME) {
            let mut frame = [0; FRAME];
            frame[..chunk.len()].copy_from_slice(chunk);
            self.send(&frame)?;
        }
        let reply = self.receive()?;
        self.status(&reply)?;
        let entry = self.entry(&reply, self.next)?;
        self.bindings[slot] = Some(Binding { entry, rights });
        self.next = next;
        Ok(entry)
    }
    /// Read established engine UTC. The live session confers observation only.
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    pub fn realtime(&mut self) -> Result<(u64, u64)> {
        self.active()?;
        let reply = self.exchange(&self.request(18, 0))?;
        let seconds = word(&reply, 3);
        let nanoseconds = word(&reply, 4);
        if seconds > i64::MAX as u64 || nanoseconds >= 1_000_000_000
            || reply[40..].iter().any(|byte| *byte != 0)
        {
            return self.fatal(Error::Protocol);
        }
        Ok((seconds, nanoseconds))
    }

    /// Closed hash profile: actual AF09 metadata protected by the held grant.
    /// No bytes publish before the complete112-byte body and padding validate.
    #[cfg(fs_package_hash)]
    pub fn hash_metadata(&mut self, handle: Handle) -> Result<[u8; 112]> {
        self.metadata_receipt(handle).map(|(metadata, _, _)| metadata)
    }
    #[cfg(fs_package_import)]
    pub fn import_metadata(&mut self, handle: Handle) -> Result<([u8; 112], u64, u64)> {
        self.metadata_receipt(handle)
    }
    #[cfg(fs_package_hash)]
    fn metadata_receipt(&mut self, handle: Handle) -> Result<([u8; 112], u64, u64)> {
        let (_, binding) = self.binding(handle)?;
        if binding.rights & 16 == 0 {
            return Err(Error::Invalid);
        }
        let reply = self.exchange(&self.request(12, handle.token))?;
        let (object, generation) = (word(&reply, 6), word(&reply, 7));
        let identity_valid = if cfg!(fs_package_import) {
            object != 0 && generation != 0
        } else {
            object == 0 && generation == 0
        };
        if word(&reply, 5) != 112 || !identity_valid
            || reply[24..40].iter().any(|b| *b != 0)
        {
            return self.fatal(Error::Protocol);
        }
        let mut out = [0; 112];
        for at in [0, 64] {
            let frame = self.receive()?;
            let n = (112 - at).min(64);
            if frame[n..].iter().any(|b| *b != 0) {
                return self.fatal(Error::Protocol);
            }
            out[at..at + n].copy_from_slice(&frame[..n]);
        }
        Ok((out, object, generation))
    }
    /// Copy the complete listing of a held package directory after the engine
    /// observed EOF. A partial reply never becomes a usable directory listing.
    #[cfg(fs_package_query)]
    pub fn query_directory(&mut self, handle: Handle, out: &mut [u8; MAX_READ]) -> Result<usize> {
        out.fill(0);
        let (_, binding) = self.binding(handle)?;
        if binding.entry.kind != Kind::Directory || binding.rights & 1 == 0 {
            return Err(Error::Invalid);
        }
        let reply = self.exchange(&self.request(15, handle.token))?;
        let count = word(&reply, 5);
        if !(8..=MAX_READ as u64).contains(&count)
            || reply[24..40].iter().chain(&reply[48..]).any(|b| *b != 0)
        {
            return self.fatal(Error::Protocol);
        }
        let count = count as usize;
        let received = (|| {
            for part in out[..count].chunks_mut(FRAME) {
                let frame = self.receive()?;
                if frame[part.len()..].iter().any(|b| *b != 0) {
                    return self.fatal(Error::Protocol);
                }
                part.copy_from_slice(&frame[..part.len()]);
            }
            if !valid_query_listing(&out[..count]) {
                return self.fatal(Error::Protocol);
            }
            Ok(count)
        })();
        if received.is_err() { out.fill(0); }
        received
    }

    pub fn stat(&mut self, handle: Handle) -> Result<Entry> {
        let (index, binding) = self.binding(handle)?;
        let reply = self.exchange(&self.request(6, handle.token))?;
        let entry = self.entry(&reply, handle.token)?;
        if entry.kind != binding.entry.kind {
            return self.fatal(Error::Protocol);
        }
        self.bindings[index] = Some(Binding { entry, ..binding });
        Ok(entry)
    }
    /// The serial supervisor retains this client. No file handle is minted.
    #[cfg(fs_visible_roles)]
    pub fn visible_read(&mut self, role: u64, offset: u64, out: &mut [u8; MAX_READ]) -> Result<usize> {
        out.fill(0);
        self.active()?;
        let image_limit = if cfg!(native_desktop_network) { 9 } else { 6 };
        let config_role = if cfg!(native_desktop_network) {
            if cfg!(native_desktop_personal) { 10 } else { 0 }
        } else { 7 };
        if !((1..=image_limit).contains(&role) || config_role != 0 && role == config_role)
            || role == config_role && offset != 0
            || offset >= 5 * 1024 * 1024 || offset % MAX_READ as u64 != 0 {
            return Err(Error::Invalid);
        }
        let mut request = self.request(20, role);
        put(&mut request, 4, offset);
        let reply = self.exchange(&request)?;
        if word(&reply, 3) != role || word(&reply, 4) != offset
            || !(1..=MAX_READ as u64).contains(&word(&reply, 5))
            || reply[48..].iter().any(|&b| b != 0)
        {
            return self.fatal(Error::Protocol);
        }
        self.receive_read(word(&reply, 5) as usize, out)
    }
    pub fn read(
        &mut self,
        handle: Handle,
        offset: u64,
        length: usize,
        out: &mut [u8; MAX_READ],
    ) -> Result<usize> {
        out.fill(0);
        let (_, binding) = self.binding(handle)?;
        if binding.entry.kind != Kind::File
            || binding.rights & 2 == 0
            || length > MAX_READ
            || offset
                .checked_add(length as u64)
                .is_none_or(|end| end > i64::MAX as u64)
        {
            return Err(Error::Invalid);
        }
        if length == 0 {
            return Ok(0);
        }
        let mut request = self.request(2, handle.token);
        put(&mut request, 4, offset);
        put(&mut request, 5, length as u64);
        let reply = self.exchange(&request)?;
        if word(&reply, 3) != 0
            || word(&reply, 4) != 0
            || word(&reply, 5) > length as u64
            || reply[48..].iter().any(|&b| b != 0)
        {
            return self.fatal(Error::Protocol);
        }
        self.receive_read(word(&reply, 5) as usize, out)
    }
    fn receive_read(&mut self, count: usize, out: &mut [u8; MAX_READ]) -> Result<usize> {
        let received = (|| {
            for offset in (0..count).step_by(FRAME) {
                let frame = self.receive()?;
                let bytes = (count - offset).min(FRAME);
                if frame[bytes..].iter().any(|&b| b != 0) {
                    return self.fatal(Error::Protocol);
                }
                out[offset..offset + bytes].copy_from_slice(&frame[..bytes]);
            }
            Ok(count)
        })();
        if received.is_err() {
            out.fill(0);
        }
        received
    }
    pub fn close(&mut self, handle: Handle) -> Result<()> {
        let (index, _) = self.binding(handle)?;
        if index == 0 || (cfg!(fs_home_wire) && index == 1) {
            return Err(Error::Invalid);
        }
        let reply = self.exchange(&self.request(3, handle.token));
        // Any failed final close leaves ownership unsuitable for continued use.
        let reply = match reply {
            Ok(value) => value,
            Err(error) => return self.fatal(error),
        };
        if reply[24..].iter().any(|&b| b != 0) {
            return self.fatal(Error::Protocol);
        }
        self.bindings[index] = None;
        Ok(())
    }
    /// After a validated disconnect acknowledgment, verify native export/channel
    /// quiescence under this exclusive borrow BEFORE closing either endpoint.
    /// The callback must not replay effects or reconnect. All outcomes close once;
    /// raw close results remain observable even when verification fails.
    pub fn disconnect_checked(
        &mut self,
        verify: impl FnOnce(&mut T) -> Result<()>,
    ) -> Result<[i64; 2]> {
        self.active()?;
        let result = (|| {
            let reply = self.exchange(&self.request(4, 0))?;
            if reply[24..].iter().any(|&b| b != 0) {
                return Err(Error::Protocol);
            }
            verify(&mut self.channel)
        })();
        self.shutdown();
        result?;
        Ok(self.cleanup.unwrap_or([-5; 2]))
    }
    pub fn disconnect(&mut self) -> Result<[i64; 2]> {
        self.active()?;
        let result = self.exchange(&self.request(4, 0));
        self.shutdown();
        let reply = result?;
        if reply[24..].iter().any(|&b| b != 0) {
            return Err(Error::Protocol);
        }
        // Both local results remain observable even when closure failed.
        Ok(self.cleanup.unwrap_or([-5; 2]))
    }
}
impl<T: Channel> Drop for Client<T> {
    fn drop(&mut self) {
        self.shutdown();
    }
}
#[cfg(test)]
extern crate std;
#[cfg(all(test, not(fs_home_wire)))]
#[path = "client-tests.rs"]
mod tests;

#[cfg(fs_paths)]
#[path = "paths.rs"]
mod paths;

#[cfg(fs_directory_contexts)]
#[path = "directory-context-client.rs"]
mod directory_context;

#[cfg(fs_directory_contexts)]
#[path = "directory-resolver.rs"]
mod directory_resolver;
#[cfg(fs_directory_contexts)]
pub use directory_resolver::ResolvedDirectory;

#[cfg(fs_home_wire)]
#[path = "home-client.rs"]
mod home_client;

#[cfg(fs_home_wire)]
#[path = "mutation-client.rs"]
mod mutation_client;
#[cfg(fs_home_wire)]
pub use mutation_client::{
    MutationCompletion, MutationFailure, MutationOutcome, MutationProgress, NamespaceMutation,
};

#[cfg(test)]
mod lookup_preflight_tests {
    use super::*;
    struct NoIo;
    impl Channel for NoIo {
        fn send(&mut self, _: &Message) -> core::result::Result<(), i64> {
            panic!("PREFLIGHT_SENT")
        }
        fn receive(&mut self, _: &mut Message) -> core::result::Result<(), i64> {
            panic!("PREFLIGHT_RECEIVED")
        }
        fn close(&mut self) -> [i64; 2] {
            [0; 2]
        }
    }
    #[test]
    fn lookup_capacity_token_retired_and_allowed_are_pure() {
        let handle = Handle {
            epoch: 91,
            token: 2,
        };
        let binding = Binding {
            entry: Entry {
                handle,
                kind: Kind::Directory,
                size: 0,
            },
            rights: 15,
        };
        let mut client = Client {
            channel: NoIo,
            epoch: 91,
            bindings: [None; SLOTS],
            next: 3,
            cleanup: None,
        };
        client.bindings[1] = Some(binding);
        assert_eq!(client.preflight_lookup(handle, b"note", 4), Ok(()));
        assert_eq!(client.next, 3);
        client.bindings.fill(Some(binding));
        assert_eq!(
            client.preflight_lookup(handle, b"note", 4),
            Err(Error::Full)
        );
        client.bindings[2] = None;
        client.next = u64::MAX;
        assert_eq!(
            client.preflight_lookup(handle, b"note", 4),
            Err(Error::Full)
        );
        client.next = 3;
        client.cleanup = Some([0; 2]);
        assert_eq!(
            client.preflight_lookup(handle, b"note", 4),
            Err(Error::Closed)
        );
    }
}

#[cfg(all(test, fs_development_make, not(fs_development_disk)))]
mod development_realtime_tests {
    use super::*;
    use std::{cell::Cell, rc::Rc};
    struct Frames {
        reply: core::result::Result<Message, i64>,
        sent: usize,
        closed: Rc<Cell<usize>>,
        send_error: bool,
    }
    impl Channel for Frames {
        fn send(&mut self, raw: &Message) -> core::result::Result<(), i64> {
            let mut expected = [0; FRAME];
            expected[..8].copy_from_slice(MAGIC);
            put(&mut expected, 1, 18);
            put(&mut expected, 2, 91);
            assert_eq!(*raw, expected);
            self.sent += 1;
            if self.send_error { Err(-32) } else { Ok(()) }
        }
        fn receive(&mut self, out: &mut Message) -> core::result::Result<(), i64> {
            *out = self.reply?;
            Ok(())
        }
        fn close(&mut self) -> [i64; 2] {
            self.closed.set(self.closed.get() + 1);
            [0; 2]
        }
    }
    fn response() -> Message {
        let mut reply = [0; FRAME];
        reply[..8].copy_from_slice(MAGIC);
        put(&mut reply, 2, 91);
        put(&mut reply, 3, i64::MAX as u64);
        put(&mut reply, 4, 999_999_999);
        reply
    }
    fn client(reply: core::result::Result<Message, i64>, send_error: bool) -> Client<Frames> {
        Client {
            channel: Frames { reply, sent: 0, closed: Rc::new(Cell::new(0)), send_error },
            epoch: 91,
            bindings: [None; SLOTS],
            next: 3,
            cleanup: None,
        }
    }
    #[test]
    fn development_realtime_client_checks_complete_response_before_publication() {
        let good = response();
        let mut c = client(Ok(good), false);
        assert_eq!(c.realtime(), Ok((i64::MAX as u64, 999_999_999)));
        assert_eq!(c.channel.sent, 1);
        assert_eq!(c.cleanup(), None);
        for at in 40..64 {
            let mut bad = good;
            bad[at] = 1;
            let mut c = client(Ok(bad), false);
            assert_eq!(c.realtime(), Err(Error::Protocol));
            assert_eq!(c.channel.closed.get(), 1);
            assert_eq!(c.realtime(), Err(Error::Closed));
            assert_eq!(c.channel.sent, 1);
        }
        for (at, value) in [(0, 0), (2, 90), (3, i64::MAX as u64 + 1), (4, 1_000_000_000)] {
            let mut bad = good;
            put(&mut bad, at, value);
            let mut c = client(Ok(bad), false);
            assert_eq!(c.realtime(), Err(Error::Protocol));
            assert_eq!(c.channel.closed.get(), 1);
        }
    }
    #[test]
    fn development_realtime_client_preserves_known_errors_and_closes_uncertain_transport() {
        let mut error = response();
        error[24..].fill(0);
        put(&mut error, 1, (-38i64) as u64);
        let mut c = client(Ok(error), false);
        assert_eq!(c.realtime(), Err(Error::Remote(-38)));
        assert_eq!(c.cleanup(), None);
        for (reply, failed_send) in [(Ok(response()), true), (Err(-32), false)] {
            let mut c = client(reply, failed_send);
            let closed = c.channel.closed.clone();
            assert_eq!(c.realtime(), Err(Error::Transport(-32)));
            assert_eq!(c.realtime(), Err(Error::Closed));
            assert_eq!(c.channel.sent, 1);
            drop(c);
            assert_eq!(closed.get(), 1);
        }
        put(&mut error, 3, 1);
        let mut c = client(Ok(error), false);
        assert_eq!(c.realtime(), Err(Error::Protocol));
        assert_eq!(c.channel.closed.get(), 1);
    }
}

#[cfg(all(test, fs_development, not(fs_installed_root)))]
mod development_truncate_tests {
    use super::*;
    use std::{cell::Cell, rc::Rc};

    struct Frames {
        reply: core::result::Result<Message, i64>,
        sent: usize,
        receives: usize,
        closed: Rc<Cell<usize>>,
        send_error: bool,
    }
    impl Channel for Frames {
        fn send(&mut self, raw: &Message) -> core::result::Result<(), i64> {
            let mut expected = [0; FRAME];
            expected[..8].copy_from_slice(MAGIC);
            put(&mut expected, 1, 19);
            put(&mut expected, 2, 91);
            put(&mut expected, 3, 3);
            assert_eq!(*raw, expected);
            self.sent += 1;
            if self.send_error {
                Err(-32)
            } else {
                Ok(())
            }
        }
        fn receive(&mut self, out: &mut Message) -> core::result::Result<(), i64> {
            self.receives += 1;
            *out = self.reply?;
            Ok(())
        }
        fn close(&mut self) -> [i64; 2] {
            self.closed.set(self.closed.get() + 1);
            [-9, -5]
        }
    }
    fn response(code: i64, txg: u64, state: u64) -> Message {
        let mut reply = [0; FRAME];
        reply[..8].copy_from_slice(MAGIC);
        put(&mut reply, 1, code as u64);
        put(&mut reply, 2, 91);
        put(&mut reply, 4, txg);
        put(&mut reply, 6, state);
        reply
    }
    fn client(reply: core::result::Result<Message, i64>) -> (Client<Frames>, Handle) {
        let file = Handle {
            epoch: 91,
            token: 3,
        };
        let mut bindings = [None; SLOTS];
        bindings[0] = Some(Binding {
            entry: Entry {
                handle: file,
                kind: Kind::File,
                size: 17,
            },
            rights: 6,
        });
        (
            Client {
                channel: Frames {
                    reply,
                    sent: 0,
                    receives: 0,
                    closed: Rc::new(Cell::new(0)),
                    send_error: false,
                },
                epoch: 91,
                bindings,
                next: 4,
                cleanup: None,
            },
            file,
        )
    }
    fn retired(client: &mut Client<Frames>, file: Handle, receipt: MutationFailure) {
        assert_eq!(receipt.cleanup, Some([-9, -5]));
        let counts = (client.channel.sent, client.channel.receives);
        let next = client.truncate_home(file).unwrap_err();
        assert_eq!(
            (next.error, next.outcome),
            (Error::Closed, MutationOutcome::NotSent)
        );
        assert_eq!((client.channel.sent, client.channel.receives), counts);
        assert_eq!(client.abort(), [-9, -5]);
        assert_eq!(client.channel.closed.get(), 1);
    }
    #[test]
    fn development_truncate_sends_only_current_handle_and_preserves_identity_on_completion() {
        let (mut c, file) = client(Ok(response(0, 17, 2)));
        assert_eq!(
            c.truncate_home(file),
            Ok(MutationCompletion { txg: 17, bytes: 0 })
        );
        assert_eq!(
            c.bindings[0].unwrap().entry,
            Entry {
                handle: file,
                kind: Kind::File,
                size: 0
            }
        );
        assert_eq!(
            (c.channel.sent, c.channel.receives, c.channel.closed.get()),
            (1, 1, 0)
        );
    }
    #[test]
    fn development_truncate_rejects_local_invalid_grants_without_sending() {
        for bad in 0..4 {
            let (mut c, mut file) = client(Ok(response(0, 17, 2)));
            match bad {
                0 => c.bindings[0].as_mut().unwrap().rights = 2,
                1 => c.bindings[0].as_mut().unwrap().entry.kind = Kind::Directory,
                2 => file.epoch += 1,
                _ => file.token += 1,
            }
            let result = c.truncate_home(file).unwrap_err();
            assert_eq!(result.outcome, MutationOutcome::NotSent);
            assert_eq!(
                (c.channel.sent, c.channel.receives, c.channel.closed.get()),
                (0, 0, 0)
            );
        }
    }
    #[test]
    fn development_truncate_retains_provider_progress_and_never_replays() {
        for (code, txg, state, progress) in [
            (-28, 0, 0, MutationProgress::Unassigned),
            (
                -5,
                0,
                1,
                MutationProgress::Committed {
                    txg: 0,
                    bytes_staged: 0,
                },
            ),
            (
                -5,
                17,
                2,
                MutationProgress::Completed {
                    txg: 17,
                    bytes_staged: 0,
                },
            ),
            (-5, 0, 3, MutationProgress::Unknown),
        ] {
            let (mut c, file) = client(Ok(response(code, txg, state)));
            let receipt = c.truncate_home(file).unwrap_err();
            assert_eq!(
                (receipt.error, receipt.outcome),
                (Error::Remote(code), MutationOutcome::Reported(progress))
            );
            retired(&mut c, file, receipt);
        }
    }
    #[test]
    fn development_truncate_retires_transport_loss_and_malformed_completions() {
        for bad in 0..11 {
            let mut reply = response(0, 17, 2);
            match bad {
                0 => reply[0] ^= 1,
                1 => put(&mut reply, 2, 92),
                2 => put(&mut reply, 3, 1),
                3 => put(&mut reply, 7, 1),
                4 => put(&mut reply, 4, 0),
                5 => put(&mut reply, 5, 1),
                6 => put(&mut reply, 6, 1),
                7 => reply = response(0, 0, 0),
                8 => reply = response(-5000, 17, 1),
                _ => (),
            }
            let (mut c, file) = client(if bad == 9 { Err(-32) } else { Ok(reply) });
            if bad == 10 {
                c.channel.send_error = true;
            }
            let receipt = c.truncate_home(file).unwrap_err();
            assert_eq!(receipt.outcome, MutationOutcome::Unknown);
            retired(&mut c, file, receipt);
        }
    }
}
