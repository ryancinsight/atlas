//! Cargo requirement evaluation through the `semver` crate.

use std::borrow::Cow;
use std::fmt;

use semver::{Version, VersionReq};
use serde::de::{self, SeqAccess, Visitor};
use serde::ser::SerializeSeq;
use serde::{Deserialize, Deserializer, Serialize, Serializer};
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
pub struct RequirementOutput<Id = Box<RawValue>> {
    /// Caller-owned identity copied from the input row.
    pub id: Id,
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
    let mut results = Vec::new();
    visit_requirement_batch(input, |row| {
        results.push(evaluate_row(
            row.id.to_owned(),
            &row.version,
            &row.requirement,
        ));
        Ok(())
    })?;
    Ok(results)
}

/// Encode a complete JSON batch result and indicate whether any row has invalid semver.
///
/// # Errors
///
/// Returns a JSON error if the input is not exactly one array of requirement rows.
pub fn encode_requirement_batch(input: &str) -> Result<(Vec<u8>, bool), serde_json::Error> {
    // Stage the output until the decoder validates the closing bracket and EOF.
    let mut buffer = Vec::with_capacity(input.len());
    let mut serializer = serde_json::Serializer::new(&mut buffer);
    let mut output = serializer.serialize_seq(None)?;
    let mut invalid_semver = false;
    visit_requirement_batch(input, |row| {
        let result = evaluate_row(row.id, &row.version, &row.requirement);
        invalid_semver |= result.error.is_some();
        output.serialize_element(&result)
    })?;
    output.end()?;
    Ok((buffer, invalid_semver))
}

fn visit_requirement_batch<'a>(
    input: &'a str,
    visit: impl FnMut(BorrowedRequirement<'a>) -> Result<(), serde_json::Error>,
) -> Result<(), serde_json::Error> {
    let mut decoder = serde_json::Deserializer::from_str(input);
    decoder.deserialize_seq(RequirementBatch(visit))?;
    decoder.end()
}

#[derive(Deserialize)]
#[serde(rename = "RequirementInput", expecting = "struct RequirementInput")]
struct BorrowedRequirement<'a> {
    #[serde(borrow)]
    id: &'a RawValue,
    #[serde(borrow)]
    version: Cow<'a, str>,
    #[serde(borrow)]
    requirement: Cow<'a, str>,
}

struct RequirementBatch<F>(F);

impl<'de, F> Visitor<'de> for RequirementBatch<F>
where
    F: FnMut(BorrowedRequirement<'de>) -> Result<(), serde_json::Error>,
{
    type Value = ();

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("a sequence")
    }

    fn visit_seq<A: SeqAccess<'de>>(mut self, mut rows: A) -> Result<(), A::Error> {
        while let Some(row) = rows.next_element()? {
            (self.0)(row).map_err(de::Error::custom)?;
        }
        Ok(())
    }
}

fn evaluate_row<Id>(id: Id, version: &str, requirement: &str) -> RequirementOutput<Id> {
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
    fn batch_encoding_preserves_the_vector_contract() {
        let input = r#"[{"id": {"values": [1.20e+400, 2]}, "version":"1.2.3","requirement":"^1"},[null,"\u0031.2.3","\u005e2"],{"id":18446744073709551618,"version":"bad","requirement":"bad"},{"id":true,"version":"1.2.3","requirement":"bad"}]"#;
        let rows = serde_json::from_str(input).expect("fixture must decode");
        let expected = serde_json::to_vec(&evaluate_requirements(rows)).expect("rows must encode");
        assert_eq!(
            encode_requirement_batch(input).expect("batch must encode"),
            (expected, true)
        );
        assert_eq!(
            encode_requirement_batch(" [] \n").expect("empty batch must encode"),
            (b"[]".to_vec(), false)
        );
        assert!(encode_requirement_batch(&format!("{input} []")).is_err());
        let rows = input.trim_end_matches(']');
        let malformed = format!("{rows},null]");
        assert_eq!(
            serde_json::from_str::<Vec<RequirementInput>>(&malformed)
                .expect_err("null is not a requirement row")
                .to_string(),
            encode_requirement_batch(&malformed)
                .expect_err("null is not a batch row")
                .to_string(),
        );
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
