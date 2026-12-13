// SPDX-License-Identifier: BSD-2-Clause
//! Bounded loopback launcher. Startup and terminal readiness are separate checks.
#![no_std]
#![no_main]

use core::arch::asm;

#[repr(C)]
struct Args {
    argc: u64,
    envc: u64,
    strings: [[u8; 32]; 8],
}

fn args(mode: &[u8]) -> Args {
    let mut args = Args {
        argc: 2,
        envc: 0,
        strings: [[0; 32]; 8],
    };
    args.strings[0][0] = b'n';
    args.strings[1][..mode.len()].copy_from_slice(mode);
    args
}

fn call(op: u64, cap: u64, a: u64, b: u64, c: u64, d: u64, e: u64) -> (i64, u64, u64) {
    let (result, extra, kind);
    // int81 copies arguments synchronously. All supplied buffers stay live until
    // return. The native trap may change RAX, RDX, R8 and RCX.
    unsafe {
        asm!("int 0x81", inlateout("rax") op => result, in("rdi") cap,
             in("rsi") a, inlateout("rdx") b => extra, in("r10") c,
             inlateout("r8") d => kind, in("r9") e, lateout("rcx") _,
             options(nostack));
    }
    (result, extra, kind)
}

fn ctl(op: u64, cap: u64) -> (i64, u64, u64) {
    call(op, cap, 0, 0, 0, 0, 0)
}

fn end(status: u64) -> ! {
    ctl(0x20006, status);
    loop {
        core::hint::spin_loop();
    }
}

fn check(ok: bool, status: u64) {
    if !ok {
        end(status);
    }
}

fn now() -> u64 {
    let ticks = ctl(0x25000, 0xe001).0;
    check(ticks >= 0, 614);
    ticks as u64
}

fn ready(handle: u64) {
    let deadline = now() + 100;
    loop {
        let state = ctl(0x20001, handle);
        check(state.0 >= 0, 611);
        if state.1 == 1 {
            return;
        }
        check(state.0 == 0 && now() < deadline, 612);
        ctl(0x1fffe, 0);
    }
}

fn terminal(handle: u64, expected: i64) {
    let deadline = now() + 2800;
    loop {
        let state = ctl(0x20001, handle);
        if state.0 != 0 {
            check(state.0 == expected + 1 && state.2 == 1, 613);
            return;
        }
        check(now() < deadline, 615);
        ctl(0x1fffe, 0);
    }
}

#[unsafe(no_mangle)]
#[unsafe(link_section = ".text.entry")]
pub extern "C" fn _start(abi: u64, factory: u64, service: u64, client: u64, channels: u64) -> ! {
    check(
        abi == 6
            && factory == 0xa001
            && service == 0xc001
            && client == 0xc002
            && channels == 0xd001,
        601,
    );
    let server_args = args(b"service");
    check(
        call(
            0x23000,
            factory,
            client,
            0,
            &server_args as *const Args as u64,
            0,
            0,
        )
        .0 == -13,
        602,
    );
    let request = ctl(0x24000, channels);
    let response = ctl(0x24000, channels);
    check(
        request.0 == 0xd1000101 && response.0 == 0xd1010101 && ctl(0x24000, channels).0 == -16,
        603,
    );
    let server = call(
        0x23002,
        factory,
        service,
        0,
        &server_args as *const Args as u64,
        request.0 as u64,
        response.1,
    )
    .0 as u64;
    check(
        server == 0xb0000101
            && ctl(0x24003, request.0 as u64).0 == -13
            && ctl(0x24003, response.1).0 == -13,
        604,
    );
    ready(server);
    let client_args = args(b"client");
    let user = call(
        0x23002,
        factory,
        client,
        1,
        &client_args as *const Args as u64,
        response.0 as u64,
        request.1,
    )
    .0 as u64;
    check(
        user == 0xb0000102
            && ctl(0x24003, response.0 as u64).0 == -13
            && ctl(0x24003, request.1).0 == -13,
        605,
    );
    ready(user);
    terminal(user, 29);
    terminal(server, 17);
    check(
        ctl(0x20002, user).0 == 0 && ctl(0x20002, server).0 == 0,
        606,
    );
    let probe_args = args(b"probe");
    let probe = call(
        0x23000,
        factory,
        client,
        1,
        &probe_args as *const Args as u64,
        0,
        0,
    )
    .0 as u64;
    check(probe == 0xb0000202, 607);
    terminal(probe, 33);
    check(ctl(0x20002, probe).0 == 0, 608);
    end(100)
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    end(699)
}
