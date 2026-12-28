// SPDX-License-Identifier: BSD-2-Clause
extern crate std;
use super::*;
use filesystem_service::{Message, put};
use std::{boxed::Box, collections::VecDeque};
struct Wire(VecDeque<Message>);
impl Channel for Wire {
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        *out = self.0.pop_front().ok_or(-5)?;
        Ok(())
    }
    fn send(&mut self, _: &Message) -> Result<(), i64> {
        panic!("unexpected disk request")
    }
    fn close(&mut self) -> [i64; 2] {
        [0; 2]
    }
}
fn binding(slot: u8) -> Binding {
    Binding {
        slot,
        process_generation: 1,
        handle: 0xb0000100 | u64::from(slot + 1),
        map_generation: u64::from(slot),
    }
}
#[test]
fn graphical_shells_start_empty_and_settle_independently() {
    let mut queue = VecDeque::new();
    for token in [1, 2] {
        let mut raw = [0; 64];
        raw[..8].copy_from_slice(filesystem_service::MAGIC);
        for (at, value) in [(2, 1), (3, token), (4, 1), (5, 2)] {
            put(&mut raw, at, value);
        }
        queue.push_back(raw);
    }
    let payload = Payload {
        image: &[],
        installed: &[],
        wc_image: &[],
        wc_installed: &[],
        tools_image: &[],
        tools_installed: &[],
        #[cfg(fs_development_cc)]
        runner_image: b"runner",
        #[cfg(fs_development_cc)]
        runner_slot: 0,
        #[cfg(fs_development_cc)]
        runner_delta: 0,
        #[cfg(fs_development_cc)]
        puff_sources: &[],
        #[cfg(fs_development_cc)]
        zlib_sources: &[],
        #[cfg(fs_development_make)]
        make_image: b"make",
        #[cfg(fs_development_make)]
        make_installed: b"make",
    };
    let mut slot = Box::new(MaybeUninit::<Files<Wire>>::uninit());
    Files::connect_in_place(&mut slot, Wire(queue), 1, payload).unwrap();
    // SAFETY: connect_in_place initialized every field in the final allocation.
    let mut files = unsafe { slot.assume_init() };
    files.descriptions.source.ready = true;
    let source = &mut files.descriptions.source;
    for (name, output) in [("0", "0"), ("130", "130"), ("1", "1"), ("2", "2")] {
        let path = std::format!("/dev/desktop-result/{name}");
        let node = source.resolve(source::PM, path.as_bytes()).unwrap();
        let metadata = source.metadata(node);
        assert_eq!(u64::from_le_bytes(metadata[8..16].try_into().unwrap()), 0o100400);
        assert_eq!(u64::from_le_bytes(metadata[..8].try_into().unwrap()), output.len() as u64 + 1);
    }
    files.admit_root(binding(1)).unwrap();
    #[cfg(fs_development_cc)]
    assert!(files.serial_package_window());
    files.cwd[0] = 9;
    files.admit_graphical_shell(binding(2)).unwrap();
    files.admit_graphical_shell(binding(3)).unwrap();
    assert_eq!(files.cwd[1], source::PM);
    assert_eq!(files.cwd[2], source::PM);
    for view in [1, 2] {
        assert_eq!(files.descriptions.file_view_in(view), Ok((0, 0)));
    }
    assert_eq!(files.fork_allowed(binding(2)), Ok(()));
    files.inherit(binding(2), binding(4)).unwrap();
    files.inherit(binding(3), binding(5)).unwrap();
    #[cfg(fs_development_cc)]
    assert!(!files.serial_package_window());
    assert_eq!(files.fork_allowed(binding(3)), Err(Error::Remote(-11)));
    files.settle(binding(4)).unwrap();
    assert_eq!(files.fork_allowed(binding(3)), Ok(()));
    files.cwd[1] = 8;
    assert_eq!(files.cwd[2], source::PM);
    files.settle(binding(2)).unwrap();
    assert!(files.view(binding(3)).is_ok());
    assert!(files.admit_graphical_shell(binding(1)).is_err());
    assert!(files.admit_graphical_shell(binding(4)).is_err());
    assert!(files.admit_graphical_shell(binding(3)).is_err());
    #[cfg(fs_development_cc)]
    {
        assert!(!files.serial_package_window());
        files.settle(binding(5)).unwrap();
        files.settle(binding(3)).unwrap();
        assert!(files.serial_package_window());
    }
}

#[cfg(fs_development_cc)]
#[test]
fn desktop_package_runner_accepts_only_one_installed_name_on_offline_slate() {
    let mut a = Arguments { args: [&[]; 20], env: [&[]; ENV_COUNT], argc: 2, envc: 6 };
    a.env[..6].copy_from_slice(&[b"PATH=/pkg", b"LC_ALL=C", b"HOME=/home",
        b"PWD=/home", b"ROOT=/pkg", b"TMPDIR=/home"]);
    a.args[0] = b"/bin/run";
    a.args[1] = b"@new";
    assert_eq!(development_command(b"/bin/run", &a).is_ok(),
        cfg!(all(native_interactive, fs_visible_roles, native_desktop_personal, not(native_desktop_network))));
    a.argc = 3;
    a.args[2] = b"extra";
    assert!(development_command(b"/bin/run", &a).is_err());
    a.argc = 2;
    for name in [b"new".as_slice(), b"@", b"@../new", b"@cc", b"--read=a", b"--create=b"] {
        a.args[1] = name;
        assert!(development_command(b"/bin/run", &a).is_err());
    }
    a.args[..2].copy_from_slice(&[b"/bin/cc", b"@new"]);
    assert!(development_command(b"/bin/cc", &a).is_err());
}
