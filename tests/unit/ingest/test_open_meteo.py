from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from golden_blue.common.config import OpenMeteoConfig, load_app_config
from golden_blue.common.errors import SourceThrottledError
from golden_blue.common.raw_cache import RawCache, RawEnvelope, load_envelope
from golden_blue.contracts import Location
from golden_blue.ingest import open_meteo

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "open_meteo"
SINGLE = load_envelope(FIXTURES / "2026-12-28_montreal_best_match.json.gz")
BATCH = load_envelope(FIXTURES / "2026-12-27_three_locations.json.gz")
MONTREAL = Location(name="Montreal", lat=45.5019, lon=-73.5674, elevation_m=30, timezone="America/Toronto")
NOW = SINGLE.fetched_at


@pytest.fixture
def cfg(config_dir: Path) -> OpenMeteoConfig:
    return load_app_config(config_dir).sources.open_meteo


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _replay_single(calls: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    """Answers with the recorded response, and remembers every request."""

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, text=SINGLE.body, headers={"x-ratelimit-cost": "3.9"})

    return handler


def test_parse_batch_returns_one_reading_per_location() -> None:
    readings = open_meteo.parse(BATCH.body, BATCH.fetched_at, "best_match")
    assert [r.grid.lat for r in readings] == pytest.approx([45.49215, 39.44092, 33.85])
    assert all(len(r.hourly) == 96 and len(r.minutely_15) == 384 for r in readings)


def test_parse_maps_units_and_fields() -> None:
    reading = open_meteo.parse(SINGLE.body, SINGLE.fetched_at, "best_match")[0]
    point = reading.hourly[30]
    assert reading.source == "open_meteo"
    assert reading.cloud_layer_bounds_m == (3000.0, 8000.0)
    assert reading.grid.elevation_m == 76.0
    assert point.step_minutes == 60
    assert point.valid_at.tzinfo is not None
    assert point.temp_c is not None and point.dew_point_c is not None and point.visibility_m is not None
    assert [level.hpa for level in point.levels] == [1000, 925, 850, 700, 500, 300]
    assert reading.minutely_15[1].valid_at - reading.minutely_15[0].valid_at == timedelta(minutes=15)
    assert reading.minutely_15[0].sunshine_s is not None


def test_parse_marks_past_steps_as_not_forecast() -> None:
    reading = open_meteo.parse(SINGLE.body, SINGLE.fetched_at, "best_match")[0]
    assert not reading.hourly[0].is_forecast
    assert reading.hourly[-1].is_forecast
    assert all(p.is_forecast == (p.valid_at > SINGLE.fetched_at) for p in reading.hourly)


def test_parse_rejects_changed_unit() -> None:
    data = json.loads(SINGLE.body)
    data["hourly_units"]["visibility"] = "ft"
    with pytest.raises(ValueError, match="visibility unit changed"):
        open_meteo.parse(json.dumps(data), SINGLE.fetched_at, "best_match")


def test_parse_rejects_non_utc_times() -> None:
    data = json.loads(SINGLE.body)
    data["utc_offset_seconds"] = 3600
    with pytest.raises(ValueError, match="must be UTC"):
        open_meteo.parse(json.dumps(data), SINGLE.fetched_at, "best_match")


def test_parse_rejects_api_error_body() -> None:
    with pytest.raises(ValueError, match="Cannot initialize"):
        open_meteo.parse('{"error": true, "reason": "Cannot initialize model"}', NOW, "best_match")


def test_fetch_caches_and_reuses_within_interval(tmp_path: Path, cfg: OpenMeteoConfig) -> None:
    calls: list[httpx.Request] = []
    cache = RawCache(tmp_path / "raw")
    with _client(_replay_single(calls)) as client:
        first = open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW, cfg)
        open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW + timedelta(minutes=14), cfg)
        assert len(calls) == 1
        open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW + timedelta(minutes=15), cfg)
    assert len(calls) == 2
    assert first.grid.lat == pytest.approx(45.49215)
    assert len(list((tmp_path / "raw" / "open_meteo" / "45.50_-73.57" / "best_match").glob("*/*.json.gz"))) == 2


def test_fetch_never_refetches_faster_than_15_minutes(tmp_path: Path, cfg: OpenMeteoConfig) -> None:
    calls: list[httpx.Request] = []
    cache = RawCache(tmp_path / "raw")
    hasty = cfg.model_copy(update={"update_interval_min": 1})  # bypasses validation on purpose
    with _client(_replay_single(calls)) as client:
        open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW, hasty)
        open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW + timedelta(minutes=5), hasty)
    assert len(calls) == 1


def test_fetch_sends_expected_request(tmp_path: Path, cfg: OpenMeteoConfig) -> None:
    calls: list[httpx.Request] = []
    with _client(_replay_single(calls)) as client:
        open_meteo.fetch(client, RawCache(tmp_path), MONTREAL, "icon_seamless", NOW, cfg)
    params = calls[0].url.params
    assert calls[0].url.host == "api.open-meteo.com"
    assert params["models"] == "icon_seamless"
    assert params["timezone"] == "GMT"
    assert params["wind_speed_unit"] == "ms"
    assert "cloud_cover_low" in params["hourly"].split(",")
    assert "relative_humidity_850hPa" in params["hourly"].split(",")


def test_fetch_offline_uses_old_cache_and_never_calls(tmp_path: Path, cfg: OpenMeteoConfig) -> None:
    cache = RawCache(tmp_path)
    cache.save("open_meteo", MONTREAL.weather_key, "best_match", SINGLE)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("offline fetch touched the network")

    with _client(refuse) as client:
        reading = open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW + timedelta(days=2), cfg, offline=True)
        assert reading.fetched_at == SINGLE.fetched_at
        with pytest.raises(LookupError):
            open_meteo.fetch(client, cache, MONTREAL, "best_match", NOW - timedelta(days=1), cfg, offline=True)


def test_fetch_429_raises_throttled_and_caches_nothing(tmp_path: Path, cfg: OpenMeteoConfig) -> None:
    with _client(lambda request: httpx.Response(429, text='{"reason": "limit"}')) as client:
        with pytest.raises(SourceThrottledError):
            open_meteo.fetch(client, RawCache(tmp_path), MONTREAL, "best_match", NOW, cfg)
    assert not any(tmp_path.rglob("*.json.gz"))


def test_fetch_server_error_raises_and_caches_nothing(tmp_path: Path, cfg: OpenMeteoConfig) -> None:
    with _client(lambda request: httpx.Response(502, text="bad gateway")) as client:
        with pytest.raises(httpx.HTTPStatusError):
            open_meteo.fetch(client, RawCache(tmp_path), MONTREAL, "best_match", NOW, cfg)
    assert not any(tmp_path.rglob("*.json.gz"))


def test_readings_for_skips_failing_model_with_warning(
    tmp_path: Path, cfg: OpenMeteoConfig, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["models"] == "broken_model":
            return httpx.Response(400, text='{"error": true, "reason": "unknown model"}')
        return httpx.Response(200, text=SINGLE.body)

    two_models = cfg.model_copy(update={"models": ["best_match", "broken_model", "best_match"]})
    with _client(handler) as client, caplog.at_level(logging.WARNING):
        readings = open_meteo.readings_for(client, RawCache(tmp_path), MONTREAL, NOW, two_models)
    assert [r.model for r in readings] == ["best_match"]
    assert "broken_model" in caplog.text


def test_fixture_envelope_round_trips_through_cache(tmp_path: Path) -> None:
    cache = RawCache(tmp_path)
    cache.save("open_meteo", "k", "m", SINGLE)
    assert cache.latest("open_meteo", "k", "m", at=NOW) == SINGLE
    assert isinstance(SINGLE, RawEnvelope)
