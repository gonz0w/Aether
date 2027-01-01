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
        #[cfg(native_desktop_visible)]
        (
            Role::Display,
            &include_bytes!(env!("AETHER_TEST_DISPLAY"))[..],
        ),
        #[cfg(native_desktop_visible)]
        (
            Role::Terminal,
            &include_bytes!(env!("AETHER_TEST_TERMINAL"))[..],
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
            // Check every offset and the complete record, including zero padding.
            #[cfg(native_desktop_visible)]
            let visible: Vec<_> = include_bytes!(env!("AETHER_VISIBLE_ARGV"))
                .split_inclusive(|c| *c == b'\n')
                .map(|line| line.strip_suffix(b"\n").unwrap())
                .collect();
            #[cfg(native_desktop_visible)]
            let argv = visible.as_slice();
            #[cfg(not(native_desktop_visible))]
            let argv: &[&[u8]] = &[
                b"/usr/local/bin/fvwm3",
                b"-d",
                b":0",
                b"-c",
                b"ModulePath /usr/local/libexec/fvwm3/1.1.6",
                #[cfg(native_desktop_stock)]
                b"-c",
                #[cfg(native_desktop_stock)]
                b"AddToFunc StartFunction I Module FvwmDesktop",
            ];
            let env: &[&[u8]] = &[
                b"DISPLAY=:0",
                b"FVWM_USERDIR=/tmp/f",
                #[cfg(not(native_desktop_stock))]
                b"FVWMMFL_SOCKET_PATH=/tmp/f",
                #[cfg(native_desktop_stock)]
                b"FVWM_DESKTOP_SOCKET=/tmp/w",
            ];
            let mut expected = [0u8; 512];
            expected[0] = argv.len() as u8;
            expected[2] = 3;
            expected[6] = 1;
            let mut used = 0u16;
            for (base, strings) in [(16, argv), (56, env)] {
                for (i, string) in strings.iter().enumerate() {
                    let at = base + 2 * i;
                    expected[at..at + 2].copy_from_slice(&used.to_le_bytes());
                    let pos = 128 + usize::from(used);
                    expected[pos..pos + string.len()].copy_from_slice(string);
                    used += string.len() as u16 + 1;
                }
            }
            expected[4..6].copy_from_slice(&used.to_le_bytes());
            assert_eq!(record, expected);
            #[cfg(native_desktop_visible)]
            std::fs::write(env!("AETHER_VISIBLE_RECORD"), record).unwrap();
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

#[cfg(native_desktop_visible)]
#[test]
fn visible_role_pages_seal_only_complete_matching_images() {
    struct Upload<'a>(&'a mut Kernel);
    impl Staging for Upload<'_> {
        fn begin(&mut self, size: u64) -> i64 {
            self.0.begin(size)
        }
        fn append(&mut self, g: u64, at: u64, data: &[u8]) -> i64 {
            self.0.append(g, at, data)
        }
        fn seal(&mut self, g: u64) -> i64 {
            self.0.seal(g)
        }
        fn revoke(&mut self, g: u64) -> i64 {
            self.0.revoke(g)
        }
    }
    let terminal = &include_bytes!(env!("AETHER_TEST_TERMINAL"))[..];
    let images: &[(Role, &[u8])] = &[
        (Role::Manager, MANAGER),
        (Role::Module, MODULE),
        (Role::XServer, include_bytes!(env!("AETHER_TEST_XSERVER"))),
        (Role::GoClient, include_bytes!(env!("AETHER_TEST_GOCLIENT"))),
        (Role::Display, include_bytes!(env!("AETHER_TEST_DISPLAY"))),
        (Role::Terminal, terminal),
        (Role::Terminal, terminal),
        #[cfg(native_desktop_network)]
        (Role::Driver, include_bytes!(env!("AETHER_TEST_NETDRV"))),
        #[cfg(native_desktop_network)]
        (Role::Protocol, include_bytes!(env!("AETHER_TEST_NETSTACK"))),
        #[cfg(native_desktop_network)]
        (Role::NetworkClient, include_bytes!(env!("AETHER_TEST_NETCHECK"))),
    ];
    for (i, &(role, bytes)) in images.iter().enumerate() {
        let mut kernel = Kernel::default();
        let mut next = 0;
        let result = stage_pages(Upload(&mut kernel), role, |number, offset, page| {
            assert_eq!(number, (if i < 6 { i + 1 } else { i }) as u64);
            assert_eq!(offset as usize, next);
            let n = (bytes.len() - next).min(page.len());
            page[..n].copy_from_slice(&bytes[next..next + n]);
            next += n;
            n as i64
        });
        assert_eq!(result, Ok(71));
        assert_eq!(kernel.bytes, bytes.len());
        assert!(kernel.sealed && !kernel.revoked);
    }
    for bad in [-32, 0, 1, 4097, 4096] {
        let mut kernel = Kernel::default();
        let result = stage_pages(Upload(&mut kernel), Role::Terminal, |_, offset, page| {
            let at = offset as usize;
            let n = (terminal.len() - at).min(page.len());
            page[..n].copy_from_slice(&terminal[at..at + n]);
            if at == 4096 {
                page[0] ^= 1;
                return bad;
            }
            n as i64
        });
        assert_eq!(
            result,
            Err(match bad {
                -32 => -32,
                4096 => -8,
                _ => -5,
            })
        );
        assert!(kernel.revoked && !kernel.sealed);
    }
}

#[cfg(native_desktop_stock)]
#[test]
fn stock_role_names_and_pins_are_independent() {
    let (panel, panel_pin) = selected(Role::Module).unwrap();
    let (worker, worker_pin) = selected(Role::GoClient).unwrap();
    assert_eq!(panel, b"FvwmDesktop");
    assert_eq!(worker, b"fvwm-desktop-worker");
    assert_ne!(&panel_pin[8..], &worker_pin[8..]);
    assert_eq!(run(Role::GoClient, MODULE, worker_pin).0, Err(-8));
}
