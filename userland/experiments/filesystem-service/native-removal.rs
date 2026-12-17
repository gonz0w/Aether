// SPDX-License-Identifier: BSD-2-Clause
//! Dedicated private exchange. Never attach an ordinary filesystem client.
use super::*;
use filesystem_bridge::policy::Clock;
use filesystem_service::channel::POLLS;
const _: () = assert!(filesystem_bridge::policy::IMPORT_PHASE == 4);
static REQUEST: &[u8; 106] = include_bytes!(env!("AETHER_REMOVAL_REQUEST"));
static PIN: &[u8; 32] = include_bytes!(env!("AETHER_REMOVAL_PIN"));
fn transfer(io: &mut impl Io, bytes: &mut [u8], send: bool) -> Result<(), Error> {
    let mut off = 0;
    for _ in 0..POLLS {
        let end = (off + 16).min(bytes.len());
        let n = io.transfer(send, &mut bytes[off..end]);
        if n == -11 {
            if io.wait(send) != 0 {
                return Err(Error::Uncertain);
            }
        } else if n <= 0 || n as usize > end - off {
            return Err(Error::Uncertain);
        } else {
            off += n as usize;
            if off == bytes.len() {
                return Ok(());
            }
        }
    }
    Err(Error::Uncertain)
}
fn exchange(
    io: &mut impl Io,
    db: &mut filesystem_bridge::Zpl<'_>,
    out: &mut HomeResult,
) -> Result<(), Error> {
    EntryUtc.utc()?;
    // SAFETY: single worker-local readiness call, no pointers or retained data.
    if unsafe { trap(0x20004, 0, 0, 0) } != 0 {
        return Err(Error::Denied);
    }
    out.service.ready = 1;
    let mut received = [0; 32];
    transfer(io, &mut received, false)?;
    if &received != PIN {
        return Err(Error::Denied);
    }
    let result = db.remove_package(REQUEST);
    out.mutation_attempts = db.removal_attempts();
    let (intent, calls, last) = result?;
    out.service.requests = calls;
    out.service.txg = last.txg;
    out.service.bytes_staged = last.bytes_staged;
    out.service.state = last.state;
    let mut reply = [0; 48];
    reply[..32].copy_from_slice(&intent);
    reply[32] = REQUEST[105];
    reply[40..].copy_from_slice(&calls.to_le_bytes());
    transfer(io, &mut reply, true)?;
    let mut ack = [0; 16];
    transfer(io, &mut ack, false)?;
    if ack != *b"AERM-ACK\0\0\0\0\0\0\0\0" {
        return Err(Error::Uncertain);
    }
    Ok(())
}

pub(super) fn serve(
    mut io: Endpoints<'_>,
    spa: &mut Spa<'_>,
    name: &core::ffi::CStr,
    out: &mut HomeResult,
) -> i32 {
    out.flags |= ACTIVATION | ORDERED;
    let result = spa
        .open(name)
        .and_then(|mut db| exchange(&mut io, &mut db, out));
    out.flags |= CLOSE_ATTEMPTED;
    let close = io.close();
    out.service.reader_close = close[0];
    out.service.writer_close = close[1];
    if let Err(error) = result {
        fail(out, 9, error);
        out.service.stop = 4;
        out.service.error = -5;
        return 5;
    }
    if close != [0, 0] {
        return 5;
    }
    if REQUEST[104..] == [13, 13] && out.cold_final_zero() {
        out.flags &= !ORDERED;
    }
    0
}
