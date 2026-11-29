// SPDX-License-Identifier: BSD-2-Clause
//! Exercise the actual Owner, file client and digest against a framed disk fixture.
extern crate std;
use super::*;
use self::std::string::ToString;
use filesystem_service::Message;
use std::{
    boxed::Box, cell::RefCell, collections::VecDeque, fs, path::PathBuf, rc::Rc, vec, vec::Vec,
};

struct Disk {
    members: Vec<Vec<u8>>,
    tokens: Vec<u8>,
    replies: VecDeque<Message>,
    lookup: Option<u8>,
    requests: usize,
    unexpected: bool,
    corrupt: bool,
}
#[derive(Clone)]
struct Wire(Rc<RefCell<Disk>>);
fn reply() -> Message {
    let mut r = [0; 64];
    r[..8].copy_from_slice(filesystem_service::MAGIC);
    put(&mut r, 2, 1);
    r
}
impl Disk {
    fn entry(&mut self, node: u8) {
        self.tokens.push(node);
        let mut r = reply();
        put(&mut r, 3, self.tokens.len() as u64);
        put(&mut r, 4, if node < FILES_START { 1 } else { 2 });
        if node >= FILES_START {
            put(
                &mut r,
                5,
                self.members[(node - FILES_START) as usize].len() as u64,
            );
        }
        self.replies.push_back(r);
    }
    fn body(&mut self, data: &[u8]) {
        let mut r = reply();
        put(&mut r, 5, data.len() as u64);
        self.replies.push_back(r);
        for chunk in data.chunks(64) {
            let mut b = [0; 64];
            b[..chunk.len()].copy_from_slice(chunk);
            self.replies.push_back(b);
        }
    }
    fn request(&mut self, r: &Message) {
        if let Some(dir) = self.lookup.take() {
            let name = &r[..r.iter().position(|b| *b == 0).unwrap()];
            let node = DIRS
                .iter()
                .enumerate()
                .skip(1)
                .find(|(_, p)| p.0 == dir && p.1 == name)
                .map(|(i, _)| i as u8)
                .or_else(|| {
                    MEMBERS
                        .iter()
                        .position(|p| p.0 == dir && p.1 == name)
                        .map(|i| i as u8 + FILES_START)
                });
            if let Some(node) = node {
                self.entry(node);
            } else {
                let mut e = reply();
                put(&mut e, 1, (-2i64) as u64);
                self.replies.push_back(e);
            }
            return;
        }
        self.requests += 1;
        let op = word(r, 1);
        if op == 4 {
            self.replies.push_back(reply());
            return;
        }
        let n = self.tokens[word(r, 3) as usize - 1];
        match op {
            1 => self.lookup = Some(n),
            2 => {
                let data = &self.members[(n - FILES_START) as usize];
                let at = word(r, 4) as usize;
                let end = (at + word(r, 5) as usize).min(data.len());
                let mut data = data[at..end].to_vec();
                if self.corrupt && n == FILES_START && !data.is_empty() {
                    data[0] ^= 1;
                }
                self.body(&data);
            }
            3 => self.replies.push_back(reply()),
            12 => {
                let mut m = [0; 112];
                let dir = n < FILES_START;
                put(
                    &mut m,
                    1,
                    if dir {
                        0o40700
                    } else if n == FILES_START || n == FILES_START + 4 {
                        0o100700
                    } else {
                        0o100600
                    },
                );
                if !dir {
                    put(
                        &mut m,
                        0,
                        self.members[(n - FILES_START) as usize].len() as u64,
                    );
                }
                put(&mut m, 2, if dir { 2 } else { 1 });
                put(&mut m, 3, 1000);
                put(&mut m, 4, 1000);
                self.body(&m);
            }
            14 => {
                let mut p = DIR_PATHS[n as usize].to_vec();
                p.push(0);
                self.body(&p);
            }
            15 => {
                let mut names: Vec<(&[u8], u8)> = if n == STATE {
                    vec![(b"world", 8), (b"packages", 4)]
                } else {
                    vec![(b"bytecount.tsv", 8)]
                };
                if self.unexpected {
                    names.push((b".old", 8));
                }
                let mut b = vec![0; 8];
                b[0] = names.len() as u8;
                for (name, ty) in names {
                    b.extend_from_slice(&(name.len() as u16).to_le_bytes());
                    b.extend([ty, 0]);
                    b.extend(name);
                }
                self.body(&b);
            }
            _ => panic!("unexpected file service opcode {op}"),
        }
    }
}
impl Channel for Wire {
    fn send(&mut self, m: &Message) -> Result<(), i64> {
        self.0.borrow_mut().request(m);
        Ok(())
    }
    fn receive(&mut self, m: &mut Message) -> Result<(), i64> {
        *m = self.0.borrow_mut().replies.pop_front().unwrap();
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        [0, 0]
    }
}
fn buffer(n: usize) -> &'static mut [u8] {
    Box::leak(vec![0; n].into_boxed_slice())
}

fn exercise(changed: bool, extra: bool) -> Result<usize, Error> {
    let input = PathBuf::from(std::env::var_os("AETHER_QUERY_TEST_DATA").unwrap());
    let p = Payload::parse(
        Box::leak(fs::read(input.join("cold")).unwrap().into_boxed_slice()),
        3,
    )
    .unwrap();
    let members: Vec<_> = (1usize..=10)
        .map(|i| fs::read(input.join(i.to_string())).unwrap())
        .collect();
    let caches = Caches {
        awk: buffer(members[0].len()),
        toybox: buffer(members[4].len()),
        records: buffer(
            members
                .iter()
                .enumerate()
                .filter(|(i, _)| !matches!(*i, 0 | 4))
                .map(|(_, v)| v.len())
                .sum(),
        ),
    };
    let mut d = Disk {
        members,
        tokens: vec![],
        replies: VecDeque::new(),
        lookup: None,
        requests: 0,
        unexpected: extra,
        corrupt: changed,
    };
    d.entry(ROOT);
    d.entry(PKG);
    let disk = Rc::new(RefCell::new(d));
    let mut storage = Box::new(MaybeUninit::uninit());
    let mut work = [0; 4096];
    let files = Files::connect_in_place(&mut storage, Wire(disk.clone()), 1, p).unwrap();
    files.cold(&mut work, caches)?;
    let source = &mut files.descriptions.source;
    let name = b"/tmp/pkg-mgr-state.abcdef";
    source.mkdir(PM, name, 0o700).unwrap();
    assert_eq!(source.mkdir(PM, name, 0o700), Err(-17));
    let h = source.open(PRIVATE, b"database", 2 | 4 | 8, 0o600).unwrap();
    assert_eq!(source.write(h, 0, b"one").unwrap(), 3);
    let append = source.open(PRIVATE, b"database", 2 | 32, 0).unwrap();
    assert_eq!(source.write(append, 0, b"two").unwrap(), 6);
    let reader = source.open(PRIVATE, b"database", 1, 0).unwrap();
    assert_eq!(source.read(reader, 0, 8, &mut work)?, 6);
    assert_eq!(&work[..6], b"onetwo");
    assert_eq!(source.unlink(TMP, b"pkg-mgr-state.abcdef", true), Err(-39));
    assert!(source.open(STATE, b"world", 2, 0).is_err());
    let (bytes, _) = source.getdents(PRIVATE, 0, &mut work).unwrap();
    assert!(work[..bytes].windows(9).any(|s| s == b"database\0"));
    source.unlink(PRIVATE, b"database", false).unwrap();
    source.unlink(TMP, b"pkg-mgr-state.abcdef", true).unwrap();
    files.shutdown(|_| Ok(()))?;
    let count = disk.borrow().requests;
    Ok(count)
}
#[test]
fn verify_disk_bytes_actual_directory_entries_and_disposable_scratch() {
    let n = exercise(false, false).unwrap();
    assert!(n <= 256);
    std::println!("complete immutable cold fixture: {n} namespace requests");
    assert!(matches!(exercise(true, false), Err(Error::Protocol)));
    assert!(matches!(
        exercise(false, true),
        Err(Error::Protocol | Error::Invalid)
    ));
}
