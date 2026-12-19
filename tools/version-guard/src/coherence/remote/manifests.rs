//! Read manifests directly from one member commit.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Component, Path, PathBuf};
use std::process::Stdio;
use std::thread;

use crate::error::Error;

use super::super::git;
use super::super::gpu::GpuStack;
use super::super::manifest::{ParsedManifest, parse_manifest_content};
use super::super::member::is_not_source_tree;

pub(in crate::coherence) fn read_manifests(
    member: &Path,
    commit: &str,
    atlas_root: &Path,
    manifests: &mut Vec<ParsedManifest>,
    gpu: &mut GpuStack,
) -> Result<(), Error> {
    let entries = manifest_entries_at(member, commit)?;
    if entries.is_empty() {
        return Ok(());
    }

    let mut child = git::command(member)
        .args(["--no-replace-objects", "cat-file", "--batch"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()?;
    let result: Result<(), Error> = (|| {
        let mut requests = child
            .stdin
            .take()
            .ok_or_else(|| io::Error::other("missing Git stdin"))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| io::Error::other("missing Git stdout"))?;
        let mut response = BufReader::new(stdout);
        let mut header = String::new();
        let mut blob = Vec::new();
        for (path, oid) in entries {
            writeln!(requests, "{oid}")?;
            read_blob(&mut response, &oid, &mut header, &mut blob).map_err(|error| {
                Error::Manifest {
                    path: path.display().to_string(),
                    message: format!("Git object {oid} at {commit}: {error}"),
                }
            })?;
            let content = String::from_utf8_lossy(&blob);
            if path.ends_with("Cargo.lock") {
                gpu.read_lock(&path, atlas_root, &content)?;
            } else {
                manifests.push(parse_manifest_content(&content, &path, atlas_root));
            }
        }
        Ok(())
    })();
    if result.is_err() {
        let _ = child.kill();
    }
    let status = child.wait();
    result?;
    let status = status?;
    if !status.success() {
        return Err(Error::Git {
            command: format!("git -C {} cat-file --batch", member.display()),
            stderr: format!("batch process returned {status}"),
        });
    }
    Ok(())
}

fn manifest_entries_at(member: &Path, commit: &str) -> Result<Vec<(PathBuf, Box<str>)>, Error> {
    let mut git = git::command(member)
        .arg("--no-replace-objects")
        .args(["ls-tree", "-r", "-z", "--full-tree", commit])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let mut stdout = BufReader::new(
        git.stdout
            .take()
            .ok_or_else(|| io::Error::other("missing Git tree stdout"))?,
    );
    thread::scope(|scope| {
        // Drain stderr while reading stdout so either pipe can make progress.
        let entries = scope.spawn(move || {
            let entries = manifest_entries(member, &mut stdout);
            if entries.is_err() {
                // Let Git finish so its exit status takes precedence over malformed output.
                let _ = io::copy(&mut stdout, &mut io::sink());
            }
            entries
        });
        let listing = git.wait_with_output();
        let entries = entries.join();
        let listing = listing?;
        if !listing.status.success() {
            return Err(Error::Git {
                command: format!("git -C {} ls-tree {commit}", member.display()),
                stderr: String::from_utf8_lossy(&listing.stderr).into_owned(),
            });
        }
        entries.map_err(|_| io::Error::other("Git tree reader panicked"))?
    })
}

fn manifest_entries(
    member: &Path,
    listing: &mut impl BufRead,
) -> Result<Vec<(PathBuf, Box<str>)>, Error> {
    let mut entries = Vec::new();
    let mut buffer = Vec::new();
    while listing.read_until(0, &mut buffer)? != 0 {
        if let Some(entry) = manifest_entry(member, &buffer)? {
            entries.push(entry);
        }
        buffer.clear();
    }
    entries.sort_unstable_by(|left, right| left.0.cmp(&right.0));
    Ok(entries)
}

fn manifest_entry(member: &Path, record: &[u8]) -> Result<Option<(PathBuf, Box<str>)>, Error> {
    let record = record.strip_suffix(b"\0").unwrap_or(record);
    if record.is_empty() {
        return Ok(None);
    }
    let invalid = |message: &str| Error::Manifest {
        path: member.display().to_string(),
        message: message.to_owned(),
    };
    let separator = record
        .iter()
        .position(|&byte| byte == b'\t')
        .ok_or_else(|| invalid("missing path in Git tree entry"))?;
    let (metadata, tab_and_path) = record.split_at(separator);
    let raw_path = &tab_and_path[1..];
    if raw_path != b"Cargo.lock" && raw_path != b"Cargo.toml" && !raw_path.ends_with(b"/Cargo.toml")
    {
        return Ok(None);
    }
    let path = std::str::from_utf8(raw_path).map_err(|_| invalid("manifest path is not UTF-8"))?;
    let relative = Path::new(path);
    if relative.components().any(|component| {
            matches!(component, Component::Normal(name) if name.to_str().is_some_and(is_not_source_tree))
        }) {
            return Ok(None);
        }

    let metadata =
        std::str::from_utf8(metadata).map_err(|_| invalid("invalid Git tree metadata"))?;
    let mut fields = metadata.split_ascii_whitespace();
    let (mode, kind, oid) = (fields.next(), fields.next(), fields.next());
    let Some(oid) = oid.filter(|hash| hash.bytes().all(|byte| byte.is_ascii_hexdigit())) else {
        return Err(invalid("invalid manifest object ID in Git tree"));
    };
    if !matches!(mode, Some("100644" | "100755")) || kind != Some("blob") || fields.next().is_some()
    {
        return Err(Error::Manifest {
            path: member.join(relative).display().to_string(),
            message: String::from("expected a regular committed Cargo manifest"),
        });
    }
    Ok(Some((member.join(relative), oid.into())))
}

/// One size-framed response per request. Git hashes are sent on stdin so a
/// manifest's filename never becomes part of the batch protocol.
fn read_blob(
    response: &mut impl BufRead,
    oid: &str,
    header: &mut String,
    blob: &mut Vec<u8>,
) -> io::Result<()> {
    header.clear();
    response.read_line(header)?;
    let mut fields = header.split_ascii_whitespace();
    let (actual, kind, size) = (fields.next(), fields.next(), fields.next());
    let size = size.and_then(|size| size.parse::<u64>().ok());
    let Some(size) =
        size.filter(|_| actual == Some(oid) && kind == Some("blob") && fields.next().is_none())
    else {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("invalid Git blob header: {:?}", header.trim_end()),
        ));
    };
    blob.clear();
    (&mut *response).take(size).read_to_end(blob)?;
    if blob.len() as u64 != size {
        return Err(io::Error::new(
            io::ErrorKind::UnexpectedEof,
            "truncated Git blob",
        ));
    }
    let mut delimiter = [0];
    response.read_exact(&mut delimiter)?;
    if delimiter != *b"\n" {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "missing Git blob delimiter",
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tree_records_can_cross_buffer_boundaries() {
        let fixture = b"100644 blob bb\tcrates/multi\tline\nname/Cargo.toml\0\
                        100644 blob cc\t.cache/Cargo.toml\0\
                        100644 blob dd\tcrates/\xff/artifact\0\
                        100644 blob aa\tCargo.toml\0";
        let mut reader = BufReader::with_capacity(7, &fixture[..]);
        let path = Path::new("repo");
        let entries = manifest_entries(path, &mut reader).expect("tree records are valid");
        assert_eq!(
            entries,
            [
                (path.join("Cargo.toml"), "aa".into()),
                (
                    path.join("crates/multi\tline\nname/Cargo.toml"),
                    "bb".into()
                ),
            ]
        );
    }
}
