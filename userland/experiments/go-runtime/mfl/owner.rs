// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
#![no_main]
use core::arch::asm;
#[repr(C)]
struct Args {
    argc: u64,
    envc: u64,
    strings: [[u8; 32]; 8],
}
fn call(op: u64, a: u64, b: u64, c: u64, d: u64, e: u64, f: u64) -> (i64, u64, u64) {
    let (r, x, k);
    unsafe {
        asm!("int 0x81",inlateout("rax")op=>r,in("rdi")a,in("rsi")b,inlateout("rdx")c=>x,in("r10")d,inlateout("r8")e=>k,in("r9")f,lateout("rcx")_,options(nostack));
    }
    (r, x, k)
}
fn ctl(op: u64, h: u64) -> (i64, u64, u64) {
    call(op, h, 0, 0, 0, 0, 0)
}
fn end(code: u64) -> ! {
    ctl(0x20006, code);
    loop {
        core::hint::spin_loop();
    }
}
fn check(ok: bool, code: u64) {
    if !ok {
        end(code)
    }
}
fn launch(factory: u64, image: u64, slot: u64, reader: u64, writer: u64) -> u64 {
    let mut args = Args {
        argc: 1,
        envc: 0,
        strings: [[0; 32]; 8],
    };
    args.strings[0][..3].copy_from_slice(b"mfl");
    let h = call(
        0x23002,
        factory,
        image,
        slot,
        &args as *const Args as u64,
        reader,
        writer,
    )
    .0;
    check(h > 0, 4141);
    check(
        ctl(0x24003, reader).0 == -13 && ctl(0x24003, writer).0 == -13,
        4142,
    );
    h as u64
}
#[unsafe(no_mangle)]
#[unsafe(link_section = ".text.entry")]
pub extern "C" fn _start(
    abi: u64,
    factory: u64,
    go: u64,
    peer: u64,
    channels: u64,
    third: u64,
) -> ! {
    check(
        (abi, factory, go, peer, channels, third) == (17, 0xa001, 0xc001, 0xc002, 0xd001, 0xc003),
        4140,
    );
    let mut previous = [0u64; 2];
    for _ in 0..3 {
        let req = ctl(0x24000, channels);
        let rep = ctl(0x24000, channels);
        check(req.0 > 0 && rep.0 > 0, 4143);
        let children = [
            launch(factory, peer, 0, req.0 as u64, rep.1),
            launch(factory, go, 1, rep.0 as u64, req.1),
        ];
        for h in previous {
            if h != 0 {
                check(ctl(0x20001, h).0 == -9, 4144)
            }
        }
        let mut ended = [false; 2];
        for _ in 0..100000 {
            for i in 0..2 {
                if ended[i] {
                    continue;
                }
                let s = ctl(0x20001, children[i]);
                if s.0 != 0 {
                    check(s.0 == 1 && s.2 == 1, 4145);
                    check(ctl(0x20002, children[i]).0 == 0, 4146);
                    check(ctl(0x20001, children[i]).0 == -9, 4147);
                    ended[i] = true;
                }
            }
            if ended == [true; 2] {
                break;
            }
            ctl(0x1fffe, 0);
        }
        check(ended == [true; 2], 4148);
        previous = children;
    }
    end(100)
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    end(4149)
}
