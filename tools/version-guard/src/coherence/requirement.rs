//! Cargo requirement evaluation through the `semver` crate.

use std::borrow::Cow;
use std::fmt;

use semver::{Version, VersionReq};
use serde::de::{SeqAccess, Visitor};
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::value::RawValue;

/// One requirement evaluation requested by a batch caller.
#[derive(Debug, Deserialize)]
pub struct RequirementInput {
    /// Caller-owned identity copied unchanged to the result.
    pub id: Box<RawValue>,
    /// Complete semantic version to evaluate.
    pub version: String,
    /// Cargo version requirement to evaluate.
    pub requirement: String,
}

/// Semantic result for one batch row.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RequirementOutcome {
    /// The version satisfies the requirement.
    Satisfied,
    /// The version does not satisfy the requirement.
    Unsatisfied,
    /// The version is not valid semantic-version syntax.
    InvalidVersion,
    /// The requirement is not valid Cargo requirement syntax.
    InvalidRequirement,
}

/// One ordered requirement evaluation result.
#[derive(Debug, Serialize)]
pub struct RequirementOutput {
    /// Caller-owned identity copied from the input row.
    pub id: Box<RawValue>,
    /// Typed semantic result.
    pub outcome: RequirementOutcome,
    /// Parser diagnostic for an invalid version or requirement.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

#[derive(Debug)]
pub(crate) enum RequirementError {
    Version(semver::Error),
    Requirement(semver::Error),
}

impl fmt::Display for RequirementError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Version(source) => write!(formatter, "invalid selected version: {source}"),
            Self::Requirement(source) => {
                write!(formatter, "invalid Cargo requirement: {source}")
            }
        }
    }
}

/// Evaluate rows in input order while preserving each caller identity.
#[must_use]
pub fn evaluate_requirements(rows: Vec<RequirementInput>) -> Vec<RequirementOutput> {
    rows.into_iter()
        .map(|row| evaluate_row(row.id, &row.version, &row.requirement))
        .collect()
}

/// Read a JSON batch, evaluating rows as they are decoded.
///
/// # Errors
///
/// Returns a JSON error if the input is not one complete array of requirement rows.
pub fn evaluate_requirements_json(
    input: &str,
) -> Result<Vec<RequirementOutput>, serde_json::Error> {
    let mut decoder = serde_json::Deserializer::from_str(input);
    let results = decoder.deserialize_seq(RequirementBatch)?;
    decoder.end()?;
    Ok(results)
}

struct RequirementBatch;

#[derive(Deserialize)]
#[serde(rename = "RequirementInput", expecting = "struct RequirementInput")]
struct BatchRow<'a> {
    id: Box<RawValue>,
    #[serde(borrow)]
    version: Cow<'a, str>,
    #[serde(borrow)]
    requirement: Cow<'a, str>,
}

impl<'de> Visitor<'de> for RequirementBatch {
    type Value = Vec<RequirementOutput>;

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("a sequence")
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut rows: A) -> Result<Self::Value, A::Error> {
        let mut results = Vec::new();
        while let Some(row) = rows.next_element::<BatchRow<'de>>()? {
            results.push(evaluate_row(row.id, &row.version, &row.requirement));
        }
        Ok(results)
    }
}

fn evaluate_row(id: Box<RawValue>, version: &str, requirement: &str) -> RequirementOutput {
    let (outcome, error) = match matches_requirement(requirement, version) {
        Ok(true) => (RequirementOutcome::Satisfied, None),
        Ok(false) => (RequirementOutcome::Unsatisfied, None),
        Err(RequirementError::Version(source)) => {
            (RequirementOutcome::InvalidVersion, Some(source.to_string()))
        }
        Err(RequirementError::Requirement(source)) => (
            RequirementOutcome::InvalidRequirement,
            Some(source.to_string()),
        ),
    };
    RequirementOutput { id, outcome, error }
}

pub(crate) fn matches_requirement(
    requirement: &str,
    actual: &str,
) -> Result<bool, RequirementError> {
    let actual = Version::parse(actual).map_err(RequirementError::Version)?;
    let requirement = VersionReq::parse(requirement).map_err(RequirementError::Requirement)?;
    Ok(requirement.matches(&actual))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cargo_requirement_forms_match_exactly() {
        let cases = [
            (">=0.46.1, <0.48", "0.48.0", false),
            ("<0.49", "0.48.0", true),
            ("0.8.0", "0.8.1", true),
            ("0.8.0", "0.9.0", false),
            ("0.0.3", "0.0.4", false),
            ("1.2", "1.9.0", true),
            ("~1.2.3", "1.2.9", true),
            ("~1.2.3", "1.3.0", false),
            ("=1.2.3", "1.2.3", true),
            ("1.2.*", "1.2.9", true),
            (">=1.2.3-alpha, <1.2.3", "1.2.3-alpha.2", true),
        ];
        for (requirement, version, expected) in cases {
            assert!(
                matches!(
                    matches_requirement(requirement, version),
                    Ok(actual) if actual == expected
                ),
                "unexpected result for {requirement} at {version}"
            );
        }
    }

    #[test]
    fn malformed_inputs_are_typed_without_interpreting_json_identity() {
        let rows: Vec<RequirementInput> = serde_json::from_str(
            r#"[{"id":18446744073709551617,"version":"1.2","requirement":"*"},{"id":18446744073709551618,"version":"1.2.3","requirement":"^1 || ^2"},{"id":{"$serde_json::private::Number":"123"},"version":"1.2.3","requirement":"*"},{"id":{"deep":[{"value":1.2300e+400}]},"version":"1.2.3","requirement":"*"}]"#,
        )
        .expect("invariant: static requirement rows are valid JSON");
        let results = evaluate_requirements(rows);
        assert_eq!(results[0].outcome, RequirementOutcome::InvalidVersion);
        assert_eq!(results[1].outcome, RequirementOutcome::InvalidRequirement);
        assert_eq!(results[2].outcome, RequirementOutcome::Satisfied);
        assert_eq!(results[3].outcome, RequirementOutcome::Satisfied);
        let expected = [
            "18446744073709551617",
            "18446744073709551618",
            r#"{"$serde_json::private::Number":"123"}"#,
            r#"{"deep":[{"value":1.2300e+400}]}"#,
        ];
        let output = serde_json::to_string(&results)
            .expect("invariant: requirement outputs contain valid raw JSON");
        for (row, expected) in results.iter().zip(expected) {
            assert_eq!(row.id.get(), expected);
            assert!(output.contains(&format!(r#""id":{expected}"#)));
        }
    }

    #[test]
    fn json_batch_matches_the_vector_api_and_rejects_a_malformed_tail() {
        let batch = r#"[{"id": { "values": [1.20e+03, 2] }, "version":"1.2.3","requirement":"^1"},{"id":"two","version":"bad","requirement":"bad"},{"id":"three","version":"\u0031.2.3","requirement":"\u005e1"}]"#;
        let from_rows = evaluate_requirements(
            serde_json::from_str(batch).expect("fixture contains a valid array of rows"),
        );
        let from_json = evaluate_requirements_json(batch).expect("batch syntax is valid");
        assert_eq!(
            serde_json::to_vec(&from_rows).expect("vector outcomes serialize"),
            serde_json::to_vec(&from_json).expect("JSON batch outcomes serialize"),
        );
        assert!(evaluate_requirements_json(&format!("{batch} []")).is_err());
        let malformed = format!("{}, null]", &batch[..batch.len() - 1]);
        assert_eq!(
            serde_json::from_str::<Vec<RequirementInput>>(&malformed)
                .expect_err("null is not a requirement row")
                .to_string(),
            evaluate_requirements_json(&malformed)
                .expect_err("null is not a batch row")
                .to_string(),
        );
    }
}
