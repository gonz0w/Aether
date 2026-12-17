// SPDX-License-Identifier: BSD-2-Clause
//! Interactive serial admission for the dedicated development image.
use super::*;
use serial_tty::{Completion, Error as TtyError, ReadOutcome, Stop};

// The shell maps logical stdin to an independently allocated file selector.
// Its plan has already been checked against the live file table.
pub(super) fn stdin_file(binding: Binding) -> Option<u8> {
    (binding.kind == 3 && binding.cloexec == 0 && binding.selector < 16).then_some(binding.selector)
}

#[cfg(any(not(native_installed), test))]
pub(super) fn launch_arguments(
    out: &mut [u8; owner_control::FILE_ARGUMENT_BYTES],
) -> Result<(), i64> {
    let argv: &[&[u8]] = &[b"zsh", b"-d", b"-i", b"+m"];
    let env: &[&[u8]] = &[
        b"HOME=/home",
        b"TERM=vt100",
        b"TERMINFO=/home/.terminfo",
        b"ZDOTDIR=/dev",
        b"PS1=AETHER-ZSH> ",
        b"PATH=/pkg",
        b"LC_ALL=C",
        b"ROOT=/pkg",
        b"TMPDIR=/home",
    ];
    out.fill(0);
    let mut used = 0usize;
    for (entries, base) in [(argv, 16), (env, 56)] {
        for (i, value) in entries.iter().enumerate() {
            let end = used
                .checked_add(value.len() + 1)
                .filter(|n| *n <= out.len() - 128)
                .ok_or(-28)?;
            out[base + i * 2..base + i * 2 + 2].copy_from_slice(&(used as u16).to_le_bytes());
            out[128 + used..128 + used + value.len()].copy_from_slice(value);
            used = end;
        }
    }
    out[0] = argv.len() as u8;
    out[2] = env.len() as u8;
    out[4..6].copy_from_slice(&(used as u16).to_le_bytes());
    out[6] = 1;
    Ok(())
}

#[cfg(native_base_development)]
pub(super) fn admit_shell(engine: Status) -> Result<(), i64> {
    // Only this live, ready generation can back a new shell.
    if engine == (0, 1, 0) {
        Ok(())
    } else {
        Err(-5)
    }
}

impl<K: AppControl> Runtime<K> {
    pub(super) fn note_request(&mut self, op: u8, result: u32) {
        self.recent.rotate_left(2);
        self.recent[4] = op;
        self.recent[5] = result as u8;
    }

    pub(super) fn development_refuse_fork(
        &mut self,
        i: usize,
        sequence: u64,
        freeze: u64,
        code: i64,
    ) -> Result<(), i64> {
        let id = self.id(i)?;
        self.tree.refused_fork(id, sequence)?;
        zero(self.ctl(0x23005, id.handle, freeze)?.0)?;
        let mut reply = hash_frames::receipt(b"AEZFR001", sequence, code)?;
        self.io(i, &mut reply, true)
    }

    fn development_mode(&mut self, i: usize, raw: &[u8; 32]) -> Result<bool, i64> {
        let op = word(raw, 0);
        // MODE is a separate grant, held only by the original interactive shell.
        if i != 0 || self.id(i)?.handle != 0xb0000102 {
            let mut reply = tty_mode::error(op, -13);
            self.io(i, &mut reply, true)?;
            return Ok(true);
        }
        let prepared = {
            let (terminal, refs, who, state) = self.tty.as_ref().ok_or(-9)?;
            state.prepare(terminal, refs, *who, raw)
        };
        let request = match prepared {
            Ok(request) => request,
            Err(code) => {
                let mut reply = tty_mode::error(op, code);
                self.io(i, &mut reply, true)?;
                return Ok(true);
            }
        };
        let target = self.id(i)?.handle;
        if request.enabling_signals() {
            self.budget.before(&mut self.kernel)?;
            match self.kernel.terminal_sigint(target, false) {
                0 | 1 => (),
                code if code < 0 => {
                    let mut reply = tty_mode::error(op, code);
                    self.io(i, &mut reply, true)?;
                    return Ok(true);
                }
                _ => return Err(-5),
            }
        }
        if request.drain() {
            let stop = self
                .budget
                .tick
                .checked_add(6000)
                .ok_or(-28)?
                .min(self.budget.deadline.get());
            loop {
                self.budget.before(&mut self.kernel)?;
                if self.budget.tick >= stop {
                    return Err(-110);
                }
                if self.ctl(0x20001, target, 0)?.0 != 0 {
                    return Err(-125);
                }
                match self.kernel.transmitter_empty() {
                    0 => break,
                    -11 => (),
                    code => return Err(if code < 0 { code } else { -5 }),
                }
                self.budget.park(&mut self.kernel, self.budget.sequence)?;
            }
        }
        self.budget.before(&mut self.kernel)?;
        if self.ctl(0x20001, target, 0)?.0 != 0 {
            return Err(-125);
        }
        let (terminal, refs, who, state) = self.tty.as_mut().ok_or(-9)?;
        let mut reply = match state.commit(terminal, refs, *who, request) {
            Ok(reply) => reply,
            Err(code) => tty_mode::error(op, code),
        };
        self.recent[5] = reply[0];
        self.io(i, &mut reply, true)?;
        Ok(true)
    }

    pub(super) fn development_stream(&mut self, i: usize, frame: &[u8; 32]) -> Result<bool, i64> {
        let op = word(frame, 0);
        if matches!(op, 0x10..=0x1f) || word(frame, 4) == tty_mode::CONTROL {
            return self.development_mode(i, frame);
        }
        let e = self.expected(i)?;
        let selector = word(frame, 8);
        // Zsh uses a synchronization pipe around foreground fork. Route pipe
        // traffic through the existing generation-checked stream table. It
        // has no terminal backend and only the original shell can create.
        if op == 82 || selector >= 3 {
            if op == 82 {
                self.tree.shell(e.identity)?;
                if i != 0 {
                    let mut reply = [0; 32];
                    reply[..4].copy_from_slice(&(-23i32).to_le_bytes());
                    self.io(i, &mut reply, true)?;
                    return Ok(true);
                }
                self.retire_query_pipes();
            }
            return match self.streams.request(caller(e.identity), frame, |_, _| -13) {
                // Pending has validated the holder but transferred no bytes.
                // Wake a masked pipe operation so the tool can unmask SIGINT.
                #[cfg(native_development_terminal)]
                Outcome::Pending if self.console.interrupted && self.console.contains(e.identity) => {
                    let mut reply = [0; 32];
                    reply[..4].copy_from_slice(&(-4i32).to_le_bytes());
                    self.io(i, &mut reply, true)?;
                    Ok(true)
                }
                Outcome::Pending => Ok(false),
                Outcome::Reply(mut reply) => {
                    self.io(i, &mut reply, true)?;
                    Ok(true)
                }
            };
        }
        if !matches!(op, 1..=3) {
            return Err(-22);
        }
        #[cfg(native_development_terminal)]
        let console = &mut self.console;
        let eligible = op == 1 && frame[16] == 1 && i == 0;
        let mut actual = *frame;
        if op == 1 {
            if frame[16] > 1 || frame[17..].iter().any(|n| *n != 0) {
                return Err(-22);
            }
            actual[16] = 0;
        }
        let (terminal, refs, who, _) = self.tty.as_mut().ok_or(-9)?;
        let reference = match selector {
            0 => refs.stdin,
            1 => refs.stdout,
            2 => refs.stderr,
            _ => return Err(-13),
        };
        let (kernel, budget) = (&mut self.kernel, &mut self.budget);
        let mut unknown = false;
        let outcome = self
            .streams
            .request(caller(e.identity), &actual, |writing, bytes| {
                if let Err(code) = budget.before(kernel) {
                    return code;
                }
                let result = if writing {
                    terminal.write(*who, &reference, bytes, |_, input| {
                        let mut scratch = [0; 16];
                        scratch[..input.len()].copy_from_slice(input);
                        completion(
                            kernel.serial(true, &mut scratch[..input.len()]),
                            input.len(),
                        )
                    })
                } else {
                    #[cfg(native_development_terminal)]
                    {
                        if !console.reader(e.identity) { return -13; }
                        if console.interrupted { return -4; }
                    }
                    terminal
                        .read_signalled(
                            *who,
                            &reference,
                            bytes,
                            eligible,
                            &mut SignalBackend {
                                kernel,
                                budget,
                                target: e.identity.handle,
                                #[cfg(native_development_terminal)]
                                console,
                            },
                        )
                        .map(|outcome| match outcome {
                            ReadOutcome::Bytes(n) => n,
                            ReadOutcome::EmptyRequest | ReadOutcome::Eof => 0,
                        })
                };
                match result {
                    Ok(n) => n as i64,
                    Err(TtyError::UnknownCompletion) => {
                        unknown = true;
                        -5
                    }
                    Err(error) => tty_errno(error),
                }
            });
        if unknown {
            return Err(-5);
        }
        match outcome {
            Outcome::Pending => Ok(false),
            Outcome::Reply(mut reply) => {
                self.io(i, &mut reply, true)?;
                Ok(true)
            }
        }
    }

    pub(super) fn development_receipt(&mut self, work: &mut [u8; 4096]) -> Result<(), i64> {
        let (admitted, reclaimed) = self.tree.counts()?;
        #[cfg(native_development_terminal)]
        let stopped = self.console.closed && self.root_status == Some(15);
        #[cfg(not(native_development_terminal))]
        let stopped = false;
        if self.engine != 0
            || !stopped && self.root_status != Some(0)
            || admitted != reclaimed
            || (1..PEER_COUNT).any(|i| self.tree.at(i).is_some())
            || self.tty.as_ref().and_then(|t| t.3.cleanup_result()) != Some(0)
        {
            return Err(-5);
        }
        #[cfg(native_development_terminal)]
        if stopped {
            return self.emit(&mut { *b"AETHER TTY HANGUP v=1 mode_cleanup=0 export=confirmed\n" });
        }
        work.fill(0);
        let mut used = 0;
        append(work, &mut used, b"AETHER DEVELOPMENT OWNER v=1 requests=")?;
        decimal(work, &mut used, self.requests)?;
        append(work, &mut used, b" descendants=")?;
        decimal(work, &mut used, reclaimed)?;
        append(
            work,
            &mut used,
            b" root_status=0 pipe_cleanup=0 mode_cleanup=0\n",
        )?;
        self.emit(&mut work[..used])?;
        work.fill(0);
        Ok(())
    }
}

fn completion(raw: i64, offered: usize) -> Completion {
    if raw >= 0 && raw as u64 <= offered as u64 {
        Completion {
            count: raw as usize,
            stop: Stop::Complete,
        }
    } else {
        Completion {
            count: 0,
            stop: match raw {
                -11 => Stop::WouldBlock,
                -4 => Stop::Interrupted,
                -4095..=-1 => Stop::Error(raw as i32),
                _ => Stop::Unknown,
            },
        }
    }
}
struct SignalBackend<'a, K> {
    kernel: &'a mut K,
    budget: &'a mut Budget,
    target: u64,
    #[cfg(native_development_terminal)]
    console: &'a mut development_terminal::Console,
}
impl<K: AppControl> serial_tty::SignalInput for SignalBackend<'_, K> {
    fn read(&mut self, output: &mut [u8]) -> Completion {
        if self.budget.before(self.kernel).is_err() {
            return Completion {
                count: 0,
                stop: Stop::Unknown,
            };
        }
        #[cfg(native_development_terminal)]
        let result = self.console.read(output);
        #[cfg(not(native_development_terminal))]
        let result = self.kernel.serial(false, output);
        completion(result, output.len())
    }
    fn write(&mut self, _: serial_tty::Role, input: &[u8]) -> Completion {
        if self.budget.before(self.kernel).is_err() {
            return Completion {
                count: 0,
                stop: Stop::Unknown,
            };
        }
        let mut scratch = [0; 3];
        scratch[..input.len()].copy_from_slice(input);
        completion(
            self.kernel.serial(true, &mut scratch[..input.len()]),
            input.len(),
        )
    }
    fn post_sigint(&mut self) -> Result<u8, TtyError> {
        self.budget
            .before(self.kernel)
            .map_err(|_| TtyError::UnknownCompletion)?;
        match self.kernel.terminal_sigint(self.target, true) {
            n @ 0..=2 => Ok(n as u8),
            _ => Err(TtyError::UnknownCompletion),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(native_base_development)]
    #[test]
    fn development_admission_requires_live_ready_filesystem() {
        assert_eq!(admit_shell((0, 1, 0)), Ok(()));
        for state in [(0, 0, 0), (0, 2, 0), (0, 1, 1), (144, 1, 3), (6, 0, 1), (-9, 0, 0)] {
            assert_eq!(admit_shell(state), Err(-5));
        }
    }

    #[test]
    fn development_stdin_follows_the_checked_file_selector() {
        let mut input = Binding {
            kind: 3,
            selector: 7,
            cloexec: 0,
        };
        assert_eq!(stdin_file(input), Some(7));
        input.cloexec = 1;
        assert_eq!(stdin_file(input), None);
        input.cloexec = 0;
        input.selector = 16;
        assert_eq!(stdin_file(input), None);
        input.selector = 0;
        for kind in [0, 1, 2, 4, 5] {
            input.kind = kind;
            assert_eq!(stdin_file(input), None);
        }
    }

    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    #[test]
    fn development_make_and_recipe_inherit_streams_without_a_pipe_factory() {
        let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
        let make = Identity::admitted(2, 1, 0xb0000103).unwrap();
        let recipe = Identity::admitted(3, 1, 0xb0000104).unwrap();
        let mut streams =
            State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())).unwrap();
        let mut plan = Plan {
            identity: root,
            shell: 1,
            parent: fd_startup::SUPERVISOR_PID,
            generation: 1,
            bindings: [Binding::default(); 16],
            sources: [Source::default(); SOURCE_COUNT],
            history: [0; PIPE_COUNT],
        };
        // FILE ownership is checked separately. Preserve the actual redirected
        // selectors as Make passes its inherited stdin/stdout to the command.
        plan.bindings[0] = Binding {
            kind: 3,
            selector: 4,
            cloexec: 0,
        };
        plan.bindings[1] = Binding {
            kind: 3,
            selector: 6,
            cloexec: 0,
        };
        streams.stage_from(Caller::Parent, make.pid, &plan).unwrap();
        streams.child_ready(make.pid).unwrap();
        plan.identity = make;
        plan.parent = root.pid;
        streams.commit_exec(caller(make), &mut plan).unwrap();
        streams.retire_factory(caller(make)).unwrap();
        let mut create = [0; 32];
        create[..4].copy_from_slice(&82u32.to_le_bytes());
        assert!(matches!(
            streams.request(caller(make), &create, |_, _| panic!("serial")),
            Outcome::Reply(raw) if word(&raw, 0) as i32 == -13
        ));
        streams.stage_from(caller(make), recipe.pid, &plan).unwrap();
        streams.child_ready(recipe.pid).unwrap();
        plan.identity = recipe;
        plan.parent = make.pid;
        let inherited = plan.bindings;
        streams.commit_exec(caller(recipe), &mut plan).unwrap();
        assert_eq!(plan.bindings, inherited);
        assert_eq!(streams.retire_factory(caller(recipe)), Err(-13));
        assert!(matches!(
            streams.request(caller(recipe), &create, |_, _| panic!("serial")),
            Outcome::Reply(raw) if word(&raw, 0) as i32 == -13
        ));
        streams.confirmed_terminal(caller(recipe)).unwrap();
        streams.release_reclaimed(recipe.pid).unwrap();
        assert_eq!(streams.validate_context(caller(recipe), &plan), Err(-13));
        plan.identity = make;
        plan.parent = root.pid;
        assert_eq!(streams.validate_context(caller(make), &plan), Ok(()));
    }

    #[test]
    fn interactive_launch_retains_rc_loading_and_has_canonical_bounded_arguments() {
        let mut raw = [0xff; owner_control::FILE_ARGUMENT_BYTES];
        launch_arguments(&mut raw).unwrap();
        assert_eq!(&raw[..4], &[4, 0, 9, 0]);
        assert_eq!(&raw[6..16], &[1, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
        let mut fields = std::vec::Vec::new();
        let mut used = 0;
        for (base, count) in [(16, 4), (56, 9)] {
            for i in 0..count {
                let offset =
                    u16::from_le_bytes(raw[base + i * 2..base + i * 2 + 2].try_into().unwrap())
                        as usize;
                assert_eq!(offset, used);
                let rest = &raw[128 + offset..];
                let length = rest.iter().position(|n| *n == 0).unwrap();
                fields.push(&rest[..length]);
                used += length + 1;
            }
        }
        assert_eq!(&fields[..4], &[b"zsh".as_slice(), b"-d", b"-i", b"+m"]);
        assert!(fields.contains(&b"ZDOTDIR=/dev".as_slice()));
        assert!(fields.contains(&b"HOME=/home".as_slice()));
        assert!(fields.contains(&b"PATH=/pkg".as_slice()));
        assert_eq!(
            usize::from(u16::from_le_bytes(raw[4..6].try_into().unwrap())),
            used
        );
        assert!(raw[128 + used..].iter().all(|n| *n == 0));
    }

    #[test]
    fn mode_grant_is_attached_only_to_original_shell_identity() {
        let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
        let child = Identity::admitted(2, 1, 0xb0000103).unwrap();
        for (identity, parent, mode) in [
            (root, fd_startup::SUPERVISOR_PID, tty_mode::CONTROL),
            (child, root.pid, 0),
        ] {
            let mut plan = Plan {
                identity,
                parent,
                shell: 1,
                generation: 1,
                bindings: [Binding::default(); 16],
                sources: [Source::default(); SOURCE_COUNT],
                history: [0; PIPE_COUNT],
            };
            for i in 0..3 {
                plan.bindings[i] = Binding {
                    kind: 4,
                    selector: i as u8,
                    cloexec: 0,
                };
                plan.sources[i] = source(i as u32);
            }
            plan.bindings[10] = Binding { kind: 5, selector: 1, cloexec: 1 };
            let expected = hash_frames::Expected {
                identity,
                parent,
                generation: 1,
                role: Role::Shell,
            };
            let mut raw = [0; hash_frames::STARTUP];
            hash_frames::encode(&plan, Role::Shell, &mut raw).unwrap();
            assert_eq!(word(&raw, fd_startup::FACTORY_OFFSET + 4), mode);
            let decoded = hash_frames::snapshot(&raw, expected).unwrap();
            assert_eq!(decoded.bindings[10].selector, 1);
            assert_eq!(&raw[152..156], &[5, 0, 1, 1]);
            raw[fd_startup::FACTORY_OFFSET + 4..fd_startup::FACTORY_OFFSET + 8]
                .copy_from_slice(&(mode ^ tty_mode::CONTROL).to_le_bytes());
            assert!(hash_frames::snapshot(&raw, expected).is_err());
        }
    }
}
