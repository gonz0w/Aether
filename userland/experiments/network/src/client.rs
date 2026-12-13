// SPDX-License-Identifier: BSD-2-Clause
//! Native client dialogue. Only the request/reply channel grants carry authority.
use crate::service::*;

const MESSAGE: [u8; 32] = [
    0, 255, 1, 254, 2, 253, 3, 252, 4, 251, 5, 250, 6, 249, 7, 248, 8, 247, 9, 246, 10, 245, 11,
    244, 12, 243, 13, 242, 14, 241, 15, 240,
];
fn request(op: u8, handle: u32, length: u8, data: &[u8]) -> [u8; 16] {
    let mut frame = [0; 16];
    frame[0] = op;
    frame[1] = length;
    frame[4..8].copy_from_slice(&handle.to_le_bytes());
    frame[8..8 + data.len()].copy_from_slice(data);
    frame
}
fn status(frame: &[u8; 16]) -> i32 {
    i32::from_le_bytes(frame[..4].try_into().unwrap())
}
fn handle(frame: &[u8; 16]) -> u32 {
    u32::from_le_bytes(frame[4..8].try_into().unwrap())
}
fn expect(frame: [u8; 16], value: i32, failure: u8) -> Result<[u8; 16], u8> {
    if status(&frame) == value {
        Ok(frame)
    } else {
        Err(failure)
    }
}
fn terminal(
    rpc: &mut impl FnMut([u8; 16]) -> [u8; 16],
    ticket: u32,
    value: i32,
    failure: u8,
) -> Result<(), u8> {
    for _ in 0..50_000 {
        let result = rpc(request(STATUS, ticket, 0, &[]));
        if status(&result) == 0 {
            continue;
        }
        expect(result, value, failure)?;
        expect(rpc(request(STATUS, ticket, 0, &[])), value, failure)?;
        expect(rpc(request(ACK, ticket, 0, &[])), value, failure)?;
        expect(rpc(request(STATUS, ticket, 0, &[])), -9, failure)?;
        return Ok(());
    }
    Err(failure)
}

/// Check actual TCP delivery plus the connection's authority and lifetime rules.
pub fn run(mut rpc: impl FnMut([u8; 16]) -> [u8; 16]) -> Result<(), u8> {
    expect(rpc(request(CONNECT, 0, 0, &[])), -9, 80)?;
    expect(rpc(request(LISTEN, 0, 0, &[])), -13, 81)?;
    let mut malformed = request(OPEN, 0, 0, &[]);
    malformed[2] = 1;
    expect(rpc(malformed), -22, 82)?;
    let first = handle(&expect(rpc(request(OPEN, 0, 0, &[])), 0, 83)?);
    if first == 0 {
        return Err(84);
    }
    expect(rpc(request(OPEN, 0, 0, &[])), -24, 85)?;
    expect(rpc(request(LISTEN, first, 0, &[])), -13, 86)?;
    expect(rpc(request(SEND, first ^ 1, 1, &[1])), -9, 87)?;
    expect(rpc(request(CONNECT, first, 0, &[])), 0, 88)?;

    // Empty reads can await data, then retain cancellation or timeout until ACK.
    let canceled = handle(&expect(
        rpc(request(WAIT, first, 0, &100u64.to_le_bytes())),
        0,
        89,
    )?);
    expect(rpc(request(WAIT, first, 0, &100u64.to_le_bytes())), -16, 90)?;
    expect(rpc(request(CANCEL, canceled ^ 0x100, 0, &[])), -9, 91)?;
    expect(rpc(request(CANCEL, canceled, 0, &[])), 3, 92)?;
    terminal(&mut rpc, canceled, 3, 93)?;
    let timed = handle(&expect(
        rpc(request(WAIT, first, 0, &2u64.to_le_bytes())),
        0,
        94,
    )?);
    terminal(&mut rpc, timed, 2, 95)?;

    let mut position = 0;
    let mut partial = false;
    while position < MESSAGE.len() {
        let ticket = handle(&expect(
            rpc(request(WAIT, first, 0, &100u64.to_le_bytes())),
            0,
            96,
        )?);
        let wanted = core::cmp::min(8, MESSAGE.len() - position);
        let mut accepted = 0;
        for _ in 0..50_000 {
            let result = rpc(request(
                SEND,
                first,
                wanted as u8,
                &MESSAGE[position..position + wanted],
            ));
            let amount = status(&result);
            if amount == -11 {
                continue;
            }
            if amount <= 0 || amount as usize > wanted {
                return Err(97);
            }
            accepted = amount as usize;
            partial |= accepted < wanted;
            break;
        }
        if accepted == 0 {
            return Err(98);
        }
        terminal(&mut rpc, ticket, 1, 99)?;
        let mut received = 0;
        for _ in 0..50_000 {
            let result = rpc(request(RECV, first, (accepted - received) as u8, &[]));
            let count = status(&result);
            if count == -11 {
                continue;
            }
            if count <= 0 || count as usize > accepted - received {
                return Err(100);
            }
            let count = count as usize;
            if result[8..8 + count] != MESSAGE[position + received..position + received + count] {
                return Err(101);
            }
            received += count;
            if received == accepted {
                break;
            }
        }
        if received != accepted {
            return Err(102);
        }
        position += accepted;
    }
    if !partial {
        return Err(103);
    }
    expect(rpc(request(SEND, first, 1, &[42])), -28, 104)?;
    expect(rpc(request(CLOSE, first, 0, &[])), 0, 105)?;
    expect(rpc(request(RECV, first, 1, &[])), -9, 106)?;
    expect(rpc(request(WAIT, first, 0, &2u64.to_le_bytes())), -9, 107)?;
    let mut second = 0;
    let mut saw_busy = false;
    // Poll until the service has drained TIME-WAIT. The service also enforces
    // a 2,500-tick lifetime independent of the client's request count.
    for _ in 0..1_000_000 {
        let result = rpc(request(OPEN, 0, 0, &[]));
        if status(&result) == -16 {
            saw_busy = true;
            continue;
        }
        second = handle(&expect(result, 0, 108)?);
        break;
    }
    if !saw_busy || second == 0 || second == first {
        return Err(109);
    }
    expect(rpc(request(RECV, first, 1, &[])), -9, 110)?;
    expect(rpc(request(CONNECT, second, 0, &[])), 0, 118)?;
    let readable = handle(&expect(
        rpc(request(WAIT, second, 0, &100u64.to_le_bytes())),
        0,
        119,
    )?);
    // A complete round trip on the replacement proves the reused slots work.
    for _ in 0..50_000 {
        let result = rpc(request(SEND, second, 1, &[0x5a]));
        if status(&result) == -11 {
            continue;
        }
        expect(result, 1, 120)?;
        break;
    }
    terminal(&mut rpc, readable, 1, 121)?;
    if expect(rpc(request(RECV, second, 1, &[])), 1, 122)?[8] != 0x5a {
        return Err(123);
    }
    let revoked = handle(&expect(
        rpc(request(WAIT, second, 0, &100u64.to_le_bytes())),
        0,
        111,
    )?);
    expect(rpc(request(REVOKE, second, 0, &[])), 0, 112)?;
    expect(rpc(request(CONNECT, second, 0, &[])), -9, 113)?;
    expect(rpc(request(WAIT, second, 0, &2u64.to_le_bytes())), -9, 114)?;
    terminal(&mut rpc, revoked, 3, 115)?;
    expect(rpc(request(OPEN, 0, 0, &[])), -28, 116)?;
    expect(rpc(request(SHUTDOWN, 0, 0, &[])), 0, 117)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    extern crate std;
    use self::std::sync::mpsc::sync_channel;
    use self::std::thread;
    use super::*;

    #[test]
    fn capability_dialogue_uses_real_tcp_and_cleans_up() {
        let (requests, input) = sync_channel(0);
        let (output, responses) = sync_channel(0);
        let server = thread::spawn(move || {
            let mut tick = 0;
            crate::service::run(
                0xa37e,
                || {
                    tick += 1;
                    tick
                },
                || input.recv().ok(),
                |frame| output.send(frame).unwrap(),
            )
        });
        let result = run(|frame| {
            requests.send(frame).unwrap();
            responses.recv().unwrap()
        });
        drop(requests);
        let service_result = server.join().unwrap();
        assert_eq!(result, Ok(()));
        assert_eq!(service_result, Ok(()));
    }
}
