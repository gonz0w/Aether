// SPDX-License-Identifier: BSD-2-Clause
//! Run the AF09 loop and real client against the pinned pkg-mgr images.
//! The backend models dataset nodes only. It does not import an OpenZFS pool.
use filesystem_client::Client;
use filesystem_policy::*;
use filesystem_service::{Channel, Message, Stop};
use std::sync::mpsc::{channel, Receiver, Sender};

struct Wire(Sender<Message>, Receiver<Message>);
impl Channel for Wire {
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        self.0.send(*frame).map_err(|_| -32)
    }
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        *out = self.1.recv().map_err(|_| -32)?;
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        [0, 0]
    }
}

const IMAGES: [(&str, &[u8]); if cfg!(native_desktop_network) { 9 } else { 6 }] = [
    (
        "usr/local/bin/fvwm3",
        include_bytes!(env!("AETHER_TEST_MANAGER")),
    ),
    (
        "usr/local/libexec/fvwm3/1.1.6/FvwmMFL",
        include_bytes!(env!("AETHER_TEST_MODULE")),
    ),
    (
        "usr/libexec/aether/Xvfb",
        include_bytes!(env!("AETHER_TEST_XSERVER")),
    ),
    (
        "usr/local/bin/FvwmCommand",
        include_bytes!(env!("AETHER_TEST_GOCLIENT")),
    ),
    (
        "usr/libexec/aether/aether-display",
        include_bytes!(env!("AETHER_TEST_DISPLAY")),
    ),
    (
        "usr/local/bin/aether-terminal",
        include_bytes!(env!("AETHER_TEST_TERMINAL")),
    ),
    #[cfg(native_desktop_network)]
    ("usr/libexec/aether/netdrv", include_bytes!(env!("AETHER_TEST_NETDRV"))),
    #[cfg(native_desktop_network)]
    ("usr/libexec/aether/netstack", include_bytes!(env!("AETHER_TEST_NETSTACK"))),
    #[cfg(native_desktop_network)]
    ("usr/libexec/aether/netcheck", include_bytes!(env!("AETHER_TEST_NETCHECK"))),
];
struct Store {
    tree: Vec<(u64, &'static str, Option<&'static [u8]>)>,
    corrupt: bool,
    short: bool,
    bad_config: u8,
    config_stats: u8,
}
impl Store {
    fn new() -> Self {
        let mut tree = vec![(1, "", None), (1, "pkg", None), (1, "home", None)];
        for (path, bytes) in IMAGES {
            let mut parent = 1;
            let mut parts = path.split('/').peekable();
            while let Some(part) = parts.next() {
                let i = tree
                    .iter()
                    .position(|r| r.0 == parent && r.1 == part)
                    .unwrap_or_else(|| {
                        tree.push((parent, part, parts.peek().is_none().then_some(bytes)));
                        tree.len() - 1
                    });
                parent = (i + 1) as u64;
            }
        }
        Self {
            tree,
            corrupt: false,
            short: false,
            bad_config: 0,
            config_stats: 0,
        }
    }
    fn config(&mut self, bytes: &'static [u8]) {
        self.tree.push((3, "fvwm", None));
        let parent = self.tree.len() as u64;
        self.tree.push((parent, "config", Some(bytes)));
    }
    fn node(&self, i: usize) -> Node {
        let file = self.tree[i].2;
        Node::new(
            i as u64 + 1,
            7,
            file.map_or(2, |b| b.len() as u64),
            if file.is_some() {
                Kind::File
            } else {
                Kind::Directory
            },
        )
    }
}
struct Time;
impl Clock for Time {
    fn utc(&mut self) -> Result<Utc, Error> {
        panic!("unexpected mutation")
    }
}
impl Backend for Store {
    fn visible_digest(&mut self, file: Node, size: u64) -> Result<[u8; 32], Error> {
        filesystem_bridge::hash_visible_file(self, file, size)
    }

    fn root(&mut self) -> Result<Node, Error> {
        Ok(self.node(0))
    }
    fn lookup(&mut self, parent: Node, name: &[u8]) -> Result<Node, Error> {
        self.tree
            .iter()
            .position(|r| r.0 == parent.identity().0 && r.1.as_bytes() == name)
            .map(|i| self.node(i))
            .ok_or(Error::Backend(2))
    }
    fn metadata(&mut self, node: Node) -> Result<Metadata, Error> {
        let (object, generation) = node.identity();
        let (parent, name, file) = self.tree[object as usize - 1];
        let mut metadata = Metadata {
            node: filesystem_metadata::Node {
                object,
                generation,
                size: file.map_or(2, |b| b.len() as u64),
                mode: if name == "config" { 0o100600 }
                    else if file.is_some() { 0o100755 } else { 0o040700 },
            },
            parent,
            uid: 1000,
            gid: 1000,
            links: if file.is_some() { 1 } else { 2 },
            ..Metadata::default()
        };
        if name == "config" {
            self.config_stats += 1;
            match self.bad_config {
                1 => metadata.uid = 0,
                2 => metadata.node.mode = 0o100644,
                3 => metadata.links = 2,
                4 => metadata.parent = 1,
                5 if self.config_stats > 1 => metadata.node.size += 1,
                _ => (),
            }
        }
        Ok(metadata)
    }
    fn read(&mut self, node: Node, offset: u64, buf: &mut [u8]) -> Result<usize, Error> {
        let (id, generation) = node.identity();
        assert_eq!(generation, 7);
        let bytes = &self.tree[id as usize - 1].2.unwrap()[offset as usize..];
        let n = buf.len().min(bytes.len());
        buf[..n].copy_from_slice(&bytes[..n]);
        if self.corrupt && n > 0 && id == self.tree.len() as u64 {
            buf[0] ^= 1;
        }
        Ok(if self.short || self.bad_config == 6 && self.tree[id as usize - 1].1 == "config" {
            n.saturating_sub(1)
        } else { n })
    }
    fn mutate(&mut self, _: Node, _: Namespace<'_>, _: Utc) -> Result<Completion, Lost> {
        panic!()
    }
    fn write(&mut self, _: Node, _: u64, _: &[u8], _: Utc) -> Result<Completion, Lost> {
        panic!()
    }
}

fn prepared() -> (Owner<Store, Time>, Session, Handle) {
    prepared_store(Store::new())
}
fn prepared_store(store: Store) -> (Owner<Store, Time>, Session, Handle) {
    let mut o = Owner::new(store, Time, 91).unwrap();
    o.set_namespace_identity(Identity::new(1000, 1000).unwrap());
    o.verify_visible_roles().unwrap();
    let a = o.attach(1, Rights::ALL).unwrap();
    let pkg = o
        .lookup(1, a.session, a.root.handle, b"pkg", Rights::ALL)
        .unwrap();
    let home = o
        .lookup(1, a.session, a.root.handle, b"home", Rights::ALL)
        .unwrap();
    o.select_hash_root(1, a.session, pkg.handle).unwrap();
    (o, a.session, home.handle)
}

#[test]
fn selected_roles_over_two_grant_af09() {
    let (owner, session, home) = prepared();
    let (a, b) = channel();
    let (c, d) = channel();
    let worker = std::thread::spawn(move || {
        filesystem_service::run_home(owner, Wire(a, d), 1, session, home, 2, 91)
    });
    let mut client = Client::connect_home(Wire(c, b), 91).unwrap_or_else(|_| panic!("greeting"));
    let roots = (client.root().unwrap(), client.home().unwrap());
    assert_ne!(roots.0, roots.1);
    let mut buf = [0; MAX_READ];
    let outside = if cfg!(all(native_desktop_network, native_desktop_personal)) { 11 }
        else if cfg!(native_desktop_network) { 10 } else { 8 };
    assert_eq!(client.visible_read(outside, 0, &mut buf), Err(filesystem_client::Error::Invalid));
    assert_eq!(buf, [0; MAX_READ]);
    for (i, (_, image)) in IMAGES.iter().enumerate() {
        for (page, chunk) in image.chunks(MAX_READ).enumerate() {
            let count = client
                .visible_read(i as u64 + 1, (page * MAX_READ) as u64, &mut buf)
                .unwrap();
            assert_eq!(count, chunk.len());
            assert!(chunk == &buf[..count]);
            assert!(buf[count..].iter().all(|b| *b == 0));
        }
    }
    assert_eq!(roots, (client.root().unwrap(), client.home().unwrap()));
    assert_eq!(client.disconnect().unwrap(), [0, 0]);
    let report = worker.join().unwrap();
    assert_eq!(report.stop, Stop::Disconnected);
    assert_eq!(report.mutation_attempts, 0);
    assert_eq!(
        report.requests,
        1 + IMAGES
            .iter()
            .map(|(_, b)| b.len().div_ceil(MAX_READ))
            .sum::<usize>()
    );
}

#[test]
fn reject_short_or_changed_image_before_delegation() {
    for corrupt in [true, false] {
        let mut store = Store::new();
        store.corrupt = corrupt;
        store.short = !corrupt;
        let mut owner = Owner::new(store, Time, 91).unwrap();
        assert_eq!(
            owner.verify_visible_roles(),
            Err(if corrupt {
                Error::InvalidMetadata
            } else {
                Error::InvalidCompletion
            })
        );
    }
}

#[test]
#[cfg(native_desktop_network)]
fn missing_network_role_refuses_the_complete_role_set() {
    let mut store = Store::new();
    store.tree.pop();
    let mut owner = Owner::new(store, Time, 91).unwrap();
    assert_eq!(owner.verify_visible_roles(), Err(Error::Backend(2)));
    let a = owner.attach(1, Rights::ALL).unwrap();
    let pkg = owner.lookup(1, a.session, a.root.handle, b"pkg", Rights::ALL).unwrap();
    let home = owner.lookup(1, a.session, a.root.handle, b"home", Rights::ALL).unwrap();
    owner.select_hash_root(1, a.session, pkg.handle).unwrap();
    let g = owner.attach_home(1, a.session, home.handle, 2).unwrap();
    let mut buf = [55; MAX_READ];
    for role in [1, 7, 8, 9] {
        assert_eq!(owner.visible_read(2, g.session, g.root.handle, role, 0, &mut buf), Err(Error::Denied));
        assert_eq!(buf, [0; MAX_READ]);
    }
}

#[test]
fn refuse_wrong_grants_offsets_roles_and_retired_session() {
    let (mut owner, session, home) = prepared();
    let g = owner.attach_home(1, session, home, 2).unwrap();
    let mut buf = [0; MAX_READ];
    for (peer, handle, role, offset) in [
        (1, g.root.handle, 1, 0),
        (2, g.home.handle, 1, 0),
        (2, g.root.handle, 0, 0),
        (2, g.root.handle, IMAGES.len() as u64 + 1, 0),
        (2, g.root.handle, 1, 1),
        (2, g.root.handle, 5, 8192),
    ] {
        buf.fill(55);
        assert!(owner
            .visible_read(peer, g.session, handle, role, offset, &mut buf)
            .is_err());
        assert_eq!(buf, [0; MAX_READ]);
    }
    owner.disconnect(2, g.session).unwrap();
    assert_eq!(
        owner.visible_read(2, g.session, g.root.handle, 1, 0, &mut buf),
        Err(Error::Stale)
    );
}

#[test]
#[cfg(any(not(native_desktop_network), native_desktop_personal))]
fn personal_config_uses_only_the_provisioned_home_grant() {
    for bytes in [b"".as_slice(), b"Colorset 2 bg red\n", &[b'x'; 4095]] {
        let mut store = Store::new();
        store.config(bytes);
        let (owner, session, home) = prepared_store(store);
        let (a, b) = channel();
        let (c, d) = channel();
        let worker = std::thread::spawn(move || {
            filesystem_service::run_home(owner, Wire(a, d), 1, session, home, 2, 91)
        });
        let mut client = Client::connect_home(Wire(c, b), 91).unwrap_or_else(|_| panic!("greeting"));
        let mut page = [0x55; MAX_READ];
        let config_role = if cfg!(native_desktop_network) { 10 } else { 7 };
        for role in [0, config_role + 1] {
            assert_eq!(client.visible_read(role, 0, &mut page), Err(filesystem_client::Error::Invalid));
            assert_eq!(page, [0; MAX_READ]);
        }
        assert_eq!(client.visible_read(config_role, 4096, &mut page), Err(filesystem_client::Error::Invalid));
        assert_eq!(page, [0; MAX_READ]);
        assert_eq!(client.visible_read(config_role, 0, &mut page), Ok(bytes.len() + 1));
        assert_eq!(page[0], 1);
        assert_eq!(&page[1..bytes.len() + 1], bytes);
        assert!(page[bytes.len() + 1..].iter().all(|&byte| byte == 0));
        assert_eq!(client.disconnect().unwrap(), [0, 0]);
        let report = worker.join().unwrap();
        assert_eq!(report.stop, Stop::Disconnected);
        assert_eq!(report.mutation_attempts, 0);
        assert_eq!(report.requests, 2);
    }
}

#[test]
fn personal_config_missing_files_are_empty_and_bad_files_are_refused() {
    for bytes in [None, Some(b"valid".as_slice()), Some(b"a\0b"), Some(&[b'x'; 4096])] {
        let mut store = Store::new();
        if let Some(bytes) = bytes { store.config(bytes); }
        let (mut owner, session, home) = prepared_store(store);
        let g = owner.attach_home(1, session, home, 2).unwrap();
        let mut page = [0x55; MAX_READ];
        let result = owner.personal_read(2, g.session, g.home.handle, 0, &mut page);
        if bytes.is_none() {
            assert_eq!(result, Ok(1));
            assert_eq!(page[0], 1);
            assert_eq!(&page[1..], &[0; 4095]);
        } else if bytes == Some(b"valid".as_slice()) {
            assert_eq!(result, Ok(6));
        } else {
            assert!(result.is_err());
            assert_eq!(page, [0; MAX_READ]);
        }
    }
    let mut store = Store::new();
    store.tree.push((3, "fvwm", None));
    let (mut owner, session, home) = prepared_store(store);
    let g = owner.attach_home(1, session, home, 2).unwrap();
    let mut page = [0x55; MAX_READ];
    assert_eq!(owner.personal_read(2, g.session, g.home.handle, 0, &mut page), Ok(1));
    assert_eq!(page[0], 1);
    assert_eq!(&page[1..], &[0; 4095]);
    for bad_config in 1..=6 {
        let mut store = Store::new();
        store.config(b"valid");
        store.bad_config = bad_config;
        let (mut owner, session, home) = prepared_store(store);
        let g = owner.attach_home(1, session, home, 2).unwrap();
        let mut page = [0x55; MAX_READ];
        assert!(owner.personal_read(2, g.session, g.home.handle, 0, &mut page).is_err());
        assert_eq!(page, [0; MAX_READ]);
    }
}

#[test]
fn personal_config_denies_package_other_peer_and_nonzero_offsets() {
    let (mut owner, session, home) = prepared();
    let g = owner.attach_home(1, session, home, 2).unwrap();
    let mut page = [0; MAX_READ];
    for (peer, handle, offset) in [(2, g.root.handle, 0), (1, g.home.handle, 0),
        (2, g.home.handle, 1)] {
        page.fill(0x55);
        assert!(owner.personal_read(peer, g.session, handle, offset, &mut page).is_err());
        assert_eq!(page, [0; MAX_READ]);
    }
    owner.disconnect(2, g.session).unwrap();
    assert_eq!(owner.personal_read(2, g.session, g.home.handle, 0, &mut page), Err(Error::Stale));
}
