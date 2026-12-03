use std::ffi::OsStr;
use std::path::Path;
use std::process::Command;

use crate::CheckoutError;

pub(super) fn run<I, S>(
    directory: &Path,
    operation: &'static str,
    arguments: I,
) -> Result<(), CheckoutError>
where
    I: IntoIterator<Item = S>,
    S: AsRef<OsStr>,
{
    stdout(directory, operation, arguments).map(|_| ())
}

pub(super) fn output<I, S>(
    directory: &Path,
    operation: &'static str,
    arguments: I,
) -> Result<String, CheckoutError>
where
    I: IntoIterator<Item = S>,
    S: AsRef<OsStr>,
{
    text(stdout(directory, operation, arguments)?, operation)
}

pub(super) fn text(bytes: Vec<u8>, operation: &'static str) -> Result<String, CheckoutError> {
    String::from_utf8(bytes)
        .map(|text| text.trim().to_owned())
        .map_err(|source| CheckoutError::GitOutput { operation, source })
}

pub(super) fn stdout<I, S>(
    directory: &Path,
    operation: &'static str,
    arguments: I,
) -> Result<Vec<u8>, CheckoutError>
where
    I: IntoIterator<Item = S>,
    S: AsRef<OsStr>,
{
    let output = Command::new("git")
        .args(arguments)
        .current_dir(directory)
        .output()
        .map_err(|source| CheckoutError::Io {
            path: directory.to_path_buf(),
            source,
        })?;
    if output.status.success() {
        return Ok(output.stdout);
    }

    Err(CheckoutError::Git {
        operation,
        status: output.status,
        stderr: String::from_utf8_lossy(&output.stderr).into_owned(),
    })
}
