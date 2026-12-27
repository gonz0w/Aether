// SPDX-License-Identifier: BSD-2-Clause
//! Trusted Set-1 keyboard filtering before the X input ring.

#[derive(Default)]
pub struct Escape {
    held: u8,
    pending: [u32; 3],
    pending_len: usize,
    extended: bool,
    pub requested: bool,
    sent: bool,
}

pub struct Batch {
    pub bytes: [u32; 5],
    pub count: usize,
}

impl Batch {
    fn push(&mut self, raw: u32) {
        self.bytes[self.count] = raw;
        self.count += 1;
    }
}

impl Escape {
    pub fn take_request(&mut self) -> bool {
        if !self.requested || self.sent {
            return false;
        }
        self.sent = true;
        true
    }
    fn flush(&mut self, batch: &mut Batch) {
        for &raw in &self.pending[..self.pending_len] {
            batch.push(raw);
        }
        self.pending_len = 0;
    }

    /// Keyboard ordering is preserved. Mouse bytes can pass a deferred E0.
    /// Once rescue is requested all later input belongs to retiring this seat.
    pub fn filter(&mut self, raw: u32) -> Batch {
        let mut batch = Batch {
            bytes: [0; 5],
            count: 0,
        };
        if self.requested {
            return batch;
        }
        if raw >= 0x200 {
            self.flush(&mut batch);
            batch.push(raw);
            return batch;
        }
        let code = raw & 0xff;
        if code == 0xe0 && !self.extended {
            self.extended = true;
            return batch;
        }
        let extended = core::mem::take(&mut self.extended);
        if code & 0x7f == 0x1d {
            let bit = if extended { 2 } else { 1 };
            if code & 0x80 == 0 {
                // Repeated control makes have no new transition. Keeping them
                // private permits rescue even with a full client input ring.
                if self.held & bit == 0 {
                    self.held |= bit;
                    if extended {
                        self.pending[self.pending_len] = 0x1e0;
                        self.pending_len += 1;
                    }
                    self.pending[self.pending_len] = raw;
                    self.pending_len += 1;
                }
                return batch;
            }
            self.held &= !bit;
        } else if code == 0x1b && !extended && self.held != 0 {
            self.requested = true;
            self.pending_len = 0;
            return batch;
        }
        self.flush(&mut batch);
        if extended {
            batch.push(0x1e0);
        }
        batch.push(raw);
        batch
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn feed(input: &[u32]) -> (Escape, std::vec::Vec<u32>) {
        let mut filter = Escape::default();
        let mut out = std::vec::Vec::new();
        for &raw in input {
            let batch = filter.filter(raw);
            out.extend_from_slice(&batch.bytes[..batch.count]);
        }
        (filter, out)
    }

    #[test]
    fn chord_and_all_its_release_bytes_are_consumed_for_either_control() {
        for input in [
            &[0x11d, 0x11b, 0x19b, 0x19d, 0x11e][..],
            &[0x11d, 0x11d, 0x11d, 0x11b, 0x19b, 0x19d][..],
            &[0x1e0, 0x11d, 0x11b, 0x19b, 0x1e0, 0x19d][..],
            &[0x11d, 0x1e0, 0x11d, 0x11b, 0x19d][..],
            &[0x1e0, 0x11d, 0x11d, 0x11b, 0x19d][..],
        ] {
            let (mut filter, output) = feed(input);
            assert!(filter.requested);
            assert!(filter.take_request());
            assert!(!filter.take_request());
            assert!(output.is_empty());
        }
    }

    #[test]
    fn ordinary_control_bracket_mouse_and_extended_keys_keep_their_streams() {
        for input in [
            &[0x11d, 0x12e, 0x1ae, 0x19d][..],
            &[0x1e0, 0x11d, 0x12e, 0x1ae, 0x1e0, 0x19d][..],
            &[0x11b, 0x19b, 0x1e0, 0x14d, 0x1e0, 0x1cd][..],
            &[0x11d, 0x209, 0x201, 0x200, 0x12e, 0x19d][..],
        ] {
            let (filter, output) = feed(input);
            assert!(!filter.requested);
            assert_eq!(output, input);
        }
        let (filter, output) = feed(&[0x1e0, 0x209, 0x11d, 0x11b]);
        assert!(filter.requested);
        assert_eq!(output, [0x209]);
    }

    #[test]
    fn released_control_cannot_trigger_and_a_new_seat_has_no_held_state() {
        let (filter, output) = feed(&[0x11d, 0x19d, 0x11b, 0x19b]);
        assert!(!filter.requested);
        assert_eq!(output, [0x11d, 0x19d, 0x11b, 0x19b]);
        let (filter, output) = feed(&[0x11b, 0x19b]);
        assert!(!filter.requested);
        assert_eq!(output, [0x11b, 0x19b]);
    }
}
