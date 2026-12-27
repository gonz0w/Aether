// SPDX-License-Identifier: BSD-2-Clause
//! Native entry and copied transport for the opt-in network experiments.
#![no_std]
#![no_main]

use core::arch::{asm, global_asm};

#[cfg(desktop_network)]
mod desktop_startup;
#[cfg(virtio_net)]
mod virtio;

#[cfg(virtio_net)]
const fn channel(index: u64, endpoint: u64) -> u64 {
    0xd1000100 | ((index + if cfg!(desktop_network) { 12 } else { 0 }) << 16) | endpoint
}

global_asm!(
    ".section .text.entry,\"ax\"",
    ".global _start",
    "_start:",
    "mov rdi, rsp",
    "and rsp, -16",
    "call worker",
    "ud2"
);

fn raw(op: u64, cap: u64, a: u64, b: u64, c: u64, d: u64, e: u64) -> i64 {
    let result;
    // The synchronous trap copies bounded bytes. Rust references and local
    // buffers stay live until return. Do not use nomem or readonly here.
    unsafe {
        asm!("int 0x81", inlateout("rax") op => result, in("rdi") cap,
             in("rsi") a, inlateout("rdx") b => _, in("r10") c,
             inlateout("r8") d => _, in("r9") e, lateout("rcx") _,
             options(nostack));
    }
    result
}

fn call(op: u64, cap: u64, a: u64, b: u64) -> i64 {
    raw(op, cap, a, b, 0, 0, 0)
}

fn exit(status: u8) -> ! {
    call(0x1003c, status as u64, 0, 0);
    // Successful exit never returns. Trap if a changed ABI unexpectedly does.
    unsafe { asm!("ud2", options(noreturn)) }
}

fn check(ok: bool, status: u8) {
    if !ok {
        exit(status);
    }
}

fn yield_now() {
    check(call(0x1fffe, 0, 0, 0) == 0, 180);
}

struct Startup {
    mode: u8,
    reader: u64,
    writer: u64,
    #[cfg(any(
        all(service, not(virtio_net)),
        all(tcp_link, not(service), not(socket_client))
    ))]
    seed: u64,
}

#[cfg(not(desktop_network))]
fn startup(stack: *const u64) -> Startup {
    // The kernel supplies an immutable startup record in the sixteen-page main
    // stack. Validate its fixed address and bounded argc/env/aux layout before
    // following any pointer. Only the admitted argument and AT_RANDOM are read.
    unsafe {
        check(stack as u64 == 0x0800c000 && *stack == 2, 181);
        let mode_address = *stack.add(2);
        check(mode_address == 0x0800e120 && *stack.add(3) == 0, 181);
        let mode = *(mode_address as *const u8);
        check(*stack.add(4) == 0, 181);
        let mut index = 5;
        let (mut reader, mut writer, mut random) = (0, 0, 0);
        loop {
            check(index < 96, 181);
            let tag = *stack.add(index);
            if tag == 0 {
                check(*stack.add(index + 1) == 0, 181);
                break;
            }
            let value = *stack.add(index + 1);
            match tag {
                25 => {
                    check(random == 0 && value == 0x0800e080, 181);
                    random = value;
                }
                0xa001 => {
                    check(reader == 0, 181);
                    reader = value;
                }
                0xa002 => {
                    check(writer == 0, 181);
                    writer = value;
                }
                _ => (),
            }
            index += 2;
        }
        check(random != 0, 181);
        Startup {
            mode,
            reader,
            writer,
            #[cfg(any(
                all(service, not(virtio_net)),
                all(tcp_link, not(service), not(socket_client))
            ))]
            seed: u64::from_le_bytes(*(random as *const [u8; 8])),
        }
    }
}

#[cfg(desktop_network)]
fn startup(stack: *const u64) -> Startup {
    check(stack as u64 == desktop_startup::STACK, 181);
    let mode = if cfg!(service) {
        b's'
    } else if cfg!(socket_client) {
        b'u'
    } else {
        b'c'
    };
    // The kernel maps this fixed stack and data page before the image starts.
    // Validate the complete bounded record before reading entropy.
    let decoded = unsafe {
        desktop_startup::decode(
            &*(stack as *const [u64; 64]),
            &*(desktop_startup::STRINGS as *const [u8; 4]),
            mode,
        )
    }
    .unwrap_or_else(|_| exit(181));
    Startup {
        mode: decoded.mode,
        reader: decoded.reader,
        writer: decoded.writer,
        #[cfg(all(tcp_link, not(service), not(socket_client)))]
        seed: unsafe { u64::from_le_bytes(*(desktop_startup::RANDOM as *const [u8; 8])) },
    }
}

struct Input {
    cap: u64,
    frame: [u8; 16],
    used: usize,
}

impl Input {
    fn new(cap: u64) -> Self {
        Self {
            cap,
            frame: [0; 16],
            used: 0,
        }
    }

    fn receive_or_eof(&mut self) -> Result<Option<[u8; 16]>, ()> {
        let remaining = &mut self.frame[self.used..];
        let count = call(
            0x24001,
            self.cap,
            remaining.as_mut_ptr() as u64,
            remaining.len() as u64,
        );
        if count == -11 {
            yield_now();
            return Ok(None);
        }
        if count == 0 {
            check(self.used == 0, 182);
            return Err(());
        }
        check(count > 0 && count as usize <= remaining.len(), 182);
        self.used += count as usize;
        if self.used == self.frame.len() {
            self.used = 0;
            return Ok(Some(self.frame));
        }
        Ok(None)
    }

    fn receive(&mut self) -> Option<[u8; 16]> {
        match self.receive_or_eof() {
            Ok(frame) => frame,
            Err(()) => exit(182),
        }
    }
}

#[cfg(not(ipv4_link))]
fn send(cap: u64, frame: [u8; 16]) {
    let mut used = 0;
    while used < frame.len() {
        let count = call(
            0x24002,
            cap,
            frame[used..].as_ptr() as u64,
            (frame.len() - used) as u64,
        );
        if count == -11 {
            yield_now();
        } else {
            check(count > 0 && count as usize <= frame.len() - used, 183);
            used += count as usize;
        }
    }
}

fn close(cap: u64) {
    check(call(0x24003, cap, 0, 0) == 0, 184);
    check(call(0x24003, cap, 0, 0) == -13, 184);
}

#[cfg(not(virtio_net))]
fn denied_clock() {
    check(call(0x25000, 0xe001, 0, 0) == -13, 185);
    check(call(0x25000, 0xd1000101, 0, 0) == -13, 185);
}

#[unsafe(no_mangle)]
pub extern "C" fn worker(stack: *const u64) -> ! {
    let start = startup(stack);
    #[cfg(virtio_net)]
    virtio::run(start);
    #[cfg(not(virtio_net))]
    loopback(start)
}

#[cfg(not(virtio_net))]
fn loopback(start: Startup) -> ! {
    if start.mode == b'p' {
        check(start.reader == 0 && start.writer == 0, 186);
        denied_clock();
        for stale in [0xd1000101, 0xd1000102, 0xd1010101, 0xd1010102] {
            check(call(0x24003, stale, 0, 0) == -13, 186);
        }
        exit(33);
    }
    check(start.reader != 0 && start.writer != 0, 187);
    check(call(0x24003, start.reader ^ 3, 0, 0) == -13, 187);
    check(call(0x24003, start.writer ^ 3, 0, 0) == -13, 187);
    check(call(0x25001, 0xe001, 0, 0) == -13, 187);
    let mut input = Input::new(start.reader);

    #[cfg(service)]
    let result = {
        check(start.mode == b's', 188);
        check(call(0x25000, 0xe001, 0, 0) == -13, 188);
        check(call(0x25001, start.reader, 0, 0) == -13, 188);
        for field in 0..5 {
            check(
                raw(
                    0x25000,
                    start.reader,
                    (field == 0) as u64,
                    (field == 1) as u64,
                    (field == 2) as u64,
                    (field == 3) as u64,
                    (field == 4) as u64,
                ) == -22,
                188,
            );
        }
        let mut previous = 0;
        check(call(0x20004, 0, 0, 0) == 0, 188);
        aether_network::service::run(
            start.seed,
            || {
                let ticks = call(0x25000, start.reader, 0, 0);
                check(ticks >= 0 && ticks as u64 >= previous, 189);
                previous = ticks as u64;
                previous
            },
            || input.receive(),
            |frame| send(start.writer, frame),
        )
    };

    #[cfg(not(service))]
    let result = {
        check(start.mode == b'c', 190);
        denied_clock();
        check(call(0x25000, start.reader, 0, 0) == -13, 190);
        check(call(0x20004, 0, 0, 0) == 0, 190);
        aether_network::client::run(|frame| {
            send(start.writer, frame);
            loop {
                if let Some(reply) = input.receive() {
                    break reply;
                }
            }
        })
    };

    if let Err(status) = result {
        exit(status);
    }
    close(start.reader);
    close(start.writer);
    exit(if cfg!(service) { 17 } else { 29 });
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    exit(199)
}
