// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! Trusted owner-side mechanisms. Labels never confer native authority.
use af07_transport::Kernel;
pub const FILE_ARGUMENT_BYTES: usize = if cfg!(native_package_import) {
    1152
} else if cfg!(native_package_query) {
    512
} else if cfg!(native_package_mawk) {
    400
} else {
    272
};
#[cfg(native_package_query)]
pub const QUERY_LAUNCH_BYTES: usize = FILE_ARGUMENT_BYTES + 48;
pub type Status = (i64, u64, u64);
/// Delivered-interrupt ticks only; zero must never disable an armed deadline.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Deadline(core::num::NonZeroU64);
impl Deadline {
    pub fn after(tick: u64, allowance: u64) -> Result<Self, i64> {
        if allowance == 0 {
            return Err(-22);
        }
        tick.checked_add(allowance)
            .and_then(core::num::NonZeroU64::new)
            .map(Self)
            .ok_or(-22)
    }
    pub fn get(self) -> u64 {
        self.0.get()
    }
    /// Error auxiliary registers are never interpreted as an observation.
    pub fn check(self, raw: Status) -> Result<u64, i64> {
        let seen = Observation::checked(raw)?;
        if seen.tick >= self.get() {
            Err(-110)
        } else {
            Ok(seen.sequence)
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Observation {
    pub sequence: u64,
    pub tick: u64,
}
impl Observation {
    pub fn checked(raw: Status) -> Result<Self, i64> {
        if raw.0 != 0 {
            return Err(if raw.0 < 0 { raw.0 } else { -5 });
        }
        if raw.1 == u64::MAX {
            return Err(-28);
        }
        Ok(Self {
            sequence: raw.1,
            tick: raw.2,
        })
    }
}
pub trait Control: Kernel + Clone {
    fn observe_events(&mut self) -> Status {
        self.ctl(0x2a000, 0xe002, 0)
    }
    fn park_events(&mut self, sequence: u64, deadline: Option<Deadline>) -> Status;
    /// Selected holder-only, nonblocking physical transmitter observation.
    /// Exact admitted app only; this method creates no target relationship.
    #[cfg(native_tty_signal_probe)]
    fn terminal_sigint(&mut self, _target: u64, _post: bool) -> i64 {
        -38
    }
    fn transmitter_empty(&mut self) -> i64 {
        self.ctl(0x26004, 0xf001, 0).0
    }

    /// Desktop-only synchronous packed argument borrows; no pointer survives.
    #[cfg(native_desktop)]
    fn launch_desktop(&mut self, _arguments: &[u8; 512], _reader: u64, _writer: u64) -> Status {
        (-38, 0, 0)
    }
    #[cfg(native_desktop)]
    fn exec_desktop(&mut self, _process: u64, _token: u64, _arguments: &[u8; 512]) -> Status {
        (-38, 0, 0)
    }
    #[cfg(native_desktop_visible)]
    fn visible_page(&mut self, _role: u64, _offset: u64, _out: &mut [u8; 4096]) -> i64 {
        -38
    }
    #[cfg(native_desktop_file)]
    fn desktop_image(&mut self, _op: u64, _grant: u64, _bytes: &[u8], _offset: u64) -> i64 {
        -38
    }
    #[cfg(native_desktop_file)]
    fn launch_desktop_image(
        &mut self,
        _destination: u64,
        _image: u64,
        _arguments: &[u8; 512],
        _reader: u64,
        _writer: u64,
    ) -> Status {
        (-38, 0, 0)
    }
    #[cfg(native_desktop_restart)]
    fn restart_manager(
        &mut self,
        _process: u64,
        _image: u64,
        _token: u64,
        _arguments: &[u8; 528],
    ) -> Status {
        (-38, 0, 0)
    }
    #[cfg(native_desktop_installed)]
    fn exec_desktop_image(
        &mut self,
        _process: u64,
        _image: u64,
        _token: u64,
        _arguments: &[u8; 512],
    ) -> Status {
        (-38, 0, 0)
    }
    fn ctl(&mut self, op: u64, handle: u64, argument: u64) -> Status;
    fn engine(&mut self, reader: u64, writer: u64) -> i64;
    fn delegate(&mut self, engine: u64, region: &[u64; 3]) -> i64;
    fn launch(&mut self, arguments: &[u8; 272], reader: u64, writer: u64) -> i64;
    fn copy(&mut self, parent: u64, slot: u32, token: u64, reader: u64, writer: u64) -> i64;
    fn serial(&mut self, writing: bool, bytes: &mut [u8]) -> i64;
    fn exec(&mut self, process: u64, token: u64, arguments: &[u8; 272]) -> i64;
    /// Synchronous complete snapshot borrow; the selected kernel checks actual
    /// Owner/child authority. Default does not provide the new mechanism.
    fn exec_file(
        &mut self,
        _process: u64,
        _token: u64,
        _arguments: &[u8; FILE_ARGUMENT_BYTES],
        _image: &[u8],
    ) -> i64 {
        -38
    }
    #[cfg(native_package_query)]
    fn exec_cached(
        &mut self,
        _process: u64,
        _token: u64,
        _arguments: &[u8; FILE_ARGUMENT_BYTES],
        _address: usize,
        _length: usize,
    ) -> i64 {
        -38
    }
    #[cfg(native_package_query)]
    fn exec_shell(
        &mut self,
        _process: u64,
        _token: u64,
        _arguments: &[u8; FILE_ARGUMENT_BYTES],
    ) -> i64 {
        -38
    }
    fn receipt(&mut self, process: u64) -> Status;
    fn publish(&mut self, process: u64, token: u64) -> i64;
}
/// Additive selected one-app seam; existing Control implementors are unchanged.
pub trait AppControl: Control {
    #[cfg(native_package_import)]
    fn launch_graphical(&mut self, _slot: u64, _record: &[u8; QUERY_LAUNCH_BYTES], _reader: u64, _writer: u64) -> i64 {
        -38
    }
    #[cfg(native_package_query)]
    fn launch_query(
        &mut self,
        _record: &[u8; QUERY_LAUNCH_BYTES],
        _reader: u64,
        _writer: u64,
    ) -> i64 {
        -38
    }
    fn launch_app(&mut self, record: &[u8; 320], reader: u64, writer: u64) -> i64;
}
#[cfg(all(owner_control_host_trap, any(target_os = "none", not(test))))]
compile_error!("owner control host trap requires host tests and forbids native target");
#[cfg(any(target_os = "none", all(owner_control_host_trap, test)))]
#[path = "native_owner_control.rs"]
mod native;

#[cfg(test)]
extern crate std;
#[cfg(all(owner_control_host_trap, test, not(target_os = "none")))]
mod host_trap {
    use super::*;
    use std::cell::RefCell;
    std::thread_local! { static LAST: RefCell<Option<(u64,[u64;6])>> = const {RefCell::new(None)}; }
    #[derive(Clone)]
    pub struct Native;
    impl Kernel for Native {
        fn transfer(&mut self, _: u64, _: &mut [u8], _: bool) -> i64 {
            panic!("host trap forbids native transfer")
        }
        fn wait(&mut self, _: u64) -> i64 {
            panic!("host trap forbids native wait")
        }
        fn close(&mut self, _: u64) -> i64 {
            panic!("host trap forbids native close")
        }
    }
    pub fn call(op: u64, args: [u64; 6]) -> Status {
        LAST.with(|cell| *cell.borrow_mut() = Some((op, args)));
        (0, 19, 20)
    }
    #[cfg(native_tty_signal_probe)]
    #[test]
    fn actual_native_terminal_sigint_actions_are_scalar_and_zero_tail() {
        let mut native = Native;
        for post in [false, true] {
            assert_eq!(native.terminal_sigint(0xb0000102, post), 0);
            LAST.with(|last| {
                assert_eq!(
                    *last.borrow(),
                    Some((0x29003, [0xb0000102, 2, u64::from(post), 0, 0, 0]))
                )
            });
        }
    }
    #[cfg(native_desktop_visible)]
    #[test]
    fn visible_page_borrows_one_page_with_no_filesystem_handle() {
        let mut page = [0; 4096];
        let address = page.as_mut_ptr() as u64;
        assert_eq!(Native.visible_page(6, 4096, &mut page), 0);
        LAST.with(|last| assert_eq!(
            *last.borrow(),
            Some((0x2801c, [0xa001, 6, 4096, address, 4096, 0]))
        ));
    }
    #[cfg(native_desktop_installed)]
    #[test]
    fn staged_module_exec_uses_grant_and_zero_tail() {
        let mut native = Native;
        let arguments = [0; 512];
        let grant = 0xc1000001;
        assert_eq!(
            native.exec_desktop_image(0xb0000103, grant, 55, &arguments),
            (0, 19, 20)
        );
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((
                    0x23007,
                    [0xa001, 0xb0000103, grant, 55, arguments.as_ptr() as u64, 0]
                ))
            )
        });
    }
    #[cfg(native_desktop_file)]
    #[test]
    fn staged_desktop_launch_requests_automatic_placement() {
        let mut native = Native;
        let arguments = [0; 512];
        let grant = 0xc1000001;
        assert_eq!(
            native.launch_desktop_image(0, grant, &arguments, 200, 203),
            (0, 19, 20)
        );
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((
                    0x23002,
                    [0xa001, grant, 0, arguments.as_ptr() as u64, 200, 203]
                ))
            )
        });
    }
    #[cfg(native_desktop)]
    #[test]
    fn desktop_controls_borrow_exact_packed_records_and_fixed_caches() {
        let mut native = Native;
        let arguments = [0; 512];
        assert_eq!(native.launch_desktop(&arguments, 200, 203), (0, 19, 20));
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((
                    0x23002,
                    [0xa001, 0xc001, 1, arguments.as_ptr() as u64, 200, 203]
                ))
            )
        });
        assert_eq!(native.exec_desktop(0xb0000103, 55, &arguments), (0, 19, 20));
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((
                    0x23007,
                    [0xa001, 0xb0000103, 0xc002, 55, arguments.as_ptr() as u64, 0]
                ))
            )
        });
    }
    #[test]
    fn actual_native_transmitter_query_is_scalar_holder_only_with_zero_tail() {
        let mut native = Native;
        assert_eq!(native.transmitter_empty(), 0);
        LAST.with(|cell| {
            assert_eq!(
                *cell.borrow(),
                Some((0x26004, [0xf001, 0, 0, 0, 0, 0])),
                "TYPED_TEMT_QUERY_ARGUMENTS"
            )
        });
    }
    #[test]
    fn actual_native_exec_receipt_selects_supervisor_then_child_with_zero_tail() {
        let mut native = Native;
        assert_eq!(native.receipt(0xb0000104), (0, 19, 20));
        LAST.with(|cell| {
            assert_eq!(
                *cell.borrow(),
                Some((0x23008, [0xa001, 0xb0000104, 0, 0, 0, 0]))
            )
        });
    }
    #[test]
    fn actual_native_park_routes_deadline_in_rdx_and_preserves_generic_ctl() {
        let mut native = Native;
        let deadline = Deadline::after(100, 500).unwrap();
        assert_eq!(native.park_events(42, Some(deadline)), (0, 19, 20));
        LAST.with(|cell| {
            assert_eq!(
                *cell.borrow(),
                Some((0x2a001, [0xe002, 42, 600, 0, 0, 0])),
                "TYPED_PARK_RDX"
            )
        });
        native.park_events(42, None);
        LAST.with(|cell| assert_eq!(*cell.borrow(), Some((0x2a001, [0xe002, 42, 0, 0, 0, 0]))));
        native.ctl(0x2a001, 0xe002, 42);
        LAST.with(|cell| {
            assert_eq!(
                *cell.borrow(),
                Some((0x2a001, [0xe002, 42, 0, 0, 0, 0])),
                "GENERIC_CTL_UNCHANGED"
            )
        });
        native.observe_events();
        LAST.with(|cell| assert_eq!(*cell.borrow(), Some((0x2a000, [0xe002, 0, 0, 0, 0, 0]))));
    }
    #[cfg(not(any(native_package_bytecount, native_package_hash)))]
    #[test]
    fn actual_native_file_exec_copies_complete_typed_snapshot_arguments() {
        let mut native = Native;
        let args = [0u8; 272];
        let image = [0xa5u8; 4096];
        assert_eq!(native.exec_file(0xb0000103, 101, &args, &image), 0);
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((
                    0x2300b,
                    [
                        0xa001,
                        0xb0000103,
                        image.as_ptr() as u64,
                        101,
                        args.as_ptr() as u64,
                        4096
                    ]
                ))
            )
        });
        for bad in [&image[..0], &[0u8; 4097][..]] {
            LAST.with(|last| *last.borrow_mut() = None);
            assert_eq!(native.exec_file(0xb0000103, 101, &args, bad), -22);
            LAST.with(|last| assert_eq!(*last.borrow(), None, "NO_INVALID_SNAPSHOT_TRAP"));
        }
    }
    #[cfg(all(native_package_hash, not(native_package_query)))]
    #[test]
    fn actual_hash_exec_uses_only_fixed_complete_snapshot_span() {
        let args = [0; FILE_ARGUMENT_BYTES];
        let limit = if cfg!(native_package_mawk) {
            272 * 1024
        } else {
            98304
        };
        for length in [1, 4096, 49153, 98304, limit] {
            assert_eq!(
                native::exec_file_snapshot(0xb0000103, 17, &args, 0x910000, length),
                0
            );
            LAST.with(|last| {
                assert_eq!(
                    *last.borrow(),
                    Some((
                        0x2300b,
                        [
                            0xa001,
                            0xb0000103,
                            0x910000,
                            17,
                            args.as_ptr() as u64,
                            length as u64
                        ]
                    ))
                )
            });
        }
        for (address, length) in [
            (0x910000, 0),
            (0x910000, limit + 1),
            (0x910001, 4096),
            (0x904000, 4096),
            (0x900000, 4096),
        ] {
            LAST.with(|last| *last.borrow_mut() = None);
            assert_eq!(
                native::exec_file_snapshot(0xb0000103, 17, &args, address, length),
                -22
            );
            LAST.with(|last| assert_eq!(*last.borrow(), None));
        }
    }
    #[cfg(native_package_query)]
    #[test]
    fn installed_cache_is_import_only_and_bounded() {
        let mut native = Native;
        let args = [0; FILE_ARGUMENT_BYTES];
        for (address, length, valid_span) in [
            (0x9c0000, 27_728, !cfg!(fs_development_make)),
            (0x9c0000, 1, !cfg!(fs_development_make)),
            (0x9c0000, 48 * 1024, !cfg!(fs_development_make)),
            (0x9c0000, 0, false),
            (
                0x9c0000,
                48 * 1024 + 1,
                cfg!(native_development) && !cfg!(fs_development_make),
            ),
            (
                0x9c0000,
                100 * 1024,
                cfg!(native_development) && !cfg!(fs_development_make),
            ),
            (
                0x9c0000,
                100 * 1024 + 1,
                cfg!(native_development) && !cfg!(fs_development_make),
            ),
            (
                0x9c0000,
                176 * 1024,
                cfg!(native_development) && !cfg!(fs_development_make),
            ),
            (0x9c0000, 176 * 1024 + 1, false),
            (0x9c0001, 27_728, false),
            (
                0xb00000,
                1,
                cfg!(all(native_development, fs_development_make)),
            ),
            (
                0xb00000,
                320 * 1024,
                cfg!(all(native_development, fs_development_make)),
            ),
            (0xb00000, 0, false),
            (0xb00000, 320 * 1024 + 1, false),
            (0xb00001, 4096, false),
            (0xaff000, 4096, false),
            (0xb50000, 4096, false),
        ] {
            LAST.with(|last| *last.borrow_mut() = None);
            let status = native.exec_cached(0xb0000106, 15, &args, address, length);
            let expected = if cfg!(native_package_import) && valid_span {
                assert_eq!(status, 0);
                Some((
                    0x2300b,
                    [
                        0xa001,
                        0xb0000106,
                        address as u64,
                        15,
                        args.as_ptr() as u64,
                        length as u64,
                    ],
                ))
            } else {
                assert_eq!(status, -22);
                None
            };
            LAST.with(|last| assert_eq!(*last.borrow(), expected));
        }
    }
    #[cfg(native_package_query)]
    #[test]
    fn actual_query_controls_bind_cache_windows_shell_source_and_packed_root() {
        let mut native = Native;
        let args = [0; FILE_ARGUMENT_BYTES];
        for address in [0x910000, 0x954000] {
            LAST.with(|last| *last.borrow_mut() = None);
            let status = native.exec_cached(0xb0000106, 15, &args, address, 208088);
            assert_eq!(status, if cfg!(fs_development_make) { -22 } else { 0 });
            LAST.with(|last| {
                assert_eq!(
                    *last.borrow(),
                    if cfg!(fs_development_make) {
                        None
                    } else {
                        Some((
                            0x2300b,
                            [
                                0xa001,
                                0xb0000106,
                                address as u64,
                                15,
                                args.as_ptr() as u64,
                                208088,
                            ],
                        ))
                    }
                );
            });
        }
        for (address, length) in [
            (0x910001, 4096),
            (0x954001, 4096),
            (0x954000, 278529),
            (0x910000, 0),
        ] {
            LAST.with(|last| *last.borrow_mut() = None);
            assert_eq!(
                native.exec_cached(0xb0000106, 15, &args, address, length),
                -22
            );
            LAST.with(|last| assert_eq!(*last.borrow(), None));
        }
        assert_eq!(native.exec_shell(0xb0000106, 16, &args), 0);
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((
                    0x23007,
                    [0xa001, 0xb0000106, 0xc001, 16, args.as_ptr() as u64, 0]
                ))
            )
        });
        let record = [0; QUERY_LAUNCH_BYTES];
        assert_eq!(native.launch_query(&record, 31, 32), 0);
        LAST.with(|last| {
            assert_eq!(
                *last.borrow(),
                Some((0x2300a, [0xa001, 0xc002, 1, record.as_ptr() as u64, 31, 32]))
            )
        });
    }
    #[cfg(native_package_bytecount)]
    #[test]
    fn actual_package_file_exec_checks_fixed_snapshot_and_selected_bounds() {
        let args = [0u8; 272];
        for length in [1, 4096, 4097, 42904, 49152] {
            assert_eq!(
                native::exec_file_snapshot(0xb0000103, 101, &args, 0x904000, length),
                0
            );
            LAST.with(|last| {
                assert_eq!(
                    *last.borrow(),
                    Some((
                        0x2300b,
                        [
                            0xa001,
                            0xb0000103,
                            0x904000,
                            101,
                            args.as_ptr() as u64,
                            length as u64
                        ]
                    ))
                )
            });
        }
        for (address, length) in [
            (0x904000, 0),
            (0x904000, 49153),
            (0x904001, 42904),
            (0x903fff, 42904),
            (0x900000, 4096),
        ] {
            LAST.with(|last| *last.borrow_mut() = None);
            assert_eq!(
                native::exec_file_snapshot(0xb0000103, 101, &args, address, length),
                -22
            );
            LAST.with(|last| assert_eq!(*last.borrow(), None, "NO_INVALID_PACKAGE_SNAPSHOT_TRAP"));
        }
        let mut native = Native;
        LAST.with(|last| *last.borrow_mut() = None);
        assert_eq!(native.exec_file(0xb0000103, 101, &args, &[0u8; 4096]), -22);
        LAST.with(|last| assert_eq!(*last.borrow(), None, "NO_HEAP_PACKAGE_SNAPSHOT_TRAP"));
    }
    #[test]
    fn actual_native_app_launch_uses_exact_record_and_four_endpoint_seam() {
        let mut native = Native;
        let record = [0u8; 320];
        assert_eq!(native.launch_app(&record, 0xd1010101, 0xd1000102), 0);
        LAST.with(|cell| {
            assert_eq!(
                *cell.borrow(),
                Some((
                    0x2300a,
                    [
                        0xa001,
                        0xc002,
                        1,
                        record.as_ptr() as u64,
                        0xd1010101,
                        0xd1000102
                    ]
                )),
                "ACTUAL_APP_LAUNCH_REGISTERS"
            )
        });
    }
    #[test]
    fn observation_and_deadline_errors_ignore_aux_and_keep_tie_precedence() {
        assert_eq!(core::mem::size_of::<Option<Deadline>>(), 8);
        assert_eq!(Deadline::after(0, 0), Err(-22));
        assert_eq!(Deadline::after(u64::MAX, 500), Err(-22));
        let d = Deadline::after(10, 500).unwrap();
        for error in [-13, -110, -125] {
            assert_eq!(d.check((error, u64::MAX, u64::MAX)), Err(error));
        }
        assert_eq!(d.check((1, 0, 0)), Err(-5));
        assert_eq!(d.check((0, u64::MAX, 0)), Err(-28));
        assert_eq!(d.check((0, 7, 509)), Ok(7));
        assert_eq!(d.check((0, 8, 510)), Err(-110));
    }
}
