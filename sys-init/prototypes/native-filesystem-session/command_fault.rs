// SPDX-License-Identifier: BSD-2-Clause
//! Closed test responder for the installed FvwmCommand's private SK stream.
//! The client checks elapsed time. The owner reaps the process after five cases.

pub const CASES: usize = 5;
const MODE: &[u8] =
    b"request {\"version\":1,\"id\":\"readonly\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n";
const FILES: &[u8] =
    b"request {\"version\":1,\"id\":\"one\",\"method\":\"query\",\"resource\":\"files\"}\n";
const GRANTED: &[u8] = b"{\"reply\":{\"version\":1,\"id\":\"readonly\",\"status\":\"ok\",\"result\":{\"read_only\":true,\"subscriptions\":[]}}}\n";
const REFUSED: &[u8] = b"{\"reply\":{\"version\":1,\"id\":\"readonly\",\"status\":\"ok\",\"result\":{\"read_only\":false,\"subscriptions\":[]}}}\n";
const WRONG_ID: &[u8] = b"{\"reply\":{\"version\":1,\"id\":\"other\",\"status\":\"ok\",\"result\":{\"providers\":[],\"version\":1,\"query_only\":false,\"file_mutation\":false,\"provider_limit\":8}}}\n";

#[derive(Clone, Copy, PartialEq, Eq)]
enum Step {
    Create,
    Connect,
    ModeWrite,
    ModeRead,
    FilesWrite,
    FaultRead,
    Close,
    Closed,
}

pub struct Fault {
    case: usize,
    step: Step,
    offset: usize,
    stalled: bool,
    poisoned: bool,
}

fn word(raw: &[u8; 32], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn status(value: i32) -> [u8; 32] {
    let mut reply = [0; 32];
    reply[..4].copy_from_slice(&value.to_le_bytes());
    reply
}
impl Fault {
    /// Cases are endpoint denial, wrong reply ID, EOF, mode refusal and timeout.
    pub fn new(case: usize) -> Self {
        Self {
            case,
            step: Step::Create,
            offset: 0,
            stalled: false,
            poisoned: case >= CASES,
        }
    }
    fn handle(&self) -> u32 {
        0x4160 + self.case as u32
    }
    pub fn finished(&self) -> bool {
        !self.poisoned && self.step == Step::Closed
    }
    /// True only after the complete query and at least one EAGAIN reply.
    /// The caller must still prove the six-second deadline and terminal cleanup.
    pub fn stalled(&self) -> bool {
        !self.poisoned && self.case == 4 && self.stalled && self.step == Step::FaultRead
    }
    pub fn request(&mut self, raw: &[u8; 32]) -> Result<[u8; 32], i64> {
        let result = self.apply(raw);
        if result.is_err() {
            self.poisoned = true;
        }
        result
    }
    fn apply(&mut self, raw: &[u8; 32]) -> Result<[u8; 32], i64> {
        let (op, handle, count) = (word(raw, 4), word(raw, 8), word(raw, 12) as usize);
        let payload = if matches!(op, 4 | 6) { count } else { 0 };
        if self.poisoned
            || word(raw, 0) != 0x534b
            || count > 16
            || raw[16 + payload..].iter().any(|b| *b != 0)
        {
            return Err(-5);
        }
        if self.step == Step::Create {
            if op != 1 || handle != 16 || count != 1 {
                return Err(-5);
            }
            self.step = Step::Connect;
            return Ok(status(self.handle() as i32));
        }
        if handle != self.handle() {
            return Err(-5);
        }
        match self.step {
            Step::Connect if op == 4 && count == 6 && &raw[16..22] == b"/tmp/f" => {
                self.step = if self.case == 0 {
                    Step::Close
                } else {
                    Step::ModeWrite
                };
                Ok(status(if self.case == 0 { -13 } else { 0 }))
            }
            Step::ModeWrite | Step::FilesWrite if op == 6 && count != 0 => {
                let expected = if self.step == Step::ModeWrite {
                    MODE
                } else {
                    FILES
                };
                if expected.get(self.offset..self.offset + count) != Some(&raw[16..16 + count]) {
                    return Err(-5);
                }
                let accepted = count.min(3);
                self.offset += accepted;
                if self.offset == expected.len() {
                    self.offset = 0;
                    self.step = if self.step == Step::ModeWrite {
                        Step::ModeRead
                    } else {
                        Step::FaultRead
                    };
                }
                Ok(status(accepted as i32))
            }
            Step::ModeRead if op == 7 && count != 0 => {
                let bytes = if self.case == 3 { REFUSED } else { GRANTED };
                self.read(
                    bytes,
                    count,
                    if self.case == 3 {
                        Step::Close
                    } else {
                        Step::FilesWrite
                    },
                )
            }
            Step::FaultRead if op == 7 && count != 0 => match self.case {
                1 => self.read(WRONG_ID, count, Step::Close),
                2 => {
                    self.step = Step::Close;
                    Ok(status(0))
                }
                4 => {
                    self.stalled = true;
                    Ok(status(-11))
                }
                _ => Err(-5),
            },
            Step::FaultRead if self.case == 4 && self.stalled && op == 8 && count == 0 => {
                self.step = Step::Closed;
                Ok(status(0))
            }
            Step::Close if op == 8 && count == 0 => {
                self.step = Step::Closed;
                Ok(status(0))
            }
            _ => Err(-5),
        }
    }
    fn read(&mut self, bytes: &[u8], count: usize, next: Step) -> Result<[u8; 32], i64> {
        let n = count.min(7).min(bytes.len() - self.offset);
        let mut reply = status(n as i32);
        reply[16..16 + n].copy_from_slice(&bytes[self.offset..self.offset + n]);
        self.offset += n;
        if self.offset == bytes.len() {
            self.offset = 0;
            self.step = next;
        }
        Ok(reply)
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    fn frame(op: u32, handle: u32, count: u32, data: &[u8]) -> [u8; 32] {
        let mut raw = [0; 32];
        for (at, value) in [(0, 0x534b), (4, op), (8, handle), (12, count)] {
            raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
        }
        raw[16..16 + data.len()].copy_from_slice(data);
        raw
    }
    fn call(fault: &mut Fault, op: u32, count: u32, data: &[u8]) -> [u8; 32] {
        fault
            .request(&frame(op, fault.handle(), count, data))
            .unwrap()
    }
    #[cfg(native_command_faults)]
    pub(crate) fn pending_timeout() -> Fault {
        let mut peer = connected(4);
        write(&mut peer, MODE);
        read(&mut peer, GRANTED);
        write(&mut peer, FILES);
        assert_eq!(call(&mut peer, 7, 16, &[]), status(-11));
        peer
    }
    fn connected(case: usize) -> Fault {
        let mut fault = Fault::new(case);
        let reply = fault.request(&frame(1, 16, 1, &[])).unwrap();
        assert_eq!(word(&reply, 0), fault.handle());
        assert!(reply[4..].iter().all(|b| *b == 0));
        let reply = call(&mut fault, 4, 6, b"/tmp/f");
        assert_eq!(word(&reply, 0) as i32, if case == 0 { -13 } else { 0 });
        fault
    }
    fn write(fault: &mut Fault, bytes: &[u8]) {
        let mut offset = 0;
        while offset < bytes.len() {
            let n = (bytes.len() - offset).min(16);
            let reply = call(fault, 6, n as u32, &bytes[offset..offset + n]);
            let accepted = word(&reply, 0) as usize;
            assert!(accepted > 0 && accepted <= n);
            assert!(reply[4..].iter().all(|b| *b == 0));
            offset += accepted;
        }
    }
    fn read(fault: &mut Fault, expected: &[u8]) {
        let mut offset = 0;
        while offset < expected.len() {
            let reply = call(fault, 7, 16, &[]);
            let n = word(&reply, 0) as usize;
            assert!(n > 0 && n <= 7);
            assert_eq!(&reply[16..16 + n], &expected[offset..offset + n]);
            assert!(
                reply[4..16]
                    .iter()
                    .chain(reply[16 + n..].iter())
                    .all(|b| *b == 0)
            );
            offset += n;
        }
    }
    #[test]
    fn each_fault_requires_the_exact_exchange_and_close() {
        for case in 0..CASES {
            let mut fault = connected(case);
            if case != 0 {
                write(&mut fault, MODE);
                read(&mut fault, if case == 3 { REFUSED } else { GRANTED });
                if case != 3 {
                    write(&mut fault, FILES);
                    match case {
                        1 => read(&mut fault, WRONG_ID),
                        2 => assert_eq!(call(&mut fault, 7, 16, &[]), status(0)),
                        4 => {
                            assert!(!fault.stalled());
                            for _ in 0..3 {
                                assert_eq!(call(&mut fault, 7, 16, &[]), status(-11));
                                assert!(fault.stalled());
                            }
                        }
                        _ => unreachable!(),
                    }
                }
            }
            assert!(!fault.finished());
            assert_eq!(call(&mut fault, 8, 0, &[]), status(0));
            assert!(fault.finished());
            assert!(!fault.stalled());
            assert_eq!(fault.request(&frame(8, fault.handle(), 0, &[])), Err(-5));
            assert!(!fault.finished());
        }
    }
    #[test]
    fn wrong_endpoint_handle_order_and_padding_poison_the_case() {
        for raw in [
            frame(4, 0x4161, 7, b"/tmp/X0"),
            frame(8, 0x4161, 0, &[]),
            frame(4, 0x4160, 6, b"/tmp/f"),
            frame(4, 0x4161, 6, b"/tmp/f!"),
            frame(4, 0x4161, 17, &[]),
        ] {
            let mut fault = Fault::new(1);
            fault.request(&frame(1, 16, 1, &[])).unwrap();
            assert_eq!(fault.request(&raw), Err(-5));
            assert_eq!(
                fault.request(&frame(4, fault.handle(), 6, b"/tmp/f")),
                Err(-5)
            );
            assert!(!fault.finished());
            assert!(!fault.stalled());
        }
        assert_eq!(Fault::new(CASES).request(&frame(1, 16, 1, &[])), Err(-5));
    }
    #[test]
    fn malformed_writes_and_premature_timeout_close_cannot_finish() {
        let mut fault = connected(1);
        assert_eq!(
            fault.request(&frame(6, fault.handle(), 4, b"oops")),
            Err(-5)
        );
        assert!(!fault.finished());
        let mut fault = connected(4);
        write(&mut fault, MODE);
        read(&mut fault, GRANTED);
        write(&mut fault, FILES);
        assert_eq!(fault.request(&frame(8, fault.handle(), 0, &[])), Err(-5));
        assert!(!fault.finished());
        assert!(!fault.stalled());
    }
}
