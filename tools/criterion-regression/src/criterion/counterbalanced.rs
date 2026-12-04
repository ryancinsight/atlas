use std::path::{Path, PathBuf};

use super::discovery::{Comparison, count_baselines, discover};
use super::error::CheckError;
use super::model::{
    Audit, InsufficientConfidence, MeasurementOrder, MissingComparison, Regression,
    UniverseMismatch,
};
use super::ordered::{Alignment, align};

const FAMILY_WISE_ERROR_RATE: f64 = 0.05;

/// Returns the per-comparison confidence level required for a benchmark family.
///
/// Bonferroni's inequality bounds the probability of any false regression by
/// `m * alpha` for `m` benchmarks without assuming independence. A
/// counterbalanced regression is a subset of a confidence-interval miss in
/// either fixed order, so `alpha = 0.05 / m` controls family-wise error at 5%.
/// This is the simultaneous-interval construction specified by the
/// [NIST/SEMATECH handbook](https://www.itl.nist.gov/div898/handbook/prc/section4/prc463.htm).
///
/// # Examples
///
/// ```no_run
/// use std::path::Path;
/// use atlas_criterion_gate::criterion::required_confidence_level;
///
/// let confidence = required_confidence_level(
///     Path::new("target/criterion"),
///     "atlas-base",
/// )?;
/// println!("{confidence:.17}");
/// # Ok::<(), Box<dyn std::error::Error>>(())
/// ```
///
/// # Errors
///
/// Returns [`CheckError`] when the Criterion root or named baseline is absent.
pub fn required_confidence_level(
    criterion_root: &Path,
    baseline_name: &str,
) -> Result<f64, CheckError> {
    confidence_for_count(count_baselines(criterion_root, baseline_name)?)
}

pub(super) struct CounterbalancedAudit {
    pub(super) audit: Audit,
    pub(super) benchmarks: Vec<PathBuf>,
}

pub(super) fn audit_counterbalanced(
    baseline_first_root: &Path,
    candidate_first_root: &Path,
    baseline_name: &str,
) -> Result<CounterbalancedAudit, CheckError> {
    let baseline_first = discover(baseline_first_root, baseline_name)?;
    let candidate_first = discover(candidate_first_root, baseline_name)?;
    classify(baseline_first, candidate_first)
}

fn classify(
    baseline_first: Vec<Comparison>,
    candidate_first: Vec<Comparison>,
) -> Result<CounterbalancedAudit, CheckError> {
    let benchmark_count = align(&baseline_first, &candidate_first, |left, right| {
        left.benchmark.cmp(&right.benchmark)
    })
    .count();
    let required_confidence_level = confidence_for_count(benchmark_count)?;

    let mut benchmarks = Vec::with_capacity(benchmark_count);
    let mut universe_mismatches = Vec::new();
    let mut missing_comparisons = Vec::new();
    let mut insufficient_confidence = Vec::new();
    let mut regressions = Vec::new();
    let mut comparisons = 0;
    for row in align(baseline_first, candidate_first, |left, right| {
        left.benchmark.cmp(&right.benchmark)
    }) {
        let (benchmark, changes) = match row {
            Alignment::Left(row) => (row.benchmark, Err(MeasurementOrder::BaselineFirst)),
            Alignment::Right(row) => (row.benchmark, Err(MeasurementOrder::CandidateFirst)),
            Alignment::Both(left, right) => (left.benchmark, Ok((left.change, right.change))),
        };
        match changes {
            Err(order) => universe_mismatches.push(UniverseMismatch {
                benchmark: benchmark.clone(),
                present_in: order,
            }),
            Ok((forward, reverse)) => {
                record_missing(
                    &mut missing_comparisons,
                    &benchmark,
                    MeasurementOrder::BaselineFirst,
                    forward.is_none(),
                );
                record_missing(
                    &mut missing_comparisons,
                    &benchmark,
                    MeasurementOrder::CandidateFirst,
                    reverse.is_none(),
                );
                if let (Some(forward), Some(reverse)) = (forward, reverse) {
                    comparisons += 1;
                    record_confidence(
                        &mut insufficient_confidence,
                        &benchmark,
                        MeasurementOrder::BaselineFirst,
                        forward.confidence_level,
                        required_confidence_level,
                    );
                    record_confidence(
                        &mut insufficient_confidence,
                        &benchmark,
                        MeasurementOrder::CandidateFirst,
                        reverse.confidence_level,
                        required_confidence_level,
                    );
                    if forward.confidence_level >= required_confidence_level
                        && reverse.confidence_level >= required_confidence_level
                        && forward.lower_bound > 0.0
                        && reverse.upper_bound < 0.0
                    {
                        regressions.push(Regression {
                            benchmark: benchmark.clone(),
                            baseline_first: forward,
                            candidate_first: reverse,
                        });
                    }
                }
            }
        }
        benchmarks.push(benchmark);
    }

    Ok(CounterbalancedAudit {
        audit: Audit {
            comparisons,
            required_confidence_level,
            regressions,
            missing_comparisons,
            universe_mismatches,
            insufficient_confidence,
        },
        benchmarks,
    })
}

fn confidence_for_count(benchmark_count: usize) -> Result<f64, CheckError> {
    let count = u32::try_from(benchmark_count.max(1))
        .map_err(|_| CheckError::TooManyBenchmarks(benchmark_count))?;
    Ok(1.0 - FAMILY_WISE_ERROR_RATE / f64::from(count))
}

fn record_missing(
    missing: &mut Vec<MissingComparison>,
    benchmark: &Path,
    order: MeasurementOrder,
    is_missing: bool,
) {
    if is_missing {
        missing.push(MissingComparison {
            benchmark: benchmark.to_path_buf(),
            order,
        });
    }
}

fn record_confidence(
    insufficient: &mut Vec<InsufficientConfidence>,
    benchmark: &Path,
    order: MeasurementOrder,
    observed: f64,
    required: f64,
) {
    if observed < required {
        insufficient.push(InsufficientConfidence {
            benchmark: benchmark.to_path_buf(),
            order,
            observed,
            required,
        });
    }
}
