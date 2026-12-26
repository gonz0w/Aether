// SPDX-License-Identifier: BSD-2-Clause
#[path = "../../sys-init/prototypes/native-filesystem-session/desktop_file.rs"]
mod loader;
use filesystem_client::Client;
use filesystem_service::{message, put, word, Channel, Message};
use std::{cell::RefCell, collections::VecDeque, rc::Rc};

#[derive(Default)]
struct Seen {
    sent: Vec<Message>,
    closes: usize,
}
struct Script {
    input: VecDeque<Message>,
    seen: Rc<RefCell<Seen>>,
    cleanup: [i64; 2],
}
impl Channel for Script {
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        self.seen.borrow_mut().sent.push(*frame);
        Ok(())
    }
    fn receive(&mut self, frame: &mut Message) -> Result<(), i64> {
        *frame = self.input.pop_front().ok_or(-32)?;
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        self.seen.borrow_mut().closes += 1;
        self.cleanup
    }
}
#[derive(Default)]
struct Stage {
    bytes: Vec<u8>,
    begins: Vec<u64>,
    sealed: usize,
    revoked: usize,
    seal_error: i64,
    append_error: i64,
    begin_error: i64,
    connection: Option<Rc<RefCell<Seen>>>,
}
impl loader::Staging for Stage {
    fn begin(&mut self, n: u64) -> i64 {
        self.begins.push(n);
        if self.begin_error != 0 {
            self.begin_error
        } else {
            0x100000001
        }
    }
    fn append(&mut self, g: u64, o: u64, b: &[u8]) -> i64 {
        assert_eq!(g, 0x100000001);
        assert_eq!(o, self.bytes.len() as u64);
        self.bytes.extend_from_slice(b);
        self.append_error
    }
    fn seal(&mut self, g: u64) -> i64 {
        assert_eq!(g, 0x100000001);
        let seen = self.connection.as_ref().unwrap().borrow();
        assert_eq!(seen.closes, 1);
        assert_eq!(word(seen.sent.last().unwrap(), 1), 4);
        self.sealed += 1;
        self.seal_error
    }
    fn revoke(&mut self, g: u64) -> i64 {
        assert_eq!(g, 0x100000001);
        assert_eq!(self.connection.as_ref().unwrap().borrow().closes, 1);
        self.revoked += 1;
        0
    }
}
fn entry(token: u64, kind: u64, size: u64) -> Message {
    let mut frame = message(1, 0);
    put(&mut frame, 3, token);
    put(&mut frame, 4, kind);
    put(&mut frame, 5, size);
    frame
}
fn reply(n: usize) -> Message {
    let mut frame = message(1, 0);
    put(&mut frame, 5, n as u64);
    frame
}
fn data(size: usize) -> Vec<Message> {
    let mut frames = vec![
        entry(1, 1, 0),
        entry(2, 2, size as u64),
        entry(2, 2, size as u64),
    ];
    let mut off = 0;
    while off < size {
        let n = (size - off).min(4096);
        frames.push(reply(n));
        for j in (0..n).step_by(64) {
            let mut frame = [0; 64];
            for k in 0..(n - j).min(64) {
                frame[k] = ((off + j + k) % 251) as u8;
            }
            frames.push(frame);
        }
        off += n;
    }
    frames.extend([
        reply(0),
        entry(2, 2, size as u64),
        message(1, 0),
        message(1, 0),
    ]);
    frames
}
fn run(
    frames: Vec<Message>,
    stage: &mut Stage,
    cleanup: [i64; 2],
) -> (Result<u64, i64>, Rc<RefCell<Seen>>) {
    let seen = Rc::new(RefCell::new(Seen::default()));
    stage.connection = Some(seen.clone());
    let io = Script {
        input: frames.into(),
        seen: seen.clone(),
        cleanup,
    };
    let mut client = Client::connect(io, 1, 3).ok().unwrap();
    (loader::stage(&mut client, stage, b"thread"), seen)
}
#[test]
fn actual_client_streams_two_chunks_checks_eof_and_releases_before_sealing() {
    let mut stage = Stage::default();
    let (result, seen) = run(data(4099), &mut stage, [0, 0]);
    assert_eq!(result, Ok(0x100000001));
    assert_eq!(stage.begins, [4099]);
    assert_eq!(
        stage.bytes,
        (0..4099).map(|n| (n % 251) as u8).collect::<Vec<_>>()
    );
    assert_eq!((stage.sealed, stage.revoked), (1, 0));
    let seen = seen.borrow();
    assert_eq!(seen.closes, 1);
    let ops: Vec<_> = seen
        .sent
        .iter()
        .filter(|m| m[..8] == *b"AFSRPC07")
        .map(|m| word(m, 1))
        .collect();
    assert_eq!(ops, [1, 6, 2, 2, 2, 6, 3, 4]);
}
#[test]
fn denied_lookup_never_opens_an_upload() {
    let mut denied = message(1, (-13i64) as u64);
    let mut stage = Stage::default();
    let (result, seen) = run(vec![entry(1, 1, 0), denied], &mut stage, [0, 0]);
    assert_eq!(result, Err(-13));
    assert!(stage.begins.is_empty());
    assert_eq!(seen.borrow().closes, 1);
    // Stale and malformed frames close immediately, before staging.
    denied = message(1, (-9i64) as u64);
    for frame in [denied, [0; 64]] {
        let mut stage = Stage::default();
        let (result, seen) = run(vec![entry(1, 1, 0), frame], &mut stage, [0, 0]);
        assert!(result.is_err());
        assert!(stage.begins.is_empty());
        assert_eq!(seen.borrow().closes, 1);
    }
}
#[test]
fn short_or_extended_file_cannot_publish_and_revokes_partial_upload() {
    for change in 0..3 {
        let mut frames = data(4);
        match change {
            0 => {
                frames[3] = reply(3);
                frames[4][3] = 0;
            }
            1 => {
                frames[5] = reply(1);
                frames.insert(6, [0; 64]);
            }
            _ => frames[6] = entry(2, 2, 5),
        }
        let mut stage = Stage::default();
        let (result, seen) = run(frames, &mut stage, [0, 0]);
        assert!(result.is_err());
        assert_eq!((stage.sealed, stage.revoked), (0, 1));
        assert_eq!(seen.borrow().closes, 1);
    }
}
#[test]
fn staging_exhaustion_bad_image_and_failed_cleanup_never_return_grant() {
    for change in 0..4 {
        let mut stage = Stage::default();
        let mut cleanup = [0, 0];
        match change {
            0 => stage.begin_error = -12,
            1 => stage.append_error = -12,
            2 => stage.seal_error = -8,
            _ => cleanup = [-5, 0],
        }
        let (result, seen) = run(data(4), &mut stage, cleanup);
        assert!(result.is_err());
        assert_eq!(stage.revoked, usize::from(change != 0));
        assert_eq!(seen.borrow().closes, 1);
    }
}
#[test]
fn directories_empty_and_oversize_files_never_allocate() {
    for (kind, size) in [(1, 4), (2, 0), (2, loader::IMAGE_LIMIT + 1)] {
        let mut stage = Stage::default();
        let (result, seen) = run(
            vec![
                entry(1, 1, 0),
                entry(2, kind, size),
                entry(2, kind, size),
                message(1, 0),
            ],
            &mut stage,
            [0, 0],
        );
        assert!(result.is_err());
        assert!(stage.begins.is_empty());
        assert_eq!(seen.borrow().closes, 1);
    }
}
