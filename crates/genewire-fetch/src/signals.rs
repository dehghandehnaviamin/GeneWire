//! J8: SIGINT/SIGTERM request cooperative cancellation of one token.
//!
//! The main thread blocks both signals as the process's first action, so
//! every later thread inherits the block. One dedicated thread unblocks them
//! for itself only; the handler writes the number to a non-blocking pipe and
//! the thread, not signal context, records the first signal and cancels the
//! token. A signal received before the thread starts stays pending: Linux
//! delivers it to the thread when it unblocks, and on macOS, where it stays
//! pending on the main thread, the main thread takes it with sigwait once the
//! thread is ready (P4). Either way it is recorded before admission.

use std::io::{ErrorKind, Read};
use std::os::fd::AsRawFd;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::JoinHandle;
use std::time::Duration;

use crate::sys;
use crate::token::Cancellation;

/// The signal machinery must stop within this bound (Python's join(1)).
const STOP_BOUND: Duration = Duration::from_secs(1);
const TICK_MS: libc::c_int = 10;

#[derive(Default)]
struct State {
    stop: AtomicBool,
    first: AtomicI32,
    /// (ready, done)
    flags: Mutex<(bool, bool)>,
    changed: Condvar,
}

impl State {
    fn set(&self, ready: bool, done: bool) {
        let mut flags = self.flags.lock().unwrap_or_else(|e| e.into_inner());
        flags.0 |= ready;
        flags.1 |= done;
        self.changed.notify_all();
    }
}

pub struct Signals {
    state: Arc<State>,
    thread: Option<JoinHandle<()>>,
    /// Kept open until the thread is joined; leaked if it is not.
    writer: Option<std::io::PipeWriter>,
    /// The dispositions in force before the handlers were installed.
    saved: Option<sys::SavedActions>,
    /// The outcome of the first stop, so a later drop does nothing.
    stopped: Option<bool>,
}

fn drain(reader: &mut std::io::PipeReader, state: &State, token: &Cancellation) {
    let mut buffer = [0u8; 64];
    loop {
        match reader.read(&mut buffer) {
            Ok(0) => return,
            Ok(count) => {
                for number in &buffer[..count] {
                    let number = i32::from(*number);
                    if sys::JOB_SIGNALS.contains(&number) {
                        // The first signal is recorded; later ones are
                        // ignored, with no forced kill on a second one.
                        if state
                            .first
                            .compare_exchange(0, number, Ordering::SeqCst, Ordering::SeqCst)
                            .is_ok()
                        {
                            token.cancel();
                        }
                    }
                }
            }
            Err(error) if error.kind() == ErrorKind::Interrupted => {}
            Err(_) => return,
        }
    }
}

impl Signals {
    pub fn start(token: Arc<Cancellation>) -> std::io::Result<Signals> {
        let (mut reader, writer) = std::io::pipe()?;
        sys::set_nonblocking(&reader)?;
        sys::set_nonblocking(&writer)?;
        let saved = sys::install_signal_handlers(writer.as_raw_fd())?;
        let state = Arc::new(State::default());
        let shared = state.clone();
        let main_token = token.clone();
        let thread = std::thread::Builder::new()
            .name("genewire-signal".into())
            .spawn(move || {
                // Pending signals are delivered to this thread right here.
                let unblocked = sys::unblock_job_signals().is_ok();
                drain(&mut reader, &shared, &token);
                shared.set(true, false);
                #[cfg(feature = "fault-injection")]
                let stall = crate::fault::signal_stall();
                while unblocked && !shared.stop.load(Ordering::SeqCst) {
                    let mut fds = [libc::pollfd {
                        fd: reader.as_raw_fd(),
                        events: libc::POLLIN,
                        revents: 0,
                    }];
                    let _ = sys::poll(&mut fds, TICK_MS);
                    drain(&mut reader, &shared, &token);
                }
                let _ = sys::block_job_signals();
                drain(&mut reader, &shared, &token);
                #[cfg(feature = "fault-injection")]
                if stall {
                    std::thread::sleep(STOP_BOUND * 2);
                }
                shared.set(false, true);
            });
        let thread = match thread {
            Ok(thread) => thread,
            Err(error) => {
                sys::restore_signal_handlers(&saved);
                sys::detach_signal_pipe();
                return Err(error);
            }
        };
        // Wait until pending signals were handled, so a signal sent before
        // the client exists deterministically cancels before admission.
        {
            let mut flags = state.flags.lock().unwrap_or_else(|e| e.into_inner());
            while !flags.0 && !flags.1 {
                flags = state.changed.wait(flags).unwrap_or_else(|e| e.into_inner());
            }
        }
        // A signal left pending on this (main) thread is taken here: macOS
        // does not move it to the thread that unblocks it (P4).
        for number in sys::take_pending_job_signals() {
            if state
                .first
                .compare_exchange(0, number, Ordering::SeqCst, Ordering::SeqCst)
                .is_ok()
            {
                main_token.cancel();
            }
        }
        Ok(Signals {
            state,
            thread: Some(thread),
            writer: Some(writer),
            saved: Some(saved),
            stopped: None,
        })
    }

    /// The first received signal number, if any.
    pub fn first(&self) -> Option<i32> {
        match self.state.first.load(Ordering::SeqCst) {
            0 => None,
            number => Some(number),
        }
    }

    /// Stop the machinery and restore the previous dispositions; true when
    /// it stopped within the bound (`signal_cleanup_complete`).
    pub fn stop(mut self) -> bool {
        self.halt()
    }

    fn halt(&mut self) -> bool {
        if let Some(done) = self.stopped {
            return done;
        }
        self.state.stop.store(true, Ordering::SeqCst);
        let done = {
            let flags = self.state.flags.lock().unwrap_or_else(|e| e.into_inner());
            let (flags, _) = self
                .state
                .changed
                .wait_timeout_while(flags, STOP_BOUND, |flags| !flags.1)
                .unwrap_or_else(|e| e.into_inner());
            flags.1
        };
        if done {
            if let Some(thread) = self.thread.take() {
                let _ = thread.join();
            }
            sys::detach_signal_pipe();
            drop(self.writer.take());
        } else {
            // A handler already running may still write: keep the pipe open.
            std::mem::forget(self.writer.take());
        }
        // Python's signal context puts the previous handlers back on exit.
        if let Some(saved) = self.saved.take() {
            sys::restore_signal_handlers(&saved);
        }
        self.stopped = Some(done);
        done
    }
}

impl Drop for Signals {
    /// An unwinding panic still stops the thread, closes or keeps the pipe
    /// consistently with `WAKE_FD`, and restores the dispositions.
    fn drop(&mut self) {
        self.halt();
    }
}
