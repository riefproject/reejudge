use crate::contracts::{ManifestSubtask, SubtaskResult, TestGroupResult, Verdict};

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
        let mut has_cases = false;

        for group in test_groups {
            for tc in &group.test_case_results {
                if tc.subtask_ids.contains(&st.id) {
                    has_cases = true;
                    if tc.verdict > st_verdict {
                        st_verdict = tc.verdict;
                    }
                }
            }
        }

        let passed = has_cases && matches!(st_verdict, Verdict::Ac | Verdict::Ok);
        let st_score = if passed { st.points } else { 0.0 };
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
    let mut total_cases = 0u64;
    let mut passed_cases = 0u64;
    let mut overall_verdict = Verdict::Ac;

    for group in test_groups {
        if group.test_group_id == 0 {
            continue;
        }
        for tc in &group.test_case_results {
            total_cases += 1;
            if matches!(tc.verdict, Verdict::Ac | Verdict::Ok) {
                passed_cases += 1;
            }
            if tc.verdict > overall_verdict {
                overall_verdict = tc.verdict;
            }
        }
    }

    AggregatedGrade {
        verdict: overall_verdict,
        raw_score: normalize_ioi_score(passed_cases as f64, total_cases as f64, max_score),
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
