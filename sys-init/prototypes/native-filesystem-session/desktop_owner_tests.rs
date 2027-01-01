// SPDX-License-Identifier: BSD-2-Clause
use super::*;
use filesystem_service::{message, put as fs_put};
use std::{cell::RefCell, rc::Rc, vec::Vec};
#[derive(Default)]
struct Seen {
    fs: Vec<u8>,
    parent: Vec<u8>,
    child: Vec<u8>,
    services: [Vec<u8>; 2],
    outputs: [Vec<u8>; 4],
    launch: Vec<u8>,
    arguments: Vec<u8>,
    calls: Vec<u64>,
    pairs: u64,
    receipt: (i64, u64, u64),
    published: bool,
    fail_exec: bool,
    fail_publish: bool,
    bad_receipt: bool,
    #[cfg(native_desktop_services)]
    go_status: Option<u8>,
    #[cfg(native_desktop_services)]
    stops: Vec<u64>,
    #[cfg(native_desktop_services)]
    reclaims: Vec<u64>,
}
#[derive(Clone)]
struct Mock(Rc<RefCell<Seen>>);
impl af07_transport::Kernel for Mock {
    fn transfer(&mut self, endpoint: u64, bytes: &mut [u8], writing: bool) -> i64 {
        let mut s = self.0.borrow_mut();
        if writing {
            match endpoint {
                101 => {}
                201 => s.outputs[0].extend_from_slice(bytes),
                401 => s.outputs[2].extend_from_slice(bytes),
                501 => s.outputs[3].extend_from_slice(bytes),
                301 => {
                    if !s.arguments.is_empty() {
                        assert!(s.published, "startup before publish deadlocks");
                    }
                    s.outputs[1].extend_from_slice(bytes);
                }
                _ => panic!("unexpected writer {endpoint}"),
            }
            return bytes.len() as i64;
        }
        let input = match endpoint {
            100 => &mut s.fs,
            202 => &mut s.parent,
            302 => &mut s.child,
            402 => &mut s.services[0],
            502 => &mut s.services[1],
            _ => panic!("unexpected reader {endpoint}"),
        };
        if input.is_empty() {
            return -11;
        }
        let n = bytes.len().min(input.len());
        bytes[..n].copy_from_slice(&input[..n]);
        input.drain(..n);
        n as i64
    }
    fn wait(&mut self, _: u64) -> i64 {
        panic!("unexpected wait")
    }
    fn close(&mut self, _: u64) -> i64 {
        0
    }
}
impl Control for Mock {
    fn park_events(&mut self, _: u64, _: Option<Deadline>) -> owner_control::Status {
        panic!("park")
    }
    fn ctl(&mut self, op: u64, handle: u64, _: u64) -> owner_control::Status {
        let mut s = self.0.borrow_mut();
        s.calls.push(op);
        match op {
            0x24000 => {
                s.pairs += 1;
                let v = 200 + (s.pairs - 1) * 2;
                (v as i64, v + 1, 0)
            }
            #[cfg(native_desktop_services)]
            0x20001 if s.reclaims.contains(&handle) => (-9, 0, 0),
            #[cfg(native_desktop_services)]
            0x20001 if s.stops.contains(&handle) => (144, 1, 3),
            #[cfg(native_desktop_services)]
            0x20001 if handle == 0xb0000105 && s.go_status.is_some() => {
                (1 + i64::from(s.go_status.unwrap()), 1, 1)
            }
            #[cfg(native_desktop_services)]
            0x20007 => {
                s.stops.push(handle);
                (0, 0, 0)
            }
            #[cfg(native_desktop_services)]
            0x20002 => {
                s.reclaims.push(handle);
                (0, 0, 0)
            }
            0x20001 => (0, 1, 0),
            0x2a000 => (0, 1, 0),
            0x23004 => {
                assert!([0xb0000102, 0xb0000103].contains(&handle));
                (55, 0, 0)
            }
            0x23005 => (0, 0, 0),
            _ => panic!("ctl {op:x}"),
        }
    }
    #[cfg(native_desktop_services)]
    fn desktop_image(&mut self, op: u64, grant: u64, _: &[u8], _: u64) -> i64 {
        let mut s = self.0.borrow_mut();
        s.calls.push(op);
        if op == 0x2300c {
            return 0x100000001;
        }
        assert_eq!(grant, 0x100000001);
        0
    }
    #[cfg(native_desktop_services)]
    fn launch_desktop_image(
        &mut self,
        slot: u64,
        grant: u64,
        args: &[u8; 512],
        reader: u64,
        writer: u64,
    ) -> owner_control::Status {
        let mut s = self.0.borrow_mut();
        assert_eq!(grant, 0x100000001);
        assert_eq!(s.calls.last(), Some(&0x2300e));
        let (name, base, target) = match slot {
            0 => ("/usr/local/bin/fvwm3", 200, 1),
            3 => ("/usr/libexec/aether/Xvfb", 400, 3),
            4 => (
                if cfg!(native_desktop_stock) {
                    "/usr/local/libexec/fvwm3/1.1.6/fvwm-desktop-worker"
                } else if cfg!(native_desktop_visible) {
                    "/usr/local/bin/FvwmCommand"
                } else {
                    "/usr/libexec/aether/go-command-client"
                },
                500,
                4,
            ),
            _ => panic!("wrong destination"),
        };
        assert_eq!(&args[128..128 + name.len()], name.as_bytes());
        assert_eq!((reader, writer), (base, base + 3));
        s.pairs = if slot == 0 { 100 } else { 150 };
        s.calls.push(0x23002);
        (0xb0000101 + target, 0, 0)
    }
    fn launch_desktop(
        &mut self,
        arguments: &[u8; 512],
        reader: u64,
        writer: u64,
    ) -> owner_control::Status {
        assert_eq!((reader, writer), (200, 203));
        let mut s = self.0.borrow_mut();
        s.calls.push(0x23002);
        s.launch = arguments.to_vec();
        (0xb0000102, 0, 0)
    }
    fn exec_desktop(
        &mut self,
        process: u64,
        token: u64,
        arguments: &[u8; 512],
    ) -> owner_control::Status {
        assert_eq!((process, token), (0xb0000103, 55));
        let mut s = self.0.borrow_mut();
        s.calls.push(0x23007);
        if s.fail_exec {
            return (-13, 0, 0);
        }
        s.arguments = arguments.to_vec();
        s.receipt = (if s.bad_receipt { 54 } else { 55 }, 0xc002, 1);
        (0, 0, 0)
    }
    fn engine(&mut self, _: u64, _: u64) -> i64 {
        panic!("engine")
    }
    fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 {
        panic!("delegate")
    }
    fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
        panic!("ordinary launch")
    }
    fn copy(&mut self, parent: u64, slot: u32, token: u64, reader: u64, writer: u64) -> i64 {
        assert_eq!(
            (parent, slot, token, reader, writer),
            (0xb0000102, 2, 55, 300, 303)
        );
        self.0.borrow_mut().calls.push(0x23003);
        0xb0000103
    }
    fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 {
        panic!("console access")
    }
    fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
        panic!("ordinary exec")
    }
    fn receipt(&mut self, _: u64) -> owner_control::Status {
        self.0.borrow().receipt
    }
    fn publish(&mut self, process: u64, token: u64) -> i64 {
        assert_eq!((process, token), (0xb0000103, 55));
        let mut s = self.0.borrow_mut();
        s.calls.push(0x23009);
        if s.fail_publish {
            return -5;
        }
        assert_eq!(
            s.outputs[1].len(),
            368,
            "only fork startup and two close replies before publish"
        );
        s.published = true;
        s.receipt.2 = 0;
        0
    }
}
fn setup() -> (Mock, std::boxed::Box<MaybeUninit<Runtime<Mock>>>) {
    let mut greet = message(77, 0);
    fs_put(&mut greet, 3, 1);
    fs_put(&mut greet, 4, 1);
    let kernel = Mock(Rc::new(RefCell::new(Seen {
        fs: greet.to_vec(),
        ..Seen::default()
    })));
    (kernel, std::boxed::Box::new(MaybeUninit::uninit()))
}
#[test]
fn drain_is_profile_bound_and_never_renews() {
    let (kernel, mut slot) = setup();
    let channel = Framed(Endpoints::new(kernel.clone(), 100, 101).ok().unwrap());
    let runtime =
        Runtime::connect_in_place(&mut slot, kernel.clone(), 99, channel, 77, 10000).unwrap();
    let deadline = runtime.begin_drain().unwrap();
    let ticks = if cfg!(native_desktop_joint_probe) {
        1500
    } else {
        500
    };
    assert_eq!(deadline.get(), ticks);
    assert_eq!(deadline.check((0, 17, ticks - 1)), Ok(17));
    assert_eq!(deadline.check((0, 18, ticks)), Err(-110));
    assert!(runtime.begin_drain().is_err());
}

#[test]
fn compact_request_is_exact_and_preserves_full_hex() {
    let mut extra = [0; 304];
    #[cfg(native_desktop_stock)]
    extra[..11].copy_from_slice(b"FvwmDesktop");
    #[cfg(not(native_desktop_stock))]
    extra[..7].copy_from_slice(b"FvwmMFL");
    extra[32] = 4;
    for (i, s) in [b"6".as_slice(), b"3", b"ffffffffffffffff", b"8"]
        .iter()
        .enumerate()
    {
        extra[48 + i * 32..48 + i * 32 + s.len()].copy_from_slice(s);
    }
    assert_eq!(
        desktop_exec::request(&extra),
        Ok((6, 3, b"ffffffffffffffff".as_slice(), b"8".as_slice()))
    );
    for invalid in [b"03".as_slice(), b"16", b"-1", b"+1"] {
        let mut raw = extra;
        raw[48..80].fill(0);
        raw[48..48 + invalid.len()].copy_from_slice(invalid);
        assert!(desktop_exec::request(&raw).is_err());
    }
    for invalid in [
        b"0x0".as_slice(),
        b"A",
        b"",
        b"00",
        b"01",
        b"12345678901234567",
    ] {
        let mut raw = extra;
        raw[112..144].fill(0);
        raw[112..112 + invalid.len()].copy_from_slice(invalid);
        assert!(desktop_exec::request(&raw).is_err());
    }
}
#[test]
#[ignore = "requires --traffic-dir C transcript"]
fn actual_owner_traffic() {
    for mode in [
        "success",
        "denied",
        "bad_receipt",
        "publish_failure",
        "bad_context",
    ] {
        run_traffic(mode);
    }
}
fn run_traffic(mode: &str) {
    let dir = std::env::var_os("DESKTOP_TRAFFIC_DIR").expect("missing C transcript");
    let dir = std::path::PathBuf::from(dir);
    let (kernel, mut slot) = setup();
    {
        let mut s = kernel.0.borrow_mut();
        s.fail_exec = mode == "denied";
        s.bad_receipt = mode == "bad_receipt";
        s.fail_publish = mode == "publish_failure";
        s.parent = std::fs::read(dir.join("manager-requests.bin")).unwrap();
        s.child = std::fs::read(dir.join("child-requests.bin")).unwrap();
        if mode == "bad_context" {
            // ready32 + two close32 +608 exec; path begins after304 context.
            let offset = 32 + 64 + 304;
            s.child[offset] = b'x';
        }
        s.child
            .extend(std::fs::read(dir.join("module-requests.bin")).unwrap());
    }
    let channel = Framed(Endpoints::new(kernel.clone(), 100, 101).ok().unwrap());
    let runtime =
        Runtime::connect_in_place(&mut slot, kernel.clone(), 99, channel, 77, 10000).unwrap();
    // Match independently supplied channel-pair identities.
    kernel.0.borrow_mut().pairs = 0;
    let mut workspace = [0; 4096];
    runtime.launch_parent(&mut workspace).unwrap();
    // Second actual factory allocation creates the child's RPC endpoints.
    kernel.0.borrow_mut().pairs = 50;
    for step in std::fs::read_to_string(dir.join("steps.txt"))
        .unwrap()
        .lines()
    {
        let index = match step.trim() {
            "parent" => 0,
            "child" | "module" => 1,
            "" => continue,
            _ => panic!("step {step}"),
        };
        let exec_step = index == 1 && kernel.0.borrow().outputs[1].len() == 368;
        let result = runtime.poll(index, &mut workspace);
        if exec_step && mode != "success" {
            let s = kernel.0.borrow();
            if mode == "denied" || mode == "bad_context" {
                assert_eq!(result, Ok(true));
                assert_eq!(runtime.gate.phase(), fork_gate::Phase::Idle);
                assert_eq!(s.outputs[1].len(), 400);
                assert_eq!(&s.outputs[1][368..376], b"AEEXR001");
                assert!(
                    s.calls.contains(&0x23005),
                    "confirmed denial must thaw once"
                );
            } else {
                assert!(result.is_err());
                assert_eq!(runtime.gate.phase(), fork_gate::Phase::Retired);
                assert_eq!(
                    s.outputs[1].len(),
                    368,
                    "no startup or denial after replacement"
                );
                assert!(
                    !s.calls.contains(&0x23005),
                    "never thaw/replay unknown replacement"
                );
            }
            assert!(!s.published);
            #[cfg(native_desktop_joint_probe)]
            assert!(!runtime.socket.committed);
            assert!(s.calls.iter().filter(|op| **op == 0x23007).count() <= 1);
            std::println!("PASS Owner control: {mode}");
            return;
        }
        assert!(result.unwrap(), "idle at {step}");
    }
    let s = kernel.0.borrow();
    assert!(
        s.parent.is_empty() && s.child.is_empty(),
        "unconsumed traffic"
    );
    assert!(s.published);
    std::println!("PASS Owner control: {mode}");
    std::fs::write(dir.join("manager-replies.bin"), &s.outputs[0]).unwrap();
    std::fs::write(dir.join("child-replies.bin"), &s.outputs[1][..368]).unwrap();
    std::fs::write(dir.join("manager-startup.bin"), &s.outputs[0][..304]).unwrap();
    std::fs::write(dir.join("child-startup.bin"), &s.outputs[1][..304]).unwrap();
    std::fs::write(dir.join("module-startup.bin"), &s.outputs[1][368..672]).unwrap();
    std::fs::write(dir.join("module-replies.bin"), &s.outputs[1][368..]).unwrap();
    std::fs::write(dir.join("manager-arguments.bin"), &s.launch).unwrap();
    std::fs::write(dir.join("exec-arguments.bin"), &s.arguments).unwrap();
    drop(s);
    #[cfg(native_desktop_joint_probe)]
    joint_socket_checks(runtime, &kernel, &mut workspace);
}

#[cfg(native_desktop_joint_probe)]
fn joint_socket_checks(runtime: &mut Runtime<Mock>, kernel: &Mock, workspace: &mut [u8; 4096]) {
    fn request(
        runtime: &mut Runtime<Mock>,
        kernel: &Mock,
        workspace: &mut [u8; 4096],
        index: usize,
        op: u32,
        handle: u32,
        data: &[u8],
        count: usize,
    ) -> [u8; 32] {
        let mut raw = [0; 32];
        for (at, value) in [(0, 0x534b), (4, op), (8, handle), (12, count as u32)] {
            raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
        }
        raw[16..16 + data.len()].copy_from_slice(data);
        let start = {
            let mut seen = kernel.0.borrow_mut();
            if index == 0 {
                seen.parent.extend(raw);
            } else if index == 1 {
                seen.child.extend(raw);
            } else {
                seen.services[index - 2].extend(raw);
            }
            seen.outputs[index].len()
        };
        assert_eq!(runtime.poll(index, workspace), Ok(true));
        kernel.0.borrow().outputs[index][start..start + 32]
            .try_into()
            .unwrap()
    }
    let code = |r: [u8; 32]| i32::from_le_bytes(r[..4].try_into().unwrap());
    assert!(runtime.socket.committed);
    for service in [DesktopService::XServer, DesktopService::GoClient] {
        let manager = runtime.records[0];
        assert_eq!(
            runtime.admit_desktop_service(service, manager.id().unwrap(), manager.generation),
            Err(-13)
        );
    }
    assert_eq!(runtime.socket_generation, runtime.records[1].generation);
    let generation = runtime.records[1].generation;
    runtime.records[1].generation += 1;
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 1, 0, b"", 0)),
        -13
    );
    runtime.records[1].generation = generation;
    let listener = code(request(runtime, kernel, workspace, 1, 1, 16, b"", 0)) as u32;
    assert_eq!(
        code(request(
            runtime,
            kernel,
            workspace,
            1,
            2,
            listener,
            b"/tmp/mfl",
            8
        )),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 3, listener, b"", 2)),
        0
    );
    let client = code(request(runtime, kernel, workspace, 0, 1, 16, b"", 0)) as u32;
    assert_eq!(
        code(request(
            runtime,
            kernel,
            workspace,
            0,
            4,
            client,
            b"/tmp/mfl",
            8
        )),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 9, listener, b"", 0)),
        1
    );
    let server = code(request(runtime, kernel, workspace, 1, 5, listener, b"", 17)) as u32;
    for (writer, fd, reader, other) in [(0, client, 1, server), (1, server, 0, client)] {
        assert_eq!(
            code(request(
                runtime, kernel, workspace, writer, 6, fd, b"socket", 6
            )),
            6
        );
        for _ in 0..2 {
            assert_eq!(
                code(request(
                    runtime, kernel, workspace, reader, 9, other, b"", 0
                )),
                5
            );
        }
        let reply = request(runtime, kernel, workspace, reader, 7, other, b"", 16);
        assert_eq!(code(reply), 6);
        assert_eq!(&reply[16..22], b"socket");
        assert!(reply[22..].iter().all(|b| *b == 0));
    }
    assert_eq!(
        code(request(runtime, kernel, workspace, 0, 8, client, b"", 0)),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 9, server, b"", 0)),
        17
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 7, server, b"", 16)),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 8, server, b"", 0)),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 8, listener, b"", 0)),
        0
    );
    // Closing the listener leaves its filesystem inode until explicit unlink.
    assert!(
        code(request(
            runtime,
            kernel,
            workspace,
            0,
            14,
            0,
            b"/tmp/mfl",
            8
        )) > 0
    );
    assert_eq!(
        code(request(
            runtime,
            kernel,
            workspace,
            0,
            16,
            0,
            b"/tmp/mfl",
            8
        )),
        -13
    );
    assert_eq!(
        code(request(
            runtime,
            kernel,
            workspace,
            1,
            16,
            0,
            b"/tmp/mfl",
            8
        )),
        0
    );
    assert_eq!(
        code(request(
            runtime,
            kernel,
            workspace,
            0,
            14,
            0,
            b"/tmp/mfl",
            8
        )),
        -2
    );
    std::println!(
        "PASS authenticated joint socket, generation refusal, inode cleanup and duplex bytes"
    );
    // The existing module can serve commands but cannot bind the X11 name.
    let listener = code(request(runtime, kernel, workspace, 1, 1, 16, b"", 0)) as u32;
    assert_eq!(
        code(request(
            runtime, kernel, workspace, 1, 2, listener, b"/tmp/X0", 7
        )),
        -13
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 17, listener, b"", 0)),
        -107
    );
    assert_eq!(
        code(request(
            runtime, kernel, workspace, 1, 2, listener, b"/tmp/f", 6
        )),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 3, listener, b"", 1)),
        0
    );
    let mut previous = 0;
    for _ in 0..3 {
        let client = code(request(runtime, kernel, workspace, 0, 1, 16, b"", 0)) as u32;
        assert!(client > previous);
        assert_eq!(
            code(request(
                runtime, kernel, workspace, 0, 4, client, b"/tmp/f", 6
            )),
            0
        );
        let server = code(request(runtime, kernel, workspace, 1, 5, listener, b"", 17)) as u32;
        assert!(server > 0);
        if previous != 0 {
            for op in [6, 7, 8, 9, 17] {
                let bytes = if op == 6 { b"x".as_slice() } else { b"" };
                let count = usize::from(op == 6 || op == 7);
                assert_eq!(
                    code(request(
                        runtime, kernel, workspace, 0, op, previous, bytes, count
                    )),
                    -9
                );
            }
        }
        assert_eq!(
            code(request(
                runtime,
                kernel,
                workspace,
                0,
                6,
                client,
                b"abcdefghijklmnop",
                16
            )),
            16
        );
        assert_eq!(
            code(request(runtime, kernel, workspace, 0, 9, client, b"", 0)),
            0
        );
        assert_eq!(
            code(request(runtime, kernel, workspace, 0, 6, client, b"q", 1)),
            -11
        );
        let first = request(runtime, kernel, workspace, 1, 7, server, b"", 5);
        assert_eq!(code(first), 5);
        assert_eq!(&first[16..21], b"abcde");
        assert_eq!(
            code(request(runtime, kernel, workspace, 0, 9, client, b"", 0)),
            4
        );
        assert_eq!(
            code(request(
                runtime,
                kernel,
                workspace,
                0,
                6,
                client,
                b"qrstuvwx",
                8
            )),
            5
        );
        assert_eq!(
            code(request(runtime, kernel, workspace, 0, 8, client, b"", 0)),
            0
        );
        assert_eq!(
            code(request(runtime, kernel, workspace, 1, 9, server, b"", 0)),
            17
        );
        let tail = request(runtime, kernel, workspace, 1, 7, server, b"", 16);
        assert_eq!(code(tail), 16);
        assert_eq!(&tail[16..], b"fghijklmnopqrstu");
        assert_eq!(
            code(request(runtime, kernel, workspace, 1, 7, server, b"", 1)),
            0
        );
        assert_eq!(
            code(request(runtime, kernel, workspace, 1, 8, server, b"", 0)),
            0
        );
        assert_eq!(
            code(request(runtime, kernel, workspace, 1, 9, listener, b"", 0)),
            0
        );
        previous = client;
    }
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 8, listener, b"", 0)),
        0
    );
    assert_eq!(
        code(request(runtime, kernel, workspace, 1, 16, 0, b"/tmp/f", 6)),
        0
    );
    std::println!("PASS command pathname, backpressure, ordered drain and three reconnects");
    // Model the trusted launcher's two admitted service channels. A valid
    // child record alone does not make that child an X server or Go client.
    let parent = runtime.records[0].id().unwrap();
    for (service, wrong, index, base) in [
        (DesktopService::XServer, DesktopService::GoClient, 2, 400u64),
        (DesktopService::GoClient, DesktopService::XServer, 3, 500u64),
    ] {
        let id = Identity::admitted(index as u32 + 1, 1, 0xb0000102 + index as u64).unwrap();
        let process = runtime
            .gate
            .admit(|files, _| {
                let manager = files.current(native(parent).unwrap()).unwrap();
                files
                    .inherited_child(manager, native(id).unwrap(), parent.pid)
                    .unwrap()
            })
            .unwrap();
        runtime
            .install(index, id, process, [base, base + 1, base + 2, base + 3])
            .unwrap();
        assert_eq!(
            code(request(runtime, kernel, workspace, index, 1, 16, b"", 0)),
            -13
        );
        assert_eq!(runtime.admit_desktop_service(wrong, id, base), Err(-13));
        assert_eq!(
            runtime.admit_desktop_service(service, id, base + 1),
            Err(-13)
        );
        assert_eq!(
            runtime.admit_desktop_service(service, Identity { epoch: 2, ..id }, base),
            Err(-13)
        );
        runtime.records[index].terminal = Some(0);
        assert_eq!(runtime.admit_desktop_service(service, id, base), Err(-13));
        runtime.records[index].terminal = None;
        runtime.admit_desktop_service(service, id, base).unwrap();
        assert_eq!(runtime.admit_desktop_service(service, id, base), Err(-13));
        let fd = code(request(runtime, kernel, workspace, index, 1, 16, b"", 0));
        assert!(fd > 0);
        let fd = fd as u32;
        assert_eq!(
            code(request(
                runtime, kernel, workspace, index, 2, fd, b"/tmp/X0", 7
            )),
            if index == 2 { 0 } else { -13 }
        );
        runtime.records[index].generation += 1;
        assert_eq!(
            code(request(runtime, kernel, workspace, index, 9, fd, b"", 0)),
            -13
        );
        runtime.records[index].generation = base;
        assert_eq!(
            code(request(runtime, kernel, workspace, index, 8, fd, b"", 0)),
            0
        );
        runtime.socket.retire(index);
        assert_eq!(
            code(request(runtime, kernel, workspace, index, 1, 16, b"", 0)),
            -13
        );
    }
    std::println!("PASS live service enrollment, role refusal and generation revocation");
}

#[cfg(native_desktop_services)]
#[test]
fn installed_services_wait_for_x_and_bind_fresh_channels() {
    installed_session(0);
    installed_session(74);
    #[cfg(native_desktop_stock)]
    installed_session(255);
}

#[cfg(native_desktop_services)]
fn installed_session(status: u8) {
    let (kernel, mut slot) = setup();
    {
        let mut s = kernel.0.borrow_mut();
        for (i, bytes) in [
            &include_bytes!(env!("AETHER_TEST_MANAGER"))[..],
            &include_bytes!(env!("AETHER_TEST_XSERVER"))[..],
            &include_bytes!(env!("AETHER_TEST_GOCLIENT"))[..],
        ]
        .into_iter()
        .enumerate()
        {
            let mut entry = message(77, 0);
            fs_put(&mut entry, 3, 2 + i as u64);
            fs_put(&mut entry, 4, 2);
            fs_put(&mut entry, 5, bytes.len() as u64);
            s.fs.extend(entry);
            s.fs.extend(entry);
            for chunk in bytes.chunks(4096) {
                let mut header = message(77, 0);
                fs_put(&mut header, 5, chunk.len() as u64);
                s.fs.extend(header);
                for body in chunk.chunks(64) {
                    let mut frame = [0; 64];
                    frame[..body.len()].copy_from_slice(body);
                    s.fs.extend(frame);
                }
            }
            s.fs.extend(message(77, 0));
            s.fs.extend(entry);
            s.fs.extend(message(77, 0));
        }
        for (op, fd, n) in [(1, 16, 0), (2, 1, 7), (3, 1, 1)] {
            let mut raw = [0; 32];
            for (i, v) in [0x534bu32, op, fd, n].into_iter().enumerate() {
                raw[4 * i..4 * i + 4].copy_from_slice(&v.to_le_bytes());
            }
            if op == 2 {
                raw[16..23].copy_from_slice(b"/tmp/X0");
            }
            s.services[0].extend(raw);
        }
    }
    let channel = Framed(Endpoints::new(kernel.clone(), 100, 101).ok().unwrap());
    let runtime =
        Runtime::connect_in_place(&mut slot, kernel.clone(), 99, channel, 77, 100000).unwrap();
    let mut scratch = [0; 4096];
    runtime.launch_parent(&mut scratch).unwrap();
    assert!(runtime.socket.listening(2));
    assert!(runtime.records[1].identity.is_none());
    assert!(runtime.records[3].identity.is_none());
    #[cfg(native_desktop_stock)]
    if status == 255 {
        let mut header = [0; 64];
        header[..8].copy_from_slice(fd_dispatch::MAGIC);
        kernel.0.borrow_mut().parent.extend(header);
        assert!(runtime.poll(0, &mut scratch).is_err());
        assert_eq!(kernel.0.borrow().parent.len(), 48);
        assert!(runtime.records[3].identity.is_none());
        return;
    }
    #[cfg(native_desktop_stock)]
    {
        // The simulated panel cannot trigger a worker before listening.
        runtime.socket.exec();
        let calls = kernel.0.borrow().calls.len();
        assert!(
            runtime
                .launch_service(DesktopService::GoClient, &mut scratch)
                .is_err()
        );
        assert_eq!(kernel.0.borrow().calls.len(), calls);
        let mut handle = 16;
        for (op, n) in [(1, 0), (2, 6), (3, 1)] {
            let fd = handle;
            let mut raw = [0; 32];
            for (i, v) in [0x534bu32, op, fd, n].into_iter().enumerate() {
                raw[4 * i..4 * i + 4].copy_from_slice(&v.to_le_bytes());
            }
            if op == 2 {
                raw[16..22].copy_from_slice(b"/tmp/w");
            }
            let status = word(&runtime.socket.request(1, &raw), 0);
            if op == 1 {
                assert!(status as i32 > 0);
                handle = status;
            } else {
                assert_eq!(status, 0);
            }
        }
    }
    runtime
        .launch_service(DesktopService::GoClient, &mut scratch)
        .unwrap();
    let s = kernel.0.borrow();
    assert_eq!(s.calls.iter().filter(|&&c| c == 0x2300f).count(), 3);
    assert_eq!(s.outputs[0].len(), 304);
    for (index, generation) in [(2, 400), (3, 500)] {
        assert!(runtime.socket.current(index, generation));
        let raw = &s.outputs[index][..304];
        assert_eq!(
            u32::from_le_bytes(raw[32..36].try_into().unwrap()),
            index as u32 + 1
        );
        assert_eq!(u32::from_le_bytes(raw[40..44].try_into().unwrap()), 9);
        assert!(raw[112..288].iter().all(|b| *b == 0));
    }
    drop(s);
    // This fixture has no fork child. The installed VM checks module settlement.
    kernel.0.borrow_mut().go_status = Some(status);
    let result = runtime.run_session(&mut scratch);
    let s = kernel.0.borrow();
    if status == 0 {
        result.unwrap();
        assert_eq!(s.stops, [0xb0000102, 0xb0000104]);
        assert_eq!(s.reclaims, [0xb0000104, 0xb0000105, 0xb0000102]);
    } else {
        assert!(result.is_err());
        assert!(s.stops.is_empty() && s.reclaims.is_empty());
    }
}
