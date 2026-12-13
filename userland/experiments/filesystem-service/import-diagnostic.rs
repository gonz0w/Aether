// SPDX-License-Identifier: BSD-2-Clause
//! Failure-only numeric observations; no paths, payload bytes or service frames.
use crate::{word, Message, Stop};

pub const BYTES: usize = 32;
const _: () = assert!(BYTES * 8 <= 256);

#[derive(Default)]
pub struct Observation {
    opcode: Option<u64>,
    reply: Option<i64>,
    current: bool,
    sent: bool,
}
impl Observation {
    pub fn received(&mut self, opcode: u64) {
        self.opcode = Some(opcode);
        self.current = false;
    }
    pub fn reply(&mut self, frame: &Message) {
        self.reply = Some(word(frame, 1) as i64);
        self.current = true;
        self.sent = false;
    }
    pub fn delivered(&mut self) {
        self.sent = true;
    }
    pub fn record(
        &self,
        stop: Stop,
        requests: usize,
        cleanup: [i64; 2],
        after_cleanup: bool,
    ) -> Option<[u8; BYTES]> {
        let (kind, error) = match stop {
            Stop::Receive(code) => (1, code),
            Stop::ReplyLost(code) => (2, code),
            Stop::Limit => (3, -28),
            Stop::Provision(_) => (4, -22),
            Stop::Retired => (5, -5),
            Stop::Disconnected => (0, cleanup.iter().copied().find(|c| *c != 0).unwrap_or(0)),
            #[cfg(fs_namespace)]
            Stop::NamespaceComplete => (6, cleanup.iter().copied().find(|c| *c != 0).unwrap_or(0)),
        };
        if error == 0 && matches!(kind, 0 | 6) {
            return None;
        }
        let mut record = [0; BYTES];
        record[0] = 0xd9;
        record[1] = 1;
        record[2] = kind;
        record[3] = u8::from(self.opcode.is_some())
            | u8::from(self.reply.is_some()) << 1
            | u8::from(self.current) << 2
            | u8::from(self.sent) << 3
            | u8::from(after_cleanup) << 4;
        record[4..8].copy_from_slice(&u32::try_from(requests).ok()?.to_le_bytes());
        record[8..16].copy_from_slice(&error.to_le_bytes());
        record[16..24].copy_from_slice(&self.opcode.unwrap_or(0).to_le_bytes());
        record[24..32].copy_from_slice(&self.reply.unwrap_or(0).to_le_bytes());
        Some(record)
    }
}

/// Phase 4 only. The service keeps this receipt for the current request until
/// the next header. Preserve the policy cause before errno translation.
pub fn removal(attempts: usize, result: &Result<Message, filesystem_policy::Error>) -> Option<[u8; 2]> {
    use filesystem_policy::Error;
    let reason = match result {
        Ok(_) => 0,
        Err(Error::WriteLimit) => 1,
        Err(Error::Full) => 2,
        Err(Error::Denied) => 3,
        Err(Error::Backend(_)) => 4,
        Err(Error::WriteFailed(_)) => 5,
        Err(Error::Uncertain) => 6,
        Err(_) => 7,
    };
    Some([u8::try_from(attempts).ok()?, reason])
}

/// D9 version 2 puts the most useful facts in the first six output bytes.
/// The bounded request count uses two bytes. Both full errnos and opcode stay.
pub fn encode_removal(record: &mut [u8; BYTES], receipt: [u8; 2], requests: usize) {
    if let Ok(count) = u16::try_from(requests) {
        record[1] = 2;
        record[4..6].copy_from_slice(&receipt);
        record[6..8].copy_from_slice(&count.to_le_bytes());
    }
}

/// Existing output leaf prints byte zero only for each checked eight-byte write.
/// One attempt per observation; a short/failed write ends the optional output.
/// No waits, retries, additional capacity or change to the failed service result.
pub fn emit(record: &[u8; BYTES], mut output: impl FnMut(&[u8; 8]) -> i64) {
    for byte in record {
        let row = [*byte, 0, 0, 0, 0, 0, 0, 0];
        if output(&row) != 8 {
            break;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn import_removal_preserves_distinct_causes_for_an_identical_wire_errno() {
        use filesystem_policy::Error;
        assert_eq!(removal(80, &Err(Error::WriteLimit)), Some([80, 1]));
        assert_eq!(removal(79, &Err(Error::Full)), Some([79, 2]));
        assert_eq!(removal(79, &Err(Error::Backend(28))), Some([79, 4]));
        assert_eq!(removal(80, &Ok([0; crate::FRAME])), Some([80, 0]));
        assert_eq!(removal(256, &Err(Error::WriteLimit)), None);
        let mut record = [0; BYTES];
        record[1] = 1;
        encode_removal(&mut record, [80, 1], 65536);
        assert_eq!(record[1], 1);
    }
    #[test]
    fn import_diagnostic_distinguishes_previous_reply_and_current_request() {
        let mut observed = Observation::default();
        observed.received(5);
        let mut reply = crate::message(9, 0);
        crate::put(&mut reply, 1, (-13i64) as u64);
        observed.reply(&reply);
        observed.delivered();
        observed.received(17);
        let prior = observed.record(Stop::Receive(-32), 41, [0; 2], false).unwrap();
        assert_eq!(&prior[..4], &[0xd9, 1, 1, 1 | 2 | 8]);
        assert_eq!(u32::from_le_bytes(prior[4..8].try_into().unwrap()), 41);
        assert_eq!(i64::from_le_bytes(prior[8..16].try_into().unwrap()), -32);
        assert_eq!(u64::from_le_bytes(prior[16..24].try_into().unwrap()), 17);
        assert_eq!(i64::from_le_bytes(prior[24..32].try_into().unwrap()), -13);
        observed.reply(&reply);
        let current = observed.record(Stop::ReplyLost(-5), 42, [0; 2], false).unwrap();
        assert_eq!(current[3], 1 | 2 | 4);
        assert_eq!(current[2], 2);
    }
    #[test]
    fn import_diagnostic_is_failure_only_and_preserves_full_numeric_values() {
        let mut observed = Observation::default();
        assert!(observed.record(Stop::Disconnected, 0, [0; 2], true).is_none());
        let closed = observed.record(Stop::Disconnected, 0, [-9, -5], true).unwrap();
        assert_eq!(&closed[..4], &[0xd9, 1, 0, 16]);
        assert_eq!(i64::from_le_bytes(closed[8..16].try_into().unwrap()), -9);
        observed.received(u64::MAX);
        let raw = observed.record(Stop::Receive(i64::MIN), 8192, [0; 2], false).unwrap();
        assert_eq!(i64::from_le_bytes(raw[8..16].try_into().unwrap()), i64::MIN);
        assert_eq!(u64::from_le_bytes(raw[16..24].try_into().unwrap()), u64::MAX);
        #[cfg(target_pointer_width = "64")]
        assert!(observed.record(Stop::Limit, usize::MAX, [0; 2], false).is_none());
    }
    #[test]
    fn import_diagnostic_output_is_bounded_and_never_replayed() {
        let record = [19; BYTES];
        for stop in 0..=BYTES {
            for result in [-11, -5, 0, 4, 9] {
                let mut calls = 0;
                emit(&record, |row| {
                    assert_eq!(*row, [19, 0, 0, 0, 0, 0, 0, 0]);
                    calls += 1;
                    if calls == stop + 1 { result } else { 8 }
                });
                assert_eq!(calls, (stop + 1).min(BYTES));
            }
        }
    }
}
