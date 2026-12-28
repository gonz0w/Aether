// SPDX-License-Identifier: BSD-2-Clause
#[cfg(all(owner_control_host_trap, test, not(target_os = "none")))]
use super::host_trap::Native;
use super::{AppControl, Control, Status};
#[cfg(target_os = "none")]
use af07_transport::native::Native;
#[cfg(not(owner_control_host_trap))]
use core::arch::asm;
#[cfg(not(owner_control_host_trap))]
#[inline(never)]
fn call(op: u64, args: [u64; 6]) -> Status {
    let status: i64;
    let second: u64;
    let third: u64;
    // SAFETY: fixed ABI30 scalar arguments or synchronous borrows supplied only
    // by the typed methods below. No buffer survives return; all three outputs
    // and volatile rcx/r11 clobbers are explicit. No nomem/preserves_flags claim.
    unsafe {
        asm!("int 0x81",inlateout("rax")op=>status,in("rdi")args[0],in("rsi")args[1],
            inlateout("rdx")args[2]=>second,in("r10")args[3],inlateout("r8")args[4]=>third,
            in("r9")args[5],lateout("rcx")_,lateout("r11")_);
    }
    (status, second, third)
}
#[cfg(all(owner_control_host_trap, test, not(target_os = "none")))]
fn call(op: u64, args: [u64; 6]) -> Status {
    super::host_trap::call(op, args)
}
// Scalar counterpart of the complete synchronous image borrow below. Keeping
// validation here also lets host-trap tests check the fixed native address
// without manufacturing an invalid Rust slice or mapping guest addresses.
pub(super) fn exec_file_snapshot(
    process: u64,
    token: u64,
    arguments: &[u8; super::FILE_ARGUMENT_BYTES],
    address: u64,
    length: usize,
) -> i64 {
    #[cfg(native_package_query)]
    let valid = match address {
        0x910000 | 0x954000 if !cfg!(fs_development_make) => (1..=272 * 1024).contains(&length),
        // The kernel also requires phase 8 and the exact mapped member length.
        #[cfg(native_package_import)]
        0x9c0000 if !cfg!(fs_development_make) => {
            let limit = if cfg!(native_development) { 176 } else { 48 };
            (1..=limit * 1024).contains(&length)
        }
        #[cfg(all(native_package_import, native_development, fs_development_make))]
        0xb00000 => (1..=320 * 1024).contains(&length),
        _ => false,
    };
    #[cfg(native_package_mawk)]
    let valid = address == 0x910000 && (1..=272 * 1024).contains(&length);
    #[cfg(all(
        native_package_hash,
        not(any(native_package_mawk, native_package_query))
    ))]
    let valid = address == 0x910000 && (1..=96 * 1024).contains(&length);
    #[cfg(all(native_package_bytecount, not(native_package_hash)))]
    let valid = address == 0x904000 && (1..=48 * 1024).contains(&length);
    #[cfg(not(any(native_package_bytecount, native_package_hash)))]
    let valid = (1..=4096).contains(&length);
    if !valid {
        return -22;
    }
    call(
        0x2300b,
        [
            0xa001,
            process,
            address,
            token,
            arguments.as_ptr() as u64,
            length as u64,
        ],
    )
    .0
}
impl Control for Native {
    #[cfg(native_desktop_visible)]
    fn visible_page(&mut self, role: u64, offset: u64, out: &mut [u8; 4096]) -> i64 {
        call(0x2801c, [0xa001, role, offset, out.as_mut_ptr() as u64, 4096, 0]).0
    }
    #[cfg(native_desktop_file)]
    fn desktop_image(&mut self, op: u64, grant: u64, bytes: &[u8], offset: u64) -> i64 {
        let args = if op == 0x2300c {
            [0xa001, offset, 0, 0, 0, 0]
        } else if op == 0x2300d {
            [
                0xa001,
                grant,
                bytes.as_ptr() as u64,
                bytes.len() as u64,
                offset,
                0,
            ]
        } else {
            [0xa001, grant, 0, 0, 0, 0]
        };
        call(op, args).0
    }
    #[cfg(native_desktop_file)]
    fn launch_desktop_image(
        &mut self,
        destination: u64,
        image: u64,
        arguments: &[u8; 512],
        reader: u64,
        writer: u64,
    ) -> Status {
        call(
            0x23002,
            // Staged images request placement, unlike the fixed boot cache.
            // The Owner checks the returned first-generation identity.
            [0xa001, image, destination, arguments.as_ptr() as u64, reader, writer],
        )
    }

    #[cfg(native_desktop)]
    fn launch_desktop(&mut self, arguments: &[u8; 512], reader: u64, writer: u64) -> Status {
        call(
            0x23002,
            [0xa001, 0xc001, 1, arguments.as_ptr() as u64, reader, writer],
        )
    }
    #[cfg(native_desktop)]
    fn exec_desktop(&mut self, process: u64, token: u64, arguments: &[u8; 512]) -> Status {
        call(
            0x23007,
            [0xa001, process, 0xc002, token, arguments.as_ptr() as u64, 0],
        )
    }

    #[cfg(native_desktop_restart)]
    fn restart_manager(
        &mut self,
        process: u64,
        image: u64,
        token: u64,
        arguments: &[u8; 528],
    ) -> Status {
        call(
            0x23010,
            [0xa001, process, image, token, arguments.as_ptr() as u64, 0],
        )
    }
    #[cfg(native_desktop_installed)]
    fn exec_desktop_image(
        &mut self,
        process: u64,
        image: u64,
        token: u64,
        arguments: &[u8; 512],
    ) -> Status {
        call(
            0x23007,
            [0xa001, process, image, token, arguments.as_ptr() as u64, 0],
        )
    }
    #[cfg(native_tty_signal_probe)]
    fn terminal_sigint(&mut self, target: u64, post: bool) -> i64 {
        call(0x29003, [target, 2, u64::from(post), 0, 0, 0]).0
    }
    fn transmitter_empty(&mut self) -> i64 {
        call(0x26004, [0xf001, 0, 0, 0, 0, 0]).0
    }

    fn observe_events(&mut self) -> Status {
        call(0x2a000, [0xe002, 0, 0, 0, 0, 0])
    }
    fn park_events(&mut self, sequence: u64, deadline: Option<super::Deadline>) -> Status {
        call(
            0x2a001,
            [
                0xe002,
                sequence,
                deadline.map_or(0, super::Deadline::get),
                0,
                0,
                0,
            ],
        )
    }
    fn exec(&mut self, process: u64, token: u64, arguments: &[u8; 272]) -> i64 {
        call(
            0x23007,
            [0xa001, process, 0xc003, token, arguments.as_ptr() as u64, 0],
        )
        .0
    }
    fn exec_file(
        &mut self,
        process: u64,
        token: u64,
        arguments: &[u8; super::FILE_ARGUMENT_BYTES],
        image: &[u8],
    ) -> i64 {
        // Both disjoint immutable borrows remain live synchronously until the
        // kernel copies them. No user pointer survives this returning call.
        exec_file_snapshot(
            process,
            token,
            arguments,
            image.as_ptr() as u64,
            image.len(),
        )
    }
    #[cfg(native_package_query)]
    fn exec_cached(
        &mut self,
        process: u64,
        token: u64,
        arguments: &[u8; super::FILE_ARGUMENT_BYTES],
        address: usize,
        length: usize,
    ) -> i64 {
        exec_file_snapshot(process, token, arguments, address as u64, length)
    }
    #[cfg(native_package_query)]
    fn exec_shell(
        &mut self,
        process: u64,
        token: u64,
        arguments: &[u8; super::FILE_ARGUMENT_BYTES],
    ) -> i64 {
        call(
            0x23007,
            [0xa001, process, 0xc001, token, arguments.as_ptr() as u64, 0],
        )
        .0
    }
    fn receipt(&mut self, process: u64) -> Status {
        call(0x23008, [0xa001, process, 0, 0, 0, 0])
    }
    fn publish(&mut self, process: u64, token: u64) -> i64 {
        call(0x23009, [0xa001, process, token, 0, 0, 0]).0
    }
    fn ctl(&mut self, op: u64, handle: u64, argument: u64) -> Status {
        call(op, [handle, argument, 0, 0, 0, 0])
    }
    fn engine(&mut self, reader: u64, writer: u64) -> i64 {
        call(0x20008, [0xa001, 0, reader, writer, 0, 0]).0
    }
    fn delegate(&mut self, engine: u64, region: &[u64; 3]) -> i64 {
        call(0x27005, [0xf101, engine, region.as_ptr() as u64, 24, 0, 0]).0
    }
    fn launch(&mut self, args: &[u8; 272], reader: u64, writer: u64) -> i64 {
        call(
            0x23002,
            [0xa001, 0xc002, 1, args.as_ptr() as u64, reader, writer],
        )
        .0
    }
    fn copy(&mut self, parent: u64, slot: u32, token: u64, reader: u64, writer: u64) -> i64 {
        call(
            0x23006,
            [0xa001, parent, slot as u64, token, reader, writer],
        )
        .0
    }
    fn serial(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
        if bytes.len() > 16 {
            return -22;
        }
        call(
            if writing { 0x26001 } else { 0x26000 },
            [
                0xf001,
                bytes.as_mut_ptr() as u64,
                bytes.len() as u64,
                0,
                0,
                0,
            ],
        )
        .0
    }
}

impl AppControl for Native {
    #[cfg(native_package_import)]
    fn launch_graphical(&mut self, slot: u64, record: &[u8; super::QUERY_LAUNCH_BYTES], reader: u64, writer: u64) -> i64 {
        if !matches!(slot, 2 | 3) { return -13; }
        call(0x2300a, [0xa001, 0xc002, slot, record.as_ptr() as u64, reader, writer]).0
    }
    #[cfg(native_package_query)]
    fn launch_query(
        &mut self,
        record: &[u8; super::QUERY_LAUNCH_BYTES],
        reader: u64,
        writer: u64,
    ) -> i64 {
        call(
            0x2300a,
            [0xa001, 0xc002, 1, record.as_ptr() as u64, reader, writer],
        )
        .0
    }
    /// Separately selected ordinary-app launch; negative status transfers nothing.
    fn launch_app(&mut self, record: &[u8; 320], reader: u64, writer: u64) -> i64 {
        call(
            0x2300a,
            [0xa001, 0xc002, 1, record.as_ptr() as u64, reader, writer],
        )
        .0
    }
}
