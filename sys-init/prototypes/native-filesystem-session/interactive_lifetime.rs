// SPDX-License-Identifier: BSD-2-Clause
//! Sys-init's elapsed phase bounds. Times are granted monotonic nanoseconds.
const SECOND: u64 = 1_000_000_000;
pub struct Clock {
    now: u64,
    deadline: u64,
    started: bool,
}
impl Clock {
    pub const fn new() -> Self { Self { now: 0, deadline: 0, started: false } }
    #[inline(never)]
    pub fn observe(&mut self, value: i64) -> Result<(), i64> {
        let now = u64::try_from(value).map_err(|_| -5)?;
        if self.started && now < self.now { return Err(-5); }
        if !self.started {
            self.deadline = now.checked_add(180 * SECOND).ok_or(-28)?;
            self.started = true;
        }
        self.now = now;
        if self.deadline != 0 && now >= self.deadline { return Err(-110); }
        Ok(())
    }
    pub fn deadline(&self) -> u64 { self.deadline }
    pub fn constrain(&mut self, deadline: u64) {
        if deadline != 0 { self.deadline = if self.deadline == 0 { deadline } else { self.deadline.min(deadline) }; }
    }
    pub fn now(&self) -> u64 { self.now }
    pub fn active(&mut self) { self.deadline = 0; }
    #[inline(never)]
    pub fn operation(&mut self) -> Result<u64, i64> {
        if !self.started { return Err(-5); }
        let previous = self.deadline;
        let deadline = self.now.checked_add(60 * SECOND).ok_or(-28)?;
        self.deadline = if previous == 0 { deadline } else { previous.min(deadline) };
        Ok(previous)
    }
    pub fn restore(&mut self, deadline: u64) { self.deadline = deadline; }
    pub fn stop(&mut self, timestamp: u64) -> Result<(), i64> {
        if timestamp == 0 || timestamp > self.now { return Err(-5); }
        let deadline = timestamp.checked_add(30 * SECOND).ok_or(-28)?;
        self.constrain(deadline);
        Ok(())
    }
    pub fn export(&mut self) -> Result<(), i64> {
        self.deadline = self.now.checked_add(60 * SECOND).ok_or(-28)?;
        Ok(())
    }
    pub fn replenish(&self, failed: i64) -> Result<(), i64> {
        if failed != 0 { return Err(failed); }
        if self.deadline != 0 { return Err(-5); }
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn lifecycle_idle_is_unbounded_but_startup_export_and_operations_expire() {
        let mut clock = Clock::new();
        clock.observe(9 * SECOND as i64).unwrap();
        assert_eq!(clock.observe(189 * SECOND as i64), Err(-110));
        clock.active();
        clock.observe(10_000 * SECOND as i64).unwrap();
        let prior = clock.operation().unwrap();
        clock.observe(10_059 * SECOND as i64).unwrap();
        let nested = clock.operation().unwrap();
        assert_eq!(clock.observe(10_060 * SECOND as i64), Err(-110));
        clock.restore(nested);
        clock.restore(prior);
        clock.replenish(0).unwrap();
        assert_eq!(clock.stop(0), Err(-5));
        assert_eq!(clock.stop(clock.now() + 1), Err(-5));
        clock.stop(clock.now()).unwrap();
        assert_eq!(clock.observe(10_090 * SECOND as i64), Err(-110));
        clock.active();
        clock.export().unwrap();
        assert_eq!(clock.replenish(0), Err(-5));
        assert_eq!(clock.observe(10_150 * SECOND as i64), Err(-110));
    }
    #[test]
    fn lifecycle_never_refunds_failure_or_accepts_a_backward_clock() {
        let mut clock = Clock::new();
        assert_eq!(clock.operation(), Err(-5));
        assert_eq!(clock.observe(-1), Err(-5));
        clock.observe(42).unwrap();
        clock.active();
        assert_eq!(clock.replenish(-32), Err(-32));
        assert_eq!(clock.observe(41), Err(-5));
        for n in 1..=10_000 { clock.observe(42 + n).unwrap(); clock.replenish(0).unwrap(); }
    }
}
