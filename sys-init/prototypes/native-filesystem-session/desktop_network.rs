// SPDX-License-Identifier: BSD-2-Clause
//! Installed private network check. No endpoint remains with the desktop owner.
use super::*;

pub(super) const DRIVER: usize = 7;
pub(super) const PROTOCOL: usize = 8;
pub(super) const CLIENT: usize = 9;
const ENDPOINTS: [[usize; 2]; 3] = [[0, 3], [2, 1], [6, 5]];

fn endpoint(index: usize) -> u64 {
    0xd10c0101 + ((index / 2) << 16) as u64 + (index & 1) as u64
}

fn consume(ends: &mut [u64; 8], role: usize) {
    let [r, w] = ENDPOINTS[role];
    ends[r] = 0;
    ends[w] = 0;
    if role == 1 {
        // Atomic secondary transfer to the protocol worker.
        ends[4] = 0;
        ends[7] = 0;
    }
}

pub(super) fn normal(i: usize, code: i64, kind: u64) -> bool {
    // Kernel terminal receipts encode exit status plus one.
    kind == 1 && code == [46, 43, 42][i - DRIVER]
}

impl<K: Control> Runtime<K> {
    // Forced retirement during settle is safe for serial recovery only.
    // A second epoch is possible only after a successful first handback.
    pub(super) fn network_interrupted(&self) -> bool {
        self.epoch == 1 && self.peers[DRIVER..].iter().any(|p| !p.done)
    }

    pub(super) fn launch_network(&mut self) -> Result<()> {
        if self.epoch != 1 {
            return Ok(());
        }
        let mut ends = [0; 8];
        let launched = self.bind_network(&mut ends);
        let mut clean = true;
        for (j, &end) in ends.iter().enumerate() {
            if end != 0 && !ends[..j].contains(&end) {
                clean &= self.kernel.close(end) == 0;
            }
        }
        check(clean)?;
        launched
    }

    fn bind_network(&mut self, ends: &mut [u64; 8]) -> Result<()> {
        for i in 0..4 {
            let (reader, writer, _) = self.kernel.ctl(0x24000, 0xd001, 1);
            if reader <= 0 {
                return Err(if reader == 0 { -5 } else { reader });
            }
            ends[2 * i] = reader as u64;
            ends[2 * i + 1] = writer;
            check(ends[2 * i] == endpoint(2 * i) && writer == endpoint(2 * i + 1))?;
        }
        for (j, role) in [Role::Driver, Role::Protocol, Role::NetworkClient]
            .into_iter()
            .enumerate()
        {
            self.checkpoint()?;
            let mut args = [0; 512];
            desktop_exec::network_arguments(j, &mut args);
            let grant = desktop_program::stage_visible(&mut self.kernel, role)?;
            let i = DRIVER + j;
            let [r, w] = ENDPOINTS[j];
            let got = self
                .kernel
                .launch_desktop_image(SLOTS[i] as u64, grant, &args, ends[r], ends[w])
                .0;
            if got > 0 {
                consume(ends, j);
                self.peers[i].generation = 1;
            }
            check(self.kernel.desktop_image(0x2300f, grant, &[], 0) == 0)?;
            if got < 0 {
                return Err(got);
            }
            check(got == self.handle(i) as i64)?;
        }
        Ok(())
    }
}

#[test]
fn exact_delegation_and_exit_receipts() {
    let mut ends = core::array::from_fn(endpoint);
    for (j, pair) in [
        (0xd10c0101, 0xd10d0102),
        (0xd10d0101, 0xd10c0102),
        (0xd10f0101, 0xd10e0102),
    ]
    .into_iter()
    .enumerate()
    {
        let [r, w] = ENDPOINTS[j];
        assert_eq!((ends[r], ends[w]), pair);
        consume(&mut ends, j);
        assert_eq!(ends.iter().filter(|&&e| e != 0).count(), [6, 2, 0][j]);
    }
    assert!(normal(DRIVER, 46, 1) && normal(PROTOCOL, 43, 1) && normal(CLIENT, 42, 1));
    assert!(!normal(DRIVER, 43, 1) && !normal(CLIENT, 42, 3));
}
