//! Every `unsafe` block of `genewire-fetch` lives in this module (RFC 0009
//! "unsafe inventory"). Each wraps one libc call that has no safe std
//! equivalent, and each carries its own `SAFETY` comment.

use std::ffi::CString;
use std::io;
use std::os::fd::{AsRawFd, IntoRawFd, OwnedFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::Command;
use std::sync::atomic::{AtomicI32, Ordering};

use libc::c_int;

/// The two signals that request cooperative cancellation (J8).
pub const JOB_SIGNALS: [c_int; 2] = [libc::SIGINT, libc::SIGTERM];

fn job_signal_mask(how: c_int) -> io::Result<()> {
    // SAFETY: `set` is a local `sigset_t`; sigemptyset initializes it before
    // sigaddset and pthread_sigmask read it. pthread_sigmask only changes the
    // calling thread's mask and writes nothing because `oldset` is null.
    let status = unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        for number in JOB_SIGNALS {
            libc::sigaddset(&mut set, number);
        }
        libc::pthread_sigmask(how, &set, std::ptr::null_mut())
    };
    match status {
        0 => Ok(()),
        code => Err(io::Error::from_raw_os_error(code)),
    }
}

/// Block SIGINT and SIGTERM in the calling thread. Called as the process's
/// first action, so every later thread (signal, pump, runtime) inherits it.
pub fn block_job_signals() -> io::Result<()> {
    job_signal_mask(libc::SIG_BLOCK)
}

/// Unblock SIGINT and SIGTERM in the calling (signal) thread only.
pub fn unblock_job_signals() -> io::Result<()> {
    job_signal_mask(libc::SIG_UNBLOCK)
}

/// The write end of the signal wake-up pipe, read by the handler.
static WAKE_FD: AtomicI32 = AtomicI32::new(-1);

#[cfg(target_vendor = "apple")]
fn errno_location() -> *mut c_int {
    // SAFETY: __error has no preconditions; it returns the calling thread's
    // errno slot.
    unsafe { libc::__error() }
}

#[cfg(not(target_vendor = "apple"))]
fn errno_location() -> *mut c_int {
    // SAFETY: __errno_location has no preconditions; it returns the calling
    // thread's errno slot.
    unsafe { libc::__errno_location() }
}

extern "C" fn on_signal(number: c_int) {
    // Signal context: one async-signal-safe write of the signal number and
    // nothing else. No lock, no allocation, no token or native call (J8).
    let fd = WAKE_FD.load(Ordering::Relaxed);
    if fd < 0 {
        return;
    }
    let byte = number as u8;
    let slot = errno_location();
    // SAFETY: `slot` is this thread's errno, valid for the thread's lifetime;
    // it is saved and restored around write so the interrupted code never
    // observes a changed errno. write reads one byte from a live local and
    // `fd` is the non-blocking pipe end kept open while the handler is
    // installed; a failed write (full pipe) is ignored.
    unsafe {
        let saved = *slot;
        libc::write(fd, (&byte as *const u8).cast(), 1);
        *slot = saved;
    }
}

/// Route SIGINT and SIGTERM to `on_signal`, which writes the number to `fd`.
/// The signals stay blocked everywhere except the dedicated signal thread.
pub fn install_signal_handlers(fd: RawFd) -> io::Result<()> {
    WAKE_FD.store(fd, Ordering::Relaxed);
    for number in JOB_SIGNALS {
        // SAFETY: `action` is a zeroed local `sigaction` whose handler, mask
        // (initialized by sigemptyset before sigaddset) and flags are set
        // before sigaction reads it; `oldact` is null. `on_signal` is an
        // `extern "C" fn(c_int)` that only performs async-signal-safe
        // operations. Both job signals are masked while either handler runs,
        // so a second signal cannot overtake the first one's write (F29).
        let status = unsafe {
            let mut action: libc::sigaction = std::mem::zeroed();
            action.sa_sigaction = on_signal as extern "C" fn(c_int) as libc::sighandler_t;
            libc::sigemptyset(&mut action.sa_mask);
            for masked in JOB_SIGNALS {
                libc::sigaddset(&mut action.sa_mask, masked);
            }
            action.sa_flags = 0;
            libc::sigaction(number, &action, std::ptr::null_mut())
        };
        if status != 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

/// Consume the job signals still pending for the calling thread and return
/// them in signal-number order.
///
/// On macOS a process-directed signal that arrived while every thread blocked
/// it (before exec, or before the signal thread unblocked) stays pending on
/// the main thread instead of moving to the thread that later unblocks it.
/// The main thread therefore takes those signals itself once the signal
/// thread is ready (P4). On Linux the signal thread has already taken them
/// and this returns nothing.
pub fn take_pending_job_signals() -> Vec<c_int> {
    let mut taken = Vec::new();
    // SAFETY: `pending` is a local `sigset_t` that sigemptyset initializes
    // before sigpending fills it; sigismember only reads it.
    let pending = unsafe {
        let mut pending: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut pending);
        if libc::sigpending(&mut pending) != 0 {
            return taken;
        }
        pending
    };
    for number in JOB_SIGNALS {
        // SAFETY: `pending` is initialized above; `one` is a local
        // `sigset_t` initialized by sigemptyset before sigaddset and
        // sigwait read it, and `received` is a live local. sigwait returns
        // at once because `number` is pending and blocked in this thread; it
        // removes the signal without running the handler.
        let received = unsafe {
            if libc::sigismember(&pending, number) != 1 {
                continue;
            }
            let mut one: libc::sigset_t = std::mem::zeroed();
            libc::sigemptyset(&mut one);
            libc::sigaddset(&mut one, number);
            let mut received: c_int = 0;
            if libc::sigwait(&one, &mut received) != 0 {
                continue;
            }
            received
        };
        taken.push(received);
    }
    taken
}

/// Stop the handler from writing (the pipe is about to close).
pub fn detach_signal_pipe() {
    WAKE_FD.store(-1, Ordering::Relaxed);
}

fn fcntl_flags(fd: RawFd, get: c_int, set: c_int, add: c_int) -> io::Result<()> {
    // SAFETY: fcntl with F_GETFL/F_GETFD and F_SETFL/F_SETFD reads and writes
    // only descriptor flags; an invalid descriptor fails with EBADF.
    let status = unsafe {
        let flags = libc::fcntl(fd, get);
        if flags < 0 {
            flags
        } else {
            libc::fcntl(fd, set, flags | add)
        }
    };
    if status < 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

/// O_NONBLOCK on a descriptor this process owns.
pub fn set_nonblocking(fd: &impl AsRawFd) -> io::Result<()> {
    fcntl_flags(
        fd.as_raw_fd(),
        libc::F_GETFL,
        libc::F_SETFL,
        libc::O_NONBLOCK,
    )
}

/// Mark every descriptor above 2 that this process inherited close-on-exec,
/// before any thread exists. Every descriptor opened later by std, tokio or
/// the transport is close-on-exec already, so the decoder inherits only its
/// three pipes (J9, Python's `close_fds=True`).
pub fn close_inherited_descriptors_on_exec() {
    let listed: Vec<RawFd> = match std::fs::read_dir("/dev/fd") {
        Ok(entries) => entries
            .filter_map(|entry| entry.ok()?.file_name().to_str()?.parse().ok())
            .collect(),
        // Without /dev/fd, cover the conventional range.
        Err(_) => (3..1024).collect(),
    };
    for fd in listed.into_iter().filter(|fd| *fd > 2) {
        // The directory's own descriptor is closed by now (EBADF, ignored).
        let _ = fcntl_flags(fd, libc::F_GETFD, libc::F_SETFD, libc::FD_CLOEXEC);
    }
}

/// poll(2) over `fds`; an interrupted call reports no ready descriptor.
pub fn poll(fds: &mut [libc::pollfd], timeout_ms: c_int) -> io::Result<usize> {
    // SAFETY: `fds` is a live, exclusively borrowed slice of initialized
    // pollfd values and its length is passed as nfds; poll writes only their
    // `revents` fields.
    let status = unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as libc::nfds_t, timeout_ms) };
    if status < 0 {
        let error = io::Error::last_os_error();
        if error.kind() == io::ErrorKind::Interrupted {
            return Ok(0);
        }
        return Err(error);
    }
    Ok(status as usize)
}

/// killpg(2): signal the decoder's whole session group.
pub fn killpg(group: u32, number: c_int) -> io::Result<()> {
    let group =
        libc::pid_t::try_from(group).map_err(|_| io::Error::from_raw_os_error(libc::ESRCH))?;
    // SAFETY: killpg takes plain integers and has no memory effects.
    if unsafe { libc::killpg(group, number) } == 0 {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

/// `os.access(path, os.X_OK)`.
pub fn executable(path: &Path) -> bool {
    let Ok(path) = CString::new(path.as_os_str().as_bytes()) else {
        return false;
    };
    // SAFETY: `path` is a NUL-terminated string that outlives the call;
    // access only reads it.
    unsafe { libc::access(path.as_ptr(), libc::X_OK) == 0 }
}

/// The effective user id (Python's `os.geteuid()`).
pub fn effective_uid() -> u32 {
    // SAFETY: geteuid has no preconditions and cannot fail.
    unsafe { libc::geteuid() }
}

/// Start the decoder in a new session (`start_new_session=True`) with an
/// empty signal mask, in the child between fork and exec. The inherited
/// SIGINT/SIGTERM block must not reach the decoder, or it would ignore the
/// supervisor's TERM (J8). Caught signals revert to their default action at
/// exec, and std restores SIGPIPE's default on this path.
pub fn new_session(command: &mut Command) {
    // SAFETY: the closure runs in the forked child before exec. It uses only
    // a local `sigset_t` (initialized by sigemptyset before sigprocmask reads
    // it) and the async-signal-safe calls sigemptyset, sigprocmask and
    // setsid; it touches no parent memory.
    unsafe {
        command.pre_exec(|| {
            let mut empty: libc::sigset_t = std::mem::zeroed();
            libc::sigemptyset(&mut empty);
            if libc::sigprocmask(libc::SIG_SETMASK, &empty, std::ptr::null_mut()) != 0 {
                return Err(io::Error::last_os_error());
            }
            if libc::setsid() < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
}

/// A close(2) whose failure is reported, unlike dropping an `OwnedFd`.
pub fn close(fd: OwnedFd) -> io::Result<()> {
    let raw = fd.into_raw_fd();
    // SAFETY: `raw` came from an OwnedFd whose ownership was just released,
    // so this is the only close of that descriptor.
    if unsafe { libc::close(raw) } == 0 {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

/// Fault injection only: a process-directed signal, as an external sender
/// would deliver it, so it reaches the dedicated signal thread.
#[cfg(feature = "fault-injection")]
pub fn signal_self(number: c_int) {
    // SAFETY: getpid and kill take and return plain integers.
    unsafe {
        libc::kill(libc::getpid(), number);
    }
}
