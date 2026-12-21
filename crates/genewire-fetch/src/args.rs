//! J1: the native grammar is exactly `--config PATH` or `--config=PATH`,
//! plus `--help` and `--version`. Anything else is the argument error, which
//! never echoes argv. argparse prefix abbreviations are not accepted.

use std::ffi::{OsStr, OsString};
use std::os::unix::ffi::OsStrExt;

#[derive(Debug, PartialEq, Eq)]
pub enum Command {
    Help,
    Version,
    Fetch(OsString),
    Invalid,
}

/// argparse treats a following argument as the option's value unless it
/// looks like an option: it starts with `-`, is not `-` alone, is not a
/// negative number and contains no space.
fn usable_value(value: &OsStr) -> bool {
    let bytes = value.as_bytes();
    if bytes.first() != Some(&b'-') || bytes == b"-" || bytes.contains(&b' ') {
        return true;
    }
    let rest = &bytes[1..];
    let integer = !rest.is_empty() && rest.iter().all(u8::is_ascii_digit);
    let decimal = match rest.iter().position(|b| *b == b'.') {
        Some(dot) => {
            rest[..dot].iter().all(u8::is_ascii_digit)
                && rest.len() > dot + 1
                && rest[dot + 1..].iter().all(u8::is_ascii_digit)
        }
        None => false,
    };
    integer || decimal
}

/// Left to right, like argparse: `--help` and `--version` act when reached;
/// unknown arguments fail only at the end; a repeated `--config` keeps the
/// last value, as argparse does.
pub fn parse(args: &[OsString]) -> Command {
    let mut config = None;
    let mut unknown = false;
    let mut index = 0;
    while index < args.len() {
        let argument = args[index].as_bytes();
        match argument {
            b"--help" => return Command::Help,
            b"--version" => return Command::Version,
            b"--config" => match args.get(index + 1) {
                Some(value) if usable_value(value) => {
                    config = Some(value.clone());
                    index += 2;
                    continue;
                }
                _ => return Command::Invalid,
            },
            _ => {
                if let Some(value) = argument.strip_prefix(b"--config=") {
                    config = Some(OsStr::from_bytes(value).to_os_string());
                } else {
                    unknown = true;
                }
            }
        }
        index += 1;
    }
    match config {
        Some(path) if !unknown => Command::Fetch(path),
        _ => Command::Invalid,
    }
}

pub const HELP: &str = "usage: genewire-fetch --config PATH

Retrieve and filter one BAM region into a new destination, without a Python
interpreter. It is the native entry point for `genewire fetch --config PATH`
(RFC 0009) and runs the packaged genewire-bam-filter decoder beside it.
A configuration with source_manifest or source_version is Unsupported.

options:
  --config PATH  private mode-0600 version-1 JSON job file
  --help         show this help message and exit
  --version      show the package version and exit
";

#[cfg(test)]
mod tests {
    use super::*;

    fn parsed(args: &[&str]) -> Command {
        parse(&args.iter().map(OsString::from).collect::<Vec<_>>())
    }

    #[test]
    fn grammar() {
        let fetch = |p: &str| Command::Fetch(p.into());
        assert_eq!(parsed(&["--config", "job.json"]), fetch("job.json"));
        assert_eq!(parsed(&["--config=job.json"]), fetch("job.json"));
        assert_eq!(parsed(&["--config="]), fetch(""));
        assert_eq!(parsed(&["--config", "-"]), fetch("-"));
        assert_eq!(parsed(&["--config", "-5"]), fetch("-5"));
        assert_eq!(parsed(&["--config", "a", "--config", "b"]), fetch("b"));
        assert_eq!(parsed(&["--help"]), Command::Help);
        assert_eq!(parsed(&["--bogus", "--version"]), Command::Version);
        assert_eq!(parsed(&["--config", "a", "--help"]), Command::Help);
        for bad in [
            &[][..],
            &["--config"],
            &["--config", "--help"],
            &["--config", "-x"],
            &["--conf", "a"],
            &["-h"],
            &["--config", "a", "extra"],
            &["--config", "a", "--"],
            &["fetch", "--config", "a"],
        ] {
            assert_eq!(parsed(bad), Command::Invalid, "{bad:?}");
        }
    }
}
