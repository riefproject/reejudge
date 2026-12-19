pub mod custom;
pub mod diff;
pub mod float_epsilon;

use crate::contracts::{CheckerType, Verdict};
use crate::error::WorkerError;

#[derive(Debug, Clone, PartialEq)]
pub struct CheckerOutcome {
    pub verdict: Verdict,
    pub score_str: String,
    pub custom_points: Option<f64>,
    pub custom_percent: Option<f64>,
}

impl CheckerOutcome {
    pub fn accepted() -> Self {
        Self {
            verdict: Verdict::Ac,
            score_str: "*".to_string(),
            custom_points: None,
            custom_percent: None,
        }
    }

    pub fn wrong_answer() -> Self {
        Self {
            verdict: Verdict::Wa,
            score_str: "0".to_string(),
            custom_points: None,
            custom_percent: None,
        }
    }

    pub fn system_error() -> Self {
        Self {
            verdict: Verdict::Se,
            score_str: "0".to_string(),
            custom_points: None,
            custom_percent: None,
        }
    }

    pub fn ok_points(points: f64) -> Self {
        Self {
            verdict: Verdict::Ok,
            score_str: format_score_number(points),
            custom_points: Some(points),
            custom_percent: None,
        }
    }

    pub fn ok_percent(percent: f64) -> Self {
        Self {
            verdict: Verdict::Ok,
            score_str: format!("{}%", format_score_number(percent)),
            custom_points: None,
            custom_percent: Some(percent),
        }
    }
}

fn format_score_number(val: f64) -> String {
    if (val.fract()).abs() < 1e-9 {
        format!("{}", val.round() as i64)
    } else {
        format!("{val}")
    }
}

pub trait Checker: Send + Sync {
    fn check(
        &self,
        input: &[u8],
        expected: &[u8],
        actual: &[u8],
    ) -> Result<CheckerOutcome, WorkerError>;
}

pub fn build_builtin_checker(
    checker_type: CheckerType,
    float_epsilon: Option<f64>,
) -> Result<Box<dyn Checker>, WorkerError> {
    match checker_type {
        CheckerType::Diff => Ok(Box::new(diff::WhitespaceTolerantDiffChecker)),
        CheckerType::FloatEpsilon => {
            let eps = float_epsilon.ok_or_else(|| {
                WorkerError::Checker("float_epsilon is required for FLOAT_EPSILON checker".into())
            })?;
            Ok(Box::new(float_epsilon::FloatEpsilonChecker::new(eps)?))
        }
        CheckerType::CustomScorer => Err(WorkerError::Checker(
            "custom scorer requires custom checker runner".into(),
        )),
    }
}
