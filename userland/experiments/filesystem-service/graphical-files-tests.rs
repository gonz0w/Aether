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
    let payload = graphical_payload();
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

fn graphical_payload() -> Payload<'static> {
    Payload {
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
    }
}

#[cfg(fs_visible_roles)]
struct LoanWire {
    incoming: VecDeque<Message>,
    requests: VecDeque<Message>,
}
#[cfg(fs_visible_roles)]
impl Channel for LoanWire {
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        *out = self.incoming.pop_front().expect("missing visible read reply");
        Ok(())
    }
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        let role = word(frame, 3);
        let offset = word(frame, 4);
        assert!((1..=6).contains(&role));
        assert!(matches!(offset, 0 | 4096));
        let mut expected = [0; 64];
        expected[..8].copy_from_slice(filesystem_service::MAGIC);
        for (at, value) in [(1, 20), (2, 1), (3, role), (4, offset)] {
            put(&mut expected, at, value);
        }
        assert_eq!(*frame, expected);
        self.requests.push_back(*frame);
        let bytes = match role {
            1 => b"manager".as_slice(),
            2 => b"module".as_slice(),
            _ => b"other".as_slice(),
        };
        let mut reply = [0; 64];
        reply[..8].copy_from_slice(filesystem_service::MAGIC);
        for (at, value) in [(2, 1), (3, role), (4, offset), (5, bytes.len() as u64)] {
            put(&mut reply, at, value);
        }
        self.incoming.push_back(reply);
        let mut data = [0; 64];
        data[..bytes.len()].copy_from_slice(bytes);
        self.incoming.push_back(data);
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        [0; 2]
    }
}

#[cfg(fs_visible_roles)]
fn visible_files() -> Box<Files<LoanWire>> {
    let mut incoming = VecDeque::new();
    for token in [1, 2] {
        let mut raw = [0; 64];
        raw[..8].copy_from_slice(filesystem_service::MAGIC);
        for (at, value) in [(2, 1), (3, token), (4, 1), (5, 2)] {
            put(&mut raw, at, value);
        }
        incoming.push_back(raw);
    }
    let mut slot = Box::new(MaybeUninit::<Files<LoanWire>>::uninit());
    let wire = LoanWire { incoming, requests: VecDeque::new() };
    Files::connect_in_place(&mut slot, wire, 1, graphical_payload()).unwrap();
    // SAFETY: connect_in_place initialized every field in the final allocation.
    let mut files = unsafe { slot.assume_init() };
    files.descriptions.source.ready = true;
    files.admit_root(binding(1)).unwrap();
    files
}

#[cfg(fs_visible_roles)]
fn request_count(files: &mut Files<LoanWire>) -> usize {
    let mut count = 0;
    files.configure(|wire| {
        count = wire.requests.len();
        assert!(wire.incoming.is_empty());
        Ok(())
    }).unwrap();
    count
}

#[cfg(fs_visible_roles)]
fn deny_live_visible_reads(files: &mut Files<LoanWire>) {
    let before = request_count(files);
    for role in [1, 2] {
        assert_eq!(files.visible_read(role, 0, &mut [0; 4096]), Err(Error::Invalid));
    }
    assert_eq!(request_count(files), before);
}

#[cfg(fs_visible_roles)]
#[test]
fn graphical_initial_visible_reads_keep_the_other_boot_roles() {
    let mut files = visible_files();
    for role in [3, 6] {
        let mut out = [0; 4096];
        assert_eq!(files.visible_read(role, 0, &mut out), Ok(5));
        assert_eq!(&out[..5], b"other");
    }
    assert_eq!(request_count(&mut files), 2);
}

#[cfg(all(fs_visible_roles, native_desktop_restart))]
#[test]
fn graphical_restart_reads_only_pinned_images_through_the_real_client() {
    let mut files = visible_files();
    files.admit_graphical_shell(binding(2)).unwrap();
    files.admit_graphical_shell(binding(3)).unwrap();
    let before = (files.views, files.cwd, files.shell, files.graphical, files.sequence);
    let roots = (files.descriptions.source.client.root().unwrap(),
        files.descriptions.source.client.home().unwrap());
    for (role, offset, expected) in [
        (1, 0, b"manager".as_slice()), (1, 4096, b"manager".as_slice()),
        (2, 0, b"module".as_slice()), (2, 4096, b"module".as_slice()),
    ] {
        let mut out = [0xa5; 4096];
        assert_eq!(files.visible_read(role, offset, &mut out), Ok(expected.len()));
        assert_eq!(&out[..expected.len()], expected);
        assert_eq!(&out[expected.len()..], &[0; 4096][expected.len()..]);
    }
    assert_eq!(request_count(&mut files), 4);
    assert_eq!(before, (files.views, files.cwd, files.shell, files.graphical, files.sequence));
    assert_eq!(roots, (files.descriptions.source.client.root().unwrap(),
        files.descriptions.source.client.home().unwrap()));
    for view in 0..3 {
        assert_eq!(files.descriptions.file_view_in(view), Ok((0, 0)));
    }
}

#[cfg(all(fs_visible_roles, native_desktop_restart))]
#[test]
fn graphical_restart_image_reads_preserve_all_live_view_guards() {
    let mut files = visible_files();
    files.admit_graphical_shell(binding(2)).unwrap();
    files.admit_graphical_shell(binding(3)).unwrap();
    for role in [0, 3, 4, 5, 6, 7, 8, 9, 10, u64::MAX] {
        assert_eq!(files.visible_read(role, 0, &mut [0; 4096]), Err(Error::Invalid));
    }
    for offset in [1, 4095, 4097, 5 * 1024 * 1024, u64::MAX] {
        assert_eq!(files.visible_read(1, offset, &mut [0; 4096]), Err(Error::Invalid));
    }
    for i in 0..3 {
        let saved = files.views[i].take();
        deny_live_visible_reads(&mut files);
        files.views[i] = saved;
    }
    for i in 1..3 {
        files.graphical[i] = false;
        deny_live_visible_reads(&mut files);
        files.graphical[i] = true;
    }
    for i in 0..3 {
        files.shell[i] = false;
        deny_live_visible_reads(&mut files);
        files.shell[i] = true;
    }
    for i in 0..files.pending.len() {
        files.pending[i] = true;
        deny_live_visible_reads(&mut files);
        files.pending[i] = false;
    }
    files.ticket = Some((binding(1), Exec::Shell));
    deny_live_visible_reads(&mut files);
    files.ticket = None;
    files.retired = true;
    deny_live_visible_reads(&mut files);
    files.retired = false;
    files.descriptions.source.ready = false;
    deny_live_visible_reads(&mut files);
    files.descriptions.source.ready = true;
    files.inherit(binding(2), binding(4)).unwrap();
    deny_live_visible_reads(&mut files);
    files.settle(binding(4)).unwrap();
    assert_eq!(request_count(&mut files), 0);
    assert_eq!(files.visible_read(1, 0, &mut [0; 4096]), Ok(7));

    let mut ordinary = visible_files();
    ordinary.inherit(binding(1), binding(2)).unwrap();
    ordinary.inherit(binding(1), binding(3)).unwrap();
    deny_live_visible_reads(&mut ordinary);
}

#[cfg(all(fs_visible_roles, not(native_desktop_restart)))]
#[test]
fn graphical_visible_reads_keep_the_normal_profile_barrier() {
    let mut files = visible_files();
    files.admit_graphical_shell(binding(2)).unwrap();
    files.admit_graphical_shell(binding(3)).unwrap();
    deny_live_visible_reads(&mut files);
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
