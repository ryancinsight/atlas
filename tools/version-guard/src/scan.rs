//! End-to-end scan of a `*.toml` unified diff into findings.
//!
//! [`scan_diff`] is the library entry point invoked by the binary and by any
//! future meta-level sweep wiring. It accepts the raw diff text and the
//! commit message of the change, splits it on `diff --git` headers, tracks
//! the hunk line numbers, and pairs `+`/`-` `version =` lines for each
//! file by **ordered position** within the file (the `i`-th removal
//! matches the `i`-th addition; see [`scan_diff`] for the rationale).
//! Each pair is classified as [`Direction::Identical`] /
//! [`Direction::Forward`] / [`Direction::Backward`], and the commit
//! message is checked for declared intent per
//! [`crate::classify::classify_intent`].

use std::collections::HashMap;

use crate::classify::{Direction, IntentDeclaration, classify_intent, classify_pair};
use crate::parse::{DiffSide, LineKind, parse_diff_version};

/// One direction-classified finding produced by [`scan_diff`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Finding {
    /// Path of the `*.toml` file owning the version line.
    pub path: String,
    /// 1-based line number of the line in the post-image file.
    pub line_no: u32,
    /// Kind of version line (currently always [`LineKind::Version`]).
    pub kind: LineKind,
    /// Direction of the version movement between the pre-image and
    /// post-image of the file at `(path, line_no)`.
    pub direction: Direction,
    /// Whether the commit message declared release/bump intent.
    pub intent: IntentDeclaration,
    /// Human-readable summary of the finding, suitable for the default
    /// human-format report.
    pub message: String,
}

/// Scan a `*.toml` unified diff and its commit message into a list of
/// classified findings.
///
/// `diff_text` is the raw text of `git diff <range> -- '*.toml'` (or the
/// equivalent manually-produced diff). `commit_msg` is the body of the
/// commit under audit; intent is classified once per call, not once per
/// finding, since the declaration surface is per-commit not per-line.
///
/// Returns the list of findings, possibly empty. An empty list means the
/// diff contained no recognised version-bearing lines (i.e. no `version =`
/// lines were touched at all); the binary's exit code decides whether the
/// change is clean in that case.
///
/// # Pairing semantics
///
/// In a unified diff, removal lines and addition lines are typically
/// blocked together for a single hunk (`-`s first, then `+`s), not
/// interleaved. The standard post-image line counter advances only on
/// `+` and context lines, which makes the post-image coordinate of every
/// removal in a block identical. Rather than try to disambiguate that
/// collision at the coordinate level, we pair by **ordered position**
/// within the file: the `i`-th removal of a file pairs with the `i`-th
/// addition of the same file. This is the right semantic for unified
/// diffs where the lines are textual siblings.
#[must_use]
pub fn scan_diff(diff_text: &str, commit_msg: &str) -> Vec<Finding> {
    let intent = classify_intent(commit_msg);
    let mut file_indices = HashMap::new();
    let mut files = Vec::new();
    let mut current_file = None;
    let mut post_line: u32 = 0;
    let mut addition_count = 0;

    for line in diff_text.lines() {
        if let Some(rest) = line.strip_prefix("diff --git ") {
            let path = parse_diff_path(rest);
            // Keep first-header order and reuse the same slot if a path recurs.
            current_file = Some(*file_indices.entry(path).or_insert_with(|| {
                let index = files.len();
                files.push(FileVersions {
                    path,
                    edits: Vec::new(),
                });
                index
            }));
            post_line = 0;
            continue;
        }
        if line.starts_with("@@") {
            post_line = parse_hunk_post_start(line).unwrap_or(post_line);
            continue;
        }
        let Some(index) = current_file else {
            continue;
        };
        let file = &mut files[index];
        match parse_diff_version(line) {
            Some((DiffSide::Removed, version)) => file.edits.push(VersionEdit::Removed(version)),
            Some((DiffSide::Added, version)) => {
                file.edits.push(VersionEdit::Added(post_line, version));
                addition_count += 1;
                post_line = post_line.saturating_add(1);
            }
            None if !line.starts_with(['-', '\\']) => post_line = post_line.saturating_add(1),
            None => (),
        }
    }
    drop(file_indices);

    let mut findings = Vec::with_capacity(addition_count);
    for file in files {
        // A removal without a corresponding addition produces no finding.
        // An addition without a removal is an insertion from the zero version.
        let mut removed = file.edits.iter().filter_map(|edit| match *edit {
            VersionEdit::Removed(version) => Some(version),
            VersionEdit::Added(..) => None,
        });
        for edit in &file.edits {
            if let VersionEdit::Added(line_no, new) = *edit {
                let old = removed.next().unwrap_or("0.0.0");
                findings.push(make_finding(file.path, line_no, old, new, intent));
            }
        }
    }
    findings
}

struct FileVersions<'a> {
    path: &'a str,
    edits: Vec<VersionEdit<'a>>,
}

enum VersionEdit<'a> {
    Removed(&'a str),
    Added(u32, &'a str),
}

fn make_finding(
    path: &str,
    line_no: u32,
    old: &str,
    new: &str,
    intent: IntentDeclaration,
) -> Finding {
    let direction = classify_pair(old, new);
    let message = format!(
        "{path}:{line_no} version {old:?} -> {new:?} ({})",
        direction_label(direction, intent),
    );
    Finding {
        path: path.to_owned(),
        line_no,
        kind: LineKind::Version,
        direction,
        intent,
        message,
    }
}

/// Render the short label used in the human-format finding message.
fn direction_label(direction: Direction, intent: IntentDeclaration) -> &'static str {
    match (direction, intent) {
        (Direction::Identical, _) => "identical",
        (Direction::Forward, IntentDeclaration::Declared) => "forward (intent declared)",
        (Direction::Forward, IntentDeclaration::Undeclared) => "forward (UNDECLARED)",
        (Direction::Backward, IntentDeclaration::Declared) => "BACKWARD (declared intent ignored)",
        (Direction::Backward, IntentDeclaration::Undeclared) => "BACKWARD",
    }
}

/// Parse the post-image path out of a `diff --git a/<x> b/<x>` header line.
/// The header line is the remainder after `diff --git `. Returns `b/<x>`
/// with the leading `b/` stripped; on a rename, the `b/` side is the
/// post-image path.
fn parse_diff_path(rest: &str) -> &str {
    // `a/<path> b/<path>` optionally with surrounding quotes on Windows
    // symlinks. Take everything after the last ` b/` (or ` b"` for quoted).
    let rest = rest.trim();
    if let Some(idx) = rest.rfind(" b/") {
        &rest[idx + 3..]
    } else if let Some(idx) = rest.rfind(" b\"") {
        rest[idx + 3..].trim_end_matches('"')
    } else {
        // Fall back to the entire remainder, which is unlikely to be useful
        // but at least keeps the audit running instead of panicking.
        rest
    }
}

/// Parse the post-image start line number from a `@@ -a,b +c,d @@` hunk
/// header. Returns `None` for a malformed header.
fn parse_hunk_post_start(line: &str) -> Option<u32> {
    let plus = line.find('+')?;
    let rest = &line[plus + 1..];
    let end = rest.find(',')?;
    let c_str = rest.get(..end)?;
    c_str.parse::<u32>().ok()
}

/// True when the scan violates the version-intent invariant.
///
/// A backward movement is always a defect. A forward movement requires
/// declared intent. Conversely, a commit that declares release/bump intent
/// must contain at least one forward version movement; an empty or
/// identical-only manifest diff fails closed instead of silently accepting a
/// release that changed no package version.
#[must_use]
pub fn has_defect(findings: &[Finding], intent: IntentDeclaration) -> bool {
    if findings.iter().any(|finding| finding.intent != intent) {
        return true;
    }
    if intent == IntentDeclaration::Declared
        && !findings
            .iter()
            .any(|finding| finding.direction == Direction::Forward)
    {
        return true;
    }

    findings.iter().any(|f| match f.direction {
        Direction::Backward => true,
        Direction::Forward => intent == IntentDeclaration::Undeclared,
        Direction::Identical => false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_diff(body: &str) -> String {
        format!("diff --git a/Cargo.toml b/Cargo.toml\n{body}\n")
    }

    #[test]
    fn forward_with_declared_intent_is_clean() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n-version = \"0.5.0\"\n+version = \"0.6.0\"\n");
        let findings = scan_diff(&diff, "chore(release): Bump workspace");
        assert!(findings.iter().all(|f| f.direction != Direction::Backward));
        assert!(
            findings
                .iter()
                .all(|f| f.direction == Direction::Forward
                    && f.intent == IntentDeclaration::Declared)
        );
        assert!(!has_defect(&findings, IntentDeclaration::Declared));
    }

    #[test]
    fn backward_movement_is_always_defect_regardless_of_intent() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n-version = \"0.5.0\"\n+version = \"0.4.1\"\n");
        let findings = scan_diff(&diff, "chore(release): Bump workspace");
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0].direction, Direction::Backward);
        assert!(has_defect(&findings, IntentDeclaration::Declared));
    }

    #[test]
    fn forward_undeclared_is_defect() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n-version = \"0.5.0\"\n+version = \"0.5.1\"\n");
        let findings = scan_diff(&diff, "fix(cfd-math): Tighten tolerance");
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0].direction, Direction::Forward);
        assert_eq!(findings[0].intent, IntentDeclaration::Undeclared);
        assert!(has_defect(&findings, IntentDeclaration::Undeclared));
    }

    #[test]
    fn identical_reformat_is_not_defect() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n-version = \"0.5.0\"\n+version = \"0.5.0\"\n");
        let findings = scan_diff(&diff, "style: Reformat Cargo.toml");
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0].direction, Direction::Identical);
        assert!(!has_defect(&findings, IntentDeclaration::Undeclared));
    }

    #[test]
    fn three_surface_hermes_87ab265_pattern_is_flagged() {
        // The motivating incident touched the workspace version AND two
        // first-party inline-table dep entries (the per-crate
        // `hermes-simd-intrinsics = { path = "...", version = "0.4.0" }`
        // form, plus the workspace version). All three backward
        // movements must surface, even though the commit message declared
        // none as a release.
        let diff = "\
diff --git a/Cargo.toml b/Cargo.toml
@@ -14,1 +14,1 @@
-version = \"0.5.0\"
+version = \"0.4.1\"
diff --git a/crates/hermes-simd-core/Cargo.toml b/crates/hermes-simd-core/Cargo.toml
@@ -22,1 +22,1 @@
-hermes-simd-intrinsics = { path = \"../hermes-simd-intrinsics\", version = \"0.5.0\" }
+hermes-simd-intrinsics = { path = \"../hermes-simd-intrinsics\", version = \"0.4.0\" }
diff --git a/crates/hermes-simd-types/Cargo.toml b/crates/hermes-simd-types/Cargo.toml
@@ -11,2 +11,2 @@
-hermes-simd-core = { path = \"../hermes-simd-core\", version = \"0.5.0\", default-features = false }
+hermes-simd-core = { path = \"../hermes-simd-core\", version = \"0.4.0\", default-features = false }
";
        let findings = scan_diff(diff, "refactor(hermes): Replace git with path sources");
        assert_eq!(findings.len(), 3);
        for f in &findings {
            assert_eq!(f.direction, Direction::Backward, "{f:?}");
        }
        assert!(has_defect(&findings, IntentDeclaration::Undeclared));
    }

    #[test]
    fn declared_intent_with_no_version_changes_is_defect() {
        let diff = make_diff("@@ -3,1 +3,1 @@\n-name = \"foo\"\n+name = \"bar\"\n");
        let findings = scan_diff(&diff, "chore(release): Bump workspace");
        assert!(findings.is_empty());
        assert!(has_defect(&findings, IntentDeclaration::Declared));
    }

    #[test]
    fn declared_intent_with_only_identical_versions_is_defect() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n-version = \"0.5.0\"\n+version = \"0.5.0\"\n");
        let findings = scan_diff(&diff, "chore(release): Bump workspace");
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0].direction, Direction::Identical);
        assert!(has_defect(&findings, IntentDeclaration::Declared));
    }

    #[test]
    fn non_version_diff_is_empty_without_declared_intent() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n-name = \"foo\"\n+name = \"bar\"\n");
        let findings = scan_diff(&diff, "refactor: Rename package");
        assert!(findings.is_empty());
        assert!(!has_defect(&findings, IntentDeclaration::Undeclared));
    }

    #[test]
    fn addition_with_no_removal_pairs_against_zero_base() {
        let diff = make_diff("@@ -3,1 +4,1 @@\n+version = \"0.1.0\"\n");
        let findings = scan_diff(&diff, "chore(release): Initial release");
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0].direction, Direction::Forward);
        assert_eq!(findings[0].intent, IntentDeclaration::Declared);
        assert!(!has_defect(&findings, IntentDeclaration::Declared));
    }

    #[test]
    fn repeated_paths_pair_across_headers_in_first_header_order() {
        let diff = "\
diff --git a/z.toml b/z.toml
@@ -1,1 +1,1 @@
 name = \"example\"
diff --git a/a.toml b/a.toml
@@ -8,2 +8,1 @@
-version = \"0.2.0\"
-version = \"0.1.0\"
+version = \"0.3.0\"
diff --git a/z.toml b/z.toml
@@ -4,1 +4,0 @@
-version = \"2.0.0-rc.1\"
diff --git a/z.toml b/z.toml
@@ -12,0 +12,2 @@
+version = \"2.0.0+build\"
+version = \"1.0.0\"
";
        let findings = scan_diff(diff, "chore(release): Update packages");
        let summary: Vec<_> = findings
            .iter()
            .map(|finding| (finding.path.as_str(), finding.line_no, finding.direction))
            .collect();
        assert_eq!(
            summary,
            [
                ("z.toml", 12, Direction::Forward),
                ("z.toml", 13, Direction::Forward),
                ("a.toml", 8, Direction::Forward),
            ],
        );
        assert_eq!(
            findings[0].message,
            "z.toml:12 version \"2.0.0-rc.1\" -> \"2.0.0+build\" (forward (intent declared))"
        );
        assert_eq!(
            findings[1].message,
            "z.toml:13 version \"0.0.0\" -> \"1.0.0\" (forward (intent declared))"
        );
    }

    #[test]
    fn rust_version_bump_does_not_misalign_or_create_false_defect() {
        // A diff that both bumps `rust-version` (a distinct Cargo field, not
        // SemVer) and declares a real package-version bump. Before the
        // `find_version_key` anchor, the `rust-version` line was captured as
        // a version line, which both (a) classified as Backward (its "1.95"
        // value is not SemVer) and (b) shifted the ordered-position pairing
        // so the real version bump was mis-paired. The guard must produce
        // exactly one finding — the real forward bump — and no defect.
        let diff = "\
diff --git a/Cargo.toml b/Cargo.toml
@@ -10,2 +10,2 @@
-version = \"0.5.0\"
-rust-version = \"1.94\"
+version = \"0.6.0\"
+rust-version = \"1.95\"
";
        let findings = scan_diff(diff, "chore(release): Bump workspace");
        assert_eq!(findings.len(), 1, "{findings:?}");
        assert_eq!(findings[0].direction, Direction::Forward);
        assert_eq!(findings[0].line_no, 10);
        assert!(!has_defect(&findings, IntentDeclaration::Declared));
    }
}
