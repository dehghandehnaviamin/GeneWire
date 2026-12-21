//! RFC 0004 phase 2: actual sockets under one idle HTTP/1.1 connection per
//! cached origin entry. Socket evidence comes from the server side only.
use genewire_core::{Category, Client, Configuration, Destination, Query, Stream};
use serde_json::json;
use std::{
    io::{ErrorKind, Read, Write},
    net::{Shutdown, TcpListener, TcpStream},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

const DATA: &[u8] = b"ABCDEFGHIJKLMNOP";
const ETAG: &str = "\"reuse-v1\"";

enum Reply {
    /// Keep the connection open for the next request.
    Keep(Vec<u8>),
    /// Write the response, then close without announcing it.
    Close(Vec<u8>),
    /// Read the request, then close without any response byte.
    Drop,
    /// Write a prefix, then stall until the client closes or the limit passes.
    Stall(Vec<u8>),
}

#[derive(Default)]
struct State {
    accepted: AtomicUsize,
    open: AtomicUsize,
    /// Connections whose client closed while the server waited to read.
    client_eofs: AtomicUsize,
    requests: Mutex<Vec<(usize, String)>>,
}

type Handler = dyn Fn(&str, usize, &str) -> Reply + Send + Sync;

struct Origin {
    origin: String,
    port: u16,
    state: Arc<State>,
    stop: Arc<AtomicBool>,
    sockets: Arc<Mutex<Vec<TcpStream>>>,
    task: Option<thread::JoinHandle<()>>,
}

impl Origin {
    /// `handler(request, global request index, origin)`.
    fn new(handler: impl Fn(&str, usize, &str) -> Reply + Send + Sync + 'static) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let port = listener.local_addr().unwrap().port();
        let origin = format!("http://127.0.0.1:{port}");
        let state = Arc::new(State::default());
        let stop = Arc::new(AtomicBool::new(false));
        let sockets = Arc::new(Mutex::new(Vec::new()));
        let handler: Arc<Handler> = Arc::new(handler);
        let (st, flag, all, base) = (state.clone(), stop.clone(), sockets.clone(), origin.clone());
        let task = thread::spawn(move || {
            let mut workers = Vec::new();
            while !flag.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((socket, _)) => {
                        socket.set_nonblocking(false).unwrap();
                        let index = st.accepted.fetch_add(1, Ordering::SeqCst);
                        st.open.fetch_add(1, Ordering::SeqCst);
                        all.lock().unwrap().push(socket.try_clone().unwrap());
                        let (st, handler, flag, base) =
                            (st.clone(), handler.clone(), flag.clone(), base.clone());
                        workers.push(thread::spawn(move || {
                            // The registry clone keeps the descriptor open; close explicitly.
                            let closer = socket.try_clone().unwrap();
                            serve(socket, index, &st, &*handler, &flag, &base);
                            let _ = closer.shutdown(Shutdown::Both);
                            st.open.fetch_sub(1, Ordering::SeqCst);
                        }));
                    }
                    Err(e) if e.kind() == ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(1))
                    }
                    Err(e) => panic!("{e}"),
                }
            }
            for w in workers {
                let _ = w.join();
            }
        });
        Self {
            origin,
            port,
            state,
            stop,
            sockets,
            task: Some(task),
        }
    }
    fn accepted(&self) -> usize {
        self.state.accepted.load(Ordering::SeqCst)
    }
    fn open(&self) -> usize {
        self.state.open.load(Ordering::SeqCst)
    }
    fn client_eofs(&self) -> usize {
        self.state.client_eofs.load(Ordering::SeqCst)
    }
    fn requests(&self) -> Vec<(usize, String)> {
        self.state.requests.lock().unwrap().clone()
    }
    fn url(&self) -> String {
        format!("{}/object", self.origin)
    }
}

impl Drop for Origin {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        for socket in self.sockets.lock().unwrap().iter() {
            let _ = socket.shutdown(Shutdown::Both);
        }
        let joined = self.task.take().unwrap().join();
        if !thread::panicking() {
            joined.unwrap();
        }
    }
}

enum Incoming {
    Request(String),
    Eof,
    Other,
}

fn read_request(socket: &mut TcpStream) -> Incoming {
    let mut buffer = Vec::new();
    let mut byte = [0];
    loop {
        match socket.read(&mut byte) {
            Ok(0) if buffer.is_empty() => return Incoming::Eof,
            Ok(0) => return Incoming::Other,
            Ok(_) => {
                buffer.push(byte[0]);
                if buffer.ends_with(b"\r\n\r\n") {
                    return Incoming::Request(String::from_utf8_lossy(&buffer).into_owned());
                }
                if buffer.len() > 16384 {
                    return Incoming::Other;
                }
            }
            Err(e) if e.kind() == ErrorKind::Interrupted => {}
            Err(e) if e.kind() == ErrorKind::ConnectionReset && buffer.is_empty() => {
                return Incoming::Eof;
            }
            Err(_) => return Incoming::Other,
        }
    }
}

fn serve(
    mut socket: TcpStream,
    index: usize,
    state: &State,
    handler: &Handler,
    stop: &AtomicBool,
    origin: &str,
) {
    socket
        .set_read_timeout(Some(Duration::from_secs(20)))
        .unwrap();
    loop {
        let request = match read_request(&mut socket) {
            Incoming::Request(r) => r,
            Incoming::Eof => {
                if !stop.load(Ordering::SeqCst) {
                    state.client_eofs.fetch_add(1, Ordering::SeqCst);
                }
                return;
            }
            Incoming::Other => return,
        };
        let number = {
            let mut seen = state.requests.lock().unwrap();
            seen.push((index, request.clone()));
            seen.len() - 1
        };
        match handler(&request, number, origin) {
            Reply::Keep(bytes) => {
                if socket.write_all(&bytes).is_err() {
                    return;
                }
            }
            Reply::Close(bytes) => {
                let _ = socket.write_all(&bytes);
                return;
            }
            Reply::Drop => return,
            Reply::Stall(prefix) => {
                let _ = socket.write_all(&prefix);
                socket
                    .set_read_timeout(Some(Duration::from_millis(20)))
                    .unwrap();
                let end = Instant::now() + Duration::from_secs(10);
                let mut sink = [0; 64];
                while Instant::now() < end && !stop.load(Ordering::SeqCst) {
                    match socket.read(&mut sink) {
                        Ok(0) => {
                            state.client_eofs.fetch_add(1, Ordering::SeqCst);
                            return;
                        }
                        Err(e) if e.kind() == ErrorKind::ConnectionReset => {
                            state.client_eofs.fetch_add(1, Ordering::SeqCst);
                            return;
                        }
                        _ => {}
                    }
                }
                return;
            }
        }
    }
}

fn header<'a>(request: &'a str, name: &str) -> Option<&'a str> {
    request.split("\r\n").find_map(|line| {
        let (key, value) = line.split_once(':')?;
        key.trim()
            .eq_ignore_ascii_case(name)
            .then_some(value.trim())
    })
}

fn http(status: &str, headers: &str, body: &[u8]) -> Vec<u8> {
    let mut b = format!(
        "HTTP/1.1 {status}\r\nContent-Length: {}\r\n{headers}\r\n",
        body.len()
    )
    .into_bytes();
    b.extend_from_slice(body);
    b
}

/// An exact 206 for the request's single byte range, with a strong validator.
fn ranged(request: &str) -> Vec<u8> {
    let range = header(request, "range").expect("range request");
    let (a, b) = range
        .strip_prefix("bytes=")
        .unwrap()
        .split_once('-')
        .unwrap();
    let (a, b): (usize, usize) = (a.parse().unwrap(), b.parse().unwrap());
    if header(request, "if-match").is_some_and(|m| m != ETAG) {
        return http("412 Precondition Failed", "", b"");
    }
    http(
        "206 Partial Content",
        &format!(
            "Content-Range: bytes {a}-{b}/{}\r\nETag: {ETAG}\r\n",
            DATA.len()
        ),
        &DATA[a..=b],
    )
}

fn ticket(urls: serde_json::Value) -> Vec<u8> {
    http(
        "200 OK",
        "Content-Type: application/json\r\n",
        json!({"htsget":{"format":"BAM","urls":urls}})
            .to_string()
            .as_bytes(),
    )
}

fn config_for(origins: &[&str]) -> Configuration {
    let mut c = Configuration::new(
        &format!("{}/reads/", origins[0]),
        origins
            .iter()
            .map(|o| Destination::new(o, vec!["127.0.0.1".parse().unwrap()]).unwrap())
            .collect(),
    )
    .unwrap();
    c.loopback_http_for_tests = true;
    c
}

fn drain(stream: &Stream) -> Vec<u8> {
    let mut out = Vec::new();
    loop {
        let bytes = stream.read_chunk(5).unwrap();
        if bytes.is_empty() {
            break;
        }
        out.extend_from_slice(&bytes);
    }
    stream.finish().unwrap();
    out
}

fn range(client: &Client, url: &str, a: u64, b: u64) -> (Vec<u8>, usize) {
    let stream = client
        .open_range(url, ETAG, DATA.len() as u64, a, b)
        .unwrap();
    let bytes = drain(&stream);
    let retries = stream.result().retries;
    stream.close().unwrap();
    (bytes, retries)
}

fn wait_until(what: &str, limit: Duration, condition: impl Fn() -> bool) {
    let end = Instant::now() + limit;
    while !condition() {
        assert!(Instant::now() < end, "timed out waiting for {what}");
        thread::sleep(Duration::from_millis(5));
    }
}

fn keepalive() -> Origin {
    Origin::new(|request, _, _| Reply::Keep(ranged(request)))
}

#[test]
fn sequential_same_origin_ranges_share_one_socket_until_close() {
    let server = keepalive();
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    for i in 0..4u64 {
        let (bytes, retries) = range(&client, &server.url(), 2 * i, 2 * i + 1);
        assert_eq!(bytes, &DATA[2 * i as usize..2 * i as usize + 2]);
        assert_eq!(retries, 0);
    }
    assert_eq!(server.requests().len(), 4);
    assert_eq!(server.accepted(), 1);
    assert!(server.requests().iter().all(|(conn, _)| *conn == 0));
    let stats = client.transport_stats();
    assert_eq!(
        (
            stats.cached_entries,
            stats.misses,
            stats.hits,
            stats.evictions
        ),
        (1, 1, 3, 0)
    );
    // Linux flushes the delayed ACK of responses on the reused socket (RFC
    // 0004 phase 2): never the first, then a background lookup flushes the
    // second, and each later response once the descriptor is cached.
    if cfg!(target_os = "linux") {
        wait_until("the ACK flush", Duration::from_secs(5), || {
            client.transport_stats().ack_flushes >= 1
        });
        assert!(client.transport_stats().ack_flushes <= 3);
    } else {
        assert_eq!(stats.ack_flushes, 0);
    }
    // The idle socket stays open while the client lives, and close releases it.
    assert_eq!(server.open(), 1);
    client.close().unwrap();
    wait_until("EOF after close", Duration::from_secs(2), || {
        server.client_eofs() == 1 && server.open() == 0
    });
    assert_eq!(client.transport_stats().cached_entries, 0);
    assert_eq!(
        client
            .open_range(&server.url(), ETAG, DATA.len() as u64, 0, 1)
            .err()
            .unwrap()
            .category,
        Category::InvalidState
    );
    assert_eq!(server.requests().len(), 4);
}

#[test]
fn dropping_the_client_releases_its_idle_socket() {
    let server = keepalive();
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 3).0, &DATA[..4]);
    assert_eq!(server.open(), 1);
    drop(client);
    wait_until("EOF after drop", Duration::from_secs(2), || {
        server.client_eofs() == 1 && server.open() == 0
    });
}

#[test]
fn connection_close_responses_are_never_pooled() {
    let server = Origin::new(|request, _, _| {
        let mut response = ranged(request);
        let at = response.windows(2).position(|w| w == b"\r\n").unwrap() + 2;
        response.splice(at..at, b"Connection: close\r\n".iter().copied());
        Reply::Close(response)
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    for i in 0..3u64 {
        assert_eq!(
            range(&client, &server.url(), i, i).0,
            &DATA[i as usize..=i as usize]
        );
    }
    assert_eq!((server.requests().len(), server.accepted()), (3, 3));
    client.close().unwrap();
}

#[test]
fn htsget_queries_use_one_control_and_one_data_socket() {
    let server = Origin::new(|request, _, origin| {
        Reply::Keep(if request.starts_with("GET /reads/") {
            ticket(json!([
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=0-3"}},
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=4-9"}},
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=10-15"}},
            ]))
        } else {
            ranged(request)
        })
    });
    let mut config = config_for(&[&server.origin]);
    config.control_token = Some("synthetic-control".into());
    // The C-1 baseline: RFC 0008 parallel ranges disabled. The parallel case
    // is in tests/parallel_ranges.rs.
    config.limits.parallel_ranges = 1;
    let client = Client::new(config).unwrap();
    for round in 1..=2 {
        let stream = client
            .open(Query::new("synthetic", "chrSynthetic", 0, 1).unwrap())
            .unwrap();
        assert_eq!(drain(&stream), DATA);
        assert_eq!(stream.result().retries, 0);
        stream.close().unwrap();
        assert_eq!(server.requests().len(), 4 * round);
        // Control and data are separate credential contexts on the same origin.
        assert_eq!(server.accepted(), 2);
    }
    let requests = server.requests();
    let control = requests[0].0;
    for (conn, request) in &requests {
        let is_ticket = request.starts_with("GET /reads/");
        assert_eq!(*conn == control, is_ticket, "{request:?}");
        assert_eq!(
            header(request, "authorization").is_some(),
            is_ticket,
            "control credential scope: {request:?}"
        );
    }
    let stats = client.transport_stats();
    assert_eq!((stats.cached_entries, stats.misses, stats.hits), (2, 2, 6));
    // Reused control and data sockets alike (RFC 0004 phase 2; Linux only):
    // at least the background lookup of each, at most every reused response.
    if cfg!(target_os = "linux") {
        wait_until("both ACK flushes", Duration::from_secs(5), || {
            client.transport_stats().ack_flushes >= 2
        });
        assert!(client.transport_stats().ack_flushes <= 6);
    } else {
        assert_eq!(stats.ack_flushes, 0);
    }
    client.close().unwrap();
    wait_until("both sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

#[test]
fn different_origins_never_share_a_socket_even_for_the_same_listener() {
    let a = keepalive();
    let b = keepalive();
    let alias = format!("http://localhost:{}", a.port);
    let client = Client::new(config_for(&[&a.origin, &b.origin, &alias])).unwrap();
    for i in 0..2u64 {
        assert_eq!(
            range(&client, &a.url(), i, i).0,
            &DATA[i as usize..=i as usize]
        );
        assert_eq!(
            range(&client, &b.url(), i, i).0,
            &DATA[i as usize..=i as usize]
        );
        assert_eq!(
            range(&client, &format!("{alias}/object"), i, i).0,
            &DATA[i as usize..=i as usize]
        );
    }
    // localhost and 127.0.0.1 are distinct origins on one listener.
    assert_eq!((a.requests().len(), a.accepted()), (4, 2));
    assert_eq!((b.requests().len(), b.accepted()), (2, 1));
    assert_eq!(client.transport_stats().cached_entries, 3);
    client.close().unwrap();
}

#[test]
fn separate_clients_are_separate_admission_contexts() {
    let server = keepalive();
    let first = Client::new(config_for(&[&server.origin])).unwrap();
    let second = Client::new(config_for(&[&server.origin])).unwrap();
    for client in [&first, &second, &first, &second] {
        assert_eq!(range(client, &server.url(), 0, 1).0, &DATA[..2]);
    }
    assert_eq!((server.requests().len(), server.accepted()), (4, 2));
    first.close().unwrap();
    second.close().unwrap();
    wait_until("both sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

#[test]
fn credentialed_data_requests_are_never_pooled() {
    let server = Origin::new(|request, _, origin| {
        Reply::Keep(if request.starts_with("GET /reads/") {
            // Let the RFC 0004 phase 3 data pre-connect finish first.
            thread::sleep(Duration::from_millis(200));
            ticket(json!([
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=0-7", "Authorization": "Bearer ticket-a"}},
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=8-15", "Authorization": "Bearer ticket-b"}},
            ]))
        } else {
            ranged(request)
        })
    });
    let mut config = config_for(&[&server.origin]);
    config.destinations[0].allow_ticket_authorization = true;
    let client = Client::new(config).unwrap();
    let stream = client
        .open(Query::new("synthetic", "chrSynthetic", 0, 1).unwrap())
        .unwrap();
    assert_eq!(drain(&stream), DATA);
    stream.close().unwrap();
    let requests = server.requests();
    // The fourth connection is the pooled data pre-connect (RFC 0004 phase
    // 3). A credentialed request can never use it, so it was closed without
    // a request once the ticket arrived.
    assert_eq!((requests.len(), server.accepted()), (3, 4));
    let mut used = requests.iter().map(|(conn, _)| *conn).collect::<Vec<_>>();
    used.sort();
    used.dedup();
    assert_eq!(used.len(), 3);
    // RFC 0008 may issue both data requests at once; their order is not fixed.
    let mut credentials = requests[1..]
        .iter()
        .map(|(_, r)| header(r, "authorization"))
        .collect::<Vec<_>>();
    credentials.sort();
    assert_eq!(
        credentials,
        [Some("Bearer ticket-a"), Some("Bearer ticket-b")]
    );
    // Each credential used its own connection.
    assert_ne!(requests[1].0, requests[2].0);
    let stats = client.transport_stats();
    // Control and the pre-connect's data entry; neither credential used it.
    assert_eq!((stats.uncached_requests, stats.cached_entries), (2, 2));
    assert_eq!((stats.preconnects, stats.preconnects_used), (1, 0));
    // Uncached sockets are not idle in any pool, and the unused pre-connect
    // is closed; only the control socket remains.
    wait_until(
        "credentialed and pre-connected sockets closed",
        Duration::from_secs(2),
        || server.open() == 1 && server.client_eofs() == 3,
    );
    client.close().unwrap();
}

#[test]
fn the_cache_is_bounded_and_an_evicted_idle_socket_closes() {
    let servers = (0..5).map(|_| keepalive()).collect::<Vec<_>>();
    let origins = servers
        .iter()
        .map(|s| s.origin.as_str())
        .collect::<Vec<_>>();
    let client = Client::new(config_for(&origins)).unwrap();
    for server in &servers {
        assert_eq!(range(&client, &server.url(), 0, 1).0, &DATA[..2]);
    }
    let stats = client.transport_stats();
    assert_eq!((stats.cached_entries, stats.evictions), (4, 1));
    wait_until("evicted socket closed", Duration::from_secs(2), || {
        servers[0].client_eofs() == 1 && servers[0].open() == 0
    });
    assert!(servers[1..].iter().all(|s| s.open() == 1));
    // The evicted origin reconnects; its entry evicts the next oldest.
    assert_eq!(range(&client, &servers[0].url(), 2, 3).0, &DATA[2..4]);
    assert_eq!(servers[0].accepted(), 2);
    client.close().unwrap();
    wait_until("all sockets closed", Duration::from_secs(2), || {
        servers.iter().all(|s| s.open() == 0)
    });
}

#[test]
fn the_idle_timeout_closes_the_socket_and_the_next_request_reconnects() {
    let server = keepalive();
    let mut config = config_for(&[&server.origin]);
    config.limits.pool_idle_timeout = Duration::from_millis(150);
    let client = Client::new(config).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 1).0, &DATA[..2]);
    wait_until("idle expiry", Duration::from_secs(2), || {
        server.client_eofs() == 1 && server.open() == 0
    });
    assert_eq!(range(&client, &server.url(), 2, 3).0, &DATA[2..4]);
    assert_eq!((server.requests().len(), server.accepted()), (2, 2));
    client.close().unwrap();
}

#[test]
fn idle_timeout_is_finite_and_validated() {
    let server = keepalive();
    for invalid in [Duration::ZERO, Duration::from_secs(61)] {
        let mut config = config_for(&[&server.origin]);
        config.limits.pool_idle_timeout = invalid;
        assert_eq!(
            Client::new(config).err().unwrap().category,
            Category::InvalidQuery
        );
    }
}

#[test]
fn a_server_closed_idle_socket_is_replaced_without_a_retry() {
    // Close after each response without a Connection: close header.
    let server = Origin::new(|request, _, _| Reply::Close(ranged(request)));
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 3).0, &DATA[..4]);
    wait_until("server close", Duration::from_secs(2), || {
        server.open() == 0
    });
    thread::sleep(Duration::from_millis(50));
    let (bytes, retries) = range(&client, &server.url(), 4, 7);
    assert_eq!((bytes.as_slice(), retries), (&DATA[4..8], 0));
    assert_eq!((server.requests().len(), server.accepted()), (2, 2));
    client.close().unwrap();
}

#[test]
fn a_socket_closed_after_the_request_is_a_counted_retry_without_duplicate_bytes() {
    // The second request arrives on the reused socket and gets no response.
    let server = Origin::new(|request, number, _| {
        if number == 1 {
            Reply::Drop
        } else {
            Reply::Keep(ranged(request))
        }
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 3).0, &DATA[..4]);
    let (bytes, retries) = range(&client, &server.url(), 4, 11);
    assert_eq!((bytes.as_slice(), retries), (&DATA[4..12], 1));
    let requests = server.requests();
    assert_eq!(requests.len(), 3);
    assert_eq!(
        requests[1].0, 0,
        "the failed attempt used the reused socket"
    );
    assert_eq!(
        requests[1].1, requests[2].1,
        "the retry repeats the same GET"
    );
    assert_eq!(server.accepted(), 2);
    client.close().unwrap();
}

#[test]
fn cancellation_while_waiting_for_headers_closes_the_reused_socket() {
    let server = Origin::new(|request, number, _| {
        if number == 1 {
            Reply::Stall(Vec::new())
        } else {
            Reply::Keep(ranged(request))
        }
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 1).0, &DATA[..2]);
    let stream = client
        .open_range(&server.url(), ETAG, DATA.len() as u64, 2, 3)
        .unwrap();
    let reader = stream.clone();
    let task = thread::spawn(move || reader.read_chunk(8));
    wait_until("stalled request", Duration::from_secs(2), || {
        server.requests().len() == 2
    });
    stream.cancel();
    assert_eq!(
        task.join().unwrap().unwrap_err().category,
        Category::Cancelled
    );
    stream.close().unwrap();
    wait_until("cancelled socket closed", Duration::from_secs(2), || {
        server.client_eofs() == 1 && server.open() == 0
    });
    assert_eq!(range(&client, &server.url(), 4, 5).0, &DATA[4..6]);
    assert_eq!(server.accepted(), 2);
    client.close().unwrap();
}

#[test]
fn a_body_deadline_closes_the_reused_socket_and_is_not_pooled() {
    let server = Origin::new(|request, number, _| {
        if number == 1 {
            Reply::Stall(
                format!(
                    "HTTP/1.1 206 Partial Content\r\nContent-Length: 4\r\nContent-Range: bytes 0-3/{}\r\nETag: {ETAG}\r\n\r\nA",
                    DATA.len()
                )
                .into_bytes(),
            )
        } else {
            Reply::Keep(ranged(request))
        }
    });
    let mut config = config_for(&[&server.origin]);
    config.limits.idle_timeout = Duration::from_millis(300);
    let client = Client::new(config).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 3).0, &DATA[..4]);
    let stream = client
        .open_range(&server.url(), ETAG, DATA.len() as u64, 0, 3)
        .unwrap();
    let error = loop {
        match stream.read_chunk(8) {
            Ok(bytes) => assert_eq!(bytes, b"A"),
            Err(error) => break error,
        }
    };
    assert_eq!(error.category, Category::DeadlineExceeded);
    stream.close().unwrap();
    wait_until("stalled socket closed", Duration::from_secs(2), || {
        server.client_eofs() == 1 && server.open() == 0
    });
    assert_eq!(range(&client, &server.url(), 0, 3).0, &DATA[..4]);
    assert_eq!((server.requests().len(), server.accepted()), (3, 2));
    client.close().unwrap();
}

#[test]
fn redirects_stay_same_origin_on_a_reused_socket_and_cross_origin_is_refused() {
    let other = keepalive();
    let target = other.url();
    let server = Origin::new(move |request, _, _| {
        Reply::Keep(if request.starts_with("GET /same ") {
            http("302 Found", "Location: /object\r\n", b"")
        } else if request.starts_with("GET /cross ") {
            http("302 Found", &format!("Location: {target}\r\n"), b"")
        } else {
            ranged(request)
        })
    });
    let client = Client::new(config_for(&[&server.origin, &other.origin])).unwrap();
    let (bytes, _) = range(&client, &format!("{}/same", server.origin), 1, 2);
    assert_eq!(bytes, &DATA[1..3]);
    assert_eq!((server.requests().len(), server.accepted()), (2, 1));
    let stream = client
        .open_range(
            &format!("{}/cross", server.origin),
            ETAG,
            DATA.len() as u64,
            0,
            1,
        )
        .unwrap();
    assert_eq!(
        stream.read_chunk(8).unwrap_err().category,
        Category::NetworkPolicy
    );
    stream.close().unwrap();
    assert!(other.requests().is_empty());
    assert_eq!(other.accepted(), 0);
    client.close().unwrap();
}

#[test]
fn a_warm_cache_keeps_admission_and_exact_range_validation() {
    let server = Origin::new(|request, _, origin| {
        Reply::Keep(if request.starts_with("GET /reads/") {
            ticket(json!([
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=0-1", "Authorization": "Bearer unapproved"}},
            ]))
        } else if request.starts_with("GET /whole ") {
            http("200 OK", &format!("ETag: {ETAG}\r\n"), DATA)
        } else if request.starts_with("GET /changed ") {
            http(
                "206 Partial Content",
                &format!(
                    "Content-Range: bytes 0-1/{}\r\nETag: \"other\"\r\n",
                    DATA.len()
                ),
                &DATA[..2],
            )
        } else if request.starts_with("GET /shifted ") {
            http(
                "206 Partial Content",
                &format!(
                    "Content-Range: bytes 1-2/{}\r\nETag: {ETAG}\r\n",
                    DATA.len()
                ),
                &DATA[1..3],
            )
        } else {
            ranged(request)
        })
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 1).0, &DATA[..2]);
    for path in ["whole", "changed", "shifted"] {
        let stream = client
            .open_range(
                &format!("{}/{path}", server.origin),
                ETAG,
                DATA.len() as u64,
                0,
                1,
            )
            .unwrap();
        assert_eq!(
            stream.read_chunk(8).unwrap_err().category,
            Category::ResponseInvalid,
            "{path}"
        );
        assert_eq!(stream.result().bytes_delivered, 0);
        stream.close().unwrap();
    }
    // Ticket authorization without operator approval is denied before any data request.
    let before = server.requests().len();
    let stream = client
        .open(Query::new("synthetic", "chrSynthetic", 0, 1).unwrap())
        .unwrap();
    assert_eq!(
        stream.read_chunk(8).unwrap_err().category,
        Category::NetworkPolicy
    );
    stream.close().unwrap();
    assert_eq!(server.requests().len(), before + 1);
    assert_eq!(range(&client, &server.url(), 2, 5).0, &DATA[2..6]);
    client.close().unwrap();
}

#[test]
fn any_ticket_header_outside_the_allowlist_disables_pooling() {
    let server = Origin::new(|request, _, origin| {
        Reply::Keep(if request.starts_with("GET /reads/") {
            // Let the RFC 0004 phase 3 data pre-connect finish first.
            thread::sleep(Duration::from_millis(200));
            ticket(json!([
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=0-7", "X-Api-Key": "ticket-a"}},
                {"url": format!("{origin}/object"), "headers": {"Range": "bytes=8-15", "X-Amz-Security-Token": "ticket-b"}},
            ]))
        } else {
            ranged(request)
        })
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    let stream = client
        .open(Query::new("synthetic", "chrSynthetic", 0, 1).unwrap())
        .unwrap();
    assert_eq!(drain(&stream), DATA);
    stream.close().unwrap();
    // The fourth connection is the unused pooled data pre-connect (RFC 0004
    // phase 3), closed without a request.
    assert_eq!((server.requests().len(), server.accepted()), (3, 4));
    // The two unpooled sockets and the pre-connect close; control stays.
    wait_until("unused sockets closed", Duration::from_secs(2), || {
        server.client_eofs() == 3 && server.open() == 1
    });
    let stats = client.transport_stats();
    assert_eq!((stats.uncached_requests, stats.cached_entries), (2, 2));
    assert_eq!((stats.preconnects, stats.preconnects_used), (1, 0));
    // Neither a connection's first response nor an unpooled one is flushed.
    assert_eq!(stats.ack_flushes, 0);
    client.close().unwrap();
}

#[test]
fn bytes_past_content_length_never_reach_the_next_response() {
    // The first response declares four bytes and sends six on a keep-alive socket.
    let server = Origin::new(|request, number, _| {
        if number == 0 {
            let mut response = ranged(request);
            response.extend_from_slice(b"XY");
            Reply::Keep(response)
        } else {
            Reply::Keep(ranged(request))
        }
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 3).0, &DATA[..4]);
    thread::sleep(Duration::from_millis(50));
    let (bytes, retries) = range(&client, &server.url(), 4, 7);
    assert_eq!(bytes, &DATA[4..8]);
    // hyper discards a connection with unexpected idle bytes; it is not reused.
    assert_eq!((retries, server.accepted()), (0, 2));
    assert!(server.requests().iter().skip(1).all(|(conn, _)| *conn == 1));
    client.close().unwrap();
}

#[test]
fn a_rejected_complete_response_may_be_reused_and_the_next_response_is_validated() {
    let server = Origin::new(|request, number, _| {
        Reply::Keep(match number {
            // An empty 200 to a range: a complete message GeneWire rejects.
            1 => http("200 OK", &format!("ETag: {ETAG}\r\n"), b""),
            // A fully sent 206 with a changed validator.
            3 => http(
                "206 Partial Content",
                &format!(
                    "Content-Range: bytes 0-1/{}\r\nETag: \"other\"\r\n",
                    DATA.len()
                ),
                &DATA[..2],
            ),
            _ => ranged(request),
        })
    });
    let client = Client::new(config_for(&[&server.origin])).unwrap();
    assert_eq!(range(&client, &server.url(), 0, 1).0, &DATA[..2]);
    for expected in [2, 4] {
        let stream = client
            .open_range(&server.url(), ETAG, DATA.len() as u64, 0, 1)
            .unwrap();
        assert_eq!(
            stream.read_chunk(8).unwrap_err().category,
            Category::ResponseInvalid
        );
        assert_eq!(stream.result().bytes_delivered, 0);
        stream.close().unwrap();
        let (bytes, retries) = range(&client, &server.url(), 2, 5);
        assert_eq!((bytes.as_slice(), retries), (&DATA[2..6], 0));
        assert_eq!(server.requests().len(), expected + 1);
    }
    let requests = server.requests();
    // The empty rejected message was re-pooled: the next request used its socket.
    // After the rejected 206 whose short body was already buffered, local runs
    // also observed reuse; that depends on hyper's buffering and is not asserted.
    assert_eq!(requests[2].0, requests[1].0);
    client.close().unwrap();
}

#[test]
fn four_concurrent_queries_over_six_origins_stay_within_the_socket_bound() {
    let servers = Arc::new((0..6).map(|_| keepalive()).collect::<Vec<_>>());
    let origins = servers.iter().map(|s| s.origin.clone()).collect::<Vec<_>>();
    let mut config = config_for(&origins.iter().map(String::as_str).collect::<Vec<_>>());
    // The C-1 bound: one idle socket per data entry (RFC 0008 disabled).
    config.limits.parallel_ranges = 1;
    let client = Arc::new(Client::new(config).unwrap());
    let done = Arc::new(AtomicBool::new(false));
    let sampler = {
        let (servers, done) = (servers.clone(), done.clone());
        thread::spawn(move || {
            let mut peak = 0;
            while !done.load(Ordering::SeqCst) {
                peak = peak.max(servers.iter().map(Origin::open).sum::<usize>());
                thread::sleep(Duration::from_millis(1));
            }
            peak
        })
    };
    let workers = (0..4)
        .map(|worker| {
            let (client, origins) = (client.clone(), origins.clone());
            thread::spawn(move || {
                for step in 0..30 {
                    let origin = &origins[(worker + step) % origins.len()];
                    let (bytes, _) = range(&client, &format!("{origin}/object"), 0, 15);
                    assert_eq!(bytes, DATA);
                }
            })
        })
        .collect::<Vec<_>>();
    for w in workers {
        w.join().unwrap();
    }
    done.store(true, Ordering::SeqCst);
    let peak = sampler.join().unwrap();
    // RFC bound: 4 idle (one per entry) + 4 busy (one per query) + pending
    // background connects (at most one per in-flight request here, because
    // loopback connects complete at once).
    assert!(peak <= 12, "peak live sockets {peak}");
    assert!(client.transport_stats().cached_entries <= 4);
    // Once quiet, only the one-idle-per-entry bound remains.
    wait_until("idle bound", Duration::from_secs(2), || {
        servers.iter().map(Origin::open).sum::<usize>() <= 4
    });
    client.close().unwrap();
    wait_until("all closed", Duration::from_secs(2), || {
        servers.iter().map(Origin::open).sum::<usize>() == 0
    });
    eprintln!(
        "observed peak live sockets {peak}; accepted {}",
        servers.iter().map(Origin::accepted).sum::<usize>()
    );
}
