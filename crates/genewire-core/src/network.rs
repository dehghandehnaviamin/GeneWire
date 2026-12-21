use crate::{Category, Configuration, Error, Result, error::err};
use reqwest::{
    Response,
    header::{HeaderMap, HeaderValue},
};
use std::{
    collections::VecDeque,
    net::{IpAddr, SocketAddr},
    sync::{Mutex, MutexGuard},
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

#[derive(Default)]
struct Cache {
    closed: bool,
    entries: VecDeque<(Key, reqwest::Client)>,
    stats: TransportStats,
}

/// Owned by one native Client and its immutable Configuration. Request
/// credentials are never stored in a cached client.
#[derive(Default)]
pub(crate) struct Transport {
    cache: Mutex<Cache>,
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
        let entries = std::mem::take(&mut self.cache().entries);
        drop(entries);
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
            ..cache.stats
        }
    }

    fn cached(cache: &mut Cache, key: &Key) -> Option<reqwest::Client> {
        let index = cache.entries.iter().position(|(k, _)| k == key)?;
        let entry = cache.entries.remove(index)?;
        let client = entry.1.clone();
        cache.entries.push_back(entry);
        Some(client)
    }

    fn client(
        &self,
        config: &Configuration,
        url: &Url,
        addresses: &[SocketAddr],
        control: bool,
        poolable: bool,
    ) -> Result<reqwest::Client> {
        if !control && !poolable {
            // A possible ticket-supplied header credential never shares a socket.
            {
                let mut cache = self.cache();
                if cache.closed {
                    return err(Category::InvalidState);
                }
                cache.stats.uncached_requests += 1;
            }
            return build_client(config, url, addresses, 0);
        }
        let mut sorted = addresses.to_vec();
        sorted.sort_unstable();
        sorted.dedup();
        let key = Key {
            origin: url.origin(),
            addresses: sorted,
            control,
        };
        {
            let mut cache = self.cache();
            if cache.closed {
                return err(Category::InvalidState);
            }
            if let Some(client) = Self::cached(&mut cache, &key) {
                cache.stats.hits += 1;
                return Ok(client);
            }
        }
        // Construction does not hold the lock or block close. Recheck final
        // close and a concurrent same-key insertion before retention.
        let idle = if control {
            MAX_IDLE_PER_CONTROL_ENTRY
        } else {
            config.limits.parallel_ranges
        };
        let client = build_client(config, url, addresses, idle)?;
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
        cache.entries.push_back((key, client.clone()));
        Ok(client)
    }
}

/// Pin the connector to operator-supplied IPs; do not invoke ambient DNS.
/// No proxy, ambient credentials, automatic redirect, retry or content decoding.
fn build_client(
    config: &Configuration,
    url: &Url,
    addresses: &[SocketAddr],
    idle: usize,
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
        .connect_timeout(config.limits.connect_timeout)
        .tls_version_min(reqwest::tls::Version::TLS_1_2)
        .tls_sslkeylogfile(false)
        .resolve_to_addrs(host, addresses);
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
            let client = self.client(config, &url, &addresses, control, poolable)?;
            headers.insert("accept-encoding", HeaderValue::from_static("identity"));
            if control && let Some(token) = &config.control_token {
                headers.insert(
                    "authorization",
                    HeaderValue::from_str(&format!("Bearer {token}"))
                        .map_err(|_| Error::new(Category::InvalidQuery))?,
                );
            }
            let send = client.get(url.clone()).headers(headers.clone()).send();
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
