// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
#![allow(unused_attributes)]
use core::arch::asm;
use filesystem_client::Client;
use filesystem_service::channel::Framed;
#[path = "../../sys-init/prototypes/native-filesystem-session/desktop_file.rs"]
mod loader;
#[allow(dead_code)]
#[path = "../../sys-init/prototypes/native-filesystem-session/af07_transport.rs"]
mod transport;

struct NativeStage;
fn call(op: u64, a: u64, b: u64, c: u64, d: u64, e: u64) -> i64 {
    let result: i64;
    // SAFETY: synchronous kernel call with scalar arguments or a borrowed slice
    // retained until the trap returns. All reserved operands are zeroed.
    unsafe {
        asm!("int 0x81", inlateout("rax") op => result,
            inlateout("rdi") a => _, in("rsi") b, inlateout("rdx") c => _,
            inlateout("r10") d => _, inlateout("r8") e => _, in("r9") 0u64,
            lateout("rcx") _, lateout("r11") _);
    }
    result
}
impl loader::Staging for NativeStage {
    fn begin(&mut self, size: u64) -> i64 {
        call(0x2300c, 0xa001, size, 0, 0, 0)
    }
    fn append(&mut self, grant: u64, offset: u64, bytes: &[u8]) -> i64 {
        call(
            0x2300d,
            0xa001,
            grant,
            bytes.as_ptr() as u64,
            bytes.len() as u64,
            offset,
        )
    }
    fn seal(&mut self, grant: u64) -> i64 {
        call(0x2300e, 0xa001, grant, 0, 0, 0)
    }
    fn revoke(&mut self, grant: u64) -> i64 {
        call(0x2300f, 0xa001, grant, 0, 0, 0)
    }
}
#[unsafe(no_mangle)]
pub extern "C" fn stage_file(reader: u64, writer: u64) -> i64 {
    let endpoints = match transport::Endpoints::new(transport::native::Native, reader, writer) {
        Ok(value) => value,
        Err(_) => return -22,
    };
    match Client::connect(Framed(endpoints), 1, 3) {
        Ok(mut client) => loader::stage(&mut client, &mut NativeStage, b"thread")
            .map(|grant| grant as i64)
            .unwrap_or_else(|error| error),
        Err(failure) => {
            if failure.cleanup != [0, 0] {
                -5
            } else {
                -13
            }
        }
    }
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // The caller cannot continue with an uncertain snapshot or connection.
    let _ = call(0x1003c, 221, 0, 0, 0, 0);
    loop {
        unsafe {
            asm!("ud2", options(noreturn));
        }
    }
}
