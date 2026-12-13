// SPDX-License-Identifier: BSD-2-Clause
//! Plain serial installer entry for the explicitly admitted ABI22 experiment.
#![cfg_attr(not(test), no_std)]
#![cfg_attr(not(test), no_main)]

const MENU: &[u8] = b"Aether installer\r\n1. Disk inventory\r\n2. Cancel\r\nChoice> ";
const INVENTORY: &[u8] = b"\r\n[BLOCKED] No disk inventory\r\nChoice> ";
const INVALID: &[u8] = b"\r\nChoose 1 or 2\r\nChoice> ";

trait Console {
    fn write(&mut self, bytes: &[u8]) -> Result<(), ()>;
    fn read(&mut self) -> Result<Option<u8>, ()>;
}

fn run(console: &mut impl Console) -> u64 {
    if console.write(MENU).is_err() {
        return 74;
    }
    loop {
        let output = match console.read() {
            Ok(Some(b'2' | 3)) => return 0,
            Ok(Some(b'1')) => INVENTORY,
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
        let mut status =
            if call(0x23000, 0xa001, 0xc001, 0) != -13 || call(0x26000, 0xf001, 0, 0) != -13 {
                77
            } else if channels.reader == 0 || channels.writer == 0 {
                65
            } else {
                run(&mut channels)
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

#[cfg(test)]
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
