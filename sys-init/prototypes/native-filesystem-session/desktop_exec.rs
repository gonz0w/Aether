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
#[cfg(all(
    native_desktop_stock,
    any(
        native_desktop_visible,
        native_desktop_network,
        not(all(
            native_desktop_installed,
            native_desktop_joint_probe,
            native_desktop_services
        ))
    )
))]
compile_error!("stock pair requires the isolated four-image Owner");
#[cfg(native_desktop_stock)]
pub const MODULE_PATH: &[u8] = b"/usr/local/libexec/fvwm3/1.1.6/FvwmDesktop";
#[cfg(not(native_desktop_stock))]
pub const MODULE_PATH: &[u8] = b"/usr/local/libexec/fvwm3/1.1.6/FvwmMFL";
const ENV: &[&[u8]] = &[
    b"DISPLAY=:0",
    b"FVWM_USERDIR=/tmp/f",
    #[cfg(not(native_desktop_stock))]
    b"FVWMMFL_SOCKET_PATH=/tmp/f",
    #[cfg(native_desktop_stock)]
    b"FVWM_DESKTOP_SOCKET=/tmp/w",
    #[cfg(all(native_desktop_joint_probe, not(native_desktop_services)))]
    b"AETHER_IPC_CHECK=1",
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
pub fn pack(argv: &[&[u8]], raw: &mut [u8; ARGUMENT_BYTES]) {
    pack_environment(argv, ENV, raw);
}
/// The visible Go role has one command and one private service.
pub fn command_arguments(record: &mut [u8; ARGUMENT_BYTES]) {
    let query = br#"{"version":1,"id":"one","method":"query","resource":"files"}"#;
    pack(
        &[
            b"/usr/local/bin/FvwmCommand",
            b"-f",
            b"/tmp/f",
            b"--request",
            query,
        ],
        record,
    );
}
#[cfg(native_desktop_network)]
pub fn network_arguments(index: usize, raw: &mut [u8; ARGUMENT_BYTES]) {
    let mode: &[u8] = [b"s", b"c", b"u"][index];
    pack_environment(&[b"n", mode], &[], raw);
}

fn pack_environment(argv: &[&[u8]], env: &[&[u8]], raw: &mut [u8; ARGUMENT_BYTES]) {
    raw.fill(0);
    put16(raw, 0, argv.len());
    put16(raw, 2, env.len());
    put16(raw, 6, 1);
    let mut used = 0;
    for (i, string) in argv
        .iter()
        .enumerate()
        .chain(env.iter().enumerate().map(|(i, string)| (20 + i, string)))
    {
        put16(raw, 16 + i * 2, used);
        raw[128 + used..128 + used + string.len()].copy_from_slice(string);
        used += string.len() + 1;
    }
    put16(raw, 4, used);
}
/// Two installed terminal roles use a generation-bound greeting on their
/// own delegated channel. The supervisor slot at six is never a terminal role.
#[cfg(native_desktop_visible)]
pub fn terminal_startup(
    slot: u32,
    handle: u64,
    generation: u64,
    out: &mut [u8; 304],
) -> Result<(), i32> {
    out.fill(0);
    if !matches!(slot, 5 | 7) {
        return Err(-13);
    }
    let epoch = ((handle >> 8) & 0xffff) as u32;
    if !(1..=2).contains(&epoch) || handle != (0xb0000000 | (u64::from(epoch) << 8) | u64::from(slot + 1)) {
        return Err(-9);
    }
    if generation == 0 {
        return Err(-22);
    }
    out[..8].copy_from_slice(b"AEFDB001");
    out[8..12].copy_from_slice(&1u32.to_le_bytes());
    out[12..16].copy_from_slice(&304u32.to_le_bytes());
    out[16..24].copy_from_slice(b"AEFSH001");
    for (at, value) in [
        (24, 29u32), (28, 7), (32, slot), (36, epoch), (40, epoch * 7 + 2), (44, epoch),
    ] {
        out[at..at + 4].copy_from_slice(&value.to_le_bytes());
    }
    out[48..56].copy_from_slice(b"AEFDT001");
    out[56..64].copy_from_slice(&generation.to_le_bytes());
    out[64..72].copy_from_slice(&16u64.to_le_bytes());
    Ok(())
}

/// The pinned frontend identifies each launch by its literal argv[0].
#[cfg(native_desktop_visible)]
pub fn terminal_arguments(slot: u32, out: &mut [u8; ARGUMENT_BYTES]) -> Result<(), i32> {
    out.fill(0);
    let name: &[u8] = match slot {
        5 => b"aether-terminal",
        7 => b"aether-terminal-2",
        _ => return Err(-13),
    };
    pack_environment(&[name], &[b"DISPLAY=:0"], out);
    Ok(())
}

/// Standalone entry checks use the same ABI header, offsets and environment.
#[cfg(native_desktop_installed)]
pub fn entry_arguments(module: bool, raw: &mut [u8; ARGUMENT_BYTES]) {
    if cfg!(native_desktop_joint_probe) {
        pack(&[b"/usr/local/bin/fvwm3", b"--aether-ipc-check"], raw);
    } else if module {
        pack(&[MODULE_PATH], raw);
    } else {
        pack(&[b"/usr/local/bin/fvwm3", b"-V"], raw);
    }
}
/// Only the separately checked personal Slate build requests a home loan.
#[cfg(native_desktop_visible)]
pub const fn personal_config() -> bool {
    cfg!(native_desktop_personal)
}

/// The verified Desktop package supplies literal arguments. Parse once at
/// compile time, with no shell expansion or file access in the supervisor.
#[cfg(native_desktop_visible)]
pub fn manager_arguments(raw: &mut [u8; ARGUMENT_BYTES]) {
    const fn same(left: &[u8], right: &[u8]) -> bool {
        if left.len() != right.len() {
            return false;
        }
        let mut i = 0;
        while i < left.len() {
            if left[i] != right[i] {
                return false;
            }
            i += 1;
        }
        true
    }
    const V1: &[u8] = b"/usr/local/bin/fvwm3\n-d\n:0\n-c\nModulePath /usr/local/libexec/fvwm3/1.1.6\n-c\nStyle * TileCascadePlacement, ClickToFocus\n";
    const V2: &[u8] = b"/usr/local/bin/fvwm3\n-d\n:0\n-c\nModulePath /usr/local/libexec/fvwm3/1.1.6\n-c\nStyle * TileCascadePlacement, ClickToFocus\n-c\nRead /usr/local/share/fvwm3/aether-decorations.fvwm\n";
    // Both installed selections are closed. A modified command cannot become
    // supervisor launch authority through an otherwise well-formed input.
    const COUNT: usize = if same(include_bytes!(env!("AETHER_VISIBLE_ARGV")), V1) {
        7
    } else {
        assert!(same(include_bytes!(env!("AETHER_VISIBLE_ARGV")), V2));
        9
    };
    const ARGV: [&[u8]; COUNT] = {
        let mut bytes: &[u8] = include_bytes!(env!("AETHER_VISIBLE_ARGV"));
        let mut args: [&[u8]; COUNT] = [&[]; COUNT];
        let mut i = 0;
        let mut used = 0;
        while i < args.len() {
            let mut len = 0;
            while len < bytes.len() && bytes[len] != b'\n' {
                assert!(bytes[len] >= 32 && bytes[len] <= 126);
                len += 1;
            }
            assert!(len > 0 && len < 160 && len < bytes.len());
            let (arg, tail) = bytes.split_at(len);
            args[i] = arg;
            bytes = tail.split_at(1).1;
            used += len + 1;
            i += 1;
        }
        assert!(bytes.is_empty());
        i = 0;
        while i < ENV.len() {
            used += ENV[i].len() + 1;
            i += 1;
        }
        assert!(used <= ARGUMENT_BYTES - 128);
        args
    };
    pack(&ARGV, raw);
}

#[cfg(not(native_desktop_visible))]
/// Canonical kernel launch.queryArguments record, independent of module rights.
pub fn manager_arguments(raw: &mut [u8; ARGUMENT_BYTES]) {
    pack(
        &[
            b"/usr/local/bin/fvwm3",
            b"-d",
            b":0",
            b"-c",
            b"ModulePath /usr/local/libexec/fvwm3/1.1.6",
            #[cfg(native_desktop_stock)]
            b"-c",
            #[cfg(native_desktop_stock)]
            b"AddToFunc StartFunction I Module FvwmDesktop",
            // The packaged services manager starts FvwmMFL in SetRCDefaults.
            // Only the older launch fixture needs a StartFunction command.
            #[cfg(not(native_desktop_services))]
            b"-c",
            #[cfg(not(native_desktop_services))]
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
    launch_manager_owned(arguments, reader, writer, |record, reader, writer| {
        trap(
            0x23002,
            [
                0xa001,
                MANAGER_CACHE,
                1,
                record.as_ptr() as u64,
                reader,
                writer,
            ],
        )
    })
}
/// Typed synchronous launch borrow used by the live Owner.
pub fn launch_manager_owned(
    arguments: &mut [u8; ARGUMENT_BYTES],
    reader: u64,
    writer: u64,
    mut launch: impl FnMut(&[u8; ARGUMENT_BYTES], u64, u64) -> Status,
) -> Result<u64, Error> {
    if reader == 0 || writer == 0 || reader == writer {
        return Err(Error::Denied(-22));
    }
    manager_arguments(arguments);
    let result = launch(arguments, reader, writer).0;
    if result < 0 {
        return Err(Error::Denied(result));
    }
    if result != 0xb0000102 {
        return Err(Error::Contain(result));
    }
    Ok(result as u64)
}
/// Each native record borrow lasts for this one synchronous operation.
pub enum Operation<'a> {
    Exec {
        process: u64,
        token: u64,
        arguments: &'a [u8; ARGUMENT_BYTES],
    },
    Receipt(u64),
    Publish {
        process: u64,
        token: u64,
    },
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
#[inline(never)]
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
        || !(old.shell == 1 || cfg!(native_desktop_visible) && old.shell == 2)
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
#[inline(never)]
pub fn execute_context(
    streams: &mut State,
    parent: &Plan,
    old: &mut Plan,
    write_fd: u8,
    read_fd: u8,
    token: u64,
    context: Option<(&[u8], &[u8])>,
    arguments: &mut [u8; ARGUMENT_BYTES],
    startup: &mut [u8; fd_startup::BYTES],
    queue_startup: impl FnOnce(&[u8; fd_startup::BYTES]) -> Result<(), i32>,
    trap: impl FnMut(Operation<'_>) -> Status,
) -> Result<(), Error> {
    execute_image_context(
        MODULE_CACHE,
        streams,
        parent,
        old,
        write_fd,
        read_fd,
        token,
        context,
        arguments,
        startup,
        queue_startup,
        trap,
    )
}

/// The selected sealed image identity is checked in the kernel exec receipt.
#[inline(never)]
pub fn execute_image_context(
    image: u64,
    streams: &mut State,
    parent: &Plan,
    old: &mut Plan,
    write_fd: u8,
    read_fd: u8,
    token: u64,
    context: Option<(&[u8], &[u8])>,
    arguments: &mut [u8; ARGUMENT_BYTES],
    startup: &mut [u8; fd_startup::BYTES],
    queue_startup: impl FnOnce(&[u8; fd_startup::BYTES]) -> Result<(), i32>,
    mut trap: impl FnMut(Operation<'_>) -> Status,
) -> Result<(), Error> {
    if context.is_some_and(|(window, context)| {
        [window, context].iter().any(|s| {
            s.is_empty()
                || s.len() > 16
                || (s.len() > 1 && s[0] == b'0')
                || !s
                    .iter()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(b))
        })
    }) {
        return Err(Error::Denied(-22));
    }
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
    if let Some((window, context)) = context {
        let (mut write, mut read) = ([0; 2], [0; 2]);
        pack(
            &[
                MODULE_PATH,
                decimal(write_fd, &mut write),
                decimal(read_fd, &mut read),
                b"none",
                window,
                context,
            ],
            arguments,
        );
    }
    let process = old.identity.handle;
    let result = trap(Operation::Exec {
        process,
        token,
        arguments,
    })
    .0;
    if result < 0 {
        return Err(Error::Denied(result));
    }
    if result != 0 {
        return Err(Error::Contain(result));
    }
    let receipt = trap(Operation::Receipt(process));
    if receipt != (token as i64, image, 1) {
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
    let published = trap(Operation::Publish { process, token }).0;
    if published != 0 {
        return Err(Error::Contain(published));
    }
    Ok(())
}

#[cfg(test)]
#[path = "desktop_exec_tests.rs"]
mod tests;

/// Legacy fixed-context adapter retained for its original focused checks.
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
    execute_context(
        streams,
        parent,
        old,
        write_fd,
        read_fd,
        token,
        None,
        arguments,
        startup,
        queue_startup,
        |operation| match operation {
            Operation::Exec {
                process,
                token,
                arguments,
            } => trap(
                EXEC_OP,
                [
                    0xa001,
                    process,
                    MODULE_CACHE,
                    token,
                    arguments.as_ptr() as u64,
                    0,
                ],
            ),
            Operation::Receipt(process) => trap(0x23008, [0xa001, process, 0, 0, 0, 0]),
            Operation::Publish { process, token } => {
                trap(0x23009, [0xa001, process, token, 0, 0, 0])
            }
        },
    )
}

/// Compact AE exec arguments are untrusted and have no executable authority.
pub fn request(extra: &[u8; 304]) -> Result<(u8, u8, &[u8], &[u8]), i64> {
    let name: &[u8] = if cfg!(native_desktop_stock) {
        b"FvwmDesktop"
    } else {
        b"FvwmMFL"
    };
    if &extra[..name.len()] != name || extra[name.len()..32].iter().any(|b| *b != 0) {
        return Err(-13);
    }
    let args: &[u8; 272] = extra[32..].try_into().unwrap();
    if u64::from_le_bytes(args[..8].try_into().unwrap()) != 4 || args[8..16].iter().any(|b| *b != 0)
    {
        return Err(-22);
    }
    let string = |i: usize| -> Result<&[u8], i64> {
        let raw = &args[16 + i * 32..48 + i * 32];
        let end = raw.iter().position(|b| *b == 0).ok_or(-22i64)?;
        if raw[end..].iter().any(|b| *b != 0) {
            return Err(-22);
        }
        Ok(&raw[..end])
    };
    let fd = |s: &[u8]| -> Result<u8, i64> {
        match s {
            [v @ b'0'..=b'9'] => Ok(v - b'0'),
            [b'1', v @ b'0'..=b'5'] => Ok(10 + v - b'0'),
            _ => Err(-22),
        }
    };
    let (write, read, window, context) = (fd(string(0)?)?, fd(string(1)?)?, string(2)?, string(3)?);
    if write == read
        || [window, context].iter().any(|s| {
            s.is_empty()
                || s.len() > 16
                || (s.len() > 1 && s[0] == b'0')
                || !s
                    .iter()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(b))
        })
        || args[144..].iter().any(|b| *b != 0)
    {
        return Err(-22);
    }
    Ok((write, read, window, context))
}
