// SPDX-License-Identifier: BSD-2-Clause
//! Plain serial installer entry for the explicitly admitted ABI22 experiment.
#![cfg_attr(not(test), no_std)]
#![cfg_attr(not(test), no_main)]

#[cfg(storage_inventory)]
#[path = "../storage-inventory.rs"]
mod storage;

#[cfg(storage_gpt)]
#[path = "../gpt.rs"]
mod gpt;

#[cfg(any(
    all(storage_gpt, not(storage_inventory)),
    all(storage_gpt, storage_claim)
))]
compile_error!("storage_gpt requires inventory and excludes storage_claim");

#[cfg(all(storage_claim, not(storage_inventory)))]
compile_error!("storage_claim requires storage_inventory");

#[cfg(not(any(storage_claim, storage_gpt)))]
const MENU: &[u8] = b"Aether installer\r\n1. Disk inventory\r\n2. Cancel\r\nChoice> ";
#[cfg(not(storage_inventory))]
const INVENTORY: &[u8] = b"\r\n[BLOCKED] No disk inventory\r\nChoice> ";
#[cfg(not(any(storage_claim, storage_gpt)))]
const INVALID: &[u8] = b"\r\nChoose 1 or 2\r\nChoice> ";

trait Console {
    fn write(&mut self, bytes: &[u8]) -> Result<(), ()>;
    fn read(&mut self) -> Result<Option<u8>, ()>;
}

#[cfg(all(storage_inventory, not(any(storage_claim, storage_gpt))))]
fn observations(console: &mut impl Console, snapshot: storage::Snapshot<'_>) -> Result<(), ()> {
    fn number(
        console: &mut impl Console,
        label: &[u8],
        mut value: u64,
        hex: bool,
    ) -> Result<(), ()> {
        let mut bytes = [b'0'; 20];
        let mut at = bytes.len();
        loop {
            at -= 1;
            bytes[at] = b"0123456789abcdef"[(value % if hex { 16 } else { 10 }) as usize];
            value /= if hex { 16 } else { 10 };
            if value == 0 && (!hex || bytes.len() - at == 16) {
                break;
            }
        }
        console.write(label)?;
        console.write(&bytes[at..])?;
        console.write(b"\r\n")
    }
    fn flag(console: &mut impl Console, label: &[u8], value: bool) -> Result<(), ()> {
        console.write(label)?;
        console.write(if value { b"yes\r\n" } else { b"no\r\n" })
    }
    console.write(b"\r\nStorage observations\r\n")?;
    number(console, b"generation ", snapshot.generation(), true)?;
    for index in 0..3 {
        let row = snapshot.row(index);
        number(console, b"slot ", row.slot as u64, false)?;
        number(console, b"id ", row.id, true)?;
        number(console, b"bytes ", row.bytes, false)?;
        number(console, b"logical ", row.logical as u64, false)?;
        if row.physical == 0 {
            console.write(b"physical unknown\r\n")?;
        } else {
            number(console, b"physical ", row.physical as u64, false)?;
        }
        number(console, b"flags ", row.flags as u64, false)?;
        flag(console, b"read-only ", row.flags & 1 != 0)?;
        flag(console, b"live ", row.flags & 2 != 0)?;
        flag(console, b"in-use ", row.flags & 4 != 0)?;
        console.write(b"ancestry direct\r\n")?;
        flag(console, b"zero verified ", row.flags & 16 != 0)?;
        console.write(if row.partitions == 255 {
            b"partitions unknown\r\n"
        } else {
            b"partitions 0\r\n"
        })?;
        console.write(match row.pool {
            0 => b"pool none\r\n",
            1 => b"pool testpool_zstd\r\n",
            _ => b"pool unknown\r\n",
        })?;
        console.write(b"health unknown\r\n")?;
    }
    console.write(b"Choice> ")
}

#[cfg(not(any(storage_claim, storage_gpt)))]
fn run(console: &mut impl Console) -> u64 {
    #[cfg(storage_inventory)]
    let mut raw = [0; storage::BYTES];
    #[cfg(storage_inventory)]
    for byte in &mut raw {
        match console.read() {
            Ok(Some(value)) => *byte = value,
            _ => return 65,
        }
    }
    #[cfg(storage_inventory)]
    let snapshot = match storage::Snapshot::decode(&raw) {
        Ok(snapshot) => snapshot,
        Err(()) => return 65,
    };
    if console.write(MENU).is_err() {
        return 74;
    }
    loop {
        let output = match console.read() {
            Ok(Some(b'2' | 3)) => return 0,
            #[cfg(not(storage_inventory))]
            Ok(Some(b'1')) => INVENTORY,
            #[cfg(storage_inventory)]
            Ok(Some(b'1')) => {
                if observations(console, snapshot).is_err() {
                    return 74;
                }
                continue;
            }
            Ok(Some(b'\r' | b'\n')) => continue,
            Ok(Some(_)) => INVALID,
            Ok(None) => return 65,
            Err(()) => return 74,
        };
        if console.write(output).is_err() {
            return 74;
        }
    }
}

#[cfg(storage_claim)]
const CLAIM_READY: &[u8] = b"Claim verified and retired\r\n2. Close\r\nChoice> ";

#[cfg(storage_claim)]
fn run_claim(console: &mut impl Console, mut invoke: impl FnMut(u64, u64, u64, u64) -> i64) -> u64 {
    let mut raw = [0; storage::BYTES];
    for byte in &mut raw {
        match console.read() {
            Ok(Some(value)) => *byte = value,
            _ => return 65,
        }
    }
    let snapshot = match storage::Snapshot::decode(&raw) {
        Ok(snapshot) => snapshot,
        Err(()) => return 65,
    };
    // This profile accepts one already approved blank backing. These facts
    // select the test operand, while the kernel checks the actual grant.
    let mut target = None;
    for index in 0..3 {
        let row = snapshot.row(index);
        if row.flags == 24 && row.bytes == 64 * 1024 * 1024 && row.pool == 0 {
            if target.replace(row.id).is_some() {
                return 65;
            }
        } else if row.flags & 7 == 0 {
            return 65;
        }
    }
    let Some(target) = target else {
        return 65;
    };
    let generation = snapshot.generation();
    for index in 0..3 {
        let row = snapshot.row(index);
        if row.id != target && invoke(0x27012, 0xf103, row.id, generation) != -13 {
            return 77;
        }
    }
    if invoke(0x27012, 0xf102, target, generation) != -13
        || invoke(0x27012, 0xf103, target, generation ^ 1) != -116
        || invoke(0x27012, 0xf103, target, generation) != 0xf104
        || invoke(0x27012, 0xf103, target, generation) != -16
        || invoke(0x27013, 0xf105, 2048, 512) != -13
        || invoke(0x27013, 0xf104, 2047, 512) != -22
        || invoke(0x27013, 0xf104, 2048, 511) != -22
        || invoke(0x27013, 0xf104, u64::MAX, 512) != -22
        || invoke(0x27013, 0xf104, 2048, 512) != 512
        || invoke(0x27013, 0xf104, 2048, 512) != -9
        || invoke(0x27014, 0xf104, 0, 0) != 0
        || invoke(0x27013, 0xf104, 2048, 512) != -9
        || invoke(0x27014, 0xf104, 0, 0) != -9
        || invoke(0x27012, 0xf103, target, generation) != -9
    {
        return 77;
    }
    if console.write(CLAIM_READY).is_err() {
        return 74;
    }
    match console.read() {
        Ok(Some(b'2')) => 0,
        Ok(_) => 65,
        Err(()) => 74,
    }
}

#[cfg(not(test))]
mod native {
    use super::*;
    use core::arch::{asm, global_asm};

    global_asm!(
        ".section .text.entry,\"ax\"",
        ".global _start",
        "_start:",
        "mov rdi, rsp",
        "and rsp, -16",
        "call installer",
        "ud2"
    );

    fn call(op: u64, cap: u64, address: u64, length: u64) -> i64 {
        let result;
        // Synchronous traps borrow only the given live local slice. Kernel
        // results can clobber RAX, RDX, R8 and RCX and may read/write memory.
        unsafe {
            asm!("int 0x81", inlateout("rax") op => result,
                 in("rdi") cap, in("rsi") address, inlateout("rdx") length => _,
                 in("r10") 0_u64, inlateout("r8") 0_u64 => _, in("r9") 0_u64,
                 lateout("rcx") _, options(nostack));
        }
        result
    }

    fn exit(status: u64) -> ! {
        call(0x1003c, status, 0, 0);
        // Exit does not return. A rejection must not execute further code.
        unsafe { asm!("ud2", options(noreturn)) }
    }

    fn yield_now() -> Result<(), ()> {
        if call(0x1fffe, 0, 0, 0) == 0 {
            Ok(())
        } else {
            Err(())
        }
    }

    struct Channels {
        reader: u64,
        writer: u64,
    }

    impl Console for Channels {
        fn write(&mut self, mut bytes: &[u8]) -> Result<(), ()> {
            while !bytes.is_empty() {
                let count = bytes.len().min(16);
                let result = call(0x24002, self.writer, bytes.as_ptr() as u64, count as u64);
                if result == -11 {
                    yield_now()?;
                } else if result > 0 && result as usize <= count {
                    bytes = &bytes[result as usize..];
                } else {
                    return Err(());
                }
            }
            Ok(())
        }

        fn read(&mut self) -> Result<Option<u8>, ()> {
            loop {
                let mut byte = 0_u8;
                match call(0x24001, self.reader, &mut byte as *mut u8 as u64, 1) {
                    1 => return Ok(Some(byte)),
                    0 => return Ok(None),
                    -11 => yield_now()?,
                    _ => return Err(()),
                }
            }
        }
    }

    fn startup(stack: *const u64) -> Channels {
        // The matched native loader maps these fixed startup words and strings.
        // Check addresses and bounded counts before following any input pointer.
        if stack as u64 != 0x0800c000 {
            exit(64);
        }
        unsafe {
            if *stack != 1
                || *stack.add(1) != 0x0800e100
                || *stack.add(2) != 0
                || *stack.add(3) != 0
            {
                exit(64);
            }
            let name = core::slice::from_raw_parts(0x0800e100 as *const u8, 10);
            if name != b"installer\0" {
                exit(64);
            }
            let mut reader = 0;
            let mut writer = 0;
            let mut terminated = false;
            for index in (4..72).step_by(2) {
                let tag = *stack.add(index);
                let value = *stack.add(index + 1);
                match tag {
                    0 => {
                        if value != 0 {
                            exit(64);
                        }
                        terminated = true;
                        break;
                    }
                    0xa001 => {
                        if reader != 0 || value == 0 {
                            exit(64);
                        }
                        reader = value;
                    }
                    0xa002 => {
                        if writer != 0 || value == 0 {
                            exit(64);
                        }
                        writer = value;
                    }
                    _ => (),
                }
            }
            if !terminated || (reader != 0 && reader == writer) {
                exit(64);
            }
            Channels { reader, writer }
        }
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn installer(stack: *const u64) -> ! {
        let mut channels = startup(stack);
        // A valid image name and known selector cannot confer sys-init's
        // launch authority. Denial must precede any argument-pointer access.
        let mut status = if call(0x23000, 0xa001, 0xc001, 0) != -13
            || call(0x26000, 0xf001, 0, 0) != -13
            || (cfg!(storage_inventory) && call(0x27010, 0xf102, 0, 0) != -13)
        {
            77
        } else if channels.reader == 0 || channels.writer == 0 {
            65
        } else {
            #[cfg(storage_gpt)]
            {
                gpt::run(&mut channels, call)
            }
            #[cfg(storage_claim)]
            {
                run_claim(&mut channels, call)
            }
            #[cfg(not(any(storage_claim, storage_gpt)))]
            {
                run(&mut channels)
            }
        };
        for endpoint in [channels.reader, channels.writer] {
            if endpoint != 0 && call(0x24003, endpoint, 0, 0) != 0 {
                status = 76;
            }
        }
        exit(status)
    }

    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo) -> ! {
        exit(78)
    }
}

#[cfg(all(test, not(storage_inventory)))]
mod tests {
    use super::*;

    struct Input<'a> {
        keys: &'a [u8],
        output: Vec<u8>,
        fail_write: bool,
    }

    impl Console for Input<'_> {
        fn write(&mut self, bytes: &[u8]) -> Result<(), ()> {
            if self.fail_write {
                return Err(());
            }
            self.output.extend_from_slice(bytes);
            Ok(())
        }
        fn read(&mut self) -> Result<Option<u8>, ()> {
            let next = self.keys.first().copied();
            if next.is_some() {
                self.keys = &self.keys[1..];
            }
            Ok(next)
        }
    }

    fn input(keys: &[u8]) -> Input<'_> {
        Input {
            keys,
            output: Vec::new(),
            fail_write: false,
        }
    }

    #[test]
    fn inventory_then_cancel_preserves_plain_narrow_output() {
        let mut console = input(b"1\r\n2");
        assert_eq!(run(&mut console), 0);
        assert_eq!(console.output, [MENU, INVENTORY].concat());
        assert!(console.output.iter().all(|b| b.is_ascii() && *b != 27));
        assert!(
            console
                .output
                .split(|b| *b == b'\n')
                .all(|line| line.len() <= 31)
        );
    }

    #[test]
    fn interruption_and_early_cancel_add_no_client_output() {
        for key in [3, b'2'] {
            let keys = [key];
            let mut console = input(&keys);
            assert_eq!(run(&mut console), 0);
            assert_eq!(console.output, MENU);
        }
    }

    #[test]
    fn missing_input_and_output_failure_are_errors() {
        let mut console = input(b"");
        assert_eq!(run(&mut console), 65);
        assert_eq!(console.output, MENU);
        console.fail_write = true;
        assert_eq!(run(&mut console), 74);
    }

    #[test]
    fn invalid_input_is_never_echoed() {
        let mut console = input(b"\x1b2");
        assert_eq!(run(&mut console), 0);
        assert_eq!(console.output, [MENU, INVALID].concat());
    }
}

#[cfg(all(test, storage_inventory, not(any(storage_claim, storage_gpt))))]
mod inventory_tests {
    use super::*;

    struct Input {
        bytes: std::collections::VecDeque<u8>,
        output: Vec<u8>,
    }
    impl Console for Input {
        fn write(&mut self, bytes: &[u8]) -> Result<(), ()> {
            self.output.extend_from_slice(bytes);
            Ok(())
        }
        fn read(&mut self) -> Result<Option<u8>, ()> {
            Ok(self.bytes.pop_front())
        }
    }
    fn input(raw: &[u8], keys: &[u8]) -> Input {
        Input {
            bytes: raw.iter().chain(keys).copied().collect(),
            output: Vec::new(),
        }
    }

    #[test]
    fn snapshot_and_repeated_observations_are_plain_and_bounded() {
        let raw = storage::fixture();
        let mut console = input(&raw, b"112");
        assert_eq!(run(&mut console), 0);
        let mut single = input(&raw, b"12");
        assert_eq!(run(&mut single), 0);
        assert_eq!(&console.output[..MENU.len()], MENU);
        assert_eq!(&single.output[..MENU.len()], MENU);
        assert_eq!(
            &console.output[MENU.len()..],
            [&single.output[MENU.len()..], &single.output[MENU.len()..]].concat()
        );
        assert!(console.output.iter().all(|b| b.is_ascii() && *b != 27));
        assert!(
            console
                .output
                .split(|b| *b == b'\n')
                .all(|line| line.len() <= 31)
        );
        assert!(
            String::from_utf8(single.output)
                .unwrap()
                .contains("id 0000000000000003\r\nbytes 67108864")
        );
    }

    #[test]
    fn protected_media_are_reported_without_offering_a_target() {
        let mut raw = storage::fixture();
        raw[105] |= 1;
        let mut console = input(&raw, b"12");
        assert_eq!(run(&mut console), 0);
        let text = String::from_utf8(console.output).unwrap();
        assert_eq!(text.matches("read-only yes\r\n").count(), 3);
        assert!(text.contains("pool testpool_zstd\r\n"));
        assert!(!text.contains("read-only no") && !text.contains("target"));
    }

    #[test]
    fn incomplete_or_ambiguous_snapshot_prevents_menu() {
        let raw = storage::fixture();
        let mut console = input(&raw[..111], b"");
        assert_eq!(run(&mut console), 65);
        assert!(console.output.is_empty());
        let mut alias = raw;
        alias[80..88].copy_from_slice(&raw[48..56]);
        let mut console = input(&alias, b"2");
        assert_eq!(run(&mut console), 65);
        assert!(console.output.is_empty());
    }

    #[test]
    fn cancel_and_interrupt_after_snapshot_are_safe() {
        let raw = storage::fixture();
        for key in [b'2', 3] {
            let mut console = input(&raw, &[key]);
            assert_eq!(run(&mut console), 0);
            assert_eq!(console.output, MENU);
        }
    }
}

#[cfg(all(test, storage_claim))]
mod claim_tests {
    use super::*;

    struct Input {
        bytes: std::collections::VecDeque<u8>,
        output: Vec<u8>,
        fail_write: bool,
    }
    impl Console for Input {
        fn write(&mut self, bytes: &[u8]) -> Result<(), ()> {
            if self.fail_write {
                return Err(());
            }
            self.output.extend_from_slice(bytes);
            Ok(())
        }
        fn read(&mut self) -> Result<Option<u8>, ()> {
            Ok(self.bytes.pop_front())
        }
    }

    fn input(raw: &[u8], keys: &[u8]) -> Input {
        Input {
            bytes: raw.iter().chain(keys).copied().collect(),
            output: Vec::new(),
            fail_write: false,
        }
    }

    const EXPECTED: [(u64, u64, u64, u64, i64); 16] = [
        (0x27012, 0xf103, 1, 1, -13),
        (0x27012, 0xf103, 2, 1, -13),
        (0x27012, 0xf102, 3, 1, -13),
        (0x27012, 0xf103, 3, 0, -116),
        (0x27012, 0xf103, 3, 1, 0xf104),
        (0x27012, 0xf103, 3, 1, -16),
        (0x27013, 0xf105, 2048, 512, -13),
        (0x27013, 0xf104, 2047, 512, -22),
        (0x27013, 0xf104, 2048, 511, -22),
        (0x27013, 0xf104, u64::MAX, 512, -22),
        (0x27013, 0xf104, 2048, 512, 512),
        (0x27013, 0xf104, 2048, 512, -9),
        (0x27014, 0xf104, 0, 0, 0),
        (0x27013, 0xf104, 2048, 512, -9),
        (0x27014, 0xf104, 0, 0, -9),
        (0x27012, 0xf103, 3, 1, -9),
    ];

    fn exercise(console: &mut Input, bad: Option<usize>) -> (u64, usize) {
        let mut at = 0;
        let status = run_claim(console, |op, cap, first, second| {
            let expected = EXPECTED[at];
            assert_eq!(
                (op, cap, first, second),
                (expected.0, expected.1, expected.2, expected.3)
            );
            let result = expected.4 ^ i64::from(bad == Some(at));
            at += 1;
            result
        });
        (status, at)
    }

    #[test]
    fn claim_sequence_checks_denials_completion_and_retirement_before_prompt() {
        let mut console = input(&storage::fixture(), b"2");
        assert_eq!(exercise(&mut console, None), (0, EXPECTED.len()));
        assert_eq!(console.output, CLAIM_READY);
    }

    #[test]
    fn any_unexpected_claim_reply_stops_without_success_or_replay() {
        for at in 0..EXPECTED.len() {
            let mut console = input(&storage::fixture(), b"2");
            assert_eq!(exercise(&mut console, Some(at)), (77, at + 1));
            assert!(console.output.is_empty());
        }
    }

    #[test]
    fn missing_ambiguous_or_protected_inventory_stops_before_claim() {
        let original = storage::fixture();
        let mut cases = vec![original[..111].to_vec()];
        let mut alias = original;
        alias[80..88].copy_from_slice(&original[48..56]);
        cases.push(alias.to_vec());
        let mut protected = original;
        protected[105] |= 1;
        cases.push(protected.to_vec());
        for raw in cases {
            let mut console = input(&raw, b"");
            assert_eq!(
                run_claim(&mut console, |_, _, _, _| panic!("unexpected claim")),
                65
            );
            assert!(console.output.is_empty());
        }
    }

    #[test]
    fn closing_requires_delivered_prompt_and_explicit_key() {
        for keys in [b"".as_slice(), b"3", b"1"] {
            let mut console = input(&storage::fixture(), keys);
            assert_eq!(exercise(&mut console, None), (65, EXPECTED.len()));
            assert_eq!(console.output, CLAIM_READY);
        }
        let mut console = input(&storage::fixture(), b"2");
        console.fail_write = true;
        assert_eq!(exercise(&mut console, None), (74, EXPECTED.len()));
        assert!(console.output.is_empty());
    }
}
