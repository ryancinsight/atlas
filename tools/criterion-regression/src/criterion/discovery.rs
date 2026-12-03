use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Component, Path, PathBuf};

use super::error::CheckError;
use super::estimate::EstimateSet;
use super::model::RelativeMedianChange;

const ESTIMATES_FILE: &str = "estimates.json";

pub(super) struct Comparison {
    pub(super) benchmark: PathBuf,
    pub(super) change: Option<RelativeMedianChange>,
}

pub(super) fn discover(
    criterion_root: &Path,
    baseline_name: &str,
) -> Result<Vec<Comparison>, CheckError> {
    let directories = baseline_dirs(criterion_root, baseline_name)?;
    let mut buffer = Vec::new();
    directories
        .into_iter()
        .map(|mut directory| {
            let change = read_change(&mut directory, &mut buffer)?;
            let benchmark = match directory.strip_prefix(criterion_root) {
                Ok(relative) => relative.to_path_buf(),
                Err(_) => directory,
            };
            Ok(Comparison { benchmark, change })
        })
        .collect()
}

pub(super) fn count_baselines(
    criterion_root: &Path,
    baseline_name: &str,
) -> Result<usize, CheckError> {
    let mut directories = baseline_dirs(criterion_root, baseline_name)?;
    // Validate any retained comparisons in the same order as a full audit.
    let mut buffer = Vec::new();
    for directory in &mut directories {
        read_change(directory, &mut buffer)?;
    }
    Ok(directories.len())
}

fn baseline_dirs(criterion_root: &Path, baseline_name: &str) -> Result<Vec<PathBuf>, CheckError> {
    validate_baseline_name(baseline_name)?;
    if !criterion_root.is_dir() {
        return Err(CheckError::MissingCriterionRoot(
            criterion_root.to_path_buf(),
        ));
    }

    let mut benchmark_dirs = Vec::new();
    collect_baselines(
        &mut criterion_root.to_path_buf(),
        OsStr::new(baseline_name),
        &mut benchmark_dirs,
    )?;
    // Removing the same root prefix from every path preserves this order.
    benchmark_dirs.sort_unstable();

    if benchmark_dirs.is_empty() {
        return Err(CheckError::MissingBaseline {
            name: baseline_name.to_owned(),
            root: criterion_root.to_path_buf(),
        });
    }

    Ok(benchmark_dirs)
}

fn read_change(
    directory: &mut PathBuf,
    buffer: &mut Vec<u8>,
) -> Result<Option<RelativeMedianChange>, CheckError> {
    directory.push("change");
    directory.push(ESTIMATES_FILE);
    let change = directory
        .is_file()
        .then(|| read_estimate(directory, buffer))
        .transpose();
    directory.pop();
    directory.pop();
    change
}

pub(crate) fn validate_baseline_name(name: &str) -> Result<(), CheckError> {
    let mut components = Path::new(name).components();
    let is_one_normal_component =
        matches!(components.next(), Some(Component::Normal(_))) && components.next().is_none();

    if name.is_empty() || name.contains('\0') || !is_one_normal_component {
        return Err(CheckError::InvalidBaselineName(name.to_owned()));
    }

    Ok(())
}

fn collect_baselines(
    directory: &mut PathBuf,
    baseline_name: &OsStr,
    benchmark_dirs: &mut Vec<PathBuf>,
) -> Result<(), CheckError> {
    let entries = fs::read_dir(&*directory).map_err(|source| CheckError::Io {
        path: directory.clone(),
        source,
    })?;

    for entry in entries {
        let entry = entry.map_err(|source| CheckError::Io {
            path: directory.clone(),
            source,
        })?;
        let file_type = entry.file_type().map_err(|source| CheckError::Io {
            path: entry.path(),
            source,
        })?;

        if !file_type.is_dir() {
            continue;
        }

        let name = entry.file_name();
        directory.push(&name);
        if name == baseline_name {
            directory.push(ESTIMATES_FILE);
            let has_estimates = directory.is_file();
            directory.pop();
            if has_estimates {
                directory.pop();
                benchmark_dirs.push(directory.clone());
                continue;
            }
        }
        let result = collect_baselines(directory, baseline_name, benchmark_dirs);
        directory.pop();
        result?;
    }

    Ok(())
}

fn read_estimate(path: &Path, buffer: &mut Vec<u8>) -> Result<RelativeMedianChange, CheckError> {
    buffer.clear();
    File::open(path)
        .and_then(|mut file| file.read_to_end(buffer))
        .map_err(|source| CheckError::Io {
            path: path.to_path_buf(),
            source,
        })?;
    let estimate: EstimateSet =
        serde_json::from_slice(buffer).map_err(|source| CheckError::Json {
            path: path.to_path_buf(),
            source,
        })?;
    validate_estimate(path, &estimate)?;

    let interval = estimate.median.confidence_interval;
    Ok(RelativeMedianChange {
        point_estimate: estimate.median.point_estimate,
        lower_bound: interval.lower_bound,
        upper_bound: interval.upper_bound,
        confidence_level: interval.confidence_level,
    })
}

fn validate_estimate(path: &Path, estimate: &EstimateSet) -> Result<(), CheckError> {
    let interval = &estimate.median.confidence_interval;
    let values = [
        estimate.median.point_estimate,
        interval.lower_bound,
        interval.upper_bound,
        interval.confidence_level,
    ];

    if !values.iter().all(|value| value.is_finite()) {
        return Err(CheckError::InvalidEstimate {
            path: path.to_path_buf(),
            reason: "median change contains a non-finite value",
        });
    }
    if !(0.0..1.0).contains(&interval.confidence_level) {
        return Err(CheckError::InvalidEstimate {
            path: path.to_path_buf(),
            reason: "confidence level must be between zero and one",
        });
    }
    if interval.lower_bound > interval.upper_bound {
        return Err(CheckError::InvalidEstimate {
            path: path.to_path_buf(),
            reason: "confidence interval bounds are reversed",
        });
    }

    Ok(())
}
