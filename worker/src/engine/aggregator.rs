use crate::contracts::{ManifestSubtask, SubtaskResult, TestCaseResult, TestGroupResult, Verdict};

#[derive(Debug, Clone, PartialEq)]
pub struct AggregatedGrade {
    pub verdict: Verdict,
    pub raw_score: f64,
    pub subtask_results: Vec<SubtaskResult>,
}

pub fn normalize_ioi_score(earned_points: f64, total_points: f64, max_score: f64) -> f64 {
    if !earned_points.is_finite()
        || !total_points.is_finite()
        || !max_score.is_finite()
        || total_points <= 0.0
        || max_score <= 0.0
    {
        return 0.0;
    }
    let scaled = (earned_points / total_points) * max_score;
    let rounded = (scaled * 100.0).round() / 100.0;
    rounded.clamp(0.0, max_score)
}

pub fn aggregate_subtasks_min(
    subtasks: &[ManifestSubtask],
    test_groups: &[TestGroupResult],
    max_score: f64,
) -> AggregatedGrade {
    let mut subtask_results = Vec::with_capacity(subtasks.len());
    let mut earned_points = 0.0;
    let mut total_points = 0.0;
    let mut overall_verdict = Verdict::Ac;

    for st in subtasks {
        total_points += st.points;
        let mut st_verdict = Verdict::Ac;
        let mut st_min_score = st.points;
        let mut has_cases = false;

        for group in test_groups {
            for tc in &group.test_case_results {
                if tc.subtask_ids.contains(&st.id) {
                    has_cases = true;
                    if tc.verdict > st_verdict {
                        st_verdict = tc.verdict;
                    }
                    let tc_score = resolve_case_score_against_full(tc, st.points);
                    if tc_score < st_min_score {
                        st_min_score = tc_score;
                    }
                }
            }
        }

        let passed = has_cases && matches!(st_verdict, Verdict::Ac | Verdict::Ok);
        let st_score = if passed {
            ((st_min_score * 100.0).round() / 100.0).clamp(0.0, st.points)
        } else {
            0.0
        };
        earned_points += st_score;

        if st_verdict > overall_verdict {
            overall_verdict = st_verdict;
        }

        subtask_results.push(SubtaskResult {
            subtask_id: st.id,
            verdict: st_verdict,
            score: st_score,
        });
    }

    AggregatedGrade {
        verdict: overall_verdict,
        raw_score: normalize_ioi_score(earned_points, total_points, max_score),
        subtask_results,
    }
}

pub fn aggregate_batch_sum(test_groups: &[TestGroupResult], max_score: f64) -> AggregatedGrade {
    let official_cases: Vec<&TestCaseResult> = test_groups
        .iter()
        .filter(|group| group.test_group_id != 0)
        .flat_map(|group| group.test_case_results.iter())
        .collect();

    if official_cases.is_empty() {
        return AggregatedGrade {
            verdict: Verdict::Ac,
            raw_score: 0.0,
            subtask_results: Vec::new(),
        };
    }

    let full_case_points = max_score / (official_cases.len() as f64);
    let mut earned = 0.0;
    let mut overall_verdict = Verdict::Ac;

    for tc in &official_cases {
        if tc.verdict > overall_verdict {
            overall_verdict = tc.verdict;
        }
        earned += resolve_case_score_against_full(tc, full_case_points);
    }

    AggregatedGrade {
        verdict: overall_verdict,
        raw_score: normalize_ioi_score(earned, max_score, max_score),
        subtask_results: Vec::new(),
    }
}

pub fn aggregate_icpc(test_groups: &[TestGroupResult], max_score: f64) -> AggregatedGrade {
    let mut has_official = false;
    let mut overall_verdict = Verdict::Ac;

    for group in test_groups {
        if group.test_group_id == 0 {
            continue;
        }
        for tc in &group.test_case_results {
            has_official = true;
            if tc.verdict > overall_verdict {
                overall_verdict = tc.verdict;
            }
        }
    }

    let passed = has_official && matches!(overall_verdict, Verdict::Ac | Verdict::Ok);
    AggregatedGrade {
        verdict: if has_official {
            overall_verdict
        } else {
            Verdict::Se
        },
        raw_score: if passed { max_score } else { 0.0 },
        subtask_results: Vec::new(),
    }
}

fn resolve_case_score_against_full(tc: &TestCaseResult, full_points: f64) -> f64 {
    match tc.verdict {
        Verdict::Ac => full_points,
        Verdict::Ok => parse_case_ok_score(&tc.score, full_points),
        _ => 0.0,
    }
}

fn parse_case_ok_score(score_str: &str, full_points: f64) -> f64 {
    let trimmed = score_str.trim();
    if trimmed == "*" {
        return full_points;
    }
    if let Some(pct_raw) = trimmed.strip_suffix('%') {
        if let Ok(pct) = pct_raw.parse::<f64>() {
            if pct.is_finite() {
                return (full_points * (pct / 100.0)).clamp(0.0, full_points);
            }
        }
        return 0.0;
    }
    if let Ok(pts) = trimmed.parse::<f64>() {
        if pts.is_finite() {
            return pts.max(0.0);
        }
    }
    0.0
}
