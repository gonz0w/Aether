// SPDX-License-Identifier: BSD-2-Clause
//! Three rounds of independently admitted server and client generations.
use super::*;
#[path = "pipe.rs"]
mod pipe;
#[path = "socket_dispatch.rs"]
mod socket_dispatch;
#[path = "socketpair.rs"]
mod socketpair;
pub fn run(factory: u64, images: [u64; 3]) -> ! {
    let mut owner = socket_dispatch::Owner::new(415);
    for _ in 0..if cfg!(desktop_xvfb) { 1 } else { 3 } {
        let clients = [launch(factory, images[0], 0), launch(factory, images[1], 1)];
        let identities = clients.map(|c| pipe::Caller::Child(u32::try_from(c.child).unwrap()));
        check(
            owner.admit(identities[0])
                && owner.admit(identities[1])
                && owner.grant_listener(identities[0], identities[1]),
            2410,
        );
        let mut frames = [[0; 32]; 2];
        let mut used = [0; 2];
        let mut ended = [false; 2];
        let mut drawing_complete = false;
        for _ in 0..100000 {
            for i in 0..2 {
                if ended[i] {
                    continue;
                }
                let client = clients[i];
                let state = ctl(0x20001, client.child);
                if state.0 != 0 {
                    if cfg!(desktop_xvfb) {
                        check(
                            i == 1
                                && drawing_complete
                                && state.0 == 1
                                && state.2 == 1
                                && used[i] == 0,
                            2411,
                        );
                    } else {
                        check(state.0 == 1 && state.2 == 1 && used[i] == 0, 2411);
                    }
                    owner.stopped(identities[i]);
                    ended[i] = true;
                    check(
                        ctl(0x24003, client.writer).0 == 0
                            && ctl(0x24003, client.reader).0 == 0
                            && ctl(0x20002, client.child).0 == 0,
                        2416,
                    );
                    check(ctl(0x20001, client.child).0 == -9, 2417);
                    if cfg!(desktop_xvfb) && i == 1 {
                        check(ctl(0x20007, clients[0].child).0 == 0, 2420);
                        let stopped = ctl(0x20001, clients[0].child);
                        check(stopped.0 == 144 && stopped.2 == 3, 2421);
                        owner.stopped(identities[0]);
                        check(
                            ctl(0x24003, clients[0].writer).0 == 0
                                && ctl(0x24003, clients[0].reader).0 == 0
                                && ctl(0x20002, clients[0].child).0 == 0,
                            2422,
                        );
                        ended[0] = true;
                    }
                    continue;
                }
                let n = call(
                    0x24001,
                    client.reader,
                    frames[i][used[i]..].as_mut_ptr() as u64,
                    (32 - used[i]) as u64,
                    0,
                    0,
                    0,
                )
                .0;
                if n == -11 || n == 0 {
                    continue;
                }
                check(n > 0 && n as usize <= 32 - used[i], 2412);
                used[i] += n as usize;
                if used[i] == 32 {
                    let mut reply = if cfg!(desktop_xvfb) && frames[i][0] == 15 {
                        check(
                            i == 1 && !drawing_complete && frames[i][1..].iter().all(|b| *b == 0),
                            2423,
                        );
                        drawing_complete = true;
                        [0; 32]
                    } else {
                        owner.request(identities[i], &frames[i])
                    };
                    check(transfer(client.writer, &mut reply, true) == 1, 2413);
                    frames[i] = [0; 32];
                    used[i] = 0;
                }
            }
            if ended == [true; 2] {
                break;
            }
            ctl(0x1fffe, 0);
        }
        check(ended == [true; 2] && owner.is_clean(), 2415);
        check(
            owner.request(identities[0], &[0; 32])[0] == 1
                && owner.request(identities[1], &[0; 32])[0] == 1,
            2418,
        );
    }
    end(100)
}
