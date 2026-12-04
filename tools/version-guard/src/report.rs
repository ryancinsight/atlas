//! Report rendering for the manifest-version guard findings.
//!
//! Two formats:
//! - [`Format::Human`] — one finding per line, classified by direction; the
//!   exit-code-bearing binary prints this to stdout. A trailing summary is
//!   emitted when findings are non-empty.
//! - [`Format::Json`] — a JSON object `{"defect_count": N, "findings": [...]}`.
//!
//! The JSON serde surface mirrors `tools/gitlink-coherence/src/report.rs`:
//! findings serialize as a typed object so a future CI consumer can consume
//! the report programmatically.

use std::io::{self, Write};

use crate::classify::{Direction, IntentDeclaration};
use crate::scan::{Finding, has_defect};
use serde::{Serialize, Serializer};

/// Output format for the report: human- or machine-readable JSON.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Format {
    /// Human-readable, one finding per line.
    Human,
    /// Machine-readable JSON.
    Json,
}

impl Format {
    /// Parse a `--format` argument value. Returns `None` for an
    /// unrecognised value so the caller can emit a typed error.
    #[must_use]
    pub fn from_str_value(value: &str) -> Option<Self> {
        match value {
            "human" => Some(Self::Human),
            "json" => Some(Self::Json),
            _ => None,
        }
    }
}

/// Serializable view of a single finding, used by the JSON formatter.
#[derive(Debug, Serialize)]
struct FindingView<'a> {
    path: &'a str,
    line_no: u32,
    direction: &'static str,
    intent: &'static str,
    message: &'a str,
}

struct FindingsView<'a>(&'a [Finding]);

impl Serialize for FindingsView<'_> {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.collect_seq(self.0.iter().map(|finding| FindingView {
            path: &finding.path,
            line_no: finding.line_no,
            direction: direction_str(finding.direction),
            intent: intent_str(finding.intent),
            message: &finding.message,
        }))
    }
}

const JSON_ERROR: &str = r#"{"error": "serialization failed"}"#;

/// A rendered-ready report.
#[derive(Debug)]
pub struct Report<'a> {
    findings: &'a [Finding],
    intent: IntentDeclaration,
}

impl<'a> Report<'a> {
    /// Construct a report view over a borrowed findings slice.
    #[must_use]
    pub const fn new(findings: &'a [Finding], intent: IntentDeclaration) -> Self {
        Self { findings, intent }
    }

    /// Render the report in the given format.
    #[must_use]
    pub fn render(&self, format: Format) -> String {
        render_to_string(|out| self.write_to(format, out), JSON_ERROR)
    }

    /// Write the report in the given format without building an output string.
    ///
    /// The caller manages buffering and flushing the writer.
    ///
    /// # Errors
    ///
    /// Returns an error if writing the report fails.
    pub fn write_to<W: Write>(&self, format: Format, out: W) -> io::Result<()> {
        match format {
            Format::Human => self.write_human(out),
            Format::Json => self.write_json(out),
        }
    }

    fn write_human(&self, mut out: impl Write) -> io::Result<()> {
        if self.findings.is_empty() {
            out.write_all(b"version-guard: no version-bearing lines touched\n")?;
        } else {
            for finding in self.findings {
                out.write_all(finding.message.as_bytes())?;
                out.write_all(b"\n")?;
            }
        }
        if has_defect(self.findings, self.intent) {
            out.write_all(b"version-guard: DEFECT\n")
        } else {
            out.write_all(b"version-guard: clean\n")
        }
    }

    fn write_json(&self, out: impl Write) -> io::Result<()> {
        #[derive(Serialize)]
        struct ReportView<'a> {
            defect_count: usize,
            findings: FindingsView<'a>,
        }

        let finding_defects = self
            .findings
            .iter()
            .filter(|finding| {
                finding.direction == Direction::Backward
                    || (finding.direction == Direction::Forward
                        && self.intent == IntentDeclaration::Undeclared)
            })
            .count();
        let defect_count = if has_defect(self.findings, self.intent) {
            finding_defects.max(1)
        } else {
            0
        };
        let view = ReportView {
            defect_count,
            findings: FindingsView(self.findings),
        };
        serde_json::to_writer(out, &view).map_err(Into::into)
    }
}

pub(crate) fn render_to_string(
    write: impl FnOnce(&mut Vec<u8>) -> io::Result<()>,
    fallback: &str,
) -> String {
    let mut out = Vec::new();
    write(&mut out)
        .ok()
        .and_then(|()| String::from_utf8(out).ok())
        .unwrap_or_else(|| fallback.to_owned())
}

/// Render the report in the given format. Library entry point for callers
/// that hold a findings slice directly (no `Report` indirection).
#[must_use]
pub fn render(findings: &[Finding], intent: IntentDeclaration, format: Format) -> String {
    Report::new(findings, intent).render(format)
}

fn direction_str(direction: Direction) -> &'static str {
    match direction {
        Direction::Identical => "identical",
        Direction::Forward => "forward",
        Direction::Backward => "backward",
    }
}

fn intent_str(intent: IntentDeclaration) -> &'static str {
    match intent {
        IntentDeclaration::Declared => "declared",
        IntentDeclaration::Undeclared => "undeclared",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::classify::{Direction, IntentDeclaration};
    use crate::parse::LineKind;
    use crate::scan::Finding;

    fn sample_finding(direction: Direction, intent: IntentDeclaration) -> Finding {
        Finding {
            path: "Cargo.toml".to_string(),
            line_no: 5,
            kind: LineKind::Version,
            direction,
            intent,
            message: format!(
                "Cargo.toml:5 version \"0.5.0\" -> \"0.4.1\" ({})",
                match direction {
                    Direction::Backward => "BACKWARD",
                    Direction::Forward => "forward (UNDECLARED)",
                    Direction::Identical => "identical",
                }
            ),
        }
    }

    #[test]
    fn empty_findings_human_format_reports_clean_without_intent() {
        let r = render(&[], IntentDeclaration::Undeclared, Format::Human);
        assert!(r.contains("no version-bearing lines"));
    }

    #[test]
    fn declared_intent_empty_findings_human_format_reports_defect() {
        let r = render(&[], IntentDeclaration::Declared, Format::Human);
        assert!(r.contains("no version-bearing lines"));
        assert!(r.contains("DEFECT"));
    }

    #[test]
    fn backward_finding_human_format_reports_defect() {
        let f = sample_finding(Direction::Backward, IntentDeclaration::Undeclared);
        let r = render(&[f], IntentDeclaration::Undeclared, Format::Human);
        assert!(r.contains("BACKWARD"));
        assert!(r.contains("DEFECT"));
    }

    #[test]
    fn identical_finding_human_format_reports_clean() {
        let f = sample_finding(Direction::Identical, IntentDeclaration::Undeclared);
        let r = render(&[f], IntentDeclaration::Undeclared, Format::Human);
        assert!(r.contains("identical"));
        assert!(r.contains("clean"));
        assert!(!r.contains("DEFECT"));
    }

    #[test]
    fn json_format_emits_valid_json() {
        let f = sample_finding(Direction::Backward, IntentDeclaration::Undeclared);
        let r = render(&[f], IntentDeclaration::Undeclared, Format::Json);
        let parsed: serde_json::Value = serde_json::from_str(&r).expect("valid JSON");
        assert_eq!(parsed["defect_count"], 1);
        assert_eq!(parsed["findings"][0]["direction"], "backward");
    }

    #[test]
    fn json_format_reports_missing_declared_movement() {
        let r = render(&[], IntentDeclaration::Declared, Format::Json);
        let parsed: serde_json::Value = serde_json::from_str(&r).expect("valid JSON");
        assert_eq!(parsed["defect_count"], 1);
        assert!(parsed["findings"].as_array().is_some_and(Vec::is_empty));
    }

    #[test]
    fn streaming_reports_preserve_output_and_propagate_write_errors() {
        struct ClosedWriter;
        impl Write for ClosedWriter {
            fn write(&mut self, _: &[u8]) -> io::Result<usize> {
                Err(io::Error::from(io::ErrorKind::BrokenPipe))
            }

            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }

        let findings = [
            sample_finding(Direction::Backward, IntentDeclaration::Undeclared),
            sample_finding(Direction::Identical, IntentDeclaration::Undeclared),
        ];
        let report = Report::new(&findings, IntentDeclaration::Undeclared);
        for format in [Format::Human, Format::Json] {
            let mut output = Vec::new();
            report.write_to(format, &mut output).expect("report output");
            assert_eq!(output, report.render(format).as_bytes());

            let error = report
                .write_to(format, ClosedWriter)
                .expect_err("writer error");
            assert_eq!(error.kind(), io::ErrorKind::BrokenPipe);
        }
    }

    #[test]
    fn format_from_str_recognises_human_and_json() {
        assert_eq!(Format::from_str_value("human"), Some(Format::Human));
        assert_eq!(Format::from_str_value("json"), Some(Format::Json));
        assert_eq!(Format::from_str_value("yaml"), None);
    }
}
