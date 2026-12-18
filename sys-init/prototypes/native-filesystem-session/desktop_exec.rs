// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! Opt-in desktop exec seam; no runtime selection or ambient authority.
//!
//! Owner must hold admission closed and authenticate its actual fork record:
//! boot manager slot 1 is parent of the live slot 2 child, with its fresh
//! inherited factory still held. Labels alone do not
//! establish that relationship. The callback performs synchronous kernel exec
//! 0x23007, borrowing the record only until return. Exactly zero confirms image
//! replacement only with its exact receipt; unknown outcomes must contain the
//! session, never replay exec.
//! Run `python3 sys-init/scripts/check-desktop-exec.py` for focused host checks.
use fd_startup::{Binding, Plan, Source};
use fork_streams::{Caller, State};

pub const EXEC_OP: u64 = 0x23007;
pub const MANAGER_CACHE: u64 = 0xc001;
pub const MODULE_CACHE: u64 = 0xc002;
pub const ARGUMENT_BYTES: usize = 512;
pub const MODULE_PATH: &[u8] = b"/usr/local/libexec/fvwm3/1.1.6/FvwmMFL";
const ENV: [&[u8]; 3] = [
    b"DISPLAY=:0",
    b"FVWM_USERDIR=/tmp/f",
    b"FVWMMFL_SOCKET_PATH=/tmp/f",
];

/// Raw kernel denial preserves holders, factory and Plan. A post-replacement
/// bookkeeping error is containment-required, not a retryable exec denial.
#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Denied(i64),
    Contain(i64),
}

fn put16(raw: &mut [u8; ARGUMENT_BYTES], at: usize, value: usize) {
    raw[at..at + 2].copy_from_slice(&(value as u16).to_le_bytes());
}
fn pack(argv: &[&[u8]], raw: &mut [u8; ARGUMENT_BYTES]) {
    raw.fill(0);
    put16(raw, 0, argv.len());
    put16(raw, 2, ENV.len());
    put16(raw, 6, 1);
    let mut used = 0;
    for (i, string) in argv
        .iter()
        .enumerate()
        .chain(ENV.iter().enumerate().map(|(i, string)| (20 + i, string)))
    {
        put16(raw, 16 + i * 2, used);
        raw[128 + used..128 + used + string.len()].copy_from_slice(string);
        used += string.len() + 1;
    }
    put16(raw, 4, used);
}
/// Canonical kernel launch.queryArguments record, independent of module rights.
pub fn manager_arguments(raw: &mut [u8; ARGUMENT_BYTES]) {
    pack(
        &[
            b"/usr/local/bin/fvwm3",
            b"-d",
            b":0",
            b"-c",
            b"ModulePath /usr/local/libexec/fvwm3/1.1.6",
            b"-c",
            b"AddToFunc StartFunction I Module FvwmMFL",
        ],
        raw,
    );
}
/// Existing native_owner_control::call signature; Owner supplies its established
/// raw trap function. No native trap implementation or authority is added here.
pub type Status = (i64, u64, u64);

/// Launch only the boot manager's first generation with its held Owner RPC pair.
/// Kernel authenticates the endpoint handles; this adapter cannot acquire them.
/// The synchronous record borrow expires on return. Unknown success contains
/// the session: a launch must never be retried after possible transfer.
pub fn launch_manager(
    arguments: &mut [u8; ARGUMENT_BYTES],
    reader: u64,
    writer: u64,
    mut trap: impl FnMut(u64, [u64; 6]) -> Status,
) -> Result<u64, Error> {
    if reader == 0 || writer == 0 || reader == writer {
        return Err(Error::Denied(-22));
    }
    manager_arguments(arguments);
    let result = trap(
        0x23002,
        [
            0xa001,
            MANAGER_CACHE,
            1,
            arguments.as_ptr() as u64,
            reader,
            writer,
        ],
    )
    .0;
    if result < 0 {
        return Err(Error::Denied(result));
    }
    if result != 0xb0000102 {
        return Err(Error::Contain(result));
    }
    Ok(result as u64)
}
fn decimal(fd: u8, raw: &mut [u8; 2]) -> &[u8] {
    if fd >= 10 {
        raw[0] = b'0' + fd / 10;
        raw[1] = b'0' + fd % 10;
        raw
    } else {
        raw[0] = b'0' + fd;
        &raw[..1]
    }
}
/// FD numbers are descriptor indices, never pipe source selectors.
pub fn module_arguments(
    write_fd: u8,
    read_fd: u8,
    raw: &mut [u8; ARGUMENT_BYTES],
) -> Result<(), i32> {
    if write_fd >= 16 || read_fd >= 16 || write_fd == read_fd {
        return Err(-22);
    }
    let (mut write, mut read) = ([0; 2], [0; 2]);
    pack(
        &[
            MODULE_PATH,
            decimal(write_fd, &mut write),
            decimal(read_fd, &mut read),
            b"none",
            b"0x0",
            b"0x0",
        ],
        raw,
    );
    Ok(())
}
fn surviving(old: &Plan) -> Plan {
    let mut next = Plan {
        identity: old.identity,
        shell: old.shell,
        parent: old.parent,
        generation: old.generation,
        bindings: old.bindings,
        sources: old.sources,
        history: old.history,
    };
    for binding in &mut next.bindings {
        if binding.cloexec == 1 {
            *binding = Binding::default();
        }
    }
    for (selector, source) in next.sources.iter_mut().enumerate() {
        if !next
            .bindings
            .iter()
            .any(|b| b.kind == 2 && b.selector as usize == selector)
        {
            *source = Source::default();
        }
    }
    next
}
/// Validate the exact two-pipe hash profile and real holders before exec. Extra
/// descriptors may exist only with CLOEXEC; no FILE/console/new rights survive.
/// Scratch is caller-owned; invalid input leaves both output records unchanged.
pub fn prepare(
    streams: &State,
    old: &Plan,
    write_fd: u8,
    read_fd: u8,
    arguments: &mut [u8; ARGUMENT_BYTES],
    startup: &mut [u8; fd_startup::BYTES],
) -> Result<(), i32> {
    if !cfg!(native_package_hash)
        || fd_startup::PIPE_COUNT != 2
        || old.identity.slot != 2
        || old.shell != 1
        || old.parent != old.shell * 7 + 2
        || old.identity.epoch == 0
        || old.identity.epoch > fd_startup::PROCESS_GENERATIONS
        || old.identity.pid != old.identity.epoch * 7 + 3
        || write_fd >= 16
        || read_fd >= 16
        || write_fd == read_fd
    {
        return Err(-22);
    }
    let caller = Caller::Child(old.identity.epoch);
    streams.validate_context(caller, old)?;
    // Full shape checking precedes all output mutation. encode validates through
    // the canonical greeting, bindings, sources and history producer.
    let mut checked = [0; fd_startup::BYTES];
    fd_startup::encode(old, &mut checked)?;
    let write = old.bindings[write_fd as usize];
    let read = old.bindings[read_fd as usize];
    if write.kind != 2
        || read.kind != 2
        || write.cloexec != 0
        || read.cloexec != 0
        || write.selector < 3
        || read.selector < 3
        || (write.selector - 3) % 2 != 1
        || (read.selector - 3) % 2 != 0
        || (write.selector - 3) / 2 == (read.selector - 3) / 2
        || old.bindings.iter().enumerate().any(|(fd, b)| {
            fd != write_fd as usize && fd != read_fd as usize && b.kind != 0 && b.cloexec != 1
        })
    {
        return Err(-13);
    }
    fd_startup::encode(&surviving(old), startup)?;
    module_arguments(write_fd, read_fd, arguments)
}

/// `parent` is the boot manager's current held-descriptor Plan, from Owner state.
/// `token` is the Owner-observed freeze token for this authenticated child.
/// The supplied existing raw trap function synchronously borrows the packed
/// record. Exact exec receipt precedes holder commit; publish occurs only after
/// startup encoding, factory retirement and Owner startup queue acceptance
/// succeed. No call retries. The queue callback must retain the exact record for
/// the existing authenticated child route, with no partial or unknown acceptance
/// reported as success. Queue failure after replacement requires containment.
/// Owner must close its unused inherited endpoint copies and update `parent`
/// after confirmed closes; retaining extra writers delays EOF by design.
pub fn execute(
    streams: &mut State,
    parent: &Plan,
    old: &mut Plan,
    write_fd: u8,
    read_fd: u8,
    token: u64,
    arguments: &mut [u8; ARGUMENT_BYTES],
    startup: &mut [u8; fd_startup::BYTES],
    queue_startup: impl FnOnce(&[u8; fd_startup::BYTES]) -> Result<(), i32>,
    mut trap: impl FnMut(u64, [u64; 6]) -> Status,
) -> Result<(), Error> {
    if token == 0 || token > i64::MAX as u64 {
        return Err(Error::Denied(-22));
    }
    streams
        .validate_context(Caller::Parent, parent)
        .map_err(|e| Error::Denied(e as i64))?;
    if parent.identity.slot != 1
        || parent.identity.epoch != old.shell
        || parent.identity.pid != old.parent
    {
        return Err(Error::Denied(-13));
    }
    let mut checked_parent = [0; fd_startup::BYTES];
    fd_startup::encode(parent, &mut checked_parent).map_err(|e| Error::Denied(e as i64))?;
    prepare(streams, old, write_fd, read_fd, arguments, startup)
        .map_err(|e| Error::Denied(e as i64))?;
    // The manager must retain each opposite endpoint after any parent closes.
    for fd in [write_fd, read_fd] {
        let selector = old.bindings[fd as usize].selector as usize;
        let opposite = 3 + ((selector - 3) ^ 1);
        let endpoint = old.sources[selector];
        let expected = Source {
            reference: endpoint.reference ^ 3,
            selector: opposite as u32,
            rights: if endpoint.rights == 1 { 2 } else { 1 },
            bound: endpoint.bound,
        };
        if parent.sources[opposite] != expected
            || !parent
                .bindings
                .iter()
                .any(|b| b.kind == 2 && b.selector as usize == opposite)
        {
            return Err(Error::Denied(-13));
        }
    }
    let process = old.identity.handle;
    let result = trap(
        EXEC_OP,
        [
            0xa001,
            process,
            MODULE_CACHE,
            token,
            arguments.as_ptr() as u64,
            0,
        ],
    )
    .0;
    if result < 0 {
        return Err(Error::Denied(result));
    }
    if result != 0 {
        return Err(Error::Contain(result));
    }
    let receipt = trap(0x23008, [0xa001, process, 0, 0, 0, 0]);
    if receipt != (token as i64, MODULE_CACHE, 1) {
        return Err(Error::Contain(if receipt.0 < 0 { receipt.0 } else { -5 }));
    }
    let caller = Caller::Child(old.identity.epoch);
    streams
        .commit_exec(caller, old)
        .map_err(|e| Error::Contain(e as i64))?;
    streams
        .retire_factory(caller)
        .map_err(|e| Error::Contain(e as i64))?;
    queue_startup(startup).map_err(|e| Error::Contain(e as i64))?;
    let published = trap(0x23009, [0xa001, process, token, 0, 0, 0]).0;
    if published != 0 {
        return Err(Error::Contain(published));
    }
    Ok(())
}

#[cfg(test)]
#[path = "desktop_exec_tests.rs"]
mod tests;
