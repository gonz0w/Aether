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
        value.extend_from_slice(bytes);
        Ok(Done { bytes: bytes.len() })
    }
    fn import_rename(&mut self, _: u8, _: &[u8], _: u8, _: &[u8], _: u8) -> Result<(), Failure> {
        if self.installed.is_some() {
            return Err(Failure {
                error: Error::Remote(-17),
            });
        }
        self.installed = self.candidate.take();
        Ok(())
    }
}
struct Source<T: Channel> {
    client: Client<T>,
    payload: package::Payload<'static>,
    image: &'static mut [u8],
    workspace: [u8; 4096],
    install_next: Option<(package::Package, usize)>,
}
#[path = "../development.rs"]
mod package;
const MEDIA: &[u8] = include_bytes!(env!("AETHER_DEVELOPMENT_DISK_TEST_DATA"));
const PREFIX: &[u8] = include_bytes!(env!("AETHER_DEVELOPMENT_PREFIX_TEST_DATA"));
fn payload(present: bool) -> package::Payload<'static> {
    let disk = if present { MEDIA } else { &[0; 333312] };
    package::Payload::parse_with_disk(PREFIX, 8, disk).unwrap()
}
fn source(present: bool, installed: bool) -> Source<()> {
    Source {
        client: Client {
            marker: PhantomData,
            installed: installed.then(|| MEDIA[64..333205].to_vec()),
            candidate: None,
            short_at: None,
            fail_close: false,
            creates: 0,
            writes: 0,
            closes: 0,
            max_write: 0,
        },
        payload: payload(present),
        image: Box::leak(vec![0xa5; 296016].into_boxed_slice()),
        workspace: [0; 4096],
        install_next: None,
    }
}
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
