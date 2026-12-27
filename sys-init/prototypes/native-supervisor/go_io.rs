// SPDX-License-Identifier: BSD-2-Clause
//! AENFD001 development witness for the private read-only Go command exchange.
#![no_std]
#![no_main]

use core::arch::asm;

fn call(op: u64, holder: u64, arg: u64) -> (i64, u64, u64) {
    let (result, ready, kind);
    // SAFETY: ABI 2 accepts scalar arguments only for these operations. No
    // references cross the interrupt. Query also returns readiness and kind.
    unsafe {
        asm!("int 0x81", inlateout("rax") op => result,
            in("rdi") holder, in("rsi") arg, lateout("rdx") ready,
            lateout("rcx") _, lateout("r8") kind);
    }
    (result, ready, kind)
}

fn finish(code: u64) -> ! {
    call(0x20006, code, 0);
    loop {
        core::hint::spin_loop();
    }
}

fn require(ok: bool, code: u64) {
    if !ok {
        finish(code);
    }
}

const ADMISSION: &[u8] =
    b"request {\"version\":1,\"id\":\"readonly\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n";
#[cfg(not(command_runtime))]
const QUERY_A: &[u8] =
    b"request {\"version\":1,\"id\":\"a\",\"method\":\"query\",\"resource\":\"appearance\"}\n";
#[cfg(not(command_runtime))]
const QUERY_B: &[u8] =
    b"request {\"version\":1,\"id\":\"b\",\"method\":\"query\",\"resource\":\"appearance\"}\n";
const ADMITTED: &[u8] = b"{\"reply\":{\"version\":1,\"id\":\"readonly\",\"status\":\"ok\",\"result\":{\"read_only\":true}}}\n";
#[cfg(not(command_runtime))]
const ANSWER: &[u8] = b"{\"reply\":{\"version\":1,\"id\":\"a\",\"status\":\"ok\",\"result\":{\"generation\":\"one\"}}}\n";
#[cfg(not(command_runtime))]
const BAD: &[u8] = b"{\"reply\":{\"version\":1,\"id\":\"wrong\",\"status\":\"ok\"}}\n";
fn expect(handle: u64, offset: &mut u64, text: &[u8]) {
    for &byte in text {
        let mut actual = -11;
        for _ in 0..100_000 {
            actual = call(0x20009, handle, (1 << 32) | *offset).0;
            if actual != -11 {
                break;
            }
            call(0x1fffe, 0, 0);
        }
        require(actual == i64::from(byte), 4145);
        *offset += 1;
    }
}
fn reply(handle: u64, text: &[u8]) {
    for &byte in text {
        let mut result = -11;
        for _ in 0..100_000 {
            result = call(0x20008, handle, u64::from(byte)).0;
            if result != -11 {
                break;
            }
            call(0x1fffe, 0, 0);
        }
        require(result == 0, 4152);
    }
}

#[unsafe(no_mangle)]
#[unsafe(link_section = ".text.entry")]
pub extern "C" fn _start(abi: u64, factory: u64) -> ! {
    require(abi == 2 && factory == 0xa001, 4140);
    require(call(0x20000, 0, 0).0 == -13, 4141);
    let mut previous = 0;
    for _ in 0..2 {
        let worker = call(0x20000, factory, 0).0;
        require(worker > 0 && worker as u64 != previous, 4142);
        let handle = worker as u64;
        if previous != 0 {
            require(call(0x20009, previous, 1 << 32).0 == -9, 4143);
        }
        let mut offset = 0;
        #[cfg(command_runtime)]
        {
            // First launch leaves stdin open with no admission. The watchdog
            // must cancel and join the reader before the final worker message.
            reply(handle, if previous == 0 { &[1] } else { &[2] });
            expect(handle, &mut offset, ADMISSION);
            if previous != 0 {
                reply(handle, b"{\"connection_profile\":{}}\n");
                reply(handle, ADMITTED);
                expect(handle, &mut offset, b"request {\"version\":1,\"id\":\"one\",\"method\":\"query\",\"resource\":\"files\"}\n");
                reply(handle, b"{\"echo\":{\"message\":\"unsolicited\"}}\n");
                reply(handle, b"{\"reply\":{\"result\":{\"integer\":9007199254740993},\"id\":\"one\",\"status\":\"ok\",\"version\":1}}\n");
                require(call(0x20008, handle, 256).0 == 0, 4153);
            }
        }
        #[cfg(not(command_runtime))]
        {
            expect(handle, &mut offset, ADMISSION);
            reply(handle, ADMITTED);
            expect(handle, &mut offset, QUERY_A);
            reply(handle, ANSWER);
            expect(handle, &mut offset, QUERY_B);
            reply(handle, BAD);
            require(call(0x20008, handle, 256).0 == 0, 4153);
        }
        // Go never claims readiness. Query encodes a normal exit as status+1.
        for _ in 0..100_000 {
            if call(0x20001, handle, 0).0 != 0 {
                break;
            }
            call(0x1fffe, 0, 0);
        }
        require(call(0x20001, handle, 0) == (1, 0, 1), 4144);
        expect(handle, &mut offset, b"Go on Aether\n");
        require(call(0x20009, handle, (1 << 32) | offset).0 == 256, 4146);
        require(call(0x20009, handle, 2 << 32).0 == 256, 4154);
        require(call(0x20008, handle, 0).0 == -32, 4147);
        require(call(0x20002, handle, 0).0 == 0, 4148);
        require(call(0x20001, handle, 0).0 == -9, 4149);
        require(call(0x20009, handle, 1 << 32).0 == -9, 4150);
        previous = handle;
    }
    finish(100)
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    finish(4151)
}
