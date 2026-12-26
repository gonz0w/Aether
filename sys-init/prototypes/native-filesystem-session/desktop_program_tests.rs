// SPDX-License-Identifier: BSD-2-Clause
use super::*;
use filesystem_service::{Message, message, put};
use std::{cell::RefCell, collections::VecDeque, rc::Rc, vec, vec::Vec};
struct Script(VecDeque<Message>, Rc<RefCell<Vec<u64>>>);
impl Channel for Script {
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        self.1
            .borrow_mut()
            .push(u64::from_le_bytes(frame[8..16].try_into().unwrap()));
        Ok(())
    }
    fn receive(&mut self, frame: &mut Message) -> Result<(), i64> {
        *frame = self.0.pop_front().ok_or(-32)?;
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        self.1.borrow_mut().push(99);
        [0, 0]
    }
}
#[derive(Default)]
struct Kernel {
    admitted: usize,
    sealed: usize,
    revoked: usize,
    bytes: Vec<u8>,
}
impl Staging for Kernel {
    fn begin(&mut self, size: u64) -> i64 {
        assert_eq!(size, 4);
        self.admitted += 1;
        71
    }
    fn append(&mut self, grant: u64, offset: u64, bytes: &[u8]) -> i64 {
        assert_eq!(grant, 71);
        assert_eq!(offset as usize, self.bytes.len());
        self.bytes.extend_from_slice(bytes);
        0
    }
    fn seal(&mut self, grant: u64) -> i64 {
        assert_eq!(grant, 71);
        self.sealed += 1;
        0
    }
    fn revoke(&mut self, grant: u64) -> i64 {
        assert_eq!(grant, 71);
        self.revoked += 1;
        0
    }
}
fn entry(handle: u64, kind: u64, size: u64) -> Message {
    let mut reply = message(1, 0);
    put(&mut reply, 3, handle);
    put(&mut reply, 4, kind);
    put(&mut reply, 5, size);
    reply
}
fn run(bytes: &[u8], size: u64) -> (Result<u64, i64>, Kernel, Rc<RefCell<Vec<u64>>>) {
    let mut count = message(1, 0);
    put(&mut count, 5, 4);
    let mut payload = [0; 64];
    payload[..bytes.len()].copy_from_slice(bytes);
    let calls = Rc::new(RefCell::new(Vec::new()));
    let script = Script(
        VecDeque::from(vec![
            entry(1, 1, 0),
            entry(2, 2, size),
            entry(2, 2, size),
            count,
            payload,
            message(1, 0),
            entry(2, 2, size),
            message(1, 0),
            message(1, 0),
        ]),
        calls.clone(),
    );
    let mut client = Client::connect(script, 1, 3).unwrap_or_else(|_| panic!("greeting"));
    let mut image = Image {
        kernel: Kernel::default(),
        hash: Hash([0; 16]),
        pin: PIN,
    };
    let result = desktop_file::stage_connected(&mut client, &mut image, b"thread");
    if result.is_ok() {
        assert_eq!(client.disconnect(), Ok([0, 0]));
    }
    (result, image.kernel, calls)
}
#[test]
fn verified_bytes_seal_then_owner_disconnects_once() {
    let (result, kernel, calls) = run(b"abcd", 4);
    assert_eq!(result, Ok(71));
    assert_eq!((kernel.admitted, kernel.sealed, kernel.revoked), (1, 1, 0));
    assert_eq!(kernel.bytes, b"abcd");
    assert_eq!(&*calls.borrow(), &[1, 0, 6, 2, 2, 6, 3, 4, 99]);
}
#[test]
fn changed_bytes_revoke_without_sealing() {
    let (result, kernel, calls) = run(b"abce", 4);
    assert_eq!(result, Err(-8));
    assert_eq!((kernel.admitted, kernel.sealed, kernel.revoked), (1, 0, 1));
    assert!(!calls.borrow().contains(&4));
}
#[test]
fn mismatched_length_never_allocates() {
    let (result, kernel, _) = run(b"abcd", 5);
    assert_eq!(result, Err(-8));
    assert_eq!((kernel.admitted, kernel.sealed, kernel.revoked), (0, 0, 0));
}

#[test]
fn source_loan_is_closed_after_process_admission() {
    use filesystem_remote_descriptors::{NativeIdentity, ProcessError, ProcessFiles};
    let calls = Rc::new(RefCell::new(Vec::new()));
    let script = Script(VecDeque::from(vec![entry(1, 1, 0)]), calls);
    let mut files = ProcessFiles::connect(script, 1).unwrap_or_else(|_| panic!("connect"));
    assert_eq!(files.bootstrap_client(|_| 17), Ok(17));
    let id = NativeIdentity::admitted(1, 1, 0xb0000102).unwrap();
    files.admitted_shell(id, 7).unwrap();
    assert_eq!(
        files.bootstrap_client(|_| panic!("loan after admission")),
        Err::<(), _>(ProcessError::Busy)
    );
}
