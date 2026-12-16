use super::*;
use std::fmt::Write as _;
use std::path::PathBuf;
use std::process::Command;

#[cfg(unix)]
#[test]
fn non_unicode_unscanned_path_emits_one_complete_json_error() {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;

    let report = CoherenceReport {
        manifest_count: 1,
        package_count: 1,
        requirement_count: 0,
        findings: Vec::new(),
        stale: Vec::new(),
        unscanned: vec![UnreadableDir {
            path: PathBuf::from(OsStr::from_bytes(b"invalid-\xff")),
            reason: "permission denied".to_owned(),
        }],
        unmeasured: Vec::new(),
    };
    let mut output = Vec::new();
    report
        .write_to(Format::Json, &mut output)
        .expect("write one JSON fallback object");
    assert_eq!(output, br#"{"error":"serialization failed"}"#);
    assert_eq!(output, report.render(Format::Json).as_bytes());
}

#[test]
fn injected_backward_fixture_is_reported() {
    let temp = std::env::temp_dir().join(format!("atlas-version-coherence-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&temp);
    std::fs::create_dir_all(temp.join("repos/provider/crates/consumer"))
        .expect("fixture directory");
    std::fs::write(
        temp.join(".gitmodules"),
        "[submodule \"repos/provider\"]\npath = repos/provider\n",
    )
    .expect("gitmodules");
    std::fs::write(
        temp.join("repos/provider/Cargo.toml"),
        "[workspace]\nmembers = [\"crates/consumer\"]\n[workspace.package]\nversion = \"0.1.0\"\n[workspace.dependencies]\nprovider = { path = \".\", package = \"provider\", version = \"0.2.0\" }\n",
    )
    .expect("provider manifest");
    std::fs::write(
        temp.join("repos/provider/crates/consumer/Cargo.toml"),
        "[package]\nname = \"consumer\"\nversion = \"workspace\"\n[dependencies]\nprovider = { path = \"../..\", version = \"0.2.0\" }\n",
    )
    .expect("consumer manifest");
    // The fixture uses an explicit package version because this scanner
    // indexes package declarations, not synthetic workspace names.
    std::fs::write(
        temp.join("repos/provider/Cargo.toml"),
        "[workspace]\nmembers = [\"crates/consumer\"]\n[workspace.package]\nversion = \"0.1.0\"\n[workspace.dependencies]\nprovider = { path = \".\", package = \"provider\", version = \"0.2.0\" }\n[package]\nname = \"provider\"\nversion = \"0.1.0\"\n",
    )
    .expect("provider package manifest");
    std::fs::write(
        temp.join("repos/provider/crates/consumer/Cargo.toml"),
        "[package]\nname = \"consumer\"\nversion.workspace = true\n[dependencies]\nprovider = { workspace = true }\n",
    )
    .expect("inherited consumer manifest");
    let report = scan_atlas(&temp, View::Worktree).expect("scan fixture");
    assert_eq!(report.findings.len(), 1);
    assert_eq!(report.findings[0].actual, "0.1.0");
    let _ = std::fs::remove_dir_all(temp);
}

#[test]
fn remotes_view_sees_a_provider_bump_the_pinned_trees_hide() {
    // The failure this view exists for: a provider publishes a break on its
    // default branch while every gitlink-pinned checkout still satisfies the
    // consumer's requirement, so the working-tree scan is clean. The fixture
    // keeps origin/HEAD visible, matching a hosted submodule checkout.
    let temp = scratch("remotes");
    let root = temp.join("atlas");

    // Provider history: 0.5.0 (the pin) then 0.6.0 (the published tip).
    let provider_upstream = temp.join("provider-upstream");
    std::fs::create_dir_all(&provider_upstream).expect("provider upstream");
    git(&provider_upstream, &["init", "-b", "main"]);
    write_package(&provider_upstream, "provider", "0.5.0");
    git(&provider_upstream, &["add", "."]);
    git(&provider_upstream, &["commit", "-m", "0.5.0"]);
    let pinned = git(&provider_upstream, &["rev-parse", "HEAD"]).expect("pinned sha");
    write_package(&provider_upstream, "provider", "0.6.0");
    git(&provider_upstream, &["add", "."]);
    git(&provider_upstream, &["commit", "-m", "0.6.0"]);

    // Consumer expects ^0.5.0 and is not swept.
    let consumer_upstream = temp.join("consumer-upstream");
    std::fs::create_dir_all(&consumer_upstream).expect("consumer upstream");
    git(&consumer_upstream, &["init", "-b", "main"]);
    std::fs::write(
        consumer_upstream.join("Cargo.toml"),
        "[package]\nname = \"consumer\"\nversion = \"0.1.0\"\n[dependencies]\nprovider = { package = \"provider\", version = \"0.5.0\", git = \"https://example/provider\" }\n",
    )
    .expect("consumer manifest");
    git(&consumer_upstream, &["add", "."]);
    git(&consumer_upstream, &["commit", "-m", "consumer"]);

    std::fs::create_dir_all(root.join("repos")).expect("repos dir");
    std::fs::write(
        root.join(".gitmodules"),
        "[submodule \"repos/provider\"]\n\tpath = repos/provider\n\turl = https://example/provider\n\n[submodule \"repos/consumer\"]\n\tpath = repos/consumer\n\turl = https://example/consumer\n",
    )
    .expect("gitmodules");

    // Both members are gitlink-shaped: fetch the tip, retain origin/HEAD, and
    // check out the immutable revision the meta-repository records.
    let provider = checkout_member(&root, "provider", &provider_upstream, &pinned);
    let _consumer = checkout_member(&root, "consumer", &consumer_upstream, "origin/main");

    // The recorded state is coherent: the pinned provider satisfies ^0.5.0.
    let worktree = scan_atlas(&root, View::Worktree).expect("worktree scan");
    assert_eq!(
        worktree.findings.len(),
        0,
        "the pinned trees satisfy the requirement, so the working-tree view is clean"
    );
    assert_eq!(worktree.stale.len(), 1, "the provider movement is reported");

    // The worktree view is literal: local manifest changes are inputs, even
    // though remote movement alone never replaces the checked-out content.
    write_package(&provider, "provider", "0.7.0");
    let dirty = scan_atlas(&root, View::Worktree).expect("dirty worktree scan");
    assert_eq!(dirty.findings.len(), 1);
    assert_eq!(dirty.findings[0].actual, "0.7.0");
    assert_eq!(dirty.findings[0].required, "0.5.0");

    // The published state is not: the provider now publishes 0.6.0.
    let remotes = scan_atlas(&root, View::Remotes).expect("remotes scan");
    assert!(
        remotes.unmeasured.is_empty(),
        "both members must resolve: {:?}",
        remotes.unmeasured
    );
    assert_eq!(
        remotes.findings.len(),
        1,
        "the provider bump must be reported"
    );
    assert_eq!(remotes.findings[0].package, "provider");
    assert_eq!(remotes.findings[0].actual, "0.6.0");
    assert!(remotes.has_defect());

    let _ = std::fs::remove_dir_all(&temp);
}

fn write_package(repo: &Path, name: &str, version: &str) {
    std::fs::write(
        repo.join("Cargo.toml"),
        format!("[package]\nname = \"{name}\"\nversion = \"{version}\"\n"),
    )
    .expect("package manifest");
}

/// A local path usable as a git remote URL on Windows (forward slashes).
fn file_url(path: &Path) -> String {
    path.to_string_lossy().replace('\\', "/")
}

fn checkout_member(root: &Path, name: &str, upstream: &Path, revision: &str) -> PathBuf {
    let member = root.join("repos").join(name);
    std::fs::create_dir_all(&member).expect("member dir");
    git(&member, &["init", "-b", "main"]).expect("initialize member");
    git(&member, &["remote", "add", "origin", &file_url(upstream)]).expect("add member origin");
    git(&member, &["fetch", "--quiet", "origin", "main"]).expect("fetch member origin");
    git(
        &member,
        &[
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/main",
        ],
    )
    .expect("set member origin/HEAD");
    assert_eq!(
        git(&member, &["symbolic-ref", "refs/remotes/origin/HEAD"],).as_deref(),
        Some("refs/remotes/origin/main")
    );
    git(&member, &["checkout", "--quiet", "--detach", revision])
        .expect("check out recorded member revision");
    member
}

#[test]
fn read_manifest_uses_an_explicitly_selected_revision() {
    // The remote view supplies a commit explicitly. The reader must use that
    // commit, while an empty revision map keeps the worktree view on disk.
    let temp = scratch("origin-read");
    let upstream = temp.join("upstream");
    std::fs::create_dir_all(&upstream).expect("upstream dir");
    git(&upstream, &["init", "-b", "main"]);
    write_git_member(&upstream, "0.4.0");
    git(&upstream, &["add", "."]);
    git(&upstream, &["commit", "-m", "bump to 0.4.0"]);

    // Clone at 0.4.0, then advance origin to 0.5.0 so the checkout is
    // behind its own bump.
    let member = temp.join("repos").join("member");
    std::fs::create_dir_all(temp.join("repos")).expect("repos dir");
    clone(&upstream, &member);
    write_git_member(&upstream, "0.5.0");
    git(&upstream, &["add", "."]);
    git(&upstream, &["commit", "-m", "bump to 0.5.0"]);
    git(&member, &["fetch", "--quiet", "origin"]);
    let origin_commit = git(&member, &["rev-parse", "origin/main"]).expect("origin tip");

    let mut manifests = Vec::new();
    remote::read_manifests(
        &member,
        &origin_commit,
        &temp,
        &mut manifests,
        &mut gpu::GpuStack::default(),
    )
    .expect("remote manifests");
    assert_eq!(manifests[0].package_version.as_deref(), Some("0.5.0"));

    let parsed = parse_manifest(&member.join("Cargo.toml"), &temp).expect("worktree manifest");
    assert_eq!(parsed.package_version.as_deref(), Some("0.4.0"));

    let _ = std::fs::remove_dir_all(&temp);
}

fn git(repo: &Path, args: &[&str]) -> Option<String> {
    Command::new("git")
        .arg("-C")
        .arg(repo)
        .arg("-c")
        .arg("user.email=guard@atlas.test")
        .arg("-c")
        .arg("user.name=Guard Test")
        .args(args)
        .output()
        .ok()
        .filter(|out| out.status.success())
        .map(|out| String::from_utf8_lossy(&out.stdout).trim().to_owned())
}

fn clone(from: &Path, to: &Path) {
    assert!(
        Command::new("git")
            .args(["clone", "--quiet"])
            .arg(from)
            .arg(to)
            .output()
            .is_ok_and(|out| out.status.success()),
        "git clone {from:?} -> {to:?} failed"
    );
}

fn scratch(name: &str) -> PathBuf {
    let root = std::env::temp_dir().join(format!(
        "atlas-version-coherence-{name}-{}-{:?}",
        std::process::id(),
        std::thread::current().id()
    ));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(&root).expect("scratch root");
    root
}

fn write_git_member(repo: &Path, version: &str) {
    std::fs::write(
        repo.join("Cargo.toml"),
        format!(
            "[workspace]\nmembers = [\".\"]\n[workspace.package]\nversion = \"{version}\"\n[package]\nname = \"member\"\nversion = \"{version}\"\n"
        ),
    )
    .expect("member manifest");
}

#[test]
fn a_package_name_shared_by_two_members_is_not_ambiguous() {
    // Every member carries an `xtask`, and their versions drift. The name
    // alone does not identify a package -- the member does -- so a scan
    // that treated a shared name as one package refused the whole stack
    // over a maintenance binary no consumer depends on.
    let temp =
        std::env::temp_dir().join(format!("atlas-version-shared-name-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&temp);
    for (member, version) in [("alpha", "0.1.0"), ("beta", "0.1.1")] {
        std::fs::create_dir_all(temp.join(format!("repos/{member}/xtask")))
            .expect("member directory");
        std::fs::write(
            temp.join(format!("repos/{member}/Cargo.toml")),
            "[workspace]\nmembers = [\"xtask\"]\n",
        )
        .expect("member root manifest");
        std::fs::write(
            temp.join(format!("repos/{member}/xtask/Cargo.toml")),
            format!("[package]\nname = \"xtask\"\nversion = \"{version}\"\npublish = false\n"),
        )
        .expect("xtask manifest");
    }
    std::fs::write(
            temp.join(".gitmodules"),
            "[submodule \"repos/alpha\"]\n\tpath = repos/alpha\n[submodule \"repos/beta\"]\n\tpath = repos/beta\n",
        )
        .expect("gitmodules");

    let report = scan_atlas(&temp, View::Worktree).expect("scan fixture");
    assert!(
        report.findings.is_empty(),
        "a shared package name is not a coherence defect: {:?}",
        report.findings
    );
    let _ = std::fs::remove_dir_all(temp);
}

#[test]
fn two_versions_of_one_package_in_one_member_still_refuse() {
    // The member does not disambiguate a name inside itself: one member
    // declaring one package name at two versions is a real defect.
    let temp = std::env::temp_dir().join(format!(
        "atlas-version-one-member-two-versions-{}",
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&temp);
    std::fs::create_dir_all(temp.join("repos/alpha")).expect("member directory");
    std::fs::write(
        temp.join("repos/alpha/Cargo.toml"),
        "[workspace]\nmembers = [\"first\", \"second\"]\n",
    )
    .expect("member root manifest");
    for (directory, version) in [("first", "0.1.0"), ("second", "0.1.1")] {
        std::fs::create_dir_all(temp.join(format!("repos/alpha/{directory}")))
            .expect("member directory");
        std::fs::write(
            temp.join(format!("repos/alpha/{directory}/Cargo.toml")),
            format!("[package]\nname = \"alpha-core\"\nversion = \"{version}\"\n"),
        )
        .expect("package manifest");
    }
    std::fs::write(
        temp.join(".gitmodules"),
        "[submodule \"repos/alpha\"]\n\tpath = repos/alpha\n",
    )
    .expect("gitmodules");

    let error = scan_atlas(&temp, View::Worktree).expect_err("two versions refuse");
    let message = format!("{error:?}");
    assert!(
        message.contains("alpha-core"),
        "the refusal names the package: {message}"
    );
    let _ = std::fs::remove_dir_all(temp);
}

#[test]
fn gpu_stack_tracks_selected_revisions_and_registry_requirements() {
    let temp = scratch("gpu-lines");
    let root = temp.join("atlas");
    std::fs::create_dir_all(root.join("repos")).expect("fixture");
    let mut modules = String::new();
    let lock = |backend: &str, graphics: &str| {
        format!(
            "version = 4\n[[package]]\nname='hephaestus-wgpu'\nversion='{backend}'\n[[package]]\nname='wgpu'\nversion='{graphics}'\n"
        )
    };
    for (member, backend, graphics) in [
        ("hephaestus", "0.32.0", "30.0.1"),
        ("consumer", "0.30.1", "0.20.1"),
    ] {
        let upstream = temp.join(format!("{member}-upstream"));
        std::fs::create_dir_all(&upstream).expect("upstream");
        git(&upstream, &["init", "-b", "main"]);
        std::fs::write(upstream.join("Cargo.toml"), format!(
            "[workspace]\n[workspace.dependencies]\nbackend = {{ package='hephaestus-wgpu', version='{backend}' }}\n"
        )).expect("manifest");
        std::fs::write(upstream.join("Cargo.lock"), lock(backend, graphics)).expect("lock");
        git(&upstream, &["add", "."]);
        git(&upstream, &["commit", "-m", "fixture"]);
        checkout_member(&root, member, &upstream, "origin/main");
        write!(
            modules,
            "[submodule \"repos/{member}\"]\npath = repos/{member}\n\n"
        )
        .expect("fixture modules");
    }
    std::fs::write(root.join(".gitmodules"), modules).expect("members");
    let consumer = root.join("repos/consumer");
    std::fs::write(consumer.join("Cargo.lock"), lock("0.32.1", "30.2.0")).expect("aligned lock");
    let stale = scan_atlas(&root, View::Worktree).expect("scan stale declaration");
    assert_eq!(stale.findings.len(), 1);
    assert_eq!(stale.findings[0].dependency, "backend");
    std::fs::write(
        consumer.join("Cargo.toml"),
        "[dependencies]\nbackend = { package = 'hephaestus-wgpu', version = '^0.32' }\n",
    )
    .expect("aligned manifest");
    assert!(
        !scan_atlas(&root, View::Worktree)
            .expect("aligned scan")
            .has_defect()
    );
    let remote = scan_atlas(&root, View::Remotes).expect("scan published pins");
    assert_eq!(remote.findings.len(), 2);
    assert!(
        remote
            .findings
            .iter()
            .all(|f| f.manifest == "repos/consumer/Cargo.lock")
    );
    let duplicate = lock("0.32.1", "30.2.0") + "[[package]]\nname='wgpu'\nversion='0.20.1'\n";
    std::fs::write(consumer.join("Cargo.lock"), duplicate).expect("duplicate");
    assert_eq!(
        scan_atlas(&root, View::Worktree)
            .expect("duplicate scan")
            .findings
            .len(),
        1
    );
    std::fs::remove_dir_all(temp).expect("remove fixture");
}
