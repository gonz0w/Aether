// SPDX-License-Identifier: BSD-2-Clause
#![allow(dead_code)]
#[path = "hash_frames.rs"]
mod frames;
#[path = "hash_process.rs"]
mod hash_process;
use abi29_dispatch_core::startup::Identity;
use fd_startup::{Binding, Plan, Source};
use hash_process::Role;
fn plan(slot: u32, parent: u32, map: u64) -> Plan {
    let mut p = Plan {
        identity: Identity::admitted(slot, 1, 0xb0000100 | u64::from(slot + 1)).unwrap(),
        shell: 1,
        parent,
        generation: map,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); 7],
        history: [0; 2],
    };
    p.bindings[0] = Binding {
        kind: 6,
        selector: 1,
        cloexec: 0,
    };
    for i in 1..=2 {
        p.bindings[i] = Binding {
            kind: 4,
            selector: i as u8,
            cloexec: 0,
        };
        p.sources[i] = Source {
            reference: 0x7a000001 | ((i as u32) << 16),
            selector: i as u32,
            rights: 2,
            bound: 16,
        };
    }
    p
}
fn expected(p: &Plan, role: Role) -> frames::Expected {
    frames::Expected {
        identity: p.identity,
        parent: p.parent,
        generation: p.generation,
        role,
    }
}
#[test]
fn exact_nested_snapshots_separate_kernel_generation_and_map_epoch() {
    let mut raw = [0; 336];
    for p in [
        plan(1, 7, 1),
        plan(2, 9, 12),
        plan(3, 10, 13),
        plan(4, 11, 14),
    ] {
        frames::encode(&p, Role::Shell, &mut raw).unwrap();
        assert_eq!(
            frames::snapshot(&raw, expected(&p, Role::Shell))
                .unwrap()
                .identity,
            p.identity
        );
        let mut wrong = expected(&p, Role::Shell);
        wrong.identity = Identity::admitted(p.identity.slot, 2, p.identity.handle + 0x100).unwrap();
        assert!(frames::snapshot(&raw, wrong).is_err());
        let mut wrong = expected(&p, Role::Shell);
        wrong.parent += 1;
        assert!(frames::snapshot(&raw, wrong).is_err());
    }
    let p = plan(3, 10, 14);
    frames::encode(&p, Role::Tool, &mut raw).unwrap();
    assert_eq!(&raw[296..304], &[0; 8]);
    raw[296..300].copy_from_slice(&0x76050001u32.to_le_bytes());
    assert!(frames::snapshot(&raw, expected(&p, Role::Tool)).is_err());
}
#[test]
fn receipts_match_actual_c_codec_layout_and_closed_values() {
    for (magic, value) in [(b"AEZFR001", 110), (b"AEZFC001", 11), (b"AEZER001", -13)] {
        let receipt = frames::receipt(magic, 41, value).unwrap();
        let mut actual_c = [0; 32];
        actual_c[..8].copy_from_slice(magic);
        actual_c[8..16].copy_from_slice(&41u64.to_le_bytes());
        actual_c[16..24].copy_from_slice(&value.to_le_bytes());
        assert_eq!(receipt, actual_c);
        assert_eq!(frames::decode_receipt(&receipt, magic, 41), Ok(value));
        let mut corrupt = receipt;
        corrupt[24] = 1;
        assert!(frames::decode_receipt(&corrupt, magic, 41).is_err());
        assert!(frames::decode_receipt(&receipt, magic, 42).is_err());
        let mut zero = receipt;
        zero[8..16].fill(0);
        assert!(frames::decode_receipt(&zero, magic, 0).is_err());
    }
    assert!(frames::receipt(b"AEZFC001", 1, -13).is_err());
    assert!(frames::receipt(b"AEZER001", 1, 11).is_err());
    assert!(frames::receipt(b"AEZFR001", 1, 13).is_err());
}
