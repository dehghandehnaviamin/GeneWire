//! The `genewire.Cancellation` semantics: one-way cancellation with a
//! serialized irreversible publication boundary (J8, J11).

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Mutex, MutexGuard};

type Callback = Box<dyn Fn() + Send + Sync>;

#[derive(Default)]
pub struct Cancellation {
    cancelled: AtomicBool,
    next: AtomicU64,
    callbacks: Mutex<Vec<(u64, Callback)>>,
}

pub struct Cancelled;

impl Cancellation {
    pub fn new() -> Self {
        Self::default()
    }

    fn lock(&self) -> MutexGuard<'_, Vec<(u64, Callback)>> {
        self.callbacks.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn is_cancelled(&self) -> bool {
        self.cancelled.load(Ordering::SeqCst)
    }

    /// Callbacks run after the lock is released, so native cancellation is
    /// never called while the publication lock is held.
    pub fn cancel(&self) {
        let callbacks = {
            let mut guard = self.lock();
            if self.is_cancelled() {
                return;
            }
            self.cancelled.store(true, Ordering::SeqCst);
            std::mem::take(&mut *guard)
        };
        for (_, callback) in callbacks {
            callback();
        }
    }

    pub fn check(&self) -> Result<(), Cancelled> {
        if self.is_cancelled() {
            Err(Cancelled)
        } else {
            Ok(())
        }
    }

    /// Run `callback` on cancellation (now, if already cancelled); returns
    /// the key for `unsubscribe`.
    pub fn subscribe(&self, callback: Callback) -> u64 {
        let key = self.next.fetch_add(1, Ordering::Relaxed);
        let mut guard = self.lock();
        if self.is_cancelled() {
            drop(guard);
            callback();
        } else {
            guard.push((key, callback));
        }
        key
    }

    pub fn unsubscribe(&self, key: u64) {
        self.lock().retain(|(k, _)| *k != key);
    }

    /// Run `action` under the publication lock unless already cancelled. A
    /// cancellation that arrives during `action` waits and does not undo it.
    pub fn commit<T>(&self, action: impl FnOnce() -> T) -> Result<T, Cancelled> {
        let _guard = self.lock();
        self.check()?;
        Ok(action())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use std::sync::atomic::AtomicUsize;

    #[test]
    fn cancel_runs_callbacks_once_and_blocks_commit() {
        let token = Cancellation::new();
        let calls = Arc::new(AtomicUsize::new(0));
        let counter = calls.clone();
        let key = token.subscribe(Box::new(move || {
            counter.fetch_add(1, Ordering::SeqCst);
        }));
        let removed = token.subscribe(Box::new(|| panic!("unsubscribed")));
        token.unsubscribe(removed);
        assert!(token.commit(|| 1).is_ok());
        token.cancel();
        token.cancel();
        token.unsubscribe(key);
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        assert!(token.commit(|| 1).is_err());
        let late = Arc::new(AtomicUsize::new(0));
        let counter = late.clone();
        token.subscribe(Box::new(move || {
            counter.fetch_add(1, Ordering::SeqCst);
        }));
        assert_eq!(late.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn cancellation_during_commit_waits_and_keeps_the_action() {
        let token = Arc::new(Cancellation::new());
        let other = token.clone();
        let result = token.commit(|| {
            let waiter = std::thread::spawn(move || other.cancel());
            std::thread::sleep(std::time::Duration::from_millis(20));
            assert!(!waiter.is_finished());
            waiter
        });
        let waiter = result.ok().expect("committed");
        waiter.join().unwrap();
        assert!(token.is_cancelled());
    }
}
