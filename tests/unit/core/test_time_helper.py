from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from reejudge.core.helpers import to_utc, utc_now, utc_now_ms


def test_utc_now_returns_timezone_aware_utc() -> None:
    now = utc_now()
    assert now.tzinfo is UTC


def test_utc_now_ms_returns_epoch_milliseconds() -> None:
    ms = utc_now_ms()
    assert isinstance(ms, int)
    assert ms > 1_700_000_000_000


def test_to_utc_handles_naive_and_offset_datetimes() -> None:
    wib = timezone(timedelta(hours=7))
    dt_wib = datetime(2026, 12, 19, 15, 0, 0, tzinfo=wib)
    converted = to_utc(dt_wib)
    assert converted == datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)

    naive = datetime(2026, 12, 19, 8, 0, 0)  # noqa: DTZ001
    assert to_utc(naive) == datetime(2026, 12, 19, 8, 0, 0, tzinfo=UTC)
