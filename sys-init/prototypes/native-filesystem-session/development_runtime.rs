// SPDX-License-Identifier: BSD-2-Clause
//! Interactive serial admission for the dedicated development image.
use super::*;
use serial_tty::{Completion, Error as TtyError, ReadOutcome, Stop};

// The shell maps logical stdin to an independently allocated file selector.
// Its plan has already been checked against the live file table.
#[cfg(any(test, not(native_rescue_tools), native_rescue_storage))]
pub(super) fn stdin_file(binding: Binding) -> Option<u8> {
    (binding.kind == 3 && binding.cloexec == 0 && binding.selector < 16).then_some(binding.selector)
}

// Keep a single bounded copy for this fixed profile. The variable-length
// packer generates register-indirect calls outside the Owner stack proof.
#[cfg(native_rescue)]
pub(super) fn launch_arguments(
    out: &mut [u8; owner_control::FILE_ARGUMENT_BYTES],
) -> Result<(), i64> {
    let strings = b"sh\0-i\0+m\0+o\0zle\0PS1=AETHER-RESCUE> \0PATH=/nonexistent\0LC_ALL=C\0";
    out.fill(0);
    out[..7].copy_from_slice(&[5, 0, 3, 0, strings.len() as u8, 0, 1]);
    out[16..26].copy_from_slice(&[0, 0, 3, 0, 6, 0, 9, 0, 12, 0]);
    out[56..62].copy_from_slice(&[16, 0, 36, 0, 54, 0]);
    out[128..128 + strings.len()].copy_from_slice(strings);
    Ok(())
}

#[cfg(not(native_rescue))]
#[cfg(any(not(native_installed), test))]
pub(super) fn launch_arguments(
    out: &mut [u8; owner_control::FILE_ARGUMENT_BYTES],
) -> Result<(), i64> {
    shell_arguments(out, b"TERM=vt100")
}

#[cfg(not(native_rescue))]
pub(super) fn shell_arguments(
    out: &mut [u8; owner_control::FILE_ARGUMENT_BYTES], term: &[u8],
) -> Result<(), i64> {
    let argv: &[&[u8]] = &[b"zsh", b"-d", b"-i", b"+m"];
    let env: &[&[u8]] = &[
        b"HOME=/home",
        term,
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
    fn graphical_mode_owner(&self, i: usize) -> bool {
        #[cfg(native_development_desktop)]
        { return self.dual.active && self.dual.swapped && matches!(i, 1 | 2)
            && self.id(i).ok().is_some_and(|id| self.tty.as_ref().is_some_and(|(_, _, who, _)| who.identity == id.handle)); }
        #[cfg(not(native_development_desktop))]
        { let _ = i; false }
    }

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
        // MODE belongs to the serial shell or a designated graphical shell.
        if (i != 0 || self.id(i)?.handle != 0xb0000102) && !self.graphical_mode_owner(i) {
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
                #[cfg(native_development_desktop)]
                if self.console.pty.attached {
                    if self.dual.active {
                        if self.console.pty.len == 0 { break; }
                        return Ok(false);
                    }
                    self.poll_pty()?;
                    if self.console.pty.len == 0 { break; }
                    continue;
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

    // Only the blocked original shell can enter this exchange. The kernel
    // holds the peer request until the synchronous workspace copy returns.
    #[cfg(fs_visible_roles)]
    #[inline(never)]
    pub(super) fn relay_visible(&mut self, mut result: Status, work: &mut [u8; 4096]) -> Result<Status, i64> {
        while result.0 == 4 {
            let read = self.files(|files| files.visible_read(result.1, result.2, work));
            let count = match read {
                Ok(n) => n as u64,
                Err(_) => {
                    work.fill(0);
                    0 // Abort the pending image or config without publishing a prefix.
                }
            };
            let next = self.ctl(0x2801c, 0xa001, count);
            work.fill(0);
            result = next?;
            if count == 0 {
                // During a live reservation the peer can refuse the image
                // and resume the outstanding PTY packet, or return failure
                // after containment. Let poll_dual validate that result.
                #[cfg(native_desktop_restart)]
                if self.dual.active && matches!(result.0, 1 | 3) {
                    return Ok(result);
                }
                return Err(-5);
            }
        }
        Ok(result)
    }

    #[cfg(native_development_desktop)]
    fn development_desktop(&mut self, i: usize, frame: &[u8; 32],
        #[cfg(fs_visible_roles)] work: &mut [u8; 4096]) -> Result<bool, i64> {
        let admission = (|| {
            if self.dual.active { return Err(-16); }
            let id = self.id(i)?;
            self.tree.shell(id)?;
            desktop_request(i, id.handle, frame)?;
            if (1..PEER_COUNT).any(|at| self.tree.at(at).is_some()) {
                return Err(-16);
            }
            let (terminal, refs, who, _) = self.tty.as_mut().ok_or(-9)?;
            terminal.mode_state(*who, &refs.stdin).map_err(tty_errno)?;
            // No user frame can run during the synchronous kernel handoff.
            // Keep the mode snapshot and aliases while retiring input history.
            if terminal.output_pending() { return Err(-16); }
            self.console.handoff()?;
            terminal.retire_buffered_io();
            self.emit(&mut { *core::hint::black_box(b"AETHER DESKTOP CONSOLE v=1\n") })?;
            #[cfg(native_interactive)]
            self.budget.lifetime.active();
            let outcome = self.ctl(0x28018, 0xa001, 0)?;
            #[cfg(fs_visible_roles)]
            let outcome = self.relay_visible(outcome, work)?;
            if outcome.0 == 3 && outcome.1 == 0 {
                self.begin_dual(outcome.2)?;
                return Ok(3);
            }
            if outcome.0 == 2 && outcome.1 == 0 {
                self.console.pty.attach(outcome.2)?;
                return Ok(2);
            }
            if outcome.1 != 0 || outcome.2 != 0 {
                return Err(-5);
            }
            if outcome.0 == -32 {
                self.console.closed = true;
                self.tty.as_mut().ok_or(-9)?.0.disconnect();
                return Err(-32);
            }
            if outcome.0 < 0 {
                return Err(outcome.0);
            }
            if !matches!(outcome.0, 0 | 1 | 130) {
                return Err(-5);
            }
            self.console.handoff()?;
            self.tty.as_mut().ok_or(-9)?.0.retire_buffered_io();
            Ok(outcome.0 as u32)
        })();
        if admission == Ok(3) { return Ok(true); }
        let mut reply = [0; 32];
        reply[4..8].copy_from_slice(&0x18u32.to_le_bytes());
        match admission {
            Ok(result) => reply[8..12].copy_from_slice(&result.to_le_bytes()),
            Err(code) => reply[..4].copy_from_slice(&(code as i32).to_le_bytes()),
        }
        self.io(i, &mut reply, true)?;
        Ok(true)
    }

    pub(super) fn development_stream(&mut self, i: usize, frame: &[u8; 32],
        #[cfg(fs_visible_roles)] work: &mut [u8; 4096]) -> Result<bool, i64> {
        let op = word(frame, 0);
        #[cfg(native_development_desktop)]
        if matches!(op, 0x19 | 0x1a) {
            let id = self.id(i)?;
            self.tree.shell(id)?;
            let mut request = *frame;
            request[..4].copy_from_slice(&0x18u32.to_le_bytes());
            if !self.graphical_mode_owner(i) { desktop_request(i, id.handle, &request)?; }
            else if word(&request, 4) != tty_mode::CONTROL || request[8..].iter().any(|&b| b != 0) { return Err(-22); }
            let mut reply = [0; 32];
            reply[4..8].copy_from_slice(&op.to_le_bytes());
            let value = if op == 0x19 { self.console.pty.size } else { u32::from(self.console.pty.attached) * 2 };
            reply[8..12].copy_from_slice(&value.to_le_bytes());
            self.io(i, &mut reply, true)?;
            return Ok(true);
        }
        #[cfg(native_development_desktop)]
        if op == 0x18 {
            return self.development_desktop(i, frame, #[cfg(fs_visible_roles)] work);
        }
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
                if i != 0 && !self.graphical_mode_owner(i) {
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
        #[cfg(fs_visible_roles)]
        let mut trace = None;
        #[cfg(fs_visible_roles)]
        let trace_root = self.graphical_mode_owner(i) && !self.console.pty.traced;
        let eligible = op == 1 && frame[16] == 1 && (i == 0 || self.graphical_mode_owner(i));
        #[cfg(native_development_terminal)]
        let console = &mut self.console;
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
                #[cfg(fs_visible_roles)]
                let first = writing && trace_root && !bytes.is_empty();
                #[cfg(fs_visible_roles)]
                let before = console.pty.len;
                let result = if writing {
                    terminal.write(*who, &reference, bytes, |_, input| {
                        #[cfg(native_development_desktop)]
                        if console.pty.attached { return completion(console.pty.write(input), input.len()); }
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
                #[cfg(fs_visible_roles)]
                if first {
                    // Report the validated write and actual queue growth together.
                    // The owner cannot hand off a packet inside this callback.
                    console.pty.traced = true;
                    let mut row = *b"P2W00 Q00 00000\n";
                    row[1] = b'1' + i as u8;
                    for (field, mut value) in [(3..5, bytes.len()), (7..9, console.pty.len - before),
                                               (10..15, budget.tick as usize)] {
                        for digit in row[field].iter_mut().rev() {
                            *digit = b'0' + (value % 10) as u8;
                            value /= 10;
                        }
                    }
                    trace = Some(row);
                }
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
        #[cfg(fs_visible_roles)]
        if let Some(mut row) = trace { self.emit(&mut row)?; }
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

#[cfg(native_development_desktop)]
fn desktop_request(i: usize, handle: u64, frame: &[u8; 32]) -> Result<(), i64> {
    if i != 0 || handle != 0xb0000102 || word(frame, 4) != tty_mode::CONTROL {
        return Err(-13);
    }
    if word(frame, 0) != 0x18 || frame[8..].iter().any(|&byte| byte != 0) {
        return Err(-22);
    }
    Ok(())
}

pub(super) fn completion(raw: i64, offered: usize) -> Completion {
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
        #[cfg(native_development_desktop)]
        if self.console.pty.attached { return completion(self.console.pty.write(input), input.len()); }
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

    #[cfg(native_development_desktop)]
    #[test]
    fn development_desktop_request_is_exact_and_bound_to_original_shell() {
        let mut raw = [0; 32];
        raw[..4].copy_from_slice(&0x18u32.to_le_bytes());
        raw[4..8].copy_from_slice(&tty_mode::CONTROL.to_le_bytes());
        assert_eq!(desktop_request(0, 0xb0000102, &raw), Ok(()));
        for offset in 8..32 {
            raw[offset] = 1;
            assert_eq!(desktop_request(0, 0xb0000102, &raw), Err(-22));
            raw[offset] = 0;
        }
        assert_eq!(desktop_request(1, 0xb0000103, &raw), Err(-13));
        assert_eq!(desktop_request(0, 0xb0000202, &raw), Err(-13));
        raw[4] ^= 1;
        assert_eq!(desktop_request(0, 0xb0000102, &raw), Err(-13));
    }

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
    #[cfg(native_rescue)]
    fn rescue_launch_is_exact_and_does_not_inherit_development_settings() {
        let mut raw = [0xff; owner_control::FILE_ARGUMENT_BYTES];
        launch_arguments(&mut raw).unwrap();
        let mut expected = [0; owner_control::FILE_ARGUMENT_BYTES];
        let argv = ["sh", "-i", "+m", "+o", "zle"];
        let env = ["PS1=AETHER-RESCUE> ", "PATH=/nonexistent", "LC_ALL=C"];
        let mut used = 0usize;
        for (base, entries) in [(16, argv.as_slice()), (56, env.as_slice())] {
            for (index, field) in entries.iter().enumerate() {
                let at = base + 2 * index;
                expected[at..at + 2].copy_from_slice(&(used as u16).to_le_bytes());
                expected[128 + used..128 + used + field.len()].copy_from_slice(field.as_bytes());
                used += field.len() + 1;
            }
        }
        expected[..7].copy_from_slice(&[5, 0, 3, 0, used as u8, 0, 1]);
        assert_eq!(raw, expected);
    }

    #[test]
    #[cfg(not(native_rescue))]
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
