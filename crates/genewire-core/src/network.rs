use crate::{Category, Configuration, Error, Result, error::err};
use reqwest::{
    Response,
    header::{HeaderMap, HeaderValue},
};
use std::{
    collections::VecDeque,
    net::{IpAddr, SocketAddr},
    sync::{Arc, Mutex, MutexGuard, atomic::Ordering},
};
use url::Url;

/// RFC 0004 phase 2: bounded owner-local entries. A control entry keeps one
/// idle socket; a data entry keeps `Limits::parallel_ranges` (RFC 0008), which
/// is one when parallel ranges are disabled.
const MAX_CACHED_ORIGINS: usize = 4;
const MAX_IDLE_PER_CONTROL_ENTRY: usize = 1;
/// The only headers a pooled data request may carry. Any other ticket-supplied
/// header (Authorization, X-Api-Key, X-Amz-Security-Token, ...) may be a
/// credential, so that request gets a fresh client with no idle socket.
const POOLABLE_DATA_HEADERS: [&str; 3] = ["range", "if-match", "accept-encoding"];

/// Whether a data request may use a cached entry: no header outside the allowlist.
fn poolable_data_request(headers: &HeaderMap) -> bool {
    headers
        .keys()
        .all(|name| POOLABLE_DATA_HEADERS.contains(&name.as_str()))
}

/// Cache bookkeeping only. It does not count sockets; tests observe those at
/// the server (accepted connections, live connections and client EOF).
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct TransportStats {
    pub cached_entries: usize,
    pub hits: u64,
    pub misses: u64,
    pub evictions: u64,
    /// Data requests with a header outside the pooling allowlist, served by a
    /// fresh client with no idle socket.
    pub uncached_requests: u64,
    /// Responses on reused pooled sockets whose pending delayed ACK was
    /// flushed with `TCP_QUICKACK` after the head arrived. Always zero outside
    /// Linux.
    pub ack_flushes: u64,
    /// RFC 0004 phase 3: data pre-connects whose TCP (and TLS) handshake
    /// was started. No request is ever sent by a pre-connect.
    pub preconnects: u64,
    /// Pre-connected sockets that a real data request took as its connection.
    pub preconnects_used: u64,
    /// Pre-connected sockets a data request found already closed by the peer
    /// (or carrying unexpected bytes); each was dropped and not used.
    pub preconnects_closed: u64,
}

/// Every component of the admission decision that a reused socket depends on.
/// TLS roots, the optional CA and loopback test mode are immutable owner
/// configuration; entries never leave their owner.
#[derive(Clone, Debug, Eq, PartialEq)]
struct Key {
    origin: url::Origin,
    addresses: Vec<SocketAddr>,
    control: bool,
}
impl Key {
    fn new(url: &Url, addresses: &[SocketAddr], control: bool) -> Self {
        let mut sorted = addresses.to_vec();
        sorted.sort_unstable();
        sorted.dedup();
        Self {
            origin: url.origin(),
            addresses: sorted,
            control,
        }
    }
}

/// A cached client and, for a data entry of the service origin while data
/// pre-connect is enabled, its pre-connected sockets (RFC 0004 phase 3).
#[derive(Clone)]
struct Entry {
    client: reqwest::Client,
    warm: Option<Arc<warm::Warm>>,
    /// The entry's capture client, built by its first pre-connect.
    capture: Arc<Mutex<Option<reqwest::Client>>>,
}

#[derive(Default)]
struct Cache {
    closed: bool,
    entries: VecDeque<(Key, Entry)>,
    /// RFC 0004 phase 3: the service origin's data key and its pre-connected
    /// sockets. The key is fixed by the immutable configuration.
    warm: Option<(Key, Arc<warm::Warm>)>,
    stats: TransportStats,
}

/// RFC 0004 phase 3 (M14 C-5): the one data pre-connect of an htsget query.
///
/// Dropping it ends the pre-connect: an unfinished handshake is abandoned and
/// a finished, unclaimed socket is closed. The reader drops it when the
/// accepted ticket has no block this socket could serve, when the first data
/// block's response head is accepted, and when the query ends.
pub(crate) struct Preconnect {
    key: Key,
    cancel: tokio_util::sync::CancellationToken,
    warm: Arc<warm::Warm>,
    id: u64,
}
impl Preconnect {
    /// Reserve the socket for the one data request run inside `claim`. Any
    /// other request that needs a connection connects without it.
    pub(crate) fn designate(&self) {
        self.warm.designate(self.id);
    }
    /// Run a data request as the designated claimant of this socket.
    pub(crate) fn claim<F: Future>(&self, request: F) -> impl Future<Output = F::Output> + use<F> {
        warm::CLAIM.scope(self.id, request)
    }
}
impl Drop for Preconnect {
    fn drop(&mut self) {
        self.cancel.cancel();
    }
}

/// RFC 0004 phase 3 (M14 C-5): pre-connected data sockets.
///
/// reqwest has no pre-connect API, and hyper-util does not let a caller insert
/// a connection into a client's pool. A pre-connect therefore drives the
/// pinned connector through a second, request-free client (the capture
/// client) built from the same configuration and admitted addresses as the
/// data entry, with zero idle sockets. Its `Capture` connector layer stores
/// each finished TCP (and TLS) connection here and then fails the capture
/// request, so hyper never receives that connection and writes no request
/// byte on it. The data entry's `Serve` layer runs whenever hyper needs a new
/// connection for a real data request: it takes a ready connection, waits for
/// a pending one, or connects as before.
mod warm {
    use std::{
        any::Any,
        future::Future,
        pin::Pin,
        sync::{
            Arc, Mutex, MutexGuard,
            atomic::{AtomicU64, Ordering},
        },
        task::{Context, Poll},
        time::{Duration, Instant},
    };
    use tokio::sync::Notify;
    use tower_service::Service;

    type BoxError = Box<dyn std::error::Error + Send + Sync>;
    type BoxFuture<T> = Pin<Box<dyn Future<Output = T> + Send>>;

    tokio::task_local! {
        /// The pre-connect a capture connector call belongs to.
        pub(super) static PRECONNECT: u64;
        /// The pre-connect designated for this data request (`Warm::designate`).
        pub(super) static CLAIM: u64;
    }

    /// Owner-wide outcome counters, shared by every entry's sockets.
    #[derive(Default)]
    pub(super) struct Counters {
        pub(super) started: AtomicU64,
        pub(super) used: AtomicU64,
        pub(super) closed: AtomicU64,
        next: AtomicU64,
    }
    impl Counters {
        pub(super) fn next_id(&self) -> u64 {
            self.next.fetch_add(1, Ordering::Relaxed)
        }
    }

    enum Slot {
        Pending,
        Ready(Box<dyn Any + Send>),
    }

    struct Item {
        id: u64,
        slot: Slot,
        /// A data request's connect is waiting for this pre-connect.
        reserved: bool,
        /// Only the request that names this pre-connect in `CLAIM` takes it.
        designated: bool,
    }
    impl Item {
        fn eligible(&self, claimant: Option<u64>) -> bool {
            !self.reserved && (!self.designated || claimant == Some(self.id))
        }
        fn into_connection(self) -> Option<Box<dyn Any + Send>> {
            match self.slot {
                Slot::Ready(connection) => Some(connection),
                Slot::Pending => None,
            }
        }
    }

    /// The pre-connected sockets of one data entry: at most one per query
    /// whose pre-connect has not ended.
    pub(super) struct Warm {
        items: Mutex<Vec<Item>>,
        changed: Notify,
        counters: Arc<Counters>,
        /// When this entry last received a data response head.
        recent: Mutex<Option<Instant>>,
    }

    impl Warm {
        pub(super) fn new(counters: Arc<Counters>) -> Self {
            Self {
                items: Mutex::new(Vec::new()),
                changed: Notify::new(),
                counters,
                recent: Mutex::new(None),
            }
        }

        fn items(&self) -> MutexGuard<'_, Vec<Item>> {
            self.items
                .lock()
                .unwrap_or_else(|poison| poison.into_inner())
        }

        /// A data response head arrived on this entry.
        pub(super) fn touch(&self) {
            *self
                .recent
                .lock()
                .unwrap_or_else(|poison| poison.into_inner()) = Some(Instant::now());
        }

        /// Whether this entry received a data response within `window`, so
        /// its pool probably still holds an idle socket.
        pub(super) fn recently_used(&self, window: Duration) -> bool {
            self.recent
                .lock()
                .unwrap_or_else(|poison| poison.into_inner())
                .is_some_and(|at| at.elapsed() < window)
        }

        pub(super) fn insert(&self, id: u64) {
            self.items().push(Item {
                id,
                slot: Slot::Pending,
                reserved: false,
                designated: false,
            });
        }

        /// Reserve the pre-connect `id` for the data request that names it in
        /// `CLAIM`; other requests connect without it.
        pub(super) fn designate(&self, id: u64) {
            if let Some(item) = self.items().iter_mut().find(|i| i.id == id) {
                item.designated = true;
            }
        }

        /// Store a finished connect. A pre-connect that already ended gets
        /// nothing: the connection is dropped (closed) after the lock.
        fn deposit(&self, id: u64, connection: Box<dyn Any + Send>) {
            let rejected = {
                let mut items = self.items();
                match items
                    .iter_mut()
                    .find(|i| i.id == id && matches!(i.slot, Slot::Pending))
                {
                    Some(item) => {
                        item.slot = Slot::Ready(connection);
                        None
                    }
                    None => Some(connection),
                }
            };
            drop(rejected);
            self.changed.notify_waiters();
        }

        /// End a pre-connect; an unclaimed connection is closed after the lock.
        pub(super) fn remove(&self, id: u64) {
            let removed = {
                let mut items = self.items();
                items
                    .iter()
                    .position(|i| i.id == id)
                    .map(|index| items.remove(index))
            };
            if removed.is_some() {
                drop(removed);
                self.changed.notify_waiters();
            }
        }

        pub(super) fn ready(&self, id: u64) -> bool {
            self.items()
                .iter()
                .any(|i| i.id == id && matches!(i.slot, Slot::Ready(_)))
        }

        /// Wait until the pre-connect `id` was claimed or removed.
        pub(super) async fn ended(&self, id: u64) {
            loop {
                let notified = self.changed.notified();
                tokio::pin!(notified);
                notified.as_mut().enable();
                if !self.items().iter().any(|i| i.id == id) {
                    return;
                }
                notified.await;
            }
        }

        /// Take an eligible ready connection, or reserve one eligible
        /// pre-connect that is still connecting and wait for it. None when
        /// there is none, or the reserved pre-connect ended without a
        /// connection: the caller then connects itself. A pending pre-connect
        /// makes at most one connect wait; other callers connect at once. A
        /// designated pre-connect is eligible only for its `claimant`.
        async fn claim(&self, claimant: Option<u64>) -> Option<Box<dyn Any + Send>> {
            let id = {
                let mut items = self.items();
                if let Some(index) = items
                    .iter()
                    .position(|i| i.eligible(claimant) && matches!(i.slot, Slot::Ready(_)))
                {
                    let item = items.remove(index);
                    drop(items);
                    self.changed.notify_waiters();
                    return item.into_connection();
                }
                let item = items.iter_mut().find(|i| i.eligible(claimant))?;
                item.reserved = true;
                item.id
            };
            // Releases the reservation if this wait is dropped.
            struct Reservation<'a>(&'a Warm, u64, bool);
            impl Drop for Reservation<'_> {
                fn drop(&mut self) {
                    if self.2 {
                        if let Some(item) = self.0.items().iter_mut().find(|i| i.id == self.1) {
                            item.reserved = false;
                        }
                        self.0.changed.notify_waiters();
                    }
                }
            }
            let mut reservation = Reservation(self, id, true);
            loop {
                let notified = self.changed.notified();
                tokio::pin!(notified);
                notified.as_mut().enable();
                {
                    let mut items = self.items();
                    match items.iter().position(|i| i.id == id) {
                        None => {
                            reservation.2 = false;
                            return None;
                        }
                        Some(index) if matches!(items[index].slot, Slot::Ready(_)) => {
                            reservation.2 = false;
                            let item = items.remove(index);
                            drop(items);
                            self.changed.notify_waiters();
                            return item.into_connection();
                        }
                        Some(_) => {}
                    }
                }
                notified.await;
            }
        }

        #[cfg(test)]
        pub(super) fn len(&self) -> usize {
            self.items().len()
        }

        #[cfg(test)]
        pub(super) fn ready_count(&self) -> usize {
            self.items()
                .iter()
                .filter(|i| matches!(i.slot, Slot::Ready(_)))
                .count()
        }

        #[cfg(test)]
        pub(super) fn deposit_for_test(&self, id: u64, connection: Box<dyn Any + Send>) {
            self.deposit(id, connection);
        }

        #[cfg(test)]
        pub(super) async fn claim_for_test(
            &self,
            claimant: Option<u64>,
        ) -> Option<Box<dyn Any + Send>> {
            self.claim(claimant).await
        }
    }

    /// The capture request's error. hyper sees a failed connect, so it never
    /// writes a request; the connection itself is in `Warm`.
    #[derive(Debug)]
    struct Captured;
    impl std::fmt::Display for Captured {
        fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            f.write_str("pre-connected")
        }
    }
    impl std::error::Error for Captured {}

    /// Connector layer of a capture client.
    #[derive(Clone)]
    pub(super) struct Capture(pub(super) Arc<Warm>);
    impl<S> tower_layer::Layer<S> for Capture {
        type Service = CaptureService<S>;
        fn layer(&self, inner: S) -> Self::Service {
            CaptureService {
                inner,
                warm: self.0.clone(),
            }
        }
    }

    #[derive(Clone)]
    pub(super) struct CaptureService<S> {
        inner: S,
        warm: Arc<Warm>,
    }
    impl<S, R> Service<R> for CaptureService<S>
    where
        S: Service<R, Error = BoxError>,
        S::Response: Send + 'static,
        S::Future: Send + 'static,
    {
        type Response = S::Response;
        type Error = BoxError;
        type Future = BoxFuture<Result<S::Response, BoxError>>;

        fn poll_ready(&mut self, cx: &mut Context<'_>) -> Poll<Result<(), BoxError>> {
            self.inner.poll_ready(cx)
        }

        fn call(&mut self, request: R) -> Self::Future {
            // Only a pre-connect task names its pre-connect; nothing else
            // connects through a capture client.
            let Ok(id) = PRECONNECT.try_with(|id| *id) else {
                return Box::pin(std::future::ready(Err(Box::new(Captured) as BoxError)));
            };
            let connecting = self.inner.call(request);
            let warm = self.warm.clone();
            Box::pin(async move {
                let connection = connecting.await?;
                warm.deposit(id, Box::new(connection));
                // Never return the connection to the capture client.
                Err(Box::new(Captured) as BoxError)
            })
        }
    }

    /// Connector layer of a data entry that can hold pre-connected sockets.
    /// It also applies the connect timeout to its own connects, so a request
    /// that waited for a failed pre-connect still gets a full timeout.
    #[derive(Clone)]
    pub(super) struct Serve {
        pub(super) warm: Arc<Warm>,
        pub(super) connect_timeout: Duration,
    }
    impl<S> tower_layer::Layer<S> for Serve {
        type Service = ServeService<S>;
        fn layer(&self, inner: S) -> Self::Service {
            ServeService {
                inner,
                serve: self.clone(),
            }
        }
    }

    #[derive(Clone)]
    pub(super) struct ServeService<S> {
        inner: S,
        serve: Serve,
    }
    /// Whether a pre-connected socket is still usable: no EOF, error or byte
    /// has arrived on it. A server may close a connection that sent no request;
    /// hyper would then fail the first request as a counted transport failure,
    /// because it treats this socket as new and never re-dispatches on one.
    /// A server never speaks first in HTTP/1.1, so a byte also rejects it.
    async fn alive<C: hyper::rt::Read + Unpin>(connection: &mut C) -> bool {
        std::future::poll_fn(|cx| {
            let mut byte = [std::mem::MaybeUninit::uninit()];
            let mut buffer = hyper::rt::ReadBuf::uninit(&mut byte);
            Poll::Ready(
                Pin::new(&mut *connection)
                    .poll_read(cx, buffer.unfilled())
                    .is_pending(),
            )
        })
        .await
    }

    impl<S, R> Service<R> for ServeService<S>
    where
        S: Service<R, Error = BoxError> + Clone + Send + 'static,
        S::Response: hyper::rt::Read + Unpin + Send + 'static,
        S::Future: Send + 'static,
        R: Send + 'static,
    {
        type Response = S::Response;
        type Error = BoxError;
        type Future = BoxFuture<Result<S::Response, BoxError>>;

        fn poll_ready(&mut self, _: &mut Context<'_>) -> Poll<Result<(), BoxError>> {
            // The inner connector is readied in the call's own future.
            Poll::Ready(Ok(()))
        }

        fn call(&mut self, request: R) -> Self::Future {
            let mut inner = self.inner.clone();
            let Serve {
                warm,
                connect_timeout,
            } = self.serve.clone();
            // Read in the requesting task: hyper may finish this connect in
            // the background, where the task-local is absent.
            let claimant = CLAIM.try_with(|id| *id).ok();
            Box::pin(async move {
                while let Some(connection) = warm.claim(claimant).await {
                    let Ok(mut connection) = connection.downcast::<S::Response>() else {
                        continue;
                    };
                    if alive(&mut *connection).await {
                        warm.counters.used.fetch_add(1, Ordering::Relaxed);
                        return Ok(*connection);
                    }
                    // Closed by the peer (or not HTTP): close it; try another
                    // or connect as without a pre-connect.
                    drop(connection);
                    warm.counters.closed.fetch_add(1, Ordering::Relaxed);
                }
                let connect = async {
                    std::future::poll_fn(|cx| inner.poll_ready(cx)).await?;
                    inner.call(request).await
                };
                match tokio::time::timeout(connect_timeout, connect).await {
                    Ok(result) => result,
                    // reqwest reports this as a connect timeout, as before.
                    Err(_) => Err(Box::new(std::io::Error::new(
                        std::io::ErrorKind::TimedOut,
                        "connect timeout",
                    )) as BoxError),
                }
            })
        }
    }
}

/// Owned by one native Client and its immutable Configuration. Request
/// credentials are never stored in a cached client.
#[derive(Default)]
pub(crate) struct Transport {
    cache: Mutex<Cache>,
    /// RFC 0004 phase 3: pre-connect identifiers and outcome counters.
    preconnects: Arc<warm::Counters>,
    #[cfg(test)]
    before_retain: Mutex<Option<Box<dyn FnOnce() + Send>>>,
    /// Test-only: replace the admitted set used by the connected-peer check.
    #[cfg(test)]
    peer_check_override: Mutex<Option<Vec<SocketAddr>>>,
    /// Recently seen pooled connections and their descriptors (see `ack`).
    #[cfg(target_os = "linux")]
    ack_sockets: ack::Sockets,
    /// Test-only: skip the ACK flush (the C-1 behaviour) for a paired diagnostic.
    #[cfg(all(test, target_os = "linux"))]
    ack_flush_disabled: std::sync::atomic::AtomicBool,
}

/// RFC 0004 phase 2: flush the delayed ACK of a response head on Linux.
///
/// A server that writes the head and the body in separate sends without
/// `TCP_NODELAY` (the pinned htsget-axum `ServeDir` data server and Python's
/// `http.server` both do) holds a body shorter than one MSS under Nagle until
/// the head is acknowledged. A reused Linux socket is in delayed-ACK
/// ("pingpong") mode after sending the request, so that acknowledgement waits
/// for the delayed-ACK timer, about 40 ms; a fresh socket starts in quick-ACK
/// mode and does not wait. Setting `TCP_QUICKACK` after the head is read sends
/// the scheduled ACK at once. The option is not sticky: the next request puts
/// the socket back into pingpong mode, so it is set again for every response.
///
/// Only responses on reused pooled sockets are flushed. The first response on
/// a connection is recorded and never looked up: that socket is fresh. A data
/// request with a header outside the pooling allowlist gets a fresh unpooled
/// client and is skipped entirely.
///
/// reqwest does not expose its socket, so the descriptor is found by the
/// connection's local and peer addresses (`HttpInfo`). On the second response
/// of a connection a blocking-pool task scans this process's descriptors
/// (`/proc/self/fd`) once, without holding any lock, and flushes that response
/// when it finds the socket; the request does not wait for it. The scan costs
/// grow with the host process's descriptor count (about 0.7 us each). Later
/// responses reuse the cached descriptor after checking it with
/// `getsockname` and `getpeername`: three system calls inline. The cache holds
/// at most 32 connections, least recently used first out.
///
/// The descriptor is a plain integer to the kernel: if the owning connection
/// closes it and the number is reused, the address check or the option fails,
/// or at worst an unrelated TCP socket sends an ACK early. Nothing is read,
/// written or closed, and request bytes, validation and peer checks do not
/// depend on it.
#[cfg(any(target_os = "linux", all(test, unix)))]
mod ack {
    use std::{
        collections::VecDeque,
        net::SocketAddr,
        os::fd::RawFd,
        sync::{
            Arc, Mutex, MutexGuard,
            atomic::{AtomicU64, Ordering},
        },
    };

    /// Bound on the connection cache: the RFC 0008 bound on pooled sockets
    /// that can serve a response, idle (4 entries × p) plus busy
    /// (`max_queries` × p), at the largest valid limits (p = `parallel_ranges`
    /// = 4, `max_queries` = 4). A pending background connect has served no
    /// response, so it has no entry, and once pooled it is within the idle
    /// limit. Entries of closed connections stay until evicted; with the
    /// defaults (p = 3, bound 24) that leaves eight entries for them before a
    /// live socket can be evicted. An evicted socket is only unflushed for its
    /// next response and rescanned on the one after. An entry is two addresses
    /// and a state.
    pub(super) const MAX_SOCKETS: usize =
        (super::MAX_CACHED_ORIGINS + crate::model::MAX_QUERIES) * crate::model::MAX_PARALLEL_RANGES;
    const FD_DIRECTORY: &str = if cfg!(target_os = "linux") {
        "/proc/self/fd"
    } else {
        "/dev/fd"
    };

    fn address(fd: RawFd, peer: bool) -> Option<SocketAddr> {
        // SAFETY: getsockname and getpeername write at most `*len` bytes into
        // the zeroed storage socket2 provides and set `*len`. `fd` is only an
        // integer here; a closed or unrelated descriptor makes the call fail
        // or return a different address.
        let (_, address) = unsafe {
            socket2::SockAddr::try_init(|storage, len| {
                let result = if peer {
                    libc::getpeername(fd, storage.cast(), len)
                } else {
                    libc::getsockname(fd, storage.cast(), len)
                };
                if result == 0 {
                    Ok(())
                } else {
                    Err(std::io::Error::last_os_error())
                }
            })
        }
        .ok()?;
        address.as_socket()
    }

    /// Whether `fd` is currently a socket bound to `local` and connected to `peer`.
    pub(super) fn matches(fd: RawFd, local: SocketAddr, peer: SocketAddr) -> bool {
        address(fd, false) == Some(local) && address(fd, true) == Some(peer)
    }

    /// Scan this process's open descriptors for the socket of that connection.
    pub(super) fn find(local: SocketAddr, peer: SocketAddr) -> Option<RawFd> {
        std::fs::read_dir(FD_DIRECTORY)
            .ok()?
            .filter_map(|entry| entry.ok()?.file_name().to_str()?.parse().ok())
            .find(|&fd| matches(fd, local, peer))
    }

    /// Send a scheduled delayed ACK now; returns whether the option was set.
    #[cfg(target_os = "linux")]
    pub(super) fn quickack(fd: RawFd) -> bool {
        let one: libc::c_int = 1;
        // SAFETY: setsockopt reads exactly `size_of::<c_int>()` bytes from
        // `one`, which outlives the call; see `address` for the descriptor.
        unsafe {
            libc::setsockopt(
                fd,
                libc::IPPROTO_TCP,
                libc::TCP_QUICKACK,
                (&raw const one).cast(),
                size_of::<libc::c_int>() as libc::socklen_t,
            ) == 0
        }
    }

    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    pub(super) enum State {
        /// One response seen: a fresh socket, never looked up.
        First,
        /// A background scan for the descriptor is running.
        Scanning,
        Found(RawFd),
        /// The scan did not find the socket; it is not scanned again.
        Missing,
    }

    struct Entry {
        local: SocketAddr,
        peer: SocketAddr,
        state: State,
    }

    #[derive(Default)]
    struct Shared {
        entries: Mutex<VecDeque<Entry>>,
        flushes: AtomicU64,
    }

    impl Shared {
        fn entries(&self) -> MutexGuard<'_, VecDeque<Entry>> {
            self.entries
                .lock()
                .unwrap_or_else(|poison| poison.into_inner())
        }

        /// Move `from` to `to` if the entry is still cached and still in `from`.
        fn transition(&self, local: SocketAddr, peer: SocketAddr, from: State, to: State) -> bool {
            let mut entries = self.entries();
            match entries
                .iter_mut()
                .find(|e| e.local == local && e.peer == peer && e.state == from)
            {
                Some(entry) => {
                    entry.state = to;
                    true
                }
                None => false,
            }
        }
    }

    /// Owner-local record of pooled connections, least recently used first.
    #[derive(Default)]
    pub(super) struct Sockets {
        shared: Arc<Shared>,
    }

    impl Sockets {
        pub(super) fn flushes(&self) -> u64 {
            self.shared.flushes.load(Ordering::Relaxed)
        }

        /// A response arrived on the pooled connection (local, peer); flush
        /// its delayed ACK with `flush` unless the connection is fresh. Never
        /// blocks on a scan: that runs on the runtime's blocking pool.
        pub(super) fn observe(
            &self,
            local: SocketAddr,
            peer: SocketAddr,
            flush: fn(RawFd) -> bool,
        ) {
            let previous = {
                let mut entries = self.shared.entries();
                let index = entries
                    .iter()
                    .position(|e| e.local == local && e.peer == peer);
                let mut entry = match index.and_then(|i| entries.remove(i)) {
                    Some(entry) => entry,
                    None => {
                        if entries.len() == MAX_SOCKETS {
                            entries.pop_front();
                        }
                        entries.push_back(Entry {
                            local,
                            peer,
                            state: State::First,
                        });
                        return;
                    }
                };
                let previous = entry.state;
                if previous == State::First {
                    entry.state = State::Scanning;
                }
                entries.push_back(entry);
                previous
            };
            match previous {
                State::First => self.scan(local, peer, flush),
                State::Found(fd) => {
                    if matches(fd, local, peer) {
                        if flush(fd) {
                            self.shared.flushes.fetch_add(1, Ordering::Relaxed);
                        }
                    } else if self
                        .shared
                        .transition(local, peer, State::Found(fd), State::Scanning)
                    {
                        // The descriptor no longer names this connection.
                        self.scan(local, peer, flush);
                    }
                }
                State::Scanning | State::Missing => {}
            }
        }

        fn scan(&self, local: SocketAddr, peer: SocketAddr, flush: fn(RawFd) -> bool) {
            let shared = self.shared.clone();
            let task = move || {
                let found = find(local, peer);
                if found.is_some_and(flush) {
                    shared.flushes.fetch_add(1, Ordering::Relaxed);
                }
                let to = found.map_or(State::Missing, State::Found);
                shared.transition(local, peer, State::Scanning, to);
            };
            match tokio::runtime::Handle::try_current() {
                Ok(runtime) => drop(runtime.spawn_blocking(task)),
                Err(_) => {
                    self.shared
                        .transition(local, peer, State::Scanning, State::Missing);
                }
            }
        }

        #[cfg(test)]
        pub(super) fn state(&self, local: SocketAddr, peer: SocketAddr) -> Option<State> {
            self.shared
                .entries()
                .iter()
                .find(|e| e.local == local && e.peer == peer)
                .map(|e| e.state)
        }

        /// States, least recently used first.
        #[cfg(test)]
        pub(super) fn states(&self) -> Vec<State> {
            self.shared.entries().iter().map(|e| e.state).collect()
        }

        #[cfg(test)]
        pub(super) fn set_all(&self, state: State) {
            for entry in self.shared.entries().iter_mut() {
                entry.state = state;
            }
        }

        /// Whether any thread holds the cache lock.
        #[cfg(test)]
        pub(super) fn locked(&self) -> bool {
            self.shared.entries.try_lock().is_err()
        }

        /// Wait until no background scan is running.
        #[cfg(test)]
        pub(super) fn settle(&self) {
            let end = std::time::Instant::now() + std::time::Duration::from_secs(10);
            while self.states().contains(&State::Scanning) {
                assert!(std::time::Instant::now() < end, "scan did not finish");
                std::thread::sleep(std::time::Duration::from_millis(1));
            }
        }
    }
}

impl Transport {
    fn cache(&self) -> MutexGuard<'_, Cache> {
        self.cache
            .lock()
            .unwrap_or_else(|poison| poison.into_inner())
    }

    /// Final: later requests fail with InvalidState and nothing is retained.
    pub(crate) fn stop_admission(&self) {
        self.cache().closed = true;
    }

    /// Drop every cached handle; an entry's idle socket closes with its pool.
    /// Handles cloned by in-flight requests survive until those requests end.
    pub(crate) fn clear(&self) {
        let (entries, warm) = {
            let mut cache = self.cache();
            (std::mem::take(&mut cache.entries), cache.warm.take())
        };
        drop((entries, warm));
    }

    /// The pre-connected sockets of the service origin's data entry. They
    /// outlive an eviction of that entry, so a rebuilt entry and pre-connects
    /// started before it was built share them. None after final close.
    fn warm_for(&self, key: &Key) -> Option<Arc<warm::Warm>> {
        let mut cache = self.cache();
        if cache.closed {
            return None;
        }
        match &cache.warm {
            Some((k, warm)) if k == key => Some(warm.clone()),
            _ => {
                let warm = Arc::new(warm::Warm::new(self.preconnects.clone()));
                cache.warm = Some((key.clone(), warm.clone()));
                Some(warm)
            }
        }
    }

    /// Flush the delayed ACK of this response's head if it arrived on a reused
    /// pooled socket (see `ack`). Best effort: a response without connection
    /// information, or whose socket is not found, is served unchanged.
    #[cfg(target_os = "linux")]
    fn flush_ack(&self, response: &Response, pooled: bool) {
        #[cfg(test)]
        if self
            .ack_flush_disabled
            .load(std::sync::atomic::Ordering::Relaxed)
        {
            return;
        }
        if !pooled {
            return;
        }
        if let Some(info) = response
            .extensions()
            .get::<hyper_util::client::legacy::connect::HttpInfo>()
        {
            self.ack_sockets
                .observe(info.local_addr(), info.remote_addr(), ack::quickack);
        }
    }

    pub(crate) fn stats(&self) -> TransportStats {
        let cache = self.cache();
        TransportStats {
            cached_entries: cache.entries.len(),
            #[cfg(target_os = "linux")]
            ack_flushes: self.ack_sockets.flushes(),
            preconnects: self.preconnects.started.load(Ordering::Relaxed),
            preconnects_used: self.preconnects.used.load(Ordering::Relaxed),
            preconnects_closed: self.preconnects.closed.load(Ordering::Relaxed),
            ..cache.stats
        }
    }

    fn cached(cache: &mut Cache, key: &Key) -> Option<Entry> {
        let index = cache.entries.iter().position(|(k, _)| k == key)?;
        let entry = cache.entries.remove(index)?;
        let found = entry.1.clone();
        cache.entries.push_back(entry);
        Some(found)
    }

    #[cfg(test)]
    fn client(
        &self,
        config: &Configuration,
        url: &Url,
        addresses: &[SocketAddr],
        control: bool,
        poolable: bool,
    ) -> Result<reqwest::Client> {
        self.entry(config, url, addresses, control, poolable)
            .map(|entry| entry.client)
    }

    fn entry(
        &self,
        config: &Configuration,
        url: &Url,
        addresses: &[SocketAddr],
        control: bool,
        poolable: bool,
    ) -> Result<Entry> {
        if !control && !poolable {
            // A possible ticket-supplied header credential never shares a socket.
            {
                let mut cache = self.cache();
                if cache.closed {
                    return err(Category::InvalidState);
                }
                cache.stats.uncached_requests += 1;
            }
            return Ok(Entry {
                client: build_client(config, url, addresses, 0, Layer::None)?,
                warm: None,
                capture: Arc::default(),
            });
        }
        let key = Key::new(url, addresses, control);
        {
            let mut cache = self.cache();
            if cache.closed {
                return err(Category::InvalidState);
            }
            if let Some(entry) = Self::cached(&mut cache, &key) {
                cache.stats.hits += 1;
                return Ok(entry);
            }
        }
        // Construction does not hold the lock or block close. Recheck final
        // close and a concurrent same-key insertion before retention.
        let idle = if control {
            MAX_IDLE_PER_CONTROL_ENTRY
        } else {
            config.limits.parallel_ranges
        };
        // RFC 0004 phase 3: only data entries of the service origin can hold
        // pre-connected sockets, and only while pre-connect is enabled.
        let warm =
            (!control && preconnect_enabled(config) && url.origin() == config.service.origin())
                .then(|| self.warm_for(&key))
                .flatten();
        let layer = match &warm {
            Some(warm) => Layer::Serve(warm::Serve {
                warm: warm.clone(),
                connect_timeout: config.limits.connect_timeout,
            }),
            None => Layer::None,
        };
        let entry = Entry {
            client: build_client(config, url, addresses, idle, layer)?,
            warm,
            capture: Arc::default(),
        };
        #[cfg(test)]
        if let Some(hook) = self
            .before_retain
            .lock()
            .unwrap_or_else(|poison| poison.into_inner())
            .take()
        {
            hook();
        }
        let mut cache = self.cache();
        if cache.closed {
            return err(Category::InvalidState);
        }
        if let Some(existing) = Self::cached(&mut cache, &key) {
            cache.stats.hits += 1;
            return Ok(existing);
        }
        cache.stats.misses += 1;
        if cache.entries.len() == MAX_CACHED_ORIGINS {
            cache.entries.pop_front();
            cache.stats.evictions += 1;
        }
        cache.entries.push_back((key, entry.clone()));
        Ok(entry)
    }

    /// RFC 0004 phase 3 (M14 C-5): prepare the one data pre-connect of an
    /// htsget query, to run while its ticket request is in flight.
    ///
    /// Returns None, and connects nothing, unless pre-connect is enabled and
    /// the service origin passes the same data-class admission a real data
    /// request to that origin would (no ticket headers). The returned future
    /// ends the pre-connect when it is dropped, when `query` is cancelled, when
    /// the `Preconnect` is dropped, when the socket was taken by a data
    /// request, when its handshake failed or exceeded `connect_timeout`, or
    /// `pool_idle_timeout` after it became ready. It never sends a request,
    /// and its outcome never affects the query.
    pub(crate) fn preconnect(
        transport: &Arc<Self>,
        config: &Arc<Configuration>,
        query: &tokio_util::sync::CancellationToken,
    ) -> Option<(Preconnect, impl Future<Output = ()> + Send + 'static)> {
        if !preconnect_enabled(config) {
            return None;
        }
        let mut url = config.service.clone();
        url.set_path("/");
        url.set_query(None);
        let addresses = admit(config, &url, &HeaderMap::new(), false).ok()?;
        let key = Key::new(&url, &addresses, false);
        // A closed transport refuses this like any request: no connect.
        let warm = transport.warm_for(&key)?;
        // The pool probably still holds an idle socket for the first request.
        if warm.recently_used(config.limits.pool_idle_timeout) {
            return None;
        }
        // Registered before the ticket request, so a data request that needs
        // a new connection waits for this one instead of racing it.
        let id = transport.preconnects.next_id();
        warm.insert(id);
        let end = End(warm.clone(), id);
        let cancel = query.child_token();
        let handle = Preconnect {
            key,
            cancel: cancel.clone(),
            warm: warm.clone(),
            id,
        };
        let (transport, config) = (transport.clone(), config.clone());
        let task = async move {
            // Ends the pre-connect however this future ends, even unpolled.
            let end = end;
            tokio::select! { biased;
                _ = cancel.cancelled() => {}
                _ = transport.run_preconnect(&config, url, &addresses, &end.0, id) => {}
            }
        };
        Some((handle, task))
    }

    async fn run_preconnect(
        &self,
        config: &Configuration,
        url: Url,
        addresses: &[SocketAddr],
        warm: &Arc<warm::Warm>,
        id: u64,
    ) {
        let Ok(entry) = self.entry(config, &url, addresses, false, true) else {
            return;
        };
        if !entry.warm.as_ref().is_some_and(|w| Arc::ptr_eq(w, warm)) {
            return;
        }
        let capture = {
            let mut capture = entry
                .capture
                .lock()
                .unwrap_or_else(|poison| poison.into_inner());
            match capture.as_ref() {
                Some(client) => client.clone(),
                None => {
                    let Ok(client) = build_client(
                        config,
                        &url,
                        addresses,
                        0,
                        Layer::Capture(warm::Capture(warm.clone())),
                    ) else {
                        return;
                    };
                    *capture = Some(client.clone());
                    client
                }
            }
        };
        self.preconnects.started.fetch_add(1, Ordering::Relaxed);
        // The capture request always fails: its connector keeps the socket.
        let connect = warm::PRECONNECT.scope(id, capture.get(url).send());
        let _ = tokio::time::timeout(config.limits.connect_timeout, connect).await;
        if !warm.ready(id) {
            return;
        }
        tokio::select! {
            _ = warm.ended(id) => {}
            _ = tokio::time::sleep(config.limits.pool_idle_timeout) => {}
        }
    }

    /// Whether a data request to `url` with `headers` would use the entry that
    /// holds this pre-connect's socket.
    pub(crate) fn preconnect_serves(
        config: &Configuration,
        preconnect: &Preconnect,
        url: &Url,
        headers: &HeaderMap,
    ) -> bool {
        poolable_data_request(headers)
            && admit(config, url, headers, false)
                .is_ok_and(|addresses| Key::new(url, &addresses, false) == preconnect.key)
    }
}

/// Removes a pre-connect when dropped; an unclaimed socket closes.
struct End(Arc<warm::Warm>, u64);
impl Drop for End {
    fn drop(&mut self) {
        self.0.remove(self.1);
    }
}

/// RFC 0004 phase 3: pre-connect needs room for the ticket socket and one
/// data socket within a query's share of the socket bound.
fn preconnect_enabled(config: &Configuration) -> bool {
    config.limits.data_preconnect && config.limits.parallel_ranges >= 2
}

/// The connector layer of a built client.
enum Layer {
    None,
    /// A data entry that can hold pre-connected sockets (RFC 0004 phase 3).
    Serve(warm::Serve),
    /// A request-free capture client with zero idle sockets.
    Capture(warm::Capture),
}

/// Pin the connector to operator-supplied IPs; do not invoke ambient DNS.
/// No proxy, ambient credentials, automatic redirect, retry or content decoding.
fn build_client(
    config: &Configuration,
    url: &Url,
    addresses: &[SocketAddr],
    idle: usize,
    layer: Layer,
) -> Result<reqwest::Client> {
    let host = url.host_str().ok_or(Error::new(Category::NetworkPolicy))?;
    let mut builder = reqwest::Client::builder()
        .no_proxy()
        .no_gzip()
        .no_brotli()
        .no_deflate()
        .no_zstd()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .referer(false)
        .http1_only()
        .pool_max_idle_per_host(idle)
        .pool_idle_timeout(config.limits.pool_idle_timeout)
        .tls_version_min(reqwest::tls::Version::TLS_1_2)
        .tls_sslkeylogfile(false)
        .resolve_to_addrs(host, addresses);
    builder = match layer {
        Layer::None => builder.connect_timeout(config.limits.connect_timeout),
        // The serve layer applies the connect timeout to its own connects.
        Layer::Serve(serve) => builder.connector_layer(serve),
        Layer::Capture(capture) => builder
            .connector_layer(capture)
            .connect_timeout(config.limits.connect_timeout),
    };
    if let Some(pem) = &config.additional_ca_pem {
        builder = builder.tls_certs_merge(
            reqwest::Certificate::from_pem_bundle(pem)
                .map_err(|_| Error::new(Category::InvalidQuery))?,
        );
    }
    builder
        .build()
        .map_err(|_| Error::new(Category::InternalFailure))
}

/// Static admission shared by explicit immutable ranges and every HTTP hop.
pub(crate) fn admit(
    config: &Configuration,
    url: &Url,
    headers: &HeaderMap,
    control: bool,
) -> Result<Vec<SocketAddr>> {
    if !url.username().is_empty() || url.password().is_some() || url.fragment().is_some() {
        return err(Category::NetworkPolicy);
    }
    let destination = config
        .destinations
        .iter()
        .find(|d| d.origin.origin() == url.origin())
        .ok_or(Error::new(Category::NetworkPolicy))?;
    if control && url.origin() != config.service.origin() {
        return err(Category::NetworkPolicy);
    }
    if !control && headers.contains_key("authorization") && !destination.allow_ticket_authorization
    {
        return err(Category::NetworkPolicy);
    }
    url.host_str().ok_or(Error::new(Category::NetworkPolicy))?;
    let port = url
        .port_or_known_default()
        .ok_or(Error::new(Category::NetworkPolicy))?;
    let addresses: Vec<SocketAddr> = match url.host() {
        Some(url::Host::Ipv4(a)) => vec![SocketAddr::new(a.into(), port)],
        Some(url::Host::Ipv6(a)) => vec![SocketAddr::new(a.into(), port)],
        _ => destination
            .addresses
            .iter()
            .map(|ip| SocketAddr::new(*ip, port))
            .collect(),
    };
    if addresses.is_empty()
        || addresses
            .iter()
            .any(|a| !destination.addresses.contains(&a.ip()))
    {
        return err(Category::NetworkPolicy);
    }
    if url.scheme() != "https"
        && !(url.scheme() == "http"
            && config.loopback_http_for_tests
            && addresses.iter().all(|a| a.ip().is_loopback()))
    {
        return err(Category::NetworkPolicy);
    }
    Ok(addresses)
}

impl Transport {
    /// Every hop is admitted again, cache hits included, and every response's
    /// connected peer, including a reused socket's, must be an admitted address.
    /// `head_timeout` bounds each hop's wait for a response head; None (an
    /// RFC 0008 prefetch) leaves it to the caller, the query deadline and
    /// cancellation. Connect timeouts apply either way.
    pub(crate) async fn get(
        &self,
        config: &Configuration,
        mut url: Url,
        mut headers: HeaderMap,
        control: bool,
        head_timeout: Option<std::time::Duration>,
    ) -> Result<Response> {
        let original_origin = url.origin();
        for hop in 0..=3 {
            if url.origin() != original_origin {
                return err(Category::NetworkPolicy);
            }
            let addresses = admit(config, &url, &headers, control)?;
            // Computed before GeneWire adds its own headers; accept-encoding is
            // allowlisted because a redirect hop re-presents it.
            let poolable = control || poolable_data_request(&headers);
            let entry = self.entry(config, &url, &addresses, control, poolable)?;
            headers.insert("accept-encoding", HeaderValue::from_static("identity"));
            if control && let Some(token) = &config.control_token {
                headers.insert(
                    "authorization",
                    HeaderValue::from_str(&format!("Bearer {token}"))
                        .map_err(|_| Error::new(Category::InvalidQuery))?,
                );
            }
            let send = entry
                .client
                .get(url.clone())
                .headers(headers.clone())
                .send();
            let response = match head_timeout {
                Some(limit) => tokio::time::timeout(limit, send)
                    .await
                    .map_err(|_| Error::new(Category::DeadlineExceeded))?,
                None => send.await,
            }
            .map_err(|e| {
                // Connection setup includes TLS validation. Fail closed rather than
                // retry a certificate failure as an ordinary dropped body.
                if e.is_timeout() {
                    Error::new(Category::DeadlineExceeded)
                } else if e.is_connect() {
                    Error::new(Category::NetworkPolicy)
                } else {
                    classify(e)
                }
            })?;
            // Pinning is authoritative; checking the peer also detects connector
            // regressions. It runs for every response, including a reused socket's.
            #[cfg(test)]
            let addresses = self
                .peer_check_override
                .lock()
                .unwrap_or_else(|poison| poison.into_inner())
                .clone()
                .unwrap_or(addresses);
            if response
                .remote_addr()
                .is_none_or(|a| !addresses.contains(&a))
            {
                return err(Category::NetworkPolicy);
            }
            #[cfg(target_os = "linux")]
            self.flush_ack(&response, poolable);
            if let Some(warm) = &entry.warm {
                warm.touch();
            }
            if response.status().is_redirection() {
                if hop == 3 {
                    return err(Category::NetworkPolicy);
                }
                let location = response
                    .headers()
                    .get("location")
                    .and_then(|h| h.to_str().ok())
                    .ok_or(Error::new(Category::ResponseInvalid))?;
                url = url
                    .join(location)
                    .map_err(|_| Error::new(Category::ResponseInvalid))?;
                continue;
            }
            return Ok(response);
        }
        err(Category::NetworkPolicy)
    }
}

pub(crate) fn classify(error: reqwest::Error) -> Error {
    // Never include reqwest's Display/Debug: it can contain a signed URL.
    Error::new(if error.is_timeout() {
        Category::DeadlineExceeded
    } else {
        Category::TransportFailed
    })
}

pub(crate) fn identity(response: &Response) -> Result<()> {
    if response
        .headers()
        .get_all("content-encoding")
        .iter()
        .any(|h| h.as_bytes() != b"identity")
    {
        return err(Category::ResponseInvalid);
    }
    Ok(())
}

pub(crate) fn length(response: &Response) -> Result<Option<u64>> {
    response
        .headers()
        .get("content-length")
        .map(|h| {
            h.to_str()
                .ok()
                .filter(|s| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()))
                .and_then(|s| s.parse().ok())
                .ok_or(Error::new(Category::ResponseInvalid))
        })
        .transpose()
}

pub fn ip(s: &str) -> Result<IpAddr> {
    s.parse().map_err(|_| Error::new(Category::InvalidQuery))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Destination;
    use std::{
        sync::{Arc, Barrier},
        thread,
    };

    fn config() -> Configuration {
        let mut config = Configuration::new(
            "http://127.0.0.1:10000/reads/",
            vec![
                Destination::new("http://127.0.0.1:10000", vec![ip("127.0.0.1").unwrap()]).unwrap(),
            ],
        )
        .unwrap();
        config.loopback_http_for_tests = true;
        config
    }

    fn address(port: u16) -> SocketAddr {
        SocketAddr::from(([127, 0, 0, 1], port))
    }

    fn entry(transport: &Transport, port: u16, control: bool) -> reqwest::Client {
        let url = Url::parse(&format!("http://127.0.0.1:{port}/object")).unwrap();
        transport
            .client(&config(), &url, &[address(port)], control, true)
            .unwrap()
    }

    #[test]
    fn keys_separate_origins_address_sets_and_credential_classes() {
        let transport = Transport::default();
        entry(&transport, 10000, false);
        entry(&transport, 10000, false);
        entry(&transport, 10000, true);
        let url = Url::parse("http://127.0.0.1:10000/object").unwrap();
        // The same origin under a different admitted address set is a new entry.
        transport
            .client(
                &config(),
                &url,
                &[address(10000), SocketAddr::from(([127, 0, 0, 2], 10000))],
                false,
                true,
            )
            .unwrap();
        let stats = transport.stats();
        assert_eq!((stats.cached_entries, stats.misses, stats.hits), (3, 3, 1));
    }

    #[test]
    fn unpoolable_data_requests_bypass_the_cache_and_control_is_never_bypassed() {
        let mut headers = HeaderMap::new();
        for name in ["range", "if-match", "accept-encoding"] {
            headers.insert(name, HeaderValue::from_static("x"));
        }
        assert!(poolable_data_request(&headers));
        for credential in [
            "authorization",
            "x-api-key",
            "x-amz-security-token",
            "accept",
        ] {
            let mut extra = headers.clone();
            extra.insert(credential, HeaderValue::from_static("x"));
            assert!(!poolable_data_request(&extra), "{credential}");
        }
        let transport = Transport::default();
        let url = Url::parse("http://127.0.0.1:10000/object").unwrap();
        transport
            .client(&config(), &url, &[address(10000)], false, false)
            .unwrap();
        assert_eq!(transport.stats().cached_entries, 0);
        assert_eq!(transport.stats().uncached_requests, 1);
        transport
            .client(&config(), &url, &[address(10000)], true, false)
            .unwrap();
        assert_eq!(transport.stats().cached_entries, 1);
        transport.stop_admission();
        assert_eq!(
            transport
                .client(&config(), &url, &[address(10000)], false, false)
                .err()
                .unwrap()
                .category,
            Category::InvalidState
        );
    }

    #[test]
    fn bounded_lru_evicts_the_oldest_entry_and_keeps_recent_ones() {
        let transport = Transport::default();
        for port in 10000..10010 {
            entry(&transport, port, false);
            assert!(transport.stats().cached_entries <= MAX_CACHED_ORIGINS);
        }
        let stats = transport.stats();
        assert_eq!((stats.cached_entries, stats.evictions), (4, 6));
        entry(&transport, 10006, false);
        entry(&transport, 10010, false);
        // 10006 was refreshed, so 10007 was evicted instead.
        entry(&transport, 10006, false);
        assert_eq!(transport.stats().hits, 2);
        transport.stop_admission();
        transport.clear();
        assert_eq!(transport.stats().cached_entries, 0);
    }

    #[test]
    fn concurrent_same_key_builds_retain_one_entry() {
        let transport = Arc::new(Transport::default());
        let barrier = Arc::new(Barrier::new(4));
        let workers = (0..4)
            .map(|_| {
                let (transport, barrier) = (transport.clone(), barrier.clone());
                thread::spawn(move || {
                    barrier.wait();
                    entry(&transport, 10000, false);
                })
            })
            .collect::<Vec<_>>();
        for w in workers {
            w.join().unwrap();
        }
        let stats = transport.stats();
        assert_eq!(stats.cached_entries, 1);
        assert_eq!((stats.misses, stats.hits + stats.misses), (1, 4));
    }

    #[test]
    fn final_close_wins_against_inflight_construction() {
        let transport = Arc::new(Transport::default());
        let entered = Arc::new(Barrier::new(2));
        let release = Arc::new(Barrier::new(2));
        let (a, b) = (entered.clone(), release.clone());
        *transport.before_retain.lock().unwrap() = Some(Box::new(move || {
            a.wait();
            b.wait();
        }));
        let other = transport.clone();
        let worker = thread::spawn(move || {
            let config = config();
            let url = config.service.clone();
            other
                .client(&config, &url, &[address(10000)], true, true)
                .err()
                .unwrap()
                .category
        });
        entered.wait();
        transport.stop_admission();
        transport.clear();
        release.wait();
        assert_eq!(worker.join().unwrap(), Category::InvalidState);
        assert_eq!(transport.stats().cached_entries, 0);
    }

    /// Keep-alive server: empty 200 responses; records each request's connection.
    fn keepalive_server() -> (u16, Arc<std::sync::Mutex<Vec<usize>>>) {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen = Arc::new(std::sync::Mutex::new(Vec::new()));
        let record = seen.clone();
        thread::spawn(move || {
            for (index, socket) in listener.incoming().enumerate() {
                let (mut socket, record) = (socket.unwrap(), record.clone());
                thread::spawn(move || {
                    let mut buffer = Vec::new();
                    let mut byte = [0];
                    while socket.read(&mut byte).is_ok_and(|n| n == 1) {
                        buffer.push(byte[0]);
                        if buffer.ends_with(b"\r\n\r\n") {
                            buffer.clear();
                            record.lock().unwrap().push(index);
                            let response = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n";
                            if socket.write_all(response).is_err() {
                                return;
                            }
                        }
                    }
                });
            }
        });
        (port, seen)
    }

    #[test]
    fn the_peer_check_applies_to_every_response_on_a_reused_socket() {
        let (port, seen) = keepalive_server();
        let origin = format!("http://127.0.0.1:{port}");
        let mut config = Configuration::new(
            &format!("{origin}/reads/"),
            vec![Destination::new(&origin, vec![ip("127.0.0.1").unwrap()]).unwrap()],
        )
        .unwrap();
        config.loopback_http_for_tests = true;
        let url = Url::parse(&format!("{origin}/object")).unwrap();
        let transport = Transport::default();
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let get = |transport: &Transport| {
            runtime.block_on(async {
                let response = transport
                    .get(&config, url.clone(), HeaderMap::new(), false, None)
                    .await?;
                response.bytes().await.map_err(classify).map(|_| ())
            })
        };
        get(&transport).unwrap();
        // The admitted set no longer contains the reused socket's peer.
        *transport.peer_check_override.lock().unwrap() =
            Some(vec![SocketAddr::from(([127, 0, 0, 2], port))]);
        assert_eq!(
            get(&transport).unwrap_err().category,
            Category::NetworkPolicy
        );
        *transport.peer_check_override.lock().unwrap() = None;
        get(&transport).unwrap();
        let seen = seen.lock().unwrap().clone();
        assert_eq!(seen.len(), 3);
        // The rejected response arrived on the reused socket; a complete empty
        // message is re-pooled before the check, and the next response is
        // checked again.
        assert_eq!(seen[1], seen[0]);
    }

    /// Keep-alive server for RFC 0004 phase 3: counts accepted connections and
    /// every byte each one received, and records each request's connection.
    struct Counting {
        port: u16,
        accepted: Arc<std::sync::atomic::AtomicUsize>,
        bytes: Arc<std::sync::Mutex<Vec<usize>>>,
        seen: Arc<std::sync::Mutex<Vec<usize>>>,
    }

    fn counting_server() -> Counting {
        use std::io::{Read, Write};
        use std::sync::atomic::AtomicUsize;
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let accepted = Arc::new(AtomicUsize::new(0));
        let bytes = Arc::new(std::sync::Mutex::new(Vec::new()));
        let seen = Arc::new(std::sync::Mutex::new(Vec::new()));
        let (count, all, record) = (accepted.clone(), bytes.clone(), seen.clone());
        thread::spawn(move || {
            for (index, socket) in listener.incoming().enumerate() {
                let mut socket = socket.unwrap();
                count.fetch_add(1, Ordering::SeqCst);
                all.lock().unwrap().push(0);
                let (all, record) = (all.clone(), record.clone());
                thread::spawn(move || {
                    let mut buffer = Vec::new();
                    let mut byte = [0];
                    while socket.read(&mut byte).is_ok_and(|n| n == 1) {
                        all.lock().unwrap()[index] += 1;
                        buffer.push(byte[0]);
                        if buffer.ends_with(b"\r\n\r\n") {
                            buffer.clear();
                            record.lock().unwrap().push(index);
                            let response = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n";
                            if socket.write_all(response).is_err() {
                                return;
                            }
                        }
                    }
                });
            }
        });
        Counting {
            port,
            accepted,
            bytes,
            seen,
        }
    }

    fn preconnect_config(port: u16) -> Arc<Configuration> {
        let origin = format!("http://127.0.0.1:{port}");
        let mut config = Configuration::new(
            &format!("{origin}/reads/"),
            vec![Destination::new(&origin, vec![ip("127.0.0.1").unwrap()]).unwrap()],
        )
        .unwrap();
        config.loopback_http_for_tests = true;
        Arc::new(config)
    }

    fn runtime() -> tokio::runtime::Runtime {
        tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap()
    }

    #[test]
    fn preconnect_requires_enablement_data_admission_and_an_open_transport() {
        let server = counting_server();
        let query = tokio_util::sync::CancellationToken::new();
        type Change = fn(&mut Configuration);
        let cases: [(&str, Change); 3] = [
            ("sequential fetching", |c| c.limits.parallel_ranges = 1),
            ("disabled", |c| c.limits.data_preconnect = false),
            // Plain HTTP outside the explicit loopback test mode fails the
            // data-class admission of the service origin.
            ("admission", |c| c.loopback_http_for_tests = false),
        ];
        for (what, change) in cases {
            let mut config = (*preconnect_config(server.port)).clone();
            change(&mut config);
            let transport = Arc::new(Transport::default());
            assert!(
                Transport::preconnect(&transport, &Arc::new(config), &query).is_none(),
                "{what}"
            );
            assert_eq!(transport.stats().cached_entries, 0, "{what}");
        }
        // After final close nothing is admitted.
        let transport = Arc::new(Transport::default());
        transport.stop_admission();
        assert!(
            Transport::preconnect(&transport, &preconnect_config(server.port), &query).is_none()
        );
        thread::sleep(std::time::Duration::from_millis(50));
        assert_eq!(server.accepted.load(Ordering::SeqCst), 0);
        assert_eq!(transport.stats().preconnects, 0);
    }

    #[test]
    fn a_preconnected_socket_carries_nothing_until_a_data_request_and_is_peer_checked() {
        let server = counting_server();
        let config = preconnect_config(server.port);
        let transport = Arc::new(Transport::default());
        let runtime = runtime();
        let query = tokio_util::sync::CancellationToken::new();
        let (handle, task) = Transport::preconnect(&transport, &config, &query).unwrap();
        let task = runtime.spawn(task);
        let warm = transport.cache().warm.clone().unwrap().1;
        runtime.block_on(async {
            while warm.ready_count() == 0 {
                tokio::time::sleep(std::time::Duration::from_millis(1)).await;
            }
        });
        // Connected and idle: no byte was written on it.
        assert_eq!(server.accepted.load(Ordering::SeqCst), 1);
        assert_eq!(*server.bytes.lock().unwrap(), [0]);
        assert_eq!(transport.stats().preconnects, 1);
        let url = Url::parse(&format!("http://127.0.0.1:{}/object", server.port)).unwrap();
        let get = |transport: &Transport| {
            runtime.block_on(async {
                let response = transport
                    .get(&config, url.clone(), HeaderMap::new(), false, None)
                    .await?;
                response.bytes().await.map_err(classify).map(|_| ())
            })
        };
        // The data request takes the pre-connected socket, and the connected
        // peer check applies to it like to any other socket.
        *transport.peer_check_override.lock().unwrap() =
            Some(vec![SocketAddr::from(([127, 0, 0, 2], server.port))]);
        assert_eq!(
            get(&transport).unwrap_err().category,
            Category::NetworkPolicy
        );
        *transport.peer_check_override.lock().unwrap() = None;
        get(&transport).unwrap();
        assert_eq!(*server.seen.lock().unwrap(), [0, 0]);
        assert_eq!(server.accepted.load(Ordering::SeqCst), 1);
        let stats = transport.stats();
        assert_eq!((stats.preconnects, stats.preconnects_used), (1, 1));
        // The claim ended the pre-connect task.
        runtime.block_on(task).unwrap();
        assert_eq!(warm.len(), 0);
        drop(handle);
        // The entry was used just now: a new pre-connect is skipped.
        assert!(Transport::preconnect(&transport, &config, &query).is_none());
    }

    #[test]
    fn an_unclaimed_preconnect_closes_when_dropped_or_cancelled() {
        let server = counting_server();
        let config = preconnect_config(server.port);
        let runtime = runtime();
        for cancel_query in [false, true] {
            let transport = Arc::new(Transport::default());
            let query = tokio_util::sync::CancellationToken::new();
            let (handle, task) = Transport::preconnect(&transport, &config, &query).unwrap();
            let task = runtime.spawn(task);
            let warm = transport.cache().warm.clone().unwrap().1;
            runtime.block_on(async {
                while warm.ready_count() == 0 {
                    tokio::time::sleep(std::time::Duration::from_millis(1)).await;
                }
            });
            if cancel_query {
                query.cancel();
            } else {
                drop(handle);
            }
            runtime.block_on(task).unwrap();
            assert_eq!(warm.len(), 0);
        }
        // Neither socket carried a byte; both were accepted and closed.
        assert_eq!(server.accepted.load(Ordering::SeqCst), 2);
        assert_eq!(*server.bytes.lock().unwrap(), [0, 0]);
        assert!(server.seen.lock().unwrap().is_empty());
    }

    #[test]
    fn a_refused_preconnect_ends_without_a_socket() {
        let port = {
            let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            listener.local_addr().unwrap().port()
        };
        let config = preconnect_config(port);
        let transport = Arc::new(Transport::default());
        let runtime = runtime();
        let query = tokio_util::sync::CancellationToken::new();
        let (_handle, task) = Transport::preconnect(&transport, &config, &query).unwrap();
        let warm = transport.cache().warm.clone().unwrap().1;
        assert_eq!(warm.len(), 1);
        runtime.block_on(task);
        assert_eq!(warm.len(), 0);
        let stats = transport.stats();
        assert_eq!((stats.preconnects, stats.preconnects_used), (1, 0));
    }

    #[test]
    fn the_capture_connector_never_connects_outside_a_preconnect() {
        let server = counting_server();
        let config = preconnect_config(server.port);
        let url = Url::parse(&format!("http://127.0.0.1:{}/", server.port)).unwrap();
        let addresses = [address(server.port)];
        let warm = Arc::new(warm::Warm::new(Arc::default()));
        let capture = build_client(
            &config,
            &url,
            &addresses,
            0,
            Layer::Capture(warm::Capture(warm.clone())),
        )
        .unwrap();
        let runtime = runtime();
        // Without a pre-connect id the connector refuses at once.
        let error = runtime
            .block_on(capture.get(url.clone()).send())
            .unwrap_err();
        assert!(error.is_connect());
        // With one it connects, keeps the socket and still fails the request.
        warm.insert(7);
        let error = runtime
            .block_on(warm::PRECONNECT.scope(7, capture.get(url).send()))
            .unwrap_err();
        assert!(error.is_connect());
        assert_eq!(warm.ready_count(), 1);
        thread::sleep(std::time::Duration::from_millis(50));
        assert_eq!(server.accepted.load(Ordering::SeqCst), 1);
        assert_eq!(*server.bytes.lock().unwrap(), [0]);
        assert!(server.seen.lock().unwrap().is_empty());
    }

    #[test]
    fn one_waiter_reserves_a_pending_preconnect_and_others_connect_at_once() {
        let runtime = runtime();
        runtime.block_on(async {
            let warm = Arc::new(warm::Warm::new(Arc::default()));
            // The first claim reserves the pending pre-connect; a second one
            // finds nothing it may wait for.
            warm.insert(1);
            let first = tokio::spawn({
                let warm = warm.clone();
                async move { warm.claim_for_test(None).await }
            });
            tokio::task::yield_now().await;
            assert!(warm.claim_for_test(None).await.is_none());
            warm.deposit_for_test(1, Box::new(42u32));
            let connection = first.await.unwrap().unwrap();
            assert_eq!(*connection.downcast::<u32>().unwrap(), 42);
            assert_eq!(warm.len(), 0);
            // A pre-connect that ends without a connection releases its waiter.
            warm.insert(2);
            let waiter = tokio::spawn({
                let warm = warm.clone();
                async move { warm.claim_for_test(None).await }
            });
            tokio::task::yield_now().await;
            warm.remove(2);
            assert!(waiter.await.unwrap().is_none());
            // A dropped waiter releases its reservation for the next one.
            warm.insert(3);
            let dropped = tokio::spawn({
                let warm = warm.clone();
                async move { warm.claim_for_test(None).await }
            });
            tokio::task::yield_now().await;
            dropped.abort();
            let _ = dropped.await;
            let next = tokio::spawn({
                let warm = warm.clone();
                async move { warm.claim_for_test(None).await }
            });
            tokio::task::yield_now().await;
            warm.deposit_for_test(3, Box::new(3u32));
            assert!(next.await.unwrap().is_some());
            // A deposit for a pre-connect that already ended is dropped.
            warm.deposit_for_test(4, Box::new(4u32));
            assert_eq!(warm.len(), 0);
        });
    }

    #[test]
    fn a_designated_preconnect_serves_only_its_claimant() {
        let runtime = runtime();
        runtime.block_on(async {
            let warm = Arc::new(warm::Warm::new(Arc::default()));
            warm.insert(5);
            warm.designate(5);
            // Pending: other requests neither wait for it nor reserve it.
            assert!(warm.claim_for_test(None).await.is_none());
            assert!(warm.claim_for_test(Some(6)).await.is_none());
            let claimant = tokio::spawn({
                let warm = warm.clone();
                async move { warm.claim_for_test(Some(5)).await }
            });
            tokio::task::yield_now().await;
            warm.deposit_for_test(5, Box::new(5u32));
            assert!(claimant.await.unwrap().is_some());
            // Ready: still only for its claimant.
            warm.insert(7);
            warm.designate(7);
            warm.deposit_for_test(7, Box::new(7u32));
            assert!(warm.claim_for_test(None).await.is_none());
            assert_eq!(warm.ready_count(), 1);
            assert!(warm.claim_for_test(Some(7)).await.is_some());
            assert_eq!(warm.len(), 0);
        });
    }

    #[cfg(unix)]
    #[test]
    fn ack_lookup_finds_exactly_the_socket_of_a_connection() {
        use std::os::fd::AsRawFd;
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let client = std::net::TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let (server, _) = listener.accept().unwrap();
        let (local, peer) = (client.local_addr().unwrap(), client.peer_addr().unwrap());
        assert_eq!(ack::find(local, peer), Some(client.as_raw_fd()));
        // The accepted end of the same connection has the addresses reversed.
        assert_eq!(ack::find(peer, local), Some(server.as_raw_fd()));
        assert!(ack::matches(client.as_raw_fd(), local, peer));
        assert!(!ack::matches(server.as_raw_fd(), local, peer));
        assert!(!ack::matches(listener.as_raw_fd(), local, peer));
        assert!(!ack::matches(-1, local, peer));
        let unrelated = SocketAddr::from(([127, 0, 0, 1], 1));
        assert_eq!(ack::find(local, unrelated), None);
        let stale = client.as_raw_fd();
        drop(client);
        // A closed descriptor no longer names that connection, even if reused.
        assert!(!ack::matches(stale, local, peer));
        assert_eq!(ack::find(local, peer), None);
    }

    #[cfg(unix)]
    fn flush_ok(_: std::os::fd::RawFd) -> bool {
        true
    }

    #[cfg(unix)]
    fn flush_fails(_: std::os::fd::RawFd) -> bool {
        false
    }

    #[cfg(unix)]
    #[test]
    fn ack_lookup_skips_fresh_sockets_and_scans_once_off_the_request_path() {
        use ack::State;
        use std::os::fd::AsRawFd;
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let client = std::net::TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let (local, peer) = (client.local_addr().unwrap(), client.peer_addr().unwrap());
        let fd = client.as_raw_fd();
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .unwrap();
        let context = runtime.enter();
        let sockets = ack::Sockets::default();
        // The first response is on a fresh socket: recorded, never looked up.
        sockets.observe(local, peer, flush_ok);
        assert_eq!(sockets.states(), vec![State::First]);
        assert_eq!(sockets.flushes(), 0);
        // The second starts one background scan, which flushes on success.
        sockets.observe(local, peer, flush_ok);
        sockets.settle();
        assert_eq!(sockets.state(local, peer), Some(State::Found(fd)));
        assert_eq!(sockets.flushes(), 1);
        // Later responses check the cached descriptor inline.
        sockets.observe(local, peer, flush_ok);
        assert_eq!(sockets.flushes(), 2);
        // A failed option is not counted.
        sockets.observe(local, peer, flush_fails);
        assert_eq!(sockets.flushes(), 2);
        // A cached descriptor that no longer names the connection is rescanned.
        sockets.set_all(State::Found(-1));
        sockets.observe(local, peer, flush_ok);
        sockets.settle();
        assert_eq!(sockets.state(local, peer), Some(State::Found(fd)));
        assert_eq!(sockets.flushes(), 3);
        // A connection whose socket is not found stays missing and unflushed.
        let unrelated = SocketAddr::from(([127, 0, 0, 1], 1));
        for _ in 0..3 {
            sockets.observe(local, unrelated, flush_ok);
            sockets.settle();
        }
        assert_eq!(sockets.state(local, unrelated), Some(State::Missing));
        // After the socket closes its descriptor no longer matches, and the
        // rescan finds nothing.
        drop(client);
        sockets.observe(local, peer, flush_ok);
        sockets.settle();
        assert_eq!(sockets.state(local, peer), Some(State::Missing));
        assert_eq!(sockets.flushes(), 3);
        drop(context);
        // Without a runtime there is no scan; the connection is marked missing.
        let other = ack::Sockets::default();
        other.observe(local, peer, flush_ok);
        other.observe(local, peer, flush_ok);
        assert_eq!(other.states(), vec![State::Missing]);
        assert_eq!(other.flushes(), 0);
    }

    #[cfg(unix)]
    #[test]
    fn ack_cache_is_bounded_and_evicts_the_least_recently_used_connection() {
        use ack::State;
        let sockets = ack::Sockets::default();
        let peer = address(1);
        for port in 1..=ack::MAX_SOCKETS as u16 {
            sockets.observe(address(port), peer, flush_ok);
        }
        // A hit refreshes the oldest entry (no runtime here: no scan).
        sockets.observe(address(1), peer, flush_ok);
        sockets.observe(address(100), peer, flush_ok);
        assert_eq!(sockets.states().len(), ack::MAX_SOCKETS);
        assert_eq!(sockets.state(address(1), peer), Some(State::Missing));
        assert_eq!(sockets.state(address(2), peer), None);
        assert_eq!(sockets.state(address(3), peer), Some(State::First));
        assert_eq!(sockets.state(address(100), peer), Some(State::First));
    }

    /// RFC 0008: every socket that can serve a response at the largest valid
    /// limits stays cached, so none is evicted and found again by a scan.
    #[cfg(unix)]
    #[test]
    fn ack_cache_holds_every_pooled_socket_of_the_parallel_range_bound() {
        use crate::model::{MAX_PARALLEL_RANGES, MAX_QUERIES};
        use ack::State;
        let bound = |queries: usize, parallel: usize| (MAX_CACHED_ORIGINS + queries) * parallel;
        let defaults = crate::Limits::default();
        assert_eq!(bound(defaults.max_queries, defaults.parallel_ranges), 24);
        assert_eq!(ack::MAX_SOCKETS, bound(MAX_QUERIES, MAX_PARALLEL_RANGES));
        let sockets = ack::Sockets::default();
        let peer = address(1);
        // Two rounds over the largest bound: the second response of each
        // socket is a hit (no runtime here, so its scan marks it missing).
        for _ in 0..2 {
            for port in 1..=ack::MAX_SOCKETS as u16 {
                sockets.observe(address(port), peer, flush_ok);
            }
        }
        assert_eq!(sockets.states(), vec![State::Missing; ack::MAX_SOCKETS]);
        // One socket more evicts only the least recently used one.
        sockets.observe(address(1000), peer, flush_ok);
        assert_eq!(sockets.states().len(), ack::MAX_SOCKETS);
        assert_eq!(sockets.state(address(1), peer), None);
        assert_eq!(sockets.state(address(2), peer), Some(State::Missing));
    }

    #[cfg(unix)]
    #[test]
    fn ack_scans_and_flushes_never_hold_the_cache_lock() {
        use std::{
            os::fd::RawFd,
            sync::{
                OnceLock,
                atomic::{AtomicUsize, Ordering},
            },
        };
        static SOCKETS: OnceLock<ack::Sockets> = OnceLock::new();
        static UNLOCKED: AtomicUsize = AtomicUsize::new(0);
        fn flush(_: RawFd) -> bool {
            if !SOCKETS.get().unwrap().locked() {
                UNLOCKED.fetch_add(1, Ordering::Relaxed);
            }
            true
        }
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let client = std::net::TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let (local, peer) = (client.local_addr().unwrap(), client.peer_addr().unwrap());
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .unwrap();
        let _context = runtime.enter();
        let sockets = SOCKETS.get_or_init(ack::Sockets::default);
        sockets.observe(local, peer, flush);
        sockets.observe(local, peer, flush);
        // Wait on the counter, not the lock, while the scan runs.
        let end = std::time::Instant::now() + std::time::Duration::from_secs(10);
        while sockets.flushes() < 1 {
            assert!(std::time::Instant::now() < end, "scan did not flush");
            thread::sleep(std::time::Duration::from_millis(1));
        }
        sockets.settle();
        sockets.observe(local, peer, flush);
        assert_eq!(sockets.flushes(), 2);
        assert_eq!(UNLOCKED.load(Ordering::Relaxed), 2);
    }

    /// Keep-alive server that writes each head and body in separate sends and
    /// leaves Nagle enabled, like the pinned htsget-axum data server and the
    /// Python benchmark gateway. Records each request's connection index.
    #[cfg(target_os = "linux")]
    fn split_write_server(body: &'static [u8]) -> (u16, Arc<std::sync::Mutex<Vec<usize>>>) {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen = Arc::new(std::sync::Mutex::new(Vec::new()));
        let record = seen.clone();
        thread::spawn(move || {
            for (index, socket) in listener.incoming().enumerate() {
                let (mut socket, record) = (socket.unwrap(), record.clone());
                thread::spawn(move || {
                    let mut buffer = Vec::new();
                    let mut byte = [0];
                    while socket.read(&mut byte).is_ok_and(|n| n == 1) {
                        buffer.push(byte[0]);
                        if buffer.ends_with(b"\r\n\r\n") {
                            buffer.clear();
                            record.lock().unwrap().push(index);
                            let head = format!(
                                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n",
                                body.len()
                            );
                            if socket.write_all(head.as_bytes()).is_err()
                                || socket.write_all(body).is_err()
                            {
                                return;
                            }
                        }
                    }
                });
            }
        });
        (port, seen)
    }

    #[cfg(target_os = "linux")]
    struct SplitWrite {
        config: Configuration,
        url: Url,
        runtime: tokio::runtime::Runtime,
        seen: Arc<std::sync::Mutex<Vec<usize>>>,
    }

    #[cfg(target_os = "linux")]
    const SPLIT_BODY: &[u8] = &[7; 100];

    #[cfg(target_os = "linux")]
    impl SplitWrite {
        fn new() -> Self {
            let (port, seen) = split_write_server(SPLIT_BODY);
            let origin = format!("http://127.0.0.1:{port}");
            let mut config = Configuration::new(
                &format!("{origin}/reads/"),
                vec![Destination::new(&origin, vec![ip("127.0.0.1").unwrap()]).unwrap()],
            )
            .unwrap();
            config.loopback_http_for_tests = true;
            let runtime = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap();
            let url = Url::parse(&format!("{origin}/object")).unwrap();
            Self {
                config,
                url,
                runtime,
                seen,
            }
        }

        /// One data request; returns its elapsed time after checking the bytes.
        fn get(&self, transport: &Transport) -> std::time::Duration {
            self.get_with(transport, HeaderMap::new())
        }

        fn get_with(&self, transport: &Transport, headers: HeaderMap) -> std::time::Duration {
            let began = std::time::Instant::now();
            let body = self.runtime.block_on(async {
                let response = transport
                    .get(&self.config, self.url.clone(), headers, false, None)
                    .await
                    .unwrap();
                response.bytes().await.unwrap()
            });
            assert_eq!(&body[..], SPLIT_BODY);
            began.elapsed()
        }
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn only_responses_on_reused_pooled_sockets_flush_their_delayed_ack() {
        use ack::State;
        let server = SplitWrite::new();
        let transport = Transport::default();
        // The first response is on a fresh socket and is never looked up.
        server.get(&transport);
        assert_eq!(transport.ack_sockets.states(), vec![State::First]);
        assert_eq!(transport.stats().ack_flushes, 0);
        // The second finds the socket in the background and flushes it.
        server.get(&transport);
        transport.ack_sockets.settle();
        assert!(matches!(
            transport.ack_sockets.states()[..],
            [State::Found(_)]
        ));
        assert_eq!(transport.stats().ack_flushes, 1);
        // Later responses use the cached descriptor.
        for _ in 0..4 {
            server.get(&transport);
        }
        assert_eq!(transport.stats().ack_flushes, 5);
        // A data request with a header outside the pooling allowlist uses a
        // fresh unpooled client and is never looked up.
        let mut headers = HeaderMap::new();
        headers.insert("x-api-key", "synthetic".parse().unwrap());
        for _ in 0..3 {
            server.get_with(&transport, headers.clone());
        }
        assert_eq!(transport.stats().ack_flushes, 5);
        assert_eq!(transport.stats().uncached_requests, 3);
        assert_eq!(transport.ack_sockets.states().len(), 1);
        assert_eq!(*server.seen.lock().unwrap(), [0, 0, 0, 0, 0, 0, 1, 2, 3]);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_stale_or_missing_ack_descriptor_never_affects_the_response() {
        use ack::State;
        use hyper_util::client::legacy::connect::HttpInfo;
        let server = SplitWrite::new();
        let transport = Transport::default();
        server.get(&transport);
        server.get(&transport);
        transport.ack_sockets.settle();
        let real = transport.ack_sockets.states();
        assert!(matches!(real[..], [State::Found(_)]));
        // A cached descriptor that no longer names the connection is rescanned.
        transport.ack_sockets.set_all(State::Found(-1));
        server.get(&transport);
        transport.ack_sockets.settle();
        assert_eq!(transport.ack_sockets.states(), real);
        assert_eq!(transport.stats().ack_flushes, 2);
        assert!(!ack::quickack(-1));
        let mut response = server
            .runtime
            .block_on(transport.get(
                &server.config,
                server.url.clone(),
                HeaderMap::new(),
                false,
                None,
            ))
            .unwrap();
        assert_eq!(transport.stats().ack_flushes, 3);
        // An unpooled response, or one without connection information, is
        // served unchanged.
        transport.flush_ack(&response, false);
        response.extensions_mut().remove::<HttpInfo>();
        transport.flush_ack(&response, true);
        assert_eq!(transport.stats().ack_flushes, 3);
        let body = server.runtime.block_on(response.bytes()).unwrap();
        assert_eq!(&body[..], SPLIT_BODY);
        assert_eq!(*server.seen.lock().unwrap(), vec![0; 4]);
    }

    /// Regular check: without the flush each of these responses waits for the
    /// delayed-ACK timer (about 40 ms; see the ignored paired diagnostic).
    #[cfg(target_os = "linux")]
    #[test]
    fn reused_split_responses_do_not_wait_for_the_delayed_ack_timer() {
        let server = SplitWrite::new();
        let transport = Transport::default();
        server.get(&transport);
        server.get(&transport);
        transport.ack_sockets.settle();
        let mut times: Vec<_> = (0..11).map(|_| server.get(&transport)).collect();
        times.sort();
        assert!(times[5] < std::time::Duration::from_millis(20), "{times:?}");
        assert_eq!(transport.stats().ack_flushes, 12);
        assert_eq!(server.seen.lock().unwrap().iter().max(), Some(&0));
    }

    /// Diagnostic, run explicitly (`--ignored --nocapture`, see
    /// .github/workflows/ack-diagnostic.yml): per-request time on a reused
    /// socket against a split-write server, with and without the ACK flush.
    #[cfg(target_os = "linux")]
    #[test]
    #[ignore = "timing diagnostic; run explicitly on Linux"]
    fn diagnostic_reused_socket_delayed_ack_stall() {
        let median = |flush: bool| {
            let server = SplitWrite::new();
            let transport = Transport::default();
            transport
                .ack_flush_disabled
                .store(!flush, std::sync::atomic::Ordering::Relaxed);
            server.get(&transport);
            server.get(&transport);
            transport.ack_sockets.settle();
            let mut times: Vec<_> = (0..20).map(|_| server.get(&transport)).collect();
            assert_eq!(server.seen.lock().unwrap().iter().max(), Some(&0));
            times.sort();
            times[times.len() / 2]
        };
        let (without, with) = (median(false), median(true));
        println!(
            "reused socket, 100-byte split-write responses: median without flush {without:?}, with flush {with:?}"
        );
        assert!(with < std::time::Duration::from_millis(10), "{with:?}");
    }
}
