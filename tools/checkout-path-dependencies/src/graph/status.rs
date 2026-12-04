//! Verify a reusable checkout from one machine-readable Git status.

use std::path::Path;

use crate::CheckoutError;
use crate::git;

const OPERATION: &str = "inspect existing checkout";

pub(super) fn verify(path: &Path, revision: &str) -> Result<(), CheckoutError> {
    let output = git::stdout(
        path,
        OPERATION,
        [
            "--no-optional-locks",
            "--git-dir=.git",
            "--work-tree=.",
            "status",
            "--porcelain=v2",
            "--branch",
            "--no-ahead-behind",
            "--untracked-files=normal",
            "-z",
        ],
    )?;
    verify_output(path, revision, &output)
}

fn verify_output(path: &Path, revision: &str, output: &[u8]) -> Result<(), CheckoutError> {
    let invalid_checkout = || CheckoutError::InvalidPath {
        path: path.to_path_buf(),
        requirement: "a Git checkout with a committed HEAD",
    };
    let records = output.strip_suffix(b"\0").ok_or_else(invalid_checkout)?;
    let mut oid = None;
    let mut dirty = false;
    for record in records.split(|&byte| byte == 0) {
        if let Some(head) = record.strip_prefix(b"# branch.oid ") {
            if oid.replace(head).is_some() {
                return Err(invalid_checkout());
            }
        } else if !record.starts_with(b"# ") {
            dirty = true;
        }
    }
    let actual = oid
        .filter(|head| matches!(head.len(), 40 | 64) && head.iter().all(u8::is_ascii_hexdigit))
        .ok_or_else(invalid_checkout)?;

    if actual != revision.as_bytes() {
        return Err(CheckoutError::RevisionMismatch {
            path: path.to_path_buf(),
            expected: revision.to_owned(),
            actual: String::from_utf8_lossy(actual).into_owned(),
        });
    }
    if dirty {
        return Err(CheckoutError::DirtyCheckout(path.to_path_buf()));
    }
    Ok(())
}
