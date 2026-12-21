use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use reejudge_worker::checker::custom::{parse_custom_checker_output, CustomCheckerRunner};
use reejudge_worker::config::LanguagesConfig;
use reejudge_worker::contracts::{
    BundleManifest, CheckerType, JobLimits, JobScoring, LanguageCode, ManifestCustomScorer,
    ManifestMode, ManifestSubtask, ManifestTestCase, ManifestTestGroup, ScoringStyle, Verdict,
};
use reejudge_worker::engine::batch::{BatchEngine, GradeRequest};
use reejudge_worker::engine::compiler::SolutionCompiler;
use reejudge_worker::sandbox::fake::FakeSandboxFactory;
use reejudge_worker::sandbox::SandboxFactory;
use tempfile::TempDir;

fn test_languages() -> Arc<LanguagesConfig> {
    let raw = r#"
[languages.C]
source_filename = "main.c"
executable_filename = "main"
compiler = "cc"
compile_args = ["-o", "{output}", "{source}"]
run_command = ["./{executable}"]
max_processes = 1
compile_processes = 16
pch_enabled = false

[languages.CPP20]
source_filename = "main.cpp"
executable_filename = "main"
compiler = "c++"
compile_args = ["-o", "{output}", "{source}"]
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
    Arc::new(LanguagesConfig::from_toml_str(raw).expect("valid languages toml"))
}

fn default_limits() -> JobLimits {
    JobLimits {
        time_limit_ms: 2_000,
        memory_limit_kb: 262_144,
        wall_time_limit_ms: 5_000,
        compile_time_limit_ms: 10_000,
        compile_memory_limit_kb: 524_288,
    }
}

fn write_bundle_with_scorer(root: &Path, scorer_source: &str) -> (PathBuf, BundleManifest) {
    let bundle_dir = root.join("bundle");
    fs::create_dir_all(&bundle_dir).expect("mkdir");
    fs::write(bundle_dir.join("p_1_1.in"), b"10\n").expect("in");
    fs::write(bundle_dir.join("p_1_1.out"), b"10\n").expect("out");
    fs::write(bundle_dir.join("scorer.py"), scorer_source).expect("scorer");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::BatchWithSubtasks,
        subtasks: vec![ManifestSubtask {
            id: 1,
            points: 100.0,
        }],
        test_groups: vec![ManifestTestGroup {
            id: 1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "p_1_1.in".to_string(),
                output: "p_1_1.out".to_string(),
                subtask_ids: vec![1],
            }],
        }],
        custom_scorer: Some(ManifestCustomScorer {
            path: "scorer.py".to_string(),
            language: LanguageCode::Py312,
        }),
        communicator: None,
        graders: HashMap::new(),
    };
    (bundle_dir, manifest)
}

#[test]
fn dual_format_custom_checker_parser_accepts_judgels_and_single_line_and_rejects_malformed() {
    assert_eq!(
        parse_custom_checker_output("AC\n").expect("ac").verdict,
        Verdict::Ac
    );
    assert_eq!(
        parse_custom_checker_output("WA\n").expect("wa").verdict,
        Verdict::Wa
    );

    let two_line_pts = parse_custom_checker_output("OK\n50\n").expect("2-line pts");
    assert_eq!(two_line_pts.verdict, Verdict::Ok);
    assert_eq!(two_line_pts.custom_points, Some(50.0));
    assert_eq!(two_line_pts.score_str, "50");

    let two_line_pct = parse_custom_checker_output("OK\n75% good partial\n").expect("2-line pct");
    assert_eq!(two_line_pct.verdict, Verdict::Ok);
    assert_eq!(two_line_pct.custom_percent, Some(75.0));
    assert_eq!(two_line_pct.score_str, "75%");

    let one_line_pts = parse_custom_checker_output("OK 50\n").expect("1-line pts");
    assert_eq!(one_line_pts.verdict, Verdict::Ok);
    assert_eq!(one_line_pts.custom_points, Some(50.0));

    let one_line_pct = parse_custom_checker_output("OK 75% nice\n").expect("1-line pct");
    assert_eq!(one_line_pct.verdict, Verdict::Ok);
    assert_eq!(one_line_pct.custom_percent, Some(75.0));

    for bad in [
        "", "UNKNOWN", "OK\n", "OK\n-5", "OK 150%", "OK NaN", "OK abc",
    ] {
        assert!(
            parse_custom_checker_output(bad).is_err(),
            "expected error for malformed output: {bad:?}"
        );
    }
}

#[tokio::test]
async fn batch_engine_runs_custom_checker_for_ac_wa_and_partial_ok_formats() {
    let tmp = TempDir::new().expect("tmp");
    let scorer = r#"
import sys
actual = open(sys.argv[3]).read().strip()
if actual == "exact":
    print("AC")
elif actual == "half_2line":
    print("OK\n50")
elif actual == "pct_1line":
    print("OK 75% partial credit")
else:
    print("WA")
"#;
    let (bundle_dir, manifest) = write_bundle_with_scorer(tmp.path(), scorer);
    let factory: Arc<dyn SandboxFactory> =
        Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/no-pch"));

    let run_case = |src: &str| {
        let req = GradeRequest {
            language: LanguageCode::Py312,
            source_code: src.to_string(),
            limits: default_limits(),
            scoring: JobScoring {
                style: ScoringStyle::Ioi,
                max_score: 100.0,
                checker_type: CheckerType::CustomScorer,
                float_epsilon: None,
                checker_language: Some(LanguageCode::Py312),
            },
            bundle_dir: bundle_dir.clone(),
            manifest: manifest.clone(),
        };
        let eng = &engine;
        async move { eng.grade_submission(0, &req).await.expect("grade ok") }
    };

    let ac = run_case("print('exact')\n").await;
    assert_eq!(ac.verdict, Verdict::Ac);
    assert_eq!(ac.raw_score, 100.0);

    let half = run_case("print('half_2line')\n").await;
    assert_eq!(half.verdict, Verdict::Ok);
    assert_eq!(half.raw_score, 50.0);

    let pct = run_case("print('pct_1line')\n").await;
    assert_eq!(pct.verdict, Verdict::Ok);
    assert_eq!(pct.raw_score, 75.0);

    let wa = run_case("print('wrong')\n").await;
    assert_eq!(wa.verdict, Verdict::Wa);
    assert_eq!(wa.raw_score, 0.0);
}

#[tokio::test]
async fn custom_checker_crash_malformed_and_timeout_produce_se_without_panic() {
    let tmp = TempDir::new().expect("tmp");
    let factory: Arc<dyn SandboxFactory> =
        Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let langs = test_languages();
    let compiler = SolutionCompiler::new(Arc::clone(&factory), PathBuf::from("/no-pch"));

    // 1. Crash (non-zero exit code) -> SE
    let (crash_dir, crash_manifest) =
        write_bundle_with_scorer(&tmp.path().join("crash"), "import sys\nsys.exit(3)\n");
    let crash_runner = CustomCheckerRunner::prepare(
        &factory,
        &compiler,
        &langs,
        0,
        &crash_dir,
        &crash_manifest,
        &default_limits(),
    )
    .await
    .expect("prepare crash");
    let crash_out = crash_runner.check(b"1", b"1", b"1").await.expect("check");
    assert_eq!(crash_out.verdict, Verdict::Se);

    // 2. Malformed stdout -> SE
    let (bad_dir, bad_manifest) =
        write_bundle_with_scorer(&tmp.path().join("malformed"), "print('GARBAGE_VERDICT')\n");
    let bad_runner = CustomCheckerRunner::prepare(
        &factory,
        &compiler,
        &langs,
        1,
        &bad_dir,
        &bad_manifest,
        &default_limits(),
    )
    .await
    .expect("prepare malformed");
    let bad_out = bad_runner.check(b"1", b"1", b"1").await.expect("check");
    assert_eq!(bad_out.verdict, Verdict::Se);

    // 3. Timeout -> SE
    let (tle_dir, tle_manifest) = write_bundle_with_scorer(
        &tmp.path().join("timeout"),
        "import time\ntime.sleep(2.0)\nprint('AC')\n",
    );
    let tle_runner = CustomCheckerRunner::prepare(
        &factory,
        &compiler,
        &langs,
        2,
        &tle_dir,
        &tle_manifest,
        &default_limits(),
    )
    .await
    .expect("prepare tle")
    .with_time_limit_ms(120);
    let tle_out = tle_runner.check(b"1", b"1", b"1").await.expect("check");
    assert_eq!(tle_out.verdict, Verdict::Se);
}

#[tokio::test]
async fn verify_checker_engine_reports_passed_and_syntax_error_log() {
    let tmp = TempDir::new().expect("tmp");
    let factory: Arc<dyn SandboxFactory> =
        Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/no-pch"));

    let (ok_dir, ok_manifest) = write_bundle_with_scorer(&tmp.path().join("ok"), "print('AC')\n");
    let ok_res = engine
        .verify_checker(0, &ok_dir, &ok_manifest, &default_limits())
        .await
        .expect("verify ok");
    assert!(ok_res.result.passed);
    assert!(!ok_res.result.log.is_empty());

    let (bad_dir, bad_manifest) =
        write_bundle_with_scorer(&tmp.path().join("bad"), "def broken(:\n    pass\n");
    let bad_res = engine
        .verify_checker(1, &bad_dir, &bad_manifest, &default_limits())
        .await
        .expect("verify bad");
    assert!(!bad_res.result.passed);
    assert!(bad_res.result.log.contains("SyntaxError"));
}

#[tokio::test]
async fn verify_communicator_engine_reports_passed_and_syntax_error_log() {
    let tmp = TempDir::new().expect("tmp");
    let factory: Arc<dyn SandboxFactory> =
        Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/no-pch"));

    let ok_dir = tmp.path().join("comm_ok");
    fs::create_dir_all(&ok_dir).expect("mkdir");
    fs::write(ok_dir.join("communicator.py"), "print('AC')\n").expect("write");
    let ok_manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Interactive,
        subtasks: vec![],
        test_groups: vec![],
        custom_scorer: None,
        communicator: Some(ManifestCustomScorer {
            path: "communicator.py".into(),
            language: LanguageCode::Py312,
        }),
        graders: HashMap::new(),
    };
    let ok_res = engine
        .verify_communicator(0, &ok_dir, &ok_manifest, &default_limits())
        .await
        .expect("verify ok");
    assert!(ok_res.result.passed);

    let bad_dir = tmp.path().join("comm_bad");
    fs::create_dir_all(&bad_dir).expect("mkdir");
    fs::write(bad_dir.join("communicator.py"), "def broken(:\n    pass\n").expect("write");
    let bad_manifest = BundleManifest {
        communicator: Some(ManifestCustomScorer {
            path: "communicator.py".into(),
            language: LanguageCode::Py312,
        }),
        ..ok_manifest
    };
    let bad_res = engine
        .verify_communicator(1, &bad_dir, &bad_manifest, &default_limits())
        .await
        .expect("verify bad");
    assert!(!bad_res.result.passed);
    assert!(bad_res.result.log.contains("SyntaxError"));
}
