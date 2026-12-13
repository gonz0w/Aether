// SPDX-License-Identifier: BSD-2-Clause
//! Native callbacks and bounded stream dialogue for the private TCP profile.
use super::super::yield_now;
#[cfg(all(not(socket_client), not(network_demo)))]
use super::close;
#[cfg(all(not(socket_client), not(network_demo)))]
use super::ipv4::shutdown;
#[cfg(not(socket_client))]
use super::ipv4::{get, poll, transmit};
#[cfg(socket_client)]
use super::socket::{Client, begin, command, finish, result};
#[cfg(not(socket_client))]
use super::socket::{REPLY_WRITER, REQUEST_READER, record, ticks};
#[cfg(not(socket_client))]
use super::{Input, call};
use super::{Startup, check, exit};

#[cfg(socket_client)]
const LIMIT: usize = 10_000_000;

#[cfg(all(firewall_control, not(socket_client)))]
#[path = "live.rs"]
mod live;

#[cfg(all(firewall_control, not(socket_client)))]
impl aether_network::tcp::control::Channels for &live::Schedule {
    fn read(&mut self, reader: u64, dst: &mut [u8]) -> i64 {
        if !self.permits(reader) {
            return -11;
        }
        let n = call(0x24001, reader, dst.as_mut_ptr() as u64, dst.len() as u64);
        if n > 0 {
            self.control(dst, n as usize);
        }
        n
    }

    fn write(&mut self, writer: u64, src: &[u8]) -> i64 {
        call(0x24002, writer, src.as_ptr() as u64, src.len() as u64)
    }
}

#[cfg(not(socket_client))]
pub(super) fn protocol(start: &Startup, driver: &mut Input) {
    let clock = ticks(start);
    let driver = core::cell::RefCell::new(driver);
    let mut client = Input::new(REQUEST_READER);
    check(call(0x20004, 0, 0, 0) == 0, 130);
    // The one-shot launcher grants only this client's request reader. EOF
    // terminates the owner. Neither half of a record supplies an identity.
    #[cfg(filtered_link)]
    let binding = aether_network::tcp::filter::Binding {
        instance: aether_network::firewall::state::Instance {
            service: start.seed,
            link: start.reader,
        },
        reader: REQUEST_READER,
    };
    #[cfg(firewall_control)]
    let schedule = live::Schedule::default();
    #[cfg(firewall_control)]
    let mut source = clock;
    #[cfg(firewall_control)]
    let clock = || {
        let now = source();
        schedule.advance(now);
        now
    };
    let outcome = aether_network::tcp::run(
        start.seed,
        #[cfg(all(filtered_link, not(firewall_control)))]
        aether_network::tcp::filter::Control::fixed(binding),
        #[cfg(firewall_control)]
        aether_network::tcp::filter::Control::managed(binding, &mut &schedule),
        clock,
        || {
            let frame = poll(start, &mut driver.borrow_mut());
            yield_now();
            frame
        },
        |frame| transmit(start, &mut driver.borrow_mut(), frame),
        || {
            #[cfg(firewall_control)]
            if !schedule.permits(REQUEST_READER) {
                yield_now();
                return None;
            }
            let first = client.receive()?;
            let mut request = [0; 32];
            request[..16].copy_from_slice(&first);
            request[16..].copy_from_slice(&get(&mut client));
            #[cfg(firewall_control)]
            schedule.application(&request);
            #[cfg(filtered_link)]
            let request = (binding, request);
            Some(request)
        },
        |reply| record(REPLY_WRITER, reply),
    );
    if let Err(status) = outcome {
        // The deliberate demo exit has its own oracle and cannot represent an error.
        exit(if cfg!(network_demo) && status == 42 {
            130
        } else {
            status
        });
    }
    #[cfg(network_demo)]
    exit(42);
    #[cfg(not(network_demo))]
    {
        shutdown(start, driver.into_inner());
        close(REQUEST_READER);
        close(REPLY_WRITER);
    }
}

#[cfg(socket_client)]
fn connect() -> [u8; 32] {
    let mut request = command(1, 0);
    request[4..8].copy_from_slice(&[192, 0, 2, 2]);
    request[8..10].copy_from_slice(&42001u16.to_le_bytes());
    request
}

#[cfg(socket_client)]
fn write(generation: u8, bytes: &[u8]) -> [u8; 32] {
    check(!bytes.is_empty() && bytes.len() <= 18, 131);
    let mut request = command(3, generation);
    request[2] = bytes.len() as u8;
    request[10..10 + bytes.len()].copy_from_slice(bytes);
    request
}

#[cfg(socket_client)]
fn read(generation: u8, capacity: u8) -> [u8; 32] {
    let mut request = command(4, generation);
    request[2] = capacity;
    request
}

#[cfg(socket_client)]
fn wait_status(client: &mut Client, generation: u8, expected: i32) {
    for _ in 0..LIMIT {
        let state = result(&client.exchange(command(5, generation)));
        if state == expected {
            return;
        }
        check(state >= 0 && state < expected, 132);
        yield_now();
    }
    exit(132)
}

#[cfg(socket_client)]
fn write_all(client: &mut Client, generation: u8, bytes: &[u8]) {
    let mut used = 0;
    for _ in 0..LIMIT {
        if used == bytes.len() {
            return;
        }
        let end = bytes.len().min(used + 18);
        let count = result(&client.exchange(write(generation, &bytes[used..end])));
        if count == -11 {
            yield_now();
            continue;
        }
        check(count > 0 && count as usize <= end - used, 133);
        used += count as usize;
    }
    exit(133)
}

#[cfg(socket_client)]
fn read_challenge(client: &mut Client, generation: u8) -> [u8; 24] {
    let mut bytes = [0; 24];
    let mut used = 0;
    for _ in 0..LIMIT {
        if used == bytes.len() {
            return bytes;
        }
        let capacity = (bytes.len() - used).min(7);
        let reply = client.exchange(read(generation, capacity as u8));
        let count = result(&reply);
        if count == -11 {
            yield_now();
            continue;
        }
        check(count > 0 && count as usize <= capacity, 134);
        let count = count as usize;
        bytes[used..used + count].copy_from_slice(&reply[10..10 + count]);
        check(reply[10 + count..28].iter().all(|byte| *byte == 0), 134);
        used += count;
    }
    exit(134)
}

#[cfg(socket_client)]
fn stale(client: &mut Client, generation: u8) {
    client.expect(write(generation, b"stale"), -9);
    client.expect(read(generation, 7), -9);
    client.expect(command(5, generation), -9);
}

#[cfg(socket_client)]
pub(super) fn client(start: Startup) -> ! {
    let mut client = begin(&start);
    #[cfg(firewall_control)]
    client.expect(connect(), -13);
    client.expect(command(2, 0), -13);
    let mut wrong_peer = connect();
    wrong_peer[7] = 9;
    client.expect(wrong_peer, -13);
    check(client.expect(connect(), 0)[4] == 1, 131);
    wait_status(&mut client, 1, 1);
    #[cfg(network_demo)]
    super::demo::udp(&mut client);
    let mut bytes = [0; 24];
    for (index, byte) in bytes.iter_mut().enumerate() {
        *byte = index as u8;
    }
    client.expect(write(1, &bytes[..18]), 8);
    client.expect(write(1, &bytes[8..]), -11);
    write_all(&mut client, 1, &bytes[8..]);
    let challenge = read_challenge(&mut client, 1);
    write_all(&mut client, 1, &challenge);
    check(client.peaks() == (8, 24), 135);
    #[cfg(firewall_control)]
    {
        write_all(&mut client, 1, b"pending!");
        client.expect(command(5, 1), 1);
        stale(&mut client, 1);
        client.expect(connect(), -13);
    }
    #[cfg(not(firewall_control))]
    {
        client.expect(command(6, 1), 0);
        wait_status(&mut client, 1, 3);
        check(client.expect(connect(), 0)[4] == 2, 135);
        stale(&mut client, 1);
        wait_status(&mut client, 2, 1);
        client.expect(command(7, 2), 0);
        stale(&mut client, 2);
    }
    client.expect(command(8, 0), 0);
    #[cfg(network_demo)]
    client.expect_service_loss();
    finish(&start)
}
