use std::path::Path;
use std::process::Command;

use crate::error::Error;

pub(super) fn command(repo: &Path) -> Command {
    let mut git = Command::new("git");
    git.arg("--no-pager").arg("-C").arg(repo);
    git
}

/// A failed Git query leaves the caller without a ref or a count.
pub(super) fn query(repo: &Path, args: &[&str]) -> Result<Option<String>, Error> {
    let output = command(repo).args(args).output()?;
    Ok(output
        .status
        .success()
        .then(|| String::from_utf8_lossy(&output.stdout).trim().to_owned()))
}
