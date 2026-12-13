// SPDX-License-Identifier: BSD-2-Clause
//! Bounded network launcher. Startup and terminal readiness are separate checks.
#![no_std]
#![no_main]

use core::arch::asm;

#[repr(C)]
struct Args {
    argc: u64,
    envc: u64,
    strings: [[u8; 32]; 8],
}

fn args(mode: &[u8]) -> Args {
    let mut args = Args {
        argc: 2,
        envc: 0,
        strings: [[0; 32]; 8],
    };
    args.strings[0][0] = b'n';
    args.strings[1][..mode.len()].copy_from_slice(mode);
    args
}

fn call(op: u64, cap: u64, a: u64, b: u64, c: u64, d: u64, e: u64) -> (i64, u64, u64) {
    let (result, extra, kind);
    // int81 copies arguments synchronously. All supplied buffers stay live until
    // return. The native trap may change RAX, RDX, R8 and RCX.
    unsafe {
        asm!("int 0x81", inlateout("rax") op => result, in("rdi") cap,
             in("rsi") a, inlateout("rdx") b => extra, in("r10") c,
             inlateout("r8") d => kind, in("r9") e, lateout("rcx") _,
             options(nostack));
    }
    (result, extra, kind)
}

fn ctl(op: u64, cap: u64) -> (i64, u64, u64) {
    call(op, cap, 0, 0, 0, 0, 0)
}

fn end(status: u64) -> ! {
    ctl(0x20006, status);
    loop {
        core::hint::spin_loop();
    }
}

fn check(ok: bool, status: u64) {
    if !ok {
        end(status);
    }
}

#[cfg(not(socket_link))]
fn now() -> u64 {
    let ticks = ctl(0x25000, 0xe001).0;
    check(ticks >= 0, 614);
    ticks as u64
}

fn ready(handle: u64) {
    #[cfg(not(socket_link))]
    let deadline = now() + 100;
    for _ in 0..100_000 {
        let state = ctl(0x20001, handle);
        check(state.0 >= 0, 611);
        if state.1 == 1 {
            return;
        }
        check(state.0 == 0, 612);
        #[cfg(not(socket_link))]
        check(now() < deadline, 612);
        ctl(0x1fffe, 0);
    }
    end(612)
}

fn terminal(handle: u64, expected: i64) {
    #[cfg(not(socket_link))]
    let deadline = now() + 2800;
    // The TCP service keeps the tuple through TIME-WAIT. Its delivered
    // tick deadline and the kernel's independent budget remain in force.
    let polls = if cfg!(tcp_link) { 10_000_000 } else { 100_000 };
    for _ in 0..polls {
        let state = ctl(0x20001, handle);
        if state.0 != 0 {
            check(state.0 == expected + 1 && state.2 == 1, 613);
            return;
        }
        #[cfg(not(socket_link))]
        check(now() < deadline, 615);
        ctl(0x1fffe, 0);
    }
    end(615)
}

#[cfg(socket_link)]
fn launch_client(
    factory: u64,
    image: u64,
    mode: &[u8],
    reader: u64,
    writer: u64,
    generation: u64,
    #[cfg(firewall_control)] slot: u64,
) -> u64 {
    #[cfg(not(firewall_control))]
    let slot = 2;
    let record = args(mode);
    let handle = call(
        if reader == 0 { 0x23000 } else { 0x23002 },
        factory,
        image,
        slot,
        &record as *const Args as u64,
        reader,
        writer,
    )
    .0 as u64;
    check(handle == 0xb0000000 | (slot + 1) | generation << 8, 616);
    if reader != 0 {
        check(
            ctl(0x24003, reader).0 == -13 && ctl(0x24003, writer).0 == -13,
            617,
        );
        ready(handle);
    }
    handle
}

#[cfg(socket_link)]
fn collect(handle: u64, status: i64) {
    terminal(handle, status);
    check(ctl(0x20002, handle).0 == 0, 618);
}

#[cfg(all(socket_link, not(firewall_control)))]
fn run_client(
    factory: u64,
    image: u64,
    mode: &[u8],
    reader: u64,
    writer: u64,
    generation: u64,
    status: i64,
) {
    collect(
        launch_client(factory, image, mode, reader, writer, generation),
        status,
    );
}

#[unsafe(no_mangle)]
#[unsafe(link_section = ".text.entry")]
pub extern "C" fn _start(
    abi: u64,
    factory: u64,
    service: u64,
    client: u64,
    channels: u64,
    _third: u64,
) -> ! {
    check(
        abi == if cfg!(socket_link) { 8 } else { 6 }
            && factory == 0xa001
            && service == 0xc001
            && client == 0xc002
            && channels == 0xd001,
        601,
    );
    for generation in 1..=if cfg!(firewall_restart) { 2 } else { 1 } {
        run_generation(factory, service, client, channels, _third, generation);
    }
    #[cfg(firewall_restart)]
    check(ctl(0x24000, channels).0 == -13, 627);
    end(100)
}

fn run_generation(
    factory: u64,
    service: u64,
    client: u64,
    channels: u64,
    _third: u64,
    generation: u64,
) {
    let delta = (generation - 1) << 8;
    let server_args = args(b"service");
    check(
        call(
            0x23000,
            factory,
            client,
            0,
            &server_args as *const Args as u64,
            0,
            0,
        )
        .0 == -13,
        602,
    );
    let request = ctl(0x24000, channels);
    let response = ctl(0x24000, channels);
    #[cfg(socket_link)]
    let (socket_request, socket_reply) = {
        let a = ctl(0x24000, channels);
        let b = ctl(0x24000, channels);
        check(
            _third == 0xc003
                && a.0 == 0xd1020101 + delta as i64
                && b.0 == 0xd1030101 + delta as i64,
            619,
        );
        (a, b)
    };
    #[cfg(firewall_control)]
    let (admin_request, admin_reply, observer_request, observer_reply) = {
        let pairs = [
            ctl(0x24000, channels),
            ctl(0x24000, channels),
            ctl(0x24000, channels),
            ctl(0x24000, channels),
        ];
        for (index, pair) in pairs.iter().enumerate() {
            check(
                pair.0 == 0xd1040101 + delta as i64 + ((index as i64) << 16),
                623,
            );
        }
        (pairs[0], pairs[1], pairs[2], pairs[3])
    };
    check(
        request.0 == 0xd1000101 + delta as i64
            && response.0 == 0xd1010101 + delta as i64
            && ctl(0x24000, channels).0 == -16,
        603,
    );
    let server = call(
        0x23002,
        factory,
        service,
        0,
        &server_args as *const Args as u64,
        request.0 as u64,
        response.1,
    )
    .0 as u64;
    check(
        server == 0xb0000101 + delta
            && ctl(0x24003, request.0 as u64).0 == -13
            && ctl(0x24003, response.1).0 == -13,
        604,
    );
    ready(server);
    let client_args = args(b"client");
    let user = call(
        0x23002,
        factory,
        client,
        1,
        &client_args as *const Args as u64,
        response.0 as u64,
        request.1,
    )
    .0 as u64;
    check(
        user == 0xb0000102 + delta
            && ctl(0x24003, response.0 as u64).0 == -13
            && ctl(0x24003, request.1).0 == -13,
        605,
    );
    ready(user);
    #[cfg(all(socket_link, not(firewall_control)))]
    {
        // Only the service received the request reader and reply writer.
        check(
            ctl(0x24003, socket_request.0 as u64).0 == -13 && ctl(0x24003, socket_reply.1).0 == -13,
            620,
        );
        check(
            ctl(0x24002, socket_request.1).0 == -13 && ctl(0x24001, socket_reply.0 as u64).0 == -13,
            622,
        );
        let attempt = args(b"user");
        check(
            call(
                0x23002,
                factory,
                _third,
                2,
                &attempt as *const Args as u64,
                socket_reply.0 as u64,
                socket_request.1,
            )
            .0 == -13,
            621,
        );
        run_client(factory, _third, b"probe", 0, 0, 1, 33);
        run_client(
            factory,
            _third,
            b"user",
            socket_reply.0 as u64,
            socket_request.1,
            2,
            41,
        );
    }
    #[cfg(firewall_control)]
    {
        for cap in [
            socket_request.0 as u64,
            socket_reply.1,
            admin_request.0 as u64,
            admin_reply.1,
            observer_request.0 as u64,
            observer_reply.1,
        ] {
            check(ctl(0x24003, cap).0 == -13, 624);
        }
        for pair in [socket_request, admin_request, observer_request] {
            check(ctl(0x24002, pair.1).0 == -13, 625);
        }
        for pair in [socket_reply, admin_reply, observer_reply] {
            check(ctl(0x24001, pair.0 as u64).0 == -13, 625);
        }
        let admin_handle = launch_client(
            factory,
            _third,
            b"admin",
            admin_reply.0 as u64,
            admin_request.1,
            generation,
            3,
        );
        let observer_handle = launch_client(
            factory,
            _third,
            b"observer",
            observer_reply.0 as u64,
            observer_request.1,
            generation,
            4,
        );
        let user_handle = launch_client(
            factory,
            _third,
            b"user",
            socket_reply.0 as u64,
            socket_request.1,
            generation,
            2,
        );
        if generation == 2 {
            // All five slots have new holders. Prior process handles cannot
            // inspect or reclaim even a worker in exactly the same slot.
            for old in 0xb0000101..=0xb0000105 {
                check(ctl(0x20001, old).0 == -9 && ctl(0x20002, old).0 == -9, 626);
            }
        }
        collect(admin_handle, 46);
        collect(observer_handle, 47);
        collect(user_handle, 41);
    }
    // The demo's protocol worker exits without a stop request. The driver
    // must observe EOF and confirm device revocation before it can exit.
    terminal(
        user,
        if cfg!(firewall_restart) && generation == 1 {
            44
        } else if cfg!(network_demo) {
            42
        } else {
            29
        },
    );
    terminal(server, if cfg!(network_demo) { 45 } else { 17 });
    check(
        ctl(0x20002, user).0 == 0 && ctl(0x20002, server).0 == 0,
        606,
    );
    #[cfg(all(socket_link, not(firewall_control)))]
    run_client(factory, _third, b"xprobe", 0, 0, 3, 43);
    #[cfg(not(socket_link))]
    {
        let probe_args = args(b"probe");
        let probe = call(
            0x23000,
            factory,
            client,
            1,
            &probe_args as *const Args as u64,
            0,
            0,
        )
        .0 as u64;
        check(probe == 0xb0000202, 607);
        terminal(probe, 33);
        check(ctl(0x20002, probe).0 == 0, 608);
    }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    end(699)
}
