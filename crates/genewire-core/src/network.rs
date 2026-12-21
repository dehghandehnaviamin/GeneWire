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

/// RFC 0004 phase 2: bounded owner-local entries, one idle socket per entry.
const MAX_CACHED_ORIGINS: usize = 4;
const MAX_IDLE_PER_ENTRY: usize = 1;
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
    /// Admitted responses whose socket's pending delayed ACK was flushed with
    /// `TCP_QUICKACK` once the head arrived. Always zero outside Linux.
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
    /// Descriptors of recently seen sockets, keyed by (local, peer) address.
    #[cfg(target_os = "linux")]
    ack_sockets: Mutex<Vec<(SocketAddr, SocketAddr, std::os::fd::RawFd)>>,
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
/// reqwest does not expose its socket, so the descriptor is found by the
/// connection's local and peer addresses (`HttpInfo`). The descriptor is a
/// plain integer to the kernel: if the owning connection closes it and the
/// number is reused, the address check or the option fails, or at worst an
/// unrelated TCP socket sends an ACK early. Nothing is read, written or
/// closed, and request bytes, validation and peer checks do not depend on it.
#[cfg(any(target_os = "linux", all(test, unix)))]
mod ack {
    use std::{net::SocketAddr, os::fd::RawFd};

    /// Bound on the descriptor cache: above the RFC 0004 live-socket bound of
    /// four idle plus four busy, with room for background connects.
    #[cfg(target_os = "linux")]
    pub(super) const MAX_SOCKETS: usize = 16;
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

    /// Flush the delayed ACK of this response's head (see `ack`). Best effort:
    /// a response without connection info, or whose socket is not found, is
    /// served unchanged.
    #[cfg(target_os = "linux")]
    fn flush_ack(&self, response: &Response) {
        #[cfg(test)]
        if self
            .ack_flush_disabled
            .load(std::sync::atomic::Ordering::Relaxed)
        {
            return;
        }
        let Some(info) = response
            .extensions()
            .get::<hyper_util::client::legacy::connect::HttpInfo>()
        else {
            return;
        };
        let (local, peer) = (info.local_addr(), info.remote_addr());
        let fd = {
            let mut sockets = self
                .ack_sockets
                .lock()
                .unwrap_or_else(|poison| poison.into_inner());
            let cached = sockets
                .iter()
                .position(|&(l, p, _)| l == local && p == peer);
            match cached {
                Some(index) if ack::matches(sockets[index].2, local, peer) => {
                    Some(sockets[index].2)
                }
                _ => {
                    if let Some(index) = cached {
                        sockets.remove(index);
                    }
                    let found = ack::find(local, peer);
                    if let Some(fd) = found {
                        if sockets.len() == ack::MAX_SOCKETS {
                            sockets.remove(0);
                        }
                        sockets.push((local, peer, fd));
                    }
                    found
                }
            }
        };
        if fd.is_some_and(ack::quickack) {
            self.cache().stats.ack_flushes += 1;
        }
    }

    pub(crate) fn stats(&self) -> TransportStats {
        let cache = self.cache();
        TransportStats {
            cached_entries: cache.entries.len(),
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
            return build_client(config, url, addresses, false);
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
        let client = build_client(config, url, addresses, true)?;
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
    pooled: bool,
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
        .pool_max_idle_per_host(if pooled { MAX_IDLE_PER_ENTRY } else { 0 })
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
    pub(crate) async fn get(
        &self,
        config: &Configuration,
        mut url: Url,
        mut headers: HeaderMap,
        control: bool,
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
            let response = tokio::time::timeout(
                config.limits.idle_timeout,
                client.get(url.clone()).headers(headers.clone()).send(),
            )
            .await
            .map_err(|_| Error::new(Category::DeadlineExceeded))?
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
            self.flush_ack(&response);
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
                    .get(&config, url.clone(), HeaderMap::new(), false)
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
            let began = std::time::Instant::now();
            let body = self.runtime.block_on(async {
                let response = transport
                    .get(&self.config, self.url.clone(), HeaderMap::new(), false)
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
    fn every_response_on_a_reused_socket_flushes_its_delayed_ack() {
        let server = SplitWrite::new();
        let transport = Transport::default();
        for _ in 0..6 {
            server.get(&transport);
        }
        assert_eq!(*server.seen.lock().unwrap(), vec![0; 6]);
        assert_eq!(transport.stats().ack_flushes, 6);
        // One cached descriptor: the reused socket.
        assert_eq!(transport.ack_sockets.lock().unwrap().len(), 1);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_stale_or_missing_ack_descriptor_never_affects_the_response() {
        use hyper_util::client::legacy::connect::HttpInfo;
        let server = SplitWrite::new();
        let transport = Transport::default();
        server.get(&transport);
        let real = transport.ack_sockets.lock().unwrap()[0].2;
        // A cached descriptor that no longer names the connection is replaced.
        transport.ack_sockets.lock().unwrap()[0].2 = -1;
        server.get(&transport);
        assert_eq!(transport.ack_sockets.lock().unwrap()[0].2, real);
        assert_eq!(transport.stats().ack_flushes, 2);
        assert!(!ack::quickack(-1));
        // A response without connection information is served unchanged.
        let mut response = server
            .runtime
            .block_on(transport.get(&server.config, server.url.clone(), HeaderMap::new(), false))
            .unwrap();
        response.extensions_mut().remove::<HttpInfo>();
        transport.flush_ack(&response);
        assert_eq!(transport.stats().ack_flushes, 3);
        let body = server.runtime.block_on(response.bytes()).unwrap();
        assert_eq!(&body[..], SPLIT_BODY);
        // Entries that match no connection fill the bound; the oldest one is
        // evicted for the real socket.
        *transport.ack_sockets.lock().unwrap() = (1..=ack::MAX_SOCKETS as u16)
            .map(|port| (address(port), address(1), -1))
            .collect();
        server.get(&transport);
        assert_eq!(transport.stats().ack_flushes, 4);
        let sockets = transport.ack_sockets.lock().unwrap();
        assert_eq!(sockets.len(), ack::MAX_SOCKETS);
        assert_eq!(sockets[0].0, address(2));
        assert_eq!(sockets.last().unwrap().2, real);
        assert_eq!(*server.seen.lock().unwrap(), vec![0; 4]);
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
