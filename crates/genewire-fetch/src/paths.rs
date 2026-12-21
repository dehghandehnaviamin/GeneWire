//! POSIX `pathlib.PurePosixPath` and `posixpath.normpath` semantics on raw
//! bytes, as the Python job loader applies them (J2, J4).

use std::ffi::{OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::PathBuf;

/// A pathlib-normalized path: an anchor (`""`, `"/"` or `"//"`) and its
/// parts, with empty and `.` parts dropped and `..` kept.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PurePath {
    anchor: &'static [u8],
    parts: Vec<Vec<u8>>,
}

impl PurePath {
    pub fn new(path: &[u8]) -> Self {
        // POSIX keeps exactly two leading slashes; three or more are one.
        let anchor: &'static [u8] = if path.starts_with(b"//") && !path.starts_with(b"///") {
            b"//"
        } else if path.starts_with(b"/") {
            b"/"
        } else {
            b""
        };
        let parts = path
            .split(|b| *b == b'/')
            .filter(|part| !part.is_empty() && *part != b".")
            .map(<[u8]>::to_vec)
            .collect();
        Self { anchor, parts }
    }

    pub fn from_os(path: &OsStr) -> Self {
        Self::new(path.as_bytes())
    }

    pub fn is_absolute(&self) -> bool {
        !self.anchor.is_empty()
    }

    /// `self / other`: an absolute `other` replaces `self`.
    pub fn join(&self, other: &PurePath) -> PurePath {
        if other.is_absolute() {
            return other.clone();
        }
        let mut parts = self.parts.clone();
        parts.extend(other.parts.iter().cloned());
        PurePath {
            anchor: self.anchor,
            parts,
        }
    }

    /// The final part; empty for an anchor alone.
    pub fn name(&self) -> &[u8] {
        self.parts.last().map_or(&[], Vec::as_slice)
    }

    /// The logical parent (an anchor alone is its own parent).
    pub fn parent(&self) -> PurePath {
        let mut parts = self.parts.clone();
        parts.pop();
        PurePath {
            anchor: self.anchor,
            parts,
        }
    }

    pub fn to_bytes(&self) -> Vec<u8> {
        let mut out = self.anchor.to_vec();
        out.extend(self.parts.join(&b'/'));
        if out.is_empty() {
            out.push(b'.');
        }
        out
    }

    pub fn to_path_buf(&self) -> PathBuf {
        PathBuf::from(OsString::from_vec(self.to_bytes()))
    }
}

/// `posixpath.normpath`: also collapses `..` lexically. `tempfile.mkstemp`
/// returns `abspath(join(dir, name))`, so the staging path used for the link
/// and the unlink is normalized this way (J11).
pub fn normpath(path: &[u8]) -> Vec<u8> {
    if path.is_empty() {
        return b".".to_vec();
    }
    let anchor: &[u8] = if path.starts_with(b"//") && !path.starts_with(b"///") {
        b"//"
    } else if path.starts_with(b"/") {
        b"/"
    } else {
        b""
    };
    let mut parts: Vec<&[u8]> = Vec::new();
    for part in path.split(|b| *b == b'/') {
        if part.is_empty() || part == b"." {
            continue;
        }
        if part == b".."
            && ((anchor.is_empty() && parts.is_empty()) || parts.last() == Some(&&b".."[..]))
        {
            parts.push(part);
        } else if part == b".." {
            parts.pop();
        } else {
            parts.push(part);
        }
    }
    let mut out = anchor.to_vec();
    out.extend(parts.join(&b'/'));
    if out.is_empty() {
        out.push(b'.');
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pure(text: &str) -> String {
        String::from_utf8(PurePath::new(text.as_bytes()).to_bytes()).unwrap()
    }

    #[test]
    fn pathlib_normalization() {
        assert_eq!(pure("out.bam/"), "out.bam");
        assert_eq!(pure("a//b"), "a/b");
        assert_eq!(pure("./a"), "a");
        assert_eq!(pure("a/./b"), "a/b");
        assert_eq!(pure("a/../b"), "a/../b");
        assert_eq!(pure(""), ".");
        assert_eq!(pure("."), ".");
        assert_eq!(pure("/"), "/");
        assert_eq!(pure("//"), "//");
        assert_eq!(pure("//a"), "//a");
        assert_eq!(pure("///a"), "/a");
        assert!(PurePath::new(b"/").name().is_empty());
        assert_eq!(PurePath::new(b"/a/b").parent(), PurePath::new(b"/a"));
        assert_eq!(PurePath::new(b"/").parent(), PurePath::new(b"/"));
        let base = PurePath::new(b"/root");
        assert_eq!(
            base.join(&PurePath::new(b"x/y")),
            PurePath::new(b"/root/x/y")
        );
        assert_eq!(base.join(&PurePath::new(b"/abs")), PurePath::new(b"/abs"));
        assert_eq!(base.join(&PurePath::new(b".")), base);
    }

    #[test]
    fn posix_normpath() {
        let n = |text: &str| String::from_utf8(normpath(text.as_bytes())).unwrap();
        assert_eq!(n("/a/../b/x"), "/b/x");
        assert_eq!(n("/../x"), "/x");
        assert_eq!(n("//a/./b/"), "//a/b");
        assert_eq!(n("a/../../b"), "../b");
        assert_eq!(n(""), ".");
    }
}
