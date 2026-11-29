// SPDX-License-Identifier: BSD-2-Clause
//! Package query directory snapshot, using existing bulk response framing.
use super::*;

pub(super) fn request<B: Backend, C: Clock>(
    binding: &Binding,
    owner: &mut Owner<B, C>,
    raw: &Message,
    body: &mut [u8; MAX_READ],
) -> Result<Message, Error> {
    body.fill(0);
    if raw[..8] != MAGIC[..] || raw[32..].iter().any(|byte| *byte != 0) {
        return Err(Error::Invalid);
    }
    if word(raw, 2) != binding.epoch {
        return Err(Error::Stale);
    }
    let token = binding
        .tokens
        .iter()
        .flatten()
        .find(|token| token.id == word(raw, 3))
        .ok_or(Error::Stale)?;
    let length =
        owner.directory_entries(binding.peer, binding.attachment.session, token.handle, body)?;
    let mut reply = message(binding.epoch, 0);
    put(&mut reply, 5, length as u64);
    Ok(reply)
}
