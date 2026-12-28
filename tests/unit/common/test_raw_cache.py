from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from golden_blue.common.raw_cache import RawCache, RawEnvelope

_T0 = datetime(2026, 12, 28, 6, 0, tzinfo=UTC)


def _envelope(at: datetime, status: int = 200, body: str = "{}") -> RawEnvelope:
    return RawEnvelope(fetched_at=at, request={"q": 1}, status=status, headers={}, body=body)


def test_raw_cache_save_refuses_failed_response(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="refusing to cache"):
        RawCache(tmp_path).save("src", "key", "v", _envelope(_T0, status=500))
    assert not any(tmp_path.rglob("*"))


def test_raw_cache_save_uses_spec_layout(tmp_path: Path) -> None:
    path = RawCache(tmp_path).save("src", "45.50_-73.57", "best_match", _envelope(_T0))
    assert path == tmp_path / "src" / "45.50_-73.57" / "best_match" / "2026-12-28" / "060000.json.gz"


def test_raw_cache_latest_never_returns_the_future(tmp_path: Path) -> None:
    cache = RawCache(tmp_path)
    for hours, body in ((0, "a"), (1, "b"), (2, "c")):
        cache.save("src", "key", "v", _envelope(_T0 + timedelta(hours=hours), body=body))
    latest = cache.latest("src", "key", "v", at=_T0 + timedelta(hours=1, minutes=30))
    assert latest is not None and latest.body == "b"
    assert cache.latest("src", "key", "v", at=_T0 - timedelta(minutes=1)) is None


def test_raw_cache_latest_missing_source_is_none(tmp_path: Path) -> None:
    assert RawCache(tmp_path).latest("nothing", "key", "v", at=_T0) is None


def test_raw_envelope_reads_spike_format_with_extra_fields() -> None:
    envelope = RawEnvelope.model_validate(
        {
            "fetched_at": "2026-12-27T21:31:51+00:00",
            "request": {},
            "status": 200,
            "headers": {},
            "body": "",
            "elapsed_s": 0.1,
        }
    )
    assert envelope.fetched_at.tzinfo == UTC
