// SPDX-License-Identifier: BSD-2-Clause
//! One private ABI26 storage operation. No client paths or mount authority.
#![no_std]
#![no_main]

fn call(op: u64, a: u64, b: u64, c: u64, d: u64) -> (i64, u64) {
    let status: i64;
    let writer: u64;
    let kind: u64;
    // SAFETY: all calls use local scalar handles. Only transfer borrows memory,
    // an initialized region record held through the synchronous call below.
    unsafe {
        core::arch::asm!("int 0x81", inlateout("rax") op => status,
            inlateout("rdi") a => _, inlateout("rsi") b => _,
            inlateout("rdx") c => writer, inlateout("r10") d => _,
            inlateout("r8") 0u64 => kind, inlateout("r9") 0u64 => _,
            lateout("rcx") _, lateout("r11") _);
    }
    // Channel creation returns the writer in RDX. Query reports kind in R8.
    (status, if op == 0x24000 { writer } else { kind })
}

fn finish(code: u64) -> ! {
    call(0x20006, code, 0, 0, 0);
    loop {
        core::hint::spin_loop();
    }
}

fn check(ok: bool) {
    if !ok {
        finish(401);
    }
}

fn byte(worker: u64, offset: u64) -> u8 {
    let n = call(0x20003, worker, offset, 0, 0).0;
    check((0..=255).contains(&n));
    n as u8
}

#[unsafe(no_mangle)]
#[unsafe(link_section = ".text.entry")]
pub extern "C" fn _start(abi: u64, factory: u64, block: u64) -> ! {
    check((abi, factory, block) == (26, 0xa001, 0xf101));
    let request = call(0x24000, 0xd001, 0, 0, 0);
    let reply = call(0x24000, 0xd001, 0, 0, 0);
    check(request.0 > 0 && reply.0 > 0);
    let worker = call(0x20008, factory, 0, request.0 as u64, reply.1).0;
    check(worker > 0);
    let worker = worker as u64;
    let cold = cfg!(root_read);
    let expected = match (cfg!(root_install), cold) {
        (true, true) => b'K',
        (true, false) => b'P',
        (false, true) => b'V',
        (false, false) => b'C',
    };
    let region = [0u64, 520192, if cold { 1 } else { 7 }];
    check(call(0x27005, block, worker, region.as_ptr() as u64, 24).0 == 0);
    // The operation is fixed by the sealed image. No requests can follow.
    check(call(0x24003, request.1, 0, 0, 0).0 == 0);
    check(call(0x24003, reply.0 as u64, 0, 0, 0).0 == 0);
    for _ in 0..1_000_000 {
        let state = call(0x20001, worker, 0, 0, 0);
        if state.0 == 0 {
            call(0x1fffe, 0, 0, 0, 0);
            continue;
        }
        check(state == (1, 1));
        let mut ids = [0u64; 2];
        for row in 0..21 {
            let at = row * 8;
            let tag = byte(worker, at);
            match row {
                0 => check(tag == b'B'),
                1 => check(tag == b'T'),
                2 => check(tag == b'I'),
                3 => check(tag == expected),
                20 => check(tag == b'R' && byte(worker, at + 1) == 0),
                _ => ids[((row - 4) / 8) as usize] |= (tag as u64) << (8 * ((row - 4) % 8)),
            }
        }
        check(ids[0] != 0 && ids[1] != 0 && ids[0] != ids[1]);
        check(call(0x20003, worker, 168, 0, 0).0 == -11);
        check(call(0x20002, worker, 0, 0, 0).0 == 0);
        check(call(0x20001, worker, 0, 0, 0).0 == -9);
        finish(100);
    }
    finish(402)
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    finish(403)
}
