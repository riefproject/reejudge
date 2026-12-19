from __future__ import annotations

import io
import zipfile


def generate_judgels_benchmark_zip(*, slug: str = "bench", case_count: int = 10) -> bytes:
    """Create a deterministic Judgels-formatted non-subtask ZIP archive for benchmarking."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{slug}_sample_1.in", "3\n1 2 3\n")
        zf.writestr(f"{slug}_sample_1.out", "6\n")
        for idx in range(1, case_count + 1):
            n = idx * 10
            values = list(range(1, n + 1))
            stdin_text = f"{n}\n" + " ".join(str(v) for v in values) + "\n"
            stdout_text = f"{sum(values)}\n"
            zf.writestr(f"{slug}_{idx}.in", stdin_text)
            zf.writestr(f"{slug}_{idx}.out", stdout_text)
    return buf.getvalue()
