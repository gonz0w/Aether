// SPDX-License-Identifier: BSD-2-Clause
use super::*;
const SIZE: u64 = 80 | (25 << 16);
fn identity(domain: u8, generation: u32) -> Identity {
    Identity::observed(
        domain,
        generation,
        0xb0000000 | (u64::from(generation) << 8) | (u64::from(domain) + 1),
    )
    .unwrap()
}
fn pair(ordinal: usize, generation: u32) -> (Identity, Identity) {
    (
        identity(8 + 2 * ordinal as u8, generation),
        identity(7 + 2 * ordinal as u8, generation),
    )
}
fn admit(bank: &mut Bank, ordinal: usize, generation: u32) -> (Session, Pipe, Identity, Identity) {
    let (shell, master) = pair(ordinal, generation);
    let (session, pipe) = bank.admit(ordinal, shell, master, SIZE).unwrap();
    (session, pipe, shell, master)
}
fn request(op: u32, reference: u32, data: &[u8], count: usize) -> [u8; 32] {
    let mut frame = [0; 32];
    frame[..4].copy_from_slice(&op.to_le_bytes());
    frame[4..8].copy_from_slice(&reference.to_le_bytes());
    frame[8..12].copy_from_slice(&(if reference & 255 == 1 { 3u32 } else { 4u32 }).to_le_bytes());
    frame[12..16].copy_from_slice(&(count as u32).to_le_bytes());
    frame[16..16 + data.len()].copy_from_slice(data);
    frame
}
fn response(result: Result<Outcome, i32>) -> [u8; 32] {
    let Outcome::Reply(frame) = result.unwrap() else {
        panic!("expected completed pipe request")
    };
    frame
}
fn count(frame: [u8; 32]) -> i32 {
    i32::from_le_bytes(frame[..4].try_into().unwrap())
}

#[test]
fn sixteen_shells_exchange_distinct_pty_and_pipe_bytes() {
    let mut bank = Bank::new();
    let clients: [_; TERMINALS] = core::array::from_fn(|i| admit(&mut bank, i, 1));
    assert_eq!(bank.occupancy(), (16, 16));
    for (i, &(session, pipe, shell, master)) in clients.iter().enumerate() {
        assert_eq!(session.ordinal(), i);
        assert_eq!(bank.write_output(session, shell, &[i as u8, b'!']), Ok(2));
        assert_eq!(bank.write_input(session, master, &[b'k', i as u8]), Ok(2));
        assert_eq!(
            count(response(bank.pipe_request(
                session,
                shell,
                pipe,
                &request(2, pipe.writer(), &[i as u8; 4], 4)
            ))),
            4
        );
    }
    for (i, &(session, pipe, shell, master)) in clients.iter().enumerate().rev() {
        let mut input = [0; 2];
        assert_eq!(bank.read_input(session, shell, &mut input), Ok(2));
        assert_eq!(input, [b'k', i as u8]);
        let (packet, n) = bank.peek_output(session, master).unwrap();
        assert_eq!(n, 2);
        assert_eq!(&packet.to_le_bytes()[..n], &[i as u8, b'!']);
        bank.accept_output(session, master, n).unwrap();
        let bytes =
            response(bank.pipe_request(session, shell, pipe, &request(1, pipe.reader(), &[], 4)));
        assert_eq!(count(bytes), 4);
        assert_eq!(&bytes[16..20], &[i as u8; 4]);
    }
}

#[test]
fn excess_session_and_bad_binding_leave_the_live_bank_unchanged() {
    let mut bank = Bank::new();
    let (shell, master) = pair(0, 1);
    let before = bank.clone();
    assert_eq!(bank.admit(0, master, shell, SIZE), Err(EACCES));
    assert_eq!(bank.admit(0, shell, master, 0), Err(EINVAL));
    assert_eq!(bank, before);
    let clients: [_; TERMINALS] = core::array::from_fn(|i| admit(&mut bank, i, 1));
    let before = bank.clone();
    assert_eq!(bank.admit(16, shell, master, SIZE), Err(ENOSPC));
    assert_eq!(bank.admit(0, shell, master, SIZE), Err(EBUSY));
    assert_eq!(bank, before);
    assert_eq!(
        bank.write_output(clients[15].0, clients[15].2, b"alive"),
        Ok(5)
    );
}

#[test]
fn all_cross_session_and_wrong_role_attempts_are_denied_before_effects() {
    let mut bank = Bank::new();
    let clients: [_; TERMINALS] = core::array::from_fn(|i| admit(&mut bank, i, 1));
    for (i, &(session, pipe, shell, master)) in clients.iter().enumerate() {
        for (j, &(other, other_pipe, other_shell, other_master)) in clients.iter().enumerate() {
            if i == j {
                continue;
            }
            let before = bank.clone();
            assert_eq!(
                bank.write_output(session, other_shell, b"wrong"),
                Err(EACCES)
            );
            assert_eq!(
                bank.write_input(session, other_master, b"wrong"),
                Err(EACCES)
            );
            assert_eq!(bank.peek_output(session, other_master), Err(EACCES));
            assert_eq!(bank.allocate_pipe(session, other_shell), Err(EACCES));
            assert_eq!(
                bank.release_pipe(session, other_shell, pipe, false),
                Err(EACCES)
            );
            assert_eq!(
                bank.pipe_request(other, other_shell, pipe, &request(1, pipe.reader(), &[], 1)),
                Err(EACCES)
            );
            assert_eq!(
                bank.pipe_request(
                    session,
                    shell,
                    other_pipe,
                    &request(1, other_pipe.reader(), &[], 1)
                ),
                Err(EACCES)
            );
            assert_eq!(bank, before);
        }
        let before = bank.clone();
        assert_eq!(bank.write_output(session, master, b"role"), Err(EACCES));
        assert_eq!(bank.write_input(session, shell, b"role"), Err(EACCES));
        assert_eq!(
            bank.pipe_request(session, master, pipe, &request(1, pipe.reader(), &[], 1)),
            Err(EACCES)
        );
        assert_eq!(bank, before);
    }
}

#[test]
fn shared_pipe_exhaustion_and_admission_are_atomic_then_recover() {
    let mut bank = Bank::new();
    let (session, initial, shell, master) = admit(&mut bank, 0, 1);
    let mut allocated = [initial; PIPES];
    for token in &mut allocated[1..] {
        *token = bank.allocate_pipe(session, shell).unwrap();
    }
    assert_eq!(bank.occupancy(), (1, 32));
    bank.write_output(session, shell, b"still here").unwrap();
    let before = bank.clone();
    assert_eq!(bank.allocate_pipe(session, shell), Err(ENOSPC));
    let (next_shell, next_master) = pair(1, 1);
    assert_eq!(bank.admit(1, next_shell, next_master, SIZE), Err(ENOSPC));
    assert_eq!(bank, before);
    assert_eq!(bank.peek_output(session, master).unwrap().1, 7);
    let retired = allocated[7];
    bank.release_pipe(session, shell, retired, false).unwrap();
    let (_, new_pipe) = bank.admit(1, next_shell, next_master, SIZE).unwrap();
    assert_eq!(new_pipe.object(), retired.object());
    let before = bank.clone();
    assert_eq!(
        bank.pipe_request(
            session,
            shell,
            retired,
            &request(1, retired.reader(), &[], 1)
        ),
        Err(EBADF)
    );
    assert_eq!(bank, before);
}

#[test]
fn confirmed_cleanup_zeros_pty_input_and_rejects_stale_session_and_pipe() {
    let mut bank = Bank::new();
    let (session, pipe, shell, master) = admit(&mut bank, 0, 1);
    let other = admit(&mut bank, 1, 1);
    bank.write_output(session, shell, b"private output")
        .unwrap();
    bank.write_input(session, master, b"private input").unwrap();
    bank.pipe_request(
        session,
        shell,
        pipe,
        &request(2, pipe.writer(), b"secret", 6),
    )
    .unwrap();
    bank.write_output(other.0, other.2, b"other").unwrap();
    let other_slot = bank.slots[1].clone();
    let other_pipe = bank.pipes[other.1.object()].clone();
    let mut pending = [false; PIPES];
    pending[pipe.object()] = true;
    let before = bank.clone();
    assert_eq!(bank.release_pipe(session, shell, pipe, true), Err(EBUSY));
    assert_eq!(
        bank.confirmed_terminal(session, shell, master, pending),
        Err(EBUSY)
    );
    assert_eq!(bank, before);
    bank.confirmed_terminal(session, shell, master, [false; PIPES])
        .unwrap();
    assert_eq!(bank.slots[1], other_slot);
    assert_eq!(bank.pipes[other.1.object()], other_pipe);
    assert_eq!(bank.slots[0].pty.output, [0; 128]);
    assert_eq!(bank.slots[0].input, [0; 128]);
    assert_eq!(bank.slots[0].input_len, 0);
    let (new, fresh, new_shell, new_master) = admit(&mut bank, 0, 2);
    assert_eq!(bank.peek_output(new, new_master), Ok((0, 0)));
    assert_eq!(bank.read_input(new, new_shell, &mut [0; 1]), Err(-11));
    assert_eq!(
        bank.pipe_request(new, new_shell, fresh, &request(1, fresh.reader(), &[], 1)),
        Ok(Outcome::Pending)
    );
    let before = bank.clone();
    assert_eq!(bank.write_output(session, shell, b"stale"), Err(EBADF));
    assert_eq!(bank.write_output(new, shell, b"stale"), Err(EACCES));
    assert_eq!(
        bank.confirmed_terminal(session, shell, master, [false; PIPES]),
        Err(EBADF)
    );
    assert_eq!(
        bank.pipe_request(new, new_shell, pipe, &request(1, pipe.reader(), &[], 1)),
        Err(EACCES)
    );
    assert_eq!(bank, before);
}

#[test]
fn pipe_lifetime_exhaustion_is_separate_from_reclaimable_capacity() {
    let mut bank = Bank::new();
    let (session, initial, shell, _) = admit(&mut bank, 0, 1);
    let mut current = initial;
    for generation in 1..=64 {
        assert_eq!(current.object(), 0);
        assert_eq!(current.generation, generation);
        assert_eq!(
            count(response(bank.pipe_request(
                session,
                shell,
                current,
                &request(2, current.writer(), b"x", 1)
            ))),
            1
        );
        bank.release_pipe(session, shell, current, false).unwrap();
        let before = bank.clone();
        assert_eq!(
            bank.pipe_request(
                session,
                shell,
                current,
                &request(1, current.reader(), &[], 1)
            ),
            Err(EBADF)
        );
        assert_eq!(bank, before);
        if generation < 64 {
            current = bank.allocate_pipe(session, shell).unwrap();
            assert_eq!(
                bank.pipe_request(
                    session,
                    shell,
                    current,
                    &request(1, current.reader(), &[], 1)
                ),
                Ok(Outcome::Pending)
            );
        }
    }
    let next = bank.allocate_pipe(session, shell).unwrap();
    assert_eq!(next.object(), 1);
    assert_eq!(bank.pipes[0].pipe.generations(), 64);
    assert_eq!(bank.occupancy(), (1, 1));
}

#[test]
fn process_generation_refusal_preserves_last_epoch_and_other_sessions() {
    let mut bank = Bank::new();
    for generation in 1..=PROCESS_GENERATIONS {
        let (session, _, shell, master) = admit(&mut bank, 0, generation);
        bank.confirmed_terminal(session, shell, master, [false; PIPES])
            .unwrap();
        assert_eq!(bank.occupancy(), (0, 0));
        let before = bank.clone();
        let expected = if generation == PROCESS_GENERATIONS {
            ENOSPC
        } else {
            EBADF
        };
        assert_eq!(bank.admit(0, shell, master, SIZE), Err(expected));
        assert_eq!(bank, before);
    }
    assert_eq!(Identity::observed(8, 16, 0xb0001009), Err(EINVAL));
    let (session, _, shell, master) = admit(&mut bank, 15, 1);
    assert_eq!(bank.write_input(session, master, b"available"), Ok(9));
    assert_eq!(bank.write_output(session, shell, b"available"), Ok(9));
}

#[test]
fn bounded_pty_queues_preserve_order_and_independent_resize() {
    let mut bank = Bank::new();
    let (session, _, shell, master) = admit(&mut bank, 0, 1);
    let other = admit(&mut bank, 1, 1);
    assert_eq!(bank.write_input(session, master, &[42; 129]), Ok(128));
    assert_eq!(bank.write_output(session, shell, &[43; 129]), Ok(128));
    let before = bank.clone();
    assert_eq!(bank.write_input(session, master, b"x"), Err(-11));
    assert_eq!(bank.write_output(session, shell, b"x"), Err(-11));
    assert_eq!(bank.accept_output(session, master, 8), Err(EINVAL));
    assert_eq!(bank.resize(session, master, 0), Err(EINVAL));
    assert_eq!(bank, before);
    let mut bytes = [0; 128];
    assert_eq!(bank.read_input(session, shell, &mut bytes), Ok(128));
    assert_eq!(bytes, [42; 128]);
    for _ in 0..18 {
        let (packet, n) = bank.peek_output(session, master).unwrap();
        assert_eq!(&packet.to_le_bytes()[..n], &[43; 7][..n]);
        bank.accept_output(session, master, n).unwrap();
    }
    assert_eq!(bank.peek_output(session, master).unwrap().1, 2);
    bank.accept_output(session, master, 2).unwrap();
    assert_eq!(bank.peek_output(session, master), Ok((0, 0)));
    bank.resize(session, master, 100 | (40 << 16)).unwrap();
    assert_eq!(bank.dimensions(session, shell), Ok(100 | (40 << 16)));
    assert_eq!(bank.dimensions(other.0, other.2), Ok(SIZE as u32));
}
