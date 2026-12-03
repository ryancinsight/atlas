use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::CheckoutError;
use crate::git;

mod index;

pub(super) struct Provider {
    pub(super) url: String,
    pub(super) revision: String,
}

pub(super) fn load<'a>(
    atlas_root: &Path,
    atlas_revision: &str,
    names: impl Iterator<Item = &'a str>,
) -> Result<BTreeMap<&'a str, Provider>, CheckoutError> {
    let mut names = names.peekable();
    let Some(&first) = names.peek() else {
        return Ok(BTreeMap::new());
    };
    let tree = git::stdout(
        atlas_root,
        "locate Atlas provider gitlinks",
        ["ls-tree", "-z", atlas_revision, "--", "repos/"],
    )?;
    let pins = index::gitlinks(&tree);
    if !pins.contains_key(first.as_bytes()) {
        return Err(CheckoutError::UnknownProvider(first.to_owned()));
    }
    let config = git::stdout(
        atlas_root,
        "read Atlas provider URLs",
        [
            "config",
            "--null",
            "--blob",
            &format!("{atlas_revision}:.gitmodules"),
            "--list",
        ],
    )?;
    let urls = index::urls(&config);

    names
        .map(|name| {
            let pin = pins
                .get(name.as_bytes())
                .ok_or_else(|| CheckoutError::UnknownProvider(name.to_owned()))?;
            let revision = git::text(pin.to_vec(), "read Atlas provider gitlink")?;
            let url = urls
                .get(name.as_bytes())
                .map(|url| git::text(url.to_vec(), "read Atlas provider URL"))
                .transpose()?
                .filter(|url| !url.is_empty())
                .ok_or_else(|| CheckoutError::MissingProviderUrl(name.to_owned()))?;
            Ok((name, Provider { url, revision }))
        })
        .collect()
}

pub(super) fn materialize_provider(path: &Path, provider: &Provider) -> Result<(), CheckoutError> {
    reject_symlink(path)?;
    materialize(path, &provider.url, &provider.revision)
}

pub(super) fn materialize(path: &Path, remote: &str, revision: &str) -> Result<(), CheckoutError> {
    if path.exists() {
        let current = git::output(
            path,
            "read existing checkout revision",
            ["rev-parse", "HEAD"],
        )?;
        if current != revision {
            return Err(CheckoutError::RevisionMismatch {
                path: path.to_path_buf(),
                expected: revision.to_owned(),
                actual: current,
            });
        }
        return ensure_clean(path);
    }

    std::fs::create_dir_all(path).map_err(|source| CheckoutError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    git::run(path, "initialize checkout", ["init", "--quiet"])?;
    git::run(
        path,
        "configure checkout remote",
        ["remote", "add", "origin", remote],
    )?;
    git::run(
        path,
        "fetch exact checkout revision",
        ["fetch", "--depth", "1", "origin", revision],
    )?;
    git::run(
        path,
        "check out fetched revision",
        ["checkout", "--detach", "--quiet", "FETCH_HEAD"],
    )
}

fn reject_symlink(path: &Path) -> Result<(), CheckoutError> {
    let metadata = match std::fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(source) => {
            return Err(CheckoutError::Io {
                path: path.to_path_buf(),
                source,
            });
        }
    };
    if metadata.file_type().is_symlink() {
        Err(CheckoutError::SymlinkedCheckout(path.to_path_buf()))
    } else {
        Ok(())
    }
}

fn ensure_clean(path: &Path) -> Result<(), CheckoutError> {
    let status = git::output(
        path,
        "inspect checkout cleanliness",
        ["status", "--porcelain"],
    )?;
    if status.is_empty() {
        Ok(())
    } else {
        Err(CheckoutError::DirtyCheckout(PathBuf::from(path)))
    }
}
