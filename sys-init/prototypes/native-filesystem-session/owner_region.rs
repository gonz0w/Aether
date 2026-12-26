// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! A single boot-owned object/workspace partition, not an allocator or authority.
use core::mem::{MaybeUninit, align_of, size_of};
pub const BASE: usize = 0x900000;
pub const BYTES: usize = 8192;
pub const WORKSPACE: usize = 4096;
pub const HASH_BYTES: usize = 32768;
pub const HASH_WORKSPACE: usize = 0x909000;
pub const HASH_SNAPSHOT: usize = 0x910000;
pub const HASH_SNAPSHOT_BYTES: usize = if cfg!(native_package_mawk) {
    272 * 1024
} else {
    98304
};
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Binding,
    Bytes,
    Alignment,
    Dirty,
    Layout,
}
/// Inert validated entry metadata, not proof that a region is mapped or owned.
pub struct Binding {
    _private: (),
}
pub fn validate(entry: [u64; 8]) -> Result<Binding, Error> {
    validate_abi(entry, 30)
}
/// Explicit ABI31 stack profile only. Old ABI30 consumers remain exact.
pub fn validate_stack(entry: [u64; 8]) -> Result<Binding, Error> {
    validate_abi(entry, 31)
}
/// The graphical peer has no pool, engine image or cleanup capabilities.
#[cfg(native_desktop_visible)]
pub fn validate_visible(entry: [u64; 8]) -> Result<Binding, Error> {
    if entry != [31, 0xa001, 0, 0, 0xd001, 0, BASE as u64, BYTES as u64] {
        return Err(Error::Binding);
    }
    Ok(Binding { _private: () })
}
pub struct HashBinding {
    _private: (),
}
pub fn validate_hash(entry: [u64; 8]) -> Result<HashBinding, Error> {
    if entry
        != [
            32,
            0xa001,
            0xf101,
            0xc002,
            0xd001,
            0xc003,
            BASE as u64,
            HASH_BYTES as u64,
        ]
    {
        return Err(Error::Binding);
    }
    Ok(HashBinding { _private: () })
}
/// # Safety
/// Claim exactly once at the selected query ABI entry. The validated kernel
/// supplies disjoint zero-filled runtime and workspace frames until shutdown.
#[cfg(native_package_query)]
pub unsafe fn claim_query<T>(_: HashBinding) -> Result<(&'static mut MaybeUninit<T>, &'static mut [u8; WORKSPACE]), Error> {
    if size_of::<T>() == 0 || size_of::<T>() > HASH_BYTES || align_of::<T>() > 4096 {
        return Err(Error::Layout);
    }
    // SAFETY: these exclusive mapped addresses and lengths are ABI invariants.
    unsafe {
        let runtime = core::slice::from_raw_parts(BASE as *const u8, HASH_BYTES);
        let workspace = &mut *(HASH_WORKSPACE as *mut [u8; WORKSPACE]);
        if runtime.iter().chain(workspace.iter()).any(|b| *b != 0) {return Err(Error::Dirty);}
        Ok((&mut *(BASE as *mut MaybeUninit<T>),workspace))
    }
}
pub struct HashRegion<'a> {
    runtime: &'a mut [MaybeUninit<u8>],
    workspace: &'a mut [u8; WORKSPACE],
    snapshot: &'a mut [u8; HASH_SNAPSHOT_BYTES],
}
impl<'a> HashRegion<'a> {
    /// Three exclusive spans, with the same fixed lengths/alignment as ABI32.
    pub fn from_storage(
        runtime: &'a mut [MaybeUninit<u8>],
        workspace: &'a mut [u8; WORKSPACE],
        snapshot: &'a mut [u8; HASH_SNAPSHOT_BYTES],
    ) -> Result<Self, Error> {
        if runtime.len() != HASH_BYTES {
            return Err(Error::Bytes);
        }
        if [
            runtime.as_ptr() as usize,
            workspace.as_ptr() as usize,
            snapshot.as_ptr() as usize,
        ]
        .iter()
        .any(|at| !at.is_multiple_of(4096))
        {
            return Err(Error::Alignment);
        }
        for byte in runtime.iter_mut() {
            byte.write(0);
        }
        workspace.fill(0);
        snapshot.fill(0);
        Ok(Self {
            runtime,
            workspace,
            snapshot,
        })
    }
    pub fn partition<T>(
        self,
    ) -> Result<
        (
            &'a mut MaybeUninit<T>,
            &'a mut [u8; WORKSPACE],
            &'a mut [u8; HASH_SNAPSHOT_BYTES],
        ),
        Error,
    > {
        if size_of::<T>() == 0 || size_of::<T>() > HASH_BYTES || align_of::<T>() > 4096 {
            return Err(Error::Layout);
        }
        // SAFETY: exclusive page-aligned span covers T; no typed reference exists
        // until its field-wise initializer completes. Other spans are disjoint.
        let slot = unsafe { &mut *self.runtime.as_mut_ptr().cast::<MaybeUninit<T>>() };
        Ok((slot, self.workspace, self.snapshot))
    }
}
/// # Safety
/// Once only from the actual ABI32 Owner entry. The kernel must supply all three
/// unique guarded, zeroed RW/NX mappings until termination; no reentry or aliases.
pub unsafe fn claim_hash(_: HashBinding) -> Result<HashRegion<'static>, Error> {
    // SAFETY: exact live mapping/exclusivity obligations above, checked before
    // granting any typed view. No Runtime padding has been initialized yet.
    let (runtime, workspace, snapshot) = unsafe {
        (
            core::slice::from_raw_parts_mut(BASE as *mut u8, HASH_BYTES),
            &mut *(HASH_WORKSPACE as *mut [u8; WORKSPACE]),
            &mut *(HASH_SNAPSHOT as *mut [u8; HASH_SNAPSHOT_BYTES]),
        )
    };
    if runtime
        .iter()
        .chain(workspace.iter())
        .chain(snapshot.iter())
        .any(|b| *b != 0)
    {
        return Err(Error::Dirty);
    }
    // SAFETY: same exclusive mapping, retained as MaybeUninit for typed padding.
    let storage =
        unsafe { core::slice::from_raw_parts_mut(BASE as *mut MaybeUninit<u8>, HASH_BYTES) };
    HashRegion::from_storage(storage, workspace, snapshot)
}

#[cfg(test)]
extern crate std;
#[cfg(test)]
mod hash_tests {
    use super::*;
    use std::boxed::Box;
    #[repr(align(4096))]
    struct Data([MaybeUninit<u8>; HASH_BYTES]);
    #[repr(align(4096))]
    struct Work([u8; WORKSPACE]);
    #[repr(align(4096))]
    struct Image([u8; HASH_SNAPSHOT_BYTES]);
    #[test]
    fn hash_exact_abi32_never_relabels_old_regions() {
        let good = [
            32,
            0xa001,
            0xf101,
            0xc002,
            0xd001,
            0xc003,
            BASE as u64,
            HASH_BYTES as u64,
        ];
        assert!(validate_hash(good).is_ok());
        assert!(validate(good).is_err());
        assert!(validate_stack(good).is_err());
        for at in 0..8 {
            let mut bad = good;
            bad[at] ^= 1;
            assert!(validate_hash(bad).is_err());
        }
    }
    #[test]
    fn hash_partition_preserves_three_disjoint_fixed_spans_and_bounds() {
        let mut data = Box::new(Data([MaybeUninit::new(0xa5); HASH_BYTES]));
        let mut work = Box::new(Work([0xa5; WORKSPACE]));
        let mut image = Box::new(Image([0xa5; HASH_SNAPSHOT_BYTES]));
        {
            let region = HashRegion::from_storage(&mut data.0, &mut work.0, &mut image.0).unwrap();
            assert!(
                region
                    .workspace
                    .iter()
                    .chain(region.snapshot.iter())
                    .all(|b| *b == 0)
            );
            let (slot, workspace, snapshot) = region.partition::<[u8; HASH_BYTES]>().unwrap();
            assert_ne!(slot.as_mut_ptr() as usize, workspace.as_mut_ptr() as usize);
            assert_ne!(
                workspace.as_mut_ptr() as usize,
                snapshot.as_mut_ptr() as usize
            );
        }
        let region = HashRegion::from_storage(&mut data.0, &mut work.0, &mut image.0).unwrap();
        assert!(matches!(
            region.partition::<[u8; HASH_BYTES + 1]>(),
            Err(Error::Layout)
        ));
        assert!(
            HashRegion::from_storage(&mut data.0[..HASH_BYTES - 1], &mut work.0, &mut image.0)
                .is_err()
        );
    }
}
fn validate_abi(entry: [u64; 8], abi: u64) -> Result<Binding, Error> {
    if entry
        != [
            abi,
            0xa001,
            0xf101,
            0xc002,
            0xd001,
            0xc003,
            BASE as u64,
            BYTES as u64,
        ]
    {
        return Err(Error::Binding);
    }
    Ok(Binding { _private: () })
}
pub struct Region<'a> {
    bytes: &'a mut [MaybeUninit<u8>],
}
pub struct Slots<'a, T> {
    owner: &'a mut MaybeUninit<T>,
    workspace: &'a mut [u8; WORKSPACE],
    spare: &'a mut [u8],
}
pub struct Placed<'a, T> {
    pub owner: &'a mut T,
    pub workspace: &'a mut [u8; WORKSPACE],
    pub spare: &'a mut [u8],
}
impl<'a> Region<'a> {
    /// The exclusive storage borrow supplies local authority. Initialize bytes
    /// explicitly; retain MaybeUninit backing because T writes may uninitialize
    /// padding. This does not check a native producer's zeroing guarantee.
    pub fn from_storage(bytes: &'a mut [MaybeUninit<u8>]) -> Result<Self, Error> {
        check_layout(bytes.as_ptr() as usize, bytes.len())?;
        for byte in bytes.iter_mut() {
            byte.write(0);
        }
        Ok(Self { bytes })
    }
    /// Validate before obtaining a typed slot or constructing any owner value.
    pub fn partition<T: 'a>(self) -> Result<Slots<'a, T>, Error> {
        let size = size_of::<T>();
        if size == 0 || size > BYTES - WORKSPACE || align_of::<T>() > 4096 {
            return Err(Error::Layout);
        }
        let (head, rest) = self.bytes.split_at_mut(size);
        let (workspace, spare) = rest.split_at_mut(WORKSPACE);
        // SAFETY: page-aligned exclusive head covers exactly size_of<T> bytes;
        // alignment was checked above. MaybeUninit<T> accepts arbitrary bytes.
        // Head is never used again; split_at_mut makes other regions disjoint.
        let owner = unsafe { &mut *head.as_mut_ptr().cast::<MaybeUninit<T>>() };
        // SAFETY: from_storage initialized all these bytes to zero; neither
        // disjoint tail has been exposed as T or had padding invalidated.
        let workspace = unsafe { &mut *workspace.as_mut_ptr().cast::<[u8; WORKSPACE]>() };
        // SAFETY: same initialized disjoint tail, preserving its exact length.
        let spare = unsafe {
            core::slice::from_raw_parts_mut(spare.as_mut_ptr().cast::<u8>(), spare.len())
        };
        Ok(Slots {
            owner,
            workspace,
            spare,
        })
    }
}
impl<'a, T> Slots<'a, T> {
    /// Consume the partition for field-wise construction in its original slot.
    /// MaybeUninit exposes no T reference before the owner initializer writes it.
    pub fn into_parts(
        self,
    ) -> (
        &'a mut MaybeUninit<T>,
        &'a mut [u8; WORKSPACE],
        &'a mut [u8],
    ) {
        (self.owner, self.workspace, self.spare)
    }
    /// Consumes the only slot. A valid T is written before its reference exists.
    /// No automatic T/resource destruction is implied on owner/VM termination.
    pub fn initialize(self, value: T) -> Placed<'a, T> {
        Placed {
            owner: self.owner.write(value),
            workspace: self.workspace,
            spare: self.spare,
        }
    }
}
fn check_layout(address: usize, length: usize) -> Result<(), Error> {
    if length != BYTES {
        return Err(Error::Bytes);
    }
    if !address.is_multiple_of(4096) {
        return Err(Error::Alignment);
    }
    Ok(())
}
/// Check initialized bytes before granting any typed view. This is an observation,
/// not memory authority, and must precede any writes that can invalidate padding.
pub fn check_zeroed(bytes: &[u8]) -> Result<(), Error> {
    check_layout(bytes.as_ptr() as usize, bytes.len())?;
    if bytes.iter().any(|byte| *byte != 0) {
        return Err(Error::Dirty);
    }
    Ok(())
}
/// # Safety
/// Only the actual selected ABI30/31 boot owner may call, once, after capturing initial entry
/// scalars. The kernel must have supplied the unique mapped zeroed RW/NX region
/// under the pinned contract, alive until VM termination. No alias, second call,
/// unmap/restart or unrelated process is permitted. Binding alone is not authority.
pub unsafe fn claim(_: Binding) -> Result<Region<'static>, Error> {
    // SAFETY: exactly the caller's boot provenance/lifetime/exclusivity obligation.
    let bytes = unsafe { core::slice::from_raw_parts_mut(BASE as *mut u8, BYTES) };
    check_zeroed(bytes)?;
    // SAFETY: same exclusive mapped region after the initialized byte check.
    // Retain backing as MaybeUninit so typed owner padding is never read as u8.
    let storage = unsafe { core::slice::from_raw_parts_mut(BASE as *mut MaybeUninit<u8>, BYTES) };
    Region::from_storage(storage)
}
