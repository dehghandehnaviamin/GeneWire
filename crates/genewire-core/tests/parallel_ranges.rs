//! RFC 0008 (M14 C-2): bounded parallel range requests inside one htsget query
//! with strictly ordered delivery. Concurrency and socket evidence come from
//! the server side; payload evidence from the logical memory report.
use genewire_core::{Category, Client, Configuration, Destination, MAX_CHUNK, Query, Stream};
use serde_json::json;
use std::{
    collections::HashMap,
    io::{ErrorKind, Read, Write},
    net::{Shutdown, TcpListener, TcpStream},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

/// RFC 0008 constants restated for assertions.
const PREFETCH_CREDIT: u64 = 512 * 1024;
const PAYLOAD_WINDOW: u64 = 2 * 1024 * 1024;

enum Step {
    Write(Vec<u8>),
    Sleep(Duration),
    /// Wait until the flag is set (bounded by ten seconds).
    Wait(Arc<AtomicBool>),
    /// End the connection after the previous steps.
    Close,
    /// Keep the connection open without writing until the client closes it.
    Stall,
    /// Write one byte per segment (TCP_NODELAY), like a hostile slow sender.
    Trickle(Vec<u8>),
}

type Handler = dyn Fn(&str, usize, &str) -> Vec<Step> + Send + Sync;

#[derive(Default)]
struct State {
    accepted: AtomicUsize,
    open: AtomicUsize,
    client_eofs: AtomicUsize,
    requests: Mutex<Vec<(usize, String)>>,
    /// Data requests read whose response steps have not finished.
    in_flight: AtomicUsize,
    peak_in_flight: AtomicUsize,
}

struct Server {
    origin: String,
    state: Arc<State>,
    stop: Arc<AtomicBool>,
    sockets: Arc<Mutex<Vec<TcpStream>>>,
    task: Option<thread::JoinHandle<()>>,
}

impl Server {
    /// `handler(request, global request index, origin)` returns the response steps.
    fn new(handler: impl Fn(&str, usize, &str) -> Vec<Step> + Send + Sync + 'static) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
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
            state,
            stop,
            sockets,
            task: Some(task),
        }
    }
    fn open(&self) -> usize {
        self.state.open.load(Ordering::SeqCst)
    }
    fn client_eofs(&self) -> usize {
        self.state.client_eofs.load(Ordering::SeqCst)
    }
    fn peak_in_flight(&self) -> usize {
        self.state.peak_in_flight.load(Ordering::SeqCst)
    }
    fn requests(&self) -> Vec<(usize, String)> {
        self.state.requests.lock().unwrap().clone()
    }
    /// Data requests per block index.
    fn block_requests(&self) -> HashMap<usize, usize> {
        let mut counts = HashMap::new();
        for (_, request) in self.requests() {
            if let Some(i) = block_index(&request) {
                *counts.entry(i).or_default() += 1;
            }
        }
        counts
    }
    fn config(&self, parallel: usize) -> Configuration {
        let mut c = Configuration::new(
            &format!("{}/reads/", self.origin),
            vec![Destination::new(&self.origin, vec!["127.0.0.1".parse().unwrap()]).unwrap()],
        )
        .unwrap();
        c.loopback_http_for_tests = true;
        c.limits.parallel_ranges = parallel;
        c
    }
}

impl Drop for Server {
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

fn wait_for_eof(socket: &mut TcpStream, state: &State, stop: &AtomicBool) {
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
        let data = block_index(&request).is_some();
        if data {
            let now = state.in_flight.fetch_add(1, Ordering::SeqCst) + 1;
            state.peak_in_flight.fetch_max(now, Ordering::SeqCst);
        }
        let mut end = false;
        for step in handler(&request, number, origin) {
            match step {
                Step::Write(bytes) => {
                    if socket.write_all(&bytes).is_err() {
                        end = true;
                        break;
                    }
                }
                Step::Sleep(d) => thread::sleep(d),
                Step::Wait(flag) => {
                    let limit = Instant::now() + Duration::from_secs(10);
                    while !flag.load(Ordering::SeqCst) && Instant::now() < limit {
                        thread::sleep(Duration::from_millis(1));
                    }
                }
                Step::Close => {
                    end = true;
                    break;
                }
                Step::Trickle(bytes) => {
                    socket.set_nodelay(true).unwrap();
                    if bytes.chunks(1).any(|b| socket.write_all(b).is_err()) {
                        end = true;
                        break;
                    }
                }
                Step::Stall => {
                    wait_for_eof(&mut socket, state, stop);
                    end = true;
                    break;
                }
            }
        }
        if data {
            state.in_flight.fetch_sub(1, Ordering::SeqCst);
        }
        if end {
            return;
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

/// `GET /b{i} ` is data block `i`.
fn block_index(request: &str) -> Option<usize> {
    request
        .strip_prefix("GET /b")?
        .split_once(' ')?
        .0
        .parse()
        .ok()
}

/// Distinct deterministic content per block.
fn body(i: usize, len: usize) -> Vec<u8> {
    (0..len)
        .map(|j| (i.wrapping_mul(131) ^ j.wrapping_mul(7) ^ (j >> 9)) as u8)
        .collect()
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

/// Response head only, for a 206 of `len` bytes written in later steps.
fn head206(len: usize) -> Vec<u8> {
    format!(
        "HTTP/1.1 206 Partial Content\r\nContent-Length: {len}\r\nContent-Range: bytes 0-{}/{len}\r\n\r\n",
        len - 1
    )
    .into_bytes()
}

fn ok206(data: &[u8]) -> Vec<u8> {
    let mut b = head206(data.len());
    b.extend_from_slice(data);
    b
}

/// A ticket for blocks `0..sizes.len()`, each the whole of `/b{i}` as a range.
fn ticket(origin: &str, sizes: &[usize]) -> Vec<Step> {
    let urls = sizes
        .iter()
        .enumerate()
        .map(|(i, len)| {
            json!({"url": format!("{origin}/b{i}"), "headers": {"Range": format!("bytes=0-{}", len - 1)}})
        })
        .collect::<Vec<_>>();
    vec![Step::Write(http(
        "200 OK",
        "Content-Type: application/json\r\n",
        json!({"htsget":{"format":"BAM","urls":urls}})
            .to_string()
            .as_bytes(),
    ))]
}

fn expected(sizes: &[usize]) -> Vec<u8> {
    sizes
        .iter()
        .enumerate()
        .flat_map(|(i, len)| body(i, *len))
        .collect()
}

fn query() -> Query {
    Query::new("synthetic", "chrSynthetic", 0, 1).unwrap()
}

fn drain(stream: &Stream) -> Vec<u8> {
    let mut out = Vec::new();
    loop {
        let bytes = stream.read_chunk(MAX_CHUNK).unwrap();
        if bytes.is_empty() {
            break;
        }
        out.extend_from_slice(&bytes);
    }
    stream.finish().unwrap();
    out
}

fn wait_until(what: &str, limit: Duration, condition: impl Fn() -> bool) {
    let end = Instant::now() + limit;
    while !condition() {
        assert!(Instant::now() < end, "timed out waiting for {what}");
        thread::sleep(Duration::from_millis(2));
    }
}

/// Serve the ticket and every block whole, after `delay(i)`.
fn delayed(sizes: Vec<usize>, delay: impl Fn(usize) -> Duration + Send + Sync + 'static) -> Server {
    Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &sizes),
        Some(i) => vec![
            Step::Sleep(delay(i)),
            Step::Write(ok206(&body(i, sizes[i]))),
        ],
    })
}

#[test]
fn limits_validate_the_parallel_range_count() {
    let server = delayed(vec![4], |_| Duration::ZERO);
    for invalid in [0, 5] {
        assert_eq!(
            Client::new(server.config(invalid)).err().unwrap().category,
            Category::InvalidQuery
        );
    }
    for valid in 1..=4 {
        Client::new(server.config(valid)).unwrap().close().unwrap();
    }
}

#[test]
fn bytes_stay_in_ticket_order_when_later_ranges_complete_first() {
    let sizes = vec![70_000, 3, 40_000, 1, 90_000, 25_000];
    // Earlier blocks are answered later: completion order is reversed.
    let server = delayed(sizes.clone(), |i| {
        Duration::from_millis(40 * (6 - i as u64))
    });
    for parallel in [1, 3] {
        let client = Client::new(server.config(parallel)).unwrap();
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), expected(&sizes), "parallel {parallel}");
        let report = stream.result();
        assert_eq!(report.retries, 0);
        assert!(report.memory.peak_payload_bytes <= PAYLOAD_WINDOW);
        assert!(report.memory.peak_prefetch_bytes <= PREFETCH_CREDIT);
        if parallel == 1 {
            assert_eq!(report.memory.peak_prefetch_bytes, 0);
        } else {
            assert!(report.memory.peak_prefetch_bytes > 0);
        }
        stream.close().unwrap();
        assert_eq!(stream.result().memory.current_payload_bytes, 0);
        client.close().unwrap();
    }
    // Each block was requested exactly once per query.
    assert!(server.block_requests().values().all(|n| *n == 2));
}

#[test]
fn the_server_observes_at_most_the_configured_requests_in_flight() {
    let sizes = vec![1000; 8];
    let server = delayed(sizes.clone(), |_| Duration::from_millis(120));
    for parallel in 1..=4 {
        server.state.peak_in_flight.store(0, Ordering::SeqCst);
        let client = Client::new(server.config(parallel)).unwrap();
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), expected(&sizes));
        stream.close().unwrap();
        client.close().unwrap();
        assert_eq!(server.peak_in_flight(), parallel, "parallel {parallel}");
    }
}

#[test]
fn prefetched_bytes_stay_within_the_credit_while_the_current_block_stalls() {
    let release = Arc::new(AtomicBool::new(false));
    let sizes = vec![200_000, 1_500_000, 1_500_000, 10_000];
    let (gate, s) = (release.clone(), sizes.clone());
    let server = Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &s),
        Some(0) => {
            let data = body(0, s[0]);
            let mut first = head206(s[0]);
            first.extend_from_slice(&data[..1000]);
            vec![
                Step::Write(first),
                Step::Wait(gate.clone()),
                Step::Write(data[1000..].to_vec()),
            ]
        }
        Some(i) => vec![Step::Write(ok206(&body(i, s[i])))],
    });
    let client = Client::new(server.config(3)).unwrap();
    let stream = client.open(query()).unwrap();
    let mut out = stream.read_chunk(MAX_CHUNK).unwrap();
    assert!(!out.is_empty() && out.len() <= 1000);
    // Blocks 1 and 2 fill the credit with 64 KiB allocations and are then
    // held back by it.
    wait_until("prefetch buffered", Duration::from_secs(5), || {
        stream.result().memory.peak_prefetch_bytes == PREFETCH_CREDIT
    });
    thread::sleep(Duration::from_millis(200));
    let memory = stream.result().memory;
    assert_eq!(memory.peak_prefetch_bytes, PREFETCH_CREDIT, "{memory:?}");
    assert!(memory.current_payload_bytes <= PAYLOAD_WINDOW, "{memory:?}");
    // Block 3 is outside the window of three requests.
    assert!(!server.block_requests().contains_key(&3));
    release.store(true, Ordering::SeqCst);
    out.extend(drain(&stream));
    assert_eq!(out, expected(&sizes));
    let memory = stream.result().memory;
    // The credit was full before release and is never exceeded: promotion
    // returns a chunk's charge before its credit, so block 3's allocation
    // cannot overlap it (debug builds also assert this at every change).
    assert_eq!(memory.peak_prefetch_bytes, PREFETCH_CREDIT, "{memory:?}");
    assert!(memory.peak_payload_bytes <= PAYLOAD_WINDOW, "{memory:?}");
    stream.close().unwrap();
    assert_eq!(stream.result().memory.current_payload_bytes, 0);
    client.close().unwrap();
}

/// Block 0 streams a prefix and stalls; block 1 fails once `release` is set.
fn failing_later_block(failure: Vec<Step>) -> (Server, Arc<AtomicBool>) {
    let release = Arc::new(AtomicBool::new(false));
    let sizes = [50_000usize, 4000, 4000, 4000];
    let failure = Arc::new(Mutex::new(Some(failure)));
    let gate = release.clone();
    let server = Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &sizes),
        Some(0) => {
            let mut first = head206(sizes[0]);
            first.extend_from_slice(&body(0, sizes[0])[..4096]);
            vec![Step::Write(first), Step::Stall]
        }
        Some(1) => {
            let mut steps = vec![Step::Wait(gate.clone())];
            steps.extend(failure.lock().unwrap().take().expect("one block-1 request"));
            steps
        }
        Some(i) => vec![Step::Write(ok206(&body(i, sizes[i])))],
    });
    (server, release)
}

fn assert_later_failure_aborts_the_streaming_block(server: Server, release: Arc<AtomicBool>) {
    let client = Client::new(server.config(3)).unwrap();
    let stream = client.open(query()).unwrap();
    let mut out = Vec::new();
    while out.len() < 4096 {
        out.extend(stream.read_chunk(MAX_CHUNK).unwrap());
    }
    assert_eq!(out, &body(0, 50_000)[..4096]);
    release.store(true, Ordering::SeqCst);
    // The next read waits on block 0 and is interrupted by block 1's failure.
    let error = stream.read_chunk(MAX_CHUNK).unwrap_err();
    assert_eq!(error.category, Category::ResponseInvalid);
    let report = stream.result();
    assert_eq!(report.bytes_delivered, 4096);
    assert!(report.may_have_partial_output);
    assert_eq!(
        stream.read_chunk(MAX_CHUNK).unwrap_err().category,
        Category::ResponseInvalid
    );
    // Block 1 was never retried, and block 3 (outside the window) never requested.
    let counts = server.block_requests();
    assert_eq!(counts.get(&1), Some(&1));
    assert!(!counts.contains_key(&3));
    stream.close().unwrap();
    // The stalled block-0 connection is closed, not pooled.
    wait_until("block 0 socket closed", Duration::from_secs(2), || {
        server.client_eofs() >= 1
    });
    client.close().unwrap();
    wait_until("all sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

#[test]
fn a_later_range_validation_failure_aborts_while_an_earlier_range_streams() {
    // A 206 for the wrong range.
    let (server, release) = failing_later_block(vec![Step::Write(http(
        "206 Partial Content",
        "Content-Range: bytes 1-4000/4001\r\n",
        &body(1, 4000),
    ))]);
    assert_later_failure_aborts_the_streaming_block(server, release);
}

#[test]
fn a_later_range_truncated_mid_body_aborts_while_an_earlier_range_streams() {
    let mut partial = head206(4000);
    partial.extend_from_slice(&body(1, 4000)[..1000]);
    let (server, release) = failing_later_block(vec![Step::Write(partial), Step::Close]);
    assert_later_failure_aborts_the_streaming_block(server, release);
}

#[test]
fn a_full_200_to_a_prefetched_range_fails_the_query() {
    let sizes = vec![1000usize, 1000, 1000, 1000];
    let s = sizes.clone();
    let server = Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &s),
        Some(2) => vec![Step::Write(http("200 OK", "", &body(2, s[2])))],
        Some(i) => vec![
            Step::Sleep(Duration::from_millis(300)),
            Step::Write(ok206(&body(i, s[i]))),
        ],
    });
    let client = Client::new(server.config(3)).unwrap();
    let stream = client.open(query()).unwrap();
    assert_eq!(
        stream.read_chunk(MAX_CHUNK).unwrap_err().category,
        Category::ResponseInvalid
    );
    assert_eq!(stream.result().bytes_delivered, 0);
    assert!(!stream.result().may_have_partial_output);
    stream.close().unwrap();
    client.close().unwrap();
    assert!(!server.block_requests().contains_key(&3));
}

#[test]
fn failure_of_the_earliest_range_cancels_prefetched_siblings() {
    let sizes = vec![1000usize; 5];
    let s = sizes.clone();
    let server = Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &s),
        Some(0) => vec![
            Step::Sleep(Duration::from_millis(200)),
            Step::Write(http("403 Forbidden", "", b"")),
        ],
        Some(_) => vec![Step::Stall],
    });
    let client = Client::new(server.config(3)).unwrap();
    let stream = client.open(query()).unwrap();
    assert_eq!(
        stream.read_chunk(MAX_CHUNK).unwrap_err().category,
        Category::AccessDenied
    );
    assert_eq!(stream.result().bytes_delivered, 0);
    let counts = server.block_requests();
    assert_eq!(counts.len(), 3, "{counts:?}");
    stream.close().unwrap();
    // Both stalled sibling requests are closed by the client.
    wait_until("sibling sockets closed", Duration::from_secs(2), || {
        server.client_eofs() == 2
    });
    client.close().unwrap();
    wait_until("all sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

#[test]
fn cancellation_closes_every_in_flight_range() {
    let sizes = vec![1000usize; 6];
    let s = sizes.clone();
    let server = Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &s),
        Some(_) => vec![Step::Stall],
    });
    let client = Client::new(server.config(3)).unwrap();
    let stream = client.open(query()).unwrap();
    let reader = stream.clone();
    let task = thread::spawn(move || reader.read_chunk(MAX_CHUNK));
    wait_until("three data requests", Duration::from_secs(2), || {
        server.state.in_flight.load(Ordering::SeqCst) == 3
    });
    stream.cancel();
    assert_eq!(
        task.join().unwrap().unwrap_err().category,
        Category::Cancelled
    );
    stream.close().unwrap();
    wait_until("data sockets closed", Duration::from_secs(2), || {
        server.client_eofs() == 3
    });
    assert_eq!(stream.result().memory.current_payload_bytes, 0);
    client.close().unwrap();
    wait_until("all sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
    assert_eq!(server.block_requests().len(), 3);
}

/// Block 1 answers 503 (Retry-After 0) and block 2 drops the connection on
/// their first attempts; `failing_attempts` of block 1 fail if more than one.
fn flaky(sizes: Vec<usize>, block1_failures: usize) -> Server {
    let attempts = Arc::new(Mutex::new(HashMap::<usize, usize>::new()));
    Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &sizes),
        Some(i) => {
            let attempt = {
                let mut seen = attempts.lock().unwrap();
                let n = seen.entry(i).or_default();
                *n += 1;
                *n
            };
            match (i, attempt) {
                (1, n) if n <= block1_failures => vec![Step::Write(http(
                    "503 Service Unavailable",
                    "Retry-After: 0\r\n",
                    b"",
                ))],
                (2, 1) => vec![Step::Close],
                _ => vec![
                    Step::Sleep(Duration::from_millis(30)),
                    Step::Write(ok206(&body(i, sizes[i]))),
                ],
            }
        }
    })
}

#[test]
fn prefetched_retries_are_counted_once_per_failed_attempt_in_ticket_order() {
    let sizes = vec![2000usize, 3000, 4000, 5000];
    for parallel in [1, 3] {
        let server = flaky(sizes.clone(), 1);
        let client = Client::new(server.config(parallel)).unwrap();
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), expected(&sizes), "parallel {parallel}");
        // Identical to sequential fetching: one counted retry per failed attempt.
        assert_eq!(stream.result().retries, 2, "parallel {parallel}");
        let counts = server.block_requests();
        assert_eq!(
            (counts[&0], counts[&1], counts[&2], counts[&3]),
            (1, 2, 2, 1),
            "parallel {parallel}"
        );
        stream.close().unwrap();
        client.close().unwrap();
    }
}

#[test]
fn a_prefetched_range_keeps_the_three_attempt_budget() {
    let sizes = vec![2000usize, 3000, 4000, 5000];
    for parallel in [1, 3] {
        let server = flaky(sizes.clone(), usize::MAX);
        let client = Client::new(server.config(parallel)).unwrap();
        let stream = client.open(query()).unwrap();
        let mut out = Vec::new();
        let error = loop {
            match stream.read_chunk(MAX_CHUNK) {
                Ok(bytes) => out.extend(bytes),
                Err(e) => break e,
            }
        };
        assert_eq!(error.category, Category::TransportFailed);
        // Nothing at or past the failed block was delivered.
        assert_eq!(out, body(0, 2000), "parallel {parallel}");
        let report = stream.result();
        assert_eq!(report.retries, 2, "parallel {parallel}");
        assert_eq!(server.block_requests()[&1], 3, "parallel {parallel}");
        stream.close().unwrap();
        client.close().unwrap();
    }
}

#[test]
fn parallel_data_requests_never_share_the_control_socket_or_credential() {
    let sizes = vec![3000usize; 9];
    let server = delayed(sizes.clone(), |_| Duration::from_millis(20));
    let mut config = server.config(3);
    config.control_token = Some("synthetic-control".into());
    let client = Client::new(config).unwrap();
    for _ in 0..2 {
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), expected(&sizes));
        stream.close().unwrap();
    }
    let requests = server.requests();
    let control = requests
        .iter()
        .filter(|(_, r)| r.starts_with("GET /reads/"))
        .map(|(c, _)| *c)
        .collect::<Vec<_>>();
    // One reused control socket for both tickets.
    assert_eq!(control.len(), 2);
    assert_eq!(control[0], control[1]);
    for (conn, request) in &requests {
        let is_ticket = request.starts_with("GET /reads/");
        assert_eq!(*conn == control[0], is_ticket, "{request:?}");
        assert_eq!(
            header(request, "authorization").is_some(),
            is_ticket,
            "{request:?}"
        );
    }
    // Data sockets are pooled and reused. Their exact number is not asserted:
    // pool return is asynchronous and a background connect can add one.
    let data = requests
        .iter()
        .filter(|(_, r)| !r.starts_with("GET /reads/"))
        .map(|(c, _)| *c)
        .collect::<Vec<_>>();
    let distinct = data.iter().collect::<std::collections::BTreeSet<_>>();
    assert_eq!(data.len(), 18);
    assert!(
        distinct.len() < data.len(),
        "no data socket reused: {data:?}"
    );
    // RFC 0004 phase 2 ACK flush (Linux only): only responses on reused
    // sockets can be flushed. Block 0 of each query is the only data response
    // that is not prefetched, and only the second ticket is on a reused
    // control socket, so more than three flushes include a prefetched one.
    let reused = (data.len() - distinct.len()) + (control.len() - 1);
    if cfg!(target_os = "linux") {
        wait_until(
            "prefetched responses flushed",
            Duration::from_secs(5),
            || client.transport_stats().ack_flushes >= 4,
        );
        assert!(client.transport_stats().ack_flushes <= reused as u64);
    } else {
        assert_eq!(client.transport_stats().ack_flushes, 0);
    }
    client.close().unwrap();
    wait_until("all sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

#[test]
fn concurrent_parallel_queries_stay_within_the_restated_socket_bound() {
    let sizes = vec![20_000usize; 6];
    let servers = Arc::new(vec![delayed(sizes.clone(), |_| Duration::from_millis(5))]);
    let config = servers[0].config(3);
    let parallel = config.limits.parallel_ranges;
    assert_eq!(parallel, genewire_core::Limits::default().parallel_ranges);
    let max_queries = config.limits.max_queries;
    let client = Arc::new(Client::new(config).unwrap());
    let done = Arc::new(AtomicBool::new(false));
    let sampler = {
        let (servers, done) = (servers.clone(), done.clone());
        thread::spawn(move || {
            let mut peak = 0;
            while !done.load(Ordering::SeqCst) {
                peak = peak.max(servers.iter().map(Server::open).sum::<usize>());
                thread::sleep(Duration::from_millis(1));
            }
            peak
        })
    };
    let workers = (0..max_queries)
        .map(|_| {
            let client = client.clone();
            let sizes = sizes.clone();
            thread::spawn(move || {
                for _ in 0..8 {
                    let stream = client.open(query()).unwrap();
                    assert_eq!(drain(&stream), expected(&sizes));
                    stream.close().unwrap();
                }
            })
        })
        .collect::<Vec<_>>();
    for w in workers {
        w.join().unwrap();
    }
    done.store(true, Ordering::SeqCst);
    let peak = sampler.join().unwrap();
    // RFC 0008: busy <= max_queries * parallel; idle <= 4 entries * parallel;
    // pending background connects <= one per busy request on loopback.
    let bound = 2 * max_queries * parallel + 4 * parallel;
    assert!(peak <= bound, "peak live sockets {peak} > {bound}");
    wait_until("idle bound", Duration::from_secs(2), || {
        servers.iter().map(Server::open).sum::<usize>() <= 4 * parallel
    });
    client.close().unwrap();
    wait_until("all closed", Duration::from_secs(2), || {
        servers.iter().map(Server::open).sum::<usize>() == 0
    });
    eprintln!("observed peak live sockets {peak} (bound {bound})");
}

#[test]
fn one_byte_segments_are_coalesced_into_owned_allocations_within_the_credit() {
    let release = Arc::new(AtomicBool::new(false));
    let sizes = vec![100_000usize, 20_000, 30_000, 1000];
    let (gate, s) = (release.clone(), sizes.clone());
    let server = Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &s),
        Some(0) => {
            let data = body(0, s[0]);
            let mut first = head206(s[0]);
            first.extend_from_slice(&data[..1000]);
            vec![
                Step::Write(first),
                Step::Wait(gate.clone()),
                Step::Write(data[1000..].to_vec()),
            ]
        }
        Some(i) => vec![Step::Write(head206(s[i])), Step::Trickle(body(i, s[i]))],
    });
    let client = Client::new(server.config(3)).unwrap();
    let stream = client.open(query()).unwrap();
    let mut out = stream.read_chunk(MAX_CHUNK).unwrap();
    // Both prefetched blocks arrive byte by byte while block 0 stalls. Their
    // owned allocations follow the declared lengths exactly: 20,000 + 30,000.
    wait_until("both blocks prefetched", Duration::from_secs(10), || {
        stream.result().memory.peak_prefetch_bytes == 50_000
    });
    thread::sleep(Duration::from_millis(100));
    let memory = stream.result().memory;
    assert_eq!(memory.peak_prefetch_bytes, 50_000, "{memory:?}");
    assert!(memory.current_payload_bytes <= PAYLOAD_WINDOW, "{memory:?}");
    release.store(true, Ordering::SeqCst);
    out.extend(drain(&stream));
    assert_eq!(out, expected(&sizes));
    // After release, block 3 (1000 bytes) enters the window when block 1 is
    // promoted, and its exact-size allocation may be charged before the
    // reader takes block 1's chunk: then all three are held at once. Any
    // other peak would mean an allocation not sized to its declared length.
    let peak = stream.result().memory.peak_prefetch_bytes;
    assert!(peak == 50_000 || peak == 51_000, "{peak}");
    stream.close().unwrap();
    assert_eq!(stream.result().memory.current_payload_bytes, 0);
    client.close().unwrap();
}

/// Block 0 is sent whole at once; block 1's response head is delayed by
/// `head_delay` or never sent. The tests pause between reads: the pull-based
/// reader runs no clock while the caller is not reading, so server-side
/// timing under load cannot fail the current block.
fn slow_heads(head_delay: Option<Duration>) -> Server {
    let sizes = [30_000usize, 1000, 1000];
    Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &sizes),
        Some(0) => vec![Step::Write(ok206(&body(0, sizes[0])))],
        Some(1) => match head_delay {
            Some(delay) => vec![Step::Sleep(delay), Step::Write(ok206(&body(1, sizes[1])))],
            None => vec![Step::Stall],
        },
        Some(i) => vec![Step::Write(ok206(&body(i, sizes[i])))],
    })
}

#[test]
fn a_prefetched_head_wait_does_not_run_the_idle_clock_before_promotion() {
    // Block 1's head arrives after 500 ms, longer than the 300 ms idle
    // timeout, but before block 1 becomes current (the reader pauses 1 s).
    let server = slow_heads(Some(Duration::from_millis(500)));
    let mut config = server.config(3);
    config.limits.idle_timeout = Duration::from_millis(300);
    let client = Client::new(config).unwrap();
    let stream = client.open(query()).unwrap();
    let mut out = stream.read_chunk(MAX_CHUNK).unwrap();
    assert!(!out.is_empty());
    thread::sleep(Duration::from_secs(1));
    out.extend(drain(&stream));
    assert_eq!(out, expected(&[30_000, 1000, 1000]));
    assert_eq!(stream.result().retries, 0);
    stream.close().unwrap();
    client.close().unwrap();
}

#[test]
fn the_idle_clock_for_a_prefetched_head_starts_at_promotion() {
    let server = slow_heads(None);
    let mut config = server.config(3);
    config.limits.idle_timeout = Duration::from_millis(300);
    let client = Client::new(config).unwrap();
    let stream = client.open(query()).unwrap();
    let mut out = stream.read_chunk(MAX_CHUNK).unwrap();
    assert!(!out.is_empty());
    // Twice the idle timeout passes before block 1 can become current.
    thread::sleep(Duration::from_millis(600));
    let resumed = Instant::now();
    let error = loop {
        match stream.read_chunk(MAX_CHUNK) {
            Ok(bytes) => out.extend(bytes),
            Err(e) => break e,
        }
    };
    assert_eq!(error.category, Category::DeadlineExceeded);
    // All of block 0 was delivered; block 1's head wait then got one whole
    // idle timeout from promotion, not from its request.
    assert_eq!(out, body(0, 30_000));
    assert!(resumed.elapsed() >= Duration::from_millis(300));
    stream.close().unwrap();
    client.close().unwrap();
    wait_until("all sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

/// A data server that writes each response head and body in separate sends
/// with Nagle enabled, like the pinned htsget-axum data server.
fn split_write(sizes: Vec<usize>) -> Server {
    Server::new(move |request, _, origin| match block_index(request) {
        None => ticket(origin, &sizes),
        Some(i) => vec![
            Step::Write(head206(sizes[i])),
            Step::Write(body(i, sizes[i])),
        ],
    })
}

/// RFC 0004 phase 2 with RFC 0008: prefetched responses on reused sockets are
/// flushed like the current block's. Without the flush on Linux, each short
/// split-write response on a reused socket waits for the delayed-ACK timer
/// (about 40 ms), so a query of nine blocks in waves of three takes at least
/// about 120 ms. Timing is asserted on Linux only, where the flush exists.
#[test]
fn parallel_split_write_ranges_on_reused_sockets_do_not_wait_for_delayed_acks() {
    let sizes = vec![100usize; 9];
    let server = split_write(sizes.clone());
    let client = Client::new(server.config(3)).unwrap();
    let run = || {
        let began = Instant::now();
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), expected(&sizes));
        stream.close().unwrap();
        began.elapsed()
    };
    // Warm-up: the pooled sockets and their background lookups settle.
    for _ in 0..3 {
        run();
    }
    thread::sleep(Duration::from_millis(100));
    let mut times = (0..7).map(|_| run()).collect::<Vec<_>>();
    times.sort();
    let flushes = client.transport_stats().ack_flushes;
    eprintln!("median query {:?}, ACK flushes {flushes}", times[3]);
    if cfg!(target_os = "linux") {
        assert!(times[3] < Duration::from_millis(40), "{times:?}");
        // Ten queries of nine data responses each, most on reused sockets.
        assert!(flushes >= 40, "{flushes}");
    } else {
        assert_eq!(flushes, 0);
    }
    client.close().unwrap();
}
