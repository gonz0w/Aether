// SPDX-License-Identifier: BSD-2-Clause
//! Separate AF09 executable owner; initialization policy, not a new service protocol.
#![no_std]
use core::ffi::c_void;
#[cfg(all(
    fs_home_terminfo_nine,
    any(
        fs_home_cold_reopen,
        fs_home_cold_note,
        fs_home_probe_three,
        fs_home_terminfo_six,
        fs_home_terminfo_seven,
        fs_af09_drain
    )
))]
compile_error!("fs_home_terminfo_nine requires its closed warm exact-nine selection");
#[cfg(all(
    any(fs_home_terminfo_nine, fs_home_cold_note),
    not(all(
        fs_namespace,
        fs_lifetimes,
        fs_mixed,
        fs_wait,
        fs_bulk,
        fs_runtime,
        fs_activation,
        fs_names,
        fs_directories,
        fs_metadata,
        fs_directory_contexts,
        fs_home,
        fs_home_wire,
        fs_home_native,
        fs_home_activation
    ))
))]
compile_error!(
    "fs_home_terminfo_nine and fs_home_cold_note require the complete HOME feature closure"
);
#[cfg(all(
    any(fs_home_cold_reopen, fs_home_cold_note),
    any(
        fs_home_probe_three,
        fs_home_terminfo_six,
        fs_home_terminfo_seven,
        fs_af09_drain
    )
))]
compile_error!("fs_home_cold_reopen requires its closed non-provisioning selection");
#[cfg(all(fs_home_cold_reopen, fs_home_cold_note))]
compile_error!("fs_home_cold_note and fs_home_cold_reopen are separate selections");
#[cfg(all(
    fs_home_terminfo_seven,
    any(fs_home_terminfo_six, fs_home_probe_three, fs_af09_drain)
))]
compile_error!("fs_home_terminfo_seven is incompatible with six, old-three or AF09 drain");
#[cfg(any(
    all(fs_home_terminfo_six, fs_home_probe_three),
    all(fs_home_terminfo_six, fs_af09_drain)
))]
compile_error!("fs_home_terminfo_six is incompatible with old-three or AF09 drain");
#[cfg(all(fs_af09_drain, fs_home_probe_three))]
compile_error!("AF09 drain is incompatible with fs_home_probe_three");
#[cfg(all(
    fs_af09_drain,
    not(all(
        fs_namespace,
        fs_lifetimes,
        fs_mixed,
        fs_wait,
        fs_bulk,
        fs_runtime,
        fs_activation,
        fs_names,
        fs_directories,
        fs_metadata,
        fs_directory_contexts,
        fs_home,
        fs_home_wire,
        fs_home_native,
        fs_home_activation
    ))
))]
compile_error!("AF09 drain requires the complete HOME feature closure");

const FINISHED: u64 = 8191;
const ENTERED: u64 = 32;
#[path = "home-native-result.rs"]
pub mod result;
pub use result::*;
#[cfg(not(fs_home_native))]
compile_error!("home executable owner requires fs_home_native");
#[cfg(not(test))]
extern "C" {
    fn getauxval(tag: usize) -> usize;
    fn aether_fs_home_engine_run(grant: u64, state: *mut HomeLaunchState) -> i32;
    fn aether_fs_home_run(
        spa: *mut c_void,
        dataset: *const u8,
        length: usize,
        reader: u64,
        writer: u64,
        uid: u64,
        gid: u64,
        result: *mut HomeResult,
        out_bytes: usize,
    ) -> i32;
}
#[cfg(test)]
use tests::{aether_fs_home_engine_run, aether_fs_home_run, getauxval};

#[cfg(not(test))]
unsafe fn close(endpoint: u64) -> i64 {
    let status: i64;
    // SAFETY: existing scalar close, enforced for this holder; no pointer retained.
    unsafe {
        core::arch::asm!("int 0x81", inlateout("rax") 0x24003u64 => status,
            in("rdi") endpoint, inlateout("rsi") 0u64=>_, inlateout("rdx") 0u64=>_,
            inlateout("r10") 0u64=>_, inlateout("r8") 0u64=>_, inlateout("r9") 0u64=>_,
            lateout("rcx") _, lateout("r11") _);
    }
    status
}
#[cfg(test)]
use tests::close;
#[cfg(all(fs_home_cold_note, not(test)))]
fn note_output(record: &[u8; 8]) -> i64 {
    let status: i64;
    // SAFETY: existing stdout copies this initialized record synchronously.
    unsafe {
        core::arch::asm!("int 0x81", inlateout("rax") 0x10001u64 => status,
            in("rdi") 1u64, inlateout("rsi") record.as_ptr()=>_,
            inlateout("rdx") record.len()=>_, inlateout("r10") 0u64=>_,
            inlateout("r8") 0u64=>_, inlateout("r9") 0u64=>_,
            lateout("rcx") _, lateout("r11") _);
    }
    status
}
#[cfg(all(fs_home_cold_note, test))]
use tests::note_output;
fn provisioned(reader: u64, writer: u64) -> bool {
    reader & 255 == 1
        && writer & 255 == 2
        && reader >> 16 != 0
        && writer >> 16 != 0
        && reader >> 16 != writer >> 16
        && reader <= i64::MAX as u64
        && writer <= i64::MAX as u64
}
fn close_startup(state: &mut HomeLaunchState) {
    // A nonzero inherited token is attempted once; native holder checks remain
    // authoritative even for malformed bootstrap. Never close an alias twice.
    state.startup_reader_close = if state.reader == 0 {
        -9
    } else {
        // SAFETY: scalar inherited token, synchronous owner-bound close.
        unsafe { close(state.reader) }
    };
    state.startup_writer_close = if state.writer == 0 || state.writer == state.reader {
        -9
    } else {
        // SAFETY: separate inherited token; no service acquired it yet.
        unsafe { close(state.writer) }
    };
}
fn run(state: &mut HomeLaunchState) -> i32 {
    if !provisioned(state.reader, state.writer) {
        close_startup(state);
        return 22;
    }
    let endpoints = (state.reader, state.writer);
    // SAFETY: sole initialized aligned state; the engine retains no pointer on
    // return. Original SPA and executable remain resident throughout callbacks.
    let error = unsafe { aether_fs_home_engine_run(0xf101, state) };
    // Only a canonical unaccepted outcome proves handback after callback entry.
    // Contradictory or absent evidence never causes a speculative second close.
    if state.version == 1
        && state.bytes == 384
        && (state.reader, state.writer) == endpoints
        && state.phases & !FINISHED == 0
        && ((state.phases & ENTERED == 0 && state.home.canonical_initial(false))
            || (state.phases & ENTERED != 0
                && state.home.flags == CALLBACK | ENTRY
                && state.home.canonical_unaccepted()))
    {
        close_startup(state);
    }
    if error != 0 {
        return if (1..=255).contains(&error) { error } else { 5 };
    }
    let home = &state.home;
    let service = &home.service;
    let progress_valid = match service.state {
        0 => service.txg == 0 && service.bytes_staged == 0,
        2 => service.txg != 0 && service.bytes_staged <= 4096,
        _ => false,
    };
    let expected_flags = CALLBACK
        | ENTRY
        | ACCEPTED
        | CLOSE_ATTEMPTED
        | ACTIVATION
        | if cfg!(any(fs_home_cold_reopen, fs_package_hash_cold))
            || cfg!(any(fs_home_cold_note, fs_development, fs_package_removal)) && home.mutation_attempts == 0
        {
            0
        } else {
            ORDERED
        };
    if state.version != 1
        || state.bytes != 384
        || state.phases != FINISHED
        || state.engine_error != 0
        || !home.valid()
        || home.phase != 0
        || cfg!(fs_home_cold_reopen) && home.mutation_attempts != 0
        || cfg!(fs_home_probe_three) && home.mutation_attempts != 3
        || cfg!(fs_home_terminfo_six) && home.mutation_attempts != 6
        || cfg!(fs_home_terminfo_seven) && home.mutation_attempts != 7
        || cfg!(fs_home_terminfo_nine) && home.mutation_attempts != 9
        || cfg!(fs_package_hash) && !cfg!(fs_package_import)
            && home.mutation_attempts
                != if cfg!(fs_package_hash_cold) {
                    0
                } else {
                    result::hash_seed_mutations()
                }
        || cfg!(fs_package_import) && !cfg!(fs_development) && match result::import_phase() {
            #[cfg(fs_package_removal)]
            4 => {
                let request = include_bytes!(env!("AETHER_REMOVAL_REQUEST"));
                let expected = match request[104] {
                    0 => 7,
                    from => u64::from(request[105] - from),
                };
                home.mutation_attempts != expected || service.state != if expected == 0 { 0 } else { 2 }
            }
            #[cfg(not(fs_package_removal))]
            4 => home.mutation_attempts == 0 || home.mutation_attempts > 80 || service.state != 2,
            8 => !(1..=2).contains(&home.mutation_attempts) || service.state != 2 || service.bytes_staged != 2,
            _ => home.mutation_attempts != result::hash_seed_mutations(),
        }
        || cfg!(fs_package_bytecount)
            && (home.mutation_attempts
                != if cfg!(fs_package_bytecount_cold) {
                    1
                } else {
                    17
                }
                || service.state != 2
                || service.bytes_staged != 2)
        || cfg!(fs_af09_drain) && (home.mutation_attempts != 2 || service.requests != 3)
        || home.flags != expected_flags
        || service.ready != 1
        || service.requests == 0
        || service.stop != 0
        || service.error != 0
        || service.reader_close != 0
        || service.writer_close != 0
        || !progress_valid
    {
        return 5;
    }
    #[cfg(fs_home_cold_note)]
    {
        // Counts 0–2 are already validated. Emit exactly one observation after
        // verified export and teardown; a missing observation fails this exit.
        let record = [170 + home.mutation_attempts as u8, 0, 0, 0, 0, 0, 0, 0];
        if note_output(&record) != 8 {
            return 5;
        }
    }
    0
}
#[cfg_attr(not(test), export_name = "main")]
pub extern "C" fn filesystem_main() -> i32 {
    let mut state = HomeLaunchState {
        version: 1,
        bytes: 384,
        // SAFETY: existing native ELF auxv holds the authenticated transferred
        // pair. Names/IDs/this format check never replace native holder checks.
        reader: unsafe { getauxval(0xa004) } as u64,
        writer: unsafe { getauxval(0xa005) } as u64,
        home: HomeResult::initial(),
        ..HomeLaunchState::default()
    };
    run(&mut state)
}

/// # Safety
/// Engine supplies its exclusive, validated live writable SPA and the sole
/// initialized launch state. Both remain resident until this synchronous call
/// returns; there is no concurrent mutation, reentry or import/export. The
/// selected AF09 entry consumes its contexts and endpoints before returning.
#[no_mangle]
pub unsafe extern "C" fn aether_fs_home_launch_serve(
    spa: *mut c_void,
    state: *mut HomeLaunchState,
) -> i32 {
    // SAFETY: trusted engine caller guarantees this exclusive process-local
    // borrow; null is rejected before any pointer dereference or service call.
    let Some(state) = (unsafe { state.as_mut() }) else {
        return 22;
    };
    if spa.is_null()
        || state.version != 1
        || state.bytes != 384
        || state.phases & ENTERED == 0
        || state.phases & !FINISHED != 0
        || state.engine_error != 0
        || state.startup_reader_close != 0
        || state.startup_writer_close != 0
        || !provisioned(state.reader, state.writer)
        || !state.home.canonical_initial(false)
    {
        return 22;
    }
    state.home.flags |= CALLBACK;
    #[cfg(all(fs_installed_root, not(fs_development)))]
    compile_error!("installed root requires the development service");
    #[cfg(fs_installed_root)]
    const DATASET: &[u8] = b"rpool/ROOT/home\0";
    #[cfg(not(fs_installed_root))]
    const DATASET: &[u8] = b"testpool_zstd/x86_64\0";
    // SAFETY: immutable NUL dataset, trusted labels/rights, separately aligned
    // writable result and exclusively live SPA satisfy the exact sealed entry.
    unsafe {
        aether_fs_home_run(
            spa,
            DATASET.as_ptr(),
            DATASET.len() - 1,
            state.reader,
            state.writer,
            1000,
            1000,
            &mut state.home,
            320,
        )
    }
}
#[cfg(test)]
extern crate std;
#[cfg(test)]
#[cfg_attr(fs_package_hash, path = "package-hash-launch-tests.rs")]
#[cfg_attr(not(fs_package_hash), path = "launch-home-owner-tests.rs")]
mod tests;
