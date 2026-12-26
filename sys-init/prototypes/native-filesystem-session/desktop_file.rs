// SPDX-License-Identifier: BSD-2-Clause
#![allow(unused_attributes)]
#![no_std]
//! Stream a supervisor-selected immutable file through the checked image grant.
//! The caller provisions a read-only snapshot with no mutation aliases. Handle
//! rights and size checks alone do not guarantee a coherent executable snapshot.
use filesystem_client::{Client, Error, Kind, MAX_READ};
use filesystem_service::Channel;

pub const IMAGE_LIMIT: u64 = 5 * 1024 * 1024;
pub trait Staging {
    fn begin(&mut self, size: u64) -> i64;
    fn append(&mut self, grant: u64, offset: u64, bytes: &[u8]) -> i64;
    fn seal(&mut self, grant: u64) -> i64;
    fn revoke(&mut self, grant: u64) -> i64;
}
fn code(error: Error) -> i64 {
    match error {
        Error::Remote(n) | Error::Transport(n) => n,
        Error::Full => -28,
        Error::Invalid => -22,
        Error::Closed => -9,
        Error::Protocol => -5,
    }
}
fn success(value: i64) -> Result<(), i64> {
    if value == 0 {
        Ok(())
    } else {
        Err(if value < 0 { value } else { -5 })
    }
}

/// Takes ownership of connection cleanup. No grant escapes before exact EOF,
/// file closure, disconnect and image validation have succeeded.
pub fn stage<T: Channel, K: Staging>(
    client: &mut Client<T>,
    kernel: &mut K,
    name: &[u8],
) -> Result<u64, i64> {
    stage_selected(client, kernel, name, true)
}

/// Keep the authenticated source connected for the Owner's later FILE traffic
/// and checked export. The caller retains sole custody on success.
pub fn stage_connected<T: Channel, K: Staging>(
    client: &mut Client<T>,
    kernel: &mut K,
    name: &[u8],
) -> Result<u64, i64> {
    stage_selected(client, kernel, name, false)
}
fn stage_selected<T: Channel, K: Staging>(
    client: &mut Client<T>,
    kernel: &mut K,
    name: &[u8],
    disconnect: bool,
) -> Result<u64, i64> {
    let mut grant = 0;
    let mut file = None;
    let result = (|| {
        let root = client.root().map_err(code)?;
        let entry = client.lookup(root, name, 2).map_err(code)?;
        file = Some(entry.handle);
        if entry.kind != Kind::File || entry.size == 0 || entry.size > IMAGE_LIMIT {
            return Err(-8);
        }
        let before = client.stat(entry.handle).map_err(code)?;
        if before != entry {
            return Err(-5);
        }
        let admitted = kernel.begin(entry.size);
        if admitted <= 0 {
            return Err(if admitted < 0 { admitted } else { -5 });
        }
        grant = admitted as u64;
        let mut buffer = [0; MAX_READ];
        let mut offset = 0;
        while offset < entry.size {
            let length = (entry.size - offset).min(MAX_READ as u64) as usize;
            let count = client
                .read(entry.handle, offset, length, &mut buffer)
                .map_err(code)?;
            if count != length {
                return Err(-5);
            }
            success(kernel.append(grant, offset, &buffer[..count]))?;
            offset += count as u64;
        }
        if client
            .read(entry.handle, offset, 1, &mut buffer)
            .map_err(code)?
            != 0
            || client.stat(entry.handle).map_err(code)? != before
        {
            return Err(-5);
        }
        client.close(entry.handle).map_err(code)?;
        file = None;
        Ok(())
    })();
    let result = result.and_then(|()| {
        if disconnect && client.disconnect().map_err(code)? != [0, 0] {
            return Err(-5);
        }
        success(kernel.seal(grant))?;
        Ok(grant)
    });
    if result.is_err() {
        if let Some(handle) = file {
            let _ = client.close(handle);
        }
        // Once uncertain, abort the connection without replaying any request.
        let _ = client.abort();
        if grant != 0 && kernel.revoke(grant) != 0 {
            return Err(-5);
        }
    }
    result
}
