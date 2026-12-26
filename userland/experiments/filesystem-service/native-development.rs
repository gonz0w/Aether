// SPDX-License-Identifier: BSD-2-Clause
//! Trusted first-boot preparation and subsequent held-root reopening.
use super::*;

pub(super) fn bootstrap<
    B: filesystem_bridge::policy::Backend,
    C: filesystem_bridge::policy::Clock,
>(
    owner: &mut Owner<B, C>,
    peer: u64,
    out: &mut HomeResult,
) -> Result<(Session, Handle), (u64, Error)> {
    #[cfg(fs_visible_roles)]
    owner.verify_visible_roles().map_err(|e| (3, e))?;
    let all = Rights::new(31).map_err(|e| (3, e))?;
    let admin = owner.attach(peer, all).map_err(|e| (3, e))?;
    let mut roots = [None, None];
    for (index, name) in [&b"pkg"[..], &b"home"[..]].into_iter().enumerate() {
        let root = match owner.lookup(peer, admin.session, admin.root.handle, name, all) {
            Ok(root) => root,
            Err(Error::Backend(2)) => {
                out.flags |= ORDERED;
                owner
                    .namespace(
                        peer,
                        admin.session,
                        admin.root.handle,
                        Mutation::MakeDirectory(name),
                    )
                    .map_err(|e| (5, e))?;
                owner
                    .lookup(peer, admin.session, admin.root.handle, name, all)
                    .map_err(|e| (5, e))?
            }
            Err(error) => return Err((5, error)),
        };
        let metadata = owner
            .metadata(peer, admin.session, root.handle)
            .map_err(|e| (5, e))?;
        let parent = owner
            .metadata(peer, admin.session, admin.root.handle)
            .map_err(|e| (5, e))?;
        if root.kind != filesystem_bridge::policy::Kind::Directory
            || metadata.node.mode != 0o040700
            || metadata.uid != 1000
            || metadata.gid != 1000
            || metadata.parent != parent.node.object
            || metadata.node.object == parent.node.object
        {
            return Err((5, Error::InvalidMetadata));
        }
        roots[index] = Some(root.handle);
    }
    let package = roots[0].ok_or((5, Error::InvalidMetadata))?;
    let home = roots[1].ok_or((5, Error::InvalidMetadata))?;
    owner
        .select_hash_root(peer, admin.session, package)
        .map_err(|e| (5, e))?;
    // The source root and package bootstrap handle stay private to this Owner.
    // attach_home publishes a new /pkg grant and the distinct held /home grant.
    Ok((admin.session, home))
}
