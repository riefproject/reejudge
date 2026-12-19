use std::fs::{self, File};
use std::io::{Cursor, Read, Write};
use std::path::{Component, Path, PathBuf};

use sha2::{Digest, Sha256};
use zip::ZipArchive;

use crate::error::WorkerError;

pub const DEFAULT_MAX_ARCHIVE_BYTES: usize = 50 * 1024 * 1024;
pub const DEFAULT_MAX_EXTRACTED_BYTES: u64 = 200 * 1024 * 1024;
pub const DEFAULT_MAX_FILES: usize = 200;

const READ_CHUNK_BYTES: usize = 64 * 1024;
const SYMLINK_MODE_MASK: u32 = 0o170000;
const SYMLINK_MODE_VALUE: u32 = 0o120000;

#[derive(Debug, Clone, Copy)]
pub struct ZipExtractLimits {
    pub max_archive_bytes: usize,
    pub max_extracted_bytes: u64,
    pub max_files: usize,
}

impl Default for ZipExtractLimits {
    fn default() -> Self {
        Self {
            max_archive_bytes: DEFAULT_MAX_ARCHIVE_BYTES,
            max_extracted_bytes: DEFAULT_MAX_EXTRACTED_BYTES,
            max_files: DEFAULT_MAX_FILES,
        }
    }
}

pub fn verify_sha256(bytes: &[u8], expected_hex: &str) -> Result<(), WorkerError> {
    if expected_hex.len() != 64 || !expected_hex.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(WorkerError::Bundle(format!(
            "invalid expected sha256 hex digest: '{expected_hex}'"
        )));
    }
    let actual_hex = hex::encode(Sha256::digest(bytes));
    if !actual_hex.eq_ignore_ascii_case(expected_hex) {
        return Err(WorkerError::Bundle(format!(
            "bundle SHA-256 mismatch: expected {expected_hex}, got {actual_hex}"
        )));
    }
    Ok(())
}

pub fn extract_verified_zip(
    zip_bytes: &[u8],
    dest_dir: &Path,
    limits: ZipExtractLimits,
) -> Result<u64, WorkerError> {
    if zip_bytes.is_empty() || zip_bytes.len() > limits.max_archive_bytes {
        return Err(WorkerError::Bundle(format!(
            "ZIP archive size {} outside allowed bounds (1..={})",
            zip_bytes.len(),
            limits.max_archive_bytes
        )));
    }

    fs::create_dir_all(dest_dir)?;
    let result = extract_zip_into(zip_bytes, dest_dir, limits);
    if result.is_err() {
        let _ = fs::remove_dir_all(dest_dir);
    }
    result
}

fn extract_zip_into(
    zip_bytes: &[u8],
    dest_dir: &Path,
    limits: ZipExtractLimits,
) -> Result<u64, WorkerError> {
    let mut archive = ZipArchive::new(Cursor::new(zip_bytes))
        .map_err(|err| WorkerError::Bundle(format!("corrupted ZIP archive: {err}")))?;

    inspect_zip_headers(&mut archive, limits)?;

    let mut actual_extracted = 0u64;
    let mut chunk = vec![0u8; READ_CHUNK_BYTES];

    for idx in 0..archive.len() {
        let mut entry = archive
            .by_index(idx)
            .map_err(|err| WorkerError::Bundle(format!("failed reading ZIP entry: {err}")))?;
        if entry.is_dir() {
            continue;
        }
        let rel_path = validate_safe_rel_path(entry.name())?;
        let out_path = dest_dir.join(rel_path);
        if let Some(parent) = out_path.parent() {
            fs::create_dir_all(parent)?;
        }

        let mut out_file = File::create(&out_path)?;
        loop {
            let n = entry.read(&mut chunk)?;
            if n == 0 {
                break;
            }
            actual_extracted = actual_extracted.saturating_add(n as u64);
            if actual_extracted > limits.max_extracted_bytes {
                return Err(WorkerError::Bundle(format!(
                    "ZIP actual extracted bytes exceed limit {}",
                    limits.max_extracted_bytes
                )));
            }
            out_file.write_all(&chunk[..n])?;
        }
    }

    Ok(actual_extracted)
}

fn inspect_zip_headers(
    archive: &mut ZipArchive<Cursor<&[u8]>>,
    limits: ZipExtractLimits,
) -> Result<(), WorkerError> {
    let mut file_count = 0usize;
    let mut declared_bytes = 0u64;

    for idx in 0..archive.len() {
        let entry = archive
            .by_index_raw(idx)
            .map_err(|err| WorkerError::Bundle(format!("failed inspecting ZIP header: {err}")))?;

        if let Some(mode) = entry.unix_mode() {
            if (mode & SYMLINK_MODE_MASK) == SYMLINK_MODE_VALUE {
                return Err(WorkerError::Bundle(format!(
                    "ZIP archive contains forbidden symlink: '{}'",
                    entry.name()
                )));
            }
        }

        if entry.is_dir() {
            let trimmed = entry.name().trim_end_matches('/');
            if !trimmed.is_empty() {
                validate_safe_rel_path(trimmed)?;
            }
            continue;
        }

        validate_safe_rel_path(entry.name())?;
        file_count += 1;
        if file_count > limits.max_files {
            return Err(WorkerError::Bundle(format!(
                "ZIP archive exceeds max file count ({})",
                limits.max_files
            )));
        }

        declared_bytes = declared_bytes.saturating_add(entry.size());
        if declared_bytes > limits.max_extracted_bytes {
            return Err(WorkerError::Bundle(format!(
                "ZIP declared uncompressed size exceeds limit ({})",
                limits.max_extracted_bytes
            )));
        }
    }

    Ok(())
}

fn validate_safe_rel_path(raw: &str) -> Result<PathBuf, WorkerError> {
    if raw.is_empty()
        || raw.contains('\0')
        || raw.contains('\\')
        || raw.starts_with('/')
        || has_windows_drive_prefix(raw)
    {
        return Err(WorkerError::Bundle(format!("unsafe ZIP path: '{raw}'")));
    }

    let mut clean = PathBuf::new();
    for component in Path::new(raw).components() {
        match component {
            Component::Normal(part) => clean.push(part),
            Component::CurDir
            | Component::ParentDir
            | Component::RootDir
            | Component::Prefix(_) => {
                return Err(WorkerError::Bundle(format!(
                    "ZIP path contains disallowed traversal segment: '{raw}'"
                )));
            }
        }
    }

    if clean.as_os_str().is_empty() {
        return Err(WorkerError::Bundle(format!("empty ZIP path: '{raw}'")));
    }
    Ok(clean)
}

fn has_windows_drive_prefix(raw: &str) -> bool {
    let bytes = raw.as_bytes();
    bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':'
}
