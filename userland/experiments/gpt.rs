// SPDX-License-Identifier: BSD-2-Clause
//! Fixed GPT command for the approved 512 MiB native storage profile.
use super::{Console, storage};

pub const SECTORS: u64 = 1_048_576;
pub const PLAN_BYTES: usize = 2560;
pub const INSPECT_BYTES: usize = PLAN_BYTES + 48;
const ESP: [u8; 16] = [
    0x28, 0x73, 0x2a, 0xc1, 0x1f, 0xf8, 0xd2, 0x11, 0xba, 0x4b, 0, 0xa0, 0xc9, 0x3e, 0xc9, 0x3b,
];
const ZFS: [u8; 16] = [
    0xc3, 0x8c, 0x89, 0x6a, 0xd2, 0x1d, 0xb2, 0x11, 0x99, 0xa6, 8, 0, 0x20, 0x73, 0x66, 0x31,
];

#[derive(Clone, Copy)]
pub struct Part {
    pub start: u64,
    pub sectors: u64,
}
pub const PARTS: [Part; 2] = [
    Part {
        start: 2048,
        sectors: 524288,
    },
    Part {
        start: 526336,
        sectors: 520192,
    },
];

pub fn geometry(bytes: u64, logical: u32, physical: u32, parts: &[Part; 2]) -> Result<(), ()> {
    if logical != 512 || physical != 512 || bytes != SECTORS.checked_mul(512).ok_or(())? {
        return Err(());
    }
    let mut end = 2048;
    for p in parts {
        let next = p.start.checked_add(p.sectors).ok_or(())?;
        if p.sectors == 0
            || p.start % 2048 != 0
            || p.sectors % 2048 != 0
            || p.start < end
            || next > SECTORS - 2048
        {
            return Err(());
        }
        end = next;
    }
    Ok(())
}
fn put32(raw: &mut [u8], at: usize, value: u32) {
    raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
}
fn put64(raw: &mut [u8], at: usize, value: u64) {
    raw[at..at + 8].copy_from_slice(&value.to_le_bytes());
}
fn crc_step(mut crc: u32, byte: u8) -> u32 {
    crc ^= byte as u32;
    for _ in 0..8 {
        crc = (crc >> 1) ^ (0xedb88320 & 0u32.wrapping_sub(crc & 1));
    }
    crc
}
pub fn crc(bytes: &[u8]) -> u32 {
    !bytes.iter().fold(!0, |c, &b| crc_step(c, b))
}
fn array_crc(first: &[u8]) -> u32 {
    let mut value = !0;
    for &b in first {
        value = crc_step(value, b);
    }
    for _ in first.len()..16384 {
        value = crc_step(value, 0);
    }
    !value
}
pub fn build(guids: &[u8; 48], output: &mut [u8; PLAN_BYTES]) -> Result<(), ()> {
    for i in 0..3 {
        let id = &guids[i * 16..i * 16 + 16];
        if id.iter().all(|&v| v == 0) {
            return Err(());
        }
        for j in 0..i {
            if id == &guids[j * 16..j * 16 + 16] {
                return Err(());
            }
        }
    }
    output.fill(0);
    for (index, (kind, label)) in [(ESP, b"EFI"), (ZFS, b"ZFS")].iter().enumerate() {
        let at = index * 128;
        output[at..at + 16].copy_from_slice(kind);
        output[at + 16..at + 32].copy_from_slice(&guids[(index + 1) * 16..(index + 2) * 16]);
        put64(output, at + 32, PARTS[index].start);
        put64(
            output,
            at + 40,
            PARTS[index].start + PARTS[index].sectors - 1,
        );
        for (n, &b) in label.iter().enumerate() {
            output[at + 56 + n * 2] = b;
        }
    }
    let entries_crc = array_crc(&output[..512]);
    output.copy_within(0..512, 1024);
    for (at, current, alternate, entries) in [
        (512, SECTORS - 1, 1, SECTORS - 33),
        (1536, 1, SECTORS - 1, 2),
    ] {
        output[at..at + 8].copy_from_slice(b"EFI PART");
        put32(output, at + 8, 0x10000);
        put32(output, at + 12, 92);
        put64(output, at + 24, current);
        put64(output, at + 32, alternate);
        put64(output, at + 40, 34);
        put64(output, at + 48, SECTORS - 34);
        output[at + 56..at + 72].copy_from_slice(&guids[..16]);
        put64(output, at + 72, entries);
        put32(output, at + 80, 128);
        put32(output, at + 84, 128);
        put32(output, at + 88, entries_crc);
        let header_crc = crc(&output[at..at + 92]);
        put32(output, at + 16, header_crc);
    }
    let mbr = &mut output[2048..];
    mbr[447..450].copy_from_slice(&[0, 2, 0]);
    mbr[450] = 0xee;
    mbr[451..454].copy_from_slice(&[0x45, 4, 0x41]);
    put32(mbr, 454, 1);
    put32(mbr, 458, (SECTORS - 1) as u32);
    mbr[510..512].copy_from_slice(&[0x55, 0xaa]);
    Ok(())
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum State {
    Blank,
    Valid,
    Partial,
}
pub fn classify(data: &[u8], expected: &[u8; PLAN_BYTES]) -> State {
    if data.iter().all(|&b| b == 0) {
        State::Blank
    } else if data == expected {
        State::Valid
    } else {
        State::Partial
    }
}
fn hex(console: &mut impl Console, bytes: &[u8]) -> Result<(), ()> {
    for &b in bytes {
        console.write(&[
            b"0123456789abcdef"[(b >> 4) as usize],
            b"0123456789abcdef"[(b & 15) as usize],
        ])?;
    }
    Ok(())
}
fn binding(console: &mut impl Console, id: u64, generation: u64) -> Result<(), ()> {
    console.write(b" id ")?;
    hex(console, &id.to_be_bytes())?;
    console.write(b" generation ")?;
    hex(console, &generation.to_be_bytes())
}
fn state(
    console: &mut impl Console,
    prefix: &[u8],
    value: &[u8],
    id: u64,
    generation: u64,
) -> Result<(), ()> {
    console.write(b"AEGPT1 ")?;
    console.write(prefix)?;
    binding(console, id, generation)?;
    console.write(b" state ")?;
    console.write(value)?;
    console.write(b"\r\n")
}
fn refs(console: &mut impl Console, guids: &[u8; 48]) -> Result<(), ()> {
    console.write(b"AEGPT1 disk-guid ")?;
    hex(console, &guids[..16])?;
    console.write(b"\r\n")?;
    for (at, label, extent) in [
        (
            16,
            b"AEGPT1 partition EFI guid ".as_slice(),
            b" start 2048 sectors 524288\r\n".as_slice(),
        ),
        (
            32,
            b"AEGPT1 partition ZFS guid ".as_slice(),
            b" start 526336 sectors 520192\r\n".as_slice(),
        ),
    ] {
        console.write(label)?;
        hex(console, &guids[at..at + 16])?;
        console.write(extent)?;
    }
    Ok(())
}
fn inspect(
    invoke: &mut impl FnMut(u64, u64, u64, u64) -> i64,
    raw: &mut [u8; INSPECT_BYTES],
    expected: &mut [u8; PLAN_BYTES],
) -> Result<State, &'static [u8]> {
    let result = invoke(
        0x27020,
        0xf105,
        raw.as_mut_ptr() as u64,
        INSPECT_BYTES as u64,
    );
    if result != INSPECT_BYTES as i64 {
        return Err(match result {
            -13 => b"denied",
            -74 => b"partial",
            _ => b"unknown",
        });
    }
    let guids: &[u8; 48] = raw[..48].try_into().unwrap();
    build(guids, expected).map_err(|_| b"unknown".as_slice())?;
    Ok(classify(&raw[48..], expected))
}

const RECORD_BYTES: usize = 120 + INSPECT_BYTES;

fn creation_matches(
    inventory: &[u8; storage::BYTES],
    inspected: &[u8; INSPECT_BYTES],
    record: &[u8; RECORD_BYTES],
) -> bool {
    // Only the generation and the read-only flag differ between the two inventories.
    &record[..8] == b"AEZFS001"
        && record[8..16] == inventory[..8]
        && record[16..24] != [0; 8]
        && record[16..24] != inventory[8..16]
        && record[24..113] == inventory[16..105]
        && record[113] == 8
        && record[114..120] == inventory[106..]
        && &record[120..] == inspected
}

pub fn run(console: &mut impl Console, mut invoke: impl FnMut(u64, u64, u64, u64) -> i64) -> u64 {
    match command(console, &mut invoke) {
        Ok(()) => 0,
        Err(()) => 74,
    }
}
fn command(
    console: &mut impl Console,
    invoke: &mut impl FnMut(u64, u64, u64, u64) -> i64,
) -> Result<(), ()> {
    let mut inventory = [0; storage::BYTES];
    for byte in &mut inventory {
        *byte = console.read()?.ok_or(())?;
    }
    let snapshot = storage::Snapshot::decode(&inventory).map_err(|_| ())?;
    let disk = snapshot.row(2);
    let readonly = disk.flags == 9 && disk.partitions == 2;
    if (!readonly && disk.flags != 24)
        || disk.pool != 0
        || disk.slot != 6
        || geometry(disk.bytes, disk.logical, disk.physical, &PARTS).is_err()
    {
        return Err(());
    }
    let mut raw = [0; INSPECT_BYTES];
    let mut expected = [0; PLAN_BYTES];
    let mut reviewed = None;
    let mut spent = false;
    let mut inspected = false;
    console.write(b"AEGPT1 ready\r\nChoice> ")?;
    loop {
        match console.read()?.ok_or(())? {
            key @ (b'i' | b'p') => {
                reviewed = None;
                inspected = false;
                match inspect(invoke, &mut raw, &mut expected) {
                    Ok(current) => {
                        let word = match current {
                            State::Blank => b"blank".as_slice(),
                            State::Valid => b"valid",
                            State::Partial => b"partial",
                        };
                        state(console, b"inspect", word, disk.id, snapshot.generation())?;
                        // A preview authorizes no effects. Pin the exact newly
                        // observed GUIDs locally until a later apply request.
                        if key == b'p' && current == State::Blank && !spent && !readonly {
                            let mut guids = [0; 48];
                            guids.copy_from_slice(&raw[..48]);
                            refs(console, &guids)?;
                            console.write(
                                b"AEGPT1 preview writes 1048543,1048575,2,1,0 sectors 1 each\r\n",
                            )?;
                            reviewed = Some(guids);
                        }
                        if current == State::Valid {
                            inspected = readonly && key == b'i';
                            refs(console, raw[..48].try_into().unwrap())?;
                        }
                    }
                    Err(word) => state(console, b"inspect", word, disk.id, snapshot.generation())?,
                }
            }
            b'Z' if readonly => {
                let mut record = [0; RECORD_BYTES];
                if inspected
                    && invoke(
                        0x27020,
                        0xf105,
                        record.as_mut_ptr() as u64,
                        RECORD_BYTES as u64,
                    ) == RECORD_BYTES as i64
                    && creation_matches(&inventory, &raw, &record)
                {
                    console.write(b"AEGPT1 Z match ZFS #2 start 526336 sectors 520192 EFI excluded read-only\r\n")?;
                } else {
                    console.write(b"AEGPT1 Z rejected\r\n")?;
                }
            }
            b'a' => {
                if spent || reviewed.is_none() {
                    state(console, b"apply", b"denied", disk.id, snapshot.generation())?;
                } else {
                    let guids = reviewed.take().unwrap();
                    spent = true;
                    let result = invoke(0x27021, 0xf106, disk.id, snapshot.generation());
                    if result != 0xf107 {
                        state(
                            console,
                            b"apply",
                            if result == -13 { b"denied" } else { b"unknown" },
                            disk.id,
                            snapshot.generation(),
                        )?;
                    } else {
                        build(&guids, &mut expected).map_err(|_| ())?;
                        let result =
                            invoke(0x27022, 0xf107, expected.as_ptr() as u64, PLAN_BYTES as u64);
                        if result != PLAN_BYTES as i64 {
                            state(
                                console,
                                b"apply",
                                b"unknown",
                                disk.id,
                                snapshot.generation(),
                            )?;
                        } else {
                            match inspect(invoke, &mut raw, &mut expected) {
                                Ok(State::Valid) if raw[..48] == guids => {
                                    state(
                                        console,
                                        b"apply",
                                        b"valid",
                                        disk.id,
                                        snapshot.generation(),
                                    )?;
                                    refs(console, &guids)?;
                                }
                                Ok(_) => state(
                                    console,
                                    b"apply",
                                    b"partial",
                                    disk.id,
                                    snapshot.generation(),
                                )?,
                                Err(word) => {
                                    state(console, b"apply", word, disk.id, snapshot.generation())?
                                }
                            }
                        }
                    }
                }
            }
            b'2' => {
                if invoke(0x27023, 0xf105, 0, 0) != 0 {
                    console.write(b"AEGPT1 close unknown\r\n")?;
                    return Err(());
                }
                return Ok(());
            }
            _ => console.write(b"AEGPT1 invalid\r\n")?,
        }
        console.write(b"Choice> ")?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;

    fn guids() -> [u8; 48] {
        let mut ids = [0u8; 48];
        for (i, byte) in ids.iter_mut().enumerate() {
            *byte = i as u8 + 1;
        }
        ids
    }
    fn u32_at(raw: &[u8], at: usize) -> u32 {
        u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
    }
    fn u64_at(raw: &[u8], at: usize) -> u64 {
        u64::from_le_bytes(raw[at..at + 8].try_into().unwrap())
    }

    #[test]
    fn standard_crcs_and_both_complete_headers_match_layout() {
        assert_eq!(crc(b"123456789"), 0xcbf43926);
        let mut plan = [0; PLAN_BYTES];
        build(&guids(), &mut plan).unwrap();
        let mut entries = [0; 16384];
        entries[..512].copy_from_slice(&plan[..512]);
        for (at, current, alternate, array) in [
            (512, SECTORS - 1, 1, SECTORS - 33),
            (1536, 1, SECTORS - 1, 2),
        ] {
            assert_eq!(&plan[at..at + 8], b"EFI PART");
            assert_eq!(u32_at(&plan, at + 8), 0x10000);
            assert_eq!(u32_at(&plan, at + 12), 92);
            assert_eq!(u64_at(&plan, at + 24), current);
            assert_eq!(u64_at(&plan, at + 32), alternate);
            assert_eq!(u64_at(&plan, at + 40), 34);
            assert_eq!(u64_at(&plan, at + 48), 1048542);
            assert_eq!(u64_at(&plan, at + 72), array);
            assert_eq!((u32_at(&plan, at + 80), u32_at(&plan, at + 84)), (128, 128));
            assert_eq!(u32_at(&plan, at + 88), crc(&entries));
            let mut header = [0; 92];
            header.copy_from_slice(&plan[at..at + 92]);
            let recorded = u32_at(&header, 16);
            header[16..20].fill(0);
            assert_eq!(recorded, crc(&header));
        }
        assert_eq!(&plan[..512], &plan[1024..1536]);
        assert_eq!(&plan[..16], &ESP);
        assert_eq!(&plan[128..144], &ZFS);
        assert_eq!((u64_at(&plan, 32), u64_at(&plan, 40)), (2048, 526335));
        assert_eq!((u64_at(&plan, 160), u64_at(&plan, 168)), (526336, 1046527));
        assert_eq!(
            &plan[2048 + 446..2048 + 462],
            &[
                0, 0, 2, 0, 0xee, 0x45, 4, 0x41, 1, 0, 0, 0, 0xff, 0xff, 0x0f, 0
            ]
        );
        assert_eq!(&plan[2558..2560], &[0x55, 0xaa]);
        assert!(plan[256..512].iter().all(|&b| b == 0));
    }

    #[test]
    fn geometry_rejects_overlap_overflow_alignment_capacity_and_sector_changes() {
        geometry(SECTORS * 512, 512, 512, &PARTS).unwrap();
        for (bytes, logical, physical) in [
            (SECTORS * 512 - 1, 512, 512),
            (SECTORS * 512, 4096, 4096),
            (SECTORS * 512, 512, 4096),
            (0, 512, 512),
        ] {
            assert!(geometry(bytes, logical, physical, &PARTS).is_err());
        }
        for parts in [
            [
                Part {
                    start: 2048,
                    sectors: 524288,
                },
                Part {
                    start: 524288,
                    sectors: 2048,
                },
            ],
            [
                Part {
                    start: 2049,
                    sectors: 2048,
                },
                PARTS[1],
            ],
            [
                Part {
                    start: 2048,
                    sectors: 2049,
                },
                PARTS[1],
            ],
            [
                Part {
                    start: u64::MAX - 2047,
                    sectors: 4096,
                },
                PARTS[1],
            ],
            [
                PARTS[0],
                Part {
                    start: 526336,
                    sectors: 524288,
                },
            ],
        ] {
            assert!(geometry(SECTORS * 512, 512, 512, &parts).is_err());
        }
    }

    #[test]
    fn corrupt_or_interrupted_metadata_never_validates_and_guid_aliases_reject() {
        let mut plan = [0; PLAN_BYTES];
        build(&guids(), &mut plan).unwrap();
        assert_eq!(classify(&[0; PLAN_BYTES], &plan), State::Blank);
        assert_eq!(classify(&plan, &plan), State::Valid);
        for at in [
            0, 16, 32, 56, 128, 256, 512, 528, 584, 1024, 1536, 1552, 2048, 2494, 2559,
        ] {
            let mut bad = plan;
            bad[at] ^= 1;
            assert_eq!(classify(&bad, &plan), State::Partial);
        }
        for completed in 1..5 {
            let mut interrupted = [0; PLAN_BYTES];
            interrupted[..completed * 512].copy_from_slice(&plan[..completed * 512]);
            assert_eq!(classify(&interrupted, &plan), State::Partial);
        }
        let mut duplicate = guids();
        duplicate[16..32].copy_from_slice(&guids()[..16]);
        assert!(build(&duplicate, &mut plan).is_err());
        assert!(build(&[0; 48], &mut plan).is_err());
    }

    struct Io {
        input: VecDeque<u8>,
        output: Vec<u8>,
    }
    impl Io {
        fn new(keys: &[u8]) -> Self {
            let mut raw = storage::fixture();
            raw[88..96].copy_from_slice(&(SECTORS * 512).to_le_bytes());
            Self {
                input: raw.iter().chain(keys).copied().collect(),
                output: Vec::new(),
            }
        }
    }
    impl Console for Io {
        fn read(&mut self) -> Result<Option<u8>, ()> {
            Ok(self.input.pop_front())
        }
        fn write(&mut self, bytes: &[u8]) -> Result<(), ()> {
            self.output.extend_from_slice(bytes);
            Ok(())
        }
    }
    struct Disk {
        calls: Vec<u64>,
        metadata: [u8; PLAN_BYTES],
        observation: Option<[u8; RECORD_BYTES]>,
        held: bool,
        deny: bool,
        interrupt: bool,
    }
    impl Disk {
        fn new() -> Self {
            Self {
                calls: Vec::new(),
                metadata: [0; PLAN_BYTES],
                observation: None,
                held: false,
                deny: false,
                interrupt: false,
            }
        }
        fn invoke(&mut self, op: u64, cap: u64, a: u64, b: u64) -> i64 {
            self.calls.push(op);
            match op {
                0x27020 if b == RECORD_BYTES as u64 => {
                    assert_eq!(cap, 0xf105);
                    let Some(record) = &self.observation else {
                        return -5;
                    };
                    // The synchronous Z request supplies a live RECORD_BYTES array.
                    unsafe {
                        core::ptr::copy_nonoverlapping(record.as_ptr(), a as *mut u8, RECORD_BYTES)
                    };
                    RECORD_BYTES as i64
                }
                0x27020 => {
                    assert_eq!((cap, b), (0xf105, INSPECT_BYTES as u64));
                    // The tested command owns this exact writable array for
                    // the synchronous call. Copy no bytes outside that array.
                    let out =
                        unsafe { core::slice::from_raw_parts_mut(a as *mut u8, INSPECT_BYTES) };
                    out[..48].copy_from_slice(&guids());
                    out[48..].copy_from_slice(&self.metadata);
                    INSPECT_BYTES as i64
                }
                0x27021 => {
                    assert_eq!((cap, a, b), (0xf106, 3, 1));
                    self.held = !self.deny;
                    if self.deny { -13 } else { 0xf107 }
                }
                0x27022 => {
                    assert!(self.held);
                    assert_eq!((cap, b), (0xf107, PLAN_BYTES as u64));
                    // The tested command supplies this live immutable plan
                    // for exactly the requested synchronous transfer length.
                    let data = unsafe { core::slice::from_raw_parts(a as *const u8, PLAN_BYTES) };
                    if self.interrupt {
                        self.metadata[..512].copy_from_slice(&data[..512]);
                        -5
                    } else {
                        self.metadata.copy_from_slice(data);
                        PLAN_BYTES as i64
                    }
                }
                0x27023 => {
                    assert_eq!((cap, a, b), (0xf105, 0, 0));
                    0
                }
                _ => panic!("unexpected GPT opcode"),
            }
        }
    }
    #[test]
    fn inspect_and_preview_have_no_claim_or_write_and_apply_requires_preview() {
        let mut io = Io::new(b"ia2");
        let mut disk = Disk::new();
        assert_eq!(run(&mut io, |o, c, a, b| disk.invoke(o, c, a, b)), 0);
        assert_eq!(disk.calls, vec![0x27020, 0x27023]);
        assert!(
            String::from_utf8(io.output)
                .unwrap()
                .contains("apply id 0000000000000003 generation 0000000000000001 state denied")
        );
        let mut io = Io::new(b"ip2");
        let mut disk = Disk::new();
        assert_eq!(run(&mut io, |o, c, a, b| disk.invoke(o, c, a, b)), 0);
        assert_eq!(disk.calls, vec![0x27020, 0x27020, 0x27023]);
        assert!(
            String::from_utf8(io.output)
                .unwrap()
                .contains("preview writes 1048543,1048575,2,1,0 sectors 1 each")
        );
    }
    #[test]
    fn partitioned_inspection_reports_layout_without_preview_or_claim() {
        for state in ["valid", "blank", "partial"] {
            let mut io = Io::new(b"ipa2");
            io.input[105] = 9;
            io.input[106] = 2;
            let mut disk = Disk::new();
            if state != "blank" {
                build(&guids(), &mut disk.metadata).unwrap();
                if state == "partial" {
                    disk.metadata[512] ^= 1;
                }
            }
            assert_eq!(run(&mut io, |o, c, a, b| disk.invoke(o, c, a, b)), 0);
            assert_eq!(disk.calls, vec![0x27020, 0x27020, 0x27023]);
            let text = String::from_utf8(io.output).unwrap();
            assert!(text.contains(&format!("state {state}")));
            assert!(!text.contains("preview writes"));
            assert!(text.contains("state denied"));
        }
    }

    #[test]
    fn z_compares_only_a_valid_inspection_with_an_independent_creation_record() {
        let mut inventory = storage::fixture();
        inventory[88..96].copy_from_slice(&(SECTORS * 512).to_le_bytes());
        inventory[105..107].copy_from_slice(&[9, 2]);
        let mut disk = Disk::new();
        build(&guids(), &mut disk.metadata).unwrap();
        let mut record = [0; RECORD_BYTES];
        record[..8].copy_from_slice(b"AEZFS001");
        record[8..120].copy_from_slice(&inventory);
        record[16] = 2;
        record[113] = 8;
        record[120..168].copy_from_slice(&guids());
        record[168..].copy_from_slice(&disk.metadata);
        for case in [
            "valid", "missing", "blank", "damaged", "stale", "cold", "other",
        ] {
            let mut io = Io::new(b"ZiZpZa2");
            io.input[105] = 9;
            io.input[106] = 2;
            let mut target = Disk::new();
            target.metadata = disk.metadata;
            let mut supplied = record;
            match case {
                "blank" => target.metadata.fill(0),
                "damaged" => target.metadata[512] ^= 1,
                "cold" => supplied[..8].copy_from_slice(b"AEZFR001"),
                "stale" => supplied[16] = 1,
                "other" => supplied[88] ^= 1,
                _ => (),
            }
            target.observation = (case != "missing").then_some(supplied);
            assert_eq!(run(&mut io, |o, c, a, b| target.invoke(o, c, a, b)), 0);
            let text = String::from_utf8(io.output).unwrap();
            let matches = usize::from(case == "valid");
            assert_eq!(text.matches("Z match ZFS #2").count(), matches, "{case}");
            assert_eq!(text.matches("Z rejected").count(), 3 - matches, "{case}");
            assert!(
                target
                    .calls
                    .iter()
                    .all(|op| matches!(op, 0x27020 | 0x27023))
            );
        }
        let inspected = record[120..].try_into().unwrap();
        for at in [
            0, 8, 16, 24, 48, 72, 80, 88, 96, 112, 113, 114, 120, 136, 152, 328, 2727,
        ] {
            let mut bad = record;
            bad[at] ^= 2;
            assert!(!creation_matches(&inventory, inspected, &bad), "{at}");
        }
    }

    #[test]
    fn applied_map_is_reread_and_second_apply_never_submits() {
        let mut io = Io::new(b"paai2");
        let mut disk = Disk::new();
        assert_eq!(run(&mut io, |o, c, a, b| disk.invoke(o, c, a, b)), 0);
        assert_eq!(
            disk.calls,
            vec![0x27020, 0x27021, 0x27022, 0x27020, 0x27020, 0x27023]
        );
        let text = String::from_utf8(io.output).unwrap();
        assert!(text.contains("apply id 0000000000000003 generation 0000000000000001 state valid"));
        assert_eq!(text.matches("partition EFI guid").count(), 3);
    }
    #[test]
    fn denied_and_interrupted_apply_report_outcome_and_allow_only_readback() {
        for interrupted in [false, true] {
            let mut io = Io::new(b"paaip2");
            let mut disk = Disk::new();
            disk.deny = !interrupted;
            disk.interrupt = interrupted;
            assert_eq!(run(&mut io, |o, c, a, b| disk.invoke(o, c, a, b)), 0);
            assert_eq!(disk.calls.iter().filter(|&&o| o == 0x27021).count(), 1);
            assert_eq!(
                disk.calls.iter().filter(|&&o| o == 0x27022).count(),
                usize::from(interrupted)
            );
            let text = String::from_utf8(io.output).unwrap();
            assert!(!text.contains("state valid"));
            assert!(text.contains(if interrupted {
                "state unknown"
            } else {
                "state denied"
            }));
            if interrupted {
                assert!(text.contains("state partial"));
            }
        }
    }
}
