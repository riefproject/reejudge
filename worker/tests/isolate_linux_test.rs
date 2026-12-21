use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use reejudge_worker::config::LanguagesConfig;
use reejudge_worker::contracts::{
    BundleManifest, CheckerType, JobLimits, JobScoring, LanguageCode, ManifestMode,
    ManifestTestCase, ManifestTestGroup, ScoringStyle, Verdict,
};
use reejudge_worker::engine::batch::{BatchEngine, CustomRunRequest, GradeRequest};
use reejudge_worker::pch::verify_pch_hit;
use reejudge_worker::sandbox::isolate::IsolateSandboxFactory;
use reejudge_worker::sandbox::SandboxFactory;
use tempfile::TempDir;

const LINUX_LANGUAGES_PATH: &str = "/opt/reejudge/languages.toml";
const LINUX_PCH_DIR: &str = "/opt/reejudge/pch";

fn linux_languages() -> Arc<LanguagesConfig> {
    Arc::new(
        LanguagesConfig::from_path(Path::new(LINUX_LANGUAGES_PATH))
            .expect("load /opt/reejudge/languages.toml"),
    )
}

fn single_case_bundle(input: &[u8], expected: &[u8]) -> (TempDir, BundleManifest) {
    let dir = TempDir::new().expect("temp bundle dir");
    fs::write(dir.path().join("p_1.in"), input).expect("write in");
    fs::write(dir.path().join("p_1.out"), expected).expect("write out");
    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Batch,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "p_1.in".into(),
                output: "p_1.out".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: None,
        graders: HashMap::new(),
    };
    (dir, manifest)
}

fn limits(tl_ms: u64, ml_kb: u64) -> JobLimits {
    JobLimits {
        time_limit_ms: tl_ms,
        memory_limit_kb: ml_kb,
        wall_time_limit_ms: tl_ms + 5000,
        compile_time_limit_ms: 15_000,
        compile_memory_limit_kb: 524_288,
    }
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and cgroups v2"]
async fn isolate_linux_grades_ac_wa_tle_mle_rte_and_ce() {
    let factory = Arc::new(IsolateSandboxFactory::new(0));
    let engine = BatchEngine::new(factory, linux_languages(), PathBuf::from(LINUX_PCH_DIR));
    let (bundle, manifest) = single_case_bundle(b"19 23\n", b"42\n");

    let run = |source: &str, ml_kb: u64, tl_ms: u64| GradeRequest {
        language: LanguageCode::Cpp20,
        source_code: source.into(),
        limits: limits(tl_ms, ml_kb),
        scoring: JobScoring {
            style: ScoringStyle::Icpc,
            max_score: 100.0,
            checker_type: CheckerType::Diff,
            float_epsilon: None,
            checker_language: None,
        },
        bundle_dir: bundle.path().to_path_buf(),
        manifest: manifest.clone(),
    };

    let ac = engine
        .grade_submission(
            0,
            &run(
                "#include <bits/stdc++.h>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<'\\n';}\n",
                131_072,
                2000,
            ),
        )
        .await
        .expect("ac");
    assert_eq!(ac.verdict, Verdict::Ac);
    assert!(ac.pch_used);

    let wa = engine
        .grade_submission(
            0,
            &run(
                "#include <iostream>\nint main(){std::cout<<0<<'\\n';}\n",
                131_072,
                2000,
            ),
        )
        .await
        .expect("wa");
    assert_eq!(wa.verdict, Verdict::Wa);

    let tle = engine
        .grade_submission(
            0,
            &run(
                "int main(){volatile int x=0;while(1){x++;}}\n",
                131_072,
                500,
            ),
        )
        .await
        .expect("tle");
    assert_eq!(tle.verdict, Verdict::Tle);

    let mle = engine
        .grade_submission(
            0,
            &run(
                "#include <vector>\nint main(){std::vector<char> v(96*1024*1024, 1);return v[0];}\n",
                32_768,
                2000,
            ),
        )
        .await
        .expect("mle");
    assert_eq!(mle.verdict, Verdict::Mle);

    let rte = engine
        .grade_submission(0, &run("int main(){return 1;}\n", 131_072, 2000))
        .await
        .expect("rte");
    assert_eq!(rte.verdict, Verdict::Rte);

    let ce = engine
        .grade_submission(0, &run("int main( { broken }\n", 131_072, 2000))
        .await
        .expect("ce");
    assert_eq!(ce.verdict, Verdict::Ce);
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and cgroups v2"]
async fn isolate_linux_deep_recursion_passes_with_stack_limit() {
    let factory = Arc::new(IsolateSandboxFactory::new(10));
    let engine = BatchEngine::new(factory, linux_languages(), PathBuf::from(LINUX_PCH_DIR));
    let (bundle, manifest) = single_case_bundle(b"200000\n", b"200000\n");

    let dfs_code = r#"
#include <iostream>
long long dfs(int n) {
    volatile char pad[32];
    pad[0] = static_cast<char>(n & 1);
    if (n == 0) return 0;
    return 1 + dfs(n - 1) + (pad[0] & 0);
}
int main() {
    int n;
    std::cin >> n;
    std::cout << dfs(n) << '\n';
}
"#;
    let out = engine
        .grade_submission(
            0,
            &GradeRequest {
                language: LanguageCode::Cpp20,
                source_code: dfs_code.into(),
                limits: limits(3000, 131_072),
                scoring: JobScoring {
                    style: ScoringStyle::Icpc,
                    max_score: 100.0,
                    checker_type: CheckerType::Diff,
                    float_epsilon: None,
                    checker_language: None,
                },
                bundle_dir: bundle.path().to_path_buf(),
                manifest,
            },
        )
        .await
        .expect("deep recursion");
    assert_eq!(out.verdict, Verdict::Ac);
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and cgroups v2"]
async fn isolate_linux_blocks_outbound_network_and_fork_bomb() {
    let factory = Arc::new(IsolateSandboxFactory::new(20));
    let engine = BatchEngine::new(factory, linux_languages(), PathBuf::from(LINUX_PCH_DIR));

    let net_out = engine
        .run_custom(
            0,
            &CustomRunRequest {
                language: LanguageCode::Py312,
                source_code: "import socket\ns = socket.create_connection(('1.1.1.1', 80), timeout=1)\nprint('CONNECTED')\n".into(),
                custom_input: String::new(),
                limits: limits(2000, 131_072),
            },
        )
        .await
        .expect("network test");
    assert_ne!(net_out.verdict, Verdict::Ok);
    assert!(!net_out.result.stdout_text.contains("CONNECTED"));

    let fork_out = engine
        .run_custom(
            0,
            &CustomRunRequest {
                language: LanguageCode::C,
                source_code: "#include <unistd.h>\nint main(){for(int i=0;i<16;i++){if(fork()>0)return 2;}return 0;}\n".into(),
                custom_input: String::new(),
                limits: limits(1000, 65_536),
            },
        )
        .await
        .expect("fork bomb test");
    assert_ne!(fork_out.verdict, Verdict::Se);
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and cgroups v2"]
async fn isolate_linux_cpp20_pch_hit_reduces_compile_time() {
    let langs = linux_languages();
    assert!(verify_pch_hit(Path::new(LINUX_PCH_DIR), &langs));

    let factory: Arc<dyn SandboxFactory> = Arc::new(IsolateSandboxFactory::new(30));
    let with_pch = BatchEngine::new(
        Arc::clone(&factory),
        Arc::clone(&langs),
        PathBuf::from(LINUX_PCH_DIR),
    );
    let no_pch = BatchEngine::new(factory, langs, PathBuf::from("/nonexistent-pch"));

    let req = CustomRunRequest {
        language: LanguageCode::Cpp20,
        source_code: "#include <bits/stdc++.h>\nint main(){std::cout<<42<<'\\n';}\n".into(),
        custom_input: String::new(),
        limits: limits(2000, 131_072),
    };

    let out_with = with_pch.run_custom(0, &req).await.expect("with pch");
    let out_without = no_pch.run_custom(0, &req).await.expect("without pch");

    assert!(out_with.pch_used);
    assert!(!out_without.pch_used);
    assert!(
        out_with.compile_ms < out_without.compile_ms,
        "expected PCH compile ({} ms) < non-PCH compile ({} ms)",
        out_with.compile_ms,
        out_without.compile_ms
    );
}

#[test]
#[ignore = "requires Linux /proc filesystem"]
fn isolate_linux_idle_rss_under_30mb() {
    let status = fs::read_to_string("/proc/self/status").expect("read /proc/self/status");
    let rss_kb = status
        .lines()
        .find_map(|line| {
            line.strip_prefix("VmRSS:")
                .and_then(|rest| rest.split_whitespace().next())
                .and_then(|val| val.parse::<u64>().ok())
        })
        .expect("VmRSS entry");
    assert!(rss_kb < 30_720, "expected RSS < 30 MB, got {rss_kb} KB");
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and all 7 language toolchains"]
async fn isolate_linux_grades_java21_node22_go124_and_rust() {
    let langs = linux_languages();
    let factory: Arc<dyn SandboxFactory> = Arc::new(IsolateSandboxFactory::new(40));
    let engine = BatchEngine::new(factory, langs, PathBuf::from(LINUX_PCH_DIR));

    let samples: [(LanguageCode, &str, &str); 4] = [
        (
            LanguageCode::Java21,
            "import java.util.*;\npublic class Main { public static void main(String[] a) { Scanner s=new Scanner(System.in); System.out.println(s.nextInt()+s.nextInt()); } }\n",
            "public class Main { broken(",
        ),
        (
            LanguageCode::Node22,
            "const fs=require('fs');const [a,b]=fs.readFileSync(0,'utf8').trim().split(/\\s+/).map(Number);console.log(a+b);\n",
            "function broken( {",
        ),
        (
            LanguageCode::Go124,
            "package main\nimport \"fmt\"\nfunc main(){var a,b int;fmt.Scan(&a,&b);fmt.Println(a+b)}\n",
            "package main\nfunc main(){ broken(",
        ),
        (
            LanguageCode::Rust,
            "use std::io;\nfn main(){let mut s=String::new();io::stdin().read_line(&mut s).unwrap();let v:Vec<i64>=s.split_whitespace().map(|x|x.parse().unwrap()).collect();println!(\"{}\",v[0]+v[1]);}\n",
            "fn main(){ let x: = ; }",
        ),
    ];

    for (language, ac_code, ce_code) in samples {
        let ok_out = engine
            .run_custom(
                0,
                &CustomRunRequest {
                    language,
                    source_code: ac_code.to_string(),
                    custom_input: "12 30\n".to_string(),
                    limits: limits(4000, 262_144),
                },
            )
            .await
            .expect("custom run ac");
        assert_eq!(ok_out.verdict, Verdict::Ok, "expected OK for {language:?}");
        assert_eq!(ok_out.result.stdout_text.trim(), "42");

        let ce_out = engine
            .run_custom(
                0,
                &CustomRunRequest {
                    language,
                    source_code: ce_code.to_string(),
                    custom_input: String::new(),
                    limits: limits(4000, 262_144),
                },
            )
            .await
            .expect("custom run ce");
        assert_eq!(ce_out.verdict, Verdict::Ce, "expected CE for {language:?}");
    }
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and cgroups v2"]
async fn isolate_linux_functional_cpp20_grades_ac_wa_and_ce() {
    let temp = TempDir::new().expect("tempdir");
    let bundle_dir = temp.path().join("bundle");
    let grader_dir = bundle_dir.join("grader").join("cpp20");
    fs::create_dir_all(&grader_dir).expect("grader dir");
    fs::write(grader_dir.join("sum.h"), b"int add(int a, int b);\n").expect("write sum.h");
    fs::write(
        grader_dir.join("grader.cpp"),
        b"#include <iostream>\n#include \"sum.h\"\nint main(){int a,b;std::cin>>a>>b;std::cout<<add(a,b)<<'\\n';}\n",
    )
    .expect("write grader.cpp");
    fs::write(bundle_dir.join("p_1.in"), b"20 22\n").expect("write in");
    fs::write(bundle_dir.join("p_1.out"), b"42\n").expect("write out");

    let mut graders = HashMap::new();
    graders.insert(
        LanguageCode::Cpp20,
        vec![
            "grader/cpp20/sum.h".to_string(),
            "grader/cpp20/grader.cpp".to_string(),
        ],
    );

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Functional,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "p_1.in".into(),
                output: "p_1.out".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: None,
        graders,
    };

    let langs = linux_languages();
    let factory: Arc<dyn SandboxFactory> = Arc::new(IsolateSandboxFactory::new(50));
    let engine = BatchEngine::new(factory, langs, PathBuf::from(LINUX_PCH_DIR));
    let scoring = JobScoring {
        style: ScoringStyle::Ioi,
        max_score: 100.0,
        checker_type: CheckerType::Diff,
        float_epsilon: None,
        checker_language: None,
    };

    let base_req = |source: &str| GradeRequest {
        language: LanguageCode::Cpp20,
        source_code: source.into(),
        limits: limits(2000, 131_072),
        scoring: scoring.clone(),
        bundle_dir: bundle_dir.clone(),
        manifest: manifest.clone(),
    };

    let ac = engine
        .grade_functional(
            0,
            &base_req("#include \"sum.h\"\nint add(int a, int b){return a+b;}\n"),
        )
        .await
        .expect("functional ac");
    assert_eq!(ac.verdict, Verdict::Ac);

    let wa = engine
        .grade_functional(
            0,
            &base_req("#include \"sum.h\"\nint add(int a, int b){return a-b;}\n"),
        )
        .await
        .expect("functional wa");
    assert_eq!(wa.verdict, Verdict::Wa);

    let ce = engine
        .grade_functional(0, &base_req("int add( { broken"))
        .await
        .expect("functional ce");
    assert_eq!(ce.verdict, Verdict::Ce);
}

#[tokio::test]
#[ignore = "requires Linux container with isolate >= v2.0 and cgroups v2"]
async fn isolate_linux_interactive_pipes_deadlock_and_partial_scoring() {
    use reejudge_worker::contracts::ManifestCustomScorer;

    let temp = TempDir::new().expect("tempdir");
    let bundle_dir = temp.path().join("bundle_interactive");
    fs::create_dir_all(&bundle_dir).expect("bundle dir");
    fs::write(
        bundle_dir.join("communicator.cpp"),
        br#"#include <fstream>
#include <iostream>
#include <string>
int main(int argc, char** argv) {
    std::ifstream fin(argv[1]);
    std::ofstream flog(argv[2]);
    std::string mode;
    fin >> mode;
    std::cout << "1 100\n" << std::flush;
    int guess = 0;
    if (!(std::cin >> guess)) {
        flog << "WA\n";
        return 0;
    }
    if (guess == 42) {
        std::cout << "CORRECT\n" << std::flush;
        flog << "AC\n";
    } else if (guess == 21) {
        flog << "OK 50%\n";
    } else {
        flog << "WA\n";
    }
    return 0;
}
"#,
    )
    .expect("write communicator.cpp");
    fs::write(bundle_dir.join("i_1.in"), b"42\n").expect("write in");

    let manifest = BundleManifest {
        schema_version: 1,
        mode: ManifestMode::Interactive,
        subtasks: vec![],
        test_groups: vec![ManifestTestGroup {
            id: -1,
            test_cases: vec![ManifestTestCase {
                case_index: 1,
                input: "i_1.in".into(),
                output: "".into(),
                subtask_ids: vec![-1],
            }],
        }],
        custom_scorer: None,
        communicator: Some(ManifestCustomScorer {
            path: "communicator.cpp".into(),
            language: LanguageCode::Cpp20,
        }),
        graders: HashMap::new(),
    };

    let langs = linux_languages();
    let factory: Arc<dyn SandboxFactory> = Arc::new(IsolateSandboxFactory::new(60));
    let engine = BatchEngine::new(factory, langs, PathBuf::from(LINUX_PCH_DIR));
    let base_req = |source: &str| GradeRequest {
        language: LanguageCode::Cpp20,
        source_code: source.into(),
        limits: limits(500, 131_072),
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

    let ac = engine
        .grade_interactive(
            0,
            &base_req("#include <iostream>\nint main(){int l,r;std::cin>>l>>r;std::cout<<42<<'\\n'<<std::flush;}\n"),
        )
        .await
        .expect("interactive ac");
    assert_eq!(ac.verdict, Verdict::Ac);

    let partial = engine
        .grade_interactive(
            0,
            &base_req("#include <iostream>\nint main(){int l,r;std::cin>>l>>r;std::cout<<21<<'\\n'<<std::flush;}\n"),
        )
        .await
        .expect("interactive partial");
    assert_eq!(partial.verdict, Verdict::Ok);
    assert_eq!(partial.raw_score, 50.0);

    let tle = engine
        .grade_interactive(0, &base_req("int main(){ while(true){} }\n"))
        .await
        .expect("interactive deadlock");
    assert_eq!(tle.verdict, Verdict::Tle);
}
