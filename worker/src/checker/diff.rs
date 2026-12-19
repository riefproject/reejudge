use std::io::{BufRead, Cursor};

use crate::checker::{Checker, CheckerOutcome};
use crate::error::WorkerError;

#[derive(Debug, Default, Clone, Copy)]
pub struct WhitespaceTolerantDiffChecker;

impl Checker for WhitespaceTolerantDiffChecker {
    fn check(
        &self,
        _input: &[u8],
        expected: &[u8],
        actual: &[u8],
    ) -> Result<CheckerOutcome, WorkerError> {
        let mut exp_reader = Cursor::new(expected);
        let mut act_reader = Cursor::new(actual);
        let mut exp_buf = Vec::new();
        let mut act_buf = Vec::new();

        loop {
            exp_buf.clear();
            act_buf.clear();
            let exp_n = exp_reader.read_until(b'\n', &mut exp_buf)?;
            let act_n = act_reader.read_until(b'\n', &mut act_buf)?;

            match (exp_n, act_n) {
                (0, 0) => return Ok(CheckerOutcome::accepted()),
                (0, _) => {
                    if !trim_line_end(&act_buf).is_empty() {
                        return Ok(CheckerOutcome::wrong_answer());
                    }
                }
                (_, 0) => {
                    if !trim_line_end(&exp_buf).is_empty() {
                        return Ok(CheckerOutcome::wrong_answer());
                    }
                }
                (_, _) => {
                    if trim_line_end(&exp_buf) != trim_line_end(&act_buf) {
                        return Ok(CheckerOutcome::wrong_answer());
                    }
                }
            }
        }
    }
}

fn trim_line_end(mut bytes: &[u8]) -> &[u8] {
    while let Some(&last) = bytes.last() {
        if matches!(last, b' ' | b'\t' | b'\r' | b'\n') {
            bytes = &bytes[..bytes.len() - 1];
        } else {
            break;
        }
    }
    bytes
}
