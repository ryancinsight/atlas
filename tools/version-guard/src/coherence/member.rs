use serde::Serialize;
use std::fs;
use std::path::{Component, Path, PathBuf};

use crate::error::Error;

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Member {
    pub(crate) path: PathBuf,
    pub(super) url: String,
}

pub(crate) fn registered_members(atlas_root: &Path) -> Result<Vec<Member>, Error> {
    let modules = atlas_root.join(".gitmodules");
    let text = fs::read_to_string(&modules).map_err(|source| Error::Manifest {
        path: modules.display().to_string(),
        message: source.to_string(),
    })?;
    let mut members = Vec::new();
    let mut path: Option<PathBuf> = None;
    let mut url: Option<String> = None;
    for line in text.lines().chain(std::iter::once("")) {
        if let Some((key, value)) = line.split_once('=') {
            match key.trim() {
                "path" => path = Some(atlas_root.join(value.trim())),
                "url" => url = Some(value.trim().trim_end_matches(".git").to_string()),
                _ => {}
            }
            continue;
        }
        if let Some(path) = path.take() {
            if !path.is_dir() {
                // Registered in `.gitmodules` but not materialized: a
                // promotion mid-flight (the entry landed before the
                // submodule was added), so a clean checkout has no
                // directory here at all. There are no manifests to
                // check, so skipping is sound — and failing closed
                // would hold the fleet gate hostage to one
                // registration. The promotion item owns the follow-up.
                eprintln!(
                    "warning: registered member directory is missing, skipping: {}",
                    path.display()
                );
                // Drop the pending url with the skipped entry: otherwise the
                // next section inherits it if it declares no url of its own.
                url.take();
                continue;
            }
            members.push(Member {
                path,
                url: url.take().unwrap_or_default(),
            });
        }
    }
    members.sort_by(|a, b| a.path.cmp(&b.path));
    members.dedup_by(|a, b| a.path == b.path);
    Ok(members)
}

/// Fold `.` and `..` out of a path without touching the filesystem.
///
/// `Path::canonicalize` is the wrong tool for a manifest read from a git tree:
/// a crate added since the checkout has no on-disk directory to canonicalize,
/// and a `..` that escapes the tree must not silently resolve to an unrelated
/// directory that happens to exist.
pub(super) fn normalize_lexically(path: &Path) -> PathBuf {
    let mut folded: Vec<Component> = Vec::new();
    for component in path.components() {
        match component {
            Component::CurDir => {}
            Component::ParentDir => {
                if matches!(folded.last(), Some(Component::Normal(_))) {
                    folded.pop();
                } else {
                    // A `..` above a root or prefix has nowhere to go; keep it
                    // so the result cannot be mistaken for a location inside
                    // the tree.
                    folded.push(component);
                }
            }
            other => folded.push(other),
        }
    }
    folded.iter().collect()
}

/// True when `candidate` resolves under `base` after lexical folding.
#[cfg(test)]
pub(crate) fn lexically_under(base: &Path, candidate: &Path) -> bool {
    normalize_lexically(candidate).starts_with(normalize_lexically(base))
}

/// A directory the manifest walk could not read.
///
/// Build and run-output trees carry directories the scanning user cannot
/// traverse -- a `pytest` cache under a member's output root is the observed
/// case on Windows. Such a directory holds no package manifest, so the walk
/// steps over it; recording it is what keeps the step from also concealing an
/// unreadable *source* directory, whose manifests would then go unmeasured
/// while the report still read clean.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct UnreadableDir {
    /// The directory that could not be read.
    pub path: PathBuf,
    /// The operating system's reason.
    pub reason: String,
}

/// True for a directory that cannot contain a package manifest: a build or
/// run-output tree, or any dotted directory (`.git`, `.venv`, tool caches).
pub(super) fn is_not_source_tree(name: &str) -> bool {
    name.starts_with('.') || matches!(name, "target" | "output" | "outputs" | "test_output")
}

pub(crate) fn collect_manifests(
    root: &Path,
    output: &mut Vec<PathBuf>,
    unreadable: &mut Vec<UnreadableDir>,
) -> Result<(), Error> {
    let mut stack = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        let entries = match fs::read_dir(&dir) {
            Ok(entries) => entries,
            Err(source) => {
                unreadable.push(UnreadableDir {
                    path: dir,
                    reason: source.to_string(),
                });
                continue;
            }
        };
        for entry in entries {
            let entry = entry.map_err(|source| Error::Manifest {
                path: dir.display().to_string(),
                message: source.to_string(),
            })?;
            let name = entry.file_name();
            let is_dir = entry.file_type().map_or_else(
                |_| entry.path().is_dir(),
                |kind| kind.is_dir() || (kind.is_symlink() && entry.path().is_dir()),
            );
            if is_dir {
                if !is_not_source_tree(&name.to_string_lossy()) {
                    stack.push(entry.path());
                }
            } else if name == "Cargo.toml" {
                output.push(entry.path());
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]

    use super::*;
    use std::fs;

    #[test]
    fn missing_member_directory_skips_instead_of_aborting() {
        let root =
            std::env::temp_dir().join(format!("version-guard-member-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("repos/present")).unwrap();
        fs::create_dir_all(root.join("repos/bare")).unwrap();
        fs::write(
            root.join(".gitmodules"),
            "[submodule \"repos/missing\"]\n\tpath = repos/missing\n\turl = https://example/missing\n\n[submodule \"repos/present\"]\n\tpath = repos/present\n\turl = https://example/present\n\n[submodule \"repos/bare\"]\n\tpath = repos/bare\n",
        )
        .unwrap();

        let members = registered_members(&root).expect("missing dir must skip, not abort");
        assert_eq!(members.len(), 2);
        let by_path = |name: &str| {
            members
                .iter()
                .find(|member| member.path == root.join("repos").join(name))
                .unwrap_or_else(|| panic!("expected member {name}"))
        };
        // `present` keeps its own url …
        assert_eq!(by_path("present").url, "https://example/present");
        // … and the skipped entry's url must not leak into the url-less one.
        assert!(by_path("bare").url.is_empty());
        let _ = fs::remove_dir_all(root);
    }
}

#[cfg(test)]
mod tree_tests {
    #![allow(clippy::unwrap_used)]

    use super::*;
    use crate::coherence::remote::read_manifests;
    use std::fs;
    use std::process::Command;

    fn git(repo: &Path, args: &[&str]) {
        let ran = Command::new("git")
            .arg("-C")
            .arg(repo)
            .args(["-c", "user.email=t@atlas.test"])
            .args(["-c", "user.name=T"])
            .args(args)
            .status()
            .unwrap()
            .success();
        assert!(ran, "git {args:?} failed in {repo:?}");
    }

    fn git_stdout(repo: &Path, args: &[&str]) -> String {
        let output = Command::new("git")
            .arg("-C")
            .arg(repo)
            .args(args)
            .output()
            .unwrap();
        assert!(output.status.success(), "git {args:?} failed");
        String::from_utf8_lossy(&output.stdout).trim().to_owned()
    }

    #[test]
    fn lexical_folding_accepts_descent_and_rejects_escapes() {
        assert!(lexically_under(Path::new("/a/b"), Path::new("/a/b")));
        assert!(lexically_under(Path::new("/a/b"), Path::new("/a/b/c/../d")));
        // A `..` that leaves the base must not fold into a false match, and a
        // sibling sharing a textual prefix must not either.
        assert!(!lexically_under(Path::new("/a/b"), Path::new("/a/b/../c")));
        assert!(!lexically_under(Path::new("/a/b"), Path::new("/a/bb")));
    }

    #[test]
    fn remote_manifest_reader_preserves_paths_and_skips_output_trees() {
        let root = std::env::temp_dir().join(format!("version-guard-tree-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("crates/café")).unwrap();
        fs::create_dir_all(root.join("target")).unwrap();
        fs::create_dir_all(root.join("output")).unwrap();
        fs::write(root.join("Cargo.toml"), "[workspace]\n").unwrap();
        fs::write(
            root.join("crates/café/Cargo.toml"),
            "[package]\nname = \"x\"\n",
        )
        .unwrap();
        // A manifest under an output tree is committed state but not measured
        // state: the working-tree walk skips these trees, so a tree read must
        // agree, or the two views would not be comparable.
        fs::write(root.join("target/Cargo.toml"), "[package]\nname = \"t\"\n").unwrap();
        fs::write(root.join("output/Cargo.toml"), "[package]\nname = \"o\"\n").unwrap();
        fs::write(root.join("README.md"), "x\n").unwrap();
        git(&root, &["init", "-b", "main"]);
        git(&root, &["add", "."]);
        git(&root, &["commit", "-m", "fixture"]);
        let commit = git_stdout(&root, &["rev-parse", "HEAD"]);

        let mut manifests = Vec::new();
        read_manifests(
            &root,
            &commit,
            &root,
            &mut manifests,
            &mut crate::coherence::gpu::GpuStack::default(),
        )
        .unwrap();
        let paths: Vec<_> = manifests
            .into_iter()
            .map(|manifest| manifest.path)
            .collect();
        assert_eq!(
            paths,
            vec![root.join("Cargo.toml"), root.join("crates/café/Cargo.toml")]
        );

        // The selected tree still names the object after it disappears.
        // Verify that even a readable worktree copy cannot stand in for it.
        let blob = git_stdout(&root, &["rev-parse", "HEAD:crates/café/Cargo.toml"]);
        let (prefix, suffix) = blob.split_at(2);
        fs::remove_file(root.join(".git/objects").join(prefix).join(suffix)).unwrap();
        assert!(root.join("crates/café/Cargo.toml").is_file());
        let error = read_manifests(
            &root,
            &commit,
            &root,
            &mut Vec::new(),
            &mut crate::coherence::gpu::GpuStack::default(),
        )
        .unwrap_err();
        assert!(matches!(error, Error::Manifest { path, message }
            if path.ends_with("Cargo.toml") && message.contains(&blob) && message.contains("missing")));
        let _ = fs::remove_dir_all(&root);
    }
}

#[cfg(test)]
mod walk_tests {
    #![allow(clippy::unwrap_used)]

    use super::*;
    use std::fs;

    fn scratch(tag: &str) -> PathBuf {
        let root =
            std::env::temp_dir().join(format!("version-guard-walk-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        root
    }

    #[test]
    fn output_and_dotted_trees_carry_no_measured_manifest() {
        let root = scratch("skip");
        for buried in [
            "target",
            "output",
            "outputs",
            "test_output",
            ".pytest_cache",
        ] {
            let dir = root.join(buried).join("nested");
            fs::create_dir_all(&dir).unwrap();
            fs::write(dir.join("Cargo.toml"), "[package]\nname = \"buried\"\n").unwrap();
        }
        let source = root.join("crates").join("real");
        fs::create_dir_all(&source).unwrap();
        fs::write(source.join("Cargo.toml"), "[package]\nname = \"real\"\n").unwrap();

        let mut manifests = Vec::new();
        let mut unreadable = Vec::new();
        collect_manifests(&root, &mut manifests, &mut unreadable).unwrap();

        assert_eq!(manifests, vec![source.join("Cargo.toml")]);
        assert!(
            unreadable.is_empty(),
            "readable tree reported as unreadable"
        );
        let _ = fs::remove_dir_all(&root);
    }

    #[cfg(unix)]
    #[test]
    fn worktree_walk_follows_manifest_and_directory_links() {
        let root = scratch("links");
        let source = root.join(".source");
        let nested = source.join("crate");
        fs::create_dir_all(&nested).unwrap();
        fs::write(nested.join("Cargo.toml"), "[package]\nname = \"real\"\n").unwrap();
        std::os::unix::fs::symlink(&source, root.join("crates")).unwrap();
        std::os::unix::fs::symlink(nested.join("Cargo.toml"), root.join("Cargo.toml")).unwrap();

        let mut manifests = Vec::new();
        let mut unreadable = Vec::new();
        collect_manifests(&root, &mut manifests, &mut unreadable).unwrap();

        manifests.sort_unstable();
        assert_eq!(
            manifests,
            [
                root.join("Cargo.toml"),
                root.join("crates/crate/Cargo.toml")
            ]
        );
        assert!(unreadable.is_empty());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn unreadable_directory_is_recorded_rather_than_aborting_the_scan() {
        // A directory the walk cannot read surfaces as a `read_dir` error --
        // the ACL-denied `pytest` cache under a member's output root is the
        // observed case. An absent root produces the same error deterministically
        // and on every platform, which is what this pins: the error is recorded
        // and the walk returns, rather than aborting the fleet scan.
        let root = scratch("unreadable");
        let absent = root.join("absent");

        let mut manifests = Vec::new();
        let mut unreadable = Vec::new();
        collect_manifests(&absent, &mut manifests, &mut unreadable).unwrap();

        assert!(manifests.is_empty());
        assert_eq!(
            unreadable
                .iter()
                .map(|entry| entry.path.clone())
                .collect::<Vec<_>>(),
            vec![absent],
            "an unreadable directory must be recorded, not silently skipped"
        );
        assert!(
            !unreadable[0].reason.is_empty(),
            "the reason must reach the reader"
        );
        let _ = fs::remove_dir_all(&root);
    }
}
