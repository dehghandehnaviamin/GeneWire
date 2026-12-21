//! J12: the stdout envelope, byte-identical to Python's
//! `json.dumps(result, sort_keys=True)` (default separators, ASCII escapes).

use std::collections::BTreeMap;
use std::fmt::Write;

#[derive(Clone, Debug, PartialEq)]
pub enum Out {
    Null,
    Bool(bool),
    Int(i128),
    Str(String),
    /// Keys are serialized in sorted order, as `sort_keys=True` does (code
    /// point order equals UTF-8 byte order).
    Object(BTreeMap<String, Out>),
}

impl Out {
    pub fn object<const N: usize>(members: [(&str, Out); N]) -> Out {
        Out::Object(
            members
                .into_iter()
                .map(|(k, v)| (k.to_string(), v))
                .collect(),
        )
    }

    pub fn text(value: &str) -> Out {
        Out::Str(value.to_string())
    }

    pub fn optional_text(value: Option<&str>) -> Out {
        value.map_or(Out::Null, Out::text)
    }

    pub fn insert(&mut self, key: &str, value: Out) {
        if let Out::Object(members) = self {
            members.insert(key.to_string(), value);
        }
    }

    pub fn get(&self, key: &str) -> Option<&Out> {
        match self {
            Out::Object(members) => members.get(key),
            _ => None,
        }
    }
}

fn string(out: &mut String, value: &str) {
    out.push('"');
    for c in value.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            ' '..='~' => out.push(c),
            _ => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    let _ = write!(out, "\\u{unit:04x}");
                }
            }
        }
    }
    out.push('"');
}

fn value(out: &mut String, item: &Out) {
    match item {
        Out::Null => out.push_str("null"),
        Out::Bool(true) => out.push_str("true"),
        Out::Bool(false) => out.push_str("false"),
        Out::Int(n) => {
            let _ = write!(out, "{n}");
        }
        Out::Str(text) => string(out, text),
        Out::Object(members) => {
            out.push('{');
            for (index, (key, member)) in members.iter().enumerate() {
                if index > 0 {
                    out.push_str(", ");
                }
                string(out, key);
                out.push_str(": ");
                value(out, member);
            }
            out.push('}');
        }
    }
}

/// One line: the serialized value and a newline.
pub fn dumps(item: &Out) -> String {
    let mut out = String::new();
    value(&mut out, item);
    out.push('\n');
    out
}

/// `{"operation", "ok": false, "error"}`.
pub fn failure(operation: &str, error: &str) -> Out {
    Out::object([
        ("operation", Out::text(operation)),
        ("ok", Out::Bool(false)),
        ("error", Out::text(error)),
    ])
}

/// `InvalidConfig` with its `field`.
pub fn invalid(operation: &str, field: &str) -> Out {
    let mut out = failure(operation, "InvalidConfig");
    out.insert("field", Out::text(field));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_python_json_dumps_sort_keys() {
        let item = Out::object([
            ("operation", Out::text("fetch")),
            ("ok", Out::Bool(false)),
            ("b", Out::object([("z", Out::Null), ("a", Out::Int(-7))])),
            ("text", Out::text("q\"\\\n\t\u{1}\u{7f}\u{e9}\u{1F600}/")),
        ]);
        assert_eq!(
            dumps(&item),
            "{\"b\": {\"a\": -7, \"z\": null}, \"ok\": false, \"operation\": \"fetch\", \
             \"text\": \"q\\\"\\\\\\n\\t\\u0001\\u007f\\u00e9\\ud83d\\ude00/\"}\n"
        );
        assert_eq!(dumps(&Out::object([])), "{}\n");
        assert_eq!(
            dumps(&invalid("arguments", "arguments")),
            "{\"error\": \"InvalidConfig\", \"field\": \"arguments\", \"ok\": false, \"operation\": \"arguments\"}\n"
        );
    }
}
