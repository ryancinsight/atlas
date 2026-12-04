//! Per-repo probe and gitlink defect categorization.
//!
//! The auditor runs a short, read-only git query sequence against each
//! checked-out submodule to classify its gitlink coherence. The probe is
//! silent on the network: it never invokes `git fetch`, never mutates the
//! member-repo working tree, and reads only through `--git-dir` plumbing. A
//! caller that wants fresh `origin/main` state is responsible for fetching
//! member origins before invoking the auditor.
//!
//! See [`audit`] for the per-atlas-root entry point and [`DefectClass`] for
//! the categorization scheme that mirrors the recovery-action matrix in
//! `ATLAS-GITLINK-COHERENCE-DEFECT-1`.

use std::path::Path;
use std::process::{Command, Output};

use serde::Serialize;

use crate::error::Error;
use crate::gitmodules::{GitmodulesTable, Submodule};

mod tree;

fn git_output<'a>(
    git_dir: &Path,
    args: impl IntoIterator<Item = &'a str>,
    context: &'static str,
) -> Result<Output, Error> {
    let mut command = Command::new("git");
    command.arg("--git-dir");
    // On Windows Git requires forward slashes to resolve relative paths in
    // submodules' gitdir indirection files.
    #[cfg(windows)]
    command.arg(git_dir.to_string_lossy().replace('\\', "/"));
    #[cfg(not(windows))]
    command.arg(git_dir);
    command
        .args(args)
        .output()
        .map_err(|source| Error::git_invocation(context, "", source))
}

/// The classification assigned to a single submodule probe.
///
/// Mirrors the recovery-action matrix documented in
/// `ATLAS-GITLINK-COHERENCE-DEFECT-1` (Categories A/B/C) plus the two
/// non-defect outcomes (`Clean`, `StaleAdvanceable`) and the operational
/// `ExecutableUnavailable` escape-hatch used when the local git binary is
/// missing entirely.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DefectClass {
    /// The pinned SHA is ancestral to the member's `origin/main`. There is no
    /// coherence defect.
    Clean,
    /// The pinned SHA is ancestral to `origin/main` AND `origin/main` has
    /// commits beyond the pin. This is the canonical "gitlink is stale,
    /// coordinator can safely advance to the newer origin/main head"
    /// condition, not a defect. The auditor reports it so the coordinator
    /// can decide whether to bump the gitlink.
    StaleAdvanceable,
    /// The submodule is registered in `.gitmodules` but no gitlink is
    /// recorded for its path yet — a promotion mid-flight (the registration
    /// entry landed before the submodule was added). There is no pinned
    /// revision to probe and nothing references a pin that does not exist
    /// yet, so this is informational, not a defect: the probe carries an
    /// empty pin and the audit continues with every other member instead
    /// of aborting the whole run.
    Unlinked,
    /// The member has no `origin/main` ref at all (Category B-side: the
    /// remote diverged or has never published `main`). Any pinned SHA is
    /// unanchored w.r.t. the canonical contract.
    NoOriginMainOnRemote,
    /// Category A — the pin IS reachable from the member's local `main` but
    /// is NOT reachable from `origin/main`. Peer's local main is ahead of
    /// its pushed `main`. Recovery: peer `git push origin main`.
    CategoryA,
    /// Category B — the pin IS reachable from a remote ref other than
    /// `origin/main` (e.g. a feature branch on the remote) and NOT from
    /// `origin/main`. Recovery: peer rebase/merge the PR branch onto
    /// `origin/main`.
    CategoryB,
    /// Category C — the pin IS reachable from a local branch but from no
    /// remote ref at all. Recovery: peer push branch + open PR + merge to
    /// `origin/main`.
    CategoryC,
    /// The pin exists in the atlas-meta tree but cannot be resolved by the
    /// member-repo's object database — both the local checkouts and the
    /// remote ref scan failed. This typically means the pin was authored
    /// against a non-fast-forward chain and the object was never published
    /// anywhere. The peer must republish the underlying commit.
    Unreachable,
    /// The pin is not a commit object in the member's object database at
    /// all — not on any branch, not unreachable-but-present, simply absent.
    /// The canonical cause is a SHA taken from the wrong repository (a shell
    /// whose working directory persisted in a sibling member between
    /// commands). Before this class existed, the ancestry query failed with
    /// exit 128 and the audit aborted as an invocation error, which the
    /// pre-push hook then declined to block on — the one pin class that
    /// exists nowhere in the member was the one that got through.
    NotAnObject,
    /// The configured git binary could not be invoked. The auditor reports
    /// `Group::executable_unavailable` once and exits with code 2 via
    /// [`Error`]; this variant is here so callers that batch-probe can flag
    /// individual probe failures.
    ExecutableUnavailable,
}

/// Coherent probe outcome for a single submodule: carries the entity plus
/// the resolved SHAs for diagnostic reporting.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RepoProbe {
    /// The submodule entry the probe was run against.
    pub submodule: Submodule,
    /// The pinned SHA read from the atlas-meta tree for this submodule.
    pub pin: String,
    /// The member's `origin/main` HEAD SHA, or [`None`] when the member has
    /// no `origin/main` (Category B: `NoOriginMainOnRemote` / diverged).
    pub origin_main: Option<String>,
    /// The defect classification.
    pub class: DefectClass,
    /// Free-form diagnostic note (e.g. the names of branches that contain
    /// the pin for C/B classification).
    pub note: String,
}

/// Aggregate outcome of auditing the atlas-meta root.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize)]
pub struct Coherence {
    /// Per-submodule probes, in `.gitmodules` order.
    pub probes: Vec<RepoProbe>,
}

impl Coherence {
    /// Returns the probes that constitute coherence defects (i.e. the
    /// non-`Clean`, non-`StaleAdvanceable`, non-`Unlinked` rows). Used to
    /// decide the exit code and to summarize the report.
    #[must_use]
    pub fn defects(&self) -> Vec<&RepoProbe> {
        self.probes
            .iter()
            .filter(|p| {
                !matches!(
                    p.class,
                    DefectClass::Clean | DefectClass::StaleAdvanceable | DefectClass::Unlinked
                )
            })
            .collect()
    }

    /// Returns the probes classified as `StaleAdvanceable` (gitlink-behind,
    /// coordinator can safely advance).
    #[must_use]
    pub fn stale_advanceable(&self) -> Vec<&RepoProbe> {
        self.probes
            .iter()
            .filter(|p| matches!(p.class, DefectClass::StaleAdvanceable))
            .collect()
    }
}

/// Decides gitlink coherence for one submodule.
///
/// The probe is implemented over read-only git plumbing:
///  1. `ls-tree <atlas-meta>/.git <revision> <path>` — extract the recorded
///     gitlink pin from the pushed metadata tree (or `HEAD` by default).
///  2. `--git-dir=<atlas-meta>/<submodule.path>/.git rev-parse origin/main` —
///     resolve the member's `origin/main`, when it exists. Member git-dirs may
///     be either real directories (sibling-clones at
///     `<atlas>/<submodule.path>/.git`) or `gitdir` indirection files into
///     `<atlas>/.git/modules/<submodule.path>`; git follows the indirection
///     in either case.
///  3. (Optional, when `fetch=true`) `git fetch origin refs/heads/main` is
///     invoked on the member repo before step 2 so the audit sees the actual
///     upstream state. The member-repo working tree is never mutated — `fetch`
///     only updates `refs/remotes/origin/main`.
///  4. `merge-base --is-ancestor <pin> <origin/main>` — if the pin is
///     ancestral to `origin/main` the submodule is `Clean` (or
///     `StaleAdvanceable` when `origin/main` is ahead).
///  5. Otherwise probe local branches (`branch --contains <pin>`) and remote
///     refs (`for-each-ref refs/remotes/ --contains <pin>`) to assign
///     Category A/B/C.
///
/// The probe never mutates the member-repo working tree, never issues `git
/// checkout`, and only supplies `--git-dir` so the cwd cannot distort the
/// query (a known Windows-bash footgun: see `gap_audit`
/// `ATLAS-GITLINK-COHERENCE-DEFECT-1`).
///
/// # Errors
///
/// Returns [`Error::GitInvocation`] when a git plumbing subprocess cannot be
/// spawned and [`Error::GitExit`] when a git plumbing call fails. A registered
/// path without a committed gitlink produces [`DefectClass::Unlinked`].
pub fn audit_one(
    atlas_root: &Path,
    member_root: &Path,
    submodule: &Submodule,
    fetch: bool,
    revision: Option<&str>,
) -> Result<RepoProbe, Error> {
    let tree = tree::read(
        &atlas_root.join(".git"),
        revision,
        std::iter::once(submodule.path.as_str()),
    )?;
    let pins = tree::pins(&tree)?;
    audit_member(
        member_root,
        submodule,
        fetch,
        pins.get(submodule.path.as_str()).copied(),
    )
}

fn audit_member(
    member_root: &Path,
    submodule: &Submodule,
    fetch: bool,
    pin: Option<&str>,
) -> Result<RepoProbe, Error> {
    // The member's repository database lives either at
    // `<atlas_root>/<submodule.path>/.git` as a real directory (a sibling
    // clone) OR as a `gitdir` indirection file pointing into
    // `<atlas_root>/.git/modules/<submodule.path>`. git resolves the
    // indirection transparently when invoked with `--git-dir` over either
    // form, so the member-git-dir resolution here handles both shapes.
    let member_git_dir = member_root.join(&submodule.path).join(".git");

    if fetch && pin.is_some() {
        // Refresh the member's default branch from origin. Does not touch
        // the member's working tree or `HEAD` — only the cached remote ref.
        // Network-bound: caller opt-in via `--fetch`. The fetch may
        // legitimately fail when the remote lacks the probed branch; this is
        // the canonical input for the `NoOriginMainOnRemote` classification
        // (it cannot be distinguished from a network failure by the return
        // code alone, but git emits a distinctive `couldn't find remote ref`
        // stderr that uniquely identifies the class). A network failure
        // aborts the audit via `?` propagation — the user can re-run with
        // `--no-fetch` to probe against the cached state, but silently
        // classifying a transient network failure as
        // `NoOriginMainOnRemote` would mask the underlying connectivity
        // problem (integrity: error-handling restraint).
        let fetch_result = run_git(
            &member_git_dir,
            ["fetch", "origin", "--prune", "HEAD"],
            "fetch",
        );
        match fetch_result {
            Ok(_) => {}
            Err(Error::GitExit { ref stderr, .. })
                if stderr.contains("couldn't find remote ref") =>
            {
                // Discard — the resolve_ref step below returns `None`,
                // which propagates through to `NoOriginMainOnRemote`.
            }
            Err(err) => return Err(err),
        }
    }
    let origin_main = resolve_origin(&member_git_dir);
    let Some(pin) = pin else {
        // Registered but never linked: resolve what upstream state exists
        // for the diagnostic without fetching (a network abort here would
        // reintroduce the whole-run fragility this early return removes).
        return Ok(RepoProbe {
            submodule: submodule.clone(),
            pin: String::new(),
            origin_main,
            class: DefectClass::Unlinked,
            note: "registered in `.gitmodules` but no gitlink recorded yet \
                   (promotion mid-flight; add the submodule to clear)"
                .to_string(),
        });
    };

    let class: DefectClass;
    let note: String;

    // Establish that the pin is a commit the member actually has before
    // asking anything about ancestry. `merge-base` and `branch --contains`
    // both exit 128 on an unknown object; letting that propagate turned the
    // worst pin class into an invocation error instead of a defect.
    if !is_commit_object(&member_git_dir, pin)? {
        return Ok(RepoProbe {
            submodule: submodule.clone(),
            pin: pin.to_owned(),
            origin_main,
            class: DefectClass::NotAnObject,
            note: "pin is not a commit object in the member repository \
                   (SHA from another repository, or never fetched)"
                .to_string(),
        });
    }

    if let Some(origin_main_sha) = &origin_main {
        if pin == origin_main_sha {
            class = DefectClass::Clean;
            note = "pin == origin/main".to_string();
        } else if is_ancestor(&member_git_dir, pin, origin_main_sha)? {
            class = DefectClass::StaleAdvanceable;
            note = "origin/main ahead of pin by some commits".to_string();
        } else {
            // Not on origin/main: classify by where the pin does live.
            let (off_main_class, off_main_note) = classify_off_main(&member_git_dir, pin)?;
            class = off_main_class;
            note = off_main_note;
        }
    } else {
        // No origin/main on the remote at all.
        class = DefectClass::NoOriginMainOnRemote;
        note = "member has no `origin/main` ref (remote diverged / no main published)".to_string();
    }

    Ok(RepoProbe {
        submodule: submodule.clone(),
        pin: pin.to_owned(),
        origin_main,
        class,
        note,
    })
}

/// Runs the audit across the entire `.gitmodules` table registered at
/// `atlas_root`.
///
/// # Errors
///
/// Propagates any [`crate::coherence::audit_one`] failure from the first
/// failing submodule. Already-successful probes are not emitted to the
/// caller — the failure mode is fail-fast and the caller is expected to fix
/// the underlying plumbing state and re-run.
pub fn audit(
    atlas_root: &Path,
    member_root: &Path,
    table: &GitmodulesTable,
    fetch: bool,
    revision: Option<&str>,
) -> Result<Coherence, Error> {
    if table.submodules.is_empty() {
        return Ok(Coherence::default());
    }

    let tree = tree::read(
        &atlas_root.join(".git"),
        revision,
        table.submodules.iter().map(|sub| sub.path.as_str()),
    )?;
    let pins = tree::pins(&tree)?;
    let probes = table
        .submodules
        .iter()
        .map(|sub| {
            audit_member(
                member_root,
                sub,
                fetch,
                pins.get(sub.path.as_str()).copied(),
            )
        })
        .collect::<Result<_, _>>()?;
    Ok(Coherence { probes })
}

// === Internal plumbing ======================================================

/// Read both remote-tracking refs in one Git query, preferring the remote's
/// default branch when its symbolic HEAD is present.
fn resolve_origin(member_git_dir: &Path) -> Option<String> {
    const HEAD: &str = "refs/remotes/origin/HEAD";
    const MAIN: &str = "refs/remotes/origin/main";
    let output = run_git(
        member_git_dir,
        [
            "for-each-ref",
            "--format=%(refname) %(objectname)",
            HEAD,
            MAIN,
        ],
        "for-each-ref",
    )
    .ok()?;
    let mut main = None;
    for (name, oid) in output.lines().filter_map(|line| line.split_once(' ')) {
        match name {
            HEAD => return Some(oid.to_owned()),
            MAIN => main = Some(oid),
            _ => {}
        }
    }
    main.map(str::to_owned)
}

/// Classifies a pin that the member has but that is not ancestral to its
/// published default branch, by locating it across local and remote refs.
fn classify_off_main(member_git_dir: &Path, pin: &str) -> Result<(DefectClass, String), Error> {
    let output = run_git(
        member_git_dir,
        [
            "for-each-ref",
            "--format=%(refname)",
            "--contains",
            pin,
            "refs/heads/",
            "refs/remotes/",
        ],
        "for-each-ref",
    )?;
    let mut local_branches = Vec::new();
    let mut remote_branches = Vec::new();
    for name in output.lines().map(str::trim) {
        if let Some(local) = name.strip_prefix("refs/heads/") {
            local_branches.push(local);
        } else if let Some(remote) = name.strip_prefix("refs/remotes/")
            && remote != "HEAD"
        {
            remote_branches.push(remote);
        }
    }
    let on_local_main = local_branches.contains(&"main");
    Ok(
        match (local_branches.is_empty(), remote_branches.is_empty()) {
            (false, true) => (
                if on_local_main {
                    DefectClass::CategoryA
                } else {
                    DefectClass::CategoryC
                },
                format!(
                    "pin on local branch(es) [`{}`], no remote branch",
                    local_branches.join(", ")
                ),
            ),
            (true, false) => (
                DefectClass::CategoryB,
                format!(
                    "pin on remote branch(es) [`{}`], not on origin/main",
                    remote_branches.join(", ")
                ),
            ),
            (false, false) => (
                if on_local_main {
                    DefectClass::CategoryA
                } else {
                    DefectClass::CategoryB
                },
                format!(
                    "pin on local [`{}`] AND remote [`{}`]",
                    local_branches.join(", "),
                    remote_branches.join(", ")
                ),
            ),
            (true, true) => (
                DefectClass::Unreachable,
                "pin not found on any local or remote branch".to_string(),
            ),
        },
    )
}

/// Whether `pin` names a commit object present in the member's object
/// database. `cat-file -t` exits 0 when the object exists, 1 when it does
/// not, and 128 when the name cannot be parsed at all; the last two are both
/// "not a commit the member has", which is the question being asked.
fn is_commit_object(member_git_dir: &Path, pin: &str) -> Result<bool, Error> {
    let output = git_output(member_git_dir, ["cat-file", "-t", pin], "cat-file")?;
    match output.status.code() {
        Some(0) => Ok(output.stdout.trim_ascii_end() == b"commit"),
        Some(1 | 128) => Ok(false),
        Some(code) => Err(Error::GitExit {
            context: "cat-file",
            code,
            stderr: String::from_utf8_lossy(&output.stderr).to_string(),
        }),
        None => Err(Error::GitInvocation {
            context: "cat-file",
            stderr: String::new(),
            source: std::io::Error::other("git terminated by signal"),
        }),
    }
}

fn is_ancestor(member_git_dir: &Path, maybe_anc: &str, maybe_desc: &str) -> Result<bool, Error> {
    let output = git_output(
        member_git_dir,
        ["merge-base", "--is-ancestor", maybe_anc, maybe_desc],
        "merge-base",
    )?;
    match output.status.code() {
        Some(0) => Ok(true),
        Some(1) => Ok(false),
        Some(code) => {
            let stderr = String::from_utf8_lossy(&output.stderr).to_string();
            Err(Error::GitExit {
                context: "merge-base",
                code,
                stderr,
            })
        }
        None => Err(Error::GitInvocation {
            context: "merge-base",
            stderr: String::new(),
            source: std::io::Error::other("git terminated by signal"),
        }),
    }
}

fn run_git<'a>(
    git_dir: &Path,
    args: impl IntoIterator<Item = &'a str>,
    context: &'static str,
) -> Result<String, Error> {
    let output = git_output(git_dir, args, context)?;
    if !output.status.success() {
        return Err(Error::GitExit {
            context,
            code: output.status.code().unwrap_or(-1),
            stderr: String::from_utf8_lossy(&output.stderr).to_string(),
        });
    }
    Ok(String::from_utf8(output.stdout)
        .unwrap_or_else(|error| String::from_utf8_lossy(error.as_bytes()).into_owned()))
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]

    use super::*;
    use std::fs;
    use std::path::PathBuf;

    /// Builds an isolated test fixture: a fake atlas-meta repo and a single
    /// member-repo with `[submodule "repos/test-member"] path = repos/test-member`.
    /// The member has a `main` and an `origin/main` ref pointing at a commit
    /// that the atlas-meta tree pins. Yields `(tmp_dir, atlas_root)`.
    fn build_clean_fixture() -> (PathBuf, PathBuf) {
        let tmp =
            std::env::temp_dir().join(format!("gitlink-coherence-test-{}", std::process::id()));
        // Clean any prior residue.
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(&tmp).unwrap();

        // Member repo init: commit and tag.
        let member = tmp.join("repos/test-member");
        fs::create_dir_all(&member).unwrap();
        let git_init = Command::new("git")
            .args(["init", "--bare"])
            .arg(&member)
            .output()
            .unwrap();
        assert!(git_init.status.success(), "init");

        (tmp.clone(), tmp)
    }

    #[test]
    fn coherence_defects_empty_for_clean_probes() {
        let c = Coherence {
            probes: vec![RepoProbe {
                submodule: Submodule {
                    name: "a".into(),
                    path: "repos/a".into(),
                    url: "u".into(),
                },
                pin: "x".into(),
                origin_main: Some("x".into()),
                class: DefectClass::Clean,
                note: String::new(),
            }],
        };
        assert!(c.defects().is_empty());
        assert!(c.stale_advanceable().is_empty());
    }

    #[test]
    fn coherence_defects_skips_stale_advanceable() {
        let c = Coherence {
            probes: vec![RepoProbe {
                submodule: Submodule {
                    name: "a".into(),
                    path: "repos/a".into(),
                    url: "u".into(),
                },
                pin: "x".into(),
                origin_main: Some("y".into()),
                class: DefectClass::StaleAdvanceable,
                note: String::new(),
            }],
        };
        assert!(c.defects().is_empty());
        assert_eq!(c.stale_advanceable().len(), 1);
    }

    #[test]
    fn coherence_defects_includes_categories() {
        let mk = |cls: DefectClass| RepoProbe {
            submodule: Submodule {
                name: "a".into(),
                path: "repos/a".into(),
                url: "u".into(),
            },
            pin: "x".into(),
            origin_main: Some("y".into()),
            class: cls,
            note: String::new(),
        };
        let c = Coherence {
            probes: vec![
                mk(DefectClass::CategoryA),
                mk(DefectClass::CategoryB),
                mk(DefectClass::CategoryC),
                mk(DefectClass::NoOriginMainOnRemote),
                mk(DefectClass::Unreachable),
            ],
        };
        assert_eq!(c.defects().len(), 5);
    }

    #[test]
    fn parse_run_fails_with_clean_runner_argument_when_member_missing() {
        // Sanity: building a non-existent path causes an invocation error,
        // not a panic, and is surfaced through Error.
        let tmp = build_clean_fixture();
        let atlas_root = tmp.1.clone();
        let sub = Submodule {
            name: "repos/test-member".into(),
            path: "repos/test-member".into(),
            url: "https://example/x".into(),
        };
        // Without a real member-repo at /repos/test-member/.git under the
        // atlas fixture, ls-tree against the atlas-meta dir (which doesn't
        // actually exist either) raises Error::GitInvocation.
        let res = audit_one(&atlas_root, &atlas_root, &sub, false, None);
        assert!(res.is_err(), "expected error when atlas-git-dir absent");
        match res {
            Err(Error::GitInvocation { context, .. } | Error::GitExit { context, .. }) => {
                assert_eq!(context, "ls-tree");
            }
            other => panic!("unexpected variant: {other:?}"),
        }
        // Cleanup.
        let _ = fs::remove_dir_all(&tmp.0);
    }

    /// Runs `git` with `args` inside `dir`, asserting success.
    fn git_in(dir: &Path, args: &[&str]) -> String {
        let output = Command::new("git")
            .arg("-C")
            .arg(dir)
            .args(args)
            .env("GIT_AUTHOR_NAME", "t")
            .env("GIT_AUTHOR_EMAIL", "t@t")
            .env("GIT_COMMITTER_NAME", "t")
            .env("GIT_COMMITTER_EMAIL", "t@t")
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "git {args:?} in {}: {}",
            dir.display(),
            String::from_utf8_lossy(&output.stderr)
        );
        String::from_utf8_lossy(&output.stdout).trim().to_string()
    }

    /// A real member repo with one published commit, and an atlas-meta repo
    /// whose `.gitmodules` registers it and whose HEAD pins it at `pin`.
    fn atlas_pinning_member_at(tag: &str, pin: impl Fn(&str) -> String) -> (PathBuf, Submodule) {
        let root = std::env::temp_dir().join(format!(
            "gitlink-coherence-object-test-{}-{tag}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&root);
        let member = root.join("repos/test-member");
        fs::create_dir_all(&member).unwrap();
        git_in(&member, &["init", "-q", "-b", "main"]);
        fs::write(member.join("f"), "x").unwrap();
        git_in(&member, &["add", "f"]);
        git_in(&member, &["commit", "-q", "-m", "published"]);
        let published = git_in(&member, &["rev-parse", "HEAD"]);
        git_in(
            &member,
            &["update-ref", "refs/remotes/origin/main", &published],
        );

        git_in(&root, &["init", "-q", "-b", "main"]);
        fs::write(
            root.join(".gitmodules"),
            "[submodule \"repos/test-member\"]\n    path = repos/test-member\n    url = https://example/test-member\n",
        )
        .unwrap();
        git_in(&root, &["add", ".gitmodules"]);
        let cacheinfo = format!("160000,{},repos/test-member", pin(&published));
        git_in(&root, &["update-index", "--add", "--cacheinfo", &cacheinfo]);
        git_in(&root, &["commit", "-q", "-m", "pin"]);

        let sub = Submodule {
            name: "repos/test-member".into(),
            path: "repos/test-member".into(),
            url: "https://example/test-member".into(),
        };
        (root, sub)
    }

    #[test]
    fn a_registered_member_without_gitlink_is_unlinked_not_an_abort() {
        // The promotion-mid-flight shape: `.gitmodules` names the member
        // but no revision records its gitlink yet. The probe must classify
        // (so the aggregate audit continues with every other member),
        // never abort the run.
        let root = std::env::temp_dir().join(format!(
            "gitlink-coherence-object-test-unlinked-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&root);
        let member = root.join("repos/test-member");
        fs::create_dir_all(&member).unwrap();
        git_in(&member, &["init", "-q", "-b", "main"]);
        fs::write(member.join("f"), "x").unwrap();
        git_in(&member, &["add", "f"]);
        git_in(&member, &["commit", "-q", "-m", "published"]);

        git_in(&root, &["init", "-q", "-b", "main"]);
        fs::write(
            root.join(".gitmodules"),
            "[submodule \"repos/test-member\"]\n    path = repos/test-member\n    url = https://example/test-member\n",
        )
        .unwrap();
        git_in(&root, &["add", ".gitmodules"]);
        git_in(&root, &["commit", "-q", "-m", "register"]);
        let sub = Submodule {
            name: "repos/test-member".into(),
            path: "repos/test-member".into(),
            url: "https://example/test-member".into(),
        };

        let probe =
            audit_one(&root, &root, &sub, false, None).expect("unlinked must classify, not abort");
        assert_eq!(probe.class, DefectClass::Unlinked, "{}", probe.note);
        assert!(probe.pin.is_empty());
        let coherence = Coherence {
            probes: vec![probe],
        };
        assert!(coherence.defects().is_empty());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn a_pin_the_member_does_not_have_is_a_defect_not_an_invocation_error() {
        // The SHA of a commit that exists in no repository at all — the shape
        // produced by reading `rev-parse HEAD` in the wrong working directory.
        let (root, sub) = atlas_pinning_member_at("foreign", |_| {
            "5741822000000000000000000000000000000000".to_string()
        });

        let probe = audit_one(&root, &root, &sub, false, None)
            .expect("a foreign pin must classify, not abort");
        assert_eq!(probe.class, DefectClass::NotAnObject, "{}", probe.note);
        let coherence = Coherence {
            probes: vec![probe],
        };
        assert_eq!(
            coherence.defects().len(),
            1,
            "a foreign pin counts as a defect"
        );
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn a_published_pin_is_still_clean() {
        // Control for the test above: the same fixture with the real commit
        // must not be caught by the new object check.
        let (root, sub) = atlas_pinning_member_at("published", str::to_string);

        let probe = audit_one(&root, &root, &sub, false, None).unwrap();
        assert_eq!(probe.class, DefectClass::Clean, "{}", probe.note);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn an_annotated_tag_object_is_not_a_gitlink_commit() {
        let (root, sub) = atlas_pinning_member_at("tag", str::to_string);
        let member = root.join(&sub.path);
        git_in(&member, &["tag", "-a", "-m", "release", "release"]);
        let tag = git_in(&member, &["rev-parse", "refs/tags/release"]);
        let entry = format!("160000,{tag},{}", sub.path);
        git_in(&root, &["update-index", "--cacheinfo", &entry]);
        git_in(&root, &["commit", "-q", "-m", "pin tag object"]);
        let probe = audit_one(&root, &root, &sub, false, None).unwrap();
        assert_eq!(probe.class, DefectClass::NotAnObject);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn resolves_remote_head_and_main_without_accepting_local_lookalikes() {
        let (root, sub) = atlas_pinning_member_at("remote-refs", str::to_string);
        let member = root.join(&sub.path);
        let git_dir = member.join(".git");
        let main = git_in(&member, &["rev-parse", "refs/remotes/origin/main"]);
        assert_eq!(resolve_origin(&git_dir).as_deref(), Some(main.as_str()));

        git_in(
            &member,
            &["commit", "-q", "--allow-empty", "-m", "default branch"],
        );
        let default = git_in(&member, &["rev-parse", "HEAD"]);
        git_in(
            &member,
            &["update-ref", "refs/remotes/origin/other", &default],
        );
        git_in(
            &member,
            &[
                "symbolic-ref",
                "refs/remotes/origin/HEAD",
                "refs/remotes/origin/other",
            ],
        );
        assert_eq!(resolve_origin(&git_dir).as_deref(), Some(default.as_str()));

        git_in(
            &member,
            &["symbolic-ref", "--delete", "refs/remotes/origin/HEAD"],
        );
        git_in(&member, &["update-ref", "-d", "refs/remotes/origin/main"]);
        git_in(&member, &["update-ref", "refs/heads/origin/main", &main]);
        git_in(
            &member,
            &["update-ref", "refs/remotes/origin/main/nested", &main],
        );
        assert_eq!(resolve_origin(&git_dir), None);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn batch_matches_single_probes_in_registration_order_at_a_historical_revision() {
        let (root, original) = atlas_pinning_member_at("batch-tree", str::to_string);
        let published = git_in(&root.join(&original.path), &["rev-parse", "HEAD"]);
        let aliased_path = "repos/écho [x]";
        let alternate = Submodule {
            name: aliased_path.into(),
            path: aliased_path.into(),
            url: original.url.clone(),
        };
        fs::rename(root.join(&original.path), root.join(aliased_path)).unwrap();
        git_in(&root, &["clone", "-q", aliased_path, &original.path]);
        git_in(
            &root.join(&original.path),
            &["commit", "-q", "--allow-empty", "-m", "ahead"],
        );
        let ahead = git_in(&root.join(&original.path), &["rev-parse", "HEAD"]);
        git_in(
            &root.join(&original.path),
            &["update-ref", "refs/remotes/origin/main", &ahead],
        );
        git_in(
            &root,
            &[
                "update-index",
                "--add",
                "--cacheinfo",
                &format!("160000,{published},{aliased_path}"),
            ],
        );
        git_in(&root, &["commit", "-q", "-m", "track alternate"]);
        let historical = git_in(&root, &["rev-parse", "HEAD"]);
        git_in(&root, &["update-index", "--force-remove", aliased_path]);
        git_in(&root, &["commit", "-q", "-m", "remove alternate pin"]);
        let table = GitmodulesTable {
            submodules: vec![alternate, original],
        };

        let batch = audit(&root, &root, &table, false, Some(&historical)).unwrap();
        for (probe, submodule) in batch.probes.iter().zip(&table.submodules) {
            let single = audit_one(&root, &root, submodule, false, Some(&historical)).unwrap();
            assert_eq!(*probe, single);
        }
        assert_eq!(batch.probes[0].class, DefectClass::Clean);
        assert_eq!(batch.probes[1].class, DefectClass::StaleAdvanceable);
        let current = audit(&root, &root, &table, false, None).unwrap();
        assert_eq!(current.probes[0].class, DefectClass::Unlinked);
        assert_eq!(current.probes[1], batch.probes[1]);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn a_lane_metadata_root_can_probe_canonical_member_root() {
        let root = std::env::temp_dir().join(format!(
            "gitlink-coherence-lane-member-root-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&root);
        let metadata = root.join("lane");
        let member_root = root.join("canonical");
        let member = member_root.join("repos/test-member");
        fs::create_dir_all(&member).unwrap();

        git_in(&member, &["init", "-q", "-b", "main"]);
        fs::write(member.join("f"), "x").unwrap();
        git_in(&member, &["add", "f"]);
        git_in(&member, &["commit", "-q", "-m", "published"]);
        let published = git_in(&member, &["rev-parse", "HEAD"]);
        git_in(
            &member,
            &["update-ref", "refs/remotes/origin/main", &published],
        );

        fs::create_dir_all(&metadata).unwrap();
        git_in(&metadata, &["init", "-q", "-b", "main"]);
        fs::write(
            metadata.join(".gitmodules"),
            "[submodule \"repos/test-member\"]\n    path = repos/test-member\n    url = https://example/test-member\n",
        )
        .unwrap();
        git_in(&metadata, &["add", ".gitmodules"]);
        let cacheinfo = format!("160000,{published},repos/test-member");
        git_in(
            &metadata,
            &["update-index", "--add", "--cacheinfo", &cacheinfo],
        );
        git_in(&metadata, &["commit", "-q", "-m", "pin"]);
        let pushed_metadata_revision = git_in(&metadata, &["rev-parse", "HEAD"]);
        let foreign_pin = "5741822000000000000000000000000000000000";
        let foreign_cacheinfo = format!("160000,{foreign_pin},repos/test-member");
        git_in(
            &metadata,
            &["update-index", "--cacheinfo", &foreign_cacheinfo],
        );
        git_in(&metadata, &["commit", "-q", "-m", "unpublished pin"]);

        let sub = Submodule {
            name: "repos/test-member".into(),
            path: "repos/test-member".into(),
            url: "https://example/test-member".into(),
        };
        let probe = audit_one(
            &metadata,
            &member_root,
            &sub,
            false,
            Some(&pushed_metadata_revision),
        )
        .expect("canonical member checkout must be probed from a lane");
        assert_eq!(probe.class, DefectClass::Clean, "{}", probe.note);
        let current = audit_one(&metadata, &member_root, &sub, false, None)
            .expect("current metadata revision must be auditable");
        assert_eq!(current.class, DefectClass::NotAnObject, "{}", current.note);
        let _ = fs::remove_dir_all(root);
    }
}
