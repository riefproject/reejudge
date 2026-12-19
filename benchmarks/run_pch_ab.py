from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from benchmarks.metrics_calculator import PchComparisonReport, compute_pch_ab_comparison  # noqa: E402

DEFAULT_SOURCE = Path(__file__).resolve().parent / "fixtures" / "a_plus_b.cpp"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "results"


def _compile_once(
    *,
    compiler: str,
    source_path: Path,
    output_bin: Path,
    pch_dir: Path | None,
) -> tuple[float, bool]:
    cmd = [compiler, "-std=c++20", "-O2", "-pipe"]
    if pch_dir is not None:
        cmd.extend([f"-I{pch_dir}", "-H"])
    cmd.extend(["-o", str(output_bin), str(source_path)])

    started = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    if proc.returncode != 0:
        raise RuntimeError(f"Compilation failed ({compiler}): {proc.stderr.strip()}")
    pch_hit = any(line.startswith("! ") for line in proc.stderr.splitlines())
    return round(elapsed_ms, 3), pch_hit


def run_pch_ab_experiment(
    *,
    runs: int,
    compiler: str,
    source_path: Path,
    pch_dir: Path,
    output_dir: Path,
    dry_run: bool,
) -> PchComparisonReport:
    if dry_run:
        without_ms = [920.0 + (i % 7) * 8.0 for i in range(runs)]
        with_ms = [210.0 + (i % 5) * 4.0 for i in range(runs)]
    else:
        without_ms = []
        with_ms = []
        with tempfile.TemporaryDirectory(prefix="reejudge-pch-ab-") as tmp_dir:
            out_bin = Path(tmp_dir) / "main"
            for _ in range(runs):
                ms_no, _ = _compile_once(
                    compiler=compiler,
                    source_path=source_path,
                    output_bin=out_bin,
                    pch_dir=None,
                )
                without_ms.append(ms_no)
                ms_yes, hit = _compile_once(
                    compiler=compiler,
                    source_path=source_path,
                    output_bin=out_bin,
                    pch_dir=pch_dir,
                )
                if not hit:
                    raise RuntimeError(
                        f"Expected PCH hit from {pch_dir} but compiler reported miss."
                    )
                with_ms.append(ms_yes)

    report = compute_pch_ab_comparison(without_ms, with_ms)
    _write_pch_outputs(output_dir, without_ms, with_ms, report)
    return report


def _write_pch_outputs(
    output_dir: Path,
    without_ms: list[float],
    with_ms: list[float],
    report: PchComparisonReport,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "pch_ab_results.json").write_text(
        json.dumps(report.to_dict(), indent=2),
        encoding="utf-8",
    )

    with (output_dir / "pch_ab_raw.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["run_index", "without_pch_ms", "with_pch_ms"])
        for idx, (no_ms, yes_ms) in enumerate(zip(without_ms, with_ms, strict=True), start=1):
            writer.writerow([idx, no_ms, yes_ms])

    summary_md = "\n".join(
        [
            "# A/B Precompiled Header (`bits/stdc++.h.gch`) Benchmark Summary",
            "",
            "| Arm | Runs | Mean (ms) | P50 (ms) | P95 (ms) |",
            "| :--- | :---: | :---: | :---: | :---: |",
            f"| Without PCH | {report.without_pch.count} | {report.without_pch.mean:.2f} "
            f"| {report.without_pch.p50:.2f} | {report.without_pch.p95:.2f} |",
            f"| With PCH | {report.with_pch.count} | {report.with_pch.mean:.2f} "
            f"| {report.with_pch.p50:.2f} | {report.with_pch.p95:.2f} |",
            "",
            f"- **Mean Reduction**: `{report.mean_reduction_pct:.2f}%`",
            f"- **P50 Reduction**: `{report.p50_reduction_pct:.2f}%`",
            f"- **Target `>= 50%` Met**: `{report.meets_target_50pct}`",
            "",
        ]
    )
    (output_dir / "pch_ab_summary.md").write_text(summary_md, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run A/B C++20 PCH compilation benchmark.")
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--compiler", type=str, default="g++")
    parser.add_argument("--pch-dir", type=Path, default=Path("/opt/reejudge/pch"))
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--dry-run", action="store_true", default=False)
    args = parser.parse_args()

    report = run_pch_ab_experiment(
        runs=max(1, args.runs),
        compiler=args.compiler,
        source_path=args.source,
        pch_dir=args.pch_dir,
        output_dir=args.output_dir,
        dry_run=args.dry_run,
    )
    print(json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    main()
