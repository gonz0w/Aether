// SPDX-License-Identifier: BSD-2-Clause
use super::*;
use filesystem_service::{Message, message, put};
use std::{cell::RefCell, collections::VecDeque, rc::Rc, vec::Vec};
struct Script(VecDeque<Message>, Rc<RefCell<Vec<Message>>>);
impl Channel for Script {
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        self.1.borrow_mut().push(*frame);
        Ok(())
    }
    fn receive(&mut self, frame: &mut Message) -> Result<(), i64> {
        *frame = self.0.pop_front().ok_or(-32)?;
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        [0, 0]
    }
}
#[derive(Default)]
struct Kernel {
    bytes: usize,
    sealed: bool,
    revoked: bool,
}
impl Staging for Kernel {
    fn begin(&mut self, _: u64) -> i64 {
        71
    }
    fn append(&mut self, grant: u64, offset: u64, bytes: &[u8]) -> i64 {
        assert_eq!(grant, 71);
        assert_eq!(offset as usize, self.bytes);
        self.bytes += bytes.len();
        0
    }
    fn seal(&mut self, _: u64) -> i64 {
        self.sealed = true;
        0
    }
    fn revoke(&mut self, _: u64) -> i64 {
        self.revoked = true;
        0
    }
}
fn entry(handle: u64, kind: u64, size: u64) -> Message {
    let mut frame = message(1, 0);
    put(&mut frame, 3, handle);
    put(&mut frame, 4, kind);
    put(&mut frame, 5, size);
    frame
}
fn run(role: Role, bytes: &[u8], pin: &'static [u8]) -> (Result<u64, i64>, Kernel) {
    let (name, _) = selected(role).unwrap();
    let mut replies = VecDeque::from([
        entry(1, 1, 0),
        entry(2, 2, bytes.len() as u64),
        entry(2, 2, bytes.len() as u64),
    ]);
    for chunk in bytes.chunks(4096) {
        let mut frame = message(1, 0);
        put(&mut frame, 5, chunk.len() as u64);
        replies.push_back(frame);
        for body in chunk.chunks(64) {
            let mut frame = [0; 64];
            frame[..body.len()].copy_from_slice(body);
            replies.push_back(frame);
        }
    }
    replies.push_back(message(1, 0)); // EOF
    replies.push_back(entry(2, 2, bytes.len() as u64));
    replies.push_back(message(1, 0)); // close
    let sent = Rc::new(RefCell::new(Vec::new()));
    let mut client =
        Client::connect(Script(replies, sent.clone()), 1, 3).unwrap_or_else(|_| panic!("connect"));
    let mut image = Image {
        kernel: Kernel::default(),
        hash: Hash([0; 16]),
        pin,
    };
    let result = desktop_file::stage_connected(&mut client, &mut image, name);
    assert_eq!(&sent.borrow()[1][..name.len()], name);
    (result, image.kernel)
}
const MANAGER: &[u8] = include_bytes!(env!("AETHER_TEST_MANAGER"));
const MODULE: &[u8] = include_bytes!(env!("AETHER_TEST_MODULE"));
#[test]
fn installed_bytes_stream_and_seal_under_exact_roles() {
    for (role, bytes) in [(Role::Manager, MANAGER), (Role::Module, MODULE)] {
        let (_, pin) = selected(role).unwrap();
        let (result, kernel) = run(role, bytes, pin);
        assert_eq!(result, Ok(71));
        assert!(kernel.sealed && !kernel.revoked);
        assert_eq!(kernel.bytes, bytes.len());
    }
}
#[cfg(native_desktop_services)]
#[test]
fn service_images_are_distinct_and_verified_before_seal() {
    for (role, data) in [
        (
            Role::XServer,
            &include_bytes!(env!("AETHER_TEST_XSERVER"))[..],
        ),
        (
            Role::GoClient,
            &include_bytes!(env!("AETHER_TEST_GOCLIENT"))[..],
        ),
    ] {
        let (_, pin) = selected(role).unwrap();
        assert_eq!(run(role, data, pin).0, Ok(71));
        let mut changed = data.to_vec();
        changed[0] ^= 1;
        let (result, kernel) = run(role, &changed, pin);
        assert_eq!(result, Err(-8));
        assert!(kernel.revoked && !kernel.sealed);
    }
}

#[test]
fn wrong_role_and_changed_tail_never_seal() {
    let (_, pin) = selected(Role::Module).unwrap();
    let (result, kernel) = run(Role::Module, MANAGER, pin);
    assert_eq!(result, Err(-8));
    assert!(!kernel.sealed);
    let mut bytes = MODULE.to_vec();
    *bytes.last_mut().unwrap() ^= 1;
    let (result, kernel) = run(Role::Module, &bytes, pin);
    assert_eq!(result, Err(-8));
    assert!(kernel.revoked && !kernel.sealed);
}
#[test]
fn selected_entry_matches_kernel_query_argument_layout() {
    let mut record = [0; 512];
    arguments(&mut record);
    assert_eq!(&record[6..8], &[1, 0]);
    assert_eq!(&record[8..16], &[0; 8]);
    assert_eq!(&record[16..18], &[0; 2]);
    if cfg!(native_desktop_module_probe) {
        assert_eq!(record[0], 1);
        assert_eq!(
            &record[128..128 + desktop_exec::MODULE_PATH.len()],
            desktop_exec::MODULE_PATH
        );
    } else {
        assert_eq!(&record[128..149], b"/usr/local/bin/fvwm3\0");
        assert_eq!(&record[18..20], &[21, 0]);
        if cfg!(native_desktop_manager_probe) {
            assert_eq!(record[0], 2);
            assert_eq!(&record[149..152], b"-V\0");
        } else if cfg!(native_desktop_services) {
            // The packaged FVWM defaults already launch FvwmMFL. Keep a
            // command to suppress startup-file search, without a second launch.
            assert_eq!(&record[..4], &[5, 0, 3, 0]);
            let expected =
                b"/usr/local/bin/fvwm3\0-d\0:0\0-c\0ModulePath /usr/local/libexec/fvwm3/1.1.6\0";
            assert_eq!(&record[128..128 + expected.len()], expected);
            let env = b"DISPLAY=:0\0FVWM_USERDIR=/tmp/f\0FVWMMFL_SOCKET_PATH=/tmp/f\0";
            assert_eq!(
                &record[128 + expected.len()..128 + expected.len() + env.len()],
                env
            );
        } else {
            assert_eq!(record[0], 7);
            assert_eq!(&record[149..152], b"-d\0");
        }
    }
}

#[test]
fn trusted_owner_can_stage_after_admission_without_reopening_bootstrap() {
    use filesystem_remote_descriptors::{NativeIdentity, ProcessError, ProcessFiles};
    let sent = Rc::new(RefCell::new(Vec::new()));
    let script = Script(VecDeque::from([entry(1, 1, 0)]), sent);
    let mut files = ProcessFiles::connect(script, 1).unwrap_or_else(|_| panic!("connect"));
    let id = NativeIdentity::admitted(1, 1, 0xb0000102).unwrap();
    files.admitted_shell(id, 7).unwrap();
    assert_eq!(
        files.bootstrap_client(|_| panic!("bootstrap after admission")),
        Err::<(), _>(ProcessError::Busy)
    );
    assert_eq!(files.desktop_client(|_| 17), Ok(17));
}
