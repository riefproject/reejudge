use std::collections::HashMap;
use std::path::Path;

use reejudge_worker::config::{
    LanguagesConfig, SandboxMode, WorkerConfig, DEFAULT_GRACEFUL_SHUTDOWN_TIMEOUT_SECS,
    DEFAULT_ISOLATE_BOX_ID_OFFSET, DEFAULT_MAX_BUNDLE_CACHE_MB, DEFAULT_WORKER_CONCURRENCY,
};
use reejudge_worker::contracts::{
    BundleManifest, CheckerType, GradingJobMessage, GradingResultMessage, GradingStatus, JobKind,
    LanguageCode, ManifestMode, ScoringStyle, Verdict,
};

#[test]
fn grading_job_message_round_trip_matches_schema() {
    let raw = r##"{
        "schema_version": 1,
        "job_id": "a7f3c2d0-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "job_kind": "SUBMIT",
        "submission_id": 45012,
        "grading_run_id": 98421,
        "custom_run_id": null,
        "bundle_id": null,
        "grading_type": "BLACKBOX_BATCH",
        "problem_id": 107,
        "bundle_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "language": "CPP20",
        "source_code": "#include <bits/stdc++.h>\nint main(){return 0;}\n",
        "custom_input": null,
        "limits": {
            "time_limit_ms": 2000,
            "memory_limit_kb": 262144,
            "wall_time_limit_ms": 7000,
            "compile_time_limit_ms": 15000,
            "compile_memory_limit_kb": 524288
        },
        "scoring": {
            "style": "IOI",
            "max_score": 100.0,
            "checker_type": "DIFF",
            "float_epsilon": null,
            "checker_language": null
        },
        "enqueued_at_ms": 1766078400120
    }"##;

    let msg: GradingJobMessage = serde_json::from_str(raw).expect("valid GradingJobMessage");
    assert_eq!(msg.schema_version, 1);
    assert_eq!(msg.job_kind, JobKind::Submit);
    assert_eq!(msg.language, LanguageCode::Cpp20);
    assert_eq!(msg.scoring.style, ScoringStyle::Ioi);
    assert_eq!(msg.scoring.checker_type, CheckerType::Diff);

    let encoded = serde_json::to_string(&msg).expect("serialize");
    let decoded: GradingJobMessage = serde_json::from_str(&encoded).expect("re-decode");
    assert_eq!(msg, decoded);
}

#[test]
fn grading_result_message_round_trip_matches_schema() {
    let raw = r##"{
        "schema_version": 1,
        "job_id": "a7f3c2d0-8b1e-4f9a-9c3d-1e2f3a4b5c6d",
        "idempotency_key": "45012:98421",
        "job_kind": "SUBMIT",
        "submission_id": 45012,
        "grading_run_id": 98421,
        "custom_run_id": null,
        "bundle_id": null,
        "status": "GRADED",
        "verdict": "AC",
        "raw_score": 100.0,
        "max_time_ms": 42,
        "max_memory_kb": 3584,
        "details": {
            "compilation_output": "",
            "test_data_results": [
                {
                    "test_group_id": 0,
                    "test_case_results": [
                        {
                            "case_index": 1,
                            "verdict": "AC",
                            "score": "*",
                            "subtask_ids": [0, 2],
                            "execution_result": {
                                "status": "ZERO_EXIT_CODE",
                                "time_ms": 12,
                                "wall_time_ms": 25,
                                "memory_kb": 3400,
                                "exit_signal": null,
                                "is_killed": false
                            }
                        }
                    ]
                }
            ],
            "subtask_results": [
                { "subtask_id": 1, "verdict": "AC", "score": 30.0 },
                { "subtask_id": 2, "verdict": "AC", "score": 70.0 }
            ]
        },
        "custom_run_result": null,
        "checker_verification_result": null,
        "telemetry": {
            "enqueued_at_ms": 1766078400120,
            "picked_up_at_ms": 1766078400138,
            "compile_ms": 245,
            "execution_ms": 380,
            "worker_finished_at_ms": 1766078400810,
            "worker_id": "worker-vm1-slot0",
            "pch_used": true
        }
    }"##;

    let res: GradingResultMessage = serde_json::from_str(raw).expect("valid GradingResultMessage");
    assert_eq!(res.status, GradingStatus::Graded);
    assert_eq!(res.verdict, Some(Verdict::Ac));
    assert!(res.telemetry.pch_used);

    let encoded = serde_json::to_string(&res).expect("serialize");
    let decoded: GradingResultMessage = serde_json::from_str(&encoded).expect("re-decode");
    assert_eq!(res, decoded);
}

#[test]
fn bundle_manifest_round_trip_matches_schema() {
    let raw = r##"{
        "schema_version": 1,
        "mode": "BATCH_WITH_SUBTASKS",
        "subtasks": [
            { "id": 1, "points": 30.0 },
            { "id": 2, "points": 70.0 }
        ],
        "test_groups": [
            {
                "id": 0,
                "test_cases": [
                    { "case_index": 1, "input": "prob_sample_1.in", "output": "prob_sample_1.out", "subtask_ids": [0, 2] }
                ]
            },
            {
                "id": 1,
                "test_cases": [
                    { "case_index": 1, "input": "prob_1_1.in", "output": "prob_1_1.out", "subtask_ids": [1, 2] }
                ]
            }
        ],
        "custom_scorer": null
    }"##;

    let manifest: BundleManifest = serde_json::from_str(raw).expect("valid BundleManifest");
    assert_eq!(manifest.schema_version, 1);
    assert_eq!(manifest.mode, ManifestMode::BatchWithSubtasks);
    assert_eq!(manifest.subtasks.len(), 2);
    assert_eq!(manifest.test_groups.len(), 2);
    assert!(manifest.custom_scorer.is_none());

    let encoded = serde_json::to_string(&manifest).expect("serialize");
    let decoded: BundleManifest = serde_json::from_str(&encoded).expect("re-decode");
    assert_eq!(manifest, decoded);
}

#[test]
fn languages_toml_parses_all_supported_profiles() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("languages.toml");
    let langs = LanguagesConfig::from_path(&path).expect("valid languages.toml");

    let c_prof = langs.profile(LanguageCode::C).expect("C profile");
    assert_eq!(c_prof.max_processes, 1);
    assert!(!c_prof.pch_enabled);

    let cpp_prof = langs.profile(LanguageCode::Cpp20).expect("CPP20 profile");
    assert!(cpp_prof.pch_enabled);
    assert_eq!(cpp_prof.pch_header.as_deref(), Some("bits/stdc++.h"));
    assert_eq!(cpp_prof.max_processes, 1);
    assert!(cpp_prof.compile_args.iter().any(|f| f == "-std=gnu++23"));
    assert!(cpp_prof.pch_flags.iter().any(|f| f == "-std=gnu++23"));
    assert!(cpp_prof.pch_flags.iter().any(|f| f == "-fmax-errors=20"));
    assert!(cpp_prof.pch_flags.iter().any(|f| f == "-DONLINE_JUDGE"));

    let py_prof = langs.profile(LanguageCode::Py312).expect("PY312 profile");
    assert!(!py_prof.pch_enabled);
    assert!(py_prof.max_processes >= 1);

    let java_prof = langs.profile(LanguageCode::Java21).expect("JAVA21 profile");
    assert_eq!(java_prof.source_filename, "Main.java");
    assert_eq!(java_prof.executable_filename, "Main.class");
    assert!(java_prof.max_processes >= 16);

    let node_prof = langs.profile(LanguageCode::Node22).expect("NODE22 profile");
    assert_eq!(node_prof.source_filename, "main.js");
    assert!(node_prof
        .run_command
        .iter()
        .any(|a| a.contains("{memory_limit_mb}")));

    let go_prof = langs.profile(LanguageCode::Go124).expect("GO124 profile");
    assert_eq!(
        go_prof.compile_env.get("GOCACHE").map(String::as_str),
        Some("/opt/reejudge/gocache")
    );

    let rust_prof = langs.profile(LanguageCode::Rust).expect("RUST profile");
    assert_eq!(rust_prof.source_filename, "main.rs");
    assert_eq!(rust_prof.max_processes, 1);
}

#[test]
fn worker_config_defaults_and_validation() {
    let empty: HashMap<&str, &str> = HashMap::new();
    let cfg = WorkerConfig::from_lookup(|k| empty.get(k).map(|v| (*v).to_string()))
        .expect("default config");
    assert_eq!(cfg.worker_concurrency, DEFAULT_WORKER_CONCURRENCY);
    assert_eq!(cfg.worker_concurrency, 1);
    assert_eq!(cfg.isolate_box_id_offset, DEFAULT_ISOLATE_BOX_ID_OFFSET);
    assert_eq!(cfg.max_bundle_cache_mb, DEFAULT_MAX_BUNDLE_CACHE_MB);
    assert_eq!(
        cfg.graceful_shutdown_timeout_secs,
        DEFAULT_GRACEFUL_SHUTDOWN_TIMEOUT_SECS
    );
    assert_eq!(cfg.sandbox_mode, SandboxMode::Isolate);

    let custom = HashMap::from([
        ("WORKER_CONCURRENCY", "4"),
        ("SANDBOX_MODE", "fake"),
        ("ISOLATE_BOX_ID_OFFSET", "10"),
        ("LMS_BASE_URL", "https://oedx.aksavata.org/"),
    ]);
    let cfg2 = WorkerConfig::from_lookup(|k| custom.get(k).map(|v| (*v).to_string()))
        .expect("custom config");
    assert_eq!(cfg2.worker_concurrency, 4);
    assert_eq!(cfg2.sandbox_mode, SandboxMode::Fake);
    assert_eq!(cfg2.isolate_box_id_offset, 10);
    assert_eq!(cfg2.lms_base_url, "https://oedx.aksavata.org");

    let zero = HashMap::from([("WORKER_CONCURRENCY", "0")]);
    assert!(WorkerConfig::from_lookup(|k| zero.get(k).map(|v| (*v).to_string())).is_err());
}

#[test]
fn verdict_precedence_matches_specification() {
    let ordered = [
        Verdict::Ac,
        Verdict::Ok,
        Verdict::Skp,
        Verdict::Wa,
        Verdict::Tle,
        Verdict::Mle,
        Verdict::Rte,
        Verdict::Ce,
        Verdict::Se,
    ];
    for pair in ordered.windows(2) {
        assert!(pair[0] < pair[1], "{:?} must be < {:?}", pair[0], pair[1]);
    }
}

#[test]
fn all_seven_language_codes_round_trip() {
    let cases = [
        ("\"C\"", LanguageCode::C),
        ("\"CPP20\"", LanguageCode::Cpp20),
        ("\"PY312\"", LanguageCode::Py312),
        ("\"JAVA21\"", LanguageCode::Java21),
        ("\"NODE22\"", LanguageCode::Node22),
        ("\"GO124\"", LanguageCode::Go124),
        ("\"RUST\"", LanguageCode::Rust),
    ];
    for (wire, expected) in cases {
        let parsed: LanguageCode = serde_json::from_str(wire).expect("decode language");
        assert_eq!(parsed, expected);
        assert_eq!(serde_json::to_string(&parsed).expect("encode"), wire);
    }
}
