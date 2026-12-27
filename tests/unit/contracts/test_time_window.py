from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from golden_blue.contracts import TimeWindow

_START = datetime(2026, 12, 27, 7, 0, tzinfo=UTC)


def test_time_window_converts_to_utc() -> None:
    plus_two = timezone(timedelta(hours=2))
    window = TimeWindow(start=datetime(2026, 12, 27, 9, 0, tzinfo=plus_two), end=_START + timedelta(hours=1))
    assert window.start == _START
    assert window.start.tzinfo == UTC


def test_time_window_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError):
        TimeWindow(start=datetime(2026, 12, 27, 7, 0), end=_START + timedelta(hours=1))


def test_time_window_rejects_end_before_start() -> None:
    with pytest.raises(ValidationError, match="ends before"):
        TimeWindow(start=_START, end=_START)


def test_time_window_contains_is_half_open() -> None:
    window = TimeWindow(start=_START, end=_START + timedelta(minutes=30))
    assert window.contains(_START)
    assert window.contains(_START + timedelta(minutes=29))
    assert not window.contains(_START + timedelta(minutes=30))
    assert window.duration == timedelta(minutes=30)
