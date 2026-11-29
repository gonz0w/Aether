// SPDX-License-Identifier: BSD-2-Clause
//! Closed /pkg bootstrap; actual inode metadata includes checked protected ACL.
use super::*;
fn checked<B: filesystem_bridge::policy::Backend, C: filesystem_bridge::policy::Clock>(
    owner: &mut Owner<B, C>,
    peer: u64,
    session: Session,
    at: Handle,
    shape: (u64, u64, u64), // Exact mode, byte/entry size and link count.
    parent: Option<u64>,
) -> Result<u64, Error> {
    let (mode, bytes, links) = shape;
    let value = owner.metadata(peer, session, at)?;
    if value.node.mode != mode
        || value.node.size != bytes
        || value.links != links
        || value.uid != 1000
        || value.gid != 1000
        || parent.is_some_and(|expected| value.parent != expected)
    {
        return Err(Error::InvalidMetadata);
    }
    Ok(value.node.object)
}
pub(super) fn bootstrap<
    B: filesystem_bridge::policy::Backend,
    C: filesystem_bridge::policy::Clock,
>(
    owner: &mut Owner<B, C>,
    peer: u64,
    out: &mut HomeResult,
) -> Result<(Session, Handle), (u64, Error)> {
    let all = Rights::new(31).map_err(|e| (3, e))?;
    let admin = owner.attach(peer, all).map_err(|e| (3, e))?;
    #[cfg(not(fs_package_hash_cold))]
    {
        let observed = owner.namespace_observed(
            peer,
            admin.session,
            admin.root.handle,
            Mutation::MakeDirectory(b"pkg"),
        );
        let result = retain(&mut out.mkdir, observed);
        if out.mkdir.requires_ordering() {
            out.flags |= ORDERED;
        }
        result.map_err(|e| (4, e))?;
    }
    #[cfg(fs_package_hash_cold)]
    let _ = out;
    let package = owner
        .lookup(peer, admin.session, admin.root.handle, b"pkg", all)
        .map_err(|e| (5, e))?;
    if package.kind != filesystem_bridge::policy::Kind::Directory {
        return Err((5, Error::InvalidMetadata));
    }
    let root_id = owner
        .metadata(peer, admin.session, admin.root.handle)
        .map_err(|e| (5, e))?
        .node
        .object;
    checked(
        owner,
        peer,
        admin.session,
        package.handle,
        (
            0o040700,
            if cfg!(fs_package_hash_cold) {
                if cfg!(fs_package_mawk) { 8 } else { 5 }
            } else {
                2
            },
            if cfg!(fs_package_hash_cold) && !cfg!(fs_package_mawk) {
                4
            } else {
                2
            },
        ),
        Some(root_id),
    )
    .map_err(|e| (5, e))?;
    owner
        .select_hash_root(peer, admin.session, package.handle)
        .map_err(|e| (5, e))?;
    #[cfg(all(fs_package_hash_cold, not(fs_package_mawk)))]
    {
        let read = Rights::new(19).map_err(|e| (7, e))?;
        let pkg_metadata = owner
            .metadata(peer, admin.session, package.handle)
            .map_err(|e| (7, e))?;
        let mk = owner
            .lookup(peer, admin.session, package.handle, b"mk", read)
            .map_err(|e| (7, e))?;
        let bin = owner
            .lookup(peer, admin.session, package.handle, b"bin", read)
            .map_err(|e| (7, e))?;
        checked(
            owner,
            peer,
            admin.session,
            mk.handle,
            (0o040700, 3, 2),
            Some(pkg_metadata.node.object),
        )
        .map_err(|e| (7, e))?;
        checked(
            owner,
            peer,
            admin.session,
            bin.handle,
            (0o040700, 4, 2),
            Some(pkg_metadata.node.object),
        )
        .map_err(|e| (7, e))?;
        let mk_id = owner
            .metadata(peer, admin.session, mk.handle)
            .map_err(|e| (7, e))?
            .node
            .object;
        let bin_id = owner
            .metadata(peer, admin.session, bin.handle)
            .map_err(|e| (7, e))?
            .node
            .object;
        let mut identities = [0; 4];
        for (index, (directory, name, bytes, mode, parent)) in [
            (
                mk.handle,
                &b"verify-metadata.sh"[..],
                filesystem_bridge::policy::HASH_SCRIPT_BYTES,
                0o100600,
                mk_id,
            ),
            (
                bin.handle,
                &b"dirname"[..],
                filesystem_bridge::policy::HASH_DIRNAME_BYTES,
                0o100700,
                bin_id,
            ),
            (
                bin.handle,
                &b"sha256sum"[..],
                filesystem_bridge::policy::HASH_SHA256SUM_BYTES,
                0o100700,
                bin_id,
            ),
            (
                package.handle,
                &b"input"[..],
                6,
                0o100600,
                pkg_metadata.node.object,
            ),
        ]
        .into_iter()
        .enumerate()
        {
            let entry = owner
                .lookup(
                    peer,
                    admin.session,
                    directory,
                    name,
                    Rights::new(18).map_err(|e| (7, e))?,
                )
                .map_err(|e| (7, e))?;
            if entry.kind != filesystem_bridge::policy::Kind::File || entry.size != bytes as u64 {
                return Err((7, Error::InvalidMetadata));
            }
            let object = checked(
                owner,
                peer,
                admin.session,
                entry.handle,
                (mode, bytes as u64, 1),
                Some(parent),
            )
            .map_err(|e| (7, e))?;
            if identities[..index].contains(&object) {
                return Err((7, Error::InvalidMetadata));
            }
            identities[index] = object;
            owner
                .close(peer, admin.session, entry.handle)
                .map_err(|e| (8, e))?;
        }
        owner
            .close(peer, admin.session, mk.handle)
            .map_err(|e| (8, e))?;
        owner
            .close(peer, admin.session, bin.handle)
            .map_err(|e| (8, e))?;
    }
    #[cfg(all(fs_package_hash_cold, fs_package_mawk))]
    {
        let parent = owner
            .metadata(peer, admin.session, package.handle)
            .map_err(|e| (7, e))?
            .node
            .object;
        let mut identities = [0; 6];
        for (index, (name, bytes)) in filesystem_bridge::policy::MAWK_NAMES
            .into_iter()
            .zip(filesystem_bridge::policy::MAWK_BYTES)
            .enumerate()
        {
            let entry = owner
                .lookup(
                    peer,
                    admin.session,
                    package.handle,
                    name,
                    Rights::new(18).map_err(|e| (7, e))?,
                )
                .map_err(|e| (7, e))?;
            if entry.kind != filesystem_bridge::policy::Kind::File || entry.size != bytes as u64 {
                return Err((7, Error::InvalidMetadata));
            }
            let object = checked(
                owner,
                peer,
                admin.session,
                entry.handle,
                (
                    if index == 1 { 0o100700 } else { 0o100600 },
                    bytes as u64,
                    1,
                ),
                Some(parent),
            )
            .map_err(|e| (7, e))?;
            if identities[..index].contains(&object) {
                return Err((7, Error::InvalidMetadata));
            }
            identities[index] = object;
            owner
                .close(peer, admin.session, entry.handle)
                .map_err(|e| (8, e))?;
        }
    }
    Ok((admin.session, package.handle))
}
