// SPDX-License-Identifier: BSD-2-Clause
//! Actual package Owner logic and SHA-256 provider with a bounded storage double.
#![allow(dead_code)]
use std::marker::PhantomData;
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Error {
    Invalid,
    Protocol,
    Remote(i64),
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Kind {
    File,
    Directory,
}
trait Channel {}
impl Channel for () {}
enum NamespaceMutation<'a> {
    Create(&'a [u8]),
}
struct Entry {
    handle: u8,
    size: u64,
    kind: Kind,
}
struct Done {
    bytes: usize,
}
struct Failure {
    error: Error,
}
struct Client<T: Channel> {
    marker: PhantomData<T>,
    installed: Option<Vec<u8>>,
    candidate: Option<Vec<u8>>,
    short_at: Option<usize>,
    fail_close: bool,
    creates: usize,
    writes: usize,
    closes: usize,
    max_write: usize,
    #[cfg(fs_development_choices)]
    substitute_on_rename: Option<Vec<u8>>,
    #[cfg(fs_development_choices)]
    partial_write_at: Option<usize>,
    #[cfg(fs_development_choices)]
    fail_rename: bool,
}
impl<T: Channel> Client<T> {
    fn root(&mut self) -> Result<u8, Error> {
        Ok(1)
    }
    fn lookup(&mut self, _: u8, name: &[u8], _: u8) -> Result<Entry, Error> {
        let (handle, bytes) = if name == b"make" {
            (2, &self.installed)
        } else if name == b"make-candidate" {
            (3, &self.candidate)
        } else {
            return Err(Error::Remote(-2));
        };
        Ok(Entry {
            handle,
            size: bytes.as_ref().ok_or(Error::Remote(-2))?.len() as u64,
            kind: Kind::File,
        })
    }
    fn read(
        &mut self,
        h: u8,
        at: u64,
        wanted: usize,
        out: &mut [u8; 4096],
    ) -> Result<usize, Error> {
        let bytes = (if h == 2 {
            &self.installed
        } else {
            &self.candidate
        })
        .as_ref()
        .ok_or(Error::Remote(-2))?;
        let at = at as usize;
        let size = wanted.min(bytes.len().saturating_sub(at));
        let count = if self.short_at == Some(at) {
            size.saturating_sub(1)
        } else {
            size
        };
        out[..count].copy_from_slice(&bytes[at..at + count]);
        Ok(count)
    }
    fn close(&mut self, _: u8) -> Result<(), Error> {
        self.closes += 1;
        if self.fail_close {
            Err(Error::Remote(-9))
        } else {
            Ok(())
        }
    }
    fn namespace(&mut self, _: u8, op: NamespaceMutation<'_>) -> Result<(), Failure> {
        match op {
            NamespaceMutation::Create(b"make-candidate") if self.candidate.is_none() => {
                self.creates += 1;
                self.candidate = Some(Vec::new());
                Ok(())
            }
            _ => Err(Failure {
                error: Error::Remote(-17),
            }),
        }
    }
    fn write(&mut self, h: u8, at: u64, bytes: &[u8]) -> Result<Done, Failure> {
        assert_eq!(h, 3);
        assert!(bytes.len() <= 4096);
        let value = self.candidate.as_mut().unwrap();
        assert_eq!(value.len(), at as usize);
        self.writes += 1;
        self.max_write = self.max_write.max(bytes.len());
        #[cfg(fs_development_choices)]
        let bytes = if self.partial_write_at == Some(self.writes) {
            &bytes[..bytes.len() - 1]
        } else {
            bytes
        };
        value.extend_from_slice(bytes);
        Ok(Done { bytes: bytes.len() })
    }
    fn import_rename(&mut self, _: u8, _: &[u8], _: u8, _: &[u8], _: u8) -> Result<(), Failure> {
        #[cfg(fs_development_choices)]
        if self.fail_rename {
            return Err(Failure { error: Error::Remote(-5) });
        }
        if self.installed.is_some() {
            return Err(Failure {
                error: Error::Remote(-17),
            });
        }
        self.installed = self.candidate.take();
        #[cfg(fs_development_choices)]
        if let Some(bytes) = self.substitute_on_rename.take() {
            self.installed = Some(bytes);
        }
        Ok(())
    }
}
struct Source<T: Channel> {
    client: Client<T>,
    payload: package::Payload<'static>,
    image: &'static mut [u8],
    workspace: [u8; 4096],
    install_next: Option<(package::Package, usize)>,
    #[cfg(fs_development_choices)]
    make_verified: Option<u8>,
}
#[path = "../development.rs"]
mod package;
const MEDIA: &[u8] = include_bytes!(env!("AETHER_DEVELOPMENT_DISK_TEST_DATA"));
const PREFIX: &[u8] = include_bytes!(env!("AETHER_DEVELOPMENT_PREFIX_TEST_DATA"));
fn payload(present: bool) -> package::Payload<'static> {
    let disk = if present { MEDIA } else { &[0; package::MAKE_DISK_BYTES] };
    package::Payload::parse_with_disk(PREFIX, 8, disk).unwrap()
}
fn source(present: bool, installed: bool) -> Source<()> {
    Source {
        client: Client {
            marker: PhantomData,
            installed: installed.then(|| MEDIA[64..64 + package::MAKE_INSTALLED_BYTES].to_vec()),
            candidate: None,
            short_at: None,
            fail_close: false,
            creates: 0,
            writes: 0,
            closes: 0,
            max_write: 0,
            #[cfg(fs_development_choices)]
            substitute_on_rename: None,
            #[cfg(fs_development_choices)]
            partial_write_at: None,
            #[cfg(fs_development_choices)]
            fail_rename: false,
        },
        payload: payload(present),
        image: Box::leak(vec![0xa5; package::MAKE_IMAGE_BYTES].into_boxed_slice()),
        workspace: [0; 4096],
        install_next: None,
        #[cfg(fs_development_choices)]
        make_verified: None,
    }
}
#[cfg(not(fs_development_choices))]
#[test]
fn development_disk_admission_checks_all_bytes_and_absence() {
    let present = payload(true);
    assert_eq!(present.make_image.len(), 296016);
    assert_eq!(present.make_installed.len(), 333141);
    let absent = payload(false);
    assert!(absent.make_installed.is_empty());
    assert_eq!(absent.installed_len(package::Package::Make), 333141);
    assert_eq!(absent.image_len(package::Package::Make), 296016);
    assert_eq!(absent.cache_len(), 296016);
    for at in [
        0, 8, 12, 16, 20, 24, 28, 32, 63, 64, 296080, 331231, 331640, 332879, 333138, 333204,
        333205, 333311,
    ] {
        let mut raw = MEDIA.to_vec();
        raw[at] ^= 1;
        assert!(
            package::Payload::parse_with_disk(PREFIX, 8, &raw).is_err(),
            "offset {at}"
        );
    }
    assert!(package::Payload::parse_with_disk(PREFIX, 8, &MEDIA[..333311]).is_err());
    assert!(package::Payload::parse_with_disk(PREFIX, 7, MEDIA).is_err());
    let mut changed_prefix = PREFIX.to_vec();
    *changed_prefix.last_mut().unwrap() ^= 1;
    assert!(package::Payload::parse_with_disk(&changed_prefix, 8, MEDIA).is_err());
}
#[cfg(not(fs_development_choices))]
#[test]
fn development_disk_cold_verify_and_execute_without_source_media() {
    let mut s = source(false, true);
    s.verify(package::Package::Make).unwrap();
    assert_eq!(
        s.executable_for(package::Package::Make).unwrap(),
        &MEDIA[64..296080]
    );
    assert_eq!(s.client.closes, 2);
    assert_eq!(s.client.writes, 0);
    assert_eq!(
        s.begin_install(package::Package::Make),
        Err(Error::Remote(-2))
    );
    assert_eq!(s.client.creates, 0);
}
#[cfg(not(fs_development_choices))]
#[test]
fn development_disk_absence_duplicate_and_interrupted_stage_deny_before_create() {
    let mut s = source(false, false);
    assert_eq!(
        s.begin_install(package::Package::Make),
        Err(Error::Remote(-2))
    );
    assert_eq!(s.client.creates, 0);
    let mut s = source(true, true);
    assert_eq!(
        s.begin_install(package::Package::Make),
        Err(Error::Remote(-17))
    );
    assert_eq!(s.client.creates, 0);
    let mut s = source(true, false);
    s.client.candidate = Some(vec![1]);
    assert_eq!(
        s.begin_install(package::Package::Make),
        Err(Error::Remote(-17))
    );
    assert_eq!(s.client.creates, 0);
}
#[cfg(not(fs_development_choices))]
#[test]
fn development_disk_complete_import_keeps_five_write_batches_and_exact_publish() {
    let mut s = source(true, false);
    s.begin_install(package::Package::Make).unwrap();
    s.install_next = Some((package::Package::Make, 0));
    for step in 0..17 {
        let before = s.client.writes;
        assert!(!s.install_progress(package::Package::Make, step).unwrap());
        assert!(s.client.writes - before <= 5);
        assert!(s.client.installed.is_none());
    }
    assert_eq!(s.client.writes, 82);
    assert!(s.install_progress(package::Package::Make, 17).unwrap());
    assert_eq!(s.client.installed.as_deref(), Some(&MEDIA[64..333205]));
    assert_eq!(s.client.max_write, 4096);
    s.verify(package::Package::Make).unwrap();
}
#[cfg(not(fs_development_choices))]
#[test]
fn development_disk_changed_truncated_short_and_close_failures_clear_execution() {
    for at in [0, 295_000, 296016, 331167, 333140] {
        let mut s = source(false, true);
        s.client.installed.as_mut().unwrap()[at] ^= 1;
        assert!(s.executable_for(package::Package::Make).is_err());
        assert!(s.image.iter().all(|&v| v == 0));
        assert_eq!(s.client.closes, 1);
    }
    let mut s = source(false, true);
    s.client.installed.as_mut().unwrap().pop();
    assert!(s.executable_for(package::Package::Make).is_err());
    assert!(s.image.iter().all(|&v| v == 0));
    let mut s = source(false, true);
    s.client.short_at = Some(4096);
    assert!(s.executable_for(package::Package::Make).is_err());
    assert!(s.image.iter().all(|&v| v == 0));
    assert_eq!(s.client.closes, 1);
    let mut s = source(false, true);
    s.client.fail_close = true;
    assert!(s.executable_for(package::Package::Make).is_err());
    assert!(s.image.iter().all(|&v| v == 0));
}

#[cfg(fs_development_choices)]
mod choices {
    use super::*;
    const ALL_MEDIA: &[u8] = include_bytes!(env!("AETHER_MAKE_CHOICES_TEST_DATA"));
    fn media(index: usize) -> &'static [u8] {
        &ALL_MEDIA[index * package::MAKE_DISK_BYTES..(index + 1) * package::MAKE_DISK_BYTES]
    }
    fn selected(mounted: Option<usize>, installed: Option<usize>) -> Source<()> {
        let mut result = source(false, false);
        if let Some(index) = mounted {
            result.payload = package::Payload::parse_with_disk(PREFIX, 8, media(index)).unwrap();
        }
        result.client.installed =
            installed.map(|index| media(index)[64..].to_vec());
        result
    }
    fn line(index: usize) -> &'static [u8] {
        [
            b"verified make 4.4.1 vanilla\n".as_slice(),
            b"verified make 4.4.1 lean\n",
            b"verified make 4.4.1 docs\n",
            b"verified make 4.4.1 corrected\n",
        ][index]
    }
    #[test]
    fn choices_admit_only_complete_selected_media() {
        assert_eq!(ALL_MEDIA.len(), 4 * 688 * 512);
        for i in 0..4 {
            let payload = package::Payload::parse_with_disk(PREFIX, 8, media(i)).unwrap();
            assert_eq!(payload.make_choice, Some(i as u8));
            assert_eq!(payload.make_image, &media(i)[64..64 + 302960]);
            assert_eq!(payload.make_installed, &media(i)[64..]);
            assert_eq!(payload.installed_len(package::Package::Make), 352192);
            for at in [0, 8, 32, 63, 64, 303023, 303024, 340000, 352255] {
                let mut raw = media(i).to_vec();
                raw[at] ^= 1;
                assert!(package::Payload::parse_with_disk(PREFIX, 8, &raw).is_err());
            }
            assert!(package::Payload::parse_with_disk(PREFIX, 8, &media(i)[..352255]).is_err());
            assert!(package::Payload::parse_with_disk(PREFIX, 7, media(i)).is_err());
        }
        assert!(payload(false).make_choice.is_none());
    }
    #[test]
    fn choices_cold_verification_names_each_persisted_selection() {
        for i in 0..4 {
            let mut s = selected(None, Some(i));
            assert!(s.make_verification().is_empty());
            s.verify(package::Package::Make).unwrap();
            assert_eq!(s.make_verification(), line(i));
            assert_eq!(s.executable_for(package::Package::Make).unwrap(),
                       &media(i)[64..64 + 302960]);
            assert_eq!(s.make_verification(), line(i));
            assert_eq!(s.client.closes, 2);
            assert_eq!(s.client.writes, 0);
            assert_eq!(s.begin_install(package::Package::Make), Err(Error::Remote(-2)));
            assert_eq!(s.client.creates, 0);
        }
    }
    #[test]
    fn choices_import_preserves_exact_bytes_with_bounded_progress() {
        for i in 0..4 {
            let mut s = selected(Some(i), None);
            s.begin_install(package::Package::Make).unwrap();
            s.install_next = Some((package::Package::Make, 0));
            for step in 0..18 {
                let before = s.client.writes;
                assert!(!s.install_progress(package::Package::Make, step).unwrap());
                assert!(s.client.writes - before <= 5);
                assert!(s.client.installed.is_none());
            }
            assert_eq!(s.client.writes, 86);
            assert!(s.install_progress(package::Package::Make, 18).unwrap());
            assert_eq!(s.client.installed.as_deref(), Some(&media(i)[64..]));
            assert_eq!(s.make_verification(), line(i));
            assert_eq!(s.client.max_write, 4096);
            assert_eq!(s.begin_install(package::Package::Make), Err(Error::Remote(-17)));
        }
    }
    #[test]
    fn choices_mounted_selection_refuses_other_known_installed_or_candidate() {
        for i in 0..4 {
            for other in 0..4 {
                if other == i { continue; }
                let mut s = selected(Some(i), Some(other));
                assert_eq!(s.verify(package::Package::Make), Err(Error::Remote(-8)));
                assert!(s.make_verification().is_empty());
                assert!(s.executable_for(package::Package::Make).is_err());
                assert!(s.image.iter().all(|&v| v == 0));
                assert!(s.begin_install(package::Package::Make).is_err());
                assert_eq!(s.client.creates, 0);
                let mut s = selected(Some(i), None);
                s.begin_install(package::Package::Make).unwrap();
                s.client.candidate = Some(media(other)[64..].to_vec());
                s.install_next = Some((package::Package::Make, 18));
                assert_eq!(s.install_progress(package::Package::Make, 18), Err(Error::Remote(-8)));
                assert!(s.client.installed.is_none());
                assert!(s.make_verification().is_empty());
            }
        }
    }
    #[test]
    fn choices_short_writes_retain_partial_candidates_without_success() {
        for write in [1, 5, 86] {
            let mut s = selected(Some(0), None);
            s.client.partial_write_at = Some(write);
            s.begin_install(package::Package::Make).unwrap();
            s.install_next = Some((package::Package::Make, 0));
            let mut rejected = false;
            for step in 0..=18 {
                match s.install_progress(package::Package::Make, step) {
                    Ok(false) => (),
                    Ok(true) => panic!("partial write published"),
                    Err(Error::Protocol) => { rejected = true; break; }
                    Err(error) => panic!("unexpected error {error:?}"),
                }
            }
            assert!(rejected);
            assert!(s.client.installed.is_none());
            assert!(s.install_next.is_none());
            assert!(s.make_verification().is_empty());
            let pending = s.client.candidate.as_ref().unwrap();
            assert_eq!(pending, &media(0)[64..64 + pending.len()]);
            assert_eq!(s.begin_install(package::Package::Make), Err(Error::Remote(-17)));
        }
    }
    #[test]
    fn choices_verified_candidate_never_reports_a_published_identity() {
        let mut s = selected(Some(0), None);
        s.begin_install(package::Package::Make).unwrap();
        s.client.candidate = Some(media(0)[64..].to_vec());
        s.load_package(b"make-candidate", package::Package::Make, false).unwrap();
        assert!(s.make_verification().is_empty());
        s.client.fail_rename = true;
        s.install_next = Some((package::Package::Make, 18));
        assert_eq!(s.install_progress(package::Package::Make, 18), Err(Error::Remote(-5)));
        assert!(s.client.installed.is_none());
        assert!(s.make_verification().is_empty());
    }
    #[test]
    fn choices_publication_substitution_and_failed_reads_never_report_identity() {
        let mut s = selected(Some(0), None);
        s.begin_install(package::Package::Make).unwrap();
        s.client.candidate = Some(media(0)[64..].to_vec());
        s.client.substitute_on_rename = Some(media(1)[64..].to_vec());
        s.install_next = Some((package::Package::Make, 18));
        assert!(s.install_progress(package::Package::Make, 18).is_err());
        assert!(s.make_verification().is_empty());
        for at in [0, 302959, 302960, 351000, 352191] {
            let mut s = selected(None, Some(0));
            s.verify(package::Package::Make).unwrap();
            s.client.installed.as_mut().unwrap()[at] ^= 1;
            assert!(s.executable_for(package::Package::Make).is_err());
            assert!(s.image.iter().all(|&v| v == 0));
            assert!(s.make_verification().is_empty());
        }
        for fail_close in [false, true] {
            let mut s = selected(None, Some(0));
            s.verify(package::Package::Make).unwrap();
            if fail_close { s.client.fail_close = true; }
            else { s.client.short_at = Some(4096); }
            assert!(s.executable_for(package::Package::Make).is_err());
            assert!(s.image.iter().all(|&v| v == 0));
            assert!(s.make_verification().is_empty());
        }
    }
}
