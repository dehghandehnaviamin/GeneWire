//! J9–J11: `genewire.analysis.filter_bam`/`_supervise` — the packaged
//! decoder as a supervised child in a new session, a bounded relay, the
//! cleanup order and no-overwrite publication under the token's commit lock.

use std::collections::hash_map::RandomState;
use std::fs::{File, OpenOptions};
use std::hash::{BuildHasher, Hasher};
use std::io::{self, BufWriter, ErrorKind, Read, Write};
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use genewire_core::{Report, Stream};

use crate::envelope::Out;
use crate::paths::{PurePath, normpath};
use crate::sys;
use crate::token::Cancellation;

/// RFC 0006 decoder executable, beside this executable in the package.
pub const DECODER_NAME: &str = "genewire-bam-filter";
pub const DECODER_THREADS: &str = "1";
/// `os.defpath` on POSIX.
pub const DECODER_PATH: &str = "/bin:/usr/bin";
pub const CHUNK: usize = 65536;
pub const MAX_DIAGNOSTICS: u64 = 65536;
const TICK: Duration = Duration::from_millis(20);
/// `tempfile` name alphabet and length.
const NAME_CHARACTERS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";
#[cfg(target_vendor = "apple")]
const TMP_MAX: u32 = 308_915_776;
#[cfg(not(target_vendor = "apple"))]
const TMP_MAX: u32 = 238_328;

pub struct Limits {
    pub timeout_s: f64,
    pub cleanup_timeout_s: f64,
    pub max_output_bytes: u64,
}

/// `asdict(AnalysisReport)`.
pub struct AnalysisReport {
    pub error: Option<String>,
    pub transport: Report,
    pub exit_code: Option<i32>,
    pub output_bytes: u64,
    pub output_committed: bool,
    pub cleanup_complete: bool,
    /// Supervision panicked; J10 cleanup ran, and the job is reported as
    /// `InternalFailure` like an unexpected Python exception.
    pub internal: bool,
}

fn category(error: &genewire_core::Error) -> String {
    format!("{:?}", error.category)
}

/// The core report plus the Python wrapper's constants (J12, P5).
pub fn transport_out(report: &Report) -> Out {
    let memory = &report.memory;
    Out::object([
        ("state", Out::text(&format!("{:?}", report.state))),
        ("bytes_delivered", Out::Int(report.bytes_delivered.into())),
        ("retries", Out::Int(report.retries as i128)),
        ("cleanup_complete", Out::Bool(report.cleanup_complete)),
        (
            "error",
            Out::optional_text(report.error.as_ref().map(category).as_deref()),
        ),
        ("phase", Out::text(&format!("{:?}", report.phase))),
        (
            "may_have_partial_output",
            Out::Bool(report.may_have_partial_output),
        ),
        ("cleanup", Out::text(&format!("{:?}", report.cleanup))),
        (
            "cleanup_error",
            Out::optional_text(report.cleanup_error.as_ref().map(category).as_deref()),
        ),
        (
            "upstream_profile",
            Out::text(&format!("{:?}", report.upstream_profile)),
        ),
        (
            "capability_evidence",
            Out::text(&format!("{:?}", report.capability_evidence)),
        ),
        (
            "memory",
            Out::object([
                (
                    "current_payload_bytes",
                    Out::Int(memory.current_payload_bytes.into()),
                ),
                (
                    "peak_payload_bytes",
                    Out::Int(memory.peak_payload_bytes.into()),
                ),
                (
                    "largest_http_fragment_bytes",
                    Out::Int(memory.largest_http_fragment_bytes.into()),
                ),
                (
                    "rust_output_copy_bytes",
                    Out::Int(memory.rust_output_copy_bytes.into()),
                ),
                // P5: a native job copies nothing into Python objects.
                ("python_output_copy_bytes", Out::Int(0)),
            ]),
        ),
        ("output_kind", Out::text("UpstreamRegionalResponse")),
        ("source_consistency", Out::text("Unverified")),
        ("integrity", Out::text("TransportOnly")),
    ])
}

impl AnalysisReport {
    pub fn to_out(&self) -> Out {
        let complete = self.error.is_none() && self.output_committed;
        Out::object([
            (
                "state",
                Out::text(if complete {
                    "AnalysisComplete"
                } else {
                    "Failed"
                }),
            ),
            ("error", Out::optional_text(self.error.as_deref())),
            ("transport", transport_out(&self.transport)),
            (
                "exit_code",
                self.exit_code
                    .map_or(Out::Null, |code| Out::Int(code.into())),
            ),
            ("output_bytes", Out::Int(self.output_bytes.into())),
            ("output_committed", Out::Bool(self.output_committed)),
            ("cleanup_complete", Out::Bool(self.cleanup_complete)),
            ("policy", Out::text("MappedReadOverlapBam")),
        ])
    }
}

/// A supervision failure: a GeneWire category, or an OS/value error, which
/// Python maps to `ConsumerFailed`.
enum Fail {
    Category(String),
    Os,
    /// A panic in supervision or in the input pump.
    Internal,
}

impl Fail {
    fn named(name: &str) -> Fail {
        Fail::Category(name.to_string())
    }

    fn into_category(self) -> String {
        match self {
            Fail::Category(name) => name,
            Fail::Os => "ConsumerFailed".to_string(),
            Fail::Internal => "InternalFailure".to_string(),
        }
    }
}

impl From<io::Error> for Fail {
    fn from(_: io::Error) -> Fail {
        Fail::Os
    }
}

impl From<genewire_core::Error> for Fail {
    fn from(error: genewire_core::Error) -> Fail {
        Fail::Category(category(&error))
    }
}

/// `_decoder_path()`: never PATH or the working directory. The decoder must
/// be a regular executable file (not a symlink) beside the canonicalized
/// path of this executable.
pub fn decoder_path() -> Option<PathBuf> {
    let executable = std::fs::canonicalize(std::env::current_exe().ok()?).ok()?;
    let path = executable.parent()?.join(DECODER_NAME);
    let status = std::fs::symlink_metadata(&path).ok()?;
    (status.file_type().is_file() && sys::executable(&path)).then_some(path)
}

fn status_code(status: ExitStatus) -> Option<i32> {
    status
        .code()
        .or_else(|| status.signal().map(|number| -number))
}

/// A message from the input pump; the one-slot handoff keeps memory bounded
/// like Python's `queue.Queue(maxsize=1)`.
enum Message {
    Data(Vec<u8>),
    End,
    Failed(genewire_core::Error),
}

#[derive(Default)]
struct Pump {
    slot: Mutex<Option<Message>>,
    changed: Condvar,
    stopped: AtomicBool,
    /// The pump thread panicked; it will send nothing more.
    panicked: AtomicBool,
    done: Mutex<bool>,
    finished: Condvar,
}

impl Pump {
    fn lock(&self) -> MutexGuard<'_, Option<Message>> {
        self.slot.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn send(&self, message: Message) {
        let mut slot = self.lock();
        while slot.is_some() {
            if self.stopped.load(Ordering::SeqCst) {
                return;
            }
            slot = self
                .changed
                .wait_timeout(slot, TICK)
                .unwrap_or_else(|e| e.into_inner())
                .0;
        }
        if !self.stopped.load(Ordering::SeqCst) {
            *slot = Some(message);
            self.changed.notify_all();
        }
    }

    /// Take a message, waiting at most `wait` for one.
    fn take(&self, wait: Duration) -> Option<Message> {
        let mut slot = self.lock();
        if slot.is_none() && !wait.is_zero() {
            slot = self
                .changed
                .wait_timeout(slot, wait)
                .unwrap_or_else(|e| e.into_inner())
                .0;
        }
        let message = slot.take();
        if message.is_some() {
            self.changed.notify_all();
        }
        message
    }

    fn stop(&self) {
        self.stopped.store(true, Ordering::SeqCst);
        let _slot = self.lock();
        self.changed.notify_all();
    }

    fn run(&self, stream: &Stream) {
        let pumped = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.pump(stream)));
        if pumped.is_err() {
            self.panicked.store(true, Ordering::SeqCst);
            let _slot = self.lock();
            self.changed.notify_all();
        }
        *self.done.lock().unwrap_or_else(|e| e.into_inner()) = true;
        self.finished.notify_all();
    }

    fn pump(&self, stream: &Stream) {
        #[cfg(feature = "fault-injection")]
        if crate::fault::panic_in("pump") {
            panic!("synthetic pump panic");
        }
        while !self.stopped.load(Ordering::SeqCst) {
            match stream.read_chunk(CHUNK) {
                Ok(data) if data.is_empty() => {
                    // finish() runs before the decoder's input is closed, so
                    // a late transport failure is never hidden (J9).
                    match stream.finish() {
                        Ok(_) => self.send(Message::End),
                        Err(error) => self.send(Message::Failed(error)),
                    }
                    break;
                }
                Ok(data) => self.send(Message::Data(data)),
                Err(error) => {
                    self.send(Message::Failed(error));
                    break;
                }
            }
        }
    }

    fn join_within(&self, bound: Duration) -> bool {
        let done = self.done.lock().unwrap_or_else(|e| e.into_inner());
        let (done, _) = self
            .finished
            .wait_timeout_while(done, bound, |done| !*done)
            .unwrap_or_else(|e| e.into_inner());
        *done
    }
}

/// The staging file: `tempfile.mkstemp` in the destination's parent, then a
/// buffered writer like `os.fdopen(fd, "wb")`. No fsync (J11).
struct Output {
    writer: Option<BufWriter<File>>,
}

impl Output {
    fn write(&mut self, data: &[u8]) -> io::Result<()> {
        self.writer
            .as_mut()
            .ok_or_else(|| io::Error::from(ErrorKind::BrokenPipe))?
            .write_all(data)
    }

    fn flush(&mut self) -> io::Result<()> {
        #[cfg(feature = "fault-injection")]
        if crate::fault::output() {
            return Err(io::Error::from(ErrorKind::Other));
        }
        match self.writer.as_mut() {
            Some(writer) => writer.flush(),
            None => Ok(()),
        }
    }

    /// Close the descriptor even when buffered data cannot be written, as
    /// `BufferedWriter.close()` does; any failure is reported.
    fn close(&mut self) -> io::Result<()> {
        let Some(writer) = self.writer.take() else {
            return Ok(());
        };
        let (file, buffered) = match writer.into_inner() {
            Ok(file) => (file, Ok(())),
            Err(error) => {
                let (file, _) = error.into_inner().into_parts();
                (file, Err(io::Error::from(ErrorKind::Other)))
            }
        };
        let closed = sys::close(OwnedFd::from(file));
        #[cfg(feature = "fault-injection")]
        if crate::fault::output() {
            return Err(io::Error::from(ErrorKind::Other));
        }
        buffered.and(closed)
    }
}

fn random_name(state: &RandomState, counter: u64) -> String {
    let mut hasher = state.build_hasher();
    hasher.write_u64(counter);
    let mut bits = hasher.finish();
    (0..8)
        .map(|_| {
            let character = NAME_CHARACTERS[(bits % NAME_CHARACTERS.len() as u64) as usize];
            bits /= NAME_CHARACTERS.len() as u64;
            character as char
        })
        .collect()
}

/// `tempfile.mkstemp(prefix=".genewire-", suffix=".partial", dir=directory)`:
/// O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW, mode 0600, retrying taken names. The
/// returned path is `abspath(join(directory, name))`.
fn mkstemp(directory: &PurePath) -> io::Result<(File, PathBuf)> {
    let state = RandomState::new();
    for counter in 0..u64::from(TMP_MAX) {
        let mut name = directory.to_bytes();
        name.extend_from_slice(b"/.genewire-");
        name.extend_from_slice(random_name(&state, counter).as_bytes());
        name.extend_from_slice(b".partial");
        let path = PathBuf::from(std::ffi::OsStr::from_bytes(&name));
        match OpenOptions::new()
            .read(true)
            .write(true)
            .create_new(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(&path)
        {
            Ok(file) => {
                let stage = PathBuf::from(std::ffi::OsStr::from_bytes(&normpath(&name)));
                return Ok((file, stage));
            }
            Err(error) if error.kind() == ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
    Err(io::Error::from(ErrorKind::AlreadyExists))
}

fn killpg(group: u32, number: libc::c_int) -> io::Result<()> {
    #[cfg(feature = "fault-injection")]
    if crate::fault::deny_killpg() {
        return Err(io::Error::from_raw_os_error(libc::EPERM));
    }
    sys::killpg(group, number)
}

/// Poll a child until it exits or `bound` passes; true once reaped.
fn wait_within(child: &mut Child, bound: Duration) -> bool {
    let deadline = Instant::now() + bound;
    let mut delay = Duration::from_micros(250);
    loop {
        if let Ok(Some(_)) = child.try_wait() {
            return true;
        }
        let now = Instant::now();
        if now >= deadline {
            return false;
        }
        std::thread::sleep(delay.min(deadline - now));
        delay = (delay * 2).min(Duration::from_millis(2));
    }
}

fn exited(child: &mut Child) -> Option<ExitStatus> {
    child.try_wait().ok().flatten()
}

struct Supervisor<'a> {
    stream: &'a Stream,
    target: &'a PurePath,
    reference: &'a str,
    start: u64,
    end: u64,
    limits: &'a Limits,
    token: &'a Cancellation,
    deadline: Instant,
    pump: Arc<Pump>,
    pump_thread: Option<JoinHandle<()>>,
    process: Option<Child>,
    stage: Option<PathBuf>,
    output: Option<Output>,
    written: u64,
}

impl Supervisor<'_> {
    fn check(&self) -> Result<(), Fail> {
        self.token.check().map_err(|_| Fail::named("Cancelled"))
    }

    fn body(&mut self) -> Result<(), Fail> {
        self.check()?;
        if std::fs::metadata(self.target.to_path_buf()).is_ok() {
            return Err(Fail::named("ConsumerFailed"));
        }
        // Resolved inside the gate so a missing decoder still cancels and
        // closes the stream and reports like any other decoder failure.
        let decoder = decoder_path().ok_or_else(|| Fail::named("ConsumerFailed"))?;
        let (file, stage) = mkstemp(&self.target.parent())?;
        self.stage = Some(stage);
        self.output = Some(Output {
            writer: Some(BufWriter::new(file)),
        });
        let mut command = Command::new(&decoder);
        command
            .args([
                self.reference,
                &self.start.to_string(),
                &self.end.to_string(),
                DECODER_THREADS,
            ])
            // The decoder gets none of the caller's tokens, proxy
            // credentials or injection variables (J9).
            .env_clear()
            .env("PATH", DECODER_PATH)
            .env("PYTHONNOUSERSITE", "1")
            .env("LC_ALL", "C")
            .env("LANG", "C")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        sys::new_session(&mut command);
        let child = command.spawn()?;
        self.process = Some(child);
        let pump = self.pump.clone();
        let stream = self.stream.clone();
        self.pump_thread = Some(
            std::thread::Builder::new()
                .name("genewire-analysis-input".into())
                .spawn(move || pump.run(&stream))?,
        );
        #[cfg(feature = "fault-injection")]
        if crate::fault::panic_in("supervise") {
            panic!("synthetic supervision panic");
        }
        self.relay()
    }

    fn remaining(&self) -> Result<Duration, Fail> {
        let now = Instant::now();
        if now >= self.deadline {
            return Err(Fail::named("DeadlineExceeded"));
        }
        Ok(self.deadline - now)
    }

    fn relay(&mut self) -> Result<(), Fail> {
        let child = self.process.as_mut().ok_or(Fail::Os)?;
        let (Some(stdin), Some(stdout), Some(stderr)) = (
            child.stdin.as_ref(),
            child.stdout.as_ref(),
            child.stderr.as_ref(),
        ) else {
            return Err(Fail::Os);
        };
        sys::set_nonblocking(stdin)?;
        sys::set_nonblocking(stdout)?;
        sys::set_nonblocking(stderr)?;
        let mut pending: Vec<u8> = Vec::new();
        let mut offset = 0;
        let mut input_closed = false;
        let mut diagnostics: u64 = 0;
        let mut buffer = vec![0u8; CHUNK];
        loop {
            let child = self.process.as_mut().ok_or(Fail::Os)?;
            let open = [
                child.stdin.is_some(),
                child.stdout.is_some(),
                child.stderr.is_some(),
            ];
            if !open.iter().any(|o| *o) {
                break;
            }
            self.check()?;
            // A panicked pump sends nothing more: end now, not at the deadline.
            if !input_closed && self.pump.panicked.load(Ordering::SeqCst) {
                return Err(Fail::Internal);
            }
            let remaining = self.remaining()?;
            let child = self.process.as_mut().ok_or(Fail::Os)?;
            if child.try_wait()?.is_some() && !input_closed {
                return Err(Fail::named("ConsumerFailed"));
            }
            let mut fds = Vec::with_capacity(3);
            let mut labels = Vec::with_capacity(3);
            if let Some(pipe) = &child.stdin {
                fds.push(libc::pollfd {
                    fd: pipe.as_raw_fd(),
                    events: libc::POLLOUT,
                    revents: 0,
                });
                labels.push(0);
            }
            if let Some(pipe) = &child.stdout {
                fds.push(libc::pollfd {
                    fd: pipe.as_raw_fd(),
                    events: libc::POLLIN,
                    revents: 0,
                });
                labels.push(1);
            }
            if let Some(pipe) = &child.stderr {
                fds.push(libc::pollfd {
                    fd: pipe.as_raw_fd(),
                    events: libc::POLLIN,
                    revents: 0,
                });
                labels.push(2);
            }
            let wait = remaining.min(TICK);
            let timeout = wait.as_millis().max(u128::from(!wait.is_zero())) as libc::c_int;
            sys::poll(&mut fds, timeout)?;
            for (pollfd, label) in fds.iter().zip(labels) {
                if pollfd.revents == 0 {
                    continue;
                }
                let child = self.process.as_mut().ok_or(Fail::Os)?;
                match label {
                    0 => {
                        if offset == pending.len() {
                            // Avoid spinning on a writable pipe while network
                            // input stalls: wait up to 1 ms for the pump.
                            match self.pump.take(Duration::from_millis(1)) {
                                None => continue,
                                Some(Message::Failed(error)) => return Err(error.into()),
                                Some(Message::End) => {
                                    child.stdin = None;
                                    input_closed = true;
                                    continue;
                                }
                                Some(Message::Data(data)) => {
                                    pending = data;
                                    offset = 0;
                                }
                            }
                        }
                        let Some(pipe) = child.stdin.as_mut() else {
                            continue;
                        };
                        match pipe.write(&pending[offset..]) {
                            Ok(count) => offset += count,
                            Err(error)
                                if matches!(
                                    error.kind(),
                                    ErrorKind::WouldBlock | ErrorKind::Interrupted
                                ) => {}
                            Err(error) => return Err(error.into()),
                        }
                    }
                    label => {
                        let read = if label == 1 {
                            child.stdout.as_mut().map(|pipe| pipe.read(&mut buffer))
                        } else {
                            child.stderr.as_mut().map(|pipe| pipe.read(&mut buffer))
                        };
                        let count = match read {
                            None => continue,
                            Some(Ok(count)) => count,
                            Some(Err(error))
                                if matches!(
                                    error.kind(),
                                    ErrorKind::WouldBlock | ErrorKind::Interrupted
                                ) =>
                            {
                                continue;
                            }
                            Some(Err(error)) => return Err(error.into()),
                        };
                        if count == 0 {
                            if label == 1 {
                                child.stdout = None;
                            } else {
                                child.stderr = None;
                            }
                        } else if label == 1 {
                            self.written += count as u64;
                            if self.written > self.limits.max_output_bytes {
                                return Err(Fail::named("ResourceLimit"));
                            }
                            self.output
                                .as_mut()
                                .ok_or(Fail::Os)?
                                .write(&buffer[..count])?;
                        } else {
                            diagnostics += count as u64;
                            if diagnostics > MAX_DIAGNOSTICS {
                                return Err(Fail::named("ResourceLimit"));
                            }
                        }
                    }
                }
            }
        }
        // A child can close every pipe yet stay alive: stay responsive to
        // cancellation and the deadline while waiting for its exit.
        let mut delay = Duration::from_micros(250);
        let status = loop {
            if let Some(status) = self.process.as_mut().ok_or(Fail::Os)?.try_wait()? {
                break status;
            }
            self.check()?;
            let remaining = self.remaining()?;
            std::thread::sleep(delay.min(remaining));
            delay = (delay * 2).min(Duration::from_millis(2));
        };
        if !status.success() || !input_closed {
            return Err(Fail::named("ConsumerFailed"));
        }
        Ok(())
    }
}

/// Consume and close `stream`; publish only after both success gates.
pub fn filter_bam(
    stream: &Stream,
    target: &PurePath,
    reference: &str,
    start: u64,
    end: u64,
    limits: &Limits,
    token: &Cancellation,
) -> AnalysisReport {
    let deadline = Instant::now() + Duration::from_secs_f64(limits.timeout_s);
    let cleanup_bound = Duration::from_secs_f64(limits.cleanup_timeout_s);
    let subscribed = {
        let stream = stream.clone();
        token.subscribe(Box::new(move || stream.cancel()))
    };
    let mut supervisor = Supervisor {
        stream,
        target,
        reference,
        start,
        end,
        limits,
        token,
        deadline,
        pump: Arc::new(Pump::default()),
        pump_thread: None,
        process: None,
        stage: None,
        output: None,
        written: 0,
    };
    // A panic in supervision still runs the whole J10 cleanup below, as
    // Python's `finally` does for any exception, and never publishes.
    let body = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| supervisor.body()));
    let internal = matches!(body, Err(_) | Ok(Err(Fail::Internal)));
    let mut error = match body {
        Ok(result) => result.err().map(Fail::into_category),
        Err(_) => Some("InternalFailure".to_string()),
    };
    let mut cleanup_ok = true;
    let mut committed = false;
    // J10, in this order, always.
    supervisor.pump.stop();
    if error.is_some() {
        stream.cancel();
    }
    let mut exit_code = None;
    if let Some(child) = supervisor.process.as_mut() {
        // Signal the session group even if its leader already exited.
        for number in [libc::SIGTERM, libc::SIGKILL] {
            match killpg(child.id(), number) {
                Ok(()) => {}
                Err(failure) if failure.raw_os_error() == Some(libc::ESRCH) => {}
                // A denied group signal must not abort the remaining cleanup
                // or certify it.
                Err(_) => cleanup_ok = false,
            }
            if exited(child).is_none() {
                wait_within(child, cleanup_bound / 2);
            }
        }
        let status = exited(child);
        cleanup_ok = cleanup_ok && status.is_some();
        exit_code = status.and_then(status_code);
        child.stdin = None;
        child.stdout = None;
        child.stderr = None;
    }
    if supervisor.pump_thread.is_some() {
        if supervisor.pump.join_within(cleanup_bound) {
            if let Some(thread) = supervisor.pump_thread.take() {
                let _ = thread.join();
            }
        } else {
            cleanup_ok = false;
        }
    }
    if stream.close().is_err() {
        cleanup_ok = false;
    }
    cleanup_ok = cleanup_ok && stream.result().cleanup_complete;
    if let Some(output) = supervisor.output.as_mut() {
        if output.flush().is_err() {
            error = error.or_else(|| Some("ConsumerFailed".into()));
        }
        if output.close().is_err() {
            cleanup_ok = false;
            error = error.or_else(|| Some("ConsumerFailed".into()));
        }
        if error.is_none() && cleanup_ok {
            let stage = supervisor.stage.as_deref().unwrap_or(Path::new(""));
            let destination = target.to_path_buf();
            match token.commit(|| {
                let linked = std::fs::hard_link(stage, &destination);
                #[cfg(feature = "fault-injection")]
                if linked.is_ok() && crate::fault::signal_after_link() {
                    sys::signal_self(libc::SIGINT);
                    std::thread::sleep(Duration::from_millis(100));
                }
                linked
            }) {
                Ok(Ok(())) => committed = true,
                Ok(Err(_)) => error = Some("ConsumerFailed".into()),
                Err(_) => error = Some("Cancelled".into()),
            }
        }
    }
    if let Some(stage) = &supervisor.stage
        && std::fs::remove_file(stage).is_err()
    {
        cleanup_ok = false;
    }
    token.unsubscribe(subscribed);
    if !cleanup_ok {
        error = error.or_else(|| Some("CleanupTimeout".into()));
    }
    AnalysisReport {
        error,
        transport: stream.result(),
        exit_code,
        output_bytes: supervisor.written,
        output_committed: committed,
        cleanup_complete: cleanup_ok,
        internal,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn staging_names_follow_mkstemp() {
        let state = RandomState::new();
        for counter in 0..200 {
            let name = random_name(&state, counter);
            assert_eq!(name.len(), 8);
            assert!(name.bytes().all(|b| NAME_CHARACTERS.contains(&b)));
        }
        let directory =
            std::env::temp_dir().join(format!("genewire-fetch-stage-{}", std::process::id()));
        std::fs::create_dir(&directory).unwrap();
        let (file, stage) = mkstemp(&PurePath::from_os(directory.as_os_str())).unwrap();
        drop(file);
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(&stage).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode & !0o600, 0);
        let name = stage.file_name().unwrap().to_str().unwrap().to_string();
        assert!(name.starts_with(".genewire-") && name.ends_with(".partial") && name.len() == 26);
        std::fs::remove_dir_all(&directory).unwrap();
        assert!(mkstemp(&PurePath::from_os(directory.as_os_str())).is_err());
    }
}
