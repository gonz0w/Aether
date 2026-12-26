// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
#![no_main]
//! Selected ABI30/31 boot composition. Linking is not native acceptance.
#[cfg(native_desktop_visible)]
use af07_transport::native::Native;
#[cfg(native_desktop_visible)]
use owner_runtime::Runtime;
#[cfg(not(native_desktop_visible))]
use af07_transport::{Endpoints, native::Native};
#[cfg(not(native_desktop_visible))]
use filesystem_service::channel::Framed;
#[cfg(not(native_desktop_visible))]
use owner_runtime::{Runtime, provision};

pub use owner_entry::_start;

#[unsafe(no_mangle)]
pub extern "C" fn owner_main(
    abi: u64,
    factory: u64,
    block: u64,
    image: u64,
    channels: u64,
    cleanup: u64,
    base: u64,
    bytes: u64,
) -> ! {
    let result: Result<(), owner_region::Error> = (|| {
        let scalars = [abi, factory, block, image, channels, cleanup, base, bytes];
        #[cfg(native_desktop_visible)]
        let binding = owner_region::validate_visible(scalars)?;
        #[cfg(not(native_desktop_visible))]
        let binding = if cfg!(owner_stack) {
            owner_region::validate_stack(scalars)?
        } else {
            owner_region::validate(scalars)?
        };
        // SAFETY: sole kernel entry captured all selected ABI30/31 registers before ordinary
        // calls. The selected native profile must supply the unique live zeroed
        // RW/NX mapping. There is no reentry, unmap, alias or second claim.
        let region = unsafe { owner_region::claim(binding)? };
        let (slot, workspace, _) = region.partition::<Runtime<Native>>()?.into_parts();
        #[cfg(native_desktop_visible)]
        let owner = slot.write(Runtime::new(Native).map_err(|_| owner_region::Error::Binding)?);
        #[cfg(not(native_desktop_visible))]
        let owner = {
            let mut kernel = Native;
            let mut remaining = 1_000_000;
            let (engine, pair) =
                provision(&mut kernel, &mut remaining).map_err(|_| owner_region::Error::Binding)?;
            let endpoints = Endpoints::new(kernel.clone(), pair[2], pair[1])
                .map_err(|_| owner_region::Error::Binding)?;
            #[cfg(not(fs_home_owner))]
            let owner =
                Runtime::connect_in_place(slot, kernel, engine, Framed(endpoints), pair[0], remaining)
                    .map_err(|_| owner_region::Error::Binding)?;
            #[cfg(fs_home_owner)]
            let owner = Runtime::connect_home_in_place(
                slot,
                kernel,
                engine,
                Framed(endpoints),
                pair[0],
                remaining,
            )
            .map_err(|_| owner_region::Error::Binding)?;
            owner
        };
        #[cfg(native_desktop_visible)]
        {
            let code = owner.run(workspace).err().unwrap_or(-5);
            let (left, slot) = owner.fault_context();
            // SAFETY: same terminal trap as fault(). Scalar diagnostic values
            // occupy saved registers only. No pointer or console grant crosses.
            unsafe {
                core::arch::asm!("ud2", in("rax") 0x50545946u64, in("rdi") code,
                    in("rsi") u64::from(left), in("rdx") u64::from(slot), options(noreturn))
            }
        }
        #[cfg(not(native_desktop_visible))]
        owner
            .run(workspace)
            .map_err(|_| owner_region::Error::Binding)
    })();
    // Both error and an impossible returned halt fault the owner. No automatic
    // retry or clean export/reclaim claim may follow an unknown disposition.
    let _ = result;
    fault()
}

fn fault() -> ! {
    // SAFETY: intentional terminal trap; no memory access or returning control.
    unsafe { core::arch::asm!("ud2", options(noreturn)) }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    fault()
}
