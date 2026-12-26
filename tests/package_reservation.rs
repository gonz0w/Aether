// SPDX-License-Identifier: BSD-2-Clause
//! One synthetic provider slot. No filesystem, transport or guest access.
use development_space::{Profile, Volume, preflight};

const FLOOR: u64 = 1000;
const OTHER: u64 = 2000;
const EXTRA: u64 = 3000;
const PROFILES: [(Profile, u64); 2] = [(Profile::Fixed, 333141), (Profile::Choices, 352192)];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Unused,
    Candidate,
    Published,
}

// Fixed principal, pool, names and selection per size. The sequence fences late requests.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Charge {
    sequence: u64,
    size: u64,
    phase: Phase,
    written: u64,
    spent: u64,
    attempts: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Disk {
    capacity: u64,
    home_used: u64,
    free: u64,
    attempts: u64,
    sequence: u64,
    held: u64,
    charge: Option<Charge>,
    terminal: bool,
}

struct Gate {
    disk: Disk,
    recovering: bool,
}

impl Gate {
    fn new(free: u64, attempts: u64) -> Self {
        Self {
            disk: Disk {
                capacity: free,
                home_used: 0,
                free,
                attempts,
                sequence: 0,
                held: 0,
                charge: None,
                terminal: true,
            },
            recovering: false,
        }
    }

    fn restart(disk: Disk) -> Self {
        Self {
            disk,
            recovering: true,
        }
    }

    fn next(&self, sequence: u64) -> bool {
        self.disk.terminal
            && self.disk.sequence.checked_add(1) == Some(sequence)
            && self.disk.charge.is_none_or(|c| c.phase == Phase::Unused)
    }

    fn close_absent(&mut self, sequence: u64, fenced: bool) -> bool {
        if !self.recovering || !fenced || !self.next(sequence) {
            return false;
        }
        self.disk.sequence = sequence;
        self.disk.charge = None;
        self.recovering = false;
        true
    }

    fn reserve(&mut self, profile: Profile, sequence: u64) -> bool {
        if self.recovering || !self.next(sequence) {
            return false;
        }
        let d = &mut self.disk;
        let volume = Volume {
            free: d.free,
            floor: FLOOR,
            other: OTHER,
            overhead: EXTRA,
        };
        // Even a confirmed refusal consumes this sequence.
        d.sequence = sequence;
        d.charge = None;
        let Some(plan) = preflight(profile, d.attempts, Some(volume)) else {
            return false;
        };
        d.terminal = false;
        d.held = plan.reserve;
        d.charge = Some(Charge {
            sequence,
            size: plan.bytes,
            phase: Phase::Unused,
            written: 0,
            spent: 0,
            attempts: d.attempts,
        });
        true
    }

    fn home(&mut self, bytes: u64) -> bool {
        let d = &mut self.disk;
        if self.recovering
            || d.attempts >= 96
            || bytes == 0
            || d.free.saturating_sub(FLOOR + OTHER + d.held) < bytes
        {
            return false;
        }
        d.free -= bytes;
        d.home_used += bytes;
        d.attempts += 1;
        if !d.terminal {
            d.charge.as_mut().unwrap().attempts = d.attempts;
        }
        true
    }

    // Atomic model transitions. Create and rename each cost one synthetic byte.
    fn step(&mut self) -> bool {
        let d = &mut self.disk;
        if self.recovering || d.terminal || d.attempts >= 96 {
            return false;
        }
        let mut c = d.charge.unwrap();
        // The original creation preflight still applies after competing writes.
        if c.phase == Phase::Unused && 96 - d.attempts < 90 {
            return false;
        }
        let cost = match c.phase {
            Phase::Unused => {
                c.phase = Phase::Candidate;
                1
            }
            Phase::Candidate if c.written < c.size => {
                let bytes = (c.size - c.written).min(4096);
                c.written += bytes;
                bytes
            }
            Phase::Candidate => {
                c.phase = Phase::Published;
                1
            }
            Phase::Published => return false,
        };
        if cost > d.held || cost > d.free {
            return false;
        }
        d.held -= cost;
        d.free -= cost;
        d.attempts += 1;
        c.attempts = d.attempts;
        c.spent += cost;
        d.charge = Some(c);
        true
    }

    fn settle(&mut self, confirmed: Option<Charge>, drained: bool) -> bool {
        let d = &mut self.disk;
        if !self.recovering || !drained || confirmed.is_none() || confirmed != d.charge {
            return false;
        }
        let c = confirmed.unwrap();
        // The supplied capacity and home allocation represent a fresh provider census.
        if d.free
            .checked_add(d.home_used)
            .and_then(|v| v.checked_add(c.spent))
            != Some(d.capacity)
            || d.free < FLOOR + OTHER
            || c.sequence != d.sequence
            || c.attempts > d.attempts
        {
            return false;
        }
        if !d.terminal {
            if c.attempts != d.attempts || c.spent.checked_add(d.held) != c.size.checked_add(EXTRA)
            {
                return false;
            }
        } else if d.held != 0 {
            return false;
        }
        d.held = 0;
        d.terminal = true;
        self.recovering = false;
        true
    }
}

#[test]
fn competing_writers() {
    for (profile, size) in PROFILES {
        let fit = FLOOR + OTHER + size + EXTRA;
        let mut short = Gate::new(fit, 5);
        assert!(short.home(1));
        assert!(!short.reserve(profile, 1));
        assert_eq!(short.disk.free, fit - 1);
        assert_eq!(short.disk.held, 0);

        let mut gate = Gate::new(fit + 1, 5);
        assert!(gate.reserve(profile, 1));
        assert!(gate.home(1));
        let before = gate.disk;
        assert!(!gate.home(1), "home spent a promised byte");
        assert!(!gate.reserve(profile, 1));
        assert!(!gate.reserve(profile, 2));
        assert_eq!(gate.disk, before);
        assert!(gate.step());
        assert!(!gate.home(1));
        assert_eq!(gate.disk.free, fit - 1);
        assert_eq!(gate.disk.held, size + EXTRA - 1);
    }
}

#[test]
fn recovery_at_every_boundary() {
    for (profile, size) in PROFILES {
        let peak = size + EXTRA;
        let fit = FLOOR + OTHER + peak;
        let mut live = Gate::new(fit, 6);
        assert!(live.reserve(profile, 1));
        let writes = size.div_ceil(4096);
        // Prefix zero loses the reserve reply. Adjacent prefixes bracket each effect.
        for count in 0..=writes + 2 {
            let written = (4096 * count.saturating_sub(1)).min(size);
            let phase = match count {
                0 => Phase::Unused,
                n if n == writes + 2 => Phase::Published,
                _ => Phase::Candidate,
            };
            let spent = written + u64::from(count > 0) + u64::from(phase == Phase::Published);
            let expected = Charge {
                sequence: 1,
                size,
                phase,
                written,
                spent,
                attempts: 6 + count,
            };
            let saved = live.disk;
            assert_eq!(saved.free, fit - spent);
            assert_eq!(saved.held, peak - spent);
            assert_eq!(saved.free, FLOOR + OTHER + saved.held);
            assert!(!live.home(1));
            let mut restart = Gate::restart(saved);
            assert!(!restart.step());
            assert!(!restart.home(1));
            assert!(!restart.reserve(profile, 2));
            assert!(!restart.settle(None, true));
            assert!(!restart.settle(Some(expected), false));
            assert!(!restart.settle(
                Some(Charge {
                    sequence: 0,
                    ..expected
                }),
                true
            ));
            assert!(!restart.settle(
                Some(Charge {
                    spent: spent + 1,
                    ..expected
                }),
                true
            ));
            assert_eq!(restart.disk, saved);
            assert!(restart.settle(Some(expected), true));
            let receipt = restart.disk;
            assert_eq!(receipt.attempts, 6 + count);
            assert_eq!(receipt.held, 0);
            assert_eq!(receipt.free, fit - spent, "retained bytes refunded");
            assert_eq!(receipt.charge, Some(expected));
            let mut lost_reply = Gate::restart(receipt);
            assert!(lost_reply.settle(Some(expected), true));
            assert_eq!(lost_reply.disk, receipt);
            assert!(!lost_reply.reserve(profile, 1));
            if phase != Phase::Unused {
                assert!(!lost_reply.reserve(profile, 2));
            }
            assert!(lost_reply.home(peak - spent));
            assert!(!lost_reply.home(1));
            assert_eq!(lost_reply.disk.free, FLOOR + OTHER);
            if count < writes + 2 {
                assert!(live.step());
            }
        }
        assert!(!live.step());
    }
}

#[test]
fn late_reserve_and_exhaustion() {
    for (profile, size) in PROFILES {
        let mut gate = Gate::new(size + EXTRA + FLOOR + OTHER, 7);
        assert!(!gate.reserve(profile, 1));
        let mut lost = Gate::restart(Gate::new(u64::MAX, 0).disk);
        assert!(!lost.reserve(profile, 1));
        assert!(!lost.close_absent(1, false));
        assert!(!lost.close_absent(2, true));
        assert!(lost.close_absent(1, true));
        assert!(!lost.reserve(profile, 1));
        assert!(lost.reserve(profile, 2));
        assert!(!lost.close_absent(2, true));
        for _ in 0..96 {
            assert!(lost.home(1));
        }
        let before = lost.disk;
        assert!(!lost.step());
        assert!(!lost.home(1));
        assert_eq!(lost.disk, before);
    }
}

#[test]
fn dirty_write_requires_current_accounting() {
    for (profile, size) in PROFILES {
        let fit = FLOOR + OTHER + size + EXTRA;
        let mut gate = Gate::new(fit + 10, 0);
        assert!(gate.reserve(profile, 1));
        assert!(gate.step());
        let before = gate.disk;
        // An allocation committed but the write reply never arrived.
        assert!(gate.step());
        let dirty = gate.disk;
        let mut restart = Gate::restart(dirty);
        assert!(!restart.settle(before.charge, true));
        assert!(!restart.close_absent(1, true));
        assert!(!restart.home(1)); // Even unpromised capacity is fenced.
        assert_eq!(restart.disk, dirty);
        let mut stale = Gate::restart(before);
        assert!(!stale.settle(dirty.charge, true));
        let mut torn = Gate::restart(Disk {
            held: before.held,
            ..dirty
        });
        assert!(!torn.settle(dirty.charge, true));
        let mut wrong_free = Gate::restart(Disk {
            free: before.free,
            ..dirty
        });
        assert!(!wrong_free.settle(dirty.charge, true));
        let proof = Charge {
            sequence: 1,
            size,
            phase: Phase::Candidate,
            written: 4096,
            spent: 4097,
            attempts: 2,
        };
        assert!(restart.settle(Some(proof), true));
        assert_eq!(restart.disk.free, fit + 10 - 4097);
        assert!(!restart.reserve(profile, 2));
        assert!(restart.home(10));
        let mut replay = Gate::restart(restart.disk);
        assert!(replay.settle(Some(proof), true));
        assert_eq!(replay.disk, restart.disk);
    }
}

#[test]
fn home_can_exhaust_creation_headroom() {
    for (profile, size) in PROFILES {
        let mut gate = Gate::new(FLOOR + OTHER + size + EXTRA + 1, 6);
        assert!(gate.reserve(profile, 1));
        assert!(gate.home(1));
        let saved = gate.disk;
        assert!(!gate.step());
        assert_eq!(gate.disk, saved);
        let mut restart = Gate::restart(saved);
        assert!(restart.settle(saved.charge, true));
        assert_eq!(restart.disk.attempts, 7);
        assert!(!restart.reserve(profile, 2));
    }
}

mod make_measurement;
