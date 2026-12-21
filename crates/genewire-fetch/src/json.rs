//! The shared RFC 0009 P2 configuration grammar: RFC 8259 JSON in strict
//! UTF-8 without a byte-order mark, finite numbers only, no lone surrogate
//! escapes, nesting depth at most 32 and no duplicate key at any level.
//!
//! A small parser instead of serde_json because the contract needs what
//! serde_json's data model drops: object members in file order (J3 checks
//! destination origins in file order), the integer/float distinction of
//! the token itself (`-0` is the integer 0 for Python, a float for
//! serde_json), and a depth bound reached while parsing. Every violation is
//! one error, reported as field `schema`.

use std::collections::HashSet;

/// Python's `CONFIG_JSON_DEPTH`: the deepest container allowed.
pub const MAX_DEPTH: usize = 32;

#[derive(Clone, Debug, PartialEq)]
pub enum Json {
    Null,
    Bool(bool),
    /// An integer token (no fraction or exponent) of at most 38 digits.
    Int(i128),
    /// An integer token too long for `Int` that still converts to a finite
    /// double, as Python's `_finite_int` requires. No field accepts it.
    BigInt,
    Float(f64),
    Str(String),
    Array(Vec<Json>),
    /// Members in file order; keys are unique.
    Object(Vec<(String, Json)>),
}

impl Json {
    pub fn get(&self, key: &str) -> Option<&Json> {
        match self {
            Json::Object(members) => members.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
}

#[derive(Debug, PartialEq, Eq)]
pub struct Invalid;

type Parsed<T> = Result<T, Invalid>;

pub fn parse(data: &[u8]) -> Parsed<Json> {
    if data.starts_with(b"\xef\xbb\xbf") {
        return Err(Invalid);
    }
    // Strict UTF-8 also rejects UTF-16/32 text and encoded surrogates.
    let text = std::str::from_utf8(data).map_err(|_| Invalid)?;
    let mut parser = Parser {
        text,
        bytes: text.as_bytes(),
        at: 0,
    };
    parser.whitespace();
    let value = parser.value(1)?;
    parser.whitespace();
    if parser.at != parser.bytes.len() {
        return Err(Invalid);
    }
    Ok(value)
}

struct Parser<'a> {
    text: &'a str,
    bytes: &'a [u8],
    at: usize,
}

impl Parser<'_> {
    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.at).copied()
    }

    fn whitespace(&mut self) {
        while matches!(self.peek(), Some(b' ' | b'\t' | b'\n' | b'\r')) {
            self.at += 1;
        }
    }

    fn literal(&mut self, word: &str, value: Json) -> Parsed<Json> {
        if self.bytes[self.at..].starts_with(word.as_bytes()) {
            self.at += word.len();
            Ok(value)
        } else {
            Err(Invalid)
        }
    }

    fn value(&mut self, depth: usize) -> Parsed<Json> {
        match self.peek().ok_or(Invalid)? {
            b'{' => self.object(depth),
            b'[' => self.array(depth),
            b'"' => self.string().map(Json::Str),
            b't' => self.literal("true", Json::Bool(true)),
            b'f' => self.literal("false", Json::Bool(false)),
            b'n' => self.literal("null", Json::Null),
            b'-' | b'0'..=b'9' => self.number(),
            _ => Err(Invalid),
        }
    }

    fn object(&mut self, depth: usize) -> Parsed<Json> {
        if depth > MAX_DEPTH {
            return Err(Invalid);
        }
        self.at += 1;
        let mut members = Vec::new();
        let mut seen = HashSet::new();
        self.whitespace();
        if self.peek() == Some(b'}') {
            self.at += 1;
            return Ok(Json::Object(members));
        }
        loop {
            self.whitespace();
            if self.peek() != Some(b'"') {
                return Err(Invalid);
            }
            let key = self.string()?;
            self.whitespace();
            if self.peek() != Some(b':') {
                return Err(Invalid);
            }
            self.at += 1;
            self.whitespace();
            let value = self.value(depth + 1)?;
            if !seen.insert(key.clone()) {
                return Err(Invalid);
            }
            members.push((key, value));
            self.whitespace();
            match self.peek() {
                Some(b',') => self.at += 1,
                Some(b'}') => {
                    self.at += 1;
                    return Ok(Json::Object(members));
                }
                _ => return Err(Invalid),
            }
        }
    }

    fn array(&mut self, depth: usize) -> Parsed<Json> {
        if depth > MAX_DEPTH {
            return Err(Invalid);
        }
        self.at += 1;
        let mut items = Vec::new();
        self.whitespace();
        if self.peek() == Some(b']') {
            self.at += 1;
            return Ok(Json::Array(items));
        }
        loop {
            self.whitespace();
            items.push(self.value(depth + 1)?);
            self.whitespace();
            match self.peek() {
                Some(b',') => self.at += 1,
                Some(b']') => {
                    self.at += 1;
                    return Ok(Json::Array(items));
                }
                _ => return Err(Invalid),
            }
        }
    }

    fn digits(&mut self) -> usize {
        let start = self.at;
        while matches!(self.peek(), Some(b'0'..=b'9')) {
            self.at += 1;
        }
        self.at - start
    }

    fn number(&mut self) -> Parsed<Json> {
        let start = self.at;
        if self.peek() == Some(b'-') {
            self.at += 1;
        }
        let integer_start = self.at;
        match self.peek() {
            Some(b'0') => self.at += 1,
            Some(b'1'..=b'9') => {
                self.digits();
            }
            _ => return Err(Invalid),
        }
        let integer_digits = self.at - integer_start;
        let mut float = false;
        if self.peek() == Some(b'.') {
            self.at += 1;
            if self.digits() == 0 {
                return Err(Invalid);
            }
            float = true;
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            self.at += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.at += 1;
            }
            if self.digits() == 0 {
                return Err(Invalid);
            }
            float = true;
        }
        let token = &self.text[start..self.at];
        // Rust's float parsing is correctly rounded, like Python's float().
        let as_float = token.parse::<f64>().map_err(|_| Invalid)?;
        if !as_float.is_finite() {
            return Err(Invalid);
        }
        if float {
            return Ok(Json::Float(as_float));
        }
        if integer_digits <= 38 {
            // `-0` is the integer 0, as Python's int("-0").
            return token.parse::<i128>().map(Json::Int).map_err(|_| Invalid);
        }
        Ok(Json::BigInt)
    }

    fn hex4(&mut self) -> Parsed<u32> {
        let digits = self.bytes.get(self.at..self.at + 4).ok_or(Invalid)?;
        let mut value = 0;
        for digit in digits {
            value = value * 16 + (*digit as char).to_digit(16).ok_or(Invalid)?;
        }
        self.at += 4;
        Ok(value)
    }

    fn string(&mut self) -> Parsed<String> {
        self.at += 1;
        let mut out = String::new();
        loop {
            let start = self.at;
            while let Some(byte) = self.peek() {
                if byte == b'"' || byte == b'\\' || byte < 0x20 {
                    break;
                }
                self.at += 1;
            }
            // The stops are ASCII, so the slice is on character boundaries.
            out.push_str(&self.text[start..self.at]);
            match self.peek().ok_or(Invalid)? {
                b'"' => {
                    self.at += 1;
                    return Ok(out);
                }
                b'\\' => {
                    self.at += 1;
                    let escape = self.peek().ok_or(Invalid)?;
                    self.at += 1;
                    match escape {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{8}'),
                        b'f' => out.push('\u{c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let first = self.hex4()?;
                            let code = match first {
                                0xD800..=0xDBFF => {
                                    if self.bytes.get(self.at..self.at + 2) != Some(b"\\u") {
                                        return Err(Invalid);
                                    }
                                    self.at += 2;
                                    let second = self.hex4()?;
                                    if !(0xDC00..=0xDFFF).contains(&second) {
                                        return Err(Invalid);
                                    }
                                    0x10000 + ((first - 0xD800) << 10) + (second - 0xDC00)
                                }
                                0xDC00..=0xDFFF => return Err(Invalid),
                                code => code,
                            };
                            out.push(char::from_u32(code).ok_or(Invalid)?);
                        }
                        _ => return Err(Invalid),
                    }
                }
                // A raw control character inside a string.
                _ => return Err(Invalid),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ok(text: &str) -> Json {
        parse(text.as_bytes()).unwrap_or_else(|_| panic!("rejected {text:?}"))
    }

    fn bad(data: &[u8]) {
        assert_eq!(
            parse(data),
            Err(Invalid),
            "accepted {:?}",
            String::from_utf8_lossy(data)
        );
    }

    #[test]
    fn members_keep_file_order() {
        let value = ok(r#"{"b": 1, "a": 2, "c": {"z": 1, "y": 2}}"#);
        let Json::Object(members) = value else {
            panic!()
        };
        let keys: Vec<&str> = members.iter().map(|(k, _)| k.as_str()).collect();
        assert_eq!(keys, ["b", "a", "c"]);
    }

    #[test]
    fn numbers_keep_the_token_kind() {
        assert_eq!(ok("-0"), Json::Int(0));
        assert_eq!(ok("0"), Json::Int(0));
        assert_eq!(ok("-0.0"), Json::Float(-0.0));
        assert_eq!(ok("1e2"), Json::Float(100.0));
        assert_eq!(ok("1E-400"), Json::Float(0.0));
        assert_eq!(ok("18446744073709551616"), Json::Int(1 << 64));
        assert_eq!(
            ok(&"9".repeat(38)),
            Json::Int("9".repeat(38).parse().unwrap())
        );
        assert_eq!(ok(&"9".repeat(39)), Json::BigInt);
        assert_eq!(ok(&"9".repeat(308)), Json::BigInt);
        bad("9".repeat(309).as_bytes());
        bad(b"1e400");
        bad(b"-1e400");
        for token in [
            "01", "+1", ".5", "1.", "1e", "1e+", "-", "--1", "0x1", "1.e3",
        ] {
            bad(token.as_bytes());
        }
        for token in ["NaN", "Infinity", "-Infinity"] {
            bad(token.as_bytes());
        }
    }

    #[test]
    fn strings_are_strict() {
        assert_eq!(ok(r#""A😀\n""#), Json::Str("A\u{1F600}\n".into()));
        assert_eq!(ok("\"\u{e9}\""), Json::Str("\u{e9}".into()));
        bad(br#""\ud800""#);
        bad(br#""\udc00""#);
        bad(br#""\ud800A""#);
        bad(br#""\x41""#);
        bad(br#""\u12g4""#);
        bad(b"\"a\nb\"");
        bad(b"\"\xff\"");
        bad(b"\"\xed\xa0\x80\"");
        bad(b"\"open");
    }

    #[test]
    fn documents_are_strict() {
        bad(b"\xef\xbb\xbf{}");
        bad("{}"
            .encode_utf16()
            .flat_map(|u| u.to_le_bytes())
            .collect::<Vec<_>>()
            .as_slice());
        bad(b"");
        bad(b" ");
        bad(b"{} {}");
        bad(br#"{"a": 1,}"#);
        bad(b"[1,]");
        bad(br#"{"a": 1, "a": 2}"#);
        bad(br#"{"x": {"a": 1, "a": 1}}"#);
        bad(br#"{"a": 1, "a": 2}"#);
        bad(b"{'a': 1}");
        bad(b"\x0c{}");
        assert_eq!(ok(" \t\r\n{}\n"), Json::Object(vec![]));
    }

    #[test]
    fn depth_is_bounded_while_parsing() {
        let nest = |depth: usize| format!("{}1{}", "[".repeat(depth), "]".repeat(depth));
        ok(&nest(MAX_DEPTH));
        bad(nest(MAX_DEPTH + 1).as_bytes());
        bad(nest(100_000).as_bytes());
        let objects = |depth: usize| format!("{}1{}", "{\"a\": ".repeat(depth), "}".repeat(depth));
        ok(&objects(MAX_DEPTH));
        bad(objects(MAX_DEPTH + 1).as_bytes());
    }
}
