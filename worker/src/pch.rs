use std::fs;
use std::path::Path;
use std::process::Command;

use uuid::Uuid;

use crate::config::LanguagesConfig;
use crate::contracts::LanguageCode;

const PCH_PROBE_SOURCE: &str = "#include <bits/stdc++.h>\nint main() { return 0; }\n";

pub fn verify_pch_hit(pch_dir: &Path, languages: &LanguagesConfig) -> bool {
    let Ok(profile) = languages.profile(LanguageCode::Cpp20) else {
        return false;
    };
    if !profile.pch_enabled {
        return false;
    }
    let Some(header) = profile.pch_header.as_deref() else {
        return false;
    };
    let gch_path = pch_dir.join(format!("{header}.gch"));
    if !gch_path.exists() {
        return false;
    }

    let probe_path =
        std::env::temp_dir().join(format!("reejudge-pch-probe-{}.cpp", Uuid::new_v4()));
    if fs::write(&probe_path, PCH_PROBE_SOURCE).is_err() {
        return false;
    }

    let mut cmd = Command::new(&profile.compiler);
    cmd.arg("-H")
        .arg(format!("-I{}", pch_dir.display()))
        .args(&profile.pch_flags)
        .arg("-fsyntax-only")
        .arg(&probe_path);

    let output = cmd.output();
    let _ = fs::remove_file(&probe_path);

    match output {
        Ok(out) if out.status.success() => {
            let stderr = String::from_utf8_lossy(&out.stderr);
            stderr_confirms_pch_hit(&stderr, &gch_path)
        }
        _ => false,
    }
}

pub fn stderr_confirms_pch_hit(stderr: &str, gch_path: &Path) -> bool {
    let expected = format!("! {}", gch_path.display());
    stderr.lines().any(|line| line.trim() == expected)
}
