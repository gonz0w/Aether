// SPDX-License-Identifier: BSD-2-Clause
//! Actual cold bootstrap over typed storage; no persisted/native I/O claim.
use filesystem_bridge::policy::{self as p, Error, Handle, Owner, Rights, Session};
#[path = "home-native-result.rs"]
pub mod result;
use result::*;
#[path = "native-hash.rs"]
mod selected;
use std::{cell::Cell, rc::Rc};
struct Store {
    target: usize,
    fault: u8,
    effects: Rc<Cell<usize>>,
}
const SIZES: [u64; 7] = [
    5,
    3,
    4,
    p::HASH_SCRIPT_BYTES as u64,
    p::HASH_DIRNAME_BYTES as u64,
    p::HASH_SHA256SUM_BYTES as u64,
    6,
];
fn node(id: u64) -> p::Node {
    p::Node::new(
        id,
        id + 10,
        if id == 1 { 3 } else { SIZES[id as usize - 2] },
        if id < 5 {
            p::Kind::Directory
        } else {
            p::Kind::File
        },
    )
}
impl p::Backend for Store {
    fn root(&mut self) -> Result<p::Node, Error> {
        Ok(node(1))
    }
    fn directory(&mut self, at: p::Node) -> Result<p::Node, Error> {
        Ok(at)
    }
    fn lookup(&mut self, at: p::Node, name: &[u8]) -> Result<p::Node, Error> {
        let id = match (at.identity().0, name) {
            (1, b"pkg") => 2,
            (2, b"mk") => 3,
            (2, b"bin") => 4,
            (3, b"verify-metadata.sh") => 5,
            (4, b"dirname") => 6,
            (4, b"sha256sum") => 7,
            (2, b"input") => 8,
            _ => panic!("unexpected name/authority"),
        };
        let mut n = node(id);
        if id as usize - 2 == self.target {
            match self.fault {
                1 => return Err(Error::Backend(2)),
                2 => {
                    n = p::Node::new(
                        id,
                        id + 10,
                        SIZES[id as usize - 2],
                        if n.kind() == p::Kind::File {
                            p::Kind::Directory
                        } else {
                            p::Kind::File
                        },
                    )
                }
                3 => n = p::Node::new(id, id + 10, SIZES[id as usize - 2] + 1, n.kind()),
                4 => n = node(1),
                _ => {}
            }
        }
        Ok(n)
    }
    fn metadata(&mut self, at: p::Node) -> Result<p::Metadata, Error> {
        let mode = match at.identity().0 {
            1..=4 => 0o040700,
            6..=7 => 0o100700,
            _ => 0o100600,
        };
        let mut m = p::Metadata {
            node: filesystem_metadata::Node {
                object: at.identity().0,
                generation: at.identity().1,
                size: if at.identity().0 == 1 {
                    3
                } else {
                    SIZES[at.identity().0 as usize - 2]
                },
                mode,
            },
            parent: match at.identity().0 {
                1 | 2 => 1,
                3 | 4 | 8 => 2,
                5 => 3,
                _ => 4,
            },
            links: match at.identity().0 {
                2 => 4,
                1 | 3 | 4 => 2,
                _ => 1,
            },
            uid: 1000,
            gid: 1000,
            ..p::Metadata::default()
        };
        if at.identity().0 >= 2 && at.identity().0 as usize - 2 == self.target {
            match self.fault {
                5 => m.node.mode ^= 0o100,
                6 => m.uid = 0,
                7 => m.gid = 0,
                8 => m.parent = 999,
                9 => return Err(Error::InvalidMetadata), // Actual C ACL refusal propagates.
                10 => m.links += 1,
                _ => {}
            }
        }
        Ok(m)
    }
    fn read(&mut self, _: p::Node, _: u64, _: &mut [u8]) -> Result<usize, Error> {
        panic!("bootstrap does not read payload")
    }
    fn mutate(
        &mut self,
        _: p::Node,
        _: p::Namespace<'_>,
        _: p::Utc,
    ) -> Result<p::Completion, p::Lost> {
        self.effects.set(self.effects.get() + 1);
        panic!("cold namespace effect")
    }
    fn write(&mut self, _: p::Node, _: u64, _: &[u8], _: p::Utc) -> Result<p::Completion, p::Lost> {
        self.effects.set(self.effects.get() + 1);
        panic!("cold data effect")
    }
}
struct Time;
impl p::Clock for Time {
    fn utc(&mut self) -> Result<p::Utc, Error> {
        panic!("cold mutation clock")
    }
}
#[test]
fn actual_bootstrap_checks_all_seven_roles_with_zero_effects() {
    for target in 0..7 {
        for fault in 0..=10 {
            let effects = Rc::new(Cell::new(0));
            let mut owner = Owner::new(
                Store {
                    target,
                    fault,
                    effects: effects.clone(),
                },
                Time,
                19,
            )
            .unwrap()
            .with_namespace_identity(p::Identity::new(1000, 1000).unwrap());
            let mut out = HomeResult::initial();
            let value = selected::bootstrap(&mut owner, 7, &mut out);
            let accepted = fault == 0;
            assert_eq!(
                value.is_ok(),
                accepted,
                "target={target} fault={fault}: {value:?}"
            );
            assert_eq!(effects.get(), 0);
            assert_eq!(owner.mutation_attempts(), 0);
            assert!(out.mkdir.is_zero() && out.create.is_zero());
            owner.shutdown();
        }
    }
}
