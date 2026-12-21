//! RFC 0004 phase 3 (M14 C-5): data pre-connect. Socket evidence comes from
//! the server side: accepted connections, when each was accepted, when its
//! first byte arrived, which requests it carried and when the client closed it.
use genewire_core::{Client, Configuration, Destination, Query, Stream};
use serde_json::json;
use std::{
    io::{ErrorKind, Read, Write},
    net::{Shutdown, TcpListener, TcpStream},
    sync::{
        Arc, Barrier, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

const DATA: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ012345";
const TOKEN: &str = "synthetic-control";

#[derive(Clone, Debug)]
struct Record {
    accepted: Instant,
    first_byte: Option<Instant>,
    requests: Vec<(String, Instant)>,
    /// The client closed the connection while the server waited to read.
    client_closed: bool,
    /// The server closed it because no byte arrived in time.
    server_closed: bool,
}

type Records = Arc<Mutex<Vec<Record>>>;
type Handler = dyn Fn(&str, usize, &Records) -> Vec<u8> + Send + Sync;

struct Server {
    origin: String,
    records: Records,
    open: Arc<AtomicUsize>,
    stop: Arc<AtomicBool>,
    sockets: Arc<Mutex<Vec<TcpStream>>>,
    task: Option<thread::JoinHandle<()>>,
}

impl Server {
    /// `handler(request, connection index, records)` returns the response.
    /// With `idle_close`, a connection that sends no byte within that time is
    /// closed by the server (like a short request-header timeout).
    fn new(
        idle_close: Option<Duration>,
        handler: impl Fn(&str, usize, &Records) -> Vec<u8> + Send + Sync + 'static,
    ) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let origin = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
        let records: Records = Arc::default();
        let open = Arc::new(AtomicUsize::new(0));
        let stop = Arc::new(AtomicBool::new(false));
        let sockets = Arc::new(Mutex::new(Vec::new()));
        let handler: Arc<Handler> = Arc::new(handler);
        let (rec, op, flag, all) = (records.clone(), open.clone(), stop.clone(), sockets.clone());
        let task = thread::spawn(move || {
            let mut workers = Vec::new();
            while !flag.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((socket, _)) => {
                        socket.set_nonblocking(false).unwrap();
                        let index = {
                            let mut records = rec.lock().unwrap();
                            records.push(Record {
                                accepted: Instant::now(),
                                first_byte: None,
                                requests: Vec::new(),
                                client_closed: false,
                                server_closed: false,
                            });
                            records.len() - 1
                        };
                        op.fetch_add(1, Ordering::SeqCst);
                        all.lock().unwrap().push(socket.try_clone().unwrap());
                        let (rec, op, flag, handler) =
                            (rec.clone(), op.clone(), flag.clone(), handler.clone());
                        workers.push(thread::spawn(move || {
                            let closer = socket.try_clone().unwrap();
                            serve(socket, index, &rec, &*handler, &flag, idle_close);
                            let _ = closer.shutdown(Shutdown::Both);
                            op.fetch_sub(1, Ordering::SeqCst);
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
            records,
            open,
            stop,
            sockets,
            task: Some(task),
        }
    }
    fn records(&self) -> Vec<Record> {
        self.records.lock().unwrap().clone()
    }
    fn open(&self) -> usize {
        self.open.load(Ordering::SeqCst)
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

fn read_request(socket: &mut TcpStream, index: usize, records: &Records) -> Incoming {
    let mut buffer = Vec::new();
    let mut byte = [0];
    loop {
        match socket.read(&mut byte) {
            Ok(0) if buffer.is_empty() => return Incoming::Eof,
            Ok(0) => return Incoming::Other,
            Ok(_) => {
                if buffer.is_empty() {
                    let mut records = records.lock().unwrap();
                    let record = &mut records[index];
                    record.first_byte.get_or_insert_with(Instant::now);
                }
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
    records: &Records,
    handler: &Handler,
    stop: &AtomicBool,
    idle_close: Option<Duration>,
) {
    if let Some(limit) = idle_close {
        socket.set_read_timeout(Some(limit)).unwrap();
        let mut byte = [0];
        match socket.peek(&mut byte) {
            Ok(n) if n > 0 => {}
            _ => {
                records.lock().unwrap()[index].server_closed = true;
                return;
            }
        }
    }
    socket
        .set_read_timeout(Some(Duration::from_secs(20)))
        .unwrap();
    loop {
        let request = match read_request(&mut socket, index, records) {
            Incoming::Request(r) => r,
            Incoming::Eof => {
                if !stop.load(Ordering::SeqCst) {
                    records.lock().unwrap()[index].client_closed = true;
                }
                return;
            }
            Incoming::Other => return,
        };
        records.lock().unwrap()[index]
            .requests
            .push((request.clone(), Instant::now()));
        if socket
            .write_all(&handler(&request, index, records))
            .is_err()
        {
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

fn http(status: &str, headers: &str, body: &[u8]) -> Vec<u8> {
    let mut b = format!(
        "HTTP/1.1 {status}\r\nContent-Length: {}\r\n{headers}\r\n",
        body.len()
    )
    .into_bytes();
    b.extend_from_slice(body);
    b
}

/// An exact 206 for the request's single byte range.
fn ranged(request: &str) -> Vec<u8> {
    let range = header(request, "range").expect("range request");
    let (a, b) = range
        .strip_prefix("bytes=")
        .unwrap()
        .split_once('-')
        .unwrap();
    let (a, b): (usize, usize) = (a.parse().unwrap(), b.parse().unwrap());
    http(
        "206 Partial Content",
        &format!("Content-Range: bytes {a}-{b}/{}\r\n", DATA.len()),
        &DATA[a..=b],
    )
}

/// A ticket of `ranges` on `origin`.
fn ticket(origin: &str, ranges: &[(usize, usize)]) -> Vec<u8> {
    let urls = ranges
        .iter()
        .map(|(a, b)| json!({"url": format!("{origin}/object"), "headers": {"Range": format!("bytes={a}-{b}")}}))
        .collect::<Vec<_>>();
    http(
        "200 OK",
        "Content-Type: application/json\r\n",
        json!({"htsget":{"format":"BAM","urls":urls}})
            .to_string()
            .as_bytes(),
    )
}

fn is_ticket(request: &str) -> bool {
    request.starts_with("GET /reads/")
}

fn config(service: &str, origins: &[&str]) -> Configuration {
    let mut c = Configuration::new(
        &format!("{service}/reads/"),
        origins
            .iter()
            .map(|o| Destination::new(o, vec!["127.0.0.1".parse().unwrap()]).unwrap())
            .collect(),
    )
    .unwrap();
    c.loopback_http_for_tests = true;
    c.control_token = Some(TOKEN.into());
    c
}

fn query() -> Query {
    Query::new("synthetic", "chrSynthetic", 0, 1).unwrap()
}

fn drain(stream: &Stream) -> Vec<u8> {
    let mut out = Vec::new();
    loop {
        let bytes = stream.read_chunk(7).unwrap();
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
        thread::sleep(Duration::from_millis(5));
    }
}

/// The instant the ticket response was written, recorded by the handler.
type Written = Arc<Mutex<Option<Instant>>>;

/// Ticket and data on one origin. The ticket is held for `hold` so the
/// pre-connect finishes first; the handler records, just before answering,
/// whether any other connection had received a byte.
fn same_origin(hold: Duration, ranges: Vec<(usize, usize)>) -> (Server, Written, Arc<AtomicBool>) {
    let written: Written = Arc::default();
    let early_bytes = Arc::new(AtomicBool::new(false));
    let (w, early) = (written.clone(), early_bytes.clone());
    let server = Server::new(None, move |request, index, records| {
        if is_ticket(request) {
            thread::sleep(hold);
            let origin = format!("http://{}", header(request, "host").unwrap());
            // No byte may reach any other connection before the ticket is answered.
            if records
                .lock()
                .unwrap()
                .iter()
                .enumerate()
                .any(|(i, r)| i != index && r.first_byte.is_some())
            {
                early.store(true, Ordering::SeqCst);
            }
            *w.lock().unwrap() = Some(Instant::now());
            ticket(&origin, &ranges)
        } else {
            ranged(request)
        }
    });
    (server, written, early_bytes)
}

#[test]
fn the_first_data_request_reuses_the_preconnected_socket() {
    let (server, written, early) = same_origin(Duration::from_millis(150), vec![(0, 31)]);
    let client = Client::new(config(&server.origin, &[&server.origin])).unwrap();
    let stream = client.open(query()).unwrap();
    assert_eq!(drain(&stream), DATA);
    assert_eq!(stream.result().retries, 0);
    stream.close().unwrap();
    let written = written.lock().unwrap().unwrap();
    let records = server.records();
    // One control and one data connection: the data request used the socket
    // that was connected while the ticket request was in flight.
    assert_eq!(records.len(), 2, "{records:?}");
    let control = records
        .iter()
        .position(|r| r.requests.iter().any(|(q, _)| is_ticket(q)))
        .unwrap();
    let data = 1 - control;
    assert!(
        records[data].accepted < written,
        "pre-connected before the ticket was answered"
    );
    // Nothing was sent on it before the ticket was answered, and its first
    // bytes are the data request.
    assert!(!early.load(Ordering::SeqCst));
    assert!(records[data].first_byte.unwrap() >= written);
    assert_eq!(records[data].requests.len(), 1);
    assert!(
        records[data].requests[0]
            .0
            .starts_with("GET /object HTTP/1.1\r\n")
    );
    // Credential separation: the control token only on the control socket.
    for (index, record) in records.iter().enumerate() {
        for (request, _) in &record.requests {
            assert_eq!(header(request, "authorization").is_some(), index == control);
            assert_eq!(is_ticket(request), index == control);
        }
    }
    let stats = client.transport_stats();
    assert_eq!(
        (
            stats.preconnects,
            stats.preconnects_used,
            stats.preconnects_closed
        ),
        (1, 1, 0)
    );
    // Control and data entries.
    assert_eq!(stats.cached_entries, 2);
    client.close().unwrap();
    wait_until("both sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
}

#[test]
fn the_largest_block_of_the_first_window_takes_the_preconnected_socket() {
    // Blocks of 4, 24 and 4 bytes: the second is the designated claimant.
    let (server, written, early) =
        same_origin(Duration::from_millis(150), vec![(0, 3), (4, 27), (28, 31)]);
    let client = Client::new(config(&server.origin, &[&server.origin])).unwrap();
    let stream = client.open(query()).unwrap();
    assert_eq!(drain(&stream), DATA);
    assert_eq!(stream.result().retries, 0);
    stream.close().unwrap();
    assert!(!early.load(Ordering::SeqCst));
    let written = written.lock().unwrap().unwrap();
    let records = server.records();
    let warm: Vec<_> = records
        .iter()
        .filter(|r| r.accepted < written && !r.requests.iter().any(|(q, _)| is_ticket(q)))
        .collect();
    assert_eq!(warm.len(), 1, "{records:?}");
    let first = &warm[0].requests[0].0;
    assert_eq!(header(first, "range"), Some("bytes=4-27"), "{first}");
    let stats = client.transport_stats();
    assert_eq!((stats.preconnects, stats.preconnects_used), (1, 1));
    client.close().unwrap();
}

#[test]
fn a_ticket_for_another_origin_wastes_the_preconnect_harmlessly() {
    let data_origin = Server::new(None, |request, _, _| ranged(request));
    let target = data_origin.origin.clone();
    let service = Server::new(None, move |request, _, _| {
        assert!(is_ticket(request), "{request}");
        thread::sleep(Duration::from_millis(150));
        ticket(&target, &[(0, 15), (16, 31)])
    });
    let client = Client::new(config(
        &service.origin,
        &[&service.origin, &data_origin.origin],
    ))
    .unwrap();
    let stream = client.open(query()).unwrap();
    assert_eq!(drain(&stream), DATA);
    assert_eq!(stream.result().retries, 0);
    stream.close().unwrap();
    // The service saw the control connection and the pre-connect, which never
    // carried a byte and was closed by the client once the ticket arrived.
    let records = service.records();
    assert_eq!(records.len(), 2, "{records:?}");
    let wasted = records.iter().position(|r| r.requests.is_empty()).unwrap();
    assert_eq!(records[wasted].first_byte, None);
    wait_until(
        "the wasted pre-connect closed",
        Duration::from_secs(2),
        || service.records()[wasted].client_closed,
    );
    // The data requests went to the data origin only.
    assert_eq!(
        data_origin
            .records()
            .iter()
            .map(|r| r.requests.len())
            .sum::<usize>(),
        2
    );
    let stats = client.transport_stats();
    assert_eq!((stats.preconnects, stats.preconnects_used), (1, 0));
    client.close().unwrap();
}

#[test]
fn a_preconnect_closed_by_the_server_is_skipped_without_a_retry() {
    // The server closes any connection that sends no byte within 50 ms: the
    // pre-connect, while the ticket is held for 300 ms.
    let server = Server::new(Some(Duration::from_millis(50)), |request, _, _| {
        if is_ticket(request) {
            thread::sleep(Duration::from_millis(300));
            let origin = format!("http://{}", header(request, "host").unwrap());
            ticket(&origin, &[(0, 31)])
        } else {
            ranged(request)
        }
    });
    let client = Client::new(config(&server.origin, &[&server.origin])).unwrap();
    let stream = client.open(query()).unwrap();
    assert_eq!(drain(&stream), DATA);
    // No counted retry and no failure: the closed socket was detected when
    // the data request took it, and the request connected anew.
    assert_eq!(stream.result().retries, 0);
    stream.close().unwrap();
    let records = server.records();
    assert_eq!(records.len(), 3, "{records:?}");
    let closed = records
        .iter()
        .filter(|r| r.server_closed)
        .collect::<Vec<_>>();
    assert_eq!(closed.len(), 1);
    assert!(closed[0].requests.is_empty() && closed[0].first_byte.is_none());
    let stats = client.transport_stats();
    assert_eq!(
        (
            stats.preconnects,
            stats.preconnects_used,
            stats.preconnects_closed
        ),
        (1, 0, 1)
    );
    client.close().unwrap();
}

#[test]
fn no_preconnect_when_disabled_or_with_sequential_fetching() {
    for (parallel, enabled) in [(1, true), (3, false)] {
        let (server, _, _) = same_origin(Duration::from_millis(100), vec![(0, 31)]);
        let mut config = config(&server.origin, &[&server.origin]);
        config.limits.parallel_ranges = parallel;
        config.limits.data_preconnect = enabled;
        let client = Client::new(config).unwrap();
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), DATA);
        stream.close().unwrap();
        let records = server.records();
        assert_eq!(records.len(), 2);
        // The data connection was opened only after the ticket arrived.
        let data = records
            .iter()
            .find(|r| r.requests.iter().all(|(q, _)| !is_ticket(q)))
            .unwrap();
        let control = records.iter().find(|r| !std::ptr::eq(*r, data)).unwrap();
        assert!(data.accepted >= control.requests[0].1);
        assert_eq!(client.transport_stats().preconnects, 0);
        client.close().unwrap();
    }
}

#[test]
fn a_warm_data_pool_skips_the_preconnect() {
    let (server, _, _) = same_origin(Duration::from_millis(50), vec![(0, 15), (16, 31)]);
    let client = Client::new(config(&server.origin, &[&server.origin])).unwrap();
    for _ in 0..3 {
        let stream = client.open(query()).unwrap();
        assert_eq!(drain(&stream), DATA);
        stream.close().unwrap();
    }
    // Only the first query pre-connected; later ones found a recently used
    // data entry, whose idle sockets served them.
    let stats = client.transport_stats();
    assert_eq!((stats.preconnects, stats.preconnects_used), (1, 1));
    let records = server.records();
    assert!(
        records.iter().all(|r| !r.requests.is_empty()),
        "{records:?}"
    );
    client.close().unwrap();
}

#[test]
fn concurrent_queries_preconnect_at_most_once_each_within_the_bound() {
    const QUERIES: usize = 4;
    let ranges = vec![(0, 7), (8, 15), (16, 23), (24, 31)];
    let (server, _, _) = same_origin(Duration::from_millis(100), ranges);
    let server = Arc::new(server);
    let mut config = config(&server.origin, &[&server.origin]);
    config.limits.pool_idle_timeout = Duration::from_secs(1);
    let parallel = config.limits.parallel_ranges;
    assert_eq!(config.limits.max_queries, QUERIES);
    let client = Arc::new(Client::new(config).unwrap());
    let done = Arc::new(AtomicBool::new(false));
    let sampler = {
        let (server, done) = (server.clone(), done.clone());
        thread::spawn(move || {
            let mut peak = 0;
            while !done.load(Ordering::SeqCst) {
                peak = peak.max(server.open());
                thread::sleep(Duration::from_millis(1));
            }
            peak
        })
    };
    let rounds = 3;
    for _ in 0..rounds {
        let barrier = Arc::new(Barrier::new(QUERIES));
        let workers = (0..QUERIES)
            .map(|_| {
                let (client, barrier) = (client.clone(), barrier.clone());
                thread::spawn(move || {
                    barrier.wait();
                    let stream = client.open(query()).unwrap();
                    assert_eq!(drain(&stream), DATA);
                    assert_eq!(stream.result().retries, 0);
                    stream.close().unwrap();
                })
            })
            .collect::<Vec<_>>();
        for w in workers {
            w.join().unwrap();
        }
    }
    done.store(true, Ordering::SeqCst);
    let peak = sampler.join().unwrap();
    let stats = client.transport_stats();
    // At most one pre-connect per query; the first round starts cold, so each
    // of its queries pre-connects.
    assert!(stats.preconnects >= QUERIES as u64, "{stats:?}");
    assert!(stats.preconnects <= (rounds * QUERIES) as u64, "{stats:?}");
    assert!(stats.preconnects_used <= stats.preconnects);
    // Requests are parsed from each connection's first byte: no byte ever
    // preceded a request on any socket, pre-connected ones included. Only
    // ticket requests carry the control token.
    for record in server.records() {
        for (request, _) in &record.requests {
            assert!(request.starts_with("GET /"), "{request:?}");
            assert_eq!(
                header(request, "authorization").is_some(),
                is_ticket(request)
            );
        }
    }
    // RFC 0008 bound plus at most one pre-connected socket per query: busy
    // <= max_queries * p, idle <= 4 entries * p, background connects <= one
    // per busy request on loopback.
    let bound = 2 * QUERIES * parallel + 4 * parallel + QUERIES;
    assert!(peak <= bound, "peak live sockets {peak} > {bound}");
    // Every connection that carried no request is a pre-connect: one that no
    // data request took (closed at once), or one taken by a connect that
    // hyper finished in the background after an idle socket won, which then
    // joined the pool as an idle socket. None received a byte, all close
    // (the latter by the 1 s idle timeout), and idle sockets settle within 4p.
    let unused = server
        .records()
        .iter()
        .filter(|r| r.requests.is_empty())
        .count() as u64;
    assert!(unused <= stats.preconnects, "{unused} {stats:?}");
    wait_until("idle bound", Duration::from_secs(5), || {
        server.open() <= 4 * parallel
            && server
                .records()
                .iter()
                .filter(|r| r.requests.is_empty())
                .all(|r| r.first_byte.is_none() && r.client_closed)
    });
    client.close().unwrap();
    wait_until("all closed", Duration::from_secs(2), || server.open() == 0);
    eprintln!("observed peak live sockets {peak} (bound {bound}), {stats:?}");
}

#[test]
fn closing_the_client_during_a_ticket_ends_the_preconnect() {
    let (server, _, _) = same_origin(Duration::from_millis(400), vec![(0, 31)]);
    let client = Arc::new(Client::new(config(&server.origin, &[&server.origin])).unwrap());
    let stream = client.open(query()).unwrap();
    let reader = thread::spawn(move || stream.read_chunk(7).unwrap_err().category);
    wait_until(
        "control and pre-connect accepted",
        Duration::from_secs(2),
        || server.records().len() == 2,
    );
    client.close().unwrap();
    // Client::close may record InvalidState instead (the RFC 0008 close race).
    assert!(matches!(
        reader.join().unwrap(),
        genewire_core::Category::Cancelled | genewire_core::Category::InvalidState
    ));
    // Both sockets close; the pre-connect never carried a byte.
    wait_until("sockets closed", Duration::from_secs(2), || {
        server.open() == 0
    });
    let records = server.records();
    assert_eq!(records.iter().filter(|r| r.first_byte.is_none()).count(), 1);
    assert_eq!(client.transport_stats().preconnects_used, 0);
}
