use std::path::{Path, PathBuf};

use reejudge_worker::config::LanguagesConfig;
use reejudge_worker::contracts::{ExecutionStatus, JobLimits, LanguageCode, Verdict};
use reejudge_worker::engine::compiler::{expand_run_command, sorted_env_pairs};
use reejudge_worker::engine::custom_run::build_execute_spec;
use reejudge_worker::sandbox::fake::FakeSandboxFactory;
use reejudge_worker::sandbox::isolate::build_isolate_run_args;
use reejudge_worker::sandbox::{
    map_meta_to_execution_result, map_meta_to_verdict, parse_isolate_meta, truncate_utf8_bytes,
    SandboxFactory, SandboxMount, SandboxRunSpec, DEFAULT_OUTPUT_TRUNCATE_BYTES,
};
use tempfile::TempDir;

#[test]
fn isolate_meta_parsing_and_verdict_mapping_cover_all_statuses() {
    let ok_meta = parse_isolate_meta("time:0.042\ntime-wall:0.058\ncg-mem:3584\nexitcode:0\n")
        .expect("parse ok meta");
    assert_eq!(ok_meta.time_ms, 42);
    assert_eq!(ok_meta.wall_time_ms, 58);
    assert_eq!(ok_meta.effective_memory_kb(), 3584);
    assert_eq!(map_meta_to_verdict(&ok_meta, 262_144), None);
    assert_eq!(
        map_meta_to_execution_result(&ok_meta, 262_144).status,
        ExecutionStatus::ZeroExitCode
    );

    let tle_meta = parse_isolate_meta(
        "time:2.001\ntime-wall:2.500\nstatus:TO\nkilled:1\nmessage:Time limit\n",
    )
    .expect("parse tle");
    assert_eq!(map_meta_to_verdict(&tle_meta, 262_144), Some(Verdict::Tle));
    assert_eq!(
        map_meta_to_execution_result(&tle_meta, 262_144).status,
        ExecutionStatus::TimedOut
    );

    let mle_meta = parse_isolate_meta(
        "time:0.100\ntime-wall:0.120\ncg-mem:300000\ncg-oom-killed:1\nstatus:SG\n",
    )
    .expect("parse mle");
    assert_eq!(map_meta_to_verdict(&mle_meta, 262_144), Some(Verdict::Mle));
    assert_eq!(
        map_meta_to_execution_result(&mle_meta, 262_144).status,
        ExecutionStatus::MemoryLimitExceeded
    );

    let rte_sig =
        parse_isolate_meta("time:0.010\ntime-wall:0.015\nmax-rss:2048\nstatus:SG\nexitsig:11\n")
            .expect("parse rte sig");
    assert_eq!(rte_sig.effective_memory_kb(), 2048);
    assert_eq!(map_meta_to_verdict(&rte_sig, 262_144), Some(Verdict::Rte));
    assert_eq!(
        map_meta_to_execution_result(&rte_sig, 262_144).status,
        ExecutionStatus::KilledOnSignal
    );

    let rte_exit =
        parse_isolate_meta("time:0.010\ntime-wall:0.012\ncg-mem:1024\nstatus:RE\nexitcode:1\n")
            .expect("parse rte exit");
    assert_eq!(map_meta_to_verdict(&rte_exit, 262_144), Some(Verdict::Rte));
    assert_eq!(
        map_meta_to_execution_result(&rte_exit, 262_144).status,
        ExecutionStatus::NonzeroExitCode
    );

    let se_meta = parse_isolate_meta("status:XX\nmessage:Internal error\n").expect("parse se");
    assert_eq!(map_meta_to_verdict(&se_meta, 262_144), Some(Verdict::Se));
    assert_eq!(
        map_meta_to_execution_result(&se_meta, 262_144).status,
        ExecutionStatus::InternalError
    );
}

#[test]
fn output_truncation_enforces_32kb_utf8_boundary() {
    let payload = "é".repeat(DEFAULT_OUTPUT_TRUNCATE_BYTES);
    let truncated = truncate_utf8_bytes(payload.as_bytes(), DEFAULT_OUTPUT_TRUNCATE_BYTES);
    assert!(truncated.len() <= DEFAULT_OUTPUT_TRUNCATE_BYTES);
    assert!(truncated.len() >= DEFAULT_OUTPUT_TRUNCATE_BYTES - 4);
}

#[test]
fn isolate_args_include_cgroups_stack_extra_time_ro_mounts_and_no_network() {
    let spec = SandboxRunSpec {
        command: vec!["./main".to_string()],
        stdin_file: Some("in.txt".to_string()),
        stdout_file: Some("out.txt".to_string()),
        stderr_file: Some("err.txt".to_string()),
        time_limit_ms: 2000,
        wall_time_limit_ms: 7000,
        memory_limit_kb: 262_144,
        stack_limit_kb: 262_144,
        max_processes: 1,
        max_file_size_kb: 32_768,
        mounts: vec![SandboxMount {
            host_path: PathBuf::from("/opt/reejudge/pch"),
            sandbox_path: "/opt/reejudge/pch".to_string(),
            read_only: true,
        }],
        env: vec![],
        enable_extra_time: true,
    };

    let args = build_isolate_run_args(3, &PathBuf::from("/tmp/run.meta"), &spec);
    assert!(args.contains(&"--cg".to_string()));
    assert!(!args.contains(&"--cg-timing".to_string()));
    assert!(args.contains(&"--box-id=3".to_string()));
    assert!(args.contains(&"--cg-mem=262144".to_string()));
    assert!(args.contains(&"-k262144".to_string()));
    assert!(args.contains(&"-x0.5".to_string()));
    assert!(args.contains(&"--processes=1".to_string()));
    assert!(args.contains(&"--dir=/opt/reejudge/pch=/opt/reejudge/pch".to_string()));
    assert!(!args.contains(&"--share-net".to_string()));
}

#[tokio::test]
async fn fake_sandbox_runs_python_handles_tle_rte_reuse_and_raii_drop() {
    let root = TempDir::new().expect("temp dir");
    let factory = FakeSandboxFactory::new(root.path().to_path_buf(), 10);
    let box_dir: PathBuf;

    {
        let sandbox = factory.create_box(2).expect("create fake box");
        assert_eq!(sandbox.box_id(), 12);
        box_dir = sandbox.work_dir().to_path_buf();
        assert!(box_dir.exists());

        sandbox
            .write_file(
                "main.py",
                b"a, b = map(int, input().split())\nprint(a + b)\n",
            )
            .expect("write script");
        sandbox
            .write_file("in.txt", b"19 23\n")
            .expect("write stdin");

        let ok_spec = SandboxRunSpec {
            command: vec!["python3".to_string(), "main.py".to_string()],
            stdin_file: Some("in.txt".to_string()),
            stdout_file: Some("out.txt".to_string()),
            stderr_file: Some("err.txt".to_string()),
            time_limit_ms: 2000,
            wall_time_limit_ms: 5000,
            memory_limit_kb: 262_144,
            stack_limit_kb: 262_144,
            max_processes: 4,
            max_file_size_kb: 32_768,
            mounts: vec![],
            env: vec![],
            enable_extra_time: true,
        };
        let ok_out = sandbox.run(&ok_spec).await.expect("run ok");
        assert_eq!(ok_out.verdict_override, None);
        assert_eq!(ok_out.execution.status, ExecutionStatus::ZeroExitCode);
        assert_eq!(ok_out.stdout_truncated.trim(), "42");

        sandbox
            .remove_all_files_except(&["main.py"])
            .expect("cleanup except main.py");
        assert!(box_dir.join("main.py").exists());
        assert!(!box_dir.join("out.txt").exists());

        sandbox
            .write_file("tle.py", b"while True:\n    pass\n")
            .expect("write tle");
        let mut tle_spec = ok_spec.clone();
        tle_spec.command = vec!["python3".to_string(), "tle.py".to_string()];
        tle_spec.stdin_file = None;
        tle_spec.time_limit_ms = 150;
        let tle_out = sandbox.run(&tle_spec).await.expect("run tle");
        assert_eq!(tle_out.verdict_override, Some(Verdict::Tle));
        assert_eq!(tle_out.execution.status, ExecutionStatus::TimedOut);
        assert!(tle_out.execution.is_killed);

        sandbox
            .write_file("rte.py", b"import sys\nsys.exit(3)\n")
            .expect("write rte");
        let mut rte_spec = ok_spec;
        rte_spec.command = vec!["python3".to_string(), "rte.py".to_string()];
        rte_spec.stdin_file = None;
        let rte_out = sandbox.run(&rte_spec).await.expect("run rte");
        assert_eq!(rte_out.verdict_override, Some(Verdict::Rte));
        assert_eq!(rte_out.execution.status, ExecutionStatus::NonzeroExitCode);
    }

    assert!(
        !box_dir.exists(),
        "Drop must remove temporary sandbox directory"
    );
}

#[test]
fn runtime_command_expands_memory_limit_mb_and_sorts_env() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("languages.toml");
    let langs = LanguagesConfig::from_path(&path).expect("languages.toml");
    let limits = JobLimits {
        time_limit_ms: 2000,
        memory_limit_kb: 262_144,
        wall_time_limit_ms: 5000,
        compile_time_limit_ms: 15_000,
        compile_memory_limit_kb: 524_288,
    };

    let java_spec = build_execute_spec(langs.profile(LanguageCode::Java21).expect("java"), &limits);
    assert!(java_spec.command.contains(&"-Xmx256m".to_string()));
    assert_eq!(java_spec.max_processes, 32);

    let node_spec = build_execute_spec(langs.profile(LanguageCode::Node22).expect("node"), &limits);
    assert!(node_spec
        .command
        .contains(&"--max-old-space-size=256".to_string()));

    let go_env = sorted_env_pairs(&langs.profile(LanguageCode::Go124).expect("go").compile_env);
    assert_eq!(
        go_env,
        vec![
            ("GOCACHE".to_string(), "/opt/reejudge/gocache".to_string()),
            ("GOPATH".to_string(), "/tmp/gopath".to_string()),
            ("HOME".to_string(), "/tmp".to_string()),
        ]
    );

    let mut missing_env = vec![(
        "GOCACHE".to_string(),
        "/nonexistent/reejudge/gocache".to_string(),
    )];
    assert!(reejudge_worker::engine::compiler::resolve_gocache_mount(&mut missing_env).is_none());
    assert_eq!(missing_env[0].1, "/tmp/gocache");

    let existing_dir = tempfile::tempdir().expect("tempdir");
    let existing_path = existing_dir.path().to_string_lossy().to_string();
    let trim_path = existing_dir.path().join("trim.txt");
    for bad_ts in ["1000", "9999999999"] {
        std::fs::write(&trim_path, bad_ts).expect("write trim.txt");
        let mut existing_env = vec![("GOCACHE".to_string(), existing_path.clone())];
        let mount = reejudge_worker::engine::compiler::resolve_gocache_mount(&mut existing_env)
            .expect("pre-warmed gocache should mount read-only");
        assert!(mount.read_only);
        assert_eq!(mount.sandbox_path, existing_path);
        assert_eq!(existing_env[0].1, existing_path);
        let refreshed: u64 = std::fs::read_to_string(&trim_path)
            .expect("read refreshed trim.txt")
            .trim()
            .parse()
            .expect("numeric trim timestamp");
        let now = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("epoch")
            .as_secs();
        assert!(refreshed <= now && now.saturating_sub(refreshed) < 60);
    }

    let tiny = expand_run_command(&["-Xmx{memory_limit_mb}m".to_string()], "a", "b", 1024);
    assert_eq!(tiny, vec!["-Xmx16m".to_string()]);
}
