// SPDX-License-Identifier: BSD-2-Clause
//! Monotonic phase bounds. An empty active session has no elapsed-time limit.
const SECOND: u64 = 1_000_000_000;
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Phase { Starting, Active, Stopping }
pub struct Lifecycle {
    pub phase: Phase,
    last: u64,
    phase_end: Option<u64>,
    request_end: Option<u64>,
}
impl Lifecycle {
    pub const fn new() -> Self {
        Self { phase: Phase::Starting, last: 0, phase_end: None, request_end: None }
    }
    fn observe(&mut self, now: u64) -> Result<(), i64> {
        if now < self.last { return Err(-5); }
        self.last = now;
        Ok(())
    }
    pub fn start(&mut self, now: u64) -> Result<(), i64> {
        self.observe(now)?;
        self.phase = Phase::Starting;
        self.phase_end = Some(now.checked_add(120 * SECOND).ok_or(-75)?);
        self.request_end = None;
        Ok(())
    }
    pub fn check(&mut self, now: u64) -> Result<(), i64> {
        self.observe(now)?;
        if self.phase_end.is_some_and(|end| now >= end)
            || self.request_end.is_some_and(|end| now >= end) { return Err(-110); }
        Ok(())
    }
    /// Returns true exactly when a fresh request is armed. A drip never renews it.
    pub fn request(&mut self, now: u64) -> Result<bool, i64> {
        self.check(now)?;
        if self.request_end.is_some() { return Ok(false); }
        self.request_end = Some(now.checked_add(60 * SECOND).ok_or(-75)?);
        Ok(true)
    }
    pub fn complete(&mut self, now: u64) -> Result<(), i64> {
        self.check(now)?;
        self.request_end = None;
        Ok(())
    }
    pub fn active(&mut self, now: u64) -> Result<(), i64> {
        self.check(now)?;
        if self.phase != Phase::Starting || self.pending() { return Err(-16); }
        self.phase = Phase::Active;
        self.phase_end = None;
        Ok(())
    }
    pub fn stop(&mut self, now: u64) -> Result<(), i64> {
        self.observe(now)?;
        self.phase = Phase::Stopping;
        self.phase_end = Some(now.checked_add(30 * SECOND).ok_or(-75)?);
        self.request_end = None;
        Ok(())
    }
    pub fn pending(&self) -> bool { self.request_end.is_some() }
    pub fn charged(&self) -> bool { self.phase != Phase::Active || self.request_end.is_some() }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn idle_has_no_lifetime_deadline_but_partial_frames_do() {
        let mut life = Lifecycle::new();
        life.start(1).unwrap();
        life.active(2).unwrap();
        assert!(!life.charged());
        let now = 24 * 60 * 60 * SECOND;
        life.check(now).unwrap();
        assert!(life.request(now).unwrap());
        assert!(life.charged());
        assert!(!life.request(now + 59 * SECOND).unwrap());
        assert_eq!(life.check(now + 60 * SECOND), Err(-110));
    }
    #[test]
    fn startup_stop_clock_and_overflow_fail_closed() {
        let mut life = Lifecycle::new();
        life.start(1).unwrap();
        assert_eq!(life.active(120 * SECOND + 1), Err(-110));
        life.stop(120 * SECOND + 1).unwrap();
        assert_eq!(life.check(150 * SECOND + 1), Err(-110));
        assert_eq!(life.start(0), Err(-5));
        assert_eq!(Lifecycle::new().start(u64::MAX), Err(-75));
    }
    #[test]
    fn readiness_does_not_clear_an_incomplete_request() {
        let mut life = Lifecycle::new();
        life.start(0).unwrap();
        life.request(1).unwrap();
        assert_eq!(life.active(2), Err(-16));
        assert!(life.pending());
        assert_eq!(life.check(60 * SECOND + 1), Err(-110));
    }
    #[test]
    fn validated_completions_rearm_without_resetting_monotonic_history() {
        let mut life = Lifecycle::new();
        life.start(0).unwrap();
        life.active(0).unwrap();
        for i in 0..10_000 {
            assert!(life.request(i * SECOND).unwrap());
            life.complete(i * SECOND).unwrap();
            assert!(!life.charged());
        }
        assert_eq!(life.request(1), Err(-5));
    }
}
