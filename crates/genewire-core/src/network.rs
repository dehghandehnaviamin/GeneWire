use crate::{Category, Configuration, Error, Result, error::err};
use reqwest::{
    Response,
    header::{HeaderMap, HeaderValue},
};
use std::{
    collections::VecDeque,
    net::{IpAddr, SocketAddr},
    sync::{Arc, Mutex, MutexGuard},
};
use url::Url;

const MAX_CACHED_ORIGINS: usize = 4;

#[derive(Default)]
struct Cache {
    closed: bool,
    entries: VecDeque<(url::Origin, Arc<reqwest::Client>)>,
}

/// Configuration reuse only: every client still has zero idle connections.
/// Owned by one immutable Configuration; request credentials are never cached.
#[derive(Default)]
pub(crate) struct Transport {
    cache: Mutex<Cache>,
    #[cfg(test)]
    before_retain: Mutex<Option<Box<dyn FnOnce() + Send>>>,
}

impl Transport {
    fn cache(&self) -> MutexGuard<'_, Cache> {
        self.cache
            .lock()
            .unwrap_or_else(|poison| poison.into_inner())
    }

    pub(crate) fn stop_admission(&self) {
        self.cache().closed = true;
    }

    pub(crate) fn clear(&self) {
        self.cache().entries.clear();
    }

    fn cached(cache: &mut Cache, origin: &url::Origin) -> Option<Arc<reqwest::Client>> {
        let index = cache.entries.iter().position(|(key, _)| key == origin)?;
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
    ) -> Result<Arc<reqwest::Client>> {
        let origin = url.origin();
        {
            let mut cache = self.cache();
            if cache.closed {
                return err(Category::InvalidState);
            }
            if let Some(client) = Self::cached(&mut cache, &origin) {
                return Ok(client);
            }
        }
        // Construction and certificate setup do not hold a lock or block close.
        // At most four admitted queries can construct concurrently. Recheck
        // final close and concurrent same-origin insertion before retention.
        let client = Arc::new(build_client(config, url, addresses)?);
        #[cfg(test)]
        if let Some(hook) = self.before_retain.lock().unwrap().take() {
            hook();
        }
        let mut cache = self.cache();
        if cache.closed {
            return err(Category::InvalidState);
        }
        if let Some(existing) = Self::cached(&mut cache, &origin) {
            return Ok(existing);
        }
        if cache.entries.len() == MAX_CACHED_ORIGINS {
            cache.entries.pop_front();
        }
        cache.entries.push_back((origin, client.clone()));
        Ok(client)
    }
}

fn build_client(
    config: &Configuration,
    url: &Url,
    addresses: &[SocketAddr],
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
        .pool_max_idle_per_host(0)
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

/// Pin the connector to operator-supplied IPs; do not invoke ambient DNS.
/// No proxy, ambient credentials, automatic redirect, retry or content decoding.
impl Transport {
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
            let client = self.client(config, &url, &addresses)?;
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
            // Pinning is authoritative; checking the peer also detects connector regressions.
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
    use std::{sync::Barrier, thread};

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

    fn entry(transport: &Transport, config: &Configuration, port: u16) -> Arc<reqwest::Client> {
        let url = Url::parse(&format!("http://127.0.0.1:{port}/object")).unwrap();
        transport
            .client(config, &url, &[SocketAddr::from(([127, 0, 0, 1], port))])
            .unwrap()
    }

    #[test]
    fn bounded_lru_reuses_configuration_and_preserves_active_owners_on_eviction() {
        let transport = Transport::default();
        let config = config();
        let active = entry(&transport, &config, 10000);
        assert!(Arc::ptr_eq(&active, &entry(&transport, &config, 10000)));
        let weak = Arc::downgrade(&active);
        for port in 10001..10010 {
            entry(&transport, &config, port);
            assert!(transport.cache().entries.len() <= MAX_CACHED_ORIGINS);
        }
        assert_eq!(transport.cache().entries.len(), 4);
        assert_eq!(Arc::strong_count(&active), 1);
        assert!(weak.upgrade().is_some());
        drop(active);
        assert!(weak.upgrade().is_none());
        let recent = entry(&transport, &config, 10009);
        entry(&transport, &config, 10010);
        assert!(Arc::ptr_eq(&recent, &entry(&transport, &config, 10009)));
        transport.stop_admission();
        transport.clear();
        assert!(transport.cache().entries.is_empty());
    }

    #[test]
    fn concurrent_same_origin_builds_retain_one_owner() {
        let transport = Arc::new(Transport::default());
        let barrier = Arc::new(Barrier::new(4));
        let workers = (0..4)
            .map(|_| {
                let (transport, barrier) = (transport.clone(), barrier.clone());
                thread::spawn(move || {
                    barrier.wait();
                    entry(&transport, &config(), 10000)
                })
            })
            .collect::<Vec<_>>();
        let clients = workers
            .into_iter()
            .map(|w| w.join().unwrap())
            .collect::<Vec<_>>();
        assert!(
            clients
                .iter()
                .all(|client| Arc::ptr_eq(client, &clients[0]))
        );
        assert_eq!(transport.cache().entries.len(), 1);
    }

    #[test]
    fn final_close_wins_against_inflight_configuration_construction() {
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
                .client(&config, &url, &[SocketAddr::from(([127, 0, 0, 1], 10000))])
                .err()
                .unwrap()
                .category
        });
        entered.wait();
        transport.stop_admission();
        transport.clear();
        release.wait();
        assert_eq!(worker.join().unwrap(), Category::InvalidState);
        assert!(transport.cache().entries.is_empty());
    }
}
