use crate::{
    Category, Configuration, Error, MAX_CHUNK, Query, Result, TransportStats, UpstreamProfile,
    error::err,
    network,
    ticket::{self, Block},
};
use bytes::{Bytes, BytesMut};
use reqwest::{Response, header::HeaderMap};
use std::{
    collections::VecDeque,
    panic::{AssertUnwindSafe, catch_unwind},
    sync::{
        Arc, Mutex, MutexGuard, Weak,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    task::{Context, Poll},
    thread,
    time::{Duration, Instant, SystemTime},
};
use tokio::{runtime::Runtime, sync::Semaphore, task::JoinHandle};
use tokio_util::{sync::CancellationToken, task::TaskTracker};
use url::Url;

/// The logical per-query payload window (unchanged by RFC 0008).
const PAYLOAD_WINDOW: usize = 2 * 1024 * 1024;
/// RFC 0008: the most prefetch credit a query takes from the window. Credit
/// covers owned prefetch allocations plus open allocation reservations.
const PREFETCH_BYTES: usize = 512 * 1024;
/// RFC 0008: prefetched bytes are copied into owned allocations of at most this
/// size (smaller when the declared remainder is smaller), one allocation per
/// credit reservation. Library fragments are views that pin the library's whole
/// read buffer, so a task holds at most one uncopied view at a time.
const COALESCE_BYTES: usize = 64 * 1024;
/// RFC 0008: prefetch stays off below two allocation reservations. At this
/// minimum only two prefetching requests can hold a reservation at once; with
/// `parallel_ranges` = 4 the third waits for credit. That delays it but cannot
/// deadlock: the reader never waits for credit, and promotion cancels a
/// waiting reservation.
const MIN_PREFETCH_BYTES: usize = 2 * COALESCE_BYTES;
/// RFC 0008: the least window space kept for one current-block fragment.
const HEAD_FRAGMENT_RESERVE: usize = 1024 * 1024;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum State {
    New,
    Ticketing,
    Fetching,
    RetryWait,
    Draining,
    TransportComplete,
    Failed,
    Cancelled,
}
impl State {
    pub fn terminal(self) -> bool {
        matches!(
            self,
            Self::TransportComplete | Self::Failed | Self::Cancelled
        )
    }
}
#[derive(Clone, Debug)]
pub struct Report {
    pub state: State,
    pub error: Option<Error>,
    pub bytes_delivered: u64,
    pub retries: usize,
    pub cleanup_complete: bool,
    /// Last active phase; retained unchanged after a terminal outcome.
    pub phase: Phase,
    /// An unsuccessful query exposed bytes that callers must invalidate.
    pub may_have_partial_output: bool,
    pub cleanup: Cleanup,
    pub cleanup_error: Option<Error>,
    pub upstream_profile: UpstreamProfile,
    pub capability_evidence: CapabilityEvidence,
    pub memory: MemoryReport,
}
/// Logical data-plane byte accounting, not allocator/TLS/process memory.
#[derive(Clone, Debug, Default)]
pub struct MemoryReport {
    pub current_payload_bytes: u64,
    pub peak_payload_bytes: u64,
    pub largest_http_fragment_bytes: u64,
    pub rust_output_copy_bytes: u64,
    /// RFC 0008: peak bytes buffered ahead of the current block (already
    /// included in the payload counts above).
    pub peak_prefetch_bytes: u64,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum CapabilityEvidence {
    Configured,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Cleanup {
    NotStarted,
    InProgress,
    Complete,
    Failed,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Phase {
    Admission,
    Ticketing,
    Fetching,
    Draining,
}
fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}
struct Shared {
    report: Mutex<Report>,
    cancel: CancellationToken,
    /// RFC 0008 prefetch credit in bytes; zero permits while prefetch is off.
    credit: Semaphore,
    /// Payload held by the reader (pending fragment, inline blocks and the
    /// output copy) and by prefetch buffers. Both change only under `report`.
    reader_bytes: AtomicUsize,
    prefetched: AtomicUsize,
    /// RFC 0008: the credit granted at ticket acceptance (zero while off);
    /// `prefetched` never exceeds it.
    granted: AtomicUsize,
    /// RFC 0008: every prefetch task, including one whose slot was dropped
    /// during promotion; close waits until it is empty.
    tasks: TaskTracker,
    /// RFC 0008: a tracked task panicked, whether or not a handle is joined.
    task_panicked: AtomicBool,
    /// Test-only: runs once right after released credit is back in `credit`.
    #[cfg(test)]
    after_release: Mutex<Option<Box<dyn FnOnce() + Send>>>,
}
impl Shared {
    fn new(profile: UpstreamProfile) -> Self {
        Self {
            report: Mutex::new(Report {
                state: State::New,
                error: None,
                bytes_delivered: 0,
                retries: 0,
                cleanup_complete: false,
                phase: Phase::Admission,
                may_have_partial_output: false,
                cleanup: Cleanup::NotStarted,
                cleanup_error: None,
                upstream_profile: profile,
                capability_evidence: CapabilityEvidence::Configured,
                memory: MemoryReport::default(),
            }),
            cancel: CancellationToken::new(),
            credit: Semaphore::new(0),
            reader_bytes: AtomicUsize::new(0),
            prefetched: AtomicUsize::new(0),
            granted: AtomicUsize::new(0),
            tasks: TaskTracker::new(),
            task_panicked: AtomicBool::new(false),
            #[cfg(test)]
            after_release: Mutex::new(None),
        }
    }
    /// Record the reader's share; the caller holds the report lock.
    fn reader_share(&self, r: &mut Report, reader_bytes: usize) {
        self.reader_bytes.store(reader_bytes, Ordering::Relaxed);
        r.memory.current_payload_bytes =
            (reader_bytes + self.prefetched.load(Ordering::Relaxed)) as u64;
        debug_assert!(r.memory.current_payload_bytes <= PAYLOAD_WINDOW as u64);
    }
    /// Prefetch allocations changed by `added` and `removed` bytes; `fragment`
    /// is the library fragment that was copied, if any.
    fn prefetch(&self, added: usize, removed: usize, fragment: usize) {
        let mut r = lock(&self.report);
        let prefetched = self.prefetched.load(Ordering::Relaxed) + added - removed;
        debug_assert!(prefetched <= self.granted.load(Ordering::Relaxed));
        self.prefetched.store(prefetched, Ordering::Relaxed);
        r.memory.current_payload_bytes =
            (self.reader_bytes.load(Ordering::Relaxed) + prefetched) as u64;
        debug_assert!(r.memory.current_payload_bytes <= PAYLOAD_WINDOW as u64);
        r.memory.peak_payload_bytes = r
            .memory
            .peak_payload_bytes
            .max(r.memory.current_payload_bytes);
        r.memory.peak_prefetch_bytes = r.memory.peak_prefetch_bytes.max(prefetched as u64);
        r.memory.largest_http_fragment_bytes =
            r.memory.largest_http_fragment_bytes.max(fragment as u64);
    }
    /// RFC 0008: grant the query's prefetch credit, once per query.
    fn grant(&self, credit: usize) {
        self.granted.store(credit, Ordering::Relaxed);
        self.credit.add_permits(credit);
    }
    /// RFC 0008: return `charged` bytes of prefetch credit. The charge leaves
    /// the counter before the permits return, so a charge made with those
    /// permits never overlaps it and the counted charge never exceeds the
    /// credit.
    fn release(&self, charged: usize) {
        self.prefetch(0, charged, 0);
        self.credit.add_permits(charged);
        #[cfg(test)]
        {
            let hook = lock(&self.after_release).take();
            if let Some(hook) = hook {
                hook();
            }
        }
    }
    fn payload(&self, retained: usize, output_copy: usize, fragment: usize) {
        let mut r = lock(&self.report);
        self.reader_share(&mut r, retained + output_copy);
        r.memory.peak_payload_bytes = r
            .memory
            .peak_payload_bytes
            .max(r.memory.current_payload_bytes);
        r.memory.largest_http_fragment_bytes =
            r.memory.largest_http_fragment_bytes.max(fragment as u64);
        r.memory.rust_output_copy_bytes = r
            .memory
            .rust_output_copy_bytes
            .saturating_add(output_copy as u64);
    }
    fn fail(&self, error: Error) {
        let mut r = lock(&self.report);
        if !r.state.terminal() {
            r.state = if error.category == Category::Cancelled {
                State::Cancelled
            } else {
                State::Failed
            };
            r.error = Some(error);
            r.may_have_partial_output = r.bytes_delivered > 0;
        }
        self.cancel.cancel();
    }
    fn state(&self, state: State) {
        let mut r = lock(&self.report);
        if !r.state.terminal() {
            r.state = state;
            r.phase = match state {
                State::Ticketing => Phase::Ticketing,
                State::Fetching => Phase::Fetching,
                State::Draining => Phase::Draining,
                _ => r.phase,
            };
        }
    }
}
struct Admission {
    closed: bool,
    queries: Vec<Weak<Inner>>,
}
struct Owner {
    // Release cached handles before dropping their runtime. Prefetch tasks
    // hold clones; the runtime drops those tasks when it shuts down.
    transport: Arc<network::Transport>,
    runtime: Runtime,
    config: Arc<Configuration>,
    admission: Mutex<Admission>,
}
pub struct Client {
    owner: Arc<Owner>,
}
impl Client {
    pub fn new(config: Configuration) -> Result<Self> {
        config.limits.validate()?;
        if config.upstream_profile != UpstreamProfile::HtsgetBamRegional {
            return err(Category::Unsupported);
        }
        if let Some(pem) = &config.additional_ca_pem {
            if pem.is_empty() || pem.len() > 65536 {
                return err(Category::InvalidQuery);
            }
            let certs = reqwest::Certificate::from_pem_bundle(pem)
                .map_err(|_| Error::new(Category::InvalidQuery))?;
            if certs.len() != 1 {
                return err(Category::InvalidQuery);
            }
            // PEM decoding is lazy under rustls. Validate DER in a root store
            // before admitting a query; no network request is made here.
            reqwest::Client::builder()
                .no_proxy()
                .tls_certs_only(certs)
                .build()
                .map_err(|_| Error::new(Category::InvalidQuery))?;
        }
        if config.destinations.is_empty() || tokio::runtime::Handle::try_current().is_ok() {
            return err(Category::InvalidQuery);
        }
        if let Some(t) = &config.control_token {
            reqwest::header::HeaderValue::from_str(&format!("Bearer {t}"))
                .map_err(|_| Error::new(Category::InvalidQuery))?;
        }
        let runtime = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .enable_all()
            .build()
            .map_err(|_| Error::new(Category::InternalFailure))?;
        Ok(Self {
            owner: Arc::new(Owner {
                transport: Arc::new(network::Transport::default()),
                runtime,
                config: Arc::new(config),
                admission: Mutex::new(Admission {
                    closed: false,
                    queries: Vec::new(),
                }),
            }),
        })
    }
    pub fn open(&self, query: Query) -> Result<Stream> {
        self.open_prepared(Some(query), None, UpstreamProfile::HtsgetBamRegional)
    }
    fn range_block(
        &self,
        url: &str,
        etag: &str,
        total: u64,
        start: u64,
        end: u64,
    ) -> Result<Block> {
        if url.len() > 4096
            || url.bytes().any(|b| b.is_ascii_control())
            || !(2..=512).contains(&etag.len())
            || !etag.starts_with('"')
            || !etag.ends_with('"')
            || etag.as_bytes()[1..etag.len() - 1]
                .iter()
                .any(|b| !(33..=126).contains(b) || *b == b'"')
            || total == 0
            || start > end
            || end >= total
        {
            return err(Category::InvalidQuery);
        }
        if total > self.owner.config.limits.result_bytes {
            return err(Category::ResourceLimit);
        }
        let url = url::Url::parse(url).map_err(|_| Error::new(Category::InvalidQuery))?;
        let mut headers = HeaderMap::new();
        headers.insert(
            "range",
            format!("bytes={start}-{end}")
                .parse()
                .map_err(|_| Error::new(Category::InvalidQuery))?,
        );
        headers.insert(
            "if-match",
            etag.parse()
                .map_err(|_| Error::new(Category::InvalidQuery))?,
        );
        network::admit(&self.owner.config, &url, &headers, false)?;
        Ok(Block::Http {
            url,
            headers,
            range: Some((start, end)),
            identity: Some(Box::new((etag.into(), total))),
        })
    }
    /// Validate configuration/identity without a request or stream admission.
    pub fn validate_range(
        &self,
        url: &str,
        etag: &str,
        total: u64,
        start: u64,
        end: u64,
    ) -> Result<()> {
        self.range_block(url, etag, total, start, end).map(|_| ())
    }
    /// One explicit immutable range, using the ordinary pinned HTTP reader.
    pub fn open_range(
        &self,
        url: &str,
        etag: &str,
        total: u64,
        start: u64,
        end: u64,
    ) -> Result<Stream> {
        let block = self.range_block(url, etag, total, start, end)?;
        self.open_prepared(None, Some(vec![block]), UpstreamProfile::ImmutableBamObject)
    }
    fn open_prepared(
        &self,
        query: Option<Query>,
        blocks: Option<Vec<Block>>,
        profile: UpstreamProfile,
    ) -> Result<Stream> {
        if tokio::runtime::Handle::try_current().is_ok() {
            return err(Category::InvalidState);
        }
        let mut admission = lock(&self.owner.admission);
        admission.queries.retain(|q| {
            q.upgrade()
                .is_some_and(|q| !lock(&q.shared.report).cleanup_complete)
        });
        if admission.closed {
            return err(Category::InvalidState);
        }
        if admission.queries.len() >= self.owner.config.limits.max_queries {
            return err(Category::ResourceLimit);
        }
        let shared = Arc::new(Shared::new(profile));
        let task_shared = shared.clone();
        let timeout = self.owner.config.limits.query_timeout;
        let expires = tokio::time::Instant::now() + timeout;
        let watchdog = self.owner.runtime.spawn(async move {
            tokio::select! {
                _ = task_shared.cancel.cancelled() => {},
                _ = tokio::time::sleep_until(expires) => task_shared.fail(Error::new(Category::DeadlineExceeded)),
            }
        });
        let inner = Arc::new(Inner {
            owner: self.owner.clone(),
            shared,
            reader: Mutex::new(Reader {
                query,
                blocks: blocks.map(Into::into),
                current: None,
                pending: Bytes::new(),
                pending_storage_bytes: 0,
                accepted: 0,
                exposed: false,
                block_received: 0,
                attempts: 0,
                validator: None,
                expected: None,
                head_index: 0,
                slots: VecDeque::new(),
                buffered: None,
                head_done: false,
                credit: 0,
            }),
            watchdog: Mutex::new(Some(watchdog)),
            unjoined: Mutex::new(Vec::new()),
            cleanup: Mutex::new(()),
            #[cfg(test)]
            hooks: TestHooks::default(),
        });
        admission.queries.push(Arc::downgrade(&inner));
        Ok(Stream { inner })
    }
    pub fn close(&self) -> Result<()> {
        if tokio::runtime::Handle::try_current().is_ok() {
            return err(Category::InvalidState);
        }
        let queries = {
            let mut a = lock(&self.owner.admission);
            a.closed = true;
            a.queries
                .iter()
                .filter_map(Weak::upgrade)
                .collect::<Vec<_>>()
        };
        // Close is final for transport admission too; no entry is retained after it.
        self.owner.transport.stop_admission();
        for q in &queries {
            q.shared.fail(Error::new(Category::Cancelled));
        }
        let deadline = Instant::now() + self.owner.config.limits.cleanup_timeout;
        let cleanup = queries
            .into_iter()
            .try_for_each(|q| Stream { inner: q }.close_until(deadline));
        // Drop cached handles even if a query's cleanup remains unconfirmed.
        self.owner.transport.clear();
        cleanup
    }
    /// Cache bookkeeping (entries, hits, misses, evictions); not socket evidence.
    pub fn transport_stats(&self) -> TransportStats {
        self.owner.transport.stats()
    }
}
struct Inner {
    owner: Arc<Owner>,
    shared: Arc<Shared>,
    reader: Mutex<Reader>,
    watchdog: Mutex<Option<JoinHandle<()>>>,
    /// RFC 0008: aborted prefetch tasks not yet confirmed ended, kept so a
    /// retried close still waits for them.
    unjoined: Mutex<Vec<AbortOnDrop<Outcome>>>,
    cleanup: Mutex<()>,
    #[cfg(test)]
    hooks: TestHooks,
}
#[cfg(test)]
#[derive(Default)]
struct TestHooks {
    panic_read: std::sync::atomic::AtomicBool,
    before_handoff: Mutex<Option<Box<dyn FnOnce() + Send>>>,
    after_handoff: Mutex<Option<Box<dyn FnOnce() + Send>>>,
}
impl Drop for Inner {
    fn drop(&mut self) {
        self.shared.fail(Error::new(Category::Cancelled));
        if let Some(task) = lock(&self.watchdog).take() {
            task.abort();
        }
    }
}
#[derive(Clone)]
pub struct Stream {
    inner: Arc<Inner>,
}
impl Stream {
    pub fn result(&self) -> Report {
        lock(&self.inner.shared.report).clone()
    }
    pub fn cancel(&self) {
        self.inner.shared.fail(Error::new(Category::Cancelled));
    }
    pub fn finish(&self) -> Result<Report> {
        let report = self.result();
        if let Some(e) = report.error {
            return Err(e);
        }
        if report.state != State::TransportComplete {
            return err(Category::InvalidState);
        }
        Ok(report)
    }
    pub fn read_chunk(&self, max_bytes: usize) -> Result<Vec<u8>> {
        if max_bytes == 0 || max_bytes > MAX_CHUNK {
            return err(Category::InvalidQuery);
        }
        if tokio::runtime::Handle::try_current().is_ok() {
            return err(Category::InvalidState);
        }
        let mut reader = self
            .inner
            .reader
            .try_lock()
            .map_err(|_| Error::new(Category::InvalidState))?;
        let shared = &self.inner.shared;
        {
            let r = lock(&shared.report);
            if let Some(e) = &r.error {
                return Err(e.clone());
            }
            if r.state == State::TransportComplete {
                return Ok(Vec::new());
            }
        }
        let output = catch_unwind(AssertUnwindSafe(|| {
            #[cfg(test)]
            if self.inner.hooks.panic_read.swap(false, std::sync::atomic::Ordering::SeqCst) {
                panic!("injected native reader failure");
            }
            self.inner.owner.runtime.block_on(async {
            tokio::select! { biased;
                _ = shared.cancel.cancelled() => Err(lock(&shared.report).error.clone().unwrap_or(Error::new(Category::Cancelled))),
                result = reader.read(&self.inner.owner, shared, max_bytes) => result,
            }
        })})).unwrap_or_else(|_| err(Category::InternalFailure));
        #[cfg(test)]
        if let Some(hook) = lock(&self.inner.hooks.before_handoff).take() {
            hook();
        }
        match output {
            Ok(data) => {
                let mut r = lock(&shared.report);
                // This lock is the public handoff's linearization point.
                shared.reader_share(&mut r, reader.retained_payload());
                if let Some(e) = &r.error {
                    return Err(e.clone());
                }
                if data.is_empty() {
                    r.state = State::TransportComplete;
                    shared.cancel.cancel();
                } else {
                    reader.exposed = reader.current.is_some();
                    r.bytes_delivered += data.len() as u64;
                }
                drop(r);
                #[cfg(test)]
                if let Some(hook) = lock(&self.inner.hooks.after_handoff).take() {
                    hook();
                }
                Ok(data)
            }
            Err(error) => {
                shared.payload(reader.retained_payload(), 0, 0);
                shared.fail(error);
                Err(lock(&shared.report)
                    .error
                    .clone()
                    .unwrap_or(Error::new(Category::InternalFailure)))
            }
        }
    }
    pub fn close(&self) -> Result<()> {
        self.close_until(Instant::now() + self.inner.owner.config.limits.cleanup_timeout)
    }
    fn close_until(&self, deadline: Instant) -> Result<()> {
        if tokio::runtime::Handle::try_current().is_ok() {
            return err(Category::InvalidState);
        }
        self.cancel();
        {
            let mut report = lock(&self.inner.shared.report);
            if report.cleanup_complete {
                return Ok(());
            }
            report.cleanup = Cleanup::InProgress;
        }
        // A competing close must not wait on an unbounded mutex acquisition.
        let _cleanup = loop {
            if let Ok(guard) = self.inner.cleanup.try_lock() {
                break guard;
            }
            if Instant::now() >= deadline {
                return self.cleanup_failed(Category::CleanupTimeout);
            }
            thread::sleep(Duration::from_millis(1));
        };
        let slots = loop {
            if let Ok(mut reader) = self.inner.reader.try_lock() {
                reader.current = None;
                reader.pending = Bytes::new();
                reader.pending_storage_bytes = 0;
                reader.blocks = None;
                reader.buffered = None;
                break std::mem::take(&mut reader.slots);
            }
            if Instant::now() >= deadline {
                return self.cleanup_failed(Category::CleanupTimeout);
            }
            thread::sleep(Duration::from_millis(1));
        };
        // RFC 0008: abort prefetch tasks and confirm that each ended; ending
        // drops its request or response and its buffered storage. Handles not
        // yet confirmed stay in `unjoined` for a retried close.
        let shared = &self.inner.shared;
        let mut unjoined = lock(&self.inner.unjoined);
        unjoined.extend(slots.into_iter().map(|slot| slot.task));
        for task in unjoined.iter() {
            task.0.abort();
        }
        shared.tasks.close();
        let left = deadline.saturating_duration_since(Instant::now());
        let joined = self.inner.owner.runtime.block_on(async {
            tokio::time::timeout(left, async {
                let mut panicked = false;
                while let Some(task) = unjoined.last_mut() {
                    if let Err(e) = (&mut task.0).await {
                        panicked |= e.is_panic();
                    }
                    unjoined.pop();
                }
                // Includes a task whose slot was dropped during promotion.
                shared.tasks.wait().await;
                panicked || shared.task_panicked.load(Ordering::SeqCst)
            })
            .await
        });
        drop(unjoined);
        match joined {
            Ok(false) => {}
            Ok(true) => return self.cleanup_failed(Category::InternalFailure),
            Err(_) => return self.cleanup_failed(Category::CleanupTimeout),
        }
        self.inner.shared.payload(0, 0, 0);
        let mut task = lock(&self.inner.watchdog);
        if let Some(handle) = task.as_mut() {
            let left = deadline.saturating_duration_since(Instant::now());
            let joined = self
                .inner
                .owner
                .runtime
                .block_on(async { tokio::time::timeout(left, handle).await });
            match joined {
                Ok(Ok(())) => {}
                Ok(Err(_)) => {
                    task.take();
                    return self.cleanup_failed(Category::InternalFailure);
                }
                Err(_) => return self.cleanup_failed(Category::CleanupTimeout),
            }
            task.take();
        }
        let mut report = lock(&self.inner.shared.report);
        report.cleanup_complete = true;
        report.cleanup = Cleanup::Complete;
        report.cleanup_error = None;
        Ok(())
    }
    fn cleanup_failed(&self, category: Category) -> Result<()> {
        let mut report = lock(&self.inner.shared.report);
        if !report.cleanup_complete {
            report.cleanup = if category == Category::CleanupTimeout {
                Cleanup::InProgress
            } else {
                Cleanup::Failed
            };
            report.cleanup_error = Some(Error::new(category));
        }
        err(category)
    }
}

type Validator = (Option<String>, Option<String>);

/// Abort a spawned task when its owner is dropped (a JoinHandle alone does not).
struct AbortOnDrop<T>(JoinHandle<T>);
impl<T> Drop for AbortOnDrop<T> {
    fn drop(&mut self) {
        self.0.abort();
    }
}

/// RFC 0008: a prefetch task registered with the query's tracker that records
/// its own panic, so close reports it even when no slot handle is joined.
fn tracked<F: Future>(shared: &Arc<Shared>, task: F) -> impl Future<Output = F::Output> + use<F> {
    shared.tasks.track_future(PanicFlagged {
        task: Box::pin(task),
        shared: shared.clone(),
    })
}
struct PanicFlagged<F> {
    task: std::pin::Pin<Box<F>>,
    shared: Arc<Shared>,
}
impl<F: Future> Future for PanicFlagged<F> {
    type Output = F::Output;
    fn poll(self: std::pin::Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<F::Output> {
        let this = self.get_mut();
        match catch_unwind(AssertUnwindSafe(|| this.task.as_mut().poll(cx))) {
            Ok(poll) => poll,
            Err(panic) => {
                this.shared.task_panicked.store(true, Ordering::SeqCst);
                std::panic::resume_unwind(panic)
            }
        }
    }
}

/// RFC 0008: one block requested ahead of the current block.
struct Slot {
    index: u64,
    /// Asks the task to stop buffering and hand its response to the reader.
    promote: CancellationToken,
    task: AbortOnDrop<Outcome>,
}

enum Outcome {
    /// Validated response head; buffered fragments and the unread remainder.
    Ready(Box<Fetched>),
    /// A retry-eligible failure before any byte of the block was delivered.
    /// The prefetched request was the block's first counted attempt; the reader
    /// performs the retry wait when the block becomes current.
    Retry {
        wait: Option<Duration>,
        validator: Option<Validator>,
    },
    /// A terminal failure; the task has already failed the whole query.
    Failed(Error),
}

struct Fetched {
    /// None when the whole body arrived during prefetch.
    response: Option<Response>,
    buffer: Buffer,
    expected: Option<u64>,
    validator: Validator,
}

/// Prefetched bytes of one block, copied into owned allocations. Every
/// allocated byte (not only every filled byte) holds one byte of query credit
/// until the reader takes the chunk or the buffer is dropped.
struct Buffer {
    shared: Arc<Shared>,
    /// Chunks in order, each with the credit it holds (its allocation size).
    /// A final uncopied library view, added at promotion, holds none.
    chunks: VecDeque<(Bytes, usize)>,
    tail: BytesMut,
    tail_capacity: usize,
    /// Credit held: the allocation size of every chunk and of the tail.
    charged: usize,
}

/// Credit reserved for one owned allocation; returned on drop unless used.
struct Reservation {
    shared: Arc<Shared>,
    bytes: usize,
}
impl Drop for Reservation {
    fn drop(&mut self) {
        self.shared.credit.add_permits(self.bytes);
    }
}

impl Buffer {
    fn new(shared: Arc<Shared>) -> Self {
        Self {
            shared,
            chunks: VecDeque::new(),
            tail: BytesMut::new(),
            tail_capacity: 0,
            charged: 0,
        }
    }
    /// Wait for credit for one more allocation (back-pressure, no idle clock).
    async fn reserve(&self) -> Result<Reservation> {
        self.shared
            .credit
            .acquire_many(COALESCE_BYTES as u32)
            .await
            .map_err(|_| Error::new(Category::InternalFailure))?
            .forget();
        Ok(Reservation {
            shared: self.shared.clone(),
            bytes: COALESCE_BYTES,
        })
    }
    /// Copy from the front of `view` into the free tail and at most one new
    /// allocation charged to `reservation`; the rest of `view` stays uncopied.
    /// `remaining` is the declared number of body bytes not yet copied.
    fn push(&mut self, mut reservation: Reservation, view: &mut Bytes, remaining: Option<u64>) {
        let mut remaining = remaining;
        let mut charge = 0;
        while !view.is_empty() {
            if self.tail.len() == self.tail_capacity {
                if charge > 0 {
                    break;
                }
                self.seal();
                let capacity = remaining
                    .map_or(COALESCE_BYTES, |r| (r as usize).clamp(1, COALESCE_BYTES))
                    .min(reservation.bytes);
                self.tail = BytesMut::with_capacity(capacity);
                self.tail_capacity = capacity;
                charge = capacity;
            }
            let n = view.len().min(self.tail_capacity - self.tail.len());
            self.tail.extend_from_slice(&view.split_to(n));
            remaining = remaining.map(|r| r.saturating_sub(n as u64));
        }
        reservation.bytes -= charge;
        drop(reservation);
        if charge > 0 {
            self.charged += charge;
            self.shared.prefetch(charge, 0, 0);
        }
    }
    fn seal(&mut self) {
        if !self.tail.is_empty() {
            let tail = std::mem::take(&mut self.tail).freeze();
            self.chunks.push_back((tail, self.tail_capacity));
        }
        self.tail_capacity = 0;
    }
    /// Seal the tail and append an uncopied rest of a library fragment.
    fn finish(&mut self, view: Bytes) {
        self.seal();
        if !view.is_empty() {
            self.chunks.push_back((view, 0));
        }
    }
    /// The next chunk in order and the storage it retains; its credit returns
    /// to the query.
    fn pop(&mut self) -> Option<(Bytes, usize)> {
        self.seal();
        let (bytes, charged) = self.chunks.pop_front()?;
        if charged > 0 {
            self.charged -= charged;
            self.shared.release(charged);
        }
        let storage = charged.max(bytes.len());
        Some((bytes, storage))
    }
}
impl Drop for Buffer {
    fn drop(&mut self) {
        if self.charged > 0 {
            self.shared.release(self.charged);
        }
    }
}

/// A response head that is either a retry-eligible status or fully validated.
enum Head {
    Transient(Option<Duration>),
    Valid {
        expected: Option<u64>,
        validator: Validator,
    },
}

/// Stateless per-response validation, identical for current and prefetched blocks.
fn check_head(
    response: &Response,
    range: Option<(u64, u64)>,
    identity: Option<&(String, u64)>,
) -> Result<Head> {
    if transient_status(response) {
        return Ok(Head::Transient(server_wait(response)));
    }
    status(response)?;
    network::identity(response)?;
    let length = network::length(response)?;
    let expected = if let Some((a, b)) = range {
        if response.status() != 206 {
            return err(Category::ResponseInvalid);
        }
        let cr = response
            .headers()
            .get("content-range")
            .and_then(|h| h.to_str().ok())
            .ok_or(Error::new(Category::ResponseInvalid))?;
        let (prefix, total) = cr
            .split_once('/')
            .ok_or(Error::new(Category::ResponseInvalid))?;
        if prefix != format!("bytes {a}-{b}")
            || (total != "*" && total.parse::<u64>().ok().is_none_or(|n| n <= b))
            || length.is_some_and(|n| n != b - a + 1)
        {
            return err(Category::ResponseInvalid);
        }
        if let Some((etag, expected_total)) = identity
            && (total != expected_total.to_string()
                || length != Some(b - a + 1)
                || response.headers().get_all("content-range").iter().count() != 1
                || response.headers().get_all("etag").iter().count() != 1
                || header(response, "etag").as_deref() != Some(etag.as_str()))
        {
            return err(Category::ResponseInvalid);
        }
        Some(b - a + 1)
    } else {
        if response.status() != 200 {
            return err(Category::ResponseInvalid);
        }
        length
    };
    Ok(Head::Valid {
        expected,
        validator: (header(response, "etag"), header(response, "last-modified")),
    })
}

type Request = (Url, HeaderMap, Option<(u64, u64)>, Option<(String, u64)>);

/// RFC 0008 prefetch task for one block. It never retries: a retry-eligible
/// failure is returned for the reader to retry in ticket order, and a terminal
/// failure fails the query at once, which cancels every sibling.
async fn prefetch(
    shared: Arc<Shared>,
    config: Arc<Configuration>,
    transport: Arc<network::Transport>,
    request: Request,
    promote: CancellationToken,
) -> Outcome {
    let cancel = shared.cancel.clone();
    tokio::select! { biased;
        _ = cancel.cancelled() => Outcome::Failed(
            lock(&shared.report).error.clone().unwrap_or(Error::new(Category::Cancelled)),
        ),
        outcome = fetch(&shared, &config, &transport, request, &promote) => {
            if let Outcome::Failed(error) = &outcome {
                shared.fail(error.clone());
            }
            outcome
        }
    }
}

async fn fetch(
    shared: &Arc<Shared>,
    config: &Configuration,
    transport: &network::Transport,
    (url, headers, range, identity): Request,
    promote: &CancellationToken,
) -> Outcome {
    // No head-wait clock here: it starts when the block becomes current.
    let mut response = match transport.get(config, url, headers, false, None).await {
        Ok(response) => response,
        Err(e) if e.category == Category::TransportFailed => {
            return Outcome::Retry {
                wait: None,
                validator: None,
            };
        }
        Err(e) => return Outcome::Failed(e),
    };
    let (expected, validator) = match check_head(&response, range, identity.as_ref()) {
        Ok(Head::Transient(wait)) => {
            drop(response);
            return Outcome::Retry {
                wait,
                validator: None,
            };
        }
        Ok(Head::Valid {
            expected,
            validator,
        }) => (expected, validator),
        Err(e) => return Outcome::Failed(e),
    };
    let mut buffer = Buffer::new(shared.clone());
    let mut received = 0u64;
    let mut complete = false;
    // The current library fragment, not yet copied. It is the only library
    // view a task holds; the library is polled again only once it is empty.
    let mut view = Bytes::new();
    loop {
        if view.is_empty() {
            // The idle clock runs only while waiting for network data.
            let chunk = tokio::select! { biased;
                _ = promote.cancelled() => break,
                chunk = tokio::time::timeout(config.limits.idle_timeout, response.chunk()) => chunk,
            };
            match chunk {
                Err(_) => return Outcome::Failed(Error::new(Category::DeadlineExceeded)),
                Ok(Ok(Some(bytes))) => {
                    received += bytes.len() as u64;
                    if expected.is_some_and(|n| received > n) {
                        return Outcome::Failed(Error::new(Category::ResponseInvalid));
                    }
                    shared.prefetch(0, 0, bytes.len());
                    view = bytes;
                }
                Ok(Ok(None)) => {
                    if expected.is_some_and(|n| received != n) {
                        return Outcome::Failed(Error::new(Category::ResponseInvalid));
                    }
                    complete = true;
                    break;
                }
                Ok(Err(e)) => {
                    if e.is_timeout() {
                        return Outcome::Failed(Error::new(Category::DeadlineExceeded));
                    }
                    // A declared length failure is a validation failure, never a replay.
                    if expected.is_some() {
                        return Outcome::Failed(Error::new(Category::ResponseInvalid));
                    }
                    // Nothing of this block was delivered; the buffer is discarded.
                    return Outcome::Retry {
                        wait: None,
                        validator: Some(validator),
                    };
                }
            }
            continue;
        }
        // Credit for at most one more owned allocation (back-pressure).
        let reservation = tokio::select! { biased;
            _ = promote.cancelled() => break,
            reservation = buffer.reserve() => match reservation {
                Ok(reservation) => reservation,
                Err(e) => return Outcome::Failed(e),
            },
        };
        // Declared bytes not yet copied, the rest of the view included.
        let remaining = expected.map(|n| n - (received - view.len() as u64));
        buffer.push(reservation, &mut view, remaining);
    }
    // An uncopied rest of a fragment goes to the reader after the chunks.
    buffer.finish(view);
    Outcome::Ready(Box::new(Fetched {
        // A complete response has already released its socket.
        response: (!complete).then_some(response),
        buffer,
        expected,
        validator,
    }))
}

struct Reader {
    query: Option<Query>,
    blocks: Option<VecDeque<Block>>,
    current: Option<Response>,
    pending: Bytes,
    // A sliced Bytes view retains the whole accepted fragment allocation extent.
    pending_storage_bytes: usize,
    accepted: u64,
    exposed: bool,
    block_received: u64,
    attempts: usize,
    validator: Option<Validator>,
    expected: Option<u64>,
    /// Ticket position of the current (front) block.
    head_index: u64,
    /// RFC 0008: blocks requested ahead of the current one, in ticket order.
    slots: VecDeque<Slot>,
    /// Fragments of the current block that arrived during prefetch.
    buffered: Option<Buffer>,
    /// The current block's whole body arrived during prefetch.
    head_done: bool,
    /// Prefetch credit taken from the payload window; zero disables prefetch.
    credit: usize,
}
impl Reader {
    fn inline_bytes(&self) -> usize {
        self.blocks
            .as_ref()
            .into_iter()
            .flatten()
            .map(|block| match block {
                Block::Inline(data) => data.len(),
                _ => 0,
            })
            .sum()
    }
    fn retained_payload(&self) -> usize {
        self.pending_storage_bytes + self.inline_bytes()
    }
    /// RFC 0008: enable prefetch for a ticket with at least two HTTP blocks if
    /// the window still leaves a current-block reserve after inline data.
    fn enable_prefetch(&mut self, config: &Configuration, shared: &Shared) {
        let http = self
            .blocks
            .iter()
            .flatten()
            .filter(|b| matches!(b, Block::Http { .. }))
            .count();
        let credit = (PAYLOAD_WINDOW - MAX_CHUNK)
            .saturating_sub(self.inline_bytes() + HEAD_FRAGMENT_RESERVE)
            .min(PREFETCH_BYTES);
        if config.limits.parallel_ranges > 1 && http > 1 && credit >= MIN_PREFETCH_BYTES {
            self.credit = credit;
            shared.grant(credit);
        }
    }
    /// Request the HTTP blocks among the first `parallel_ranges` HTTP blocks
    /// that are not current and not yet requested. Requests in flight per
    /// query therefore never exceed `parallel_ranges`.
    fn fill_window(&mut self, owner: &Owner, shared: &Arc<Shared>) {
        if self.credit == 0 {
            return;
        }
        let Some(blocks) = self.blocks.as_ref() else {
            return;
        };
        let mut http = 0;
        for (offset, block) in blocks.iter().enumerate() {
            let Block::Http {
                url,
                headers,
                range,
                identity,
            } = block
            else {
                continue;
            };
            http += 1;
            if http > owner.config.limits.parallel_ranges {
                break;
            }
            let index = self.head_index + offset as u64;
            if offset == 0 || self.slots.iter().any(|s| s.index == index) {
                continue;
            }
            let promote = CancellationToken::new();
            let task = tokio::spawn(tracked(
                shared,
                prefetch(
                    shared.clone(),
                    owner.config.clone(),
                    owner.transport.clone(),
                    (
                        url.clone(),
                        headers.clone(),
                        *range,
                        identity.as_deref().cloned(),
                    ),
                    promote.clone(),
                ),
            ));
            self.slots.push_back(Slot {
                index,
                promote,
                task: AbortOnDrop(task),
            });
        }
    }
    /// Make the current block's prefetched request the reader's own.
    async fn promote(&mut self, config: &Configuration, shared: &Shared) -> Result<()> {
        let mut slot = self.slots.pop_front().expect("current slot");
        slot.promote.cancel();
        // The head-wait idle clock starts now. A task that is buffering
        // returns at once; one still waiting for its response head (on any
        // remaining redirect hop) gets one idle timeout from here. If this
        // future is dropped, the slot aborts the task and close still waits
        // for it through the query's task tracker.
        let outcome = tokio::time::timeout(config.limits.idle_timeout, &mut slot.task.0)
            .await
            .map_err(|_| Error::new(Category::DeadlineExceeded))?
            .map_err(|_| Error::new(Category::InternalFailure))?;
        // The prefetched request is this block's first counted attempt.
        self.attempts = 1;
        match outcome {
            Outcome::Ready(fetched) => {
                self.accept_head(config, fetched.expected, fetched.validator)?;
                self.head_done = fetched.response.is_none();
                self.current = fetched.response;
                self.buffered = Some(fetched.buffer);
                Ok(())
            }
            Outcome::Retry { wait, validator } => {
                if validator.is_some() {
                    self.validator = validator;
                }
                self.retry(shared, wait).await
            }
            Outcome::Failed(error) => Err(error),
        }
    }
    /// Query-state checks for a validated head of the current block.
    fn accept_head(
        &mut self,
        config: &Configuration,
        expected: Option<u64>,
        validator: Validator,
    ) -> Result<()> {
        self.expected = expected;
        if self
            .expected
            .is_some_and(|n| n > config.limits.result_bytes - self.accepted)
        {
            return err(Category::ResourceLimit);
        }
        if let Some(old) = &self.validator {
            if (old.0.is_some() && old.0 != validator.0)
                || (old.1.is_some() && old.1 != validator.1)
            {
                return err(Category::ResponseInvalid);
            }
        } else {
            self.validator = Some(validator);
        }
        Ok(())
    }
    /// Accept one fragment of the current block as the pending output.
    fn accept_fragment(
        &mut self,
        config: &Configuration,
        shared: &Shared,
        bytes: Bytes,
        storage: usize,
    ) -> Result<()> {
        shared.payload(self.retained_payload(), 0, bytes.len());
        // Library body fragments are not public chunk boundaries. Reserve space
        // for remaining inline bytes, one owned public read copy and any
        // prefetch credit in the draft 2 MiB payload window.
        let inline_bytes = self.inline_bytes();
        if bytes.len() > (PAYLOAD_WINDOW - MAX_CHUNK).saturating_sub(inline_bytes + self.credit) {
            return err(Category::ResourceLimit);
        }
        self.accepted = self
            .accepted
            .checked_add(bytes.len() as u64)
            .ok_or(Error::new(Category::ResourceLimit))?;
        self.block_received += bytes.len() as u64;
        if self.accepted > config.limits.result_bytes
            || self.expected.is_some_and(|n| self.block_received > n)
        {
            return err(if self.accepted > config.limits.result_bytes {
                Category::ResourceLimit
            } else {
                Category::ResponseInvalid
            });
        }
        self.pending_storage_bytes = storage;
        self.pending = bytes;
        shared.payload(self.retained_payload(), 0, 0);
        Ok(())
    }
    fn advance(&mut self) {
        self.blocks.as_mut().expect("validated blocks").pop_front();
        self.head_index += 1;
        self.reset_block();
    }
    async fn read(&mut self, owner: &Owner, shared: &Arc<Shared>, max: usize) -> Result<Vec<u8>> {
        let (config, transport) = (&*owner.config, &*owner.transport);
        if self.blocks.is_none() {
            shared.state(State::Ticketing);
            // One phase budget covers all attempts, body reads, parsing and waits.
            self.blocks = Some(
                tokio::time::timeout(
                    config.limits.ticket_timeout,
                    self.ticket(config, transport, shared),
                )
                .await
                .map_err(|_| Error::new(Category::DeadlineExceeded))??
                .into(),
            );
            self.enable_prefetch(config, shared);
            shared.payload(self.retained_payload(), 0, 0);
            shared.state(State::Fetching);
        } else {
            shared.state(State::Fetching);
        }
        loop {
            if !self.pending.is_empty() {
                let output = self.pending.split_to(max.min(self.pending.len())).to_vec();
                shared.payload(self.retained_payload(), output.len(), 0);
                return Ok(output);
            }
            // An empty Bytes view may still retain its entire prior allocation.
            // Release it before awaiting the next library-owned HTTP fragment.
            self.pending = Bytes::new();
            self.pending_storage_bytes = 0;
            shared.payload(self.retained_payload(), 0, 0);
            // Prefetched fragments of the current block come first, in order.
            if let Some(buffer) = self.buffered.as_mut() {
                if let Some((bytes, storage)) = buffer.pop() {
                    self.accept_fragment(config, shared, bytes, storage)?;
                    continue;
                }
                self.buffered = None;
            }
            if self.head_done {
                if self.expected.is_some_and(|n| self.block_received != n) {
                    return err(Category::ResponseInvalid);
                }
                self.advance();
                continue;
            }
            if let Some(response) = self.current.as_mut() {
                // Start the idle clock for this active poll, excluding caller pauses.
                let chunk = tokio::time::timeout(config.limits.idle_timeout, response.chunk())
                    .await
                    .map_err(|_| Error::new(Category::DeadlineExceeded))?;
                match chunk {
                    Ok(Some(bytes)) => {
                        let storage = bytes.len();
                        self.accept_fragment(config, shared, bytes, storage)?
                    }
                    Ok(None) => {
                        if self.expected.is_some_and(|n| self.block_received != n) {
                            return err(Category::ResponseInvalid);
                        }
                        self.current = None;
                        self.advance();
                    }
                    Err(error) => {
                        if error.is_timeout() {
                            return err(Category::DeadlineExceeded);
                        }
                        // A declared length failure is a validation failure, never a replay.
                        if self.expected.is_some() {
                            return err(Category::ResponseInvalid);
                        }
                        let error = network::classify(error);
                        if self.exposed {
                            return Err(error);
                        }
                        self.current = None;
                        self.accepted -= self.block_received;
                        self.block_received = 0;
                        self.retry(shared, None).await?;
                    }
                }
                continue;
            }
            self.fill_window(owner, shared);
            if self
                .slots
                .front()
                .is_some_and(|s| s.index == self.head_index)
            {
                self.promote(config, shared).await?;
                continue;
            }
            let Some(block) = self.blocks.as_mut().and_then(VecDeque::front_mut) else {
                shared.state(State::Draining);
                return Ok(Vec::new());
            };
            match block {
                Block::Inline(bytes) => {
                    if self.accepted + bytes.len() as u64 > config.limits.result_bytes {
                        return err(Category::ResourceLimit);
                    }
                    self.accepted += bytes.len() as u64;
                    self.pending = std::mem::take(bytes);
                    self.pending_storage_bytes = self.pending.len();
                    self.advance();
                    shared.payload(self.retained_payload(), 0, 0);
                }
                Block::Http {
                    url,
                    headers,
                    range,
                    identity,
                } => {
                    self.attempts += 1;
                    let response = transport
                        .get(
                            config,
                            url.clone(),
                            headers.clone(),
                            false,
                            Some(config.limits.idle_timeout),
                        )
                        .await;
                    let response = match response {
                        Ok(r) => r,
                        Err(e) if e.category == Category::TransportFailed && !self.exposed => {
                            self.retry(shared, None).await?;
                            continue;
                        }
                        Err(e) => return Err(e),
                    };
                    match check_head(&response, *range, identity.as_deref())? {
                        Head::Transient(wait) => {
                            drop(response);
                            self.retry(shared, wait).await?;
                        }
                        Head::Valid {
                            expected,
                            validator,
                        } => {
                            self.accept_head(config, expected, validator)?;
                            self.current = Some(response);
                        }
                    }
                }
            }
        }
    }
    async fn ticket(
        &self,
        config: &Configuration,
        transport: &network::Transport,
        shared: &Shared,
    ) -> Result<Vec<Block>> {
        let url = self
            .query
            .as_ref()
            .ok_or(Error::new(Category::InvalidState))?
            .url(&config.service)?;
        for attempt in 1..=3 {
            let response = transport
                .get(
                    config,
                    url.clone(),
                    HeaderMap::new(),
                    true,
                    Some(config.limits.idle_timeout),
                )
                .await;
            let response = match response {
                Ok(response) => response,
                Err(error) if error.category == Category::TransportFailed => {
                    retry_wait(shared, attempt, None, State::Ticketing).await?;
                    continue;
                }
                Err(error) => return Err(error),
            };
            if transient_status(&response) {
                let wait = server_wait(&response);
                // Release the unsuccessful response before waiting or retrying.
                drop(response);
                retry_wait(shared, attempt, wait, State::Ticketing).await?;
                continue;
            }
            match ticket_body(config, response).await {
                Ok(bytes) => return ticket::parse(&bytes),
                Err(error) if error.category == Category::TransportFailed => {
                    retry_wait(shared, attempt, None, State::Ticketing).await?;
                }
                Err(error) => return Err(error),
            }
        }
        err(Category::TransportFailed)
    }
    fn reset_block(&mut self) {
        self.exposed = false;
        self.block_received = 0;
        self.attempts = 0;
        self.validator = None;
        self.expected = None;
        self.buffered = None;
        self.head_done = false;
    }
    async fn retry(&self, shared: &Shared, server_wait: Option<Duration>) -> Result<()> {
        if self.exposed {
            return err(Category::TransportFailed);
        }
        retry_wait(shared, self.attempts, server_wait, State::Fetching).await
    }
}

async fn ticket_body(config: &Configuration, mut response: Response) -> Result<Vec<u8>> {
    status(&response)?;
    network::identity(&response)?;
    if response.status() != 200 {
        return err(Category::ResponseInvalid);
    }
    let expected = network::length(&response)?;
    if expected.is_some_and(|n| n > config.limits.ticket_bytes as u64) {
        return err(Category::ResourceLimit);
    }
    let mut data = Vec::new();
    loop {
        let chunk = tokio::time::timeout(config.limits.idle_timeout, response.chunk())
            .await
            .map_err(|_| Error::new(Category::DeadlineExceeded))?;
        match chunk {
            Ok(Some(chunk)) => {
                if data.len() + chunk.len() > config.limits.ticket_bytes {
                    return err(Category::ResourceLimit);
                }
                data.extend_from_slice(&chunk);
            }
            Ok(None) => break,
            // A declared-length violation is not an eligible transient.
            Err(_) if expected.is_some() => return err(Category::ResponseInvalid),
            Err(error) => return Err(network::classify(error)),
        }
    }
    if expected.is_some_and(|n| n != data.len() as u64) {
        return err(Category::ResponseInvalid);
    }
    Ok(data)
}

async fn retry_wait(
    shared: &Shared,
    attempts: usize,
    server_wait: Option<Duration>,
    target: State,
) -> Result<()> {
    if attempts >= 3 {
        return err(Category::TransportFailed);
    }
    shared.state(State::RetryWait);
    // The phase/overall timeout and outer select also bound and cancel this wait.
    let wait = server_wait.unwrap_or(Duration::from_secs(attempts.max(1) as u64));
    let until = tokio::time::Instant::now()
        .checked_add(wait)
        .ok_or(Error::new(Category::DeadlineExceeded))?;
    tokio::time::sleep_until(until).await;
    // Count an admitted new attempt, not an interrupted retry wait.
    let mut report = lock(&shared.report);
    if let Some(error) = &report.error {
        return Err(error.clone());
    }
    report.retries += 1;
    report.state = target;
    Ok(())
}

fn transient_status(response: &Response) -> bool {
    matches!(response.status().as_u16(), 429 | 500 | 502 | 503 | 504)
}
fn server_wait(response: &Response) -> Option<Duration> {
    response
        .headers()
        .get("retry-after")
        .and_then(|s| s.to_str().ok())
        .and_then(retry_after)
}
fn status(response: &Response) -> Result<()> {
    match response.status().as_u16() {
        401 | 403 => err(Category::AccessDenied),
        200 | 206 => Ok(()),
        _ => err(Category::ResponseInvalid),
    }
}
fn header(r: &Response, key: &str) -> Option<String> {
    r.headers()
        .get(key)
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned)
}
fn retry_after(s: &str) -> Option<Duration> {
    s.parse::<u64>().ok().map(Duration::from_secs).or_else(|| {
        httpdate::parse_http_date(s)
            .ok()
            .map(|t| t.duration_since(SystemTime::now()).unwrap_or_default())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Destination;
    use std::sync::Barrier;

    fn local() -> (Client, Stream) {
        let mut config = Configuration::new(
            "https://synthetic.invalid/reads/",
            vec![
                Destination::new(
                    "https://synthetic.invalid",
                    vec!["127.0.0.1".parse().unwrap()],
                )
                .unwrap(),
            ],
        )
        .unwrap();
        config.limits.cleanup_timeout = Duration::from_millis(20);
        config.limits.max_queries = 1;
        let client = Client::new(config).unwrap();
        let stream = client.open(Query::new("s", "chr", 0, 1).unwrap()).unwrap();
        lock(&stream.inner.reader).blocks =
            Some(VecDeque::from([Block::Inline(Bytes::from_static(b"AB"))]));
        stream.inner.shared.state(State::Fetching);
        (client, stream)
    }

    #[test]
    fn cleanup_timeout_keeps_the_slot_and_can_be_retried() {
        let (client, stream) = local();
        let reader = lock(&stream.inner.reader);
        assert_eq!(
            stream.close().unwrap_err().category,
            Category::CleanupTimeout
        );
        let report = stream.result();
        assert_eq!(report.cleanup, Cleanup::InProgress);
        assert!(!report.cleanup_complete);
        assert_eq!(
            report.cleanup_error.unwrap().category,
            Category::CleanupTimeout
        );
        assert_eq!(
            client
                .open(Query::new("s", "chr", 0, 1).unwrap())
                .err()
                .unwrap()
                .category,
            Category::ResourceLimit
        );
        drop(reader);
        stream.close().unwrap();
        assert_eq!(stream.result().cleanup, Cleanup::Complete);
        assert!(stream.result().cleanup_error.is_none());
        assert_eq!(stream.result().state, State::Cancelled);
        let next = client.open(Query::new("s", "chr", 0, 1).unwrap()).unwrap();
        next.close().unwrap();
    }

    #[test]
    fn competing_close_obeys_its_own_cleanup_budget() {
        let (_client, stream) = local();
        let cleanup = lock(&stream.inner.cleanup);
        assert_eq!(
            stream.close().unwrap_err().category,
            Category::CleanupTimeout
        );
        assert_eq!(stream.result().cleanup, Cleanup::InProgress);
        drop(cleanup);
        stream.close().unwrap();
        assert_eq!(stream.result().cleanup, Cleanup::Complete);
    }

    #[test]
    fn reader_panic_becomes_sanitized_failure_and_remains_closable() {
        let (_client, stream) = local();
        stream.inner.hooks.panic_read.store(true, Ordering::SeqCst);
        assert_eq!(
            stream.read_chunk(8).unwrap_err().category,
            Category::InternalFailure
        );
        assert_eq!(stream.result().state, State::Failed);
        assert!(!stream.result().may_have_partial_output);
        assert_eq!(
            stream.read_chunk(8).unwrap_err().category,
            Category::InternalFailure
        );
        stream.close().unwrap();
        assert_eq!(stream.result().cleanup, Cleanup::Complete);
        assert_eq!(
            stream.result().error.unwrap().category,
            Category::InternalFailure
        );
    }

    #[test]
    fn partial_reads_account_for_the_entire_retained_storage_and_output_copy() {
        let (_client, stream) = local();
        assert_eq!(stream.read_chunk(1).unwrap(), b"A");
        let memory = stream.result().memory;
        assert_eq!(memory.current_payload_bytes, 2);
        assert_eq!(memory.peak_payload_bytes, 3);
        assert_eq!(memory.rust_output_copy_bytes, 1);
        assert_eq!(stream.read_chunk(1).unwrap(), b"B");
        // An empty slice still retains the original two-byte backing storage.
        assert_eq!(stream.result().memory.current_payload_bytes, 2);
        assert!(stream.read_chunk(1).unwrap().is_empty());
        assert_eq!(stream.result().memory.current_payload_bytes, 0);
        assert_eq!(stream.result().memory.rust_output_copy_bytes, 2);
        stream.close().unwrap();
    }

    #[test]
    fn watchdog_join_failure_is_separate_from_the_transport_outcome() {
        let (_client, stream) = local();
        let old = lock(&stream.inner.watchdog).take().unwrap();
        old.abort();
        stream.inner.owner.runtime.block_on(async {
            let _ = old.await;
        });
        let failed = stream
            .inner
            .owner
            .runtime
            .spawn(async { panic!("injected worker failure") });
        lock(&stream.inner.watchdog).replace(failed);
        assert_eq!(
            stream.close().unwrap_err().category,
            Category::InternalFailure
        );
        assert_eq!(stream.result().state, State::Cancelled);
        assert_eq!(stream.result().cleanup, Cleanup::Failed);
        assert_eq!(
            stream.result().cleanup_error.unwrap().category,
            Category::InternalFailure
        );
        stream.close().unwrap();
        assert_eq!(stream.result().cleanup, Cleanup::Complete);
    }

    fn gate() -> (Arc<Barrier>, Arc<Barrier>, Box<dyn FnOnce() + Send>) {
        let arrived = Arc::new(Barrier::new(2));
        let resume = Arc::new(Barrier::new(2));
        let (a, r) = (arrived.clone(), resume.clone());
        (
            arrived,
            resume,
            Box::new(move || {
                a.wait();
                r.wait();
            }),
        )
    }

    #[test]
    fn cancellation_before_handoff_prevents_new_exposure() {
        let (_client, stream) = local();
        let (arrived, resume, hook) = gate();
        lock(&stream.inner.hooks.before_handoff).replace(hook);
        let reader = stream.clone();
        let task = thread::spawn(move || reader.read_chunk(8));
        arrived.wait();
        stream.cancel();
        resume.wait();
        assert_eq!(
            task.join().unwrap().unwrap_err().category,
            Category::Cancelled
        );
        assert_eq!(stream.result().bytes_delivered, 0);
        assert!(!stream.result().may_have_partial_output);
        stream.close().unwrap();
    }

    #[test]
    fn a_committed_handoff_can_finish_after_cancellation_is_observed() {
        let (_client, stream) = local();
        let (arrived, resume, hook) = gate();
        lock(&stream.inner.hooks.after_handoff).replace(hook);
        let reader = stream.clone();
        let task = thread::spawn(move || reader.read_chunk(8));
        arrived.wait();
        stream.cancel();
        assert_eq!(stream.result().bytes_delivered, 2);
        assert!(stream.result().may_have_partial_output);
        resume.wait();
        assert_eq!(task.join().unwrap().unwrap(), b"AB");
        assert_eq!(
            stream.read_chunk(8).unwrap_err().category,
            Category::Cancelled
        );
        stream.close().unwrap();
    }

    #[test]
    fn prefetch_credit_applies_back_pressure_and_charges_whole_allocations() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let shared = Arc::new(Shared::new(UpstreamProfile::HtsgetBamRegional));
        shared.grant(PREFETCH_BYTES);
        runtime.block_on(async {
            let mut a = Buffer::new(shared.clone());
            let mut b = Buffer::new(shared.clone());
            let mut held = Vec::new();
            for _ in 0..PREFETCH_BYTES / COALESCE_BYTES {
                held.push(a.reserve().await.unwrap());
            }
            // Open reservations exhaust the credit: one more waits.
            let blocked = tokio::time::timeout(Duration::from_millis(20), b.reserve()).await;
            assert!(blocked.is_err());
            // Undeclared length: one whole allocation is charged for 1000 bytes.
            let mut view = Bytes::from(vec![1; 1000]);
            a.push(held.pop().unwrap(), &mut view, None);
            assert!(view.is_empty());
            held.clear();
            assert_eq!(
                shared.credit.available_permits(),
                PREFETCH_BYTES - COALESCE_BYTES
            );
            // A large fragment is copied one allocation per reservation; the
            // declared remainder sizes the last allocation exactly.
            let mut view = Bytes::from(vec![2; 300_000]);
            let mut steps = 0;
            while !view.is_empty() {
                let reservation = b.reserve().await.unwrap();
                let remaining = view.len() as u64;
                b.push(reservation, &mut view, Some(remaining));
                steps += 1;
            }
            assert_eq!(steps, 300_000_usize.div_ceil(COALESCE_BYTES));
            assert_eq!(b.charged, 300_000);
            assert_eq!(
                shared.credit.available_permits(),
                PREFETCH_BYTES - COALESCE_BYTES - 300_000
            );
            // One reservation fills the free tail and one new allocation; the
            // rest of the fragment stays an uncopied view and is handed over
            // after the owned chunks without holding credit.
            let reservation = a.reserve().await.unwrap();
            let mut view = Bytes::from(vec![3; 2 * COALESCE_BYTES]);
            a.push(reservation, &mut view, None);
            assert_eq!(view.len(), 1000);
            a.finish(view);
            let (first, storage) = a.pop().unwrap();
            assert_eq!((first.len(), storage), (COALESCE_BYTES, COALESCE_BYTES));
            assert_eq!(first[999..1001], [1, 3]);
            let (second, storage) = a.pop().unwrap();
            assert_eq!((second.len(), storage), (COALESCE_BYTES, COALESCE_BYTES));
            let (rest, storage) = a.pop().unwrap();
            assert_eq!((rest.len(), storage), (1000, 1000));
            assert!(a.pop().is_none());
            drop(b);
            assert_eq!(shared.credit.available_permits(), PREFETCH_BYTES);
        });
        let memory = lock(&shared.report).memory.clone();
        assert_eq!(memory.current_payload_bytes, 0);
        assert_eq!(
            memory.peak_prefetch_bytes,
            (2 * COALESCE_BYTES + 300_000) as u64
        );
    }

    /// Fill the whole credit with owned allocations and arrange that, right
    /// after the next credit release, another task takes the returned credit
    /// and charges a 10,000-byte allocation (a short declared remainder, like
    /// the last block of a ticket). Returns the full buffer and the charge the
    /// other task observed.
    fn full_credit_with_a_racing_charge(shared: &Arc<Shared>) -> (Buffer, Arc<AtomicUsize>) {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .unwrap();
        let full = runtime.block_on(async {
            let mut full = Buffer::new(shared.clone());
            for i in 0..PREFETCH_BYTES / COALESCE_BYTES {
                let reservation = full.reserve().await.unwrap();
                let mut view = Bytes::from(vec![i as u8; COALESCE_BYTES]);
                full.push(reservation, &mut view, None);
                assert!(view.is_empty());
            }
            full
        });
        assert_eq!(shared.prefetched.load(Ordering::SeqCst), PREFETCH_BYTES);
        assert_eq!(shared.credit.available_permits(), 0);
        let observed = Arc::new(AtomicUsize::new(usize::MAX));
        let (seen, other) = (observed.clone(), shared.clone());
        *lock(&shared.after_release) = Some(Box::new(move || {
            other
                .credit
                .try_acquire_many(COALESCE_BYTES as u32)
                .expect("released credit is available")
                .forget();
            let mut later = Buffer::new(other.clone());
            let mut view = Bytes::from(vec![9; 10_000]);
            let reservation = Reservation {
                shared: other.clone(),
                bytes: COALESCE_BYTES,
            };
            later.push(reservation, &mut view, Some(10_000));
            seen.store(other.prefetched.load(Ordering::SeqCst), Ordering::SeqCst);
        }));
        (full, observed)
    }

    #[test]
    fn a_charge_made_with_released_credit_never_overlaps_the_released_charge() {
        // Promotion hands a chunk to the reader (pop) while a later block's
        // task waits for credit; the CI failure counted 524,288 + 10,000.
        let shared = Arc::new(Shared::new(UpstreamProfile::HtsgetBamRegional));
        shared.grant(PREFETCH_BYTES);
        let (mut full, observed) = full_credit_with_a_racing_charge(&shared);
        let (chunk, storage) = full.pop().unwrap();
        assert_eq!((chunk.len(), storage), (COALESCE_BYTES, COALESCE_BYTES));
        assert_eq!(
            observed.load(Ordering::SeqCst),
            PREFETCH_BYTES - COALESCE_BYTES + 10_000
        );
        drop(full);
        let memory = lock(&shared.report).memory.clone();
        assert_eq!(memory.peak_prefetch_bytes, PREFETCH_BYTES as u64);
        assert!(memory.peak_payload_bytes <= PREFETCH_BYTES as u64);
        assert_eq!(shared.prefetched.load(Ordering::SeqCst), 0);
        assert_eq!(shared.credit.available_permits(), PREFETCH_BYTES);

        // The same order holds when a buffer is dropped (a failed or cancelled
        // block) with its whole charge.
        let shared = Arc::new(Shared::new(UpstreamProfile::HtsgetBamRegional));
        shared.grant(PREFETCH_BYTES);
        let (full, observed) = full_credit_with_a_racing_charge(&shared);
        drop(full);
        assert_eq!(observed.load(Ordering::SeqCst), 10_000);
        let memory = lock(&shared.report).memory.clone();
        assert_eq!(memory.peak_prefetch_bytes, PREFETCH_BYTES as u64);
        assert_eq!(shared.prefetched.load(Ordering::SeqCst), 0);
        assert_eq!(shared.credit.available_permits(), PREFETCH_BYTES);
    }

    /// A library-style fragment: a one-byte view pinning a whole read buffer.
    struct Pinned(Arc<AtomicUsize>, Vec<u8>);
    impl AsRef<[u8]> for Pinned {
        fn as_ref(&self) -> &[u8] {
            &self.1
        }
    }
    impl Drop for Pinned {
        fn drop(&mut self) {
            self.0.fetch_sub(1, Ordering::SeqCst);
        }
    }

    #[test]
    fn prefetched_one_byte_views_retain_no_library_buffer() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let shared = Arc::new(Shared::new(UpstreamProfile::HtsgetBamRegional));
        shared.grant(PREFETCH_BYTES);
        let live = Arc::new(AtomicUsize::new(0));
        let total = 100_000usize;
        runtime.block_on(async {
            let mut buffer = Buffer::new(shared.clone());
            for i in 0..total {
                live.fetch_add(1, Ordering::SeqCst);
                // Each one-byte fragment pins an 8 KiB allocation, like hyper's.
                let mut view =
                    Bytes::from_owner(Pinned(live.clone(), vec![i as u8; 8192])).slice(0..1);
                let reservation = buffer.reserve().await.unwrap();
                buffer.push(reservation, &mut view, Some((total - i) as u64));
                assert!(view.is_empty());
                drop(view);
                assert_eq!(live.load(Ordering::SeqCst), 0, "fragment {i} retained");
            }
            // 100,000 bytes in two exact allocations: 64 KiB and the remainder.
            assert_eq!(buffer.charged, total);
            assert_eq!(shared.credit.available_permits(), PREFETCH_BYTES - total);
            let mut out = Vec::new();
            let mut storages = Vec::new();
            while let Some((chunk, storage)) = buffer.pop() {
                out.extend_from_slice(&chunk);
                storages.push(storage);
            }
            assert_eq!(storages, [COALESCE_BYTES, total - COALESCE_BYTES]);
            assert!(out.iter().enumerate().all(|(i, b)| *b == i as u8));
        });
        assert_eq!(shared.credit.available_permits(), PREFETCH_BYTES);
        assert_eq!(
            lock(&shared.report).memory.peak_prefetch_bytes,
            total as u64
        );
    }

    #[test]
    fn a_retried_close_still_waits_for_an_unconfirmed_prefetch_task() {
        let (_client, stream) = local();
        let shared = stream.inner.shared.clone();
        // A task that cannot observe abort while it blocks its worker. It is
        // deliberately not tracked: only `unjoined` makes a retried close
        // wait for it.
        let started = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let flag = started.clone();
        let task = stream.inner.owner.runtime.spawn(async move {
            flag.store(true, Ordering::SeqCst);
            thread::sleep(Duration::from_millis(300));
            Outcome::Failed(Error::new(Category::Cancelled))
        });
        while !started.load(Ordering::SeqCst) {
            thread::sleep(Duration::from_millis(1));
        }
        lock(&stream.inner.reader).slots.push_back(Slot {
            index: 1,
            promote: CancellationToken::new(),
            task: AbortOnDrop(task),
        });
        assert_eq!(
            stream.close().unwrap_err().category,
            Category::CleanupTimeout
        );
        assert_eq!(lock(&stream.inner.unjoined).len(), 1);
        // A retry before the task ends must not report completion.
        assert_eq!(
            stream.close().unwrap_err().category,
            Category::CleanupTimeout
        );
        assert!(!stream.result().cleanup_complete);
        assert!(shared.tasks.is_empty());
        thread::sleep(Duration::from_millis(350));
        stream.close().unwrap();
        assert_eq!(stream.result().cleanup, Cleanup::Complete);
        assert!(lock(&stream.inner.unjoined).is_empty());
    }

    #[test]
    fn a_panic_in_a_task_without_a_slot_is_reported_by_close() {
        let (_client, stream) = local();
        let shared = stream.inner.shared.clone();
        // Like a promoted task whose slot was dropped: tracked, no handle.
        let ended = stream.inner.owner.runtime.spawn(tracked(&shared, async {
            panic!("synthetic prefetch panic");
        }));
        let joined = stream.inner.owner.runtime.block_on(ended);
        assert!(joined.unwrap_err().is_panic());
        assert!(lock(&stream.inner.reader).slots.is_empty());
        assert_eq!(
            stream.close().unwrap_err().category,
            Category::InternalFailure
        );
        assert!(shared.tasks.is_empty());
    }

    /// Ticket with four range blocks of ten bytes. Block 0 is answered when
    /// `answer_first`; every other data request is held until EOF.
    fn holding_server(answer_first: bool) -> (String, Arc<AtomicUsize>) {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let held = Arc::new(AtomicUsize::new(0));
        let (base, seen) = (origin.clone(), held.clone());
        thread::spawn(move || {
            for socket in listener.incoming() {
                let Ok(mut socket) = socket else { return };
                let (base, seen) = (base.clone(), seen.clone());
                thread::spawn(move || {
                    loop {
                        let mut request = Vec::new();
                        let mut byte = [0];
                        while !request.ends_with(b"\r\n\r\n") {
                            if socket.read(&mut byte).unwrap_or(0) == 0 {
                                return;
                            }
                            request.push(byte[0]);
                        }
                        if request.starts_with(b"GET /reads/") {
                            let urls = (0..4)
                            .map(|i| serde_json::json!({"url": format!("{base}/b{i}"), "headers": {"Range": "bytes=0-9"}}))
                            .collect::<Vec<_>>();
                            let body =
                                serde_json::json!({"htsget": {"format": "BAM", "urls": urls}})
                                    .to_string();
                            let _ = socket.write_all(
                            format!(
                                "HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: {}\r\n\r\n{body}",
                                body.len()
                            )
                            .as_bytes(),
                        );
                            return;
                        } else if answer_first && request.starts_with(b"GET /b0 ") {
                            // Keep-alive: a later request may reuse this socket.
                            let _ = socket.write_all(
                            b"HTTP/1.1 206 Partial Content\r\nContent-Length: 10\r\nContent-Range: bytes 0-9/10\r\n\r\n0123456789",
                        );
                        } else {
                            seen.fetch_add(1, Ordering::SeqCst);
                            while socket.read(&mut byte).unwrap_or(0) > 0 {}
                            seen.fetch_sub(1, Ordering::SeqCst);
                            return;
                        }
                    }
                });
            }
        });
        (origin, held)
    }

    fn holding_client(origin: &str) -> Client {
        let mut config = Configuration::new(
            &format!("{origin}/reads/"),
            vec![Destination::new(origin, vec!["127.0.0.1".parse().unwrap()]).unwrap()],
        )
        .unwrap();
        config.loopback_http_for_tests = true;
        Client::new(config).unwrap()
    }

    fn wait_for(what: &str, condition: impl Fn() -> bool) {
        let end = Instant::now() + Duration::from_secs(5);
        while !condition() {
            assert!(Instant::now() < end, "timed out waiting for {what}");
            thread::sleep(Duration::from_millis(2));
        }
    }

    #[test]
    fn closing_a_parallel_query_ends_every_task_and_connection() {
        let (origin, held) = holding_server(false);
        let client = holding_client(&origin);
        let metrics = client.owner.runtime.metrics();
        let stream = client.open(Query::new("s", "chr", 0, 1).unwrap()).unwrap();
        let shared = stream.inner.shared.clone();
        let reader = stream.clone();
        let task = thread::spawn(move || reader.read_chunk(8));
        wait_for("three held data requests", || {
            held.load(Ordering::SeqCst) == 3
        });
        // Exactly the two prefetch tasks are tracked (block 0 is the reader's).
        assert_eq!(shared.tasks.len(), 2);
        stream.cancel();
        assert_eq!(
            task.join().unwrap().unwrap_err().category,
            Category::Cancelled
        );
        stream.close().unwrap();
        // Close returned only after every prefetch task ended.
        assert!(shared.tasks.is_empty());
        assert!(lock(&stream.inner.unjoined).is_empty());
        assert!(lock(&stream.inner.reader).slots.is_empty());
        assert_eq!(stream.result().memory.current_payload_bytes, 0);
        client.close().unwrap();
        // hyper's connection tasks end asynchronously once their sockets drop.
        wait_for("no runtime task and no held request", || {
            metrics.num_alive_tasks() == 0 && held.load(Ordering::SeqCst) == 0
        });
    }

    #[test]
    fn close_waits_for_a_task_whose_promotion_was_interrupted() {
        let (origin, held) = holding_server(true);
        let client = holding_client(&origin);
        let stream = client.open(Query::new("s", "chr", 0, 1).unwrap()).unwrap();
        let shared = stream.inner.shared.clone();
        assert_eq!(stream.read_chunk(64).unwrap(), b"0123456789");
        // The next read promotes block 1, whose response head is held.
        let reader = stream.clone();
        let task = thread::spawn(move || reader.read_chunk(64));
        wait_for("blocks 1-3 requested", || held.load(Ordering::SeqCst) == 3);
        wait_for("the reader awaiting promotion", || {
            stream.inner.reader.try_lock().is_err() && shared.tasks.len() == 3
        });
        thread::sleep(Duration::from_millis(50));
        // Cancelling drops the read future and with it the popped slot.
        stream.cancel();
        assert_eq!(
            task.join().unwrap().unwrap_err().category,
            Category::Cancelled
        );
        assert_eq!(lock(&stream.inner.reader).slots.len(), 2);
        stream.close().unwrap();
        assert_eq!(stream.result().cleanup, Cleanup::Complete);
        // Including the promoted task, which no slot referenced any more.
        assert!(shared.tasks.is_empty());
        client.close().unwrap();
        wait_for("held requests closed", || held.load(Ordering::SeqCst) == 0);
    }
}
