use std::collections::HashMap;
use std::io::{Cursor, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use reejudge_worker::bundle::cache::LocalBundleCache;
use reejudge_worker::bundle::hmac_client::{
    build_bundle_path, sign_worker_request, HmacBundleClient,
};
use reejudge_worker::bundle::zip_extract::{extract_verified_zip, ZipExtractLimits};
use reejudge_worker::bundle::{load_bundle_manifest, BundleStore};
use sha2::{Digest, Sha256};
use tempfile::TempDir;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;
use zip::write::SimpleFileOptions;
use zip::ZipWriter;

const TEST_API_KEY: &str = "worker-test-key";
const TEST_HMAC_SECRET: &str = "worker-test-secret";

fn build_zip(entries: &[(&str, &[u8])]) -> Vec<u8> {
    let mut cursor = Cursor::new(Vec::new());
    {
        let mut writer = ZipWriter::new(&mut cursor);
        let opts =
            SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
        for (name, data) in entries {
            writer.start_file(*name, opts).expect("start file");
            writer.write_all(data).expect("write data");
        }
        writer.finish().expect("finish zip");
    }
    cursor.into_inner()
}

fn sha256_hex(bytes: &[u8]) -> String {
    hex::encode(Sha256::digest(bytes))
}

async fn spawn_mock_bundle_server(
    routes: Arc<HashMap<String, Vec<u8>>>,
    hit_counter: Arc<AtomicUsize>,
    delay_ms: u64,
) -> String {
    let listener = TcpListener::bind("127.0.0.1:0").await.expect("bind");
    let addr = listener.local_addr().expect("local_addr");

    tokio::spawn(async move {
        loop {
            let Ok((mut socket, _)) = listener.accept().await else {
                break;
            };
            let routes = Arc::clone(&routes);
            let hits = Arc::clone(&hit_counter);
            tokio::spawn(async move {
                let mut buf = vec![0u8; 8192];
                let Ok(n) = socket.read(&mut buf).await else {
                    return;
                };
                if n == 0 {
                    return;
                }
                let req_text = String::from_utf8_lossy(&buf[..n]);
                let mut lines = req_text.lines();
                let first_line = lines.next().unwrap_or("");
                let mut parts = first_line.split_whitespace();
                let method = parts.next().unwrap_or("");
                let path = parts.next().unwrap_or("");

                let mut headers: HashMap<String, String> = HashMap::new();
                for line in lines {
                    if let Some((k, v)) = line.split_once(':') {
                        headers.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
                    }
                }

                let auth_ok = headers
                    .get("authorization")
                    .is_some_and(|v| v == &format!("Bearer {TEST_API_KEY}"));
                let ts_val = headers
                    .get("x-reejudge-timestamp")
                    .and_then(|v| v.parse::<i64>().ok());
                let sig_ok = match (ts_val, headers.get("x-reejudge-signature")) {
                    (Some(ts), Some(sig)) => {
                        sign_worker_request(method, path, ts, TEST_HMAC_SECRET)
                            .is_ok_and(|expected| expected == *sig)
                    }
                    _ => false,
                };

                if !auth_ok || !sig_ok || !path.ends_with('/') {
                    let resp = "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
                    let _ = socket.write_all(resp.as_bytes()).await;
                    return;
                }

                hits.fetch_add(1, Ordering::SeqCst);
                if delay_ms > 0 {
                    tokio::time::sleep(Duration::from_millis(delay_ms)).await;
                }

                if let Some(body) = routes.get(path) {
                    let header = format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                        body.len()
                    );
                    let _ = socket.write_all(header.as_bytes()).await;
                    let _ = socket.write_all(body).await;
                } else {
                    let resp =
                        "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
                    let _ = socket.write_all(resp.as_bytes()).await;
                }
            });
        }
    });

    format!("http://{addr}")
}

#[tokio::test]
async fn single_flight_downloads_bundle_once_for_eight_concurrent_requests() {
    let manifest_bytes = br#"{"schema_version":1,"mode":"BATCH","subtasks":[],"test_groups":[{"id":-1,"test_cases":[{"case_index":1,"input":"p_1.in","output":"p_1.out","subtask_ids":[-1]}]}],"custom_scorer":null}"#;
    let zip_bytes = build_zip(&[
        ("manifest.json", manifest_bytes),
        ("p_1.in", b"1 2\n"),
        ("p_1.out", b"3\n"),
    ]);
    let sha = sha256_hex(&zip_bytes);
    let path = build_bundle_path(107, &sha);

    let mut routes = HashMap::new();
    routes.insert(path, zip_bytes);
    let hits = Arc::new(AtomicUsize::new(0));
    let base_url = spawn_mock_bundle_server(Arc::new(routes), Arc::clone(&hits), 60).await;

    let tmp = TempDir::new().expect("temp dir");
    let client =
        HmacBundleClient::new(base_url, TEST_API_KEY.into(), TEST_HMAC_SECRET.into()).expect("c");
    let cache = Arc::new(LocalBundleCache::new(
        tmp.path().to_path_buf(),
        64 * 1024 * 1024,
        client,
        ZipExtractLimits::default(),
    ));

    let mut handles = Vec::new();
    for _ in 0..8 {
        let c = Arc::clone(&cache);
        let s = sha.clone();
        handles.push(tokio::spawn(async move { c.ensure_bundle(107, &s).await }));
    }

    let mut dirs = Vec::new();
    for handle in handles {
        let dir = handle.await.expect("join").expect("ensure_bundle");
        dirs.push(dir);
    }

    assert_eq!(hits.load(Ordering::SeqCst), 1);
    for dir in &dirs {
        assert_eq!(dir, &dirs[0]);
        assert!(dir.join("p_1.in").exists());
        let manifest = load_bundle_manifest(dir).expect("load manifest");
        assert_eq!(manifest.schema_version, 1);
    }
}

#[tokio::test]
async fn sha256_mismatch_fails_cleanly_without_leaving_residue() {
    let zip_bytes = build_zip(&[("p_1.in", b"1\n"), ("p_1.out", b"1\n")]);
    let fake_sha = "a".repeat(64);
    let path = build_bundle_path(55, &fake_sha);

    let mut routes = HashMap::new();
    routes.insert(path, zip_bytes);
    let hits = Arc::new(AtomicUsize::new(0));
    let base_url = spawn_mock_bundle_server(Arc::new(routes), hits, 0).await;

    let tmp = TempDir::new().expect("temp dir");
    let client =
        HmacBundleClient::new(base_url, TEST_API_KEY.into(), TEST_HMAC_SECRET.into()).expect("c");
    let cache = LocalBundleCache::new(
        tmp.path().to_path_buf(),
        64 * 1024 * 1024,
        client,
        ZipExtractLimits::default(),
    );

    assert!(cache.ensure_bundle(55, &fake_sha).await.is_err());
    assert!(!tmp.path().join("55").join(&fake_sha).exists());
}

#[test]
fn zip_extractor_blocks_zip_slip_and_zip_bomb() {
    let tmp = TempDir::new().expect("temp dir");

    let slip_zip = build_zip(&[("../escape.txt", b"owned")]);
    let slip_dir = tmp.path().join("slip");
    assert!(extract_verified_zip(&slip_zip, &slip_dir, ZipExtractLimits::default()).is_err());
    assert!(!slip_dir.exists());

    let bomb_zip = build_zip(&[("big.bin", &vec![b'0'; 64 * 1024])]);
    let bomb_dir = tmp.path().join("bomb");
    let tight_limits = ZipExtractLimits {
        max_archive_bytes: 1024 * 1024,
        max_extracted_bytes: 8 * 1024,
        max_files: 10,
    };
    assert!(extract_verified_zip(&bomb_zip, &bomb_dir, tight_limits).is_err());
    assert!(!bomb_dir.exists());
}

#[tokio::test]
async fn lru_eviction_removes_oldest_bundle_when_over_quota() {
    let payload_a = vec![b'A'; 16 * 1024];
    let payload_b = vec![b'B'; 16 * 1024];
    let zip_a = build_zip(&[("a.in", &payload_a)]);
    let zip_b = build_zip(&[("b.in", &payload_b)]);
    let sha_a = sha256_hex(&zip_a);
    let sha_b = sha256_hex(&zip_b);

    let mut routes = HashMap::new();
    routes.insert(build_bundle_path(1, &sha_a), zip_a);
    routes.insert(build_bundle_path(2, &sha_b), zip_b);
    let hits = Arc::new(AtomicUsize::new(0));
    let base_url = spawn_mock_bundle_server(Arc::new(routes), hits, 0).await;

    let tmp = TempDir::new().expect("temp dir");
    let client =
        HmacBundleClient::new(base_url, TEST_API_KEY.into(), TEST_HMAC_SECRET.into()).expect("c");
    // Quota allows 1 bundle (~16 KB) but not 2 (~32 KB).
    let cache = LocalBundleCache::new(
        tmp.path().to_path_buf(),
        20 * 1024,
        client,
        ZipExtractLimits::default(),
    );

    let dir_a = cache.ensure_bundle(1, &sha_a).await.expect("bundle a");
    assert!(dir_a.is_dir());

    tokio::time::sleep(Duration::from_millis(50)).await;

    let dir_b = cache.ensure_bundle(2, &sha_b).await.expect("bundle b");
    assert!(dir_b.is_dir());
    assert!(!dir_a.exists(), "oldest bundle A must be evicted by LRU");
}
