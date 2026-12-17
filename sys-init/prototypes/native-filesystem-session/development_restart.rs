// SPDX-License-Identifier: BSD-2-Clause
//! Opt-in, post-session filesystem replacement. No client survives this boundary.
#[cfg(native_engine_restart)]
use super::*;

#[derive(Default)]
struct Restarts {
    used: u8,
}

impl Restarts {
    // Check exhaustion before touching the running service. A pending stale
    // query leaves the old engine recorded, even after kernel reclamation.
    fn request(&mut self, engine: u64, files_live: bool) -> Result<i64, i64> {
        if self.used >= 2 {
            return Err(-28);
        }
        if engine != 0 || files_live {
            return Err(-16);
        }
        self.used += 1;
        Ok(i64::from(self.used) + 1)
    }
}

#[cfg(native_engine_restart)]
impl<K: AppControl> Runtime<K> {
    pub(super) fn exercise_restarts(&mut self) -> Result<(), i64> {
        if self.root_status != Some(0)
            || self.tree.counts()? != (0, 0)
            || (1..PEER_COUNT).any(|i| self.tree.at(i).is_some())
            || self.tty.as_ref().and_then(|t| t.3.cleanup_result()) != Some(0)
        {
            return Err(-16);
        }
        let mut budget = Restarts::default();
        let mut marker = *core::hint::black_box(b"AETHER FS RESTART v=1\n");
        self.emit(&mut marker)?;
        for expected in [2, 3] {
            self.reclaim_engine()?;
            if expected == 2 {
                // Withhold the last observation for one refusal with credit left.
                if budget.request(self.engine, self.files_live) != Err(-16) || budget.used != 0 {
                    return Err(-5);
                }
                self.emit(&mut { *b"FS DENY used=0 cleanup=unknown started=0\n" })?;
            }
            self.confirm_retired()?;
            let generation = budget.request(self.engine, self.files_live)?;
            if generation != expected {
                return Err(-5);
            }
            // Connect and validate both greetings. No new root process or
            // executable cache is installed in these service-only generations.
            self.connect_engine(generation)?;
            development::admit_shell(self.ctl(0x20001, self.engine, 0)?)?;
            self.phase = RunPhase::Finish;
            if generation == 2 {
                self.emit(&mut { *b"FS START used=1 cleanup=ok generation=2\n" })?;
            } else {
                self.emit(&mut { *b"FS START used=2 cleanup=ok generation=3\n" })?;
            }
        }
        if budget.request(self.engine, self.files_live) != Err(-28) {
            return Err(-5);
        }
        development::admit_shell(self.ctl(0x20001, self.engine, 0)?)?;
        self.emit(&mut { *b"FS DENY used=2 cleanup=live started=0\n" })
    }
}

#[test]
fn development_restart_uses_two_confirmed_retirements_only() {
    let mut budget = Restarts::default();
    for generation in [2, 3] {
        assert_eq!(budget.request(0xb0000101, false), Err(-16));
        assert_eq!(budget.request(0, true), Err(-16));
        assert_eq!(budget.request(0, false), Ok(generation));
    }
    assert_eq!(budget.request(0xb0000301, true), Err(-28));
    assert_eq!(budget.request(0, false), Err(-28));
    assert_eq!(budget.used, 2);
}
