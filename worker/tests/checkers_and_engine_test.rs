use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;

use reejudge_worker::checker::diff::WhitespaceTolerantDiffChecker;
use reejudge_worker::checker::float_epsilon::FloatEpsilonChecker;
use reejudge_worker::checker::Checker;
use reejudge_worker::config::LanguagesConfig;
use reejudge_worker::contracts::{
    BundleManifest, CheckerType, JobLimits, JobScoring, LanguageCode, ManifestMode,
    ManifestSubtask, ManifestTestCase, ManifestTestGroup, ScoringStyle, Verdict,
};
use reejudge_worker::engine::aggregator::normalize_ioi_score;
use reejudge_worker::engine::batch::{BatchEngine, CustomRunRequest, GradeRequest};
use reejudge_worker::sandbox::fake::FakeSandboxFactory;
use reejudge_worker::sandbox::DEFAULT_OUTPUT_TRUNCATE_BYTES;
use tempfile::TempDir;

const BASE_TEST_LANGUAGES_TOML: &str = r#"
[languages.C]
source_filename = "main.c"
executable_filename = "main"
compiler = "cc"
compile_args = ["-std=c17", "-O2", "-o", "{output}", "{source}", "-lm"]
run_command = ["./{executable}"]
max_processes = 1
compile_processes = 16
pch_enabled = false

[languages.CPP20]
source_filename = "main.cpp"
executable_filename = "main"
compiler = "c++"
compile_args = ["-std=c++20", "-O2", "-o", "{output}", "{source}"]
run_command = ["./{executable}"]
max_processes = 1
compile_processes = 16
pch_enabled = false

[languages.PY312]
source_filename = "main.py"
executable_filename = "main.py"
compiler = "python3"
compile_args = ["-m", "py_compile", "{source}"]
run_command = ["python3", "{executable}"]
max_processes = 4
compile_processes = 8
pch_enabled = false
"#;

fn test_languages() -> Arc<LanguagesConfig> {
    Arc::new(
        LanguagesConfig::from_toml_str(BASE_TEST_LANGUAGES_TOML).expect("valid test languages"),
    )
}

fn test_languages_with_extra(extra: &str) -> Arc<LanguagesConfig> {
    let combined = format!("{BASE_TEST_LANGUAGES_TOML}\n{extra}");
    Arc::new(LanguagesConfig::from_toml_str(&combined).expect("valid extended test languages"))
}

fn default_limits() -> JobLimits {
    JobLimits {
        time_limit_ms: 1500,
        memory_limit_kb: 262_144,
        wall_time_limit_ms: 4000,
        compile_time_limit_ms: 10_000,
        compile_memory_limit_kb: 524_288,
    }
}

#[test]
fn diff_checker_tolerates_trailing_whitespace_crlf_and_trailing_blank_lines() {
    let checker = WhitespaceTolerantDiffChecker;

    let ok = checker
        .check(b"", b"1 2\n3 4\n", b"1 2   \r\n3 4\t \r\n\n  \n")
        .expect("diff ok");
    assert_eq!(ok.verdict, Verdict::Ac);

    let middle_diff = checker
        .check(b"", b"1\n\n2\n", b"1\n2\n")
        .expect("middle blank line differs");
    assert_eq!(middle_diff.verdict, Verdict::Wa);

    let content_diff = checker
        .check(b"", b"hello\n", b"world\n")
        .expect("content mismatch");
    assert_eq!(content_diff.verdict, Verdict::Wa);
}

#[test]
fn float_epsilon_checker_validates_abs_rel_and_rejects_nan_and_inf() {
    let checker = FloatEpsilonChecker::new(1e-6).expect("valid epsilon");

    assert_eq!(
        checker
            .check(b"", b"Case 1: 3.1415926\n", b"Case 1: 3.1415929\n")
            .expect("abs tol")
            .verdict,
        Verdict::Ac
    );
    assert_eq!(
        checker
            .check(b"", b"1000000.0\n", b"1000000.5\n")
            .expect("rel tol")
            .verdict,
        Verdict::Ac
    );
    assert_eq!(
        checker
            .check(b"", b"1.0\n", b"NaN\n")
            .expect("nan rejected")
            .verdict,
        Verdict::Wa
    );
    assert_eq!(
        checker
            .check(b"", b"1.0\n", b"inf\n")
            .expect("inf rejected")
            .verdict,
        Verdict::Wa
    );
    assert_eq!(
        checker
            .check(b"", b"1.0\n", b"-inf\n")
            .expect("neg inf rejected")
            .verdict,
        Verdict::Wa
    );
    assert_eq!(
        checker
            .check(b"", b"1.0\n", b"abc\n")
            .expect("non-numeric rejected")
            .verdict,
        Verdict::Wa
    );
}

#[test]
fn ioi_score_normalization_rounds_cleanly() {
    assert_eq!(normalize_ioi_score(70.0, 100.0, 10.0), 7.0);
    assert_eq!(normalize_ioi_score(1.0, 3.0, 100.0), 33.33);
    assert_eq!(normalize_ioi_score(0.0, 0.0, 100.0), 0.0);
}

#[tokio::test]
async fn batch_engine_subtask_skp_min_aggregator_and_normalization() {
    let work_tmp = TempDir::new().expect("temp dir");
    let bundle_dir = work_tmp.path().join("bundle");
    fs::create_dir_all(&bundle_dir).expect("mkdir bundle");

    fs::write(bundle_dir.join("p_sample_1.in"), b"1\n").expect("w");
    fs::write(bundle_dir.join("p_sample_1.out"), b"1\n").expect("w");
    fs::write(bundle_dir.join("p_1_1.in"), b"10\n").expect("w");
    fs::write(bundle_dir.join("p_1_1.out"), b"10\n").expect("w");
    fs::write(bundle_dir.join("p_1_2.in"), b"20\n").expect("w");
    fs::write(bundle_dir.join("p_1_2.out"), b"20\n").expect("w");
    fs::write(bundle_dir.join("p_2_1.in"), b"5\n").expect("w");
    fs::write(bundle_dir.join("p_2_1.out"), b"5\n").expect("w");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::BatchWithSubtasks,
        subtasks: vec![
            ManifestSubtask {
                id: 1,
                points: 30.0,
            },
            ManifestSubtask {
                id: 2,
                points: 70.0,
            },
        ],
        test_groups: vec![
            ManifestTestGroup {
                id: 0,
                test_cases: vec![ManifestTestCase {
                    case_index: 1,
                    input: "p_sample_1.in".into(),
                    output: "p_sample_1.out".into(),
                    subtask_ids: vec![0],
                }],
            },
            ManifestTestGroup {
                id: 1,
                test_cases: vec![
                    ManifestTestCase {
                        case_index: 1,
                        input: "p_1_1.in".into(),
                        output: "p_1_1.out".into(),
                        subtask_ids: vec![1],
                    },
                    ManifestTestCase {
                        case_index: 2,
                        input: "p_1_2.in".into(),
                        output: "p_1_2.out".into(),
                        subtask_ids: vec![1],
                    },
                ],
            },
            ManifestTestGroup {
                id: 2,
                test_cases: vec![ManifestTestCase {
                    case_index: 1,
                    input: "p_2_1.in".into(),
                    output: "p_2_1.out".into(),
                    subtask_ids: vec![2],
                }],
            },
        ],
        custom_scorer: None,
        communicator: None,
        graders: HashMap::new(),
    };

    let factory = Arc::new(FakeSandboxFactory::new(work_tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/nonexistent-pch"));

    // Fails when n == 10 (subtask 1 case 1), passes sample (1) and subtask 2 (5).
    let req = GradeRequest {
        language: LanguageCode::Py312,
        source_code: "n = int(input())\nprint(999 if n == 10 else n)\n".into(),
        limits: default_limits(),
        scoring: JobScoring {
            style: ScoringStyle::Ioi,
            max_score: 10.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir: bundle_dir.clone(),
        manifest: manifest.clone(),
    };

    let outcome = engine.grade_submission(0, &req).await.expect("grade");
    assert_eq!(outcome.verdict, Verdict::Wa);
    assert_eq!(outcome.raw_score, 7.0);
    assert_eq!(
        outcome.details.test_data_results[0].test_case_results[0].verdict,
        Verdict::Ac
    );
    assert_eq!(
        outcome.details.test_data_results[1].test_case_results[0].verdict,
        Verdict::Wa
    );
    assert_eq!(
        outcome.details.test_data_results[1].test_case_results[1].verdict,
        Verdict::Skp
    );
    assert!(outcome.details.test_data_results[1].test_case_results[1]
        .execution_result
        .is_none());
    assert_eq!(
        outcome.details.test_data_results[2].test_case_results[0].verdict,
        Verdict::Ac
    );
    assert_eq!(outcome.details.subtask_results[0].score, 0.0);
    assert_eq!(outcome.details.subtask_results[1].score, 70.0);

    // Syntax error produces CE.
    let mut ce_req = req;
    ce_req.source_code = "def broken(:\n".into();
    let ce_out = engine.grade_submission(0, &ce_req).await.expect("ce");
    assert_eq!(ce_out.verdict, Verdict::Ce);
    assert_eq!(ce_out.raw_score, 0.0);
    assert!(!ce_out.details.compilation_output.is_empty());
    assert!(ce_out.details.compilation_output.len() <= DEFAULT_OUTPUT_TRUNCATE_BYTES);
}

#[tokio::test]
async fn batch_engine_non_subtask_sum_vs_icpc_and_custom_run() {
    let work_tmp = TempDir::new().expect("temp dir");
    let bundle_dir = work_tmp.path().join("bundle");
    fs::create_dir_all(&bundle_dir).expect("mkdir");
    fs::write(bundle_dir.join("p_1.in"), b"1\n").expect("w");
    fs::write(bundle_dir.join("p_1.out"), b"1\n").expect("w");
    fs::write(bundle_dir.join("p_2.in"), b"2\n").expect("w");
    fs::write(bundle_dir.join("p_2.out"), b"2\n").expect("w");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Batch,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![
                ManifestTestCase {
                    case_index: 1,
                    input: "p_1.in".into(),
                    output: "p_1.out".into(),
                    subtask_ids: vec![-1],
                },
                ManifestTestCase {
                    case_index: 2,
                    input: "p_2.in".into(),
                    output: "p_2.out".into(),
                    subtask_ids: vec![-1],
                },
            ],
        }],
        custom_scorer: None,
        communicator: None,
        graders: HashMap::new(),
    };

    let factory = Arc::new(FakeSandboxFactory::new(work_tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/nonexistent-pch"));

    let ioi_req = GradeRequest {
        language: LanguageCode::Py312,
        source_code: "print(1)\n".into(),
        limits: default_limits(),
        scoring: JobScoring {
            style: ScoringStyle::Ioi,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir: bundle_dir.clone(),
        manifest: manifest.clone(),
    };
    let ioi_out = engine
        .grade_submission(0, &ioi_req)
        .await
        .expect("ioi batch");
    assert_eq!(ioi_out.verdict, Verdict::Wa);
    assert_eq!(ioi_out.raw_score, 50.0);
    assert_eq!(
        ioi_out.details.test_data_results[0].test_case_results[0].verdict,
        Verdict::Ac
    );
    assert_eq!(
        ioi_out.details.test_data_results[0].test_case_results[1].verdict,
        Verdict::Wa
    );

    let mut icpc_req = ioi_req;
    icpc_req.scoring.style = ScoringStyle::Icpc;
    let icpc_out = engine.grade_submission(0, &icpc_req).await.expect("icpc");
    assert_eq!(icpc_out.verdict, Verdict::Wa);
    assert_eq!(icpc_out.raw_score, 0.0);

    let crun_out = engine
        .run_custom(
            0,
            &CustomRunRequest {
                language: LanguageCode::Py312,
                source_code: "print('A' * 40000)\n".into(),
                custom_input: String::new(),
                limits: default_limits(),
            },
        )
        .await
        .expect("custom run");
    assert_eq!(crun_out.verdict, Verdict::Ok);
    assert_eq!(
        crun_out.result.stdout_text.len(),
        DEFAULT_OUTPUT_TRUNCATE_BYTES
    );
}

#[tokio::test]
async fn output_only_engine_grades_json_outputs_and_handles_missing_cases() {
    let work_tmp = TempDir::new().expect("temp dir");
    let bundle_dir = work_tmp.path().join("bundle");
    fs::create_dir_all(&bundle_dir).expect("mkdir");
    fs::write(bundle_dir.join("oo_1.in"), b"1\n").expect("w");
    fs::write(bundle_dir.join("oo_1.out"), b"10\n").expect("w");
    fs::write(bundle_dir.join("oo_2.in"), b"2\n").expect("w");
    fs::write(bundle_dir.join("oo_2.out"), b"20\n").expect("w");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::OutputOnly,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![
                ManifestTestCase {
                    case_index: 1,
                    input: "oo_1.in".into(),
                    output: "oo_1.out".into(),
                    subtask_ids: vec![-1],
                },
                ManifestTestCase {
                    case_index: 2,
                    input: "oo_2.in".into(),
                    output: "oo_2.out".into(),
                    subtask_ids: vec![-1],
                },
            ],
        }],
        custom_scorer: None,
        communicator: None,
        graders: HashMap::new(),
    };

    let factory = Arc::new(FakeSandboxFactory::new(work_tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/nonexistent-pch"));

    let partial_req = GradeRequest {
        language: LanguageCode::Py312,
        source_code: r#"{"oo_1.out":"10\n"}"#.into(),
        limits: default_limits(),
        scoring: JobScoring {
            style: ScoringStyle::Ioi,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir,
        manifest,
    };

    let out = engine
        .grade_output_only(0, &partial_req)
        .await
        .expect("output only");
    assert_eq!(out.compile_ms, 0);
    assert_eq!(out.execution_ms, 0);
    assert_eq!(out.verdict, Verdict::Wa);
    assert_eq!(out.raw_score, 50.0);
    assert_eq!(
        out.details.test_data_results[0].test_case_results[0].verdict,
        Verdict::Ac
    );
    assert_eq!(
        out.details.test_data_results[0].test_case_results[1].verdict,
        Verdict::Wa
    );
}

#[tokio::test]
async fn functional_engine_grades_python_grader_and_custom_run() {
    let work_tmp = TempDir::new().expect("temp dir");
    let bundle_dir = work_tmp.path().join("bundle");
    let grader_dir = bundle_dir.join("grader").join("py312");
    fs::create_dir_all(&grader_dir).expect("mkdir");
    fs::write(
        grader_dir.join("grader.py"),
        b"import sys\nfrom main import solve\na, b = map(int, sys.stdin.read().split())\nprint(solve(a, b))\n",
    )
    .expect("grader");
    fs::write(bundle_dir.join("f_1.in"), b"3 4\n").expect("in");
    fs::write(bundle_dir.join("f_1.out"), b"7\n").expect("out");

    let mut graders = HashMap::new();
    graders.insert(
        LanguageCode::Py312,
        vec!["grader/py312/grader.py".to_string()],
    );

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Functional,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "f_1.in".into(),
                output: "f_1.out".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: None,
        graders,
    };

    let factory = Arc::new(FakeSandboxFactory::new(work_tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/nonexistent-pch"));

    let req = GradeRequest {
        language: LanguageCode::Py312,
        source_code: "def solve(a, b):\n    return a + b\n".into(),
        limits: default_limits(),
        scoring: JobScoring {
            style: ScoringStyle::Ioi,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir: bundle_dir.clone(),
        manifest: manifest.clone(),
    };

    let out = engine
        .grade_functional(0, &req)
        .await
        .expect("functional grade");
    assert_eq!(out.verdict, Verdict::Ac);
    assert_eq!(out.raw_score, 100.0);

    let crun = engine
        .run_functional_custom(
            0,
            &bundle_dir,
            &manifest,
            &CustomRunRequest {
                language: LanguageCode::Py312,
                source_code: "def solve(a, b):\n    return a * b\n".into(),
                custom_input: "6 7\n".into(),
                limits: default_limits(),
            },
        )
        .await
        .expect("functional custom run");
    assert_eq!(crun.verdict, Verdict::Ok);
    assert_eq!(crun.result.stdout_text.trim(), "42");
}

#[tokio::test]
async fn functional_engine_grades_rust_grader_as_crate_root() {
    let raw = r#"
[languages.RUST]
source_filename = "main.rs"
executable_filename = "main"
compiler = "rustc"
compile_args = ["-O", "-o", "{output}", "{source}"]
run_command = ["./{executable}"]
max_processes = 1
compile_processes = 16
pch_enabled = false
"#;
    let langs = test_languages_with_extra(raw);

    let work_tmp = TempDir::new().expect("temp dir");
    let bundle_dir = work_tmp.path().join("bundle");
    let grader_dir = bundle_dir.join("grader").join("rust");
    fs::create_dir_all(&grader_dir).expect("mkdir");
    fs::write(
        grader_dir.join("grader.rs"),
        br#"#[path = "main.rs"]
mod solution;
use std::io::Read;
fn main() {
    let mut s = String::new();
    std::io::stdin().read_to_string(&mut s).unwrap();
    let nums: Vec<i64> = s.split_whitespace().map(|x| x.parse().unwrap()).collect();
    println!("{}", solution::add_two(nums[0], nums[1]));
}
"#,
    )
    .expect("grader.rs");
    fs::write(bundle_dir.join("r_1.in"), b"10 25\n").expect("in");
    fs::write(bundle_dir.join("r_1.out"), b"35\n").expect("out");

    let mut graders = HashMap::new();
    graders.insert(
        LanguageCode::Rust,
        vec!["grader/rust/grader.rs".to_string()],
    );

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Functional,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "r_1.in".into(),
                output: "r_1.out".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: None,
        graders,
    };

    let factory = Arc::new(FakeSandboxFactory::new(work_tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, langs, PathBuf::from("/nonexistent-pch"));

    let req = GradeRequest {
        language: LanguageCode::Rust,
        source_code: "pub fn add_two(a: i64, b: i64) -> i64 { a + b }\n".into(),
        limits: default_limits(),
        scoring: JobScoring {
            style: ScoringStyle::Icpc,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir,
        manifest,
    };

    let out = engine
        .grade_functional(0, &req)
        .await
        .expect("rust functional grade");
    assert_eq!(out.verdict, Verdict::Ac);
    assert_eq!(out.raw_score, 100.0);
}

#[tokio::test]
async fn functional_engine_preserves_extra_java_class_artifacts_and_runs_grader() {
    let work_tmp = TempDir::new().expect("temp dir");
    let fake_javac = work_tmp.path().join("fake_javac.sh");
    let fake_java = work_tmp.path().join("fake_java.sh");
    fs::write(
        &fake_javac,
        b"#!/bin/sh\nset -e\ncp Main.java Main.class\ncp Grader.java Grader.class\n",
    )
    .expect("fake_javac");
    fs::write(
        &fake_java,
        b"#!/bin/sh\nset -e\nentry=\"$2\"\ntest \"$entry\" = \"Grader\"\ntest -f Main.class\ntest -f Grader.class\ncat Grader.class\n",
    )
    .expect("fake_java");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&fake_javac, fs::Permissions::from_mode(0o755)).expect("chmod");
        fs::set_permissions(&fake_java, fs::Permissions::from_mode(0o755)).expect("chmod");
    }

    let raw = format!(
        r#"
[languages.JAVA21]
source_filename = "Main.java"
executable_filename = "Main.class"
compiler = "{}"
compile_args = ["-encoding", "UTF-8", "{{source}}"]
run_command = ["{}", "-Xmx{{memory_limit_mb}}m", "Main"]
max_processes = 16
compile_processes = 16
pch_enabled = false
"#,
        fake_javac.display(),
        fake_java.display(),
    );
    let langs = test_languages_with_extra(&raw);

    let bundle_dir = work_tmp.path().join("bundle");
    let grader_dir = bundle_dir.join("grader").join("java21");
    fs::create_dir_all(&grader_dir).expect("mkdir");
    fs::write(grader_dir.join("Grader.java"), b"OK_FROM_GRADER\n").expect("Grader.java");
    fs::write(bundle_dir.join("j_1.in"), b"1 2\n").expect("in");
    fs::write(bundle_dir.join("j_1.out"), b"OK_FROM_GRADER\n").expect("out");

    let mut graders = HashMap::new();
    graders.insert(
        LanguageCode::Java21,
        vec!["grader/java21/Grader.java".to_string()],
    );

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Functional,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "j_1.in".into(),
                output: "j_1.out".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: None,
        graders,
    };

    let factory = Arc::new(FakeSandboxFactory::new(work_tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, langs, PathBuf::from("/nonexistent-pch"));

    let req = GradeRequest {
        language: LanguageCode::Java21,
        source_code: "public class Main {}".into(),
        limits: default_limits(),
        scoring: JobScoring {
            style: ScoringStyle::Icpc,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir,
        manifest,
    };

    let out = engine
        .grade_functional(0, &req)
        .await
        .expect("java functional grade");
    assert_eq!(out.verdict, Verdict::Ac);
    assert_eq!(out.raw_score, 100.0);
}
