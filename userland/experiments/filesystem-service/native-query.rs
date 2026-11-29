// SPDX-License-Identifier: BSD-2-Clause
//! Generation-bound bootstrap for the two package query seed stages and cold reads.
use super::*;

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
    #[cfg(not(any(fs_package_hash_cold, fs_package_query_second)))]
    {
    #[cfg(not(fs_package_import))]
    let create = !cfg!(any(fs_package_hash_cold, fs_package_query_second));
    #[cfg(fs_package_import)]
    let create = filesystem_bridge::policy::IMPORT_PHASE == 1;
    if create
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
    }
    #[cfg(any(fs_package_hash_cold, fs_package_query_second))]
    let _ = out;
    let package = owner
        .lookup(peer, admin.session, admin.root.handle, b"pkg", all)
        .map_err(|e| (5, e))?;
    let metadata = owner
        .metadata(peer, admin.session, package.handle)
        .map_err(|e| (5, e))?;
    let root = owner
        .metadata(peer, admin.session, admin.root.handle)
        .map_err(|e| (5, e))?;
    if package.kind != filesystem_bridge::policy::Kind::Directory
        || metadata.node.mode != 0o040700
        || metadata.uid != 1000
        || metadata.gid != 1000
        || metadata.parent != root.node.object
        || metadata.node.object == root.node.object
    {
        return Err((5, Error::InvalidMetadata));
    }
    owner
        .select_hash_root(peer, admin.session, package.handle)
        .map_err(|e| (5, e))?;
    Ok((admin.session, package.handle))
}
