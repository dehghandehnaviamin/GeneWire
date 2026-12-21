//! Process-level signal checks of the `genewire-fetch` executable that need
//! no service: start-up never hangs whatever the moment of a signal, and the
//! final envelope write runs with the caller's signal state restored.

use std::io::{Read, Write};
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

const BINARY: &str = env!("CARGO_BIN_EXE_genewire-fetch");

fn scratch(label: &str) -> PathBuf {
    let directory = std::env::temp_dir().join(format!(
        "genewire-fetch-{label}-{}-{}",
        std::process::id(),
        Instant::now().elapsed().as_nanos()
    ));
    std::fs::create_dir(&directory).unwrap();
    std::fs::set_permissions(&directory, std::fs::Permissions::from_mode(0o700)).unwrap();
    directory
}

/// A valid job against a loopback port that refuses connections.
fn write_config(directory: &Path) -> PathBuf {
    let port = {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.local_addr().unwrap().port()
    };
    let origin = format!("http://127.0.0.1:{port}");
    let text = format!(
        "{{\"version\": 1, \"service\": \"{origin}/reads/\", \"destinations\": \
         {{\"{origin}\": {{\"addresses\": [\"127.0.0.1\"]}}}}, \"object_id\": \"synthetic\", \
         \"reference\": \"chrSynthetic\", \"start\": 0, \"end\": 1, \"destination\": \
         \"output.bam\", \"loopback_http_for_tests\": true, \"timeout_ms\": 2000}}"
    );
    let path = directory.join("job.json");
    std::fs::write(&path, text).unwrap();
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).unwrap();
    path
}

fn send(child: &Child, number: libc::c_int) {
    // SAFETY: kill only sends a signal to the child's pid, which is not
    // reaped yet (the test still owns the Child), so the pid is not reused.
    unsafe {
        libc::kill(child.id() as libc::pid_t, number);
    }
}

fn wait_bounded(child: &mut Child, bound: Duration) -> Option<ExitStatus> {
    let deadline = Instant::now() + bound;
    loop {
        if let Some(status) = child.try_wait().unwrap() {
            return Some(status);
        }
        if Instant::now() >= deadline {
            let _ = child.kill();
            let _ = child.wait();
            return None;
        }
        std::thread::sleep(Duration::from_millis(1));
    }
}

/// RFC 0009 P4/J8: a process-directed SIGTERM or SIGINT at any moment of
/// start-up (before the mask, while the signal thread starts, right after
/// it is ready) ends the process promptly: by the signal itself, or with an
/// envelope and its exit code. It must never wait forever.
#[test]
fn a_signal_at_any_moment_of_start_up_never_hangs() {
    let directory = scratch("startup");
    let config = write_config(&directory);
    for round in 0..300u64 {
        let number = if round % 2 == 0 {
            libc::SIGTERM
        } else {
            libc::SIGINT
        };
        let mut child = Command::new(BINARY)
            .arg("--config")
            .arg(&config)
            .current_dir(&directory)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        std::thread::sleep(Duration::from_micros((round % 25) * 80));
        send(&child, number);
        let status = wait_bounded(&mut child, Duration::from_secs(20))
            .unwrap_or_else(|| panic!("round {round}: genewire-fetch hung after a signal"));
        let mut stdout = Vec::new();
        child
            .stdout
            .take()
            .unwrap()
            .read_to_end(&mut stdout)
            .unwrap();
        let mut stderr = Vec::new();
        child
            .stderr
            .take()
            .unwrap()
            .read_to_end(&mut stderr)
            .unwrap();
        assert!(stderr.is_empty(), "round {round}: stderr {stderr:?}");
        match (status.code(), status.signal()) {
            // Ended by the signal before its mask was in place.
            (None, Some(signal)) => assert_eq!(signal, number, "round {round}"),
            (Some(code), None) => {
                assert!(
                    code == 128 + number || code == 1,
                    "round {round}: exit {code}"
                );
                assert!(stdout.ends_with(b"\n") && stdout.starts_with(b"{"));
                if code == 128 + number {
                    let text = String::from_utf8(stdout).unwrap();
                    assert!(text.contains("\"Cancelled\""), "round {round}: {text}");
                }
            }
            other => panic!("round {round}: {other:?}"),
        }
        assert!(!directory.join("output.bam").exists());
    }
    std::fs::remove_dir_all(&directory).unwrap();
}

/// A pipe whose buffer is already full, so the child's envelope write
/// blocks until the reader drains it.
fn full_pipe() -> (std::io::PipeReader, OwnedFd) {
    let (reader, mut writer) = std::io::pipe().unwrap();
    let fd = writer.as_raw_fd();
    // SAFETY: fcntl reads and sets the status flags of a descriptor this
    // test owns; it touches no memory.
    let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
    // SAFETY: as above.
    unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) };
    let chunk = [b'x'; 4096];
    while writer.write(&chunk).is_ok() {}
    // The child must block, not see EAGAIN: clear O_NONBLOCK again.
    // SAFETY: as above.
    unsafe { libc::fcntl(fd, libc::F_SETFL, flags) };
    (reader, OwnedFd::from(writer))
}

/// J12/J8: once the job is over, the caller's dispositions and mask are
/// back, so a SIGTERM during a blocked envelope write ends the process as
/// it ends Python, instead of staying blocked behind the job's mask.
#[test]
fn a_blocked_envelope_write_stays_interruptible() {
    let directory = scratch("blocked-write");
    let config = write_config(&directory);
    // DestinationExists: the signal machinery starts and stops, no network.
    std::fs::write(directory.join("output.bam"), b"keep").unwrap();
    for arguments in [
        vec!["--config".into(), config.clone().into_os_string()],
        vec!["--unknown-option".into()],
    ] {
        let (reader, writer) = full_pipe();
        let mut child = Command::new(BINARY)
            .args(&arguments)
            .current_dir(&directory)
            .stdout(Stdio::from(writer))
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        // Long enough for the job to finish and block in the write.
        std::thread::sleep(Duration::from_millis(500));
        assert!(
            child.try_wait().unwrap().is_none(),
            "the write did not block"
        );
        send(&child, libc::SIGTERM);
        let status = wait_bounded(&mut child, Duration::from_secs(10));
        drop(reader);
        let status = status.expect("SIGTERM did not end a blocked envelope write");
        assert_eq!(status.signal(), Some(libc::SIGTERM), "{arguments:?}");
    }
    assert_eq!(
        std::fs::read(directory.join("output.bam")).unwrap(),
        b"keep"
    );
    std::fs::remove_dir_all(&directory).unwrap();
}
