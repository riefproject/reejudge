use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Instant;

use crate::config::LanguageProfile;
use crate::contracts::JobLimits;
use crate::error::WorkerError;
use crate::sandbox::{
    truncate_utf8_bytes, SandboxFactory, SandboxMount, SandboxRunSpec,
    DEFAULT_OUTPUT_TRUNCATE_BYTES,
};

const COMPILE_FSIZE_KB: u64 = 65_536;
const COMPILE_WALL_EXTRA_MS: u64 = 5_000;
const COMPILE_OUT_FILENAME: &str = "compile.out";
const COMPILE_ERR_FILENAME: &str = "compile.err";
const DEFAULT_INCLUDE_DIR: &str = "/opt/reejudge/include";
const FALLBACK_GOCACHE_DIR: &str = "/tmp/gocache";
const GOCACHE_TRIM_MAX_AGE_SECS: u64 = 3_600;

#[derive(Debug, Clone)]
pub struct CompileOutcome {
    pub succeeded: bool,
    pub executable_bytes: Vec<u8>,
    pub extra_artifacts: Vec<(String, Vec<u8>)>,
    pub compilation_output: String,
    pub compile_ms: u64,
    pub pch_used: bool,
}

pub struct SolutionCompiler {
    sandbox_factory: Arc<dyn SandboxFactory>,
    pch_dir: PathBuf,
}

impl SolutionCompiler {
    pub fn new(sandbox_factory: Arc<dyn SandboxFactory>, pch_dir: PathBuf) -> Self {
        Self {
            sandbox_factory,
            pch_dir,
        }
    }

    pub async fn compile(
        &self,
        slot_index: u32,
        profile: &LanguageProfile,
        source_code: &str,
        limits: &JobLimits,
    ) -> Result<CompileOutcome, WorkerError> {
        self.compile_internal(slot_index, profile, source_code, &[], limits, false)
            .await
    }

    pub async fn compile_helper_program(
        &self,
        slot_index: u32,
        profile: &LanguageProfile,
        source_code: &str,
        limits: &JobLimits,
    ) -> Result<CompileOutcome, WorkerError> {
        self.compile_internal(slot_index, profile, source_code, &[], limits, true)
            .await
    }

    pub async fn compile_with_support_files(
        &self,
        slot_index: u32,
        profile: &LanguageProfile,
        source_code: &str,
        support_files: &[(String, Vec<u8>)],
        limits: &JobLimits,
    ) -> Result<CompileOutcome, WorkerError> {
        self.compile_internal(
            slot_index,
            profile,
            source_code,
            support_files,
            limits,
            false,
        )
        .await
    }

    async fn compile_internal(
        &self,
        slot_index: u32,
        profile: &LanguageProfile,
        source_code: &str,
        support_files: &[(String, Vec<u8>)],
        limits: &JobLimits,
        mount_helper_include: bool,
    ) -> Result<CompileOutcome, WorkerError> {
        let compile_box = self.sandbox_factory.create_box(slot_index)?;
        for (name, bytes) in support_files {
            compile_box.write_file(name, bytes)?;
        }
        compile_box.write_file(&profile.source_filename, source_code.as_bytes())?;

        let primary_source = resolve_primary_source(profile, support_files);
        let extra_sources: Vec<String> = support_files
            .iter()
            .map(|(name, _)| name.clone())
            .filter(|name| is_compilable_source_file(name, primary_source))
            .collect();
        let (spec, pch_used) = self.build_compile_spec(
            profile,
            primary_source,
            &extra_sources,
            limits,
            mount_helper_include,
        );
        let started = Instant::now();
        let out = compile_box.run(&spec).await?;
        let compile_ms = started.elapsed().as_millis() as u64;

        let compilation_output = format_compile_log(&out.stdout_truncated, &out.stderr_truncated);
        if out.verdict_override.is_some() {
            return Ok(CompileOutcome {
                succeeded: false,
                executable_bytes: Vec::new(),
                extra_artifacts: Vec::new(),
                compilation_output,
                compile_ms,
                pch_used,
            });
        }

        let executable_bytes = compile_box.read_file(&profile.executable_filename)?;
        let extra_artifacts = collect_extra_artifacts(compile_box.work_dir(), profile)?;
        Ok(CompileOutcome {
            succeeded: true,
            executable_bytes,
            extra_artifacts,
            compilation_output,
            compile_ms,
            pch_used,
        })
    }

    fn build_compile_spec(
        &self,
        profile: &LanguageProfile,
        primary_source: &str,
        extra_sources: &[String],
        limits: &JobLimits,
        mount_helper_include: bool,
    ) -> (SandboxRunSpec, bool) {
        let mut command = vec![profile.compiler.clone()];
        let mut mounts = Vec::new();
        let pch_mount = self.resolve_pch_mount(profile);
        let pch_used = pch_mount.is_some();

        if let Some(mount) = pch_mount {
            command.push(format!("-I{}", mount.sandbox_path));
            mounts.push(mount);
        }
        if mount_helper_include {
            if let Some(include_mount) = resolve_helper_include_mount(profile) {
                command.push(format!("-I{}", include_mount.sandbox_path));
                mounts.push(include_mount);
            }
        }

        command.extend(expand_placeholders(
            &profile.compile_args,
            primary_source,
            &profile.executable_filename,
        ));
        command.extend(extra_sources.iter().cloned());

        let mut env = sorted_env_pairs(&profile.compile_env);
        if let Some(gocache_mount) = resolve_gocache_mount(&mut env) {
            mounts.push(gocache_mount);
        }

        let spec = SandboxRunSpec {
            command,
            stdin_file: None,
            stdout_file: Some(COMPILE_OUT_FILENAME.to_string()),
            stderr_file: Some(COMPILE_ERR_FILENAME.to_string()),
            time_limit_ms: limits.compile_time_limit_ms,
            wall_time_limit_ms: limits
                .compile_time_limit_ms
                .saturating_add(COMPILE_WALL_EXTRA_MS),
            memory_limit_kb: limits.compile_memory_limit_kb,
            stack_limit_kb: limits.compile_memory_limit_kb,
            max_processes: profile.compile_processes,
            max_file_size_kb: COMPILE_FSIZE_KB,
            mounts,
            env,
            enable_extra_time: false,
        };
        (spec, pch_used)
    }

    fn resolve_pch_mount(&self, profile: &LanguageProfile) -> Option<SandboxMount> {
        if !profile.pch_enabled {
            return None;
        }
        let header = profile.pch_header.as_deref()?;
        if !self.pch_dir.join(format!("{header}.gch")).exists() {
            return None;
        }
        Some(SandboxMount {
            host_path: self.pch_dir.clone(),
            sandbox_path: self.pch_dir.to_string_lossy().to_string(),
            read_only: true,
        })
    }
}

pub fn expand_placeholders(args: &[String], source: &str, executable: &str) -> Vec<String> {
    args.iter()
        .map(|arg| {
            arg.replace("{source}", source)
                .replace("{output}", executable)
                .replace("{executable}", executable)
        })
        .collect()
}

pub fn expand_run_command(
    args: &[String],
    source: &str,
    executable: &str,
    memory_limit_kb: u64,
) -> Vec<String> {
    let memory_limit_mb = (memory_limit_kb / 1024).max(16).to_string();
    expand_placeholders(args, source, executable)
        .into_iter()
        .map(|arg| arg.replace("{memory_limit_mb}", &memory_limit_mb))
        .collect()
}

pub fn sorted_env_pairs(env_map: &HashMap<String, String>) -> Vec<(String, String)> {
    let mut pairs: Vec<(String, String)> = env_map
        .iter()
        .map(|(k, v)| (k.clone(), v.clone()))
        .collect();
    pairs.sort_by(|a, b| a.0.cmp(&b.0));
    pairs
}

pub fn resolve_gocache_mount(env_pairs: &mut [(String, String)]) -> Option<SandboxMount> {
    let entry = env_pairs.iter_mut().find(|(k, _)| k == "GOCACHE")?;
    if entry.1.starts_with("/tmp") {
        return None;
    }
    let host_path = PathBuf::from(&entry.1);
    if host_path.is_dir() {
        refresh_gocache_trim_timestamp(&host_path);
        return Some(SandboxMount {
            host_path,
            sandbox_path: entry.1.clone(),
            read_only: true,
        });
    }
    entry.1 = FALLBACK_GOCACHE_DIR.to_string();
    None
}

fn refresh_gocache_trim_timestamp(gocache_dir: &Path) {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    if now == 0 {
        return;
    }
    let trim_path = gocache_dir.join("trim.txt");
    let needs_refresh = match fs::read_to_string(&trim_path) {
        Ok(raw) => match raw.trim().parse::<u64>() {
            Ok(ts) => ts > now || now.saturating_sub(ts) >= GOCACHE_TRIM_MAX_AGE_SECS,
            Err(_) => true,
        },
        Err(_) => true,
    };
    if needs_refresh {
        if let Err(err) = fs::write(&trim_path, now.to_string()) {
            tracing::warn!(
                path = %trim_path.display(),
                error = %err,
                "failed to refresh GOCACHE trim.txt timestamp"
            );
        }
    }
}

fn resolve_helper_include_mount(profile: &LanguageProfile) -> Option<SandboxMount> {
    if !profile.source_filename.ends_with(".c") && !profile.source_filename.ends_with(".cpp") {
        return None;
    }
    let dir =
        std::env::var("REEJUDGE_INCLUDE_DIR").unwrap_or_else(|_| DEFAULT_INCLUDE_DIR.to_string());
    let path = PathBuf::from(&dir);
    if !path.is_dir() {
        return None;
    }
    Some(SandboxMount {
        host_path: path,
        sandbox_path: dir,
        read_only: true,
    })
}

fn resolve_primary_source<'a>(
    profile: &'a LanguageProfile,
    support_files: &'a [(String, Vec<u8>)],
) -> &'a str {
    if profile.source_filename == "main.rs" {
        if let Some((name, _)) = support_files.iter().find(|(n, _)| n == "grader.rs") {
            return name.as_str();
        }
    }
    &profile.source_filename
}

fn collect_extra_artifacts(
    work_dir: &Path,
    profile: &LanguageProfile,
) -> Result<Vec<(String, Vec<u8>)>, WorkerError> {
    if !profile.executable_filename.ends_with(".class") {
        return Ok(Vec::new());
    }
    let mut names = Vec::new();
    for entry in fs::read_dir(work_dir)? {
        let entry = entry?;
        let file_name = entry.file_name();
        let Some(name) = file_name.to_str() else {
            continue;
        };
        if name.ends_with(".class") && name != profile.executable_filename {
            names.push(name.to_string());
        }
    }
    names.sort();
    let mut artifacts = Vec::with_capacity(names.len());
    for name in names {
        let bytes = fs::read(work_dir.join(&name))?;
        artifacts.push((name, bytes));
    }
    Ok(artifacts)
}

fn is_compilable_source_file(filename: &str, primary_source: &str) -> bool {
    if filename == primary_source {
        return false;
    }
    filename.ends_with(".c")
        || filename.ends_with(".cpp")
        || filename.ends_with(".cc")
        || filename.ends_with(".java")
        || filename.ends_with(".go")
}

fn format_compile_log(stdout: &str, stderr: &str) -> String {
    let raw = if !stderr.is_empty() { stderr } else { stdout };
    truncate_utf8_bytes(raw.as_bytes(), DEFAULT_OUTPUT_TRUNCATE_BYTES)
}
