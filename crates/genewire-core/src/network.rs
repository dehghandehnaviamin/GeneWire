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
}
