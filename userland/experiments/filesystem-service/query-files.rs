// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! One query session owns verified persisted inputs and its volatile scratch.
#[cfg(all(
    fs_development_cc,
    any(not(fs_development_make), not(fs_development), fs_development_disk)
))]
compile_error!("development cc requires the embedded development Make profile");
#[cfg(all(
    fs_development_terminal,
    any(not(fs_development), all(fs_development_make, not(fs_development_cc)))
))]
compile_error!("development terminal requires base or compiler development");
use core::mem::MaybeUninit;
use filesystem_client::{Client, Handle, Kind, NamespaceMutation};
pub use filesystem_client::{ConnectFailure, Error};
use filesystem_service::Channel;
#[cfg(not(fs_package_import))]
#[path = "../../../sys-init/prototypes/native-filesystem-session/query_assets.rs"]
pub mod assets;
#[cfg(all(fs_package_import, not(fs_development)))]
#[path = "../../../sys-init/prototypes/native-filesystem-session/import_assets.rs"]
pub mod assets;
#[cfg(not(fs_development))]
pub use assets::Payload;
#[cfg(fs_development)]
pub use source::Payload;
#[path = "file-descriptions.rs"]
#[allow(dead_code)]
mod descriptions;
use descriptions::{Descriptions, Failure, Seek, Store};
#[cfg(all(fs_package_import, not(fs_development)))]
#[path = "import-namespace.rs"]
pub mod import_namespace;
#[cfg_attr(not(fs_development), path = "query-store.rs")]
#[cfg_attr(fs_development, path = "development-store.rs")]
mod source;
pub use source::Caches;
use source::{Open, Source};
#[cfg(all(fs_package_import, not(fs_development)))]
#[path = "import-callback.rs"]
mod import_callback;
#[cfg(all(fs_package_import, not(fs_development)))]
use import_callback::Grant;
#[cfg(all(fs_package_import, not(fs_development)))]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Scope {
    Full,
    Find {
        grant: Grant,
        output: Option<u8>,
    },
    FindCopy {
        grant: Grant,
        output: Option<u8>,
        origin: Binding,
    },
    Callback {
        grant: Grant,
        output: Option<u8>,
    },
}
pub const MAGIC: &[u8; 8] = b"AEFP0009";
pub const SNAPSHOT_BYTES: usize = 0;
pub const SHUTDOWN_REQUESTS: u32 = 6;
const VIEWS: usize = if cfg!(fs_package_import) { 9 } else { 5 };
const PROCESS_EPOCHS: u8 = if cfg!(fs_development_cc) { 96 } else if cfg!(fs_package_import) { 48 } else { 15 };
const ENV_COUNT: usize = if cfg!(fs_package_import) { 12 } else { 10 };
const ENV_BYTES: usize = if cfg!(fs_package_import) { 80 } else { 32 };
const ARG_BYTES: usize = if cfg!(fs_package_import) { 1152 } else { 512 };
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Binding {
    pub slot: u8,
    pub process_generation: u8,
    pub handle: u64,
    pub map_generation: u64,
}
impl Binding {
    fn index(self) -> Result<usize, Error> {
        if !(1..=VIEWS as u8).contains(&self.slot)
            || !(1..=PROCESS_EPOCHS).contains(&self.process_generation)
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
    Tool {
        address: usize,
        length: usize,
    },
    #[cfg(fs_package_import)]
    Find {
        address: usize,
        length: usize,
    },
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
    env: [&'a [u8]; ENV_COUNT],
    argc: usize,
    envc: usize,
}
impl<'a> Arguments<'a> {
    fn parse(raw: &'a [u8; ARG_BYTES]) -> Result<Self, Error> {
        let short = |at| u16::from_le_bytes([raw[at], raw[at + 1]]) as usize;
        let (argc, envc, used) = (short(0), short(2), short(4));
        if !(1..=20).contains(&argc)
            || envc > ENV_COUNT
            || used > ARG_BYTES - 128
            || short(6) != 1
            || raw[8..16]
                .iter()
                .chain(raw[56 + ENV_COUNT * 2..128].iter())
                .any(|b| *b != 0)
        {
            return Err(Error::Invalid);
        }
        let mut result = Self {
            args: [&[]; 20],
            env: [&[]; ENV_COUNT],
            argc,
            envc,
        };
        let mut position = 0;
        for which in 0..2 {
            let (count, slots, base, bound) = if which == 0 {
                (argc, 20, 16, 160)
            } else {
                (envc, ENV_COUNT, 56, ENV_BYTES)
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
#[cfg(fs_development)]
fn development_command(path: &[u8], a: &Arguments<'_>) -> Result<source::Package, Error> {
    if a.envc != 6
        || ![
            b"PATH=/pkg".as_slice(),
            b"LC_ALL=C",
            b"HOME=/home",
            b"PWD=/home",
            b"ROOT=/pkg",
            b"TMPDIR=/home",
        ]
        .iter()
        .all(|v| a.env[..a.envc].contains(v))
    {
        return Err(Error::Remote(-13));
    }
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    if path == b"/pkg/make"
        && matches!(a.args[0], b"make" | b"/pkg/make")
        && a.args[1] == b"-f/home/Makefile"
        && (a.argc == 2 || a.argc == 3 && make_target(a.args[2]))
    {
        return Ok(source::Package::Make);
    }
    #[cfg(fs_development_cc)]
    if matches!(path, b"/bin/cc" | b"/bin/run") {
        // Offline Slate can launch one verified local package. No named
        // home programs, extra arguments or new file grants on the desktop.
        let installed = cfg!(all(native_interactive, fs_visible_roles, native_desktop_personal,
            not(native_desktop_network))) && path == b"/bin/run" && a.argc == 2
            && a.args[1].strip_prefix(b"@").is_some_and(source::local_name);
        if a.args[0] != path || (cfg!(fs_development_desktop) && a.argc != 1 && !installed) {
            return Err(Error::Remote(-13));
        }
        if path == b"/bin/cc" {
            compiler_start(&a.args[..a.argc])?;
        } else {
            runner_start(&a.args[..a.argc])?;
        }
        return Ok(if path == b"/bin/cc" {
            source::Package::Cc
        } else {
            source::Package::Runner
        });
    }
    if a.argc != 2 {
        return Err(Error::Remote(-13));
    }
    let (name, argument, package): (&[u8], &[u8], _) = match path {
        b"/pkg/bytecount" => (b"bytecount", b"--decimal", source::Package::Bytecount),
        b"/pkg/wc" => (b"wc", b"-l", source::Package::Wc),
        #[cfg(not(fs_development_cc))]
        b"/pkg/cut" => (b"cut", b"-f3", source::Package::ToyboxDev),
        #[cfg(not(fs_development_cc))]
        b"/pkg/grep" => (
            b"grep",
            b"GENERATE_STDIO_H_FALSE\"]=\"\"",
            source::Package::ToyboxDev,
        ),
        #[cfg(fs_development_make)]
        b"/pkg/make" => (b"make", b"--version", source::Package::Make),
        _ => return Err(Error::Remote(-13)),
    };
    if a.args[0] != name && a.args[0] != path || a.args[1] != argument {
        return Err(Error::Remote(-13));
    }
    Ok(package)
}
#[cfg(fs_development)]
fn development_requires_stdin(path: &[u8]) -> bool {
    (cfg!(all(fs_development_terminal, not(fs_development_cc))) || path != b"/pkg/bytecount")
        && !(cfg!(fs_development_make) && path == b"/pkg/make")
}

#[cfg(fs_development_terminal)]
fn terminal_command(path: &[u8]) -> bool {
    matches!(path, b"/pkg/bytecount" | b"/pkg/wc")
        || !cfg!(fs_development_cc) && matches!(path, b"/pkg/grep" | b"/pkg/cut")
}

#[cfg(fs_development_terminal)]
fn terminal_input(
    path: &[u8],
    stdin: Option<u8>,
    terminal_stdin: bool,
    pipe_stdin: bool,
) -> Result<bool, Error> {
    if terminal_stdin && pipe_stdin
        || (terminal_stdin || pipe_stdin) && (stdin.is_some() || !terminal_command(path))
    {
        return Err(Error::Remote(-13));
    }
    Ok(terminal_stdin || pipe_stdin)
}

#[cfg(all(fs_development_make, not(fs_development_disk)))]
fn make_target(name: &[u8]) -> bool {
    #[cfg(fs_development_cc)]
    if source::cc_path(name, false)
        && (name.ends_with(b".o") || name.ends_with(b".a")
            || !name.rsplit(|&c| c == b'/').next().unwrap().contains(&b'.'))
    {
        return true;
    }
    (1..=64).contains(&name.len())
        && name[0] != b'-'
        && name
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
}

#[cfg(all(fs_development_make, not(fs_development_disk)))]
fn make_observation(op: u64, flags: u64, path: &[u8]) -> bool {
    match op {
        9 | 27 => true, // getcwd and realtime
        1 => path == b"/home/Makefile",
        16 => path == b"/home/Makefile" && flags & !64 == 1,
        8 | 22 => matches!(path, b"/home" | b"/home/Makefile"),
        10 | 21 => {
            path == b"/home"
                || source::home_name(source::PM, path).is_ok_and(|name| !name.starts_with(b"."))
        }
        _ => false,
    }
}
#[cfg(fs_development_cc)]
fn runner_options<'a>(args: &[&'a [u8]]) -> Result<(usize, &'a [u8], &'a [u8]), Error> {
    if !(1..=9).contains(&args.len()) {
        return Err(Error::Remote(-13));
    }
    let mut start = 1;
    let mut reads: &[u8] = b"";
    let mut creates: &[u8] = b"";
    if args.get(start) == Some(&b"--read".as_slice()) {
        if args.len() < 4 || !source::cc_path(args[2], false) {
            return Err(Error::Remote(-13));
        }
        reads = args[2];
        start = 3;
    } else {
        if let Some(list) = args.get(start).and_then(|arg| arg.strip_prefix(b"--read=")) {
            runner_list(list, 2)?;
            reads = list;
            start += 1;
        }
        if let Some(list) = args.get(start).and_then(|arg| arg.strip_prefix(b"--create=")) {
            runner_list(list, 3)?;
            creates = list;
            start += 1;
        }
        if !reads.is_empty() && !creates.is_empty()
            && reads.split(|&c| c == b',').any(|read| creates.split(|&c| c == b',').any(|create| create == read))
        {
            return Err(Error::Remote(-13));
        }
    }
    if args.len() > 1
        && (start >= args.len()
            || !(source::cc_path(args[start], false)
                || args[start].strip_prefix(b"@").is_some_and(source::local_name))
            || ((start != 1 || args[start].starts_with(b"@") || args[start].contains(&b'/'))
                && args[start + 1..].iter().any(|arg| arg.is_empty())))
    {
        return Err(Error::Remote(-13));
    }
    Ok((start, reads, creates))
}
#[cfg(fs_development_cc)]
fn runner_list(list: &[u8], limit: usize) -> Result<(), Error> {
    let mut count = 0;
    for name in list.split(|&c| c == b',') {
        count += 1;
        if count > limit || !source::cc_path(name, false)
            || list.split(|&c| c == b',').filter(|other| *other == name).count() != 1
        {
            return Err(Error::Remote(-13));
        }
    }
    Ok(())
}
#[cfg(fs_development_cc)]
fn runner_start(args: &[&[u8]]) -> Result<usize, Error> {
    runner_options(args).map(|(start, _, _)| start)
}

#[cfg(fs_development_cc)]
fn compiler_end(args: &[&[u8]]) -> usize {
    if args.len() >= 3 && args[args.len() - 2] == b"-o" {
        args.len() - 2
    } else {
        args.len()
    }
}
#[cfg(fs_development_cc)]
fn compiler_start(args: &[&[u8]]) -> Result<usize, Error> {
    if args.is_empty() || args.len() > 10 {
        return Err(Error::Remote(-13));
    }
    let compile = args.get(1) == Some(&b"-c".as_slice());
    let archive = args.get(1) == Some(&b"-ar".as_slice());
    let start = if compile || archive { 2 } else { 1 };
    if args.len() == 1 {
        return Ok(start);
    }
    let end = compiler_end(args);
    let names = args.get(start..end).ok_or(Error::Remote(-13))?;
    if names.is_empty()
        || names.len() > 8
        || names
            .iter()
            .enumerate()
            .any(|(i, name)| !source::cc_path(name, true) || names[..i].contains(name))
    {
        return Err(Error::Remote(-13));
    }
    let sources = names.iter().filter(|name| name.ends_with(b".c")).count();
    let headers = names.iter().filter(|name| name.ends_with(b".h")).count();
    let objects = names.iter().filter(|name| name.ends_with(b".o")).count();
    let archives = names.iter().filter(|name| name.ends_with(b".a")).count();
    let valid = if compile {
        sources == 1 && sources + headers == names.len()
    } else if archive {
        objects == names.len() && names.iter().all(|name| name.rsplit(|&c| c == b'/').next().unwrap().len() <= 15)
    } else {
        sources > 0 && sources + headers == names.len()
            || objects > 0 && objects + archives == names.len()
    };
    if !valid {
        return Err(Error::Remote(-13));
    }
    if end != args.len() {
        let output = args[end + 1];
        // The mode's required output suffix is disjoint from all permitted
        // input suffixes. Program outputs cannot have a suffix at all.
        let leaf = output.rsplit(|&c| c == b'/').next().unwrap();
        if !source::cc_path(output, false)
            || if compile {
                !output.ends_with(b".o")
            } else if archive {
                !output.ends_with(b".a")
            } else {
                leaf.contains(&b'.') || leaf == b"Makefile"
            }
        {
            return Err(Error::Remote(-13));
        }
    }
    Ok(start)
}

#[cfg(fs_development_cc)]
struct CompilerGrant {
    binding: Binding,
    committed: bool,
    names: [[u8; 64]; 8],
    lengths: [u8; 8],
    output: [u8; 64],
    output_length: u8,
    output_opened: bool,
    // Runner reads use slots 0..2; exclusive creates use slots 5..8.
    runner: bool,
    created: u8,
}
#[cfg(fs_development_cc)]
impl CompilerGrant {
    fn permits(
        &self,
        binding: Binding,
        cwd: u8,
        op: u64,
        dir: u64,
        flags: u64,
        path: &[u8],
    ) -> bool {
        self.committed
            && self.binding == binding
            && cwd == source::PM
            && op == 16
            && dir == 16
            && (flags & !64 == 1
                && self
                    .names
                    .iter()
                    .zip(self.lengths)
                    .enumerate()
                    .any(|(i, (name, length))| (!self.runner || i < 2)
                        && length != 0 && &name[..usize::from(length)] == path)
                || if self.runner {
                    flags & !64 == (30 | (0o600 << 16))
                        && self.names[5..].iter().zip(&self.lengths[5..]).enumerate()
                            .any(|(i, (name, &length))| self.created & (1 << i) == 0
                                && length != 0 && &name[..usize::from(length)] == path)
                } else {
                    !self.output_opened
                        && self.output_length != 0
                        && flags & !64 == (22 | (0o600 << 16))
                        && &self.output[..usize::from(self.output_length)] == path
                })
    }
}
pub struct Files<T: Channel> {
    descriptions: Descriptions<Source<T>, VIEWS>,
    views: [Option<Binding>; VIEWS],
    cwd: [u8; VIEWS],
    shell: [bool; VIEWS],
    #[cfg(fs_development_desktop)]
    graphical: [bool; VIEWS],
    sequence: [u64; VIEWS],
    pending: [bool; VIEWS],
    ticket: Option<(Binding, Exec)>,
    // At most one foreground Make and one uncommitted copy. Bind both
    // to complete process and map generations, never a reusable slot.
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    maker: Option<Binding>,
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    recipe_copy: Option<Binding>,
    #[cfg(fs_development_cc)]
    compiler: Option<CompilerGrant>,
    #[cfg(all(fs_package_import, not(fs_development)))]
    scopes: [Scope; VIEWS],
    #[cfg(all(fs_package_import, not(fs_development)))]
    enumerated: [[u64; 2]; VIEWS],
    #[cfg(all(fs_package_import, not(fs_development)))]
    pending_enumerated: [[u64; 2]; VIEWS],
    #[cfg(all(fs_package_import, not(fs_development)))]
    ticket_scope: Option<Scope>,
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
            #[cfg(fs_development_desktop)]
            core::ptr::addr_of_mut!((*pointer).graphical).write([false; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).sequence).write([1; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).pending).write([false; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).ticket).write(None);
            #[cfg(fs_development_cc)]
            core::ptr::addr_of_mut!((*pointer).compiler).write(None);
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            {
                core::ptr::addr_of_mut!((*pointer).maker).write(None);
                core::ptr::addr_of_mut!((*pointer).recipe_copy).write(None);
            }
            #[cfg(all(fs_package_import, not(fs_development)))]
            {
                core::ptr::addr_of_mut!((*pointer).scopes).write([Scope::Full; VIEWS]);
                core::ptr::addr_of_mut!((*pointer).enumerated).write([[0; 2]; VIEWS]);
                core::ptr::addr_of_mut!((*pointer).pending_enumerated).write([[0; 2]; VIEWS]);
                core::ptr::addr_of_mut!((*pointer).ticket_scope).write(None);
            }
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
    // Supervisor-only loan. No process FILE operation routes here.
    #[cfg(fs_visible_roles)]
    pub fn visible_read(&mut self, role: u64, offset: u64, work: &mut [u8; 4096]) -> Result<usize, Error> {
        #[cfg(native_desktop_restart)]
        {
            // Check the exact set of views in one pass. Only the two pinned
            // images may be read with both graphical shells still present.
            let last = if matches!(role, 1 | 2) && self.graphical[1] && self.graphical[2]
                && self.shell[..3] == [true; 3] { 2 } else { 0 };
            if self.retired || !self.descriptions.source.ready || self.ticket.is_some()
                || self.views.iter().enumerate().any(|(i, v)| {
                    self.pending[i] || v.is_some() != (i <= last)
                })
            {
                return Err(Error::Invalid);
            }
        }
        #[cfg(not(native_desktop_restart))]
        if self.retired || !self.descriptions.source.ready || self.views[0].is_none()
            || self.views[1..].iter().any(Option::is_some) || self.pending.iter().any(|p| *p)
            || self.ticket.is_some()
        {
            return Err(Error::Invalid);
        }
        self.descriptions.source.client.visible_read(role, offset, work)
    }
    pub fn configure(&mut self, f: impl FnOnce(&mut T) -> Result<(), Error>) -> Result<(), Error> {
        self.descriptions.source.client.configure_channel(f)
    }
    pub fn cleanup(&self) -> Option<[i64; 2]> {
        self.descriptions.source.client.cleanup()
    }
    pub fn abort(&mut self) -> [i64; 2] {
        self.retired = true;
        #[cfg(fs_development_cc)]
        {
            self.compiler = None;
        }
        self.descriptions.source.ready = false;
        self.descriptions.source.client.abort()
    }
    #[cfg(not(fs_development))]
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
    // A fresh interactive image owns an empty description table and starts
    // at /home. It never inherits the waiting serial shell's cwd or handles.
    #[cfg(fs_development_desktop)]
    pub fn admit_graphical_shell(&mut self, b: Binding) -> Result<(), Error> {
        let i = b.index()?;
        if !(1..=2).contains(&i) || self.retired || self.views[0].is_none()
            || self.views[i].is_some() || self.pending[i] || self.ticket.is_some()
            || !self.descriptions.source.ready {
            return Err(Error::Invalid);
        }
        self.descriptions.fresh_view(i).map_err(|_| Error::Protocol)?;
        self.views[i] = Some(b);
        self.cwd[i] = source::PM;
        self.shell[i] = true;
        self.sequence[i] = 1;
        self.graphical[i] = true;
        Ok(())
    }
    pub fn inherit(&mut self, parent: Binding, child: Binding) -> Result<(), Error> {
        let p = self.view(parent)?;
        let c = child.index()?;
        #[cfg(fs_package_import)]
        self.fork_allowed(parent)?;
        if (!cfg!(fs_package_import) && !self.shell[p])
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
        #[cfg(fs_development_desktop)]
        { self.graphical[c] = false; }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        if self.maker == Some(parent) {
            self.shell[c] = false;
            self.recipe_copy = Some(child);
        }
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.scopes[c] = match self.scopes[p] {
                Scope::Find { grant, output } => Scope::FindCopy {
                    grant,
                    output,
                    origin: parent,
                },
                scope => scope,
            };
            self.shell[c] = self.shell[p];
            self.enumerated[c] = self.enumerated[p];
            self.pending_enumerated[c] = [0; 2];
        }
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
        #[cfg(fs_development_cc)]
        if self
            .compiler
            .as_ref()
            .is_some_and(|grant| grant.binding == b)
        {
            self.compiler = None;
        }
        self.descriptions
            .settle_view(i)
            .map_err(|_| Error::Protocol)?;
        self.pending[i] = false;
        self.views[i] = None;
        self.shell[i] = false;
        #[cfg(fs_development_desktop)]
        { self.graphical[i] = false; }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        {
            if self.maker == Some(b) {
                self.maker = None;
                self.recipe_copy = None;
            }
            if self.recipe_copy == Some(b) {
                self.recipe_copy = None;
            }
        }
        self.cwd[i] = source::PM;
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.scopes[i] = Scope::Full;
            self.enumerated[i] = [0; 2];
            self.pending_enumerated[i] = [0; 2];
            if self.ticket.is_some_and(|t| t.0 == b) {
                self.ticket_scope = None;
            }
        }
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
        if cfg!(fs_package_import) && op == 26 {
            if !(2..=510).contains(&n) {
                return Err(Error::Invalid);
            }
            Ok((n as usize).div_ceil(64) * 64)
        } else if matches!(op, 1 | 8 | 10 | 13 | 16 | 19..=22)
            || cfg!(fs_package_import) && op == 25
        {
            if !(1..=255).contains(&n) {
                return Err(Error::Invalid);
            }
            Ok((n as usize).div_ceil(64) * 64)
        } else if op == 17 {
            if n > 4096 {
                return Err(Error::Invalid);
            }
            Ok((n as usize).div_ceil(64) * 64)
        } else if matches!(op, 2..=7 | 9 | 14 | 18 | 23 | 24)
            || op == 27 && cfg!(all(fs_development_make, not(fs_development_disk)))
        {
            Ok(0)
        } else {
            Err(Error::Invalid)
        }
    }
    #[cfg(all(fs_package_import, not(fs_development)))]
    pub fn fork_allowed(&mut self, binding: Binding) -> Result<(), Error> {
        let i = self.view(binding)?;
        let role = match self.scopes[i] {
            Scope::Full | Scope::Callback { .. } => self.shell[i],
            Scope::Find { .. } => !self.shell[i],
            Scope::FindCopy { .. } => false,
        };
        if role && !self.pending[i] && self.ticket.is_none() && self.ticket_scope.is_none() {
            Ok(())
        } else {
            Err(Error::Remote(-13))
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    pub fn verify_outcome(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        self.descriptions.source.verify_import_outcome(work)
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn mark_node(bits: &mut [u64; 2], node: u8) -> Result<(), Error> {
        if node >= 128 {
            return Err(Error::Invalid);
        }
        bits[usize::from(node) / 64] |= 1u64 << (node % 64);
        Ok(())
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn seen_node(&self, view: usize, node: u8) -> bool {
        node < 128 && self.enumerated[view][usize::from(node) / 64] & (1u64 << (node % 64)) != 0
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn inherited_output(&self, view: usize, grant: Grant) -> Result<Option<u8>, Error> {
        if grant.rows.is_some() {
            return Ok(None);
        }
        let ns = &self.descriptions.source.namespace;
        let parent = ns
            .parent(grant.failure.ok_or(Error::Invalid)?)
            .map_err(Error::Remote)?;
        let output = ns.child(parent, b"observed").map_err(Error::Remote)?;
        if ns.metadata(output).map_err(Error::Remote)?.directory
            || !(0..16).any(|fd| {
                self.handle(view, fd)
                    .is_ok_and(|(_, h, _)| h.node == output && h.write)
            })
        {
            return Err(Error::Remote(-13));
        }
        Ok(Some(output))
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn import_root(&self, path: &[u8]) -> bool {
        let shape = path == b"/pkg"
            || path
                .strip_prefix(b"/pkg/.binary-work.")
                .and_then(|p| p.strip_suffix(b"/candidate"))
                .is_some_and(|p| p.len() == 6 && p.iter().all(u8::is_ascii_alphanumeric));
        shape
            && self
                .descriptions
                .source
                .namespace
                .resolve(source::PM, path)
                .is_ok_and(|id| self.descriptions.source.is_directory(id))
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn import_stage(&self, path: &[u8]) -> bool {
        let root = path.strip_suffix(b"/stage/bytecount");
        root.is_some_and(|root| self.import_root(root))
            && self
                .descriptions
                .source
                .namespace
                .resolve(source::PM, path)
                .is_ok_and(|id| self.descriptions.source.is_directory(id))
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn import_script(&self, args: &[&[u8]], root: &[u8]) -> bool {
        let ns = &self.descriptions.source.namespace;
        let file = |p: &[u8]| {
            ns.resolve(source::PM, p)
                .is_ok_and(|id| ns.metadata(id).is_ok_and(|m| !m.directory))
        };
        let joined =
            |p: &[u8], prefix: &[u8], suffix: &[u8]| p.strip_prefix(prefix) == Some(suffix);
        match args {
            [_, b"/pm/mk/check-root.sh", b"state"] => self.import_root(root),
            [_, b"/pm/mk/state.sh", b"verify", r] => *r == root && self.import_root(r),
            [_, b"/pm/mk/state.sh", b"list", b"/pkg"] => root == b"/pkg",
            [_, b"/pm/mk/state.sh", b"files", b"/pkg", b"bytecount"] => root == b"/pkg",
            [_, b"/pm/mk/state.sh", b"register", r, manifest, build, deps] => {
                root == b"/pkg"
                    && *r != root
                    && self.import_root(r)
                    && r.strip_suffix(b"/candidate").is_some_and(|base| {
                        joined(manifest, base, b"/manifest.tsv")
                            && joined(build, base, b"/build.kv")
                            && joined(deps, base, b"/deps")
                    })
                    && file(manifest)
                    && file(build)
                    && file(deps)
            }
            [_, b"/pm/mk/verify-metadata.sh", b"hash-file", path] => file(path),
            [_, b"/pm/mk/verify-metadata.sh", b"manifest", stage, output] => {
                let parent = output.strip_suffix(b"/actual.manifest");
                self.import_stage(stage)
                    && parent.is_some_and(|p| {
                        p.strip_prefix(b"/tmp/pkg-mgr-state.").is_some_and(|token| {
                            token.len() == 6 && token.iter().all(u8::is_ascii_alphanumeric)
                        }) && ns
                            .resolve(source::PM, p)
                            .is_ok_and(|id| self.descriptions.source.is_directory(id))
                    })
            }
            [_, b"/pm/mk/file-mode.sh", path] => {
                file(path)
                    && path
                        .windows(b"/stage/bytecount/".len())
                        .any(|p| p == b"/stage/bytecount/")
            }
            [
                _,
                b"/pm/mk/binary.sh",
                b"native-import",
                b"/pkg",
                b"/bundle",
                descriptor,
                target,
            ] => {
                let digest_matches = |value: &&[u8], id| {
                    let Ok(member) = self.descriptions.source.payload.member(id) else {
                        return false;
                    };
                    value.len() == 64
                        && member.digest.iter().enumerate().all(|(i, byte)| {
                            let hex = b"0123456789abcdef";
                            value[i * 2] == hex[(byte >> 4) as usize]
                                && value[i * 2 + 1] == hex[(byte & 15) as usize]
                        })
                };
                self.descriptions.source.payload.phase() == 4
                    && root == b"/pkg"
                    && digest_matches(descriptor, 12)
                    && digest_matches(target, 14)
            }
            _ => false,
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_read(&self, view: usize, node: u8) -> Result<(), i64> {
        let (grant, output) = match self.scopes[view] {
            Scope::Full => return Ok(()),
            Scope::Find { grant, output }
            | Scope::FindCopy { grant, output, .. }
            | Scope::Callback { grant, output } => (grant, output),
        };
        let ns = &self.descriptions.source.namespace;
        if !ns.attached(node)? {
            return Err(-9);
        }
        let meta = ns.metadata(node)?;
        let failure = grant.failure_matches(node, ns.parent(node)?, ns.name(node)?);
        if ns.below(node, grant.stage)
            || ns.below(node, source::PM)
            || meta.directory && (ns.below(grant.stage, node) || ns.below(source::PM, node))
            || grant.rows == Some(node)
            || output == Some(node)
            || failure
        {
            Ok(())
        } else {
            Err(-13)
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_directory(&self, view: usize, node: u8) -> Result<(), i64> {
        let grant = match self.scopes[view] {
            Scope::Full => return Ok(()),
            Scope::Find { grant, .. }
            | Scope::FindCopy { grant, .. }
            | Scope::Callback { grant, .. } => grant,
        };
        let ns = &self.descriptions.source.namespace;
        if ns.below(node, grant.stage) || ns.below(node, source::PM) {
            Ok(())
        } else {
            Err(-13)
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_write(&self, view: usize, node: u8) -> Result<(), i64> {
        let ns = &self.descriptions.source.namespace;
        match self.scopes[view] {
            Scope::Full => Ok(()),
            Scope::Find { output, .. } | Scope::FindCopy { output, .. } => {
                if output == Some(node) && ns.attached(node)? {
                    Ok(())
                } else {
                    Err(-13)
                }
            }
            Scope::Callback { grant, output } => {
                if ns.attached(node)?
                    && (grant.rows == Some(node)
                        || output == Some(node)
                        || grant.failure_matches(node, ns.parent(node)?, ns.name(node)?))
                {
                    Ok(())
                } else {
                    Err(-13)
                }
            }
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_mutation(&self, view: usize) -> Result<(), i64> {
        if self.scopes[view] == Scope::Full {
            Ok(())
        } else {
            Err(-13)
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_open(&self, view: usize, dir: u8, path: &[u8], flags: u64) -> Result<(), i64> {
        if self.scopes[view] == Scope::Full {
            return Ok(());
        }
        let ns = &self.descriptions.source.namespace;
        let node = ns.resolve(dir, path);
        if flags & 2 == 0 {
            if flags & (4 | 8 | 16 | 32) != 0 {
                return Err(-13);
            }
            return self.scope_read(view, node?);
        }
        let Scope::Callback { grant, .. } = self.scopes[view] else {
            return Err(-13);
        };
        if flags & (1 | 8 | 128) != 0 {
            return Err(-13);
        }
        match node {
            Ok(node) => {
                if grant.rows == Some(node) {
                    if flags & 32 == 0 || flags & 16 != 0 {
                        return Err(-13);
                    }
                } else if !grant.failure_matches(node, ns.parent(node)?, ns.name(node)?) {
                    return Err(-13);
                }
                Ok(())
            }
            Err(-2) => {
                let (parent, name) = match path.iter().rposition(|c| *c == b'/') {
                    None => (dir, path),
                    Some(0) => (source::ROOT, &path[1..]),
                    Some(at) => (ns.resolve(dir, &path[..at])?, &path[at + 1..]),
                };
                if flags & 4 != 0 && grant.may_create(parent, name) {
                    Ok(())
                } else {
                    Err(-13)
                }
            }
            Err(e) => Err(e),
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn enumeration_reply(&self, view: usize, bytes: &[u8]) -> Result<[u64; 2], Error> {
        let Scope::Find { grant, .. } = self.scopes[view] else {
            return Ok([0; 2]);
        };
        let mut result = [0; 2];
        let mut at = 0;
        while at < bytes.len() {
            if bytes.len() - at < 24 {
                return Err(Error::Protocol);
            }
            let row = &bytes[at..];
            let n = u16::from_le_bytes([row[16], row[17]]) as usize;
            let node = u64::from_le_bytes(row[..8].try_into().unwrap())
                .checked_sub(1)
                .and_then(|n| u8::try_from(n).ok())
                .ok_or(Error::Protocol)?;
            if n < 24 || n % 8 != 0 || n > row.len() {
                return Err(Error::Protocol);
            }
            if self.descriptions.source.namespace.below(node, grant.stage) {
                Self::mark_node(&mut result, node)?;
            }
            at += n;
        }
        Ok(result)
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn validate_import_exec(
        &mut self,
        b: Binding,
        path: &[u8],
        raw: &[u8; ARG_BYTES],
    ) -> Result<Exec, Error> {
        let i = self.view(b)?;
        if i == 0
            || self.pending[i]
            || self.ticket.is_some()
            || self.ticket_scope.is_some()
            || !self.descriptions.source.ready
        {
            return Err(Error::Invalid);
        }
        let current = self.scopes[i];
        if !self.shell[i] && !matches!(current, Scope::FindCopy { .. }) {
            return Err(Error::Remote(-13));
        }
        let a = Arguments::parse(raw)?;
        let args = &a.args[..a.argc];
        let name = path.strip_prefix(b"/pm/bin/");
        let installed = path == b"/pkg/stage/bytecount/usr/local/bin/bytecount";
        if (!installed && Source::<T>::called_tool(path).is_none())
            || (a.args[0] != path
                && Some(a.args[0]) != name
                && !(installed && a.args[0] == b"bytecount"))
        {
            return Err(Error::Remote(-13));
        }
        let mut cwd = [0; 256];
        let cwd_len = self
            .descriptions
            .source
            .path(self.cwd[i], &mut cwd)
            .map_err(Error::Remote)?;
        if cwd_len == 0 {
            return Err(Error::Invalid);
        }
        let names: [&[u8]; 12] = [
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
            b"KEY=",
            b"DIGEST=",
        ];
        let mut seen = 0u16;
        let mut root = &b""[..];
        for entry in &a.env[..a.envc] {
            let k = names
                .iter()
                .position(|n| entry.starts_with(n))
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
                3 => v == &cwd[..cwd_len - 1],
                4 => {
                    root = v;
                    self.import_root(v)
                }
                5 => v == b"/tmp",
                6 => !v.is_empty() && v.iter().all(u8::is_ascii_digit),
                7 => self
                    .descriptions
                    .source
                    .namespace
                    .resolve(self.cwd[i], v)
                    .is_ok_and(|n| self.descriptions.source.is_directory(n)),
                10 => matches!(v, b"source_sha256" | b"tools_sha256" | b"source_hash"),
                11 => v.len() == 64 && v.iter().all(|c| matches!(c,b'0'..=b'9'|b'a'..=b'f')),
                _ => v.iter().all(|c| (32..=126).contains(c)),
            };
            if !okay {
                return Err(Error::Remote(-13));
            }
        }
        if seen & 63 != 63 {
            return Err(Error::Invalid);
        }
        let mut next_scope = current;
        let exec = if name == Some(b"sh".as_slice()) {
            match current {
                Scope::FindCopy {
                    grant,
                    output,
                    origin,
                } => {
                    let parent = self.view(origin)?;
                    if self.scopes[parent] != (Scope::Find { grant, output }) {
                        return Err(Error::Remote(-13));
                    }
                    let ns = &self.descriptions.source.namespace;
                    let valid = grant.accepts(
                        args,
                        |p, dirs| {
                            let id = ns.resolve(self.cwd[i], p).ok()?;
                            if !dirs && ns.metadata(id).ok()?.directory {
                                return None;
                            }
                            (grant.context_node(id) || self.seen_node(i, id)).then_some(id)
                        },
                        |id, stage| ns.below(id, stage),
                    );
                    if !valid {
                        return Err(Error::Remote(-13));
                    }
                    next_scope = Scope::Callback { grant, output };
                }
                Scope::Full if self.import_script(args, root) => (),
                _ => return Err(Error::Remote(-13)),
            }
            Exec::Shell
        } else if installed {
            if current != Scope::Full
                || self.descriptions.source.payload.phase() != 8
                || args.len() != 2
                || args[1] != b"--decimal"
            {
                return Err(Error::Remote(-13));
            }
            let bytes = self.descriptions.source.installed;
            if bytes.is_empty() {
                return Err(Error::Protocol);
            }
            Exec::Tool {
                address: bytes.as_ptr() as usize,
                length: bytes.len(),
            }
        } else {
            if matches!(current, Scope::FindCopy { .. } | Scope::Find { .. }) {
                return Err(Error::Remote(-13));
            }
            if let Scope::Callback { grant, .. } = current {
                let allowed = name == Some(b"dirname".as_slice())
                    || grant.rows.is_some() && matches!(name, Some(b"sha256sum" | b"wc" | b"tr"));
                if !allowed {
                    return Err(Error::Remote(-13));
                }
            }
            let bytes = self.descriptions.source.contents[if name == Some(b"awk".as_slice()) {
                0
            } else {
                4
            }];
            if bytes.is_empty() {
                return Err(Error::Protocol);
            }
            if name == Some(b"find".as_slice()) && args.iter().any(|a| *a == b"-exec") {
                if current != Scope::Full {
                    return Err(Error::Remote(-13));
                }
                let ns = &self.descriptions.source.namespace;
                let grant = Grant::bind(args, |p| ns.resolve(self.cwd[i], p).ok())
                    .ok_or(Error::Remote(-13))?;
                if !self.descriptions.source.is_directory(grant.stage) {
                    return Err(Error::Remote(-13));
                }
                let output = self.inherited_output(i, grant)?;
                next_scope = Scope::Find { grant, output };
                Exec::Find {
                    address: bytes.as_ptr() as usize,
                    length: bytes.len(),
                }
            } else {
                Exec::Tool {
                    address: bytes.as_ptr() as usize,
                    length: bytes.len(),
                }
            }
        };
        self.ticket = Some((b, exec));
        self.ticket_scope = Some(next_scope);
        Ok(exec)
    }

    #[cfg(fs_development)]
    pub fn fork_allowed(&mut self, b: Binding) -> Result<(), Error> {
        let i = self.view(b)?;
        let allowed = i == 0 && self.shell[i];
        #[cfg(fs_development_desktop)]
        let allowed = allowed || self.graphical[i] && self.shell[i];
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        let allowed = allowed || self.maker == Some(b);
        #[cfg(fs_development_terminal)]
        let children_allowed = self.views[1..].iter().enumerate().filter(|&(offset, v)| {
            #[cfg(fs_development_desktop)]
            if self.graphical[offset + 1] { return false; }
            #[cfg(not(fs_development_desktop))]
            let _ = offset;
            v.is_some()
        }).count() < 2;
        #[cfg(not(fs_development_terminal))]
        let children_allowed = self.views[1..].iter().flatten().all(|v| *v == b);
        if allowed
            && !self.pending[i]
            && self.ticket.is_none()
            && !self.open_node(source::WC_IMPORT)
            && !self.open_node(source::TOOLS_IMPORT)
            && !(cfg!(fs_development_make) && self.open_node(20))
            && children_allowed
        {
            Ok(())
        } else {
            Err(Error::Remote(-11))
        }
    }

    #[cfg(all(fs_development_desktop, fs_development_cc))]
    fn serial_package_window(&self) -> bool {
        // Fork copies do not carry the graphical flag. Wait for both
        // graphical shell views to settle before admitting installed names.
        !self.graphical.contains(&true)
    }

    // Stream flags are supplied by the supervisor after authenticating the
    // process and validating its inherited terminal or pipe binding. A missing
    // file selector alone never supplies either proof.
    pub fn validate_exec(
        &mut self,
        b: Binding,
        path: &[u8],
        raw: &[u8; ARG_BYTES],
        #[cfg(fs_development)] stdin: Option<u8>,
        #[cfg(fs_development_terminal)] terminal_stdin: bool,
        #[cfg(fs_development_terminal)] pipe_stdin: bool,
    ) -> Result<Exec, Error> {
        #[cfg(all(fs_package_import, not(fs_development)))]
        return self.validate_import_exec(b, path, raw);
        #[cfg(fs_development)]
        {
            let i = self.view(b)?;
            let a = Arguments::parse(raw)?;
            #[cfg(fs_development_desktop)]
            if self.graphical[i] { return Err(Error::Remote(-13)); }
            let allowed = self.shell[i];
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            let allowed = allowed || self.recipe_copy == Some(b) && path != b"/pkg/make";
            if i == 0 || !allowed || self.pending[i] || self.ticket.is_some() {
                return Err(Error::Remote(-13));
            }
            let package = development_command(path, &a)?;
            #[cfg(fs_development_terminal)]
            let stream_stdin = {
                // Compiler and Make callbacks retain their original inherited
                // streams. Only direct shell tools receive a terminal grant.
                let foreground =
                    !cfg!(fs_development_cc) || self.shell[i] && terminal_command(path);
                if !foreground && pipe_stdin {
                    return Err(Error::Remote(-13));
                }
                terminal_input(path, stdin, terminal_stdin && foreground, pipe_stdin)?
            };
            #[cfg(fs_development_cc)]
            let (program_index, reads, creates) = if package == source::Package::Runner {
                runner_options(&a.args[..a.argc])?
            } else {
                (0, b"".as_slice(), b"".as_slice())
            };
            #[cfg(fs_development_cc)]
            let needs_grant = package == source::Package::Cc && a.argc > 1 || program_index > 1;
            #[cfg(fs_development_cc)]
            if self.compiler.is_some() && needs_grant {
                return Err(Error::Remote(-16));
            }
            #[cfg(fs_development_cc)]
            if package == source::Package::Runner && !self.shell[i] {
                return Err(Error::Remote(-13));
            }
            #[cfg(fs_development_cc)]
            let mut cc_input = None;
            let needs_file = development_requires_stdin(path);
            #[cfg(fs_development_terminal)]
            let needs_file = needs_file && !stream_stdin;
            if needs_file
                && !(cfg!(all(fs_development_cc, not(fs_development_desktop)))
                    && matches!(path, b"/bin/cc" | b"/bin/run")
                    && a.argc > 1)
            {
                let selector = stdin.filter(|&v| v < 16).ok_or(Error::Remote(-13))?;
                let (_, input, _) = self.handle(i, u64::from(selector)).map_err(Error::Remote)?;
                let (_, cloexec) = self.file_view(b)?;
                if !input.read
                    || input.write
                    || input.physical.is_none()
                    || cloexec & (1 << selector) != 0
                {
                    return Err(Error::Remote(-13));
                }
                #[cfg(fs_development_cc)]
                if matches!(package, source::Package::Cc | source::Package::Runner) {
                    if !Source::<T>::ordinary_home_input(input) {
                        return Err(Error::Remote(-13));
                    }
                    cc_input = Some(input);
                }
            }
            #[cfg(fs_development_cc)]
            let image = if package == source::Package::Runner {
                if a.argc == 1 {
                    self.descriptions
                        .source
                        .runner_for(cc_input.ok_or(Error::Remote(-13))?)?
                } else {
                    let program = a.args[program_index];
                    if let Some(name) = program.strip_prefix(b"@") {
                        #[cfg(fs_development_desktop)]
                        if !self.serial_package_window() {
                            return Err(Error::Remote(-13));
                        }
                        self.descriptions.source.runner_local(name)?
                    } else if cfg!(fs_development_desktop) {
                        return Err(Error::Remote(-13));
                    } else {
                        self.descriptions.source.runner_named(program)?
                    }
                }
            } else {
                self.descriptions.source.executable_for(package)?
            };
            #[cfg(not(fs_development_cc))]
            let image = self.descriptions.source.executable_for(package)?;
            let address = image.as_ptr() as usize;
            let length = image.len();
            let exec = Exec::Tool { address, length };
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            let exec = if package == source::Package::Make && a.args[1] == b"-f/home/Makefile" {
                // Role 3 is the existing one-level fork-capable tool role.
                Exec::Find { address, length }
            } else {
                exec
            };
            self.ticket = Some((b, exec));
            #[cfg(fs_development_cc)]
            if needs_grant {
                // Reuse the same lifetime-bound foreground grant. Runner
                // creation never uses the compiler replacement output.
                self.compiler = Some(CompilerGrant {
                    binding: b,
                    committed: false,
                    names: [[0; 64]; 8],
                    lengths: [0; 8],
                    output: [0; 64],
                    output_length: 0,
                    output_opened: false,
                    runner: package == source::Package::Runner,
                    created: 0,
                });
                let grant = self.compiler.as_mut().ok_or(Error::Invalid)?;
                if package == source::Package::Runner {
                    for (offset, list) in [(0, reads), (5, creates)] {
                        if !list.is_empty() {
                            for (i, name) in list.split(|&c| c == b',').enumerate() {
                                grant.names[offset + i][..name.len()].copy_from_slice(name);
                                grant.lengths[offset + i] = name.len() as u8;
                            }
                        }
                    }
                } else {
                    let start = compiler_start(&a.args[..a.argc])?;
                    let end = compiler_end(&a.args[..a.argc]);
                    if end != a.argc {
                        let output = a.args[end + 1];
                        grant.output[..output.len()].copy_from_slice(output);
                        grant.output_length = output.len() as u8;
                    }
                    for (i, name) in a.args[start..end].iter().enumerate() {
                        grant.names[i][..name.len()].copy_from_slice(name);
                        grant.lengths[i] = name.len() as u8;
                    }
                }
            }
            Ok(exec)
        }
        #[cfg(not(fs_package_import))]
        {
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
            let names: [&[u8]; ENV_COUNT] = [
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
                #[cfg(all(fs_package_import, not(fs_development)))]
                b"KEY=",
                #[cfg(all(fs_package_import, not(fs_development)))]
                b"DIGEST=",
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
                        .is_ok_and(|node| self.descriptions.source.is_directory(node)),
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    10 => matches!(v, b"source_sha256" | b"tools_sha256"),
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    11 => v.len() == 64 && v.iter().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')),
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
                        .is_ok_and(|n| {
                            n == source::SCRATCH_START || n == source::SCRATCH_START + 1
                        });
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
    }
    pub fn exec_refused(&mut self, b: Binding) -> Result<(), Error> {
        self.view(b)?;
        if self.ticket.is_some_and(|t| t.0 != b) {
            return Err(Error::Invalid);
        }
        self.ticket = None;
        #[cfg(fs_development_cc)]
        if self
            .compiler
            .as_ref()
            .is_some_and(|grant| grant.binding == b)
        {
            self.compiler = None;
        }
        #[cfg(fs_development_make)]
        self.descriptions.source.clear_image();
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.ticket_scope = None;
        }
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
        #[cfg(all(fs_package_import, not(fs_development)))]
        let scope = self.ticket_scope.ok_or(Error::Invalid)?;
        #[cfg(all(fs_package_import, not(fs_development)))]
        let enumeration = if let Scope::Find { grant, .. } = scope {
            let mut bits = [0; 2];
            Self::mark_node(&mut bits, grant.stage)?;
            bits
        } else {
            self.enumerated[i]
        };
        self.descriptions
            .commit_exec_close_in(i)
            .map_err(|_| Error::Protocol)?;
        #[cfg(fs_development_make)]
        self.descriptions.source.clear_image();
        let next = Binding {
            map_generation: generation,
            ..b
        };
        self.views[i] = Some(next);
        self.shell[i] = exec == Exec::Shell;
        #[cfg(fs_development_cc)]
        if let Some(grant) = self.compiler.as_mut().filter(|grant| grant.binding == b) {
            grant.binding = next;
            grant.committed = true;
        }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        {
            if matches!(exec, Exec::Find { .. }) {
                self.maker = Some(next);
            }
            if self.recipe_copy == Some(b) {
                self.recipe_copy = None;
            }
        }
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.scopes[i] = scope;
            self.enumerated[i] = enumeration;
            self.pending_enumerated[i] = [0; 2];
            self.ticket_scope = None;
        }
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
        if self.descriptions.source.is_directory(handle.node) {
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
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            27 => a == 0 && b == 0 && c == 0,
            10 | 13 => a == 0 && (1..=255).contains(&b) && c == 0,
            16 => a <= 16 && (1..=255).contains(&b) && c & !(255 | (0o777 << 16)) == 0,
            19 => a <= 16 && (1..=255).contains(&b) && c & !0o777 == 0,
            20 | 21 => a <= 16 && (1..=255).contains(&b) && c <= 1,
            22 => a <= 16 && (1..=255).contains(&b) && c <= 7,
            #[cfg(fs_package_import)]
            25 => a <= 16 && (1..=255).contains(&b) && matches!(c, 0o644 | 0o755),
            #[cfg(fs_package_import)]
            26 => {
                let first = c & 255;
                a <= 16
                    && c >> 8 <= 16
                    && (1..=255).contains(&first)
                    && b.checked_sub(first)
                        .is_some_and(|second| (1..=255).contains(&second))
            }
            _ => false,
        };
        if !shape {
            return Err(Error::Invalid);
        }
        let mut body = 0;
        #[cfg(all(fs_package_import, not(fs_development)))]
        let mut enumeration = [0; 2];
        let result = (|| -> Result<u64, i64> {
            // Ordinary tools get inherited descriptors. Make observes build
            // metadata; compiler and runner grants read explicit input names.
            #[cfg(fs_development)]
            let allowed = self.shell[i] || matches!(op, 2..=7 | 14 | 17 | 24);
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            let allowed = allowed
                || self.maker == Some(binding) && make_observation(op, c, &workspace[..b as usize]);
            #[cfg(fs_development_cc)]
            let allowed = allowed
                || self.compiler.as_ref().is_some_and(|grant| {
                    grant.permits(binding, self.cwd[i], op, a, c, &workspace[..b as usize])
                });
            #[cfg(fs_development)]
            if !allowed
                || (i != 0
                    && matches!(op, 1 | 16)
                    && workspace[..b as usize].starts_with(b"/dev/pkg/"))
            {
                return Err(-13);
            }
            #[cfg(all(fs_package_import, not(fs_development)))]
            if matches!(op, 19 | 20 | 25 | 26) {
                self.scope_mutation(i)?;
            }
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
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_open(i, dir, &workspace[..b as usize], flags)?;
                    #[cfg(fs_development)]
                    if matches!(
                        &workspace[..b as usize],
                        b"/dev/pkg/import" | b"/dev/pkg/wc/import" | b"/dev/pkg/toybox-dev/import"
                    ) && (self.open_node(source::WC_IMPORT)
                        || self.open_node(source::TOOLS_IMPORT))
                    {
                        return Err(-16);
                    }
                    #[cfg(fs_development_cc)]
                    if self
                        .compiler
                        .as_ref()
                        .is_some_and(|grant| grant.binding == binding && flags & 2 != 0)
                    {
                        // Consume before storage observations. An uncertain or
                        // refused output open cannot replay the write grant.
                        let grant = self.compiler.as_mut().unwrap();
                        if grant.runner {
                            for (i, (name, &length)) in grant.names[5..].iter().zip(&grant.lengths[5..]).enumerate() {
                                if length != 0 && &name[..usize::from(length)] == &workspace[..b as usize] {
                                    grant.created |= 1 << i;
                                }
                            }
                        } else {
                            grant.output_opened = true;
                            self.descriptions.source.compiler_output(dir, &workspace[..b as usize])?;
                        }
                    }
                    #[cfg(fs_development)]
                    if flags & 16 != 0 && !(cfg!(fs_development_cc) && !self.shell[i] && flags & 8 != 0) {
                        let path = &workspace[..b as usize];
                        if let Ok(node) = self.descriptions.source.resolve(dir, path) {
                            if self.open_node(node) {
                                return Err(-16);
                            }
                        }
                    }
                    self.descriptions
                        .open_read_using(i, flags & 64 != 0, |s| {
                            let opened = s.open(dir, &workspace[..b as usize], flags, mode)
                                .map_err(Error::Remote)?;
                            #[cfg(fs_development_cc)]
                            if !self.shell[i] && s.is_directory(opened.node) {
                                // A declared source name can resolve to a directory.
                                // Directory views have no physical descriptor to close.
                                return Err(Error::Remote(-5));
                            }
                            Ok(opened)
                        })
                        .map(|n| n as u64)
                        .map_err(failure)
                }
                2 => {
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, self.handle(i, a)?.1.node)?;
                    self.descriptions
                        .read_in(i, a as i32, b as usize, workspace)
                        .map(|n| {
                            body = n;
                            n as u64
                        })
                        .map_err(failure)
                }
                3 => {
                    #[cfg(fs_development)]
                    if source::import_node(self.handle(i, a)?.1.node) {
                        return Err(-29);
                    }
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, self.handle(i, a)?.1.node)?;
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
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, node)?;
                    if op == 8 || op == 22 {
                        self.access(node, if op == 8 { a } else { c })
                    } else {
                        workspace.fill(0);
                        #[cfg(fs_package_import)]
                        workspace[..112]
                            .copy_from_slice(&self.descriptions.source.raw_metadata(node, None)?);
                        #[cfg(not(fs_package_import))]
                        workspace[..112].copy_from_slice(&self.descriptions.source.metadata(node));
                        body = 112;
                        Ok(u64::from(node) + 1)
                    }
                }
                #[cfg(all(fs_development_make, not(fs_development_disk)))]
                27 => {
                    let (seconds, nanos) =
                        self.descriptions.source.client.realtime().map_err(error)?;
                    workspace.fill(0);
                    put(workspace, 0, seconds);
                    put(workspace, 1, nanos);
                    body = 16;
                    Ok(0)
                }
                9 => {
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, self.cwd[i])?;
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
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_directory(i, node)?;
                    if !self.descriptions.source.is_directory(node) {
                        return Err(-20);
                    }
                    self.access(node, 1)?;
                    self.cwd[i] = node;
                    Ok(0)
                }
                14 => {
                    let (_, handle, _) = self.handle(i, a)?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, handle.node)?;
                    workspace.fill(0);
                    #[cfg(fs_package_import)]
                    workspace[..112].copy_from_slice(
                        &self
                            .descriptions
                            .source
                            .raw_metadata(handle.node, handle.physical)?,
                    );
                    #[cfg(not(fs_package_import))]
                    workspace[..112]
                        .copy_from_slice(&self.descriptions.source.metadata(handle.node));
                    body = 112;
                    Ok(u64::from(handle.node) + 1)
                }
                24 => {
                    let (_, handle, _) = self.handle(i, a)?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, handle.node)?;
                    Ok(u64::from(handle.read)
                        | u64::from(handle.write) << 1
                        | if handle.append { 32 } else { 0 }
                        | if self.descriptions.source.is_directory(handle.node) {
                            128
                        } else {
                            0
                        })
                }
                17 => {
                    let (d, handle, offset) = self.handle(i, a)?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_write(i, handle.node)?;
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
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    {
                        self.scope_directory(i, handle.node)?;
                        self.descriptions
                            .source
                            .snapshot_directory(handle.node, workspace)?;
                    }
                    let (n, next) = self.descriptions.source.getdents(
                        handle.node,
                        offset,
                        &mut workspace[..b as usize],
                    )?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    {
                        enumeration = self.enumeration_reply(i, &workspace[..n]).map_err(error)?;
                    }
                    self.descriptions.descriptions[d]
                        .as_mut()
                        .ok_or(-9i64)?
                        .offset = next;
                    body = n;
                    Ok(n as u64)
                }
                #[cfg(not(fs_development))]
                19 => {
                    let dir = self.directory(i, a)?;
                    // A removed directory keeps its identity until the last open
                    // description closes. The single scratch slot cannot be reused yet.
                    if !cfg!(fs_package_import)
                        && !self.descriptions.source.scratch_exists
                        && self.open_node(source::PRIVATE)
                    {
                        return Err(-16);
                    }
                    self.descriptions
                        .source
                        .mkdir(dir, &workspace[..b as usize], c)?;
                    Ok(0)
                }
                #[cfg(fs_development_cc)]
                19 => {
                    let dir = self.directory(i, a)?;
                    self.descriptions.source.mkdir(dir, &workspace[..b as usize])?;
                    Ok(0)
                }
                #[cfg(all(fs_development, not(fs_development_cc)))]
                19 => Err(-13),
                #[cfg(fs_development)]
                25 => Err(-13),
                #[cfg(all(fs_package_import, not(fs_development)))]
                25 => {
                    let dir = self.directory(i, a)?;
                    self.descriptions
                        .source
                        .chmod(dir, &workspace[..b as usize], c)?;
                    Ok(0)
                }
                #[cfg(fs_package_import)]
                26 => {
                    let source = self.directory(i, a)?;
                    let destination = self.directory(i, c >> 8)?;
                    let (from, to) = workspace[..b as usize].split_at((c & 255) as usize);
                    self.descriptions
                        .source
                        .rename(source, from, destination, to)?;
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
                #[cfg(all(fs_package_import, not(fs_development)))]
                {
                    self.pending_enumerated[i] = enumeration;
                }
                put(&mut reply, 4, value);
                put(&mut reply, 5, body as u64);
            }
            Err(code) => {
                #[cfg(all(fs_package_import, not(fs_development)))]
                {
                    self.pending_enumerated[i] = [0; 2];
                }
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
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            for word in 0..2 {
                self.enumerated[i][word] |= self.pending_enumerated[i][word];
            }
            self.pending_enumerated[i] = [0; 2];
        }
        self.pending[i] = false;
        Ok(())
    }
    fn scratch_clean(&self) -> bool {
        #[cfg(not(fs_development))]
        return self.descriptions.source.clean_scratch();
        #[cfg(fs_development)]
        true
    }
    pub fn shutdown(
        &mut self,
        verify: impl FnOnce(&mut T) -> Result<(), Error>,
    ) -> Result<[i64; 2], Error> {
        if self.views.iter().any(Option::is_some)
            || self.pending.iter().any(|p| *p)
            || self.ticket.is_some()
            || !self.scratch_clean()
        {
            return Err(Error::Invalid);
        }
        self.descriptions.source.release()?;
        self.retired = true;
        self.descriptions.source.client.disconnect_checked(verify)
    }
}

#[cfg(all(test, not(fs_package_import)))]
#[path = "query-files-tests.rs"]
mod tests;

#[cfg(all(test, fs_package_import, not(fs_development)))]
#[path = "import-files-tests.rs"]
mod import_tests;

#[cfg(all(test, fs_development))]
mod development_command_tests {
    use super::*;
    #[test]
    fn development_process_binding_limit_preserves_exact_generation() {
        let maximum = if cfg!(fs_development_cc) { 96 } else { 48 };
        assert_eq!(PROCESS_EPOCHS, maximum);
        for generation in 1..=maximum {
            let binding = Binding {
                slot: 9,
                process_generation: generation,
                handle: 0xb0000000 | u64::from(generation) << 8 | 10,
                map_generation: 2,
            };
            assert_eq!(binding.index(), Ok(8));
            assert_eq!(Binding { handle: binding.handle ^ 256, ..binding }.index(), Err(Error::Invalid));
        }
        let generation = maximum + 1;
        assert_eq!(Binding {
            slot: 9,
            process_generation: generation,
            handle: 0xb0000000 | u64::from(generation) << 8 | 10,
            map_generation: 2,
        }.index(), Err(Error::Invalid));
    }
    #[cfg(fs_development_cc)]
    extern crate std;
    #[cfg(fs_development_cc)]
    use std::vec;
    fn arguments() -> Arguments<'static> {
        let mut a = Arguments {
            args: [&[]; 20],
            env: [&[]; ENV_COUNT],
            argc: 2,
            envc: 6,
        };
        a.args[..2].copy_from_slice(&[b"make", b"--version"]);
        a.env[..6].copy_from_slice(&[
            b"PATH=/pkg",
            b"LC_ALL=C",
            b"HOME=/home",
            b"PWD=/home",
            b"ROOT=/pkg",
            b"TMPDIR=/home",
        ]);
        a
    }
    #[test]
    fn compiler_commands_require_the_profile_and_exact_argument() {
        let mut a = arguments();
        a.argc = 1;
        for path in [b"/bin/cc".as_slice(), b"/bin/run"] {
            a.args[0] = path;
            assert_eq!(
                development_command(path, &a).is_ok(),
                cfg!(fs_development_cc)
            );
            assert!(development_requires_stdin(path));
            a.argc = 2;
            assert!(development_command(path, &a).is_err());
            a.argc = 1;
            a.args[0] = b"cc";
            assert!(development_command(path, &a).is_err());
        }
        for path in [
            b"cc".as_slice(),
            b"/home/cc",
            b"/pkg/cc",
            b"/bin/cc/",
            b"/bin/run/",
        ] {
            a.args[0] = path;
            assert!(development_command(path, &a).is_err());
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_object_modes_select_only_distinct_input_names() {
        for valid in [
            vec![b"/bin/cc".as_slice(), b"-c", b"one.c", b"defs.h"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"two.o"],
        ] {
            assert!(compiler_start(&valid).is_ok());
        }
        for bad in [
            vec![b"/bin/cc".as_slice(), b"-c"],
            vec![b"/bin/cc".as_slice(), b"-c", b"one.c", b"two.c"],
            vec![b"/bin/cc".as_slice(), b"-c", b"one.o"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"defs.h"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"one.c"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"one.o"],
        ] {
            assert!(compiler_start(&bad).is_err());
        }
        let names = [
            b"/bin/cc".as_slice(),
            b"-c",
            b"a.c",
            b"b.h",
            b"c.h",
            b"d.h",
            b"e.h",
            b"f.h",
            b"g.h",
            b"h.h",
        ];
        assert_eq!(compiler_start(&names), Ok(2));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_archives_and_outputs_have_exact_shapes() {
        for valid in [
            vec![
                b"/bin/cc".as_slice(),
                b"-c",
                b"one.c",
                b"defs.h",
                b"-o",
                b"one.o",
            ],
            vec![
                b"/bin/cc".as_slice(),
                b"-ar",
                b"one.o",
                b"two.o",
                b"-o",
                b"lib.a",
            ],
            vec![b"/bin/cc".as_slice(), b"lib.a", b"one.o", b"-o", b"app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"app"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"one.o"],
        ] {
            assert!(compiler_start(&valid).is_ok(), "{valid:?}");
            assert!(compiler_end(&valid) <= valid.len());
        }
        for bad in [
            vec![b"/bin/cc".as_slice(), b"-o", b"app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"Makefile"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"one.c"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"defs.h"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"../app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"/home/app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"app.exe"],
            vec![b"/bin/cc".as_slice(), b"-c", b"one.c", b"-o", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"one.o", b"-o", b"one.o"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"one.c"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"long-object-name.o"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"lib.a", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"-o", b"app", b"one.c"],
        ] {
            assert!(compiler_start(&bad).is_err(), "{bad:?}");
        }
        assert!(make_target(b"lib.a"));
        assert!(make_target(b"obj/cache.o"));
        assert!(make_observation(10, 0, b"/home/src/foo.c"));
        assert!(!make_observation(16, 1, b"/home/src/foo.c"));
        assert!(compiler_start(&[b"/bin/cc", b"-c", b"src/main.c", b"include/a.h", b"-o", b"out/main.o"]).is_ok());
        assert!(compiler_start(&[b"/bin/cc", b"src/main.c", b"-o", b"out/Makefile"]).is_err());
        assert!(!make_target(b"../lib.a"));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn named_compiler_inputs_are_distinct_project_sources_and_runner_arguments_are_bounded() {
        let mut a = arguments();
        a.args[..4].copy_from_slice(&[b"/bin/cc", b"one.c", b"two.c", b"defs.h"]);
        a.argc = 4;
        assert!(development_command(b"/bin/cc", &a).is_ok());
        for name in [
            b"".as_slice(),
            b"../a.c",
            b"a..c",
            b"/home/a.c",
            b"./a.c",
            b"dir/sub/a.c",
            b"dir//a.c",
            b"dir/../a.c",
            b"-a.c",
            b"a.o",
            b".a.c",
            b"a.c\0",
            b"a c.c",
            b"a:c",
        ] {
            a.args[1] = name;
            assert!(development_command(b"/bin/cc", &a).is_err());
        }
        a.args[1] = b"two.c";
        assert!(development_command(b"/bin/cc", &a).is_err());
        a.argc = 2;
        a.args[1] = b"defs.h";
        assert!(development_command(b"/bin/cc", &a).is_err());
        a.args[1] = b"one.c";
        a.argc = 10;
        assert!(development_command(b"/bin/cc", &a).is_err());
        a.argc = 3;
        a.args[..3].copy_from_slice(&[b"/bin/run", b"app", b"--decimal"]);
        assert!(development_command(b"/bin/run", &a).is_ok());
        a.args[1] = b"@freq-1";
        assert!(development_command(b"/bin/run", &a).is_ok());
        for name in [b"@".as_slice(), b"@make", b"@bc.o", b"@../freq", b"@Upper"] {
            a.args[1] = name;
            assert!(development_command(b"/bin/run", &a).is_err());
        }
        a.args[1] = b"app";
        a.args[2] = b"";
        assert!(development_command(b"/bin/run", &a).is_ok());
        a.args[1] = b"";
        assert!(development_command(b"/bin/run", &a).is_err());
        a.argc = 2;
        for name in [
            b"../app".as_slice(),
            b"/home/app",
            b"./app",
            b"-app",
            b".app",
        ] {
            a.args[1] = name;
            assert!(development_command(b"/bin/run", &a).is_err());
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_read_option_selects_one_relative_input_without_changing_plain_arguments() {
        let mut a = arguments();
        for (program, file) in [
            (b"puff".as_slice(), b"input.deflate".as_slice()),
            (b"build/puff".as_slice(), b"data/input.deflate".as_slice()),
            (b"@puff".as_slice(), b"Makefile".as_slice()),
        ] {
            a.args[..5].copy_from_slice(&[b"/bin/run", b"--read", file, program, file]);
            a.argc = 5;
            assert!(development_command(b"/bin/run", &a).is_ok());
            assert_eq!(runner_start(&a.args[..a.argc]), Ok(3));
        }
        for file in [
            b"".as_slice(), b"/home/input", b"/dev/pkg/list", b"../input",
            b"./input", b"a/b/c", b"a//b", b"a/../b", b".hidden", b"-input",
        ] {
            a.args[2] = file;
            assert!(development_command(b"/bin/run", &a).is_err(), "{file:?}");
        }
        a.args[2] = b"input";
        for argc in [2, 3] {
            a.argc = argc;
            assert!(development_command(b"/bin/run", &a).is_err());
        }
        a.args[3] = b"@../puff";
        a.argc = 4;
        assert!(development_command(b"/bin/run", &a).is_err());
        a.args[..10].copy_from_slice(&[
            b"/bin/run", b"--read", b"input", b"@puff", b"1", b"2", b"3", b"4", b"5", b"6",
        ]);
        a.argc = 9;
        assert!(development_command(b"/bin/run", &a).is_ok());
        a.argc = 10;
        assert!(development_command(b"/bin/run", &a).is_err());
        a.argc = 5;
        a.args[4] = b"";
        assert!(development_command(b"/bin/run", &a).is_err());
        a.args[..4].copy_from_slice(&[b"/bin/run", b"puff", b"--read", b"input"]);
        a.argc = 4;
        assert!(development_command(b"/bin/run", &a).is_ok());
        assert_eq!(runner_start(&a.args[..a.argc]), Ok(1));
        assert_eq!(runner_start(&[b"/bin/run"]), Ok(1));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_lists_have_exact_order_distinct_paths_and_unchanged_argument_bounds() {
        for args in [
            vec![b"/bin/run".as_slice(), b"--read=a,b", b"--create=x,y,z", b"@comm", b"a", b"b"],
            vec![b"/bin/run".as_slice(), b"--create=out/x,out/y", b"bin/comm"],
            vec![b"/bin/run".as_slice(), b"--read=a", b"app"],
            vec![b"/bin/run".as_slice(), b"app", b"--read=a,a", b"--create="],
        ] {
            assert!(runner_start(&args).is_ok(), "{args:?}");
        }
        for options in [
            vec![b"--read=".as_slice()], vec![b"--create=".as_slice()],
            vec![b"--read=a,b,c".as_slice()], vec![b"--create=x,y,z,w".as_slice()],
            vec![b"--read=a,a".as_slice()], vec![b"--create=x,x".as_slice()],
            vec![b"--read=a,,b".as_slice()], vec![b"--create=x,".as_slice()],
            vec![b"--read=a,b".as_slice(), b"--create=x,a"],
            vec![b"--create=x".as_slice(), b"--read=a"],
            vec![b"--read=a".as_slice(), b"--read=b"],
            vec![b"--create=x".as_slice(), b"--create=y"],
            vec![b"--read=a".as_slice(), b"--create=/home/x"],
            vec![b"--read=./a".as_slice()], vec![b"--create=a/b/c".as_slice()],
            vec![b"--read=../a".as_slice()], vec![b"--create=.hidden".as_slice()],
            vec![b"--read".as_slice(), b"a", b"--create=x"],
        ] {
            let mut args = vec![b"/bin/run".as_slice()];
            args.extend(options);
            args.push(b"app");
            assert!(runner_start(&args).is_err(), "{args:?}");
        }
        assert!(runner_start(&[b"/bin/run", b"--read=a,b"]).is_err());
        assert!(runner_start(&[b"/bin/run", b"--create=x"]).is_err());
        let mut args: std::vec::Vec<&[u8]> = vec![b"/bin/run", b"--read=a,b", b"--create=x,y,z", b"app", b"1", b"2", b"3", b"4", b"5"];
        assert_eq!(runner_start(&args), Ok(3));
        args.push(b"6");
        assert!(runner_start(&args).is_err());
        let long = [b'a'; 64];
        assert!(runner_list(&long, 2).is_err());
        assert!(runner_list(&long[..63], 2).is_ok());
    }
    #[test]
    fn make_command_is_selected_only_in_its_profile() {
        let mut a = arguments();
        assert_eq!(
            development_command(b"/pkg/make", &a).is_ok(),
            cfg!(fs_development_make)
        );
        assert_eq!(
            development_requires_stdin(b"/pkg/make"),
            !cfg!(fs_development_make)
        );
        a.args[0] = b"/pkg/make";
        assert_eq!(
            development_command(b"/pkg/make", &a).is_ok(),
            cfg!(fs_development_make)
        );
        for path in [b"make".as_slice(), b"/pkg/make-candidate", b"/home/make"] {
            assert!(development_command(path, &a).is_err());
        }
    }
    #[test]
    fn make_rejects_build_arguments_and_uncontrolled_environment() {
        let mut a = arguments();
        for arg in [b"-f".as_slice(), b"all", b"--version=1", b""] {
            a.args[1] = arg;
            assert!(development_command(b"/pkg/make", &a).is_err());
        }
        a.args[1] = b"--version";
        a.argc = 3;
        assert!(development_command(b"/pkg/make", &a).is_err());
        a.argc = 2;
        for env in [
            b"MAKEFLAGS=-f /home/x".as_slice(),
            b"MAKEFILES=/home/x",
            b"PATH=/home",
            b"PWD=/pkg",
            b"LC_ALL=en_US",
            b"HOME=/pkg",
            b"ROOT=/",
            b"TMPDIR=/pkg",
        ] {
            a.env[0] = env;
            assert!(development_command(b"/pkg/make", &a).is_err());
        }
        a = arguments();
        a.env[6] = b"MAKEFLAGS=";
        a.envc = 7;
        assert!(development_command(b"/pkg/make", &a).is_err());
    }
    #[test]
    fn only_embedded_make_accepts_the_fixed_recipe_path() {
        let mut a = arguments();
        let enabled = cfg!(all(fs_development_make, not(fs_development_disk)));
        a.args[1] = b"-f/home/Makefile";
        assert_eq!(development_command(b"/pkg/make", &a).is_ok(), enabled);
        a.argc = 3;
        a.args[2] = b"count-files";
        assert_eq!(development_command(b"/pkg/make", &a).is_ok(), enabled);
        a.args[2] = b"main.o";
        assert_eq!(
            development_command(b"/pkg/make", &a).is_ok(),
            cfg!(fs_development_cc)
        );
        for target in [
            b"".as_slice(),
            b"main.c",
            b"../main.o",
            b"/home/main.o",
            b"-j8",
            b"X=1",
            b"../other",
            b"two words",
            &[b'a'; 65],
        ] {
            a.args[2] = target;
            assert!(development_command(b"/pkg/make", &a).is_err());
        }
        a.argc = 2;
        a.args[1] = b"-f/home/other";
        assert!(development_command(b"/pkg/make", &a).is_err());
    }
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    #[test]
    fn make_may_only_open_the_makefile_for_reading() {
        assert!(make_observation(9, 0, b""));
        assert!(make_observation(27, 0, b""));
        assert!(make_observation(21, 0, b"/home"));
        assert!(make_observation(10, 0, b"/home/Makefile"));
        for flags in 0..256 {
            assert_eq!(
                make_observation(16, flags, b"/home/Makefile"),
                matches!(flags, 1 | 65)
            );
        }
        for path in [
            b"/pkg/wc".as_slice(),
            b"/dev/pkg/import",
            b"/home/.terminfo",
            b"/home/.hidden",
            b"../sources",
            b"/home/nested/sub/input",
            b"/home/../Makefile",
        ] {
            for op in [1, 8, 10, 16, 21, 22] {
                assert!(!make_observation(op, 1, path));
            }
        }
        for op in [13, 18, 19, 20, 23, 25, 26] {
            assert!(!make_observation(op, 0, b"/home/Makefile"));
        }
        for path in [b"sources".as_slice(), b"./count", b"/home/main.c"] {
            for op in [10, 21] {
                assert!(make_observation(op, 0, path));
            }
            for op in [1, 8, 16, 22] {
                assert!(!make_observation(op, 1, path));
            }
        }
    }
    #[cfg(fs_development_terminal)]
    #[test]
    fn terminal_input_requires_an_explicit_grant_and_no_file_alias() {
        for path in [
            b"/pkg/bytecount".as_slice(),
            b"/pkg/wc",
            b"/pkg/grep",
            b"/pkg/cut",
        ] {
            assert_eq!(terminal_input(path, None, false, false), Ok(false));
            let grant = if terminal_command(path) {
                Ok(true)
            } else {
                Err(Error::Remote(-13))
            };
            assert_eq!(terminal_input(path, None, true, false), grant);
            assert_eq!(terminal_input(path, None, false, true), grant);
            assert_eq!(
                terminal_input(path, None, true, true),
                Err(Error::Remote(-13))
            );
            assert_eq!(
                development_requires_stdin(path),
                !cfg!(fs_development_cc) || path != b"/pkg/bytecount"
            );
            for selector in 0..=u8::MAX {
                for (terminal, pipe) in [(true, false), (false, true), (true, true)] {
                    assert_eq!(
                        terminal_input(path, Some(selector), terminal, pipe),
                        Err(Error::Remote(-13))
                    );
                }
                assert_eq!(
                    terminal_input(path, Some(selector), false, false),
                    Ok(false)
                );
            }
        }
        for path in [
            b"/pkg/make".as_slice(),
            b"/bin/cc",
            b"/bin/run",
            b"/home/wc",
            b"/pkg/wc/",
            b"wc",
            b"",
        ] {
            for (terminal, pipe) in [(true, false), (false, true), (true, true)] {
                assert_eq!(
                    terminal_input(path, None, terminal, pipe),
                    Err(Error::Remote(-13))
                );
            }
        }
    }
    #[cfg(fs_development_terminal)]
    #[test]
    fn compiler_terminal_profile_keeps_the_two_tool_allowlist() {
        for path in [b"/pkg/grep".as_slice(), b"/pkg/cut"] {
            assert_eq!(terminal_command(path), !cfg!(fs_development_cc));
            assert_eq!(
                terminal_input(path, None, true, false).is_ok(),
                !cfg!(fs_development_cc)
            );
            assert_eq!(
                terminal_input(path, None, false, true).is_ok(),
                !cfg!(fs_development_cc)
            );
        }
        for path in [b"/bin/cc".as_slice(), b"/bin/run", b"/pkg/make"] {
            assert!(!terminal_command(path));
        }
    }
    #[test]
    fn existing_commands_keep_their_arguments_and_input_rules() {
        let mut a = arguments();
        for (name, arg, path, stdin) in [
            (
                b"bytecount".as_slice(),
                b"--decimal".as_slice(),
                b"/pkg/bytecount".as_slice(),
                cfg!(all(fs_development_terminal, not(fs_development_cc))),
            ),
            (b"wc", b"-l", b"/pkg/wc", true),
            (b"cut", b"-f3", b"/pkg/cut", true),
            (
                b"grep",
                b"GENERATE_STDIO_H_FALSE\"]=\"\"",
                b"/pkg/grep",
                true,
            ),
        ] {
            a.args[..2].copy_from_slice(&[name, arg]);
            assert_eq!(
                development_command(path, &a).is_ok(),
                !(cfg!(fs_development_cc) && matches!(path, b"/pkg/cut" | b"/pkg/grep"))
            );
            assert_eq!(development_requires_stdin(path), stdin);
            a.args[1] = b"--version";
            assert!(development_command(path, &a).is_err());
        }
    }
}

#[cfg(all(test, fs_development_desktop))]
#[path = "graphical-files-tests.rs"]
mod graphical_files_tests;
