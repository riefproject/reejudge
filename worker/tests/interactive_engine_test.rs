use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;

use reejudge_worker::config::LanguagesConfig;
use reejudge_worker::contracts::{
    BundleManifest, CheckerType, JobLimits, JobScoring, LanguageCode, ManifestCustomScorer,
    ManifestMode, ManifestSubtask, ManifestTestCase, ManifestTestGroup, ScoringStyle, Verdict,
};
use reejudge_worker::engine::batch::{BatchEngine, GradeRequest};
use reejudge_worker::sandbox::fake::FakeSandboxFactory;
use tempfile::TempDir;

const TEST_LANGUAGES_TOML: &str = r#"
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

fn test_languages() -> Arc<LanguagesConfig> {
    Arc::new(LanguagesConfig::from_toml_str(TEST_LANGUAGES_TOML).expect("valid toml"))
}

fn default_limits() -> JobLimits {
    JobLimits {
        time_limit_ms: 400,
        memory_limit_kb: 131_072,
        wall_time_limit_ms: 1500,
        compile_time_limit_ms: 5_000,
        compile_memory_limit_kb: 262_144,
    }
}

fn guess_communicator_py() -> &'static str {
    r#"import sys
tc_in, log_path = sys.argv[1], sys.argv[2]
secret = int(open(tc_in).read().strip())
print("1 100", flush=True)
ok = False
for _ in range(10):
    line = sys.stdin.readline()
    if not line:
        break
    g = int(line.strip())
    if g == secret:
        print("CORRECT", flush=True)
        ok = True
        break
    print("TOO_SMALL" if g < secret else "TOO_LARGE", flush=True)
with open(log_path, "w") as f:
    f.write("AC\n" if ok else "WA\n")
"#
}

#[tokio::test]
async fn interactive_engine_grades_two_way_pipes_ac_wa_and_tle() {
    let tmp = TempDir::new().expect("tmp");
    let bundle_dir = tmp.path().join("bundle");
    fs::create_dir_all(&bundle_dir).expect("mkdir");
    fs::write(bundle_dir.join("communicator.py"), guess_communicator_py()).expect("comm");
    fs::write(bundle_dir.join("g_1.in"), b"42\n").expect("in1");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Interactive,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "g_1.in".into(),
                output: "".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: Some(ManifestCustomScorer {
            path: "communicator.py".into(),
            language: LanguageCode::Py312,
        }),
        graders: HashMap::new(),
    };

    let factory = Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/no-pch"));
    let base_req = |source: &str| GradeRequest {
        language: LanguageCode::Py312,
        source_code: source.into(),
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

    let bsearch_ac = r#"import sys
lo, hi = map(int, sys.stdin.readline().split())
while lo <= hi:
    mid = (lo + hi) // 2
    print(mid, flush=True)
    resp = sys.stdin.readline().strip()
    if resp == "CORRECT":
        break
    if resp == "TOO_SMALL":
        lo = mid + 1
    else:
        hi = mid - 1
"#;
    let ac = engine
        .grade_interactive(0, &base_req(bsearch_ac))
        .await
        .expect("interactive ac");
    assert_eq!(ac.verdict, Verdict::Ac);
    assert_eq!(ac.raw_score, 100.0);

    let wa = engine
        .grade_interactive(
            0,
            &base_req("import sys\nsys.stdin.readline()\nprint(1, flush=True)\n"),
        )
        .await
        .expect("interactive wa");
    assert_eq!(wa.verdict, Verdict::Wa);
    assert_eq!(wa.raw_score, 0.0);

    let tle = engine
        .grade_interactive(0, &base_req("import time\ntime.sleep(2.0)\n"))
        .await
        .expect("interactive tle");
    assert_eq!(tle.verdict, Verdict::Tle);
}

#[tokio::test]
async fn interactive_engine_handles_subtask_skp_partial_and_communicator_crash() {
    let tmp = TempDir::new().expect("tmp");
    let bundle_dir = tmp.path().join("bundle_sub");
    fs::create_dir_all(&bundle_dir).expect("mkdir");
    fs::write(
        bundle_dir.join("communicator.py"),
        r#"import sys
tc_in, log_path = sys.argv[1], sys.argv[2]
mode = open(tc_in).read().strip()
if mode == "crash":
    sys.exit(2)
line = sys.stdin.readline().strip()
with open(log_path, "w") as f:
    if mode == "fail":
        f.write("WA\n")
    elif line == "partial":
        f.write("OK 50%\n")
    elif line == mode:
        f.write("AC\n")
    else:
        f.write("WA\n")
"#,
    )
    .expect("comm");
    fs::write(bundle_dir.join("s_1_1.in"), b"fail\n").expect("in1");
    fs::write(bundle_dir.join("s_1_2.in"), b"ok\n").expect("in2");
    fs::write(bundle_dir.join("s_2_1.in"), b"partial\n").expect("in3");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::InteractiveWithSubtasks,
        subtasks: vec![
            ManifestSubtask {
                id: 1,
                points: 40.0,
            },
            ManifestSubtask {
                id: 2,
                points: 60.0,
            },
        ],
        test_groups: vec![
            ManifestTestGroup {
                id: 1,
                test_cases: vec![
                    ManifestTestCase {
                        case_index: 1,
                        input: "s_1_1.in".into(),
                        output: "".into(),
                        subtask_ids: vec![1],
                    },
                    ManifestTestCase {
                        case_index: 2,
                        input: "s_1_2.in".into(),
                        output: "".into(),
                        subtask_ids: vec![1],
                    },
                ],
            },
            ManifestTestGroup {
                id: 2,
                test_cases: vec![ManifestTestCase {
                    case_index: 1,
                    input: "s_2_1.in".into(),
                    output: "".into(),
                    subtask_ids: vec![2],
                }],
            },
        ],
        custom_scorer: None,
        communicator: Some(ManifestCustomScorer {
            path: "communicator.py".into(),
            language: LanguageCode::Py312,
        }),
        graders: HashMap::new(),
    };

    let factory = Arc::new(FakeSandboxFactory::new(tmp.path().join("boxes"), 0));
    let engine = BatchEngine::new(factory, test_languages(), PathBuf::from("/no-pch"));
    let out = engine
        .grade_interactive(
            0,
            &GradeRequest {
                language: LanguageCode::Py312,
                source_code: "print('partial', flush=True)\n".into(),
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
            },
        )
        .await
        .expect("subtask grade");
    assert_eq!(out.verdict, Verdict::Wa);
    assert_eq!(out.raw_score, 30.0);
    assert_eq!(
        out.details.test_data_results[0].test_case_results[1].verdict,
        Verdict::Skp
    );

    // Communicator non-zero exit -> SE
    fs::write(bundle_dir.join("s_1_1.in"), b"crash\n").expect("crash");
    let crash_out = engine
        .grade_interactive(
            1,
            &GradeRequest {
                language: LanguageCode::Py312,
                source_code: "print('hi', flush=True)\n".into(),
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
            },
        )
        .await
        .expect("crash grade");
    assert_eq!(crash_out.verdict, Verdict::Se);
}
