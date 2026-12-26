// SPDX-License-Identifier: BSD-2-Clause
extern crate std;
use super::*;
use filesystem_service::{Message, put};
use std::{boxed::Box, collections::VecDeque};
struct Wire(VecDeque<Message>);
impl Channel for Wire {
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        *out = self.0.pop_front().ok_or(-5)?;
        Ok(())
    }
    fn send(&mut self, _: &Message) -> Result<(), i64> {
        panic!("unexpected disk request")
    }
    fn close(&mut self) -> [i64; 2] {
        [0; 2]
    }
}
fn binding(slot: u8) -> Binding {
    Binding {
        slot,
        process_generation: 1,
        handle: 0xb0000100 | u64::from(slot + 1),
        map_generation: u64::from(slot),
    }
}
#[test]
fn graphical_shells_start_empty_and_settle_independently() {
    let mut queue = VecDeque::new();
    for token in [1, 2] {
        let mut raw = [0; 64];
        raw[..8].copy_from_slice(filesystem_service::MAGIC);
        for (at, value) in [(2, 1), (3, token), (4, 1), (5, 2)] {
            put(&mut raw, at, value);
        }
        queue.push_back(raw);
    }
    let payload = Payload {
        image: &[],
        installed: &[],
        wc_image: &[],
        wc_installed: &[],
        tools_image: &[],
        tools_installed: &[],
    };
    let mut slot = Box::new(MaybeUninit::<Files<Wire>>::uninit());
    Files::connect_in_place(&mut slot, Wire(queue), 1, payload).unwrap();
    // SAFETY: connect_in_place initialized every field in the final allocation.
    let mut files = unsafe { slot.assume_init() };
    files.descriptions.source.ready = true;
    files.admit_root(binding(1)).unwrap();
    files.cwd[0] = 9;
    files.admit_graphical_shell(binding(2)).unwrap();
    files.admit_graphical_shell(binding(3)).unwrap();
    assert_eq!(files.cwd[1], source::PM);
    assert_eq!(files.cwd[2], source::PM);
    for view in [1, 2] {
        assert_eq!(files.descriptions.file_view_in(view), Ok((0, 0)));
    }
    assert_eq!(files.fork_allowed(binding(2)), Ok(()));
    files.inherit(binding(2), binding(4)).unwrap();
    files.inherit(binding(3), binding(5)).unwrap();
    assert_eq!(files.fork_allowed(binding(3)), Err(Error::Remote(-11)));
    files.settle(binding(4)).unwrap();
    assert_eq!(files.fork_allowed(binding(3)), Ok(()));
    files.cwd[1] = 8;
    assert_eq!(files.cwd[2], source::PM);
    files.settle(binding(2)).unwrap();
    assert!(files.view(binding(3)).is_ok());
    assert!(files.admit_graphical_shell(binding(1)).is_err());
    assert!(files.admit_graphical_shell(binding(4)).is_err());
    assert!(files.admit_graphical_shell(binding(3)).is_err());
}
