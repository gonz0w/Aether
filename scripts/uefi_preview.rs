// SPDX-License-Identifier: BSD-2-Clause
//! Host-only stream adapter for the allocation-free sector producer.
use std::io::{self, Read, Write};
use uefi_bundle::{Bundle, FILES, SECTORS};

fn number(input: &mut impl Read) -> io::Result<u32> {
    let mut raw = [0; 4];
    input.read_exact(&mut raw)?;
    Ok(u32::from_le_bytes(raw))
}

fn run() -> io::Result<()> {
    let invalid = io::ErrorKind::InvalidData;
    let verify = match std::env::args().nth(1).as_deref() {
        Some("prepare") => false,
        Some("verify") => true,
        _ => return Err(invalid.into()),
    };
    let mut input = io::stdin().lock();
    let serial = number(&mut input)?;
    let mut files = [const { Vec::new() }; FILES];
    let mut remaining = 36 * 1024 * 1024usize;
    for bytes in &mut files {
        let len = number(&mut input)? as usize;
        remaining = remaining.checked_sub(len).ok_or(invalid)?;
        bytes.resize(len, 0);
        input.read_exact(bytes)?;
    }
    let bundle = Bundle::new(files.each_ref().map(Vec::as_slice), serial).map_err(|_| invalid)?;
    let mut output = io::BufWriter::new(io::stdout().lock());
    let mut sector = [0; 512];
    for lba in 0..SECTORS {
        if verify {
            input.read_exact(&mut sector)?;
            bundle.verify(lba, &sector).map_err(|_| invalid)?;
        } else {
            bundle.sector(lba, &mut sector).map_err(|_| invalid)?;
            output.write_all(&sector)?;
        }
    }
    if input.read(&mut sector)? != 0 {
        return Err(invalid.into());
    }
    output.flush()
}

fn main() -> std::process::ExitCode {
    std::process::ExitCode::from(run().is_err() as u8)
}
