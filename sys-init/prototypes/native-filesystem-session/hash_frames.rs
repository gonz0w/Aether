// SPDX-License-Identifier: BSD-2-Clause
//! Hash-only010 snapshots. Actual process/channel/role authentication is external.
use crate::hash_process::Role;
use abi29_dispatch_core::startup::Identity;
use fd_startup::{Binding, Plan, Source};
pub const STARTUP: usize = 336;
pub const FORK: usize = 368;
pub const EXEC: usize = if cfg!(native_package_mawk) { 800 } else { 672 };
pub const EXEC_MAGIC: &[u8; 8] = if cfg!(native_package_mawk) {
    b"AEZEX002"
} else {
    b"AEZEX001"
};
#[derive(Clone, Copy)]
pub struct Expected {
    pub identity: Identity,
    pub parent: u32,
    pub generation: u64,
    pub role: Role,
}
fn w(raw: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn q(raw: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(raw[at..at + 8].try_into().unwrap())
}
fn p(raw: &mut [u8], at: usize, value: u32) {
    raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
}
fn valid_parent(pid: u32) -> bool {
    if pid == 9 {
        return true;
    }
    let suffix = pid.saturating_sub(1);
    (2..=4).contains(&(suffix % 7)) && (1..=15).contains(&(suffix / 7))
}
pub fn snapshot(raw: &[u8], expected: Expected) -> Result<Plan, i64> {
    let id = expected.identity;
    if raw.len() != STARTUP
        || Identity::admitted(id.slot, id.epoch, id.handle).map_err(i64::from)? != id
        || expected.generation == 0
        || &raw[..8] != b"AEFDB010"
        || w(raw, 8) != 1
        || w(raw, 12) != 336
        || &raw[16..24] != b"AEFSH002"
        || w(raw, 24) != 29
        || w(raw, 28) != 7
        || w(raw, 32) != id.slot
        || w(raw, 36) != id.epoch
        || w(raw, 40) != expected.parent
        || w(raw, 44) != 1
        || &raw[48..56] != b"AEFDT010"
        || q(raw, 56) != expected.generation
        || q(raw, 64) != 16
        || raw[72..112].iter().any(|b| *b != 0)
        || w(raw, 296)
            != if expected.role == Role::Shell {
                0x76050001
            } else {
                0
            }
        || w(raw, 300) != 0
        || [304, 308, 312, 316].iter().any(|at| w(raw, *at) != 1000)
        || w(raw, 320) != if expected.role == Role::Shell { 1 } else { 2 }
        || raw[324..].iter().any(|b| *b != 0)
        || if id.slot == 1 {
            expected.parent != 7 || id.epoch != 1 || expected.role != Role::Shell
        } else {
            !valid_parent(expected.parent) || expected.parent == id.pid
        }
    {
        return Err(-22);
    }
    let mut bindings = [Binding::default(); 16];
    let mut sources = [Source::default(); 7];
    let mut used = [false; 7];
    let mut files = 0u16;
    for (index, b) in raw[112..176].chunks_exact(4).enumerate() {
        if b[2] > 1 || b[3] != 0 {
            return Err(-22);
        }
        match b[0] {
            0 if b[1..] == [0; 3] => (),
            2 if (3..=6).contains(&b[1]) => used[b[1] as usize] = true,
            3 if (3..=15).contains(&b[1]) => {
                let bit = 1 << b[1];
                if files & bit != 0 {
                    return Err(-9);
                }
                files |= bit;
            }
            4 if b[1] <= 2 => used[b[1] as usize] = true,
            6 if (1..=3).contains(&b[1]) => (),
            _ => return Err(-22),
        }
        bindings[index] = Binding {
            kind: b[0],
            selector: b[1],
            cloexec: b[2],
        };
    }
    let history = [w(raw, 288), w(raw, 292)];
    if history.iter().any(|v| *v > 9) {
        return Err(-22);
    }
    for index in 0..7 {
        let at = 176 + index * 16;
        let s = Source {
            reference: w(raw, at),
            selector: w(raw, at + 4),
            rights: w(raw, at + 8),
            bound: w(raw, at + 12),
        };
        if !used[index] {
            if s != Source::default() {
                return Err(-9);
            }
            continue;
        }
        let reference = if index < 3 {
            0x7a000001 | (index as u32) << 16
        } else {
            let g = history[(index - 3) / 2];
            if g == 0 {
                return Err(-9);
            }
            0x79000000 | (((index - 3) / 2) as u32) << 16 | g << 8 | ((index - 3) % 2 + 1) as u32
        };
        if s.reference != reference
            || s.selector != index as u32
            || s.rights != if matches!(index, 0 | 3 | 5) { 1 } else { 2 }
            || s.bound != 16
        {
            return Err(-9);
        }
        sources[index] = s;
    }
    Ok(Plan {
        identity: id,
        shell: 1,
        parent: expected.parent,
        generation: expected.generation,
        bindings,
        sources,
        history,
    })
}
pub fn rebind(raw: &mut [u8; 336], expected: Expected) {
    raw[..16].fill(0);
    raw[..8].copy_from_slice(b"AEFDB010");
    p(raw, 8, 1);
    p(raw, 12, 336);
    raw[16..48].fill(0);
    raw[16..24].copy_from_slice(b"AEFSH002");
    p(raw, 24, 29);
    p(raw, 28, 7);
    p(raw, 32, expected.identity.slot);
    p(raw, 36, expected.identity.epoch);
    p(raw, 40, expected.parent);
    p(raw, 44, 1);
    raw[48..56].copy_from_slice(b"AEFDT010");
    raw[56..64].copy_from_slice(&expected.generation.to_le_bytes());
    raw[64..72].copy_from_slice(&16u64.to_le_bytes());
    p(
        raw,
        296,
        if expected.role == Role::Shell {
            0x76050001
        } else {
            0
        },
    );
    p(raw, 300, 0);
    for at in [304, 308, 312, 316] {
        p(raw, at, 1000);
    }
    p(raw, 320, if expected.role == Role::Shell { 1 } else { 2 });
    raw[324..].fill(0);
}
pub fn encode(plan: &Plan, role: Role, raw: &mut [u8; 336]) -> Result<(), i64> {
    raw.fill(0);
    rebind(
        raw,
        Expected {
            identity: plan.identity,
            parent: plan.parent,
            generation: plan.generation,
            role,
        },
    );
    for (index, b) in plan.bindings.iter().enumerate() {
        raw[112 + index * 4..116 + index * 4].copy_from_slice(&[b.kind, b.selector, b.cloexec, 0]);
    }
    for (index, s) in plan.sources.iter().enumerate() {
        for (field, value) in [s.reference, s.selector, s.rights, s.bound]
            .iter()
            .enumerate()
        {
            p(raw, 176 + index * 16 + field * 4, *value);
        }
    }
    p(raw, 288, plan.history[0]);
    p(raw, 292, plan.history[1]);
    snapshot(
        raw,
        Expected {
            identity: plan.identity,
            parent: plan.parent,
            generation: plan.generation,
            role,
        },
    )?;
    Ok(())
}
pub fn request(raw: &[u8], magic: &[u8; 8], expected: Expected) -> Result<(Plan, u64), i64> {
    let length = if magic == b"AEZFK001" {
        FORK
    } else if magic == EXEC_MAGIC {
        EXEC
    } else {
        return Err(-22);
    };
    if raw.len() != length
        || &raw[..8] != magic
        || w(raw, 8) != 1
        || w(raw, 12) != length as u32
        || q(raw, 16) == 0
        || q(raw, 16) == u64::MAX
        || q(raw, 24) != 0
        || expected.role != Role::Shell
    {
        return Err(-22);
    }
    if length == EXEC && expected.identity.slot == 1 {
        return Err(-13);
    }
    Ok((snapshot(&raw[32..368], expected)?, q(raw, 16)))
}
pub fn receipt(magic: &[u8; 8], sequence: u64, value: i64) -> Result<[u8; 32], i64> {
    if !matches!(magic, b"AEZFR001" | b"AEZFC001" | b"AEZER001")
        || sequence == 0
        || sequence == u64::MAX
    {
        return Err(-22);
    }
    let mut out = [0; 32];
    out[..8].copy_from_slice(magic);
    if !valid_receipt(magic, value) {
        return Err(-22);
    }
    out[8..16].copy_from_slice(&sequence.to_le_bytes());
    out[16..24].copy_from_slice(&value.to_le_bytes());
    Ok(out)
}
pub fn decode_receipt(raw: &[u8; 32], magic: &[u8; 8], sequence: u64) -> Result<i64, i64> {
    let value = q(raw, 16) as i64;
    if sequence == 0
        || sequence == u64::MAX
        || &raw[..8] != magic
        || q(raw, 8) != sequence
        || q(raw, 24) != 0
        || !valid_receipt(magic, value)
    {
        return Err(-22);
    }
    Ok(value)
}
fn valid_receipt(magic: &[u8; 8], value: i64) -> bool {
    let pid = value as u32;
    let suffix = pid.saturating_sub(1);
    let child = value > 0
        && value <= 110
        && (2..=4).contains(&(suffix % 7))
        && (1..=15).contains(&(suffix / 7));
    let error = (-4095..=-1).contains(&value);
    match magic {
        b"AEZFR001" => child || error,
        b"AEZFC001" => child,
        b"AEZER001" => error,
        _ => false,
    }
}
