// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! Concrete owner composition. Offline construction is not native acceptance.
use abi29_dispatch_core::{
    children::{Children, Identity as Child, Wait},
    startup::Identity,
};
use af07_transport::Endpoints;
use core::mem::MaybeUninit;
use fd_dispatch::Peer;
use fd_startup::{Binding, Plan, Source};
use filesystem_client::Error as FsError;
use filesystem_remote_descriptors::{CopyAttempt, NativeIdentity, Process};
use filesystem_service::channel::{Framed, Io};
use fork_gate::Owner;
use fork_streams::{Caller, Outcome, SessionPipe, State};
use owner_control::{Control, Deadline, Observation};
use owner_dispatch::{Completion, Event};
#[cfg(native_desktop)]
const _: () = assert!(
    cfg!(native_package_hash)
        && fd_startup::BYTES == 304
        && fd_startup::PIPE_COUNT == 2
        && !fd_startup::FILE_SLOTS_16
        && !fd_startup::TERMINAL_BINDINGS,
    "desktop Owner requires the matched two-pipe AEFDB001 factory profile"
);
#[cfg(native_desktop_joint_probe)]
mod desktop_socket;
/// Socket peers selected by the trusted installed launcher, never by a request.
#[cfg(native_desktop_joint_probe)]
#[derive(Clone, Copy)]
pub enum DesktopService {
    XServer,
    GoClient,
}
pub type Channel<K> = Framed<Endpoints<K>>;
type Gate<K> = Owner<Framed<DrainIo<K>>, State>;
/// Only the sole source gets phase state; child Peers retain their old transport.
struct DrainIo<K: Control> {
    endpoints: Endpoints<K>,
    observer: K,
    deadline: Option<Deadline>,
    sequence: u64,
}
impl<K: Control> DrainIo<K> {
    fn arm(&mut self, deadline: Deadline) -> core::result::Result<(), FsError> {
        if self.deadline.is_some() || self.endpoints.cleanup().is_some() {
            return Err(FsError::Invalid);
        }
        self.deadline = Some(deadline);
        Ok(())
    }
}
impl<K: Control> Io for DrainIo<K> {
    #[inline(always)]
    fn transfer(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
        if let Some(deadline) = self.deadline {
            match deadline.check(self.observer.observe_events()) {
                Ok(sequence) => self.sequence = sequence,
                Err(error) => return error,
            }
        }
        self.endpoints.transfer(writing, bytes)
    }
    fn wait(&mut self, writing: bool) -> i64 {
        if let Some(deadline) = self.deadline {
            // Preserve the pre-transfer sequence, including an intervening event.
            match deadline.check(self.observer.park_events(self.sequence, Some(deadline))) {
                Ok(_) => 0,
                Err(error) => error,
            }
        } else {
            self.endpoints.wait(writing)
        }
    }
    fn close(&mut self) -> [i64; 2] {
        self.endpoints.close()
    }
}
#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Native(i64),
    Protocol,
    Source,
    Gate,
    ReturnedHalt,
}
type Result<T> = core::result::Result<T, Error>;
fn require(ok: bool) -> Result<()> {
    if ok { Ok(()) } else { Err(Error::Protocol) }
}
fn zero(raw: i64) -> Result<()> {
    if raw == 0 {
        Ok(())
    } else {
        Err(Error::Native(raw))
    }
}
fn native(id: Identity) -> Result<NativeIdentity> {
    NativeIdentity::admitted(id.slot, id.epoch, id.handle).map_err(|_| Error::Protocol)
}
fn child(id: Identity) -> Result<Child> {
    Child::admitted(id.slot as usize, id.epoch, id.handle).map_err(|_| Error::Protocol)
}
fn caller(id: Identity) -> Caller {
    if id.slot == 1 {
        Caller::Parent
    } else {
        Caller::Participant {
            slot: (id.slot - 1) as usize,
            generation: id.epoch,
        }
    }
}
fn word(frame: &[u8; 32], at: usize) -> u32 {
    u32::from_le_bytes(frame[at..at + 4].try_into().unwrap())
}
fn put(frame: &mut [u8; 32], at: usize, value: u32) {
    frame[at..at + 4].copy_from_slice(&value.to_le_bytes())
}
#[derive(Clone, Copy)]
struct Instance {
    identity: Option<Identity>,
    epoch: u32,
    generation: u64,
    // Labels only: the Peer owns both local endpoint-close obligations.
    writer: u64,
    terminal: Option<i32>,
    collected: bool,
    pending: Option<[u8; 32]>,
    exec_sequence: u64,
}
impl Instance {
    const fn empty() -> Self {
        Self {
            identity: None,
            epoch: 0,
            generation: 0,
            writer: 0,
            terminal: None,
            collected: false,
            pending: None,
            exec_sequence: 0,
        }
    }
    fn id(&self) -> Result<Identity> {
        self.identity.ok_or(Error::Protocol)
    }
}
/// Immutable outcome selectors; these labels grant no native authority.
#[cfg(fs_file_write_wire)]
#[derive(Debug, PartialEq, Eq)]
pub struct FileObservation {
    pub index: usize,
    pub identity: Identity,
    pub generation: u64,
    pub event: owner_dispatch::FileEvent,
}
pub struct Runtime<K: Control> {
    gate: Gate<K>,
    peers: [Option<Peer<Channel<K>>>; 4],
    records: [Instance; 4],
    children: Children,
    kernel: K,
    engine: u64,
    remaining: u32,
    started: bool,
    #[cfg(native_desktop)]
    parent_plan: Option<Plan>,
    #[cfg(native_desktop_joint_probe)]
    socket: desktop_socket::Socket,
    #[cfg(native_desktop_joint_probe)]
    socket_generation: u64,
    #[cfg(fs_file_write_wire)]
    last_file: Option<FileObservation>,
}
impl<K: Control> Runtime<K> {
    /// After verifying and launching the selected service, bind only its
    /// current authenticated channel. Ordinary fork cannot enroll a worker.
    #[cfg(native_desktop_joint_probe)]
    pub fn admit_desktop_service(
        &mut self,
        service: DesktopService,
        id: Identity,
        generation: u64,
    ) -> core::result::Result<(), i32> {
        let index = match service {
            DesktopService::XServer => desktop_socket::X_SERVER,
            DesktopService::GoClient => desktop_socket::GO_CLIENT,
        };
        let record = &self.records[index];
        if id.slot as usize != index + 1
            || id.epoch != 1
            || record.identity != Some(id)
            || record.generation != generation
            || record.terminal.is_some()
            || self.peers[index].is_none()
        {
            return Err(-13);
        }
        self.socket.admit(index, generation)
    }
    /// Single final-slot initialization. The caller retains native obligations
    /// on every failure; no rollback or clean engine export is inferred.
    #[cfg(not(fs_home_owner))]
    pub fn connect_in_place(
        slot: &mut MaybeUninit<Self>,
        kernel: K,
        engine: u64,
        channel: Channel<K>,
        epoch: u64,
        remaining: u32,
    ) -> Result<&mut Self> {
        require(remaining > 0 && remaining <= 1_000_000)?;
        Self::connect_selected(slot, kernel, engine, channel, epoch, remaining)
            .map_err(|_| Error::Source)
    }
    /// Both delegated grants must validate before a Runtime reference exists.
    #[cfg(fs_home_owner)]
    pub fn connect_home_in_place(
        slot: &mut MaybeUninit<Self>,
        kernel: K,
        engine: u64,
        channel: Channel<K>,
        epoch: u64,
        remaining: u32,
    ) -> core::result::Result<&mut Self, filesystem_client::ConnectFailure> {
        Self::connect_selected(slot, kernel, engine, channel, epoch, remaining)
    }
    #[inline(never)]
    fn connect_selected(
        slot: &mut MaybeUninit<Self>,
        kernel: K,
        engine: u64,
        mut channel: Channel<K>,
        epoch: u64,
        remaining: u32,
    ) -> core::result::Result<&mut Self, filesystem_client::ConnectFailure> {
        use filesystem_service::Channel as _;
        if remaining == 0 || remaining > 1_000_000 || (cfg!(fs_home_owner) && engine == 0) {
            return Err(filesystem_client::ConnectFailure {
                error: FsError::Invalid,
                cleanup: channel.close(),
            });
        }
        let console = core::array::from_fn(|i| {
            Some(Source {
                reference: 0x7a000001 | (i as u32) << 16,
                selector: i as u32,
                rights: if i == 0 { 1 } else { 2 },
                bound: 16,
            })
        });
        let streams =
            State::new(console, [SessionPipe::new(), SessionPipe::new()]).map_err(|_| {
                filesystem_client::ConnectFailure {
                    error: FsError::Invalid,
                    cleanup: channel.close(),
                }
            })?;
        let channel = Framed(DrainIo {
            endpoints: channel.0,
            observer: kernel.clone(),
            deadline: None,
            sequence: 0,
        });
        let pointer = slot.as_mut_ptr();
        // SAFETY: exclusive aligned MaybeUninit storage. Only the uninitialized
        // gate field is borrowed. No enclosing Runtime reference exists yet.
        let gate = unsafe {
            &mut *core::ptr::addr_of_mut!((*pointer).gate).cast::<MaybeUninit<Gate<K>>>()
        };
        #[cfg(not(fs_home_owner))]
        Owner::connect_in_place(gate, channel, epoch, streams)?;
        #[cfg(fs_home_owner)]
        Owner::connect_home_in_place(gate, channel, epoch, streams)?;
        // SAFETY: gate is fully initialized; all remaining valid fields are moved
        // exactly once without fallible work or callbacks before publication.
        Ok(unsafe {
            for i in 0..4 {
                core::ptr::addr_of_mut!((*pointer).peers)
                    .cast::<Option<Peer<Channel<K>>>>()
                    .add(i)
                    .write(None);
                core::ptr::addr_of_mut!((*pointer).records)
                    .cast::<Instance>()
                    .add(i)
                    .write(Instance::empty());
            }
            core::ptr::addr_of_mut!((*pointer).children).write(Children::new());
            core::ptr::addr_of_mut!((*pointer).kernel).write(kernel);
            core::ptr::addr_of_mut!((*pointer).engine).write(engine);
            core::ptr::addr_of_mut!((*pointer).remaining).write(remaining);
            core::ptr::addr_of_mut!((*pointer).started).write(false);
            #[cfg(native_desktop)]
            core::ptr::addr_of_mut!((*pointer).parent_plan).write(None);
            #[cfg(native_desktop_joint_probe)]
            core::ptr::addr_of_mut!((*pointer).socket).write(desktop_socket::Socket::default());
            #[cfg(native_desktop_joint_probe)]
            core::ptr::addr_of_mut!((*pointer).socket_generation).write(0);
            #[cfg(fs_file_write_wire)]
            core::ptr::addr_of_mut!((*pointer).last_file).write(None);
            slot.assume_init_mut()
        })
    }
    #[cfg(fs_file_write_wire)]
    pub fn last_file(&self) -> Option<&FileObservation> {
        self.last_file.as_ref()
    }
    /// Current sole-source closes, including retirement after the original
    /// receipt was copied. This neither changes that receipt nor settles natives.
    #[cfg(fs_file_write_wire)]
    pub fn source_cleanup(&self) -> Option<[i64; 2]> {
        self.gate.cleanup()
    }
    fn step(&mut self) -> Result<()> {
        if self.remaining == 0 {
            return Err(Error::Native(-110));
        }
        self.remaining -= 1;
        Ok(())
    }
    fn observe(&mut self) -> Result<u64> {
        self.step()?;
        let r = self.kernel.ctl(0x2a000, 0xe002, 0);
        zero(r.0)?;
        Ok(r.1)
    }
    fn park(&mut self, sequence: u64) -> Result<()> {
        self.step()?;
        zero(self.kernel.park_events(sequence, None).0)
    }
    fn allocate_pair(&mut self) -> Result<[u64; 4]> {
        pairs(&mut self.kernel, 0xd001)
    }
    #[inline(never)]
    fn launch_parent(&mut self, workspace: &mut [u8; 4096]) -> Result<()> {
        #[cfg(not(native_desktop_services))]
        let (id, pair) = {
            let pair = self.allocate_pair()?;
            let mut args = [0; 272];
            args[0] = 1;
            args[16..18].copy_from_slice(b"sh");
            #[cfg(not(native_desktop))]
            let raw = self.kernel.launch(&args, pair[0], pair[3]);
            #[cfg(all(native_desktop, not(native_desktop_file)))]
            let raw = desktop_exec::launch_manager_owned(
                &mut [0; 512],
                pair[0],
                pair[3],
                |args, reader, writer| self.kernel.launch_desktop(args, reader, writer),
            )
            .map_err(|_| Error::Protocol)? as i64;
            #[cfg(native_desktop_file)]
            let raw = {
                let kernel = &mut self.kernel;
                let grant = self
                    .gate
                    .admit(|files, _| {
                        files.bootstrap_client(|client| {
                            #[cfg(native_desktop_installed)]
                            {
                                desktop_program::stage_role(
                                    client,
                                    kernel,
                                    desktop_program::initial(),
                                )
                            }
                            #[cfg(not(native_desktop_installed))]
                            {
                                desktop_program::stage(client, kernel)
                            }
                        })
                    })
                    .map_err(|_| Error::Gate)?
                    .map_err(|_| Error::Source)?
                    .map_err(Error::Native)?;
                let mut arguments = [0; 512];
                // One explicit startup name, no environment and no lookup authority
                // delegated to the new program.
                #[cfg(native_desktop_installed)]
                desktop_program::arguments(&mut arguments);
                #[cfg(not(native_desktop_installed))]
                {
                    arguments[0] = 1;
                    arguments[4] = 7;
                    arguments[6] = 1;
                    arguments[128..134].copy_from_slice(b"thread");
                }
                let result = self
                    .kernel
                    .launch_desktop_image(0, grant, &arguments, pair[0], pair[3]);
                if self.kernel.desktop_image(0x2300f, grant, &[], 0) != 0 {
                    return Err(Error::Protocol);
                }
                if result.0 < 0 {
                    return Err(Error::Native(result.0));
                }
                if result.0 != 0xb0000102 {
                    return Err(Error::Protocol);
                }
                result.0
            };
            let id = Identity::admitted(1, 1, raw as u64).map_err(|_| Error::Native(raw))?;
            let process = self
                .gate
                .admit(|files, _| {
                    files
                        .admitted_shell(native(id)?, 7)
                        .map_err(|_| Error::Source)
                })
                .map_err(|_| Error::Gate)??;
            self.install(0, id, process, pair)?;
            (id, pair)
        };
        #[cfg(native_desktop_services)]
        let (id, pair) = self.launch_installed(None)?;
        // FVWM cannot open the display until it receives its startup frame.
        #[cfg(native_desktop_services)]
        {
            self.launch_service(DesktopService::XServer, workspace)?;
            while !self.socket.listening(desktop_socket::X_SERVER) {
                let sequence = self.observe()?;
                let progress = self.poll(desktop_socket::X_SERVER, workspace)?;
                require(self.records[desktop_socket::X_SERVER].terminal.is_none())?;
                if !progress {
                    self.park(sequence)?;
                }
            }
        }
        self.start_worker(id, pair, workspace)
    }
    #[inline(never)]
    fn start_worker(
        &mut self,
        id: Identity,
        pair: [u64; 4],
        workspace: &mut [u8; 4096],
    ) -> Result<()> {
        let mut plan = Plan {
            identity: id,
            shell: 1,
            parent: if id.slot == 1 {
                7
            } else {
                self.records[0].id()?.pid
            },
            generation: pair[0],
            bindings: [Binding::default(); 16],
            sources: [Source::default(); 7],
            history: [0; 2],
        };
        if id.slot == 1 {
            for i in 0..3 {
                plan.bindings[i] = Binding {
                    kind: 1,
                    selector: i as u8,
                    cloexec: u8::from(cfg!(native_desktop)),
                };
                plan.sources[i] = Source {
                    reference: 0x7a000001 | (i as u32) << 16,
                    selector: i as u32,
                    rights: if i == 0 { 1 } else { 2 },
                    bound: 16,
                };
            }
        }
        let writer = pair[1];
        let scratch: &mut [u8; 304] = (&mut workspace[..304]).try_into().unwrap();
        fd_startup::encode(&plan, scratch).map_err(|_| Error::Protocol)?;
        fork_transport::transfer(&mut self.kernel, writer, scratch, &mut self.remaining, true)
            .map_err(Error::Native)?;
        workspace.fill(0);
        ready(&mut self.kernel, plan.identity.handle, &mut self.remaining)
            .map_err(Error::Native)?;
        Ok(())
    }
    #[cfg(native_desktop_services)]
    #[inline(never)]
    fn launch_installed(
        &mut self,
        service: Option<DesktopService>,
    ) -> Result<(Identity, [u64; 4])> {
        use desktop_program::Role;
        let mut args = [0; 512];
        let (index, role) = match service {
            None => {
                desktop_exec::manager_arguments(&mut args);
                (0, Role::Manager)
            }
            Some(DesktopService::XServer) => {
                desktop_exec::pack(&[b"/usr/libexec/aether/Xvfb", b":0"], &mut args);
                (desktop_socket::X_SERVER, Role::XServer)
            }
            Some(DesktopService::GoClient) => {
                #[cfg(native_desktop_stock)]
                {
                    require(self.socket.committed && self.socket.listening(1))?;
                    desktop_exec::pack(
                        &[b"/usr/local/libexec/fvwm3/1.1.6/fvwm-desktop-worker"],
                        &mut args,
                    );
                }
                #[cfg(not(native_desktop_stock))]
                desktop_exec::pack(&[b"/usr/libexec/aether/go-command-client"], &mut args);
                (desktop_socket::GO_CLIENT, Role::GoClient)
            }
        };
        require(self.records[index].identity.is_none() && self.records[index].epoch == 0)?;
        let pair = self.allocate_pair()?;
        let kernel = &mut self.kernel;
        let grant = self
            .gate
            .admit(|files, _| {
                let stage = |client: &mut _| desktop_program::stage_role(client, kernel, role);
                if index == 0 {
                    files.bootstrap_client(stage)
                } else {
                    files.desktop_client(stage)
                }
            })
            .map_err(|_| Error::Gate)?
            .map_err(|_| Error::Source)?
            .map_err(Error::Native)?;
        let slot = index as u32 + 1;
        let destination = if index == 0 { 0 } else { slot as u64 };
        let result = kernel.launch_desktop_image(destination, grant, &args, pair[0], pair[3]);
        zero(kernel.desktop_image(0x2300f, grant, &[], 0))?;
        if result.0 < 0 {
            return Err(Error::Native(result.0));
        }
        let id = Identity::admitted(slot, 1, result.0 as u64).map_err(|_| Error::Protocol)?;
        let process = self
            .gate
            .admit(|files, _| {
                let identity = native(id)?;
                if index == 0 {
                    files.admitted_shell(identity, 7)
                } else {
                    files.admitted_service(identity)
                }
                .map_err(|_| Error::Source)
            })
            .map_err(|_| Error::Gate)??;
        self.install(index, id, process, pair)?;
        Ok((id, pair))
    }
    #[cfg(native_desktop_services)]
    fn launch_service(
        &mut self,
        service: DesktopService,
        workspace: &mut [u8; 4096],
    ) -> Result<()> {
        let (id, pair) = self.launch_installed(Some(service))?;
        self.start_worker(id, pair, workspace)?;
        self.admit_desktop_service(service, id, pair[0])
            .map_err(|_| Error::Protocol)
    }
    fn install(
        &mut self,
        index: usize,
        id: Identity,
        process: Process,
        pair: [u64; 4],
    ) -> Result<()> {
        require(self.peers[index].is_none() && self.records[index].identity.is_none())?;
        self.records[index] = Instance {
            identity: Some(id),
            epoch: id.epoch,
            generation: pair[0],
            writer: pair[1],
            ..Instance::empty()
        };
        let io =
            Endpoints::new(self.kernel.clone(), pair[2], pair[1]).map_err(|_| Error::Protocol)?;
        self.peers[index] =
            Some(Peer::bind(Framed(io), process, pair[0]).map_err(|_| Error::Protocol)?);
        Ok(())
    }
    #[inline(never)]
    fn terminal(&mut self, index: usize) -> Result<bool> {
        if self.records[index].identity.is_none() {
            return Ok(false);
        }
        if self.records[index].terminal.is_some() {
            return Ok(true);
        }
        let id = self.records[index].id()?;
        let status = self.kernel.ctl(0x20001, id.handle, 0);
        if status.0 < 0 {
            return Err(Error::Native(status.0));
        }
        if status.0 == 0 {
            return Ok(false);
        }
        let value = if status.2 == 1 && (1..=256).contains(&status.0) {
            ((status.0 - 1) as i32) << 8
        } else if status.2 == 3 && status.0 == 144 {
            15
        } else {
            return Err(Error::Protocol);
        };
        #[cfg(native_desktop_services)]
        if index >= desktop_socket::X_SERVER {
            // Service processes are direct launches, never waitable fork children.
            self.socket.retire(index);
            self.records[index].terminal = Some(value);
            self.records[index].pending = None;
            self.records[index].collected = true;
            return Ok(true);
        }
        self.gate
            .admit(|_, streams| streams.confirmed_terminal(caller(id)))
            .map_err(|_| Error::Gate)?
            .map_err(|_| Error::Protocol)?;
        if index != 0 {
            self.children
                .terminal(child(id)?, value)
                .map_err(|_| Error::Protocol)?;
        }
        #[cfg(native_desktop_joint_probe)]
        self.socket.retire(index);
        self.records[index].terminal = Some(value);
        self.records[index].pending = None;
        Ok(true)
    }
    #[inline(never)]
    fn reclaim(&mut self, index: usize) -> Result<()> {
        let record = self.records[index];
        let id = record.id()?;
        require(record.terminal.is_some() && (index == 0 || record.collected))?;
        let peer = self.peers[index].as_mut().ok_or(Error::Protocol)?;
        require(peer.close() == [0; 2])?;
        zero(self.kernel.ctl(0x20002, id.handle, 0).0)?;
        require(self.kernel.ctl(0x20001, id.handle, 0).0 == -9)?;
        self.gate
            .admit(|files, _| {
                let process = files.current(native(id)?).map_err(|_| Error::Source)?;
                files.settled(process).map_err(|_| Error::Source)
            })
            .map_err(|_| Error::Gate)??;
        if index != 0 && !(cfg!(native_desktop_services) && index >= 2) {
            self.children
                .reclaimed(child(id)?)
                .map_err(|_| Error::Protocol)?;
        }
        self.peers[index] = None;
        self.records[index] = Instance {
            epoch: record.epoch,
            ..Instance::empty()
        };
        Ok(())
    }
    fn stopped(&mut self, index: usize, deadline: Deadline) -> Result<()> {
        if self.records[index].identity.is_none() {
            return Ok(());
        }
        self.drain_checkpoint(deadline)?;
        if self.terminal(index)? {
            return self.drain_checkpoint(deadline);
        }
        zero(
            self.kernel
                .ctl(0x20007, self.records[index].id()?.handle, 0)
                .0,
        )?;
        loop {
            let sequence = drain_observe(&mut self.kernel, &mut self.remaining, deadline)
                .map_err(Error::Native)?;
            if self.terminal(index)? {
                return self.drain_checkpoint(deadline);
            }
            drain_park(&mut self.kernel, &mut self.remaining, sequence, deadline)
                .map_err(Error::Native)?;
        }
    }
    fn drain_checkpoint(&mut self, deadline: Deadline) -> Result<()> {
        drain_observe(&mut self.kernel, &mut self.remaining, deadline)
            .map(|_| ())
            .map_err(Error::Native)
    }
    fn begin_drain(&mut self) -> Result<Deadline> {
        self.step()?;
        let observed = Observation::checked(self.kernel.observe_events()).map_err(Error::Native)?;
        // The installed joint desktop also exports a multi-megabyte pool.
        // Reserve one 15 s drain within its 180 s guest ceiling. Never
        // renew on progress or change the smaller service experiments.
        let allowance = if cfg!(native_desktop_joint_probe) {
            1500
        } else {
            500
        };
        let deadline = Deadline::after(observed.tick, allowance).map_err(Error::Native)?;
        self.gate
            .admit(|files, _| files.configure_channel(|channel| channel.0.arm(deadline)))
            .map_err(|_| Error::Gate)?
            .map_err(|_| Error::Source)?;
        Ok(deadline)
    }
    #[inline(never)]
    fn copy(&mut self, mut plan: Plan, workspace: &mut [u8; 4096]) -> Result<()> {
        #[cfg(native_desktop)]
        {
            self.parent_plan = Some(Plan {
                identity: plan.identity,
                shell: plan.shell,
                parent: plan.parent,
                generation: plan.generation,
                bindings: plan.bindings,
                sources: plan.sources,
                history: plan.history,
            });
        }
        let sequence = self.gate.sequence();
        let parent = self.records[0].id()?;
        let freeze = loop {
            let observed = self.observe()?;
            let raw = self.kernel.ctl(0x23004, parent.handle, 0).0;
            if raw < 0 {
                return Err(Error::Native(raw));
            }
            if raw > 0 {
                break raw as u64;
            }
            self.park(observed)?;
        };
        let index = (1..if cfg!(native_desktop_services) { 2 } else { 4 })
            .find(|&i| self.records[i].identity.is_none() && self.records[i].epoch < 15)
            .ok_or(Error::Native(-28))?;
        let epoch = self.records[index].epoch + 1;
        let slot = index as u32 + 1;
        let target = NativeIdentity::admitted(
            slot,
            epoch,
            0xb0000000 | (epoch as u64) << 8 | (slot as u64 + 1),
        )
        .map_err(|_| Error::Protocol)?;
        let pair = self.allocate_pair()?;
        // Source key is obtained without reopening admission while Capturing.
        let parent_key = self
            .gate
            .captured_process(native(parent)?)
            .map_err(|_| Error::Gate)?;
        let mut staged = false;
        let copied = self
            .gate
            .copy(sequence, parent_key, target, parent.pid, &plan, |streams| {
                if let Err(error) = streams.stage_child(target.pid, &plan) {
                    return CopyAttempt::Refused(i64::from(error));
                }
                staged = true;
                let raw = self
                    .kernel
                    .copy(parent.handle, slot, freeze, pair[0], pair[3]);
                if raw == target.handle as i64 {
                    CopyAttempt::Copied {
                        identity: target,
                        parent_pid: parent.pid,
                    }
                } else if (-4095..=-1).contains(&raw) {
                    CopyAttempt::Refused(raw)
                } else {
                    CopyAttempt::Unknown(raw)
                }
            })
            .map_err(|_| Error::Gate)?;
        match copied {
            Ok(process) => {
                let id =
                    Identity::admitted(slot, epoch, target.handle).map_err(|_| Error::Protocol)?;
                self.children
                    .admit(child(id)?)
                    .map_err(|_| Error::Protocol)?;
                self.install(index, id, process, pair)?;
                #[cfg(native_desktop_joint_probe)]
                if index == 1 && self.socket_generation == 0 {
                    self.socket.inherit();
                    self.socket_generation = pair[0];
                }
                plan.identity = id;
                plan.parent = parent.pid;
                plan.generation = pair[0];
                fork_transport::publish(
                    &mut self.gate,
                    &mut self.kernel,
                    fork_transport::Publication {
                        sequence,
                        startup: &plan,
                        child_writer: pair[1],
                        child_reader: pair[2],
                        parent_writer: self.records[0].writer,
                    },
                    &mut self.remaining,
                    (&mut workspace[..304]).try_into().unwrap(),
                )
                .map_err(|_| Error::Gate)?;
            }
            Err(filesystem_remote_descriptors::CopyInheritanceError::Refused(error)) => {
                let outcome = self
                    .gate
                    .resolve_native_refusal(sequence, error, |streams| {
                        if staged {
                            streams.cancel_stage(target.pid).map_err(i64::from)?;
                        }
                        let closed = pair.map(|endpoint| self.kernel.close(endpoint));
                        if closed != [0; 4] {
                            return Err(-5);
                        }
                        Ok(self.kernel.ctl(0x23005, parent.handle, freeze).0)
                    })
                    .map_err(|_| Error::Gate)?;
                require(outcome == Ok(0))?;
                fork_transport::refuse(
                    &mut self.gate,
                    &mut self.kernel,
                    sequence,
                    error,
                    self.records[0].writer,
                    &mut self.remaining,
                    (&mut workspace[..304]).try_into().unwrap(),
                )
                .map_err(|_| Error::Gate)?;
            }
            Err(_) => return Err(Error::Gate),
        }
        workspace.fill(0);
        Ok(())
    }
    #[inline(never)]
    fn stream(
        kernel: &mut K,
        children: &mut Children,
        records: &mut [Instance; 4],
        #[cfg(native_desktop)] parent_plan: &mut Option<Plan>,
        #[cfg(native_desktop_joint_probe)] socket: &mut desktop_socket::Socket,
        #[cfg(native_desktop_joint_probe)] socket_generation: u64,
        request: (usize, &[u8; 32]),
        streams: &mut State,
        peer: &mut Peer<Channel<K>>,
        remaining: &mut u32,
    ) -> core::result::Result<Completion, i64> {
        let (index, frame) = request;
        let id = records[index].identity.ok_or(-9)?;
        #[cfg(native_desktop_joint_probe)]
        if word(frame, 0) == 0x534b {
            let role = if id.epoch == 1
                && id.slot as usize == index + 1
                && records[index].terminal.is_none()
                && (index == 0
                    || (index == 1
                        && socket_generation != 0
                        && records[index].generation == socket_generation)
                    || socket.current(index, records[index].generation))
            {
                index
            } else {
                usize::MAX
            };
            let mut reply = if word(frame, 4) == 10 {
                let selector = word(frame, 8) as usize;
                let result = if role > 1
                    || !(3..=6).contains(&selector)
                    || frame[16..].iter().any(|b| *b != 0)
                {
                    -13
                } else {
                    streams
                        .pipe_mut((selector - 3) / 2)
                        .and_then(|p| p.readiness(caller(id), word(frame, 12), (selector - 3) % 2))
                        .unwrap_or_else(|e| e)
                };
                let mut out = [0; 32];
                put(&mut out, 0, result as u32);
                out
            } else {
                socket.request(role, frame)
            };
            owner_dispatch::reply(peer, &mut reply, remaining)?;
            return Ok(Completion::Replied);
        }
        let mut reserved = None;
        let outcome = if word(frame, 0) == 68 {
            if index != 0 || frame[12..].iter().any(|b| *b != 0) || word(frame, 8) > 1 {
                return Err(-22);
            }
            match children
                .wait(word(frame, 4) as i32, word(frame, 8) == 1)
                .map_err(i64::from)?
            {
                Wait::Pending => Outcome::Pending,
                Wait::NoChange => Outcome::Reply([0; 32]),
                Wait::NoChild => {
                    let mut raw = [0; 32];
                    put(&mut raw, 0, (-10i32) as u32);
                    Outcome::Reply(raw)
                }
                Wait::Ready { identity, status } => {
                    let mut raw = [0; 32];
                    put(&mut raw, 0, identity.pid as u32);
                    put(&mut raw, 4, status as u32);
                    reserved = Some(identity);
                    Outcome::Reply(raw)
                }
            }
        } else {
            streams.request(caller(id), frame, |writing, bytes| {
                kernel.serial(writing, bytes)
            })
        };
        match outcome {
            Outcome::Pending
                if cfg!(native_desktop)
                    && (1..=2).contains(&word(frame, 0))
                    && word(frame, 8) >= 3 =>
            {
                let mut raw = [0; 32];
                put(&mut raw, 0, (-11i32) as u32);
                owner_dispatch::reply(peer, &mut raw, remaining)?;
                Ok(Completion::Replied)
            }
            Outcome::Pending => Ok(Completion::Pending),
            Outcome::Reply(mut raw) => {
                #[cfg(native_desktop)]
                if index == 0 && word(frame, 0) == 3 && word(&raw, 0) == 0 {
                    if let Some(plan) = parent_plan.as_mut() {
                        let selector = word(frame, 8) as usize;
                        if selector < plan.sources.len() {
                            for binding in &mut plan.bindings {
                                if binding.kind != 0 && binding.selector as usize == selector {
                                    *binding = Binding::default();
                                }
                            }
                            plan.sources[selector] = Source::default();
                        }
                    }
                }
                owner_dispatch::reply(peer, &mut raw, remaining)?;
                if let Some(id) = reserved {
                    children.delivered(id).map_err(i64::from)?;
                    records[id.slot - 1].collected = true;
                }
                Ok(Completion::Replied)
            }
        }
    }
    #[inline(never)]
    fn poll(&mut self, index: usize, workspace: &mut [u8; 4096]) -> Result<bool> {
        if self.records[index].identity.is_none() {
            return Ok(false);
        }
        let was_terminal = self.records[index].terminal.is_some();
        if self.terminal(index)? {
            // Keep the authenticated Go status until run_session decides
            // whether to drain. Settlement will reclaim this direct launch.
            #[cfg(native_desktop_services)]
            if index == desktop_socket::GO_CLIENT {
                return Ok(!was_terminal);
            }
            if index != 0 && self.records[index].collected {
                self.reclaim(index)?;
                return Ok(true);
            }
            return Ok(!was_terminal);
        }
        let id = self.records[index].id()?;
        let generation = self.records[index].generation;
        let peer = self.peers[index].as_mut().ok_or(Error::Protocol)?;
        let outcome = if let Some(frame) = self.records[index].pending {
            let result = self
                .gate
                .admit(|_, streams| {
                    Self::stream(
                        &mut self.kernel,
                        &mut self.children,
                        &mut self.records,
                        #[cfg(native_desktop)]
                        &mut self.parent_plan,
                        #[cfg(native_desktop_joint_probe)]
                        &mut self.socket,
                        #[cfg(native_desktop_joint_probe)]
                        self.socket_generation,
                        (index, &frame),
                        streams,
                        peer,
                        &mut self.remaining,
                    )
                })
                .map_err(|_| Error::Gate)?
                .map_err(Error::Native)?;
            if result == Completion::Pending {
                Event::Pending(frame)
            } else {
                Event::Complete
            }
        } else {
            owner_dispatch::poll_exec(
                &mut self.gate,
                peer,
                (id, if index == 0 { 7 } else { 9 }, generation),
                &mut self.remaining,
                workspace,
                |files, streams, peer, request, budget| match request {
                    owner_dispatch::Request::Stream(frame) => Self::stream(
                        &mut self.kernel,
                        &mut self.children,
                        &mut self.records,
                        #[cfg(native_desktop)]
                        &mut self.parent_plan,
                        #[cfg(native_desktop_joint_probe)]
                        &mut self.socket,
                        #[cfg(native_desktop_joint_probe)]
                        self.socket_generation,
                        (index, frame),
                        streams,
                        peer,
                        budget,
                    ),
                    #[cfg(native_desktop)]
                    owner_dispatch::Request::DesktopExec(plan, sequence, extra, scratch) => {
                        let parent = self.parent_plan.as_ref().ok_or(-13)?;
                        let committed = execute_desktop(
                            &mut self.kernel,
                            files,
                            streams,
                            peer,
                            &mut self.records[index],
                            parent,
                            (plan, sequence, extra),
                            scratch,
                            budget,
                        )?;
                        #[cfg(native_desktop_joint_probe)]
                        {
                            // Successful checked replacement and startup is the
                            // only admission for the private service listener.
                            if committed
                                && index == 1
                                && id.epoch == 1
                                && self.socket_generation == generation
                                && !self.socket.committed
                            {
                                self.socket_generation = self.records[index].generation;
                                self.socket.exec();
                            }
                        }
                        #[cfg(not(native_desktop_joint_probe))]
                        let _ = committed;
                        Ok(Completion::Replied)
                    }
                    #[cfg(not(native_desktop))]
                    owner_dispatch::Request::Exec(plan, sequence, extra) => {
                        #[cfg(not(native_desktop))]
                        execute(
                            &mut self.kernel,
                            files,
                            streams,
                            peer,
                            &mut self.records[index],
                            (plan, sequence, extra),
                            budget,
                        )?;
                        Ok(Completion::Replied)
                    }
                },
            )
            .map_err(|_| Error::Gate)?
        };
        match outcome {
            #[cfg(fs_file_write_wire)]
            Event::File(event) => self.file_event(index, id, generation, event),
            Event::Idle => Ok(false),
            Event::Eof => {
                require(self.terminal(index)?)?;
                Ok(true)
            }
            Event::Pending(frame) => {
                self.records[index].pending = Some(frame);
                Ok(false)
            }
            Event::Complete => {
                self.records[index].pending = None;
                Ok(true)
            }
            Event::Fork(plan) => {
                require(index == 0)?;
                self.copy(plan, workspace)?;
                Ok(true)
            }
        }
    }
    #[cfg(fs_file_write_wire)]
    #[inline(always)]
    fn file_event(
        &mut self,
        index: usize,
        identity: Identity,
        generation: u64,
        event: owner_dispatch::FileEvent,
    ) -> Result<bool> {
        self.last_file = Some(FileObservation {
            index,
            identity,
            generation,
            event,
        });
        let retained = self.last_file.as_ref().unwrap();
        retained.event.admission.as_ref().map_err(|_| Error::Gate)?;
        retained
            .event
            .exchange
            .delivery
            .as_ref()
            .map_err(|_| Error::Source)?;
        Ok(true)
    }
    #[inline(never)]
    pub fn run(&mut self, workspace: &mut [u8; 4096]) -> Result<()> {
        require(!self.started)?;
        self.started = true;
        let result = self.run_inner(workspace);
        if result.is_err() {
            // A partial reply or unknown copy cannot be retried through run().
            // Native obligations remain retained; no terminal/reclaim is inferred.
            self.gate.retire();
        }
        result
    }
    #[inline(never)]
    fn run_inner(&mut self, workspace: &mut [u8; 4096]) -> Result<()> {
        self.launch_parent(workspace)?;
        let deadline = self.run_session(workspace)?;
        self.shutdown(deadline)
    }
    #[inline(always)]
    fn run_session(&mut self, workspace: &mut [u8; 4096]) -> Result<Deadline> {
        loop {
            let observed = self.observe()?;
            let mut progress = self.poll(0, workspace)?;
            // First authenticated parent terminal closes ordinary admission in
            // this cycle. Pending frames have no effects; only confirmed child
            // terminal may clear their slots and stream holders below.
            #[cfg(not(native_desktop_services))]
            if self.records[0].terminal.is_some() {
                break;
            }
            #[cfg(native_desktop_services)]
            require(self.records[0].terminal.is_none())?;
            for index in 1..4 {
                progress |= self.poll(index, workspace)?;
            }
            #[cfg(native_desktop_services)]
            if let Some(status) = self.records[desktop_socket::GO_CLIENT].terminal {
                require(status == 0)?;
                break;
            }
            #[cfg(native_desktop_services)]
            if self.records[desktop_socket::GO_CLIENT].epoch == 0
                && self.socket.committed
                && self.socket.listening(1)
            {
                self.launch_service(DesktopService::GoClient, workspace)?;
                progress = true;
            }
            let pending = core::array::from_fn(|i| self.records[i].pending.is_some());
            self.gate
                .admit(|_, streams| streams.retire_idle(pending))
                .map_err(|_| Error::Gate)?;
            if !progress {
                self.park(observed)?;
            }
        }
        let deadline = self.begin_drain()?;
        #[cfg(native_desktop_services)]
        self.stopped(0, deadline)?;
        self.settle_after_parent_terminal(deadline)?;
        Ok(deadline)
    }
    // Keep terminal-only settlement scratch off the active dispatch call chain.
    #[inline(never)]
    fn settle_after_parent_terminal(&mut self, deadline: Deadline) -> Result<()> {
        for index in 1..4 {
            if self.records[index].identity.is_some() {
                self.stopped(index, deadline)?;
                if !self.records[index].collected {
                    self.children
                        .abandon_after_parent_terminal(child(self.records[index].id()?)?)
                        .map_err(|_| Error::Protocol)?;
                    self.records[index].collected = true;
                }
                self.drain_checkpoint(deadline)?;
                self.reclaim(index)?;
                self.drain_checkpoint(deadline)?;
            }
        }
        self.drain_checkpoint(deadline)?;
        self.reclaim(0)?;
        self.drain_checkpoint(deadline)?;
        self.gate
            .admit(|_, streams| streams.retire_idle([false; 4]))
            .map_err(|_| Error::Gate)?;
        Ok(())
    }
    // Keep terminal source-close scratch off the live polling call chain.
    #[inline(never)]
    fn shutdown(&mut self, deadline: Deadline) -> Result<()> {
        self.drain_checkpoint(deadline)?;
        let engine = self.engine;
        let outcome = self
            .gate
            .admit(|files, _| {
                files.disconnect_checked(|channel| {
                    loop {
                        let sequence =
                            drain_observe(&mut self.kernel, &mut self.remaining, deadline)
                                .map_err(FsError::Transport)?;
                        let state = self.kernel.ctl(0x20001, engine, 0);
                        if state.0 > 0 {
                            if state.0 != 1 || state.2 != 1 {
                                return Err(FsError::Protocol);
                            }
                            break;
                        }
                        if state.0 < 0 {
                            return Err(FsError::Transport(state.0));
                        }
                        drain_park(&mut self.kernel, &mut self.remaining, sequence, deadline)
                            .map_err(FsError::Transport)?;
                    }
                    drain_observe(&mut self.kernel, &mut self.remaining, deadline)
                        .map_err(FsError::Transport)?;
                    let mut byte = [0];
                    if channel.0.transfer(false, &mut byte) != 0
                        || channel.0.transfer(true, &mut byte) != -32
                    {
                        return Err(FsError::Protocol);
                    }
                    drain_observe(&mut self.kernel, &mut self.remaining, deadline)
                        .map_err(FsError::Transport)?;
                    Ok(())
                })
            })
            .map_err(|_| Error::Gate)?
            .map_err(|_| Error::Source)?;
        require(outcome == [0; 2])?;
        self.drain_checkpoint(deadline)?;
        zero(self.kernel.ctl(0x20002, engine, 0).0)?;
        require(self.kernel.ctl(0x20001, engine, 0).0 == -9)?;
        self.engine = 0;
        self.drain_checkpoint(deadline)?;
        zero(self.kernel.ctl(0x26002, 0xf001, 0).0)?;
        self.drain_checkpoint(deadline)?;
        self.kernel.ctl(0x2a002, 0xf002, 0);
        Err(Error::ReturnedHalt)
    }
}
fn drain_observe(
    kernel: &mut impl Control,
    remaining: &mut u32,
    deadline: Deadline,
) -> core::result::Result<u64, i64> {
    spend(remaining)?;
    deadline.check(kernel.observe_events())
}
fn drain_park(
    kernel: &mut impl Control,
    remaining: &mut u32,
    sequence: u64,
    deadline: Deadline,
) -> core::result::Result<(), i64> {
    spend(remaining)?;
    deadline
        .check(kernel.park_events(sequence, Some(deadline)))
        .map(|_| ())
}
fn pairs(kernel: &mut impl Control, factory: u64) -> Result<[u64; 4]> {
    let req = kernel.ctl(0x24000, factory, 0);
    if req.0 <= 0 {
        return Err(Error::Native(req.0));
    }
    let rep = kernel.ctl(0x24000, factory, 0);
    if rep.0 <= 0 {
        return Err(Error::Native(rep.0));
    }
    let endpoints = [req.0 as u64, req.1, rep.0 as u64, rep.1];
    for i in 0..4 {
        require(endpoints[i] != 0 && !endpoints[..i].contains(&endpoints[i]))?;
    }
    Ok(endpoints)
}
/// Provision only the engine/service connection. No greeting is consumed here.
pub fn provision(kernel: &mut impl Control, remaining: &mut u32) -> Result<(u64, [u64; 4])> {
    let endpoints = pairs(kernel, 0xd002)?;
    let engine = kernel.engine(endpoints[0], endpoints[3]);
    require(engine == 0xb0000101)?;
    zero(kernel.delegate(engine as u64, &[8, 2097152, 7]))?;
    while *remaining > 0 {
        *remaining -= 1;
        let state = kernel.ctl(0x20001, engine as u64, 0);
        require(state.0 == 0 && state.1 <= 1)?;
        if state.1 == 1 {
            return Ok((engine as u64, endpoints));
        }
        zero(kernel.ctl(0x1fffe, 0, 0).0)?;
    }
    Err(Error::Native(-110))
}

fn ready(
    kernel: &mut impl Control,
    process: u64,
    remaining: &mut u32,
) -> core::result::Result<(), i64> {
    loop {
        let sequence = observe(kernel, remaining)?;
        let state = kernel.ctl(0x20001, process, 0);
        // Diagnostic entry points may finish between READY and this query.
        // Normal session admission still requires a running process.
        let exited_probe = cfg!(any(
            native_desktop_manager_probe,
            native_desktop_module_probe
        )) && process == 0xb0000102
            && state.1 == 1
            && state.2 == 1
            && state.0
                == if cfg!(native_desktop_module_probe) {
                    2
                } else {
                    1
                };
        if (state.0 != 0 && !exited_probe) || state.1 > 1 {
            return Err(-5);
        }
        if state.1 == 1 {
            return Ok(());
        }
        pause(kernel, sequence, remaining)?;
    }
}
fn observe(kernel: &mut impl Control, remaining: &mut u32) -> core::result::Result<u64, i64> {
    spend(remaining)?;
    let raw = kernel.ctl(0x2a000, 0xe002, 0);
    if raw.0 != 0 {
        return Err(raw.0);
    }
    Ok(raw.1)
}
fn spend(remaining: &mut u32) -> core::result::Result<(), i64> {
    if *remaining == 0 {
        return Err(-110);
    }
    *remaining -= 1;
    Ok(())
}
fn pause(
    kernel: &mut impl Control,
    sequence: u64,
    remaining: &mut u32,
) -> core::result::Result<(), i64> {
    spend(remaining)?;
    let raw = kernel.park_events(sequence, None).0;
    if raw == 0 { Ok(()) } else { Err(raw) }
}
/// One complete immutable-helper exec under the already closed route gate.
/// Actual source/frame/native observations remain distinct; no retry on error.
#[cfg(not(native_desktop))]
#[inline(never)]
fn execute<K: Control, T: filesystem_service::Channel>(
    kernel: &mut K,
    files: &mut filesystem_remote_descriptors::ProcessFiles<T>,
    streams: &mut State,
    peer: &mut Peer<Channel<K>>,
    record: &mut Instance,
    request: (&mut Plan, u64, &[u8; 304]),
    remaining: &mut u32,
) -> core::result::Result<(), i64> {
    let (plan, sequence, extra) = request;
    let id = record.identity.ok_or(-9)?;
    if plan.identity != id || plan.generation != record.generation {
        return Err(-9);
    }
    if sequence <= record.exec_sequence || sequence == u64::MAX {
        return Err(-22);
    }
    let process = files.current(native(id).map_err(|_| -9)?).map_err(|_| -9)?;
    let mut view = (0u16, 0u16);
    for binding in &plan.bindings {
        if binding.kind == 3 {
            view.0 |= 1u16 << binding.selector;
            if binding.cloexec == 1 {
                view.1 |= 1u16 << binding.selector;
            }
        }
    }
    if files.file_view_v1(process).map_err(|_| -9)? != view {
        return Err(-13);
    }
    streams
        .validate_context(caller(id), plan)
        .map_err(i64::from)?;
    record.exec_sequence = sequence;
    let freeze = loop {
        let observed = observe(kernel, remaining)?;
        let raw = kernel.ctl(0x23004, id.handle, 0).0;
        if raw < 0 {
            return Err(raw);
        }
        if raw > 0 {
            break raw as u64;
        }
        pause(kernel, observed, remaining)?;
    };
    let before = kernel.receipt(id.handle);
    if before.0 < 0 || before.2 != 0 {
        return Err(-5);
    }
    let next = record.generation.checked_add(1);
    let denied = if id.slot == 1 {
        -13
    } else if &extra[..14] != b"/inputs/helper" || extra[14..32].iter().any(|b| *b != 0) {
        if extra.starts_with(b"/inputs/missing\0") {
            -2
        } else {
            -13
        }
    } else if next.is_none() {
        -75
    } else {
        0
    };
    let raw = if denied != 0 {
        denied
    } else {
        kernel.exec(id.handle, freeze, extra[32..].try_into().unwrap())
    };
    if (-4095..=-1).contains(&raw) {
        if kernel.receipt(id.handle) != before {
            return Err(-5);
        }
        if kernel.ctl(0x23005, id.handle, freeze).0 != 0 {
            return Err(-5);
        }
        let mut refusal = exec_frames::refusal(sequence, raw).map_err(i64::from)?;
        owner_dispatch::reply(peer, &mut refusal, remaining)?;
        return Ok(());
    }
    if raw != 0 || kernel.receipt(id.handle) != (freeze as i64, 0xc003, 1) {
        return Err(-5);
    }
    // Only confirmed image commit permits destructive FILE/stream changes.
    files.commit_exec_close(process).map_err(|_| -5)?;
    streams.commit_exec(caller(id), plan).map_err(i64::from)?;
    plan.generation = next.ok_or(-75)?;
    peer.rebind_after_exec(process, plan.generation)
        .map_err(|_| -5)?;
    record.generation = plan.generation;
    record.exec_sequence = 0;
    let mut startup = [0; 304];
    fd_startup::encode(plan, &mut startup).map_err(i64::from)?;
    if kernel.publish(id.handle, freeze) != 0 {
        return Err(-5);
    }
    // The committed image may run only its validated startup reader until ready.
    fork_transport::transfer(kernel, record.writer, &mut startup, remaining, true)?;
    startup.fill(0);
    ready(kernel, id.handle, remaining)?;
    plan.sources.fill(Source::default());
    Ok(())
}

#[cfg(test)]
extern crate std;
#[cfg(all(test, not(fs_home_owner), not(native_desktop)))]
#[path = "owner_exec_tests.rs"]
mod exec_tests;

#[cfg(all(test, fs_home_owner))]
#[path = "home_owner_tests.rs"]
mod home_tests;

#[cfg(native_desktop)]
#[inline(never)]
fn execute_desktop<K: Control, T: filesystem_service::Channel>(
    kernel: &mut K,
    files: &mut filesystem_remote_descriptors::ProcessFiles<T>,
    streams: &mut State,
    peer: &mut Peer<Channel<K>>,
    record: &mut Instance,
    parent: &Plan,
    request: (&mut Plan, u64, &[u8; 304]),
    scratch: &mut [u8; 816],
    remaining: &mut u32,
) -> core::result::Result<bool, i64> {
    let (plan, sequence, extra) = request;
    let id = record.identity.ok_or(-9)?;
    if plan.identity != id || plan.generation != record.generation {
        return Err(-9);
    }
    if sequence <= record.exec_sequence || sequence == u64::MAX {
        return Err(-22);
    }
    let process = files.current(native(id).map_err(|_| -9)?).map_err(|_| -9)?;
    if files.file_view_v1(process).map_err(|_| -9)? != (0, 0) {
        return Err(-13);
    }
    streams
        .validate_context(caller(id), plan)
        .map_err(i64::from)?;
    record.exec_sequence = sequence;
    let freeze = loop {
        let observed = observe(kernel, remaining)?;
        let raw = kernel.ctl(0x23004, id.handle, 0).0;
        if raw < 0 {
            return Err(raw);
        }
        if raw > 0 {
            break raw as u64;
        }
        pause(kernel, observed, remaining)?;
    };
    let before = kernel.receipt(id.handle);
    if before.0 < 0 || before.2 != 0 {
        return Err(-5);
    }
    let next = record.generation.checked_add(1).ok_or(-75)?;
    let (args, startup) = scratch.split_at_mut(512);
    let args: &mut [u8; 512] = args.try_into().unwrap();
    let startup: &mut [u8; 304] = startup.try_into().unwrap();
    args.fill(0);
    startup.fill(0);
    let request = desktop_exec::request(extra);
    #[cfg(native_desktop_installed)]
    let module_image = if request.is_ok() {
        files
            .desktop_client(|client| {
                desktop_program::stage_role(client, kernel, desktop_program::Role::Module)
            })
            .map_err(|_| -5)??
    } else {
        0
    };
    #[cfg(not(native_desktop_installed))]
    let module_image = desktop_exec::MODULE_CACHE;
    let attempt = match request {
        Err(error) => Err(desktop_exec::Error::Denied(error)),
        Ok((write, read, window, context)) => {
            plan.generation = next;
            desktop_exec::execute_image_context(
                module_image,
                streams,
                parent,
                plan,
                write,
                read,
                freeze,
                Some((window, context)),
                args,
                startup,
                |_| {
                    // This is Owner memory queuing only: 304 bytes cannot be
                    // synchronously written to the 256-byte pipe before publish.
                    // The authenticated FILE view was required empty above;
                    // no FILE close or service exchange can occur at commit.
                    peer.rebind_after_exec(process, next).map_err(|_| -5)
                },
                |operation| match operation {
                    desktop_exec::Operation::Exec {
                        process,
                        token,
                        arguments,
                    } => {
                        #[cfg(native_desktop_installed)]
                        {
                            kernel.exec_desktop_image(process, module_image, token, arguments)
                        }
                        #[cfg(not(native_desktop_installed))]
                        {
                            kernel.exec_desktop(process, token, arguments)
                        }
                    }
                    desktop_exec::Operation::Receipt(process) => kernel.receipt(process),
                    desktop_exec::Operation::Publish { process, token } => {
                        (kernel.publish(process, token), 0, 0)
                    }
                },
            )
        }
    };
    #[cfg(native_desktop_installed)]
    if module_image != 0 && kernel.desktop_image(0x2300f, module_image, &[], 0) != 0 {
        return Err(-5);
    }
    match attempt {
        Err(desktop_exec::Error::Denied(error)) => {
            plan.generation = record.generation;
            if kernel.receipt(id.handle) != before || kernel.ctl(0x23005, id.handle, freeze).0 != 0
            {
                return Err(-5);
            }
            let mut refusal = exec_frames::refusal(sequence, error).map_err(i64::from)?;
            owner_dispatch::reply(peer, &mut refusal, remaining).map(|()| false)
        }
        Err(desktop_exec::Error::Contain(_)) => Err(-5),
        Ok(()) => {
            record.generation = next;
            record.exec_sequence = 0;
            fork_transport::transfer(kernel, record.writer, startup, remaining, true)?;
            startup.fill(0);
            ready(kernel, id.handle, remaining).map(|()| true)
        }
    }
}

#[cfg(all(test, native_desktop))]
#[path = "desktop_owner_tests.rs"]
mod desktop_tests;
