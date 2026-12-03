//! Reads the gitlinks for a set of registered paths in one tree query.

use std::collections::HashMap;
use std::path::Path;

use super::run_git;
use crate::error::Error;

pub(super) fn read<'a>(
    git_dir: &Path,
    revision: Option<&'a str>,
    paths: impl IntoIterator<Item = &'a str>,
) -> Result<String, Error> {
    let mut args = vec![
        "--literal-pathspecs",
        "ls-tree",
        "-z",
        revision.unwrap_or("HEAD"),
        "--",
    ];
    args.extend(paths);
    run_git(git_dir, &args, "ls-tree")
}

pub(super) fn pins(output: &str) -> Result<HashMap<&str, &str>, Error> {
    let mut pins = HashMap::new();
    for entry in output.split_terminator('\0') {
        let (pin, path) = entry
            .split_once('\t')
            .and_then(|(identity, path)| Some((identity.split_ascii_whitespace().nth(2)?, path)))
            .ok_or_else(|| Error::GitExit {
                context: "ls-tree",
                code: 0,
                stderr: format!("unexpected ls-tree entry: {entry:?}"),
            })?;
        // Keep an ordinary tree or blob at a registered path visible to
        // the member's object check, where it is reported as a bad pin.
        pins.insert(path, pin);
    }
    Ok(pins)
}
