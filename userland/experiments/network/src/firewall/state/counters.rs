// SPDX-License-Identifier: BSD-2-Clause
//! Rule totals belong to the current revision. Reasons span this service lifetime.
use super::{MAX_RULES, Rule};

#[derive(Clone, Copy)]
#[repr(usize)]
pub(crate) enum Reason {
    Denied,
    DefaultDeny,
    Pressure,
    Expired,
    Malformed,
    Committed,
    Rejected,
    Revoked,
    Disconnected,
}

#[derive(Default)]
pub(crate) struct Counters {
    pub rules: [(u32, u64); MAX_RULES],
    pub reasons: [u64; Reason::Disconnected as usize + 1],
}

impl Counters {
    pub fn new_revision(&mut self) {
        self.rules.fill((0, 0));
    }

    pub fn count(&mut self, reason: Reason) {
        let n = &mut self.reasons[reason as usize];
        *n = n.saturating_add(1);
    }

    pub(super) fn hit(&mut self, rules: &[Rule], id: u16, bytes: usize) {
        if let Some(i) = rules.iter().position(|rule| rule.id == id) {
            let (hits, total) = &mut self.rules[i];
            *hits = hits.saturating_add(1);
            *total = total.saturating_add(bytes as u64);
        }
    }

    pub(super) fn deny(&mut self, rules: &[Rule], id: Option<u16>) {
        if let Some(id) = id {
            self.hit(rules, id, 0);
        } else {
            self.count(Reason::DefaultDeny);
        }
    }
}
