//! Borrow ordinary lines and recognize structural delimiters outside quotes.

use std::borrow::Cow;

pub(super) fn logical_lines(text: &str) -> impl Iterator<Item = Cow<'_, str>> {
    let mut lines = text.lines();
    std::iter::from_fn(move || {
        let mut pending = String::new();
        let mut depth = 0_usize;
        for raw in lines.by_ref() {
            let (line, opens, closes) = physical_line(raw);
            let line = line.trim();
            depth = (depth + opens).saturating_sub(closes);
            if pending.is_empty() && depth == 0 {
                if !line.is_empty() {
                    return Some(Cow::Borrowed(line));
                }
                continue;
            }
            if !pending.is_empty() {
                pending.push(' ');
            }
            pending.push_str(line);
            if depth == 0 {
                return Some(Cow::Owned(pending));
            }
        }
        (!pending.is_empty()).then_some(Cow::Owned(pending))
    })
}

#[derive(Default)]
struct Quotes {
    delimiter: Option<char>,
    escaped: bool,
}

impl Quotes {
    fn outside(&mut self, ch: char) -> bool {
        if let Some(quote) = self.delimiter {
            if self.escaped {
                self.escaped = false;
            } else if ch == quote {
                self.delimiter = None;
            } else if ch == '\\' && quote == '"' {
                self.escaped = true;
            }
            false
        } else if matches!(ch, '"' | '\'') {
            self.delimiter = Some(ch);
            false
        } else {
            true
        }
    }
}

fn physical_line(line: &str) -> (&str, usize, usize) {
    let mut quotes = Quotes::default();
    let (mut opens, mut closes) = (0, 0);
    for (index, ch) in line.char_indices() {
        if !quotes.outside(ch) {
            continue;
        }
        match ch {
            '#' => return (&line[..index], opens, closes),
            '{' => opens += 1,
            '}' => closes += 1,
            _ => {}
        }
    }
    (line, opens, closes)
}

pub(super) fn inline_fields(value: &str) -> impl Iterator<Item = (&str, &str)> {
    let mut quotes = Quotes::default();
    let mut depth = 0_usize;
    value
        .split(move |ch| {
            if !quotes.outside(ch) {
                return false;
            }
            match ch {
                '[' | '{' => depth += 1,
                ']' | '}' => depth = depth.saturating_sub(1),
                ',' if depth == 0 => return true,
                _ => {}
            }
            false
        })
        .filter_map(|part| part.split_once('='))
        .map(|(key, value)| (key.trim(), value.trim()))
}
