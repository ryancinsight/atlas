//! Stack-wide first-party dependency/version coherence checking.
//!
//! The coherence scan deliberately reads checked-in manifests instead of
//! invoking Cargo or contacting a registry. The Atlas meta-repository's
//! `.gitmodules` file defines the allowlist, while package manifests define
//! the current first-party package versions. This keeps the check deterministic
//! and makes those files the single sources of truth.
//!
//! The working-tree view measures the member manifests materialized on disk,
//! including local modifications, even when their remotes have advanced. It
//! reports that movement without substituting remote manifests. The explicit
//! remote view answers what the member default branches publish.

mod audit;
mod git;
mod manifest;
mod member;
mod remote;
/// Cargo-compatible version requirement evaluation.
pub mod requirement;
mod source;
#[cfg(test)]
mod source_tests;
mod staleness;
#[cfg(test)]
#[path = "staleness_tests.rs"]
mod staleness_tests;
mod toml;

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::{self, Write};
use std::path::Path;

use serde::{Deserialize, Serialize};

use crate::error::Error;
use crate::report::{Format, render_to_string};

use audit::{build_registry_index, check_requirements};
use manifest::{package_index, parse_manifest, workspace_index};
use member::{UnreadableDir, collect_manifests, normalize_lexically, registered_members};
use source::ProviderCatalog;
pub use staleness::StaleMember;
use staleness::stale_members;

/// Which state of the stack a coherence scan measures.
///
/// The two answer different questions and neither subsumes the other.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum View {
    /// The manifests as they sit on disk. This is the advance gate: it reports
    /// whether the recorded stack is internally consistent at the revisions
    /// Atlas pins.
    Worktree,
    /// The manifests as published at each member's remote default tip. This is
    /// the scheduled audit: a member resolves a first-party dependency by name
    /// against that dependency's default branch, so this is the state consumers
    /// actually resolve, and the state that broke when a provider bumped
    /// without its consumer sweep.
    Remotes,
}

/// Declaration source of a checked first-party dependency edge.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum DependencySource {
    /// Local filesystem `path = "..."` dependency.
    Path,
    /// Git repository `git = "..."` dependency.
    Git,
    /// Default crates.io registry dependency matching a unique publishable first-party crate.
    Registry,
}

/// Optional controls for [`scan_atlas_with_options`].
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct CoherenceOptions {
    /// When `true`, also check default-registry dependencies matching unique publishable
    /// first-party packages.
    pub include_registry: bool,
}

/// One baselined registry coherence mismatch tracked in the ratchet file.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
pub struct BaselineEntry {
    /// Registered repository containing the consumer manifest.
    pub consumer: String,
    /// Manifest path relative to the Atlas root.
    pub manifest: String,
    /// Dependency key as written by the consumer.
    pub dependency: String,
    /// Resolved first-party package name (`package =` aliases included).
    pub package: String,
    /// Cargo requirement recorded when the baseline entry was captured.
    pub required: String,
}

/// Ratchet baseline suppressing only known first-party registry coherence debt.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoherenceBaseline {
    /// Baselined registry mismatches.
    pub entries: Vec<BaselineEntry>,
}

/// One first-party requirement that does not accept the current package version.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct CoherenceFinding {
    /// Registered repository containing the consumer manifest.
    pub consumer: String,
    /// Manifest path relative to the Atlas root.
    pub manifest: String,
    /// Dependency key as written by the consumer.
    pub dependency: String,
    /// Resolved first-party package name (`package =` aliases included).
    pub package: String,
    /// Cargo requirement copied from the manifest or workspace dependency.
    pub required: String,
    /// Current version found in the allowlisted package index.
    pub actual: String,
    /// How the dependency declares its source.
    pub source: DependencySource,
    /// Short explanation of the mismatch.
    pub reason: String,
}

/// Result of a deterministic stack-coherence scan.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CoherenceReport {
    /// Number of package manifests inspected.
    pub manifest_count: usize,
    /// Number of distinct (registered provider, package name) pairs indexed.
    pub package_count: usize,
    /// Number of first-party requirements carrying a version constraint.
    pub requirement_count: usize,
    /// Version requirement mismatches.
    pub findings: Vec<CoherenceFinding>,
    /// Number of registry findings suppressed by a ratchet baseline.
    pub baselined_count: usize,
    /// Number of baseline entries no longer present in the scan results.
    pub stale_baseline_count: usize,
    /// Members whose working tree is behind the branch it tracks. This is
    /// informational in [`View::Worktree`]: the scan still measures the
    /// member manifests materialized on disk.
    pub stale: Vec<StaleMember>,
    /// Directories the walk could not read, and so did not measure. Empty in
    /// the ordinary case; a non-empty list means some tree went unscanned.
    pub unscanned: Vec<UnreadableDir>,
    /// Members whose remote default tip could not be resolved while measuring
    /// [`View::Remotes`], so their published manifests went unmeasured. Always
    /// empty for [`View::Worktree`], which needs no remote.
    pub unmeasured: Vec<String>,
}

const JSON_ERROR: &str = r#"{"error":"serialization failed"}"#;

impl CoherenceReport {
    /// Render the report using the version guard's human or JSON format.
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

    /// Return whether at least one coherence mismatch exists.
    ///
    /// Stale trees are reported but do not make a defect on their own. A
    /// submodule checkout legitimately sits behind its remote — the gitlink
    /// pins it there — so failing on that alone would fail every run. What
    /// staleness changes is the meaning of a clean result, which the rendered
    /// report says outright rather than leaving to the reader.
    #[must_use]
    pub const fn has_defect(&self) -> bool {
        !self.findings.is_empty()
    }

    fn write_human(&self, mut out: impl Write) -> io::Result<()> {
        writeln!(
            out,
            "version-guard coherence: {} manifests, {} packages, {} first-party requirements",
            self.manifest_count, self.package_count, self.requirement_count
        )?;
        for stale in &self.stale {
            writeln!(
                out,
                "{}: tree is {} commit(s) behind {}; its manifests are not what the stack publishes",
                stale.member, stale.behind, stale.upstream
            )?;
        }
        for skipped in &self.unscanned {
            writeln!(
                out,
                "{}: directory not read ({}); any manifest beneath it went unmeasured",
                skipped.path.display(),
                skipped.reason
            )?;
        }
        for member in &self.unmeasured {
            writeln!(
                out,
                "{member}: no remote default tip could be resolved; its published manifests went unmeasured"
            )?;
        }
        if self.baselined_count > 0 || self.stale_baseline_count > 0 {
            writeln!(
                out,
                "version-guard coherence: {} registry finding(s) baselined, {} stale baseline entr(ies)",
                self.baselined_count, self.stale_baseline_count
            )?;
        }
        if self.findings.is_empty()
            && self.stale.is_empty()
            && self.unscanned.is_empty()
            && self.unmeasured.is_empty()
        {
            out.write_all(b"version-guard coherence: clean\n")
        } else if self.findings.is_empty() {
            writeln!(
                out,
                "version-guard coherence: no mismatch among the trees as checked out; {} of them are behind, {} director(ies) went unread, and {} member(s) were unmeasured, so this is not a verdict about what the stack publishes",
                self.stale.len(),
                self.unscanned.len(),
                self.unmeasured.len()
            )
        } else {
            for finding in &self.findings {
                writeln!(
                    out,
                    "{}: {} requires {} {}, actual {} ({})",
                    finding.manifest,
                    finding.dependency,
                    finding.package,
                    finding.required,
                    finding.actual,
                    finding.reason
                )?;
            }
            out.write_all(b"version-guard coherence: DEFECT\n")
        }
    }

    fn write_json(&self, mut out: impl Write) -> io::Result<()> {
        #[derive(Serialize)]
        struct View<'a> {
            manifest_count: usize,
            package_count: usize,
            requirement_count: usize,
            defect_count: usize,
            baselined_count: usize,
            stale_baseline_count: usize,
            findings: &'a [CoherenceFinding],
            stale: &'a [StaleMember],
            unscanned: &'a [UnreadableDir],
            unmeasured: &'a [String],
        }

        // Serde rejects non-Unicode paths. Preserve the complete error object
        // by checking paths before the serializer emits a report prefix.
        if self
            .unscanned
            .iter()
            .any(|entry| entry.path.to_str().is_none())
        {
            return out.write_all(JSON_ERROR.as_bytes());
        }
        let view = View {
            manifest_count: self.manifest_count,
            package_count: self.package_count,
            requirement_count: self.requirement_count,
            defect_count: self.findings.len(),
            baselined_count: self.baselined_count,
            stale_baseline_count: self.stale_baseline_count,
            findings: &self.findings,
            stale: &self.stale,
            unscanned: &self.unscanned,
            unmeasured: &self.unmeasured,
        };
        serde_json::to_writer(out, &view).map_err(Into::into)
    }
}

/// Apply a registry ratchet baseline to a [`CoherenceReport`].
///
/// Only [`DependencySource::Registry`] findings matching an exact entry key
/// `(consumer, manifest, dependency, package, required)` are suppressed.
/// [`DependencySource::Path`] and [`DependencySource::Git`] findings always
/// remain defects. Entries that no longer match any finding are counted in
/// `report.stale_baseline_count`.
pub fn apply_baseline(report: &mut CoherenceReport, baseline: &CoherenceBaseline) {
    let known: BTreeMap<(&str, &str, &str, &str, &str), usize> = baseline
        .entries
        .iter()
        .enumerate()
        .map(|(index, entry)| {
            (
                (
                    entry.consumer.as_str(),
                    entry.manifest.as_str(),
                    entry.dependency.as_str(),
                    entry.package.as_str(),
                    entry.required.as_str(),
                ),
                index,
            )
        })
        .collect();
    let mut matched: BTreeSet<usize> = BTreeSet::new();
    let mut kept = Vec::with_capacity(report.findings.len());
    let mut baselined = 0usize;
    for finding in std::mem::take(&mut report.findings) {
        let hit = (finding.source == DependencySource::Registry)
            .then(|| {
                let key = (
                    finding.consumer.as_str(),
                    finding.manifest.as_str(),
                    finding.dependency.as_str(),
                    finding.package.as_str(),
                    finding.required.as_str(),
                );
                known.get(&key).copied()
            })
            .flatten();
        if let Some(index) = hit {
            matched.insert(index);
            baselined += 1;
        } else {
            kept.push(finding);
        }
    }
    report.findings = kept;
    report.baselined_count = baselined;
    report.stale_baseline_count = known.len().saturating_sub(matched.len());
}

/// Scan first-party manifests under registered Atlas members and report every
/// requirement the current stack does not satisfy.
///
/// Equivalent to calling [`scan_atlas_with_options`] with
/// [`CoherenceOptions::default()`].
///
/// # Errors
///
/// Returns [`Error::Manifest`] when the member index, a member directory, or a
/// checked-in manifest cannot be read. [`Error::Git`] reports failed Git tree
/// or blob commands when scanning [`View::Remotes`].
pub fn scan_atlas(atlas_root: &Path, view: View) -> Result<CoherenceReport, Error> {
    scan_atlas_with_options(atlas_root, view, CoherenceOptions::default())
}

/// Scan first-party manifests under registered Atlas members with explicit options.
///
/// When `options.include_registry` is `true`, default-registry dependencies
/// matching a unique publishable first-party package are checked alongside
/// `path` and `git` dependencies.
///
/// # Errors
///
/// Returns [`Error::Manifest`] when the member index, a member directory, or a
/// checked-in manifest cannot be read. [`Error::Git`] reports failed Git tree
/// or blob commands when scanning [`View::Remotes`].
pub fn scan_atlas_with_options(
    atlas_root: &Path,
    view: View,
    options: CoherenceOptions,
) -> Result<CoherenceReport, Error> {
    let members = registered_members(atlas_root)?;
    let mut unscanned: Vec<UnreadableDir> = Vec::new();
    let mut unmeasured: Vec<String> = Vec::new();
    let mut stale: Vec<StaleMember> = Vec::new();
    let parsed = match view {
        View::Worktree => {
            let mut manifests = Vec::new();
            for member in &members {
                let root_manifest = member.path.join("Cargo.toml");
                if !root_manifest.is_file() {
                    return Err(Error::Manifest {
                        path: root_manifest.display().to_string(),
                        message: String::from("registered member has no Cargo.toml"),
                    });
                }
                collect_manifests(&member.path, &mut manifests, &mut unscanned)?;
            }
            manifests.sort_unstable();
            let paths: Vec<&Path> = members.iter().map(|member| member.path.as_path()).collect();
            stale = stale_members(atlas_root, &paths)?;
            manifests
                .iter()
                .map(|path| parse_manifest(path, atlas_root))
                .collect::<Result<Vec<_>, _>>()?
        }
        View::Remotes => {
            let mut manifests = Vec::new();
            for member in &members {
                match remote::default_tip(&member.path)? {
                    Some(commit) => {
                        remote::read_manifests(&member.path, &commit, atlas_root, &mut manifests)?;
                    }
                    // An unavailable remote is reported separately from a
                    // selected commit whose manifests cannot be read.
                    None => unmeasured.push(display_member(atlas_root, &member.path)),
                }
            }
            manifests
        }
    };
    let catalog = ProviderCatalog::new(&members);
    // Package declarations belong to their registered paths in either view.
    // Worktree dependency paths additionally follow filesystem aliases.
    let lexical = catalog.roots(|path| Some(normalize_lexically(path)));
    let workspaces = workspace_index(&parsed);
    let packages = package_index(&parsed, &workspaces, &lexical)?;
    let registry_index = if options.include_registry {
        Some(build_registry_index(&parsed, &workspaces, &lexical)?)
    } else {
        None
    };
    let (requirement_count, findings) = match view {
        View::Worktree => {
            let canonical = catalog.roots(|path| fs::canonicalize(path).ok());
            check_requirements(
                &parsed,
                &packages,
                &workspaces,
                &catalog,
                &canonical,
                registry_index.as_ref(),
                options,
            )?
        }
        View::Remotes => check_requirements(
            &parsed,
            &packages,
            &workspaces,
            &catalog,
            &lexical,
            registry_index.as_ref(),
            options,
        )?,
    };

    Ok(CoherenceReport {
        manifest_count: parsed.len(),
        package_count: packages.values().map(BTreeMap::len).sum(),
        requirement_count,
        findings,
        baselined_count: 0,
        stale_baseline_count: 0,
        stale,
        unscanned,
        unmeasured,
    })
}

/// A member path as the report names it: relative to the Atlas root, with
/// forward slashes, matching [`StaleMember::member`].
fn display_member(atlas_root: &Path, path: &Path) -> String {
    path.strip_prefix(atlas_root)
        .unwrap_or(path)
        .display()
        .to_string()
        .replace('\\', "/")
}

#[cfg(test)]
mod tests;
