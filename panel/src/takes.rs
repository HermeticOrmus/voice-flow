//! The take list: every line of history.jsonl, newest first. A take carries the text that landed
//! and what whisper heard (both only with VOICE_FLOW_LOG_TEXT=1), or why it was dropped.

use serde_json::Value;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Take {
    /// `date --iso-8601=seconds`
    pub ts: String,
    /// typed, pasted, clipboard, dropped, phone (or the method as written)
    pub outcome: String,
    pub words: u64,
    pub dropped: String,
    pub text: String,
    pub raw: String,
}

impl Take {
    /// "2026-12-04" and "09:15" from the timestamp.
    pub fn day(&self) -> &str {
        self.ts.get(..10).unwrap_or("")
    }
    pub fn time(&self) -> &str {
        self.ts.get(11..16).unwrap_or("")
    }

    /// Every word of the search, in any order, in the text, what was heard, or the drop reason.
    pub fn matches(&self, query: &str) -> bool {
        let hay = format!("{} {} {}", self.text, self.raw, self.dropped).to_lowercase();
        query
            .to_lowercase()
            .split_whitespace()
            .all(|w| hay.contains(w))
    }
}

/// Why a take was dropped, in plain words. The engine writes "junk -1.9", "empty", "silent", ...
pub fn plain_reason(dropped: &str) -> String {
    match dropped.split_whitespace().next().unwrap_or("") {
        "junk" => "it did not sound like clear speech".into(),
        "empty" => "no words were heard".into(),
        "silent" => "the microphone was silent".into(),
        "hallucination" => "only a phrase that silence gives".into(),
        _ => dropped.into(),
    }
}

/// The sentences of a take, for a copy of one of them. A sentence ends at . ! ? or … before a
/// space, unless a small letter follows ("e.g. this") or a title comes before ("Dr. Vega"), and
/// at a line break.
pub fn sentences(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut chars = text.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        let end = i + c.len_utf8();
        let stop = match c {
            '\n' => true,
            '.' | '!' | '?' | '…' => {
                let word = text[start..i].rsplit(char::is_whitespace).next();
                chars.peek().is_some_and(|(_, n)| n.is_whitespace())
                    && !matches!(
                        word,
                        Some("Dr" | "Dra" | "Mr" | "Mrs" | "Ms" | "Sr" | "Sra")
                    )
                    && !text[end..]
                        .trim_start()
                        .starts_with(|n: char| n.is_lowercase())
            }
            _ => false,
        };
        if stop {
            out.push(text[start..end].trim());
            start = end;
        }
    }
    out.push(text[start..].trim());
    out.retain(|s| !s.is_empty());
    out
}

fn outcome(v: &Value) -> String {
    if v["dropped"].as_str().is_some_and(|d| !d.is_empty()) {
        return "dropped".into();
    }
    if matches!(&v["diverted"], Value::Bool(true)) || v["diverted"].as_u64() == Some(1) {
        return "clipboard".into();
    }
    match v["method"].as_str().unwrap_or("") {
        "type" => "typed".into(),
        "paste" => "pasted".into(),
        "clipboard-divert" => "clipboard".into(),
        "api" => "phone".into(),
        "" => "take".into(),
        other => other.into(),
    }
}

/// The words of the newest take that landed (newest first in `all`): a dropped take's heard
/// words, often a hallucinated "thank you", are not a dictation. None when that take kept counts
/// only: older words would be the wrong ones (the caller takes last-paste.txt).
pub fn last_landed(all: &[Take]) -> Option<&str> {
    all.iter()
        .find(|t| t.outcome != "dropped")
        .map(|t| t.text.as_str())
        .filter(|t| !t.is_empty())
}

/// Every take of the log, newest first. A line that is not a JSON object is skipped.
pub fn parse(history: &str) -> Vec<Take> {
    let s = |v: &Value, k: &str| v[k].as_str().unwrap_or("").to_string();
    let mut out: Vec<Take> = history
        .lines()
        .filter_map(|line| serde_json::from_str::<Value>(line).ok())
        .filter(Value::is_object)
        .map(|v| Take {
            ts: s(&v, "ts"),
            outcome: outcome(&v),
            words: v["words"].as_u64().unwrap_or(0),
            dropped: s(&v, "dropped"),
            text: s(&v, "text"),
            raw: s(&v, "raw"),
        })
        .collect();
    out.reverse();
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const LOG: &str = r#"{"ts":"2026-12-01T09:00:00-05:00","words":3,"method":"paste","diverted":0,"text":"deploy the gateway"}
{"ts":"2026-12-02T10:00:00-05:00","words":4,"method":"clipboard-divert","diverted":1,"text":"the words that missed","raw":"um the words that missed"}
not json
[1,2]
{"ts":"2026-12-03T11:00:00-05:00","words":0,"method":"dropped","diverted":0,"dropped":"junk -5.9","raw":"what the room said"}
{"ts":"2026-12-04T12:00:00-05:00","words":2,"method":"api","diverted":false,"dropped":"","text":"from the phone"}
"#;

    #[test]
    fn a_take_splits_into_its_sentences() {
        assert_eq!(
            sentences("Water the plants. Is it hot? Yes!  Then stop."),
            ["Water the plants.", "Is it hot?", "Yes!", "Then stop."]
        );
        assert_eq!(
            sentences("One line\n- two\n\n- three"),
            ["One line", "- two", "- three"]
        );
    }

    #[test]
    fn a_dot_inside_a_sentence_does_not_split_it() {
        for whole in [
            "Open main.rs now",
            "Use a tool, e.g. this one",
            "Version 1.2 is out",
            "Ask Dr. Vega today",
            "¿Qué es esto?",
        ] {
            assert_eq!(sentences(whole), [whole]);
        }
        assert!(sentences("  ").is_empty());
    }

    #[test]
    fn a_drop_reason_is_plain_and_an_unknown_one_stays() {
        assert!(!plain_reason("junk -1.93").contains("-1.93"));
        assert_ne!(plain_reason("silent"), "silent");
        assert_eq!(plain_reason("tempfile"), "tempfile");
    }

    #[test]
    fn newest_first_with_the_outcome() {
        let t = parse(LOG);
        let got: Vec<&str> = t.iter().map(|x| x.outcome.as_str()).collect();
        assert_eq!(got, ["phone", "dropped", "clipboard", "pasted"]);
        assert_eq!((t[0].day(), t[0].time()), ("2026-12-04", "12:00"));
    }

    #[test]
    fn a_dropped_take_keeps_its_reason_and_what_was_heard() {
        let t = parse(LOG);
        assert_eq!(t[1].dropped, "junk -5.9");
        assert_eq!(
            (t[1].text.as_str(), t[1].raw.as_str()),
            ("", "what the room said")
        );
    }

    #[test]
    fn the_last_landed_words_skip_a_dropped_take() {
        let t = parse(
            r#"{"ts":"2026-12-04T09:00:00-06:00","method":"type","text":"the real words"}
{"ts":"2026-12-04T09:01:00-06:00","method":"dropped","dropped":"hallucination","raw":"thank you"}"#,
        );
        assert_eq!(last_landed(&t), Some("the real words"));
        assert_eq!(last_landed(&t[..1]), None);
    }

    #[test]
    fn the_last_landed_words_are_never_older_than_the_last_take() {
        // The text switch went off: the newest take has counts only, and an old take's words
        // would be the wrong ones to copy (the caller falls back to last-paste.txt).
        let t = parse(
            r#"{"ts":"2026-12-01T09:00:00-06:00","method":"type","text":"days old words"}
{"ts":"2026-12-04T09:01:00-06:00","method":"paste","words":7}"#,
        );
        assert_eq!(last_landed(&t), None);
    }

    #[test]
    fn a_search_needs_every_word_and_reads_the_heard_words() {
        let t = parse(LOG);
        let hits = |q: &str| t.iter().filter(|x| x.matches(q)).count();
        assert_eq!(hits("ROOM"), 1);
        assert_eq!(hits("missed words"), 1);
        assert_eq!(hits("junk"), 1);
        assert_eq!(hits("nothing like this"), 0);
        assert_eq!(hits(""), 4);
    }
}
