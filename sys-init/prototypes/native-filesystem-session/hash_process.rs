// SPDX-License-Identifier: BSD-2-Clause
//! Closed four-process admission ledger. Native observations remain external.
use abi29_dispatch_core::startup::Identity;

pub const PEERS: usize = if cfg!(native_package_import) {
    9
} else if cfg!(native_package_query) {
    5
} else {
    4
};
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    Shell,
    Tool,
    #[cfg(native_package_import)]
    Find,
}
impl Role {
    pub fn may_request(self) -> bool {
        match self {
            Self::Shell => true,
            Self::Tool => false,
            #[cfg(native_package_import)]
            Self::Find => true,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Phase {
    Empty,
    Staged,
    Starting,
    Ready,
    Frozen,
    Terminal,
    Settled,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Peer {
    pub identity: Option<Identity>,
    pub parent: u32,
    pub generation: u64,
    pub role: Role,
    pub phase: Phase,
    pub sequence: u64,
    pub status: i32,
    #[cfg(native_development_terminal)]
    pub foreground: bool,
    settled: u8,
    #[cfg(native_package_import)]
    callback_child: bool,
}
impl Peer {
    const EMPTY: Self = Self {
        identity: None,
        parent: 0,
        generation: 0,
        role: Role::Shell,
        phase: Phase::Empty,
        sequence: 0,
        status: 0,
        #[cfg(native_development_terminal)]
        foreground: false,
        settled: 0,
        #[cfg(native_package_import)]
        callback_child: false,
    };
}
pub struct Tree {
    #[cfg(native_development_desktop)]
    pub graphical: bool,
    peers: [Peer; PEERS],
    epochs: [u32; PEERS],
    poisoned: bool,
    admitted: u32,
    reclaimed: u32,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Settlement {
    Streams,
    Files,
    Endpoints,
    NativeReclaim,
}
impl Tree {
    pub const fn new() -> Self {
        Self {
            #[cfg(native_development_desktop)]
            graphical: false,
            peers: [Peer::EMPTY; PEERS],
            epochs: [0; PEERS],
            poisoned: false,
            admitted: 0,
            reclaimed: 0,
        }
    }
    fn index(identity: Identity) -> Result<usize, i64> {
        if Identity::admitted(identity.slot, identity.epoch, identity.handle).map_err(i64::from)?
            != identity
        {
            return Err(-9);
        }
        Ok(identity.slot as usize - 1)
    }
    pub fn peer(&self, identity: Identity) -> Result<&Peer, i64> {
        if self.poisoned {
            return Err(-5);
        }
        let peer = &self.peers[Self::index(identity)?];
        if peer.identity != Some(identity) || peer.phase == Phase::Empty {
            return Err(-9);
        }
        Ok(peer)
    }
    pub fn at(&self, index: usize) -> Option<Peer> {
        self.peers
            .get(index)
            .copied()
            .filter(|p| p.identity.is_some())
    }
    pub fn root(&mut self, identity: Identity, generation: u64) -> Result<(), i64> {
        if self.poisoned
            || identity.slot != 1
            || identity.epoch != 1
            || generation == 0
            || Self::index(identity)? != 0
            || self.epochs[0] != 0
        {
            return Err(-9);
        }
        self.peers[0] = Peer {
            identity: Some(identity),
            parent: fd_startup::SUPERVISOR_PID,
            generation,
            phase: Phase::Ready,
            ..Peer::EMPTY
        };
        self.epochs[0] = 1;
        Ok(())
    }
    #[cfg(native_development_desktop)]
    pub fn graphical_root(&mut self, index: usize, generation: u64) -> Result<Identity, i64> {
        if !self.graphical || !(1..=2).contains(&index) || generation == 0 || self.at(index).is_some()
            || self.epochs[index] >= fd_startup::PROCESS_GENERATIONS { return Err(-28); }
        let parent = self.peers[0].identity.ok_or(-9)?;
        self.shell(parent)?;
        let slot = index as u32 + 1;
        let epoch = self.epochs[index] + 1;
        let id = Identity::admitted(slot, epoch, 0xb0000000 | u64::from(epoch) << 8 | u64::from(slot + 1))
            .map_err(i64::from)?;
        self.peers[index] = Peer { identity: Some(id), parent: parent.pid, generation, phase: Phase::Ready, ..Peer::EMPTY };
        self.epochs[index] = epoch;
        self.admitted = self.admitted.checked_add(1).ok_or(-28)?;
        Ok(id)
    }
    pub fn shell(&self, identity: Identity) -> Result<(), i64> {
        let peer = self.peer(identity)?;
        if peer.role != Role::Shell || peer.phase != Phase::Ready {
            return Err(-13);
        }
        Ok(())
    }
    /// Only the committed scoped program may fork one level of callback copies.
    /// A copied callback cannot pass that authority to another generation.
    #[cfg(native_package_import)]
    pub fn fork_request(&self, identity: Identity) -> Result<(), i64> {
        let peer = self.peer(identity)?;
        if peer.phase != Phase::Ready
            || !(peer.role == Role::Shell || peer.role == Role::Find && !peer.callback_child)
        {
            return Err(-13);
        }
        Ok(())
    }

    #[cfg(native_package_import)]
    pub fn forker(&self, identity: Identity) -> Result<(), i64> {
        self.fork_request(identity)?;
        // Only the root shell may have a second copy for a pipeline. The
        // first must still be a copy or an approved foreground tool.
        #[cfg(all(native_development_terminal, fs_development_cc))]
        if self.foreground_capacity(identity)
            && self.peers[1..]
                .iter()
                .all(|p| p.identity.is_none() || p.role == Role::Shell || p.foreground)
        {
            return Ok(());
        }
        if cfg!(all(fs_development_make, not(fs_development_disk)))
            && self
                .peers
                .iter()
                .any(|child| child.identity.is_some() && child.parent == identity.pid)
        {
            return Err(-11);
        }
        Ok(())
    }
    #[cfg(native_development_terminal)]
    pub fn foreground_committed(&mut self, identity: Identity) -> Result<(), i64> {
        let index = Self::index(identity)?;
        let peer = self.peer(identity)?;
        if peer.role != Role::Tool || peer.phase != Phase::Ready {
            return Err(-13);
        }
        self.peers[index].foreground = true;
        Ok(())
    }
    #[cfg(native_development_terminal)]
    pub fn foreground_capacity(&self, parent: Identity) -> bool {
        #[cfg(native_development_desktop)]
        if self.graphical {
            return self.peers[1..=2].iter().any(|p| p.identity == Some(parent))
                && self.peers[3..5].iter().any(|p| p.identity.is_none());
        }
        // Settled children still count until Zsh collects their wait status.
        self.peers[0].identity == Some(parent)
            && self.peers[1..].iter().filter(|p| p.identity.is_some()).count() < 2
    }
    /// Reserve before native effects. The actual parent snapshot and freeze must
    /// be checked by the sole dispatcher before it calls this method.
    pub fn stage(
        &mut self,
        parent: Identity,
        sequence: u64,
        generation: u64,
    ) -> Result<Identity, i64> {
        #[cfg(native_package_import)]
        self.forker(parent)?;
        #[cfg(not(native_package_import))]
        self.shell(parent)?;
        let previous = *self.peer(parent)?;
        if generation == 0
            || sequence == u64::MAX
            || previous.sequence.checked_add(1) != Some(sequence)
        {
            return Err(-22);
        }
        #[cfg(native_development_desktop)]
        let range = if self.graphical { 3..5 } else { 1..PEERS };
        #[cfg(not(native_development_desktop))]
        let range = 1..PEERS;
        let index = range
            .filter(|i| {
                (!cfg!(native_rescue_tools) || *i == 1)
                    && self.peers[*i].phase == Phase::Empty
                    && self.epochs[*i] < fd_startup::PROCESS_GENERATIONS
            })
            .min_by_key(|i| {
                if cfg!(native_package_query) {
                    self.epochs[*i]
                } else {
                    0
                }
            })
            .ok_or(-28)?;
        let epoch = self.epochs[index] + 1;
        let slot = index as u32 + 1;
        let id = Identity::admitted(
            slot,
            epoch,
            0xb0000000 | u64::from(epoch) << 8 | u64::from(slot + 1),
        )
        .map_err(i64::from)?;
        self.peers[index] = Peer {
            identity: Some(id),
            parent: parent.pid,
            generation,
            phase: Phase::Staged,
            #[cfg(native_package_import)]
            role: previous.role,
            #[cfg(native_package_import)]
            callback_child: previous.role == Role::Find,
            sequence,
            ..Peer::EMPTY
        };
        self.peers[Self::index(parent)?].sequence = sequence;
        self.peers[Self::index(parent)?].phase = Phase::Frozen;
        Ok(id)
    }
    /// A known refusal before child reservation consumes the authenticated fork
    /// request, without erasing generation history or changing any live holder.
    #[cfg(native_development)]
    pub fn refused_fork(&mut self, parent: Identity, sequence: u64) -> Result<(), i64> {
        self.fork_request(parent)?;
        if sequence == u64::MAX || self.peer(parent)?.sequence.checked_add(1) != Some(sequence) {
            return Err(-22);
        }
        self.peers[Self::index(parent)?].sequence = sequence;
        Ok(())
    }
    pub fn copied(&mut self, child: Identity, actual: i64) -> Result<(), i64> {
        let index = Self::index(child)?;
        if self.peer(child)?.phase != Phase::Staged || actual != child.handle as i64 {
            self.poisoned = true;
            return Err(-5);
        }
        self.epochs[index] = child.epoch;
        self.peers[index].phase = Phase::Starting;
        self.admitted = self.admitted.checked_add(1).ok_or(-28)?;
        Ok(())
    }
    /// Only after a known negative native copy, successful exact freeze cancel,
    /// and complete rollback of the freshly acquired endpoint/FILE/pipe debt.
    pub fn cancelled(&mut self, child: Identity, error: i64) -> Result<(), i64> {
        if !(-4095..=-1).contains(&error) || self.peer(child)?.phase != Phase::Staged {
            return Err(-22);
        }
        let parent = self.peer(child)?.parent;
        let index = Self::index(child)?;
        self.peers[index] = Peer::EMPTY;
        let parent = self
            .peers
            .iter_mut()
            .find(|p| p.identity.is_some_and(|id| id.pid == parent))
            .ok_or(-9)?;
        if parent.phase != Phase::Frozen {
            self.poisoned = true;
            return Err(-5);
        }
        parent.phase = Phase::Ready;
        Ok(())
    }
    /// Successful child context-ready and delivered parent fork receipt precede
    /// publication. No descendant may use its copied factory while Starting.
    pub fn ready(&mut self, child: Identity) -> Result<(), i64> {
        if self.peer(child)?.phase != Phase::Starting {
            return Err(-9);
        }
        let parent = self.peer(child)?.parent;
        let p = self
            .peers
            .iter()
            .position(|p| p.identity.is_some_and(|id| id.pid == parent))
            .ok_or(-9)?;
        if self.peers[p].phase != Phase::Frozen {
            return Err(-9);
        }
        self.peers[Self::index(child)?].phase = Phase::Ready;
        self.peers[p].phase = Phase::Ready;
        Ok(())
    }
    pub fn exec_begin(&mut self, identity: Identity, sequence: u64) -> Result<(), i64> {
        #[cfg(not(native_package_import))]
        self.shell(identity)?;
        #[cfg(native_package_import)]
        {
            let peer = self.peer(identity)?;
            if peer.phase != Phase::Ready
                || !(peer.role == Role::Shell || peer.role == Role::Find && peer.callback_child)
            {
                return Err(-13);
            }
        }
        if identity.slot == 1
            || self
                .peers
                .iter()
                .any(|p| p.identity.is_some() && p.parent == identity.pid)
            || sequence == u64::MAX
            || self.peer(identity)?.sequence.checked_add(1) != Some(sequence)
        {
            return Err(-13);
        }
        let peer = &mut self.peers[Self::index(identity)?];
        peer.sequence = sequence;
        peer.phase = Phase::Frozen;
        Ok(())
    }
    /// Actual kernel image receipt and successful publish are required before
    /// retiring Shell authority. Generation is the fresh channel-map epoch.
    pub fn exec_committed(&mut self, identity: Identity, generation: u64) -> Result<(), i64> {
        self.commit_role(identity, generation, Role::Tool)
    }
    #[cfg(native_package_query)]
    pub fn shell_committed(&mut self, identity: Identity, generation: u64) -> Result<(), i64> {
        self.commit_role(identity, generation, Role::Shell)
    }
    #[cfg(native_package_import)]
    pub fn find_committed(&mut self, identity: Identity, generation: u64) -> Result<(), i64> {
        self.commit_role(identity, generation, Role::Find)
    }
    fn commit_role(&mut self, identity: Identity, generation: u64, role: Role) -> Result<(), i64> {
        let before = *self.peer(identity)?;
        if before.phase != Phase::Frozen
            || !(before.role == Role::Shell
                || cfg!(native_package_import) && Self::callback_commit(before, role))
            || before.generation.checked_add(1) != Some(generation)
        {
            return Err(-9);
        }
        let peer = &mut self.peers[Self::index(identity)?];
        peer.role = role;
        #[cfg(native_package_import)]
        {
            peer.callback_child = false;
        }
        peer.generation = generation;
        #[cfg(native_package_query)]
        if role.may_request() {
            // Fresh Zsh or the selected Find provider starts with an empty request counter. The advanced map
            // generation rejects old frames before this new sequence is used.
            peer.sequence = 0;
        }
        peer.phase = Phase::Ready;
        Ok(())
    }
    fn callback_commit(before: Peer, role: Role) -> bool {
        #[cfg(native_package_import)]
        {
            before.role == Role::Find
                && before.callback_child
                && role
                    == if cfg!(all(fs_development_make, not(fs_development_disk))) {
                        Role::Tool
                    } else {
                        Role::Shell
                    }
        }
        #[cfg(not(native_package_import))]
        {
            let _ = (before, role);
            false
        }
    }
    pub fn exec_refused(&mut self, identity: Identity, error: i64) -> Result<(), i64> {
        if !(-4095..=-1).contains(&error) || self.peer(identity)?.phase != Phase::Frozen {
            return Err(-9);
        }
        self.peers[Self::index(identity)?].phase = Phase::Ready;
        Ok(())
    }
    /// Only the exact direct parent may observe/reap a real child status.
    pub fn child(&self, parent: Identity, pid: i32) -> Result<Identity, i64> {
        self.peer(parent)?;
        self.peers
            .iter()
            .filter(|p| p.parent == parent.pid && p.phase != Phase::Empty)
            .filter(|p| {
                p.identity
                    .is_some_and(|id| pid == -1 || id.pid as i32 == pid)
            })
            .min_by_key(|p| p.phase != Phase::Settled)
            .and_then(|p| p.identity)
            .ok_or(-10)
    }
    // A recipe can occupy a lower reused slot than Make. Follow the
    // authenticated parent relation and retire the leaf first on hangup.
    #[cfg(native_development_terminal)]
    pub fn disconnect_next(&self, root: Identity) -> Result<(Identity, Option<Identity>), i64> {
        self.peer(root)?;
        let Some(child) = self.peers[1..]
            .iter()
            .rev()
            .find_map(|p| p.identity.filter(|_| p.parent == root.pid))
        else {
            if self.peers[1..].iter().any(|p| p.identity.is_some()) {
                return Err(-10);
            }
            return Ok((root, None));
        };
        match self.child(child, -1) {
            Ok(recipe) => Ok((recipe, Some(child))),
            Err(-10) => Ok((child, Some(root))),
            Err(code) => Err(code),
        }
    }
    pub fn terminal(&mut self, identity: Identity, actual: (i64, u64, u64)) -> Result<(), i64> {
        let before = *self.peer(identity)?;
        if !matches!(before.phase, Phase::Ready | Phase::Frozen | Phase::Starting)
            || !(actual.2 == 1 || cfg!(native_development_terminal) &&
                (actual.2 == 4 && actual.0 == 3 && before.role == Role::Tool
                 || actual.2 == 3 && actual.0 == 144))
            || !(1..=256).contains(&actual.0)
        {
            self.poisoned = true;
            return Err(-5);
        }
        if self
            .peers
            .iter()
            .any(|p| p.identity.is_some() && p.parent == identity.pid && p.phase != Phase::Empty)
        {
            self.poisoned = true;
            return Err(-16);
        }
        let peer = &mut self.peers[Self::index(identity)?];
        peer.phase = Phase::Terminal;
        peer.status = match actual.2 {
            4 => 2, // SIGINT, not a successful exit with code 2.
            3 => 15, // Supervisor stop on connection loss.
            _ => ((actual.0 - 1) as i32) << 8,
        };
        Ok(())
    }
    pub fn settled(
        &mut self,
        identity: Identity,
        kind: Settlement,
        actual: i64,
    ) -> Result<(), i64> {
        if self.peer(identity)?.phase != Phase::Terminal {
            return Err(-9);
        }
        let bit = 1 << kind as u8;
        let peer = &mut self.peers[Self::index(identity)?];
        if actual != 0 || peer.settled & bit != 0 {
            self.poisoned = true;
            return Err(-5);
        }
        peer.settled |= bit;
        if peer.settled == 15 {
            peer.phase = Phase::Settled;
            if identity.slot != 1 {
                self.reclaimed = self.reclaimed.checked_add(1).ok_or(-28)?;
            }
        }
        Ok(())
    }
    pub fn status(&self, parent: Identity, child: Identity) -> Result<Option<i32>, i64> {
        if self.child(parent, child.pid as i32)? != child {
            return Err(-10);
        }
        let peer = self.peer(child)?;
        Ok((peer.phase == Phase::Settled).then_some(peer.status))
    }
    /// The matching wait receipt must have been fully delivered, after all four
    /// actual settlement observations, before a peer/generation can be reused.
    pub fn reaped(&mut self, parent: Identity, child: Identity) -> Result<i32, i64> {
        let status = self.status(parent, child)?.ok_or(-11)?;
        self.peers[Self::index(child)?] = Peer::EMPTY;
        Ok(status)
    }
    pub fn poison(&mut self) {
        self.poisoned = true;
    }
    pub fn counts(&self) -> Result<(u32, u32), i64> {
        if self.poisoned {
            return Err(-5);
        }
        Ok((self.admitted, self.reclaimed))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn root() -> (Tree, Identity) {
        let id = Identity::admitted(1, 1, 0xb0000102).unwrap();
        let mut tree = Tree::new();
        tree.root(id, 0xd1000101).unwrap();
        (tree, id)
    }
    fn fork(tree: &mut Tree, parent: Identity, sequence: u64) -> Identity {
        let id = tree
            .stage(parent, sequence, 100 + u64::from(sequence as u32))
            .unwrap();
        tree.copied(id, id.handle as i64).unwrap();
        tree.ready(id).unwrap();
        id
    }
    #[cfg(native_development_terminal)]
    #[test]
    fn development_foreground_marker_requires_committed_tool_and_retires_with_generation() {
        let (mut tree, root) = root();
        assert_eq!(tree.foreground_committed(root), Err(-13));
        let child = fork(&mut tree, root, 1);
        assert_eq!(tree.foreground_committed(child), Err(-13));
        tree.exec_begin(child, 2).unwrap();
        tree.exec_committed(child, 102).unwrap();
        tree.foreground_committed(child).unwrap();
        assert!(tree.peer(child).unwrap().foreground);
        tree.terminal(child, (1, 1, 1)).unwrap();
        for kind in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
            Settlement::NativeReclaim,
        ] {
            tree.settled(child, kind, 0).unwrap();
        }
        assert_eq!(tree.reaped(root, child), Ok(0));
        let next = fork(&mut tree, root, 2);
        assert!(!tree.peer(next).unwrap().foreground);
        assert_eq!(tree.foreground_committed(child), Err(-9));
    }
    #[cfg(native_development_terminal)]
    #[test]
    fn development_pipeline_bounds_survive_refused_fork_and_settlement() {
        let (mut t, r) = root();
        assert!(t.foreground_capacity(r));
        let a = fork(&mut t, r, 1);
        assert!(!t.foreground_capacity(a));
        assert!(t.foreground_capacity(r));
        let b = fork(&mut t, r, 2);
        assert!(!t.foreground_capacity(r));
        t.refused_fork(r, 3).unwrap();
        assert_eq!(t.refused_fork(r, 3), Err(-22));
        t.terminal(a, (1, 1, 1)).unwrap();
        for step in [Settlement::Streams, Settlement::Files, Settlement::Endpoints, Settlement::NativeReclaim] {
            t.settled(a, step, 0).unwrap();
        }
        assert!(!t.foreground_capacity(r));
        assert_eq!(t.reaped(r, a), Ok(0));
        assert!(!t.foreground_capacity(a));
        assert!(t.foreground_capacity(r));
        assert_eq!(t.status(r, b), Ok(None));
    }
    #[cfg(native_development_terminal)]
    #[test]
    fn development_foreground_signal_is_waitable_only_after_full_settlement() {
        let (mut t, r) = root();
        let child = fork(&mut t, r, 1);
        t.exec_begin(child, 2).unwrap();
        t.exec_committed(child, 102).unwrap();
        t.terminal(child, (3, 1, 4)).unwrap();
        for step in [Settlement::Streams, Settlement::Files, Settlement::Endpoints, Settlement::NativeReclaim] {
            assert_eq!(t.status(r, child), Ok(None));
            t.settled(child, step, 0).unwrap();
        }
        assert_eq!(t.reaped(r, child), Ok(2));
        assert!(t.status(r, child).is_err());
    }
    #[cfg(not(native_package_query))]
    #[test]
    fn exact_nested_tree_roles_and_direct_parent_wait() {
        let (mut t, r) = root();
        let a = fork(&mut t, r, 1);
        let b = fork(&mut t, a, 2);
        let c = fork(&mut t, b, 3);
        assert_eq!(t.stage(c, 4, 200), Err(-28));
        assert_eq!(t.child(r, b.pid as i32), Err(-10));
        assert_eq!(t.exec_begin(b, 4), Err(-13));
        t.exec_begin(c, 4).unwrap();
        t.exec_committed(c, 104).unwrap();
        assert_eq!(t.shell(c), Err(-13));
        assert_eq!(t.stage(c, 5, 201), Err(-13));
        assert_eq!(t.exec_begin(c, 5), Err(-13));
        t.terminal(c, (1, 1, 1)).unwrap();
        assert_eq!(t.status(b, c), Ok(None));
        for k in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
            Settlement::NativeReclaim,
        ] {
            t.settled(c, k, 0).unwrap();
        }
        assert_eq!(t.reaped(a, c), Err(-10));
        assert_eq!(t.reaped(b, c), Ok(0));
        assert_eq!(t.counts(), Ok((3, 1)));
        let next = fork(&mut t, b, 4);
        assert_eq!(next.slot, 4);
        assert_eq!(next.epoch, 2);
        assert_eq!(t.peer(c), Err(-9));
    }
    #[cfg(native_development)]
    #[test]
    fn exhausted_generation_refusal_consumes_sequence_without_reusing_history() {
        let (mut tree, parent) = root();
        for epoch in &mut tree.epochs[1..] {
            *epoch = fd_startup::PROCESS_GENERATIONS;
        }
        let epochs = tree.epochs;
        assert_eq!(tree.stage(parent, 1, 2), Err(-28));
        assert_eq!(tree.peer(parent).unwrap().sequence, 0);
        tree.refused_fork(parent, 1).unwrap();
        assert_eq!(tree.shell(parent), Ok(()));
        assert_eq!(tree.peer(parent).unwrap().sequence, 1);
        assert_eq!(tree.refused_fork(parent, 1), Err(-22));
        assert_eq!(tree.stage(parent, 2, 3), Err(-28));
        tree.refused_fork(parent, 2).unwrap();
        assert_eq!(tree.epochs, epochs);
        assert_eq!(tree.counts(), Ok((0, 0)));
        assert!((1..PEERS).all(|i| tree.at(i).is_none()));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn development_compiler_reuses_settled_slots_through_generation_96() {
        assert_eq!(fd_startup::PROCESS_GENERATIONS, 96);
        let (mut tree, parent) = root();
        let mut old = None;
        for sequence in 1..=96 * (PEERS as u64 - 1) {
            let child = fork(&mut tree, parent, sequence);
            assert_eq!(child.epoch, (sequence as u32 - 1) / (PEERS as u32 - 1) + 1);
            if let Some(stale) = old {
                assert_eq!(tree.peer(stale), Err(-9));
            }
            // A committed ordinary compiler command must stay serialized.
            tree.exec_begin(child, sequence + 1).unwrap();
            tree.exec_committed(child, sequence + 101).unwrap();
            assert_eq!(tree.stage(parent, sequence + 1, sequence + 1000), Err(-11));
            tree.terminal(child, (1, 1, 1)).unwrap();
            assert_eq!(tree.reaped(parent, child), Err(-11));
            for kind in [Settlement::Streams, Settlement::Files,
                         Settlement::Endpoints, Settlement::NativeReclaim] {
                tree.settled(child, kind, 0).unwrap();
            }
            assert_eq!(tree.reaped(parent, child), Ok(0));
            old = Some(child);
        }
        assert_eq!(tree.counts(), Ok((768, 768)));
        assert_eq!(tree.stage(parent, 769, 1000), Err(-28));
        assert_eq!(tree.epochs[1..], [96; 8]);
    }
    #[test]
    fn staged_and_stale_peers_never_acquire_shell_authority() {
        let (mut t, r) = root();
        let c = t.stage(r, 1, 100).unwrap();
        assert_eq!(t.shell(c), Err(-13));
        assert_eq!(t.shell(r), Err(-13));
        t.cancelled(c, -28).unwrap();
        assert_eq!(t.shell(r), Ok(()));
        assert_eq!(t.peer(c), Err(-9));
        let c = fork(&mut t, r, 2);
        let old = Identity::admitted(c.slot, c.epoch + 1, c.handle + 256).unwrap();
        assert_eq!(t.peer(old), Err(-9));
    }
    #[cfg(all(native_package_import, fs_development_make, not(fs_development_disk)))]
    #[test]
    fn development_make_reaps_one_direct_tool_before_another_recipe() {
        let (mut tree, root) = root();
        let make = fork(&mut tree, root, 1);
        tree.exec_begin(make, 2).unwrap();
        tree.find_committed(make, 102).unwrap();
        assert_eq!(tree.forker(root), Err(-11));
        assert_eq!(tree.shell(make), Err(-13));
        assert_eq!(tree.exec_begin(make, 1), Err(-13));
        let recipe = fork(&mut tree, make, 1);
        assert_eq!(tree.forker(make), Err(-11));
        #[cfg(native_development_terminal)]
        assert_eq!(tree.disconnect_next(root), Ok((recipe, Some(make))));
        assert_eq!(tree.forker(recipe), Err(-13));
        assert_eq!(tree.stage(recipe, 2, 102), Err(-13));
        tree.exec_begin(recipe, 2).unwrap();
        assert_eq!(tree.shell_committed(recipe, 102), Err(-9));
        assert_eq!(tree.find_committed(recipe, 102), Err(-9));
        tree.exec_committed(recipe, 102).unwrap();
        assert_eq!(tree.forker(recipe), Err(-13));
        assert_eq!(tree.child(root, recipe.pid as i32), Err(-10));
        tree.terminal(recipe, (8, 0, 1)).unwrap();
        assert_eq!(tree.status(make, recipe), Ok(None));
        for kind in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
            Settlement::NativeReclaim,
        ] {
            tree.settled(recipe, kind, 0).unwrap();
        }
        assert_eq!(tree.forker(make), Err(-11));
        assert_eq!(tree.reaped(root, recipe), Err(-10));
        assert_eq!(tree.reaped(make, recipe), Ok(7 << 8));
        #[cfg(native_development_terminal)]
        assert_eq!(tree.disconnect_next(root), Ok((make, Some(root))));
        assert_eq!(tree.peer(recipe), Err(-9));
        let next = fork(&mut tree, make, 2);
        assert_ne!(next.pid, recipe.pid);
        assert_eq!(tree.peer(next).unwrap().role, Role::Find);
    }
    #[cfg(all(native_package_import, fs_development_make, not(fs_development_disk)))]
    #[test]
    fn development_make_refused_exec_keeps_the_copy_scoped_to_one_tool() {
        let (mut tree, root) = root();
        let make = fork(&mut tree, root, 1);
        tree.exec_begin(make, 2).unwrap();
        tree.find_committed(make, 102).unwrap();
        let recipe = fork(&mut tree, make, 1);
        tree.exec_begin(recipe, 2).unwrap();
        let before = *tree.peer(recipe).unwrap();
        tree.exec_refused(recipe, -13).unwrap();
        let mut expected = before;
        expected.phase = Phase::Ready;
        assert_eq!(*tree.peer(recipe).unwrap(), expected);
        assert_eq!(tree.stage(recipe, 3, 103), Err(-13));
        assert_eq!(tree.shell(recipe), Err(-13));
        assert_eq!(tree.exec_begin(recipe, 2), Err(-13));
        tree.exec_begin(recipe, 3).unwrap();
        assert_eq!(tree.exec_committed(recipe, 101), Err(-9));
        assert_eq!(tree.shell_committed(recipe, 102), Err(-9));
        tree.exec_committed(recipe, 102).unwrap();
        assert_eq!(tree.peer(recipe).unwrap().role, Role::Tool);
    }
    #[test]
    fn root_with_descendants_and_unknown_cleanup_poison_instead_of_reusing() {
        let (mut t, r) = root();
        let c = fork(&mut t, r, 1);
        assert_eq!(t.terminal(r, (1, 1, 1)), Err(-16));
        assert_eq!(t.counts(), Err(-5));
        let (mut t, r) = root();
        let c2 = fork(&mut t, r, 1);
        t.terminal(c2, (2, 1, 1)).unwrap();
        assert_eq!(t.settled(c2, Settlement::NativeReclaim, -5), Err(-5));
        assert_eq!(t.shell(r), Err(-5));
        let _ = c;
    }
}
