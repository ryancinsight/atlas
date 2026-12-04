use std::path::Path;

use super::counterbalanced::audit_counterbalanced;
use super::error::CheckError;
use super::model::{
    ReplicatedAudit, ReplicatedRegression, Replication, ReplicationUniverseMismatch,
};
use super::ordered::{Alignment, align};

/// Audits two phase-reversed, counterbalanced Criterion replications.
///
/// Each replication contains one baseline-first pair and one candidate-first
/// pair. Every pair must compare both revisions on the same machine and from
/// the same filesystem path. The two replications may execute serially on one
/// machine or as isolated pair jobs; the audit depends only on their four
/// retained comparison roots and cannot verify either provenance precondition.
///
/// A regression requires opposite-order agreement inside each replication and
/// agreement across both replications. Benchmark-universe differences,
/// missing estimates, and intervals below the family-wise confidence
/// requirement fail closed.
///
/// # Examples
///
/// ```no_run
/// use std::path::Path;
/// use atlas_criterion_gate::criterion::audit_replicated_counterbalanced;
///
/// let audit = audit_replicated_counterbalanced(
///     Path::new("target/criterion-first-baseline-first"),
///     Path::new("target/criterion-first-candidate-first"),
///     Path::new("target/criterion-second-baseline-first"),
///     Path::new("target/criterion-second-candidate-first"),
///     "atlas-base",
/// )?;
/// assert!(!audit.has_failures());
/// # Ok::<(), Box<dyn std::error::Error>>(())
/// ```
///
/// # Errors
///
/// Returns [`CheckError`] when any Criterion root or named baseline is absent,
/// filesystem traversal fails, or an estimate is malformed.
pub fn audit_replicated_counterbalanced(
    first_baseline_first_root: &Path,
    first_candidate_first_root: &Path,
    second_baseline_first_root: &Path,
    second_candidate_first_root: &Path,
    baseline_name: &str,
) -> Result<ReplicatedAudit, CheckError> {
    let first = audit_counterbalanced(
        first_baseline_first_root,
        first_candidate_first_root,
        baseline_name,
    )?;
    let second = audit_counterbalanced(
        second_baseline_first_root,
        second_candidate_first_root,
        baseline_name,
    )?;

    let replication_universe_mismatches = align(first.benchmarks, second.benchmarks, Ord::cmp)
        .filter_map(|entry| {
            let (benchmark, present_in) = match entry {
                Alignment::Left(benchmark) => (benchmark, Replication::First),
                Alignment::Right(benchmark) => (benchmark, Replication::Second),
                Alignment::Both(_, _) => return None,
            };
            Some(ReplicationUniverseMismatch {
                benchmark,
                present_in,
            })
        })
        .collect();

    let regressions = align(
        &first.audit.regressions,
        &second.audit.regressions,
        |left, right| left.benchmark.cmp(&right.benchmark),
    )
    .filter_map(|entry| match entry {
        Alignment::Both(first, second) => Some(ReplicatedRegression {
            benchmark: first.benchmark.clone(),
            first: first.clone(),
            second: second.clone(),
        }),
        _ => None,
    })
    .collect();

    Ok(ReplicatedAudit {
        first: first.audit,
        second: second.audit,
        regressions,
        replication_universe_mismatches,
    })
}
