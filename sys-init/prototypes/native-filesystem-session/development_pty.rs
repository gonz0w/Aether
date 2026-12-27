// SPDX-License-Identifier: BSD-2-Clause
//! Bounded graphical PTY output shared by the two-window and workstation owners.
// The master is the isolated XCB client. Only this owner holds the slave.
// TTY discipline and foreground-group authority stay in Terminal and Console.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Pty {
    pub(crate) attached: bool,
    pub(crate) size: u32,
    #[cfg(fs_visible_roles)]
    pub(crate) traced: bool,
    pub(crate) output: [u8; 128],
    pub(crate) len: usize,
}
impl Pty {
    pub(crate) const NEW: Self = Self {
        attached: false,
        size: 0,
        #[cfg(fs_visible_roles)]
        traced: false,
        output: [0; 128],
        len: 0,
    };
    pub(crate) fn attach(&mut self, size: u64) -> Result<(), i64> {
        if self.attached || !Self::valid_size(size) {
            return Err(-22);
        }
        *self = Self::NEW;
        self.attached = true;
        self.size = size as u32;
        Ok(())
    }
    pub(crate) fn valid_size(size: u64) -> bool {
        size >> 32 == 0 && (1..=120).contains(&(size & 65535)) && (1..=50).contains(&(size >> 16))
    }
    pub(crate) fn write(&mut self, input: &[u8]) -> i64 {
        if !self.attached {
            return -32;
        }
        let n = input.len().min(self.output.len() - self.len);
        if n == 0 && !input.is_empty() {
            return -11;
        }
        self.output[self.len..self.len + n].copy_from_slice(&input[..n]);
        self.len += n;
        n as i64
    }
    pub(crate) fn packet(&self, refuse: bool) -> (u64, usize) {
        let n = self.len.min(7);
        let mut packet = (n as u64) << 56 | (u64::from(refuse) << 59);
        for i in 0..n {
            packet |= (self.output[i] as u64) << (8 * i);
        }
        (packet, n)
    }
    pub(crate) fn accepted(&mut self, n: usize) {
        self.output.copy_within(n..self.len, 0);
        self.len -= n;
        self.output[self.len..].fill(0);
    }
}
