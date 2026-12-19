use crate::checker::{Checker, CheckerOutcome};
use crate::error::WorkerError;

#[derive(Debug, Clone, Copy)]
pub struct FloatEpsilonChecker {
    epsilon: f64,
}

impl FloatEpsilonChecker {
    pub fn new(epsilon: f64) -> Result<Self, WorkerError> {
        if !epsilon.is_finite() || epsilon <= 0.0 {
            return Err(WorkerError::Checker(
                "float_epsilon must be finite and greater than 0".into(),
            ));
        }
        Ok(Self { epsilon })
    }

    fn floats_match(&self, expected: f64, actual: f64) -> bool {
        if !actual.is_finite() {
            return false;
        }
        let diff = (actual - expected).abs();
        if diff <= self.epsilon {
            return true;
        }
        diff / expected.abs().max(1.0) <= self.epsilon
    }
}

impl Checker for FloatEpsilonChecker {
    fn check(
        &self,
        _input: &[u8],
        expected: &[u8],
        actual: &[u8],
    ) -> Result<CheckerOutcome, WorkerError> {
        let exp_str = String::from_utf8_lossy(expected);
        let act_str = String::from_utf8_lossy(actual);

        let mut exp_tokens = exp_str.split_ascii_whitespace();
        let mut act_tokens = act_str.split_ascii_whitespace();

        loop {
            match (exp_tokens.next(), act_tokens.next()) {
                (None, None) => return Ok(CheckerOutcome::accepted()),
                (Some(_), None) | (None, Some(_)) => return Ok(CheckerOutcome::wrong_answer()),
                (Some(e_tok), Some(a_tok)) => {
                    if let Ok(e_val) = e_tok.parse::<f64>() {
                        if e_val.is_finite() {
                            let Ok(a_val) = a_tok.parse::<f64>() else {
                                return Ok(CheckerOutcome::wrong_answer());
                            };
                            if !self.floats_match(e_val, a_val) {
                                return Ok(CheckerOutcome::wrong_answer());
                            }
                            continue;
                        }
                    }
                    if e_tok != a_tok {
                        return Ok(CheckerOutcome::wrong_answer());
                    }
                }
            }
        }
    }
}
