// SPDX-License-Identifier: BSD-2-Clause
//! Exercise the real installed provision and launch path with native leaves doubled.
use super::*;
use af07_transport::Kernel;
use std::{boxed::Box, cell::RefCell, rc::Rc, vec, vec::Vec};

const ENGINE: u64 = 0xb0000101;
fn cap(index: u64, side: u64) -> u64 {
    0xd1000000 | index << 16 | 1 << 8 | side
}
struct State {
    input: Vec<u8>,
    offset: usize,
    split: usize,
    limit: Option<usize>,
    delegate: i64,
    readiness: Status,
    ready_seen: bool,
    regions: Vec<[u64; 3]>,
    factories: [u64; 2],
    closes: Vec<u64>,
    launches: Vec<[u8; owner_control::QUERY_LAUNCH_BYTES]>,
}
impl State {
    fn new() -> Self {
        let mut input = vec![0; 256];
        input[..80].copy_from_slice(include_bytes!(env!("AETHER_FIRST_BOOT_FILE")));
        for (frame, token) in input[128..].chunks_exact_mut(64).zip([1u64, 2]) {
            frame[..8].copy_from_slice(b"AFSRPC09");
            frame[16..24].copy_from_slice(&cap(18, 1).to_le_bytes());
            frame[24..32].copy_from_slice(&token.to_le_bytes());
            frame[32..40].copy_from_slice(&1u64.to_le_bytes());
        }
        Self {
            input,
            offset: 0,
            split: 7,
            limit: None,
            delegate: 0,
            readiness: (0, 1, 0),
            ready_seen: false,
            regions: Vec::new(),
            factories: [0; 2],
            closes: Vec::new(),
            launches: Vec::new(),
        }
    }
}
#[derive(Clone)]
struct Native(Rc<RefCell<State>>);
impl Kernel for Native {
    fn transfer(&mut self, endpoint: u64, bytes: &mut [u8], writing: bool) -> i64 {
        let mut s = self.0.borrow_mut();
        assert!(s.ready_seen && !s.regions.is_empty());
        assert!(!bytes.is_empty() && bytes.len() <= 16);
        if writing {
            assert_eq!(endpoint, cap(1, 2));
            assert_eq!(s.offset, 256);
            return bytes.len() as i64;
        }
        assert_eq!(endpoint, cap(19, 1));
        let end = s.limit.unwrap_or(s.input.len()).min(s.input.len());
        if s.offset == end {
            return 0;
        }
        let n = bytes.len().min(s.split).min(end - s.offset);
        bytes[..n].copy_from_slice(&s.input[s.offset..s.offset + n]);
        s.offset += n;
        n as i64
    }
    fn wait(&mut self, _: u64) -> i64 {
        panic!("unexpected installed wait")
    }
    fn close(&mut self, endpoint: u64) -> i64 {
        self.0.borrow_mut().closes.push(endpoint);
        0
    }
}
impl Control for Native {
    fn observe_events(&mut self) -> Status {
        (0, 1, 100)
    }
    fn park_events(&mut self, _: u64, _: Option<Deadline>) -> Status {
        panic!("unexpected installed park")
    }
    fn ctl(&mut self, op: u64, handle: u64, arg: u64) -> Status {
        let mut s = self.0.borrow_mut();
        assert_eq!(arg, 0);
        match (op, handle) {
            (0x24000, 0xd002 | 0xd001) => {
                let factory = usize::from(handle == 0xd001);
                let index = s.factories[factory] + if factory == 0 { 18 } else { 0 };
                s.factories[factory] += 1;
                (cap(index, 1) as i64, cap(index, 2), 0)
            }
            (0x20001, ENGINE) => {
                assert_eq!(s.regions, [[0, 520192, 7]]);
                s.ready_seen = true;
                s.readiness
            }
            _ => panic!("unexpected installed control {op:x} {handle:x}"),
        }
    }
    fn engine(&mut self, reader: u64, writer: u64) -> i64 {
        assert_eq!((reader, writer), (cap(18, 1), cap(19, 2)));
        assert_eq!(self.0.borrow().offset, 0);
        ENGINE as i64
    }
    fn delegate(&mut self, engine: u64, region: &[u64; 3]) -> i64 {
        assert_eq!(engine, ENGINE);
        let mut s = self.0.borrow_mut();
        s.regions.push(*region);
        s.delegate
    }
    fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
        panic!("unexpected legacy launch")
    }
    fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 {
        panic!("unexpected installed copy")
    }
    fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 {
        panic!("unexpected installed serial")
    }
    fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
        panic!("unexpected installed exec")
    }
    fn receipt(&mut self, _: u64) -> Status {
        panic!("unexpected installed receipt")
    }
    fn publish(&mut self, _: u64, _: u64) -> i64 {
        panic!("unexpected installed publish")
    }
}
impl AppControl for Native {
    fn launch_query(
        &mut self,
        record: &[u8; owner_control::QUERY_LAUNCH_BYTES],
        reader: u64,
        writer: u64,
    ) -> i64 {
        let mut s = self.0.borrow_mut();
        assert_eq!(s.offset, 256);
        assert_eq!((reader, writer), (cap(1, 1), cap(0, 2)));
        s.launches.push(*record);
        0xb0000102
    }
    fn launch_app(&mut self, _: &[u8; 320], _: u64, _: u64) -> i64 {
        panic!("unexpected older app launch")
    }
}
fn runtime(trace: &Rc<RefCell<State>>) -> Box<MaybeUninit<Runtime<Native>>> {
    let payload = Payload {
        image: b"elf",
        installed: b"elf",
        wc_image: b"wc",
        wc_installed: b"wc",
        tools_image: b"pair",
        tools_installed: b"pair",
    };
    let mut storage = Box::new(MaybeUninit::uninit());
    Runtime::initialize_in_place(&mut storage, Native(trace.clone()), payload).unwrap();
    storage
}
fn caches() -> filesystem_readonly::Caches<'static> {
    filesystem_readonly::Caches(Box::leak(vec![0; 4].into_boxed_slice()))
}
fn field(arguments: &[u8], slot: usize) -> &[u8] {
    let offset =
        u16::from_le_bytes(arguments[16 + slot * 2..18 + slot * 2].try_into().unwrap()) as usize;
    let tail = &arguments[128 + offset..];
    &tail[..tail.iter().position(|byte| *byte == 0).unwrap()]
}

#[test]
fn installed_launch_uses_received_settings_after_both_grants() {
    let trace = Rc::new(RefCell::new(State::new()));
    let mut storage = runtime(&trace);
    // SAFETY: initialize_in_place returned success above, with exclusive storage.
    let runtime = unsafe { storage.assume_init_mut() };
    let mut work = [0; 4096];
    runtime.provision(&mut work, caches()).unwrap();
    assert!(runtime.files_live && trace.borrow().launches.is_empty());
    runtime.root(&mut work).unwrap();
    assert_eq!(runtime.arguments, [0; owner_control::FILE_ARGUMENT_BYTES]);
    assert_eq!(trace.borrow().launches.len(), 1);
    let record = trace.borrow().launches[0];
    assert_eq!(&record[..8], b"AENAP004");
    assert_eq!(u64::from_le_bytes(record[8..16].try_into().unwrap()), 1200);
    let arguments = &record[16..1168];
    assert_eq!(&arguments[..4], &[4, 0, 11, 0]);
    for (slot, value) in [
        (0, b"zsh".as_slice()),
        (1, b"-d"),
        (2, b"-i"),
        (3, b"+m"),
        (20, b"HOME=/home"),
        (21, b"TERM=vt100"),
        (26, b"LC_ALL=C"),
        (30, b"TZ=UTC0"),
    ] {
        assert_eq!(field(arguments, slot), value);
    }
    let settings = include_bytes!(env!("AETHER_FIRST_BOOT_FILE"));
    let name = &settings[16..];
    let n = name.iter().position(|byte| *byte == 0).unwrap();
    let hostname = field(arguments, 29);
    assert_eq!(&hostname[..16], b"AETHER_HOSTNAME=");
    assert_eq!(&hostname[16..], &name[..n]);
    assert_eq!(
        u64::from_le_bytes(record[1168..1176].try_into().unwrap()),
        ENGINE
    );
    assert_eq!(
        u64::from_le_bytes(record[1176..1184].try_into().unwrap()),
        cap(19, 1)
    );
    assert_eq!(
        u64::from_le_bytes(record[1184..1192].try_into().unwrap()),
        cap(18, 2)
    );
    if let Some(path) = std::env::var_os("AETHER_INSTALLED_LAUNCH") {
        std::fs::write(path, record).unwrap();
    }
}

#[test]
fn installed_rejects_every_changed_prefix_byte_and_truncation_before_shell() {
    for mutation in 0..128 {
        let trace = Rc::new(RefCell::new(State::new()));
        trace.borrow_mut().input[mutation] ^= 0x80;
        let mut storage = runtime(&trace);
        // SAFETY: initialized exclusive runtime fixture above.
        let runtime = unsafe { storage.assume_init_mut() };
        assert!(
            runtime.run(&mut [0; 4096], caches()).is_err(),
            "changed {mutation}"
        );
        assert!(!runtime.files_live && trace.borrow().launches.is_empty());
        assert_eq!(runtime.arguments, [0; owner_control::FILE_ARGUMENT_BYTES]);
    }
    for end in 0..256 {
        let trace = Rc::new(RefCell::new(State::new()));
        trace.borrow_mut().limit = Some(end);
        let mut storage = runtime(&trace);
        // SAFETY: initialized exclusive runtime fixture above.
        let runtime = unsafe { storage.assume_init_mut() };
        assert!(
            runtime.run(&mut [0; 4096], caches()).is_err(),
            "truncated {end}"
        );
        assert!(!runtime.files_live && trace.borrow().launches.is_empty());
    }
}

#[test]
fn installed_rejects_a_canonical_substituted_hostname() {
    let trace = Rc::new(RefCell::new(State::new()));
    let mut changed = *include_bytes!(env!("AETHER_FIRST_BOOT_FILE"));
    changed[16] = if changed[16] == b'x' { b'y' } else { b'x' };
    let mut arguments = [0; first_boot::ARGUMENT_BYTES];
    first_boot::prepare(&changed, &mut arguments).unwrap();
    trace.borrow_mut().input[..80].copy_from_slice(&changed);
    let mut storage = runtime(&trace);
    // SAFETY: initialized exclusive runtime fixture above.
    let runtime = unsafe { storage.assume_init_mut() };
    assert!(runtime.run(&mut [0; 4096], caches()).is_err());
    assert!(!runtime.files_live && trace.borrow().launches.is_empty());
    assert_eq!(runtime.arguments, [0; owner_control::FILE_ARGUMENT_BYTES]);
}

#[test]
fn installed_requires_partition_delegation_readiness_and_exact_greetings() {
    for variant in 0..5 {
        let trace = Rc::new(RefCell::new(State::new()));
        match variant {
            0 => trace.borrow_mut().delegate = -13,
            1 => trace.borrow_mut().readiness = (1, 0, 0),
            2 => trace.borrow_mut().input[128] ^= 1,
            3 => trace.borrow_mut().input[192 + 24] = 1,
            4 => trace.borrow_mut().input[192 + 16] ^= 1,
            _ => unreachable!(),
        }
        let mut storage = runtime(&trace);
        // SAFETY: initialized exclusive runtime fixture above.
        let runtime = unsafe { storage.assume_init_mut() };
        assert!(runtime.run(&mut [0; 4096], caches()).is_err());
        assert!(!runtime.files_live && trace.borrow().launches.is_empty());
        if variant < 2 {
            assert_eq!(trace.borrow().offset, 0);
        } else {
            assert_eq!(trace.borrow().closes, [cap(19, 1), cap(18, 2)]);
        }
    }
}
