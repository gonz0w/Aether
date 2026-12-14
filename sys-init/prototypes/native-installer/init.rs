// SPDX-License-Identifier: BSD-2-Clause
//! ABI22 single-client serial supervisor. Build with scripts/native_installer.py.
#![cfg_attr(not(test), no_std, no_main)]

#[allow(dead_code)]
mod lifecycle;
use lifecycle::Native;
use lifecycle::connection_owner::{Connection as Owned, Role};
use lifecycle::service_owner::Identity;

#[cfg(test)]
mod tests;
#[cfg(test)]
use tests::call;

const UART: u64 = 0xf001;
const EVENTS: u64 = 0xe002;
const CHILD: u64 = 0x3100_0000_0000_0001;

#[repr(C)]
struct Args {
    argc: u64,
    envc: u64,
    strings: [[u8; 32]; 8],
}

// The existing command adapter borrows handles without transferring ownership.
struct Connection {
    reader: u64,
    writer: u64,
    child: u64,
}

#[cfg(not(test))]
fn call(op: u64, cap: u64, a: u64, b: u64, c: u64, d: u64, e: u64) -> (i64, u64, u64) {
    let (status, extra, kind);
    // ABI22 copies arguments and up to 16 stream bytes synchronously. All
    // buffers stay live for the call. No pointer is retained across a park.
    unsafe {
        core::arch::asm!("int 0x81", inlateout("rax") op => status, in("rdi") cap,
            in("rsi") a, inlateout("rdx") b => extra, in("r10") c,
            inlateout("r8") d => kind, in("r9") e, lateout("rcx") _, options(nostack));
    }
    (status, extra, kind)
}

fn ctl(op: u64, cap: u64) -> (i64, u64, u64) {
    call(op, cap, 0, 0, 0, 0, 0)
}

fn write(mut bytes: &[u8]) -> bool {
    for _ in 0..1024 {
        if bytes.is_empty() {
            return true;
        }
        match call(
            0x26001,
            UART,
            bytes.as_ptr() as u64,
            bytes.len() as u64,
            0,
            0,
            0,
        )
        .0
        {
            n if n > 0 && n as usize <= bytes.len() => bytes = &bytes[n as usize..],
            -11 => {
                ctl(0x1fffe, 0);
            }
            _ => return false,
        }
    }
    false
}

// Forward at most one pending input byte. After cancellation, drain through
// EOF and confirm the matching exit before reporting the outcome.
fn relay(io: Connection) -> bool {
    let mut cancel = false;
    let mut pending = None;
    let mut displayed = false;
    loop {
        let (status, sequence, tick) = ctl(0x2a000, EVENTS);
        if status != 0 || tick >= 2000 {
            return false;
        }
        let mut bytes = [0u8; 16];
        let n = call(0x24001, io.reader, bytes.as_mut_ptr() as u64, 16, 0, 0, 0).0;
        match n {
            1..=16 => {
                if !write(&bytes[..n as usize]) {
                    return false;
                }
                displayed = true;
                continue;
            }
            0 => {
                let (exit, _, kind) = ctl(0x20001, io.child);
                if exit != 0 {
                    return displayed && cancel && exit == 1 && kind == 1;
                }
            }
            -11 if !cancel => {
                if pending.is_none() {
                    let mut byte = 0u8;
                    match call(0x26000, UART, &mut byte as *mut u8 as u64, 1, 0, 0, 0).0 {
                        1 => {
                            if matches!(byte, b'2' | 3) && !write(b"\r\n") {
                                return false;
                            }
                            pending = Some(byte);
                        }
                        -11 => (),
                        _ => return false,
                    }
                }
                if let Some(byte) = pending {
                    match call(0x24002, io.writer, &byte as *const u8 as u64, 1, 0, 0, 0).0 {
                        1 => {
                            pending = None;
                            cancel = matches!(byte, b'2' | 3);
                            continue;
                        }
                        -11 => (),
                        _ => return false,
                    }
                }
            }
            -11 => (),
            _ => return false,
        }
        // Observe before scanning to cover publication between scan and park.
        if call(0x2a001, EVENTS, sequence, 2000, 0, 0, 0).0 != 0 {
            return false;
        }
    }
}

#[cfg(storage_inventory)]
fn inspect() -> Result<[u8; 112], ()> {
    const QUERY: u64 = 0xf102;
    let mut bytes = [0u8; 112];
    let n = call(0x27010, QUERY, bytes.as_mut_ptr() as u64, 112, 0, 0, 0).0;
    if ctl(0x27011, QUERY).0 != 0 || ctl(0x27010, QUERY).0 != -9 || n != 112 {
        return Err(());
    }
    Ok(bytes)
}

#[cfg(storage_inventory)]
fn deliver(writer: u64, mut bytes: &[u8]) -> bool {
    for _ in 0..1024 {
        let count = bytes.len().min(16);
        match call(
            0x24002,
            writer,
            bytes.as_ptr() as u64,
            count as u64,
            0,
            0,
            0,
        )
        .0
        {
            n if n > 0 && n as usize <= count => {
                bytes = &bytes[n as usize..];
                if bytes.is_empty() {
                    return true;
                }
            }
            -11 => {
                ctl(0x1fffe, 0);
            }
            _ => return false,
        }
    }
    false
}

fn session() -> Result<bool, ()> {
    #[cfg(storage_inventory)]
    let snapshot = inspect()?;
    let mut args = Args {
        argc: 1,
        envc: 0,
        strings: [[0; 32]; 8],
    };
    args.strings[0][..9].copy_from_slice(b"installer");
    let mut native = Native {
        factory: 0xa001,
        images: [0xc001, 0, 0],
        startup: args,
    };
    let mut id = Identity::new();
    let mut owner = Owned::new(&mut id, Role::Runner, 1);
    let started = owner.start(&mut native);
    let key = owner.key();
    let mut cancelled = false;
    if started.is_ok() {
        let io = lifecycle::borrowed(&owner);
        let ready = io.child == CHILD;
        #[cfg(storage_inventory)]
        let ready = ready && deliver(io.writer, &snapshot);
        cancelled = ready && relay(io);
        // A stop request observes first and never replays a completed exit.
        if !cancelled {
            owner.request_stop(&mut native, &key).map_err(|_| ())?;
        }
        let terminal = owner
            .observe(&mut native, &key)
            .map_err(|_| ())?
            .ok_or(())?;
        cancelled &= terminal.kind == 1 && terminal.detail == 0;
    }
    // On known admission failure the owner still holds all untransferred ends.
    owner.cleanup(&mut native, &key).map_err(|_| ())?;
    if owner.resources() != ([false; 2], [false; 2], false)
        || (started.is_ok() && ctl(0x20001, CHILD).0 != -9)
    {
        return Err(());
    }
    Ok(cancelled)
}

#[cfg(not(test))]
#[unsafe(no_mangle)]
#[unsafe(link_section = ".text.entry")]
pub extern "C" fn _start(
    abi: u64,
    factory: u64,
    first: u64,
    second: u64,
    channels: u64,
    third: u64,
) -> ! {
    if (abi, factory, first, second, channels, third)
        != (22, 0xa001, 0xc001, 0xc002, 0xd001, 0xc003)
    {
        end(1);
    }
    let message: &[u8] = match session() {
        #[cfg(storage_claim)]
        Ok(true) => b"[OK] Claim session closed\r\n",
        #[cfg(storage_gpt)]
        Ok(true) => b"[OK] GPT session closed\r\n",
        #[cfg(not(any(storage_claim, storage_gpt)))]
        Ok(true) => b"[CANCELLED] Installer closed\r\n",
        Ok(false) => b"\r\n[FAILED] Installer stopped\r\n",
        Err(()) => end(2),
    };
    if write(message) && ctl(0x26002, UART).0 == 0 {
        ctl(0x2a002, 0xf002);
    }
    end(3)
}

fn end(_: u64) -> ! {
    #[cfg(test)]
    panic!("unexpected owner failure");
    // Never report success or retry an uncertain close, reclaim or halt.
    #[cfg(not(test))]
    unsafe {
        core::arch::asm!("ud2", options(noreturn))
    }
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    end(4)
}
