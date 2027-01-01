from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from golden_blue.common.config import SourcesConfig, load_app_config
from golden_blue.common.raw_cache import RawCache, load_envelope
from golden_blue.contracts import Location, SourceReading
from golden_blue.ingest import open_meteo, open_meteo_air
from golden_blue.ingest.snapshot import build_snapshot, ingest

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
# Both batches were fetched in the same spike run, so their readings share one moment.
FORECAST_BATCH = load_envelope(FIXTURES / "open_meteo" / "2026-12-27_three_locations.json.gz")
AIR_BATCH = load_envelope(FIXTURES / "open_meteo_air" / "2026-12-27_three_locations.json.gz")
SINGLE = load_envelope(FIXTURES / "open_meteo" / "2026-12-28_montreal_best_match.json.gz")
MONTREAL = Location(name="Montreal", lat=45.5019, lon=-73.5674, elevation_m=30, timezone="America/Toronto")
NOW = FORECAST_BATCH.fetched_at
MAX_AGE = {"open_meteo": timedelta(hours=3), "open_meteo_air": timedelta(hours=12)}


def _montreal_readings() -> list[SourceReading]:
    forecast = open_meteo.parse(FORECAST_BATCH.body, FORECAST_BATCH.fetched_at, "best_match")[0]
    air = open_meteo_air.parse(AIR_BATCH.body, AIR_BATCH.fetched_at, "auto")[0]
    return [forecast, air]


@pytest.fixture
def cfg(config_dir: Path) -> SourcesConfig:
    return load_app_config(config_dir).sources


def test_build_snapshot_merges_forecast_and_air() -> None:
    snapshot = build_snapshot(MONTREAL, NOW, _montreal_readings(), MAX_AGE)
    current = snapshot.current
    assert current is not None
    assert current.temp_c is not None and current.cloud_low_pct is not None
    assert current.aerosol_optical_depth is not None
    assert snapshot.current_sources["temp_c"].source == "open_meteo"
    assert snapshot.current_sources["aerosol_optical_depth"].source == "open_meteo_air"
    assert snapshot.cloud_layer_bounds_m == (3000.0, 8000.0)


def test_build_snapshot_current_prefers_15_min_point() -> None:
    snapshot = build_snapshot(MONTREAL, NOW, _montreal_readings(), MAX_AGE)
    # 21:31:51 -> the 21:30 15-min point for temperature; cloud layers only exist hourly (22:00).
    assert snapshot.current_sources["temp_c"].valid_at.minute == 30
    assert snapshot.current_sources["cloud_low_pct"].valid_at.minute == 0
    assert snapshot.current is not None and snapshot.current.step_minutes == 15


def test_build_snapshot_history_and_forecast_are_hourly_and_ordered() -> None:
    snapshot = build_snapshot(MONTREAL, NOW, _montreal_readings(), MAX_AGE)
    assert len(snapshot.history) == 24 and len(snapshot.forecast) == 24
    times = [p.valid_at for p in (*snapshot.history, *snapshot.forecast)]
    assert times == sorted(times)
    assert all(b - a == timedelta(hours=1) for a, b in zip(times, times[1:], strict=False))
    assert snapshot.history[-1].valid_at <= NOW < snapshot.forecast[0].valid_at


def test_build_snapshot_excludes_stale_reading() -> None:
    later = NOW + timedelta(hours=4)
    snapshot = build_snapshot(MONTREAL, later, _montreal_readings(), MAX_AGE)
    assert snapshot.stale_sources == ("open_meteo",)
    assert snapshot.current is not None and snapshot.current.temp_c is None
    assert snapshot.current_sources["aerosol_optical_depth"].source == "open_meteo_air"
    assert len(snapshot.readings) == 2


def test_build_snapshot_never_mixes_cloud_layer_schemes() -> None:
    forecast, air = _montreal_readings()
    no_layers = forecast.model_copy(
        update={
            "hourly": tuple(
                p.model_copy(update={"cloud_low_pct": None, "cloud_mid_pct": None, "cloud_high_pct": None})
                for p in forecast.hourly
            )
        }
    )
    other_scheme = forecast.model_copy(update={"source": "other", "cloud_layer_bounds_m": (2000.0, 5000.0)})
    snapshot = build_snapshot(MONTREAL, NOW, [no_layers, other_scheme, air], {**MAX_AGE, "other": timedelta(hours=3)})
    assert snapshot.cloud_layer_bounds_m == (2000.0, 5000.0)
    assert snapshot.current_sources["cloud_low_pct"].source == "other"
    # Temperature still comes from the best-ranked reading.
    assert snapshot.current_sources["temp_c"].source == "open_meteo"


def test_build_snapshot_observation_outranks_fresher_forecast() -> None:
    forecast, air = _montreal_readings()
    observed = forecast.model_copy(
        update={"source": "obs", "kind": "observation", "fetched_at": NOW - timedelta(minutes=30)}
    )
    snapshot = build_snapshot(MONTREAL, NOW, [forecast, observed, air], {**MAX_AGE, "obs": timedelta(hours=3)})
    assert snapshot.current_sources["temp_c"].source == "obs"


def test_build_snapshot_without_readings_has_no_current() -> None:
    snapshot = build_snapshot(MONTREAL, NOW, [], MAX_AGE)
    assert snapshot.current is None and snapshot.history == () and snapshot.forecast == ()


def _route(handlers: dict[str, Callable[[httpx.Request], httpx.Response]]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda request: handlers[request.url.host](request)))


def test_ingest_falls_back_to_cache_when_a_source_fails(
    tmp_path: Path, cfg: SourcesConfig, caplog: pytest.LogCaptureFixture
) -> None:
    cache = RawCache(tmp_path)
    now = SINGLE.fetched_at + timedelta(minutes=20)
    # The forecast was cached 20 min ago (so it is refetched); air quality was never cached.
    cache.save("open_meteo", MONTREAL.weather_key, "best_match", SINGLE)
    client = _route(
        {
            "api.open-meteo.com": lambda request: httpx.Response(503, text="down"),
            "air-quality-api.open-meteo.com": lambda request: httpx.Response(503, text="down"),
        }
    )
    with client, caplog.at_level(logging.WARNING):
        snapshot = ingest(client, cache, MONTREAL, now, cfg)
    assert snapshot.failed_sources == ("open_meteo/best_match", "open_meteo_air")
    assert [r.source for r in snapshot.readings] == ["open_meteo"]
    assert snapshot.readings[0].fetched_at == SINGLE.fetched_at
    assert snapshot.current is not None and snapshot.current.temp_c is not None
    assert "no cached fallback" in caplog.text


def test_ingest_raises_when_nothing_is_fresh(tmp_path: Path, cfg: SourcesConfig) -> None:
    client = _route(
        {
            "api.open-meteo.com": lambda request: httpx.Response(503),
            "air-quality-api.open-meteo.com": lambda request: httpx.Response(503),
        }
    )
    with client, pytest.raises(LookupError, match="no fresh weather reading"):
        ingest(client, RawCache(tmp_path), MONTREAL, NOW, cfg)


def test_ingest_offline_uses_cache_only(tmp_path: Path, cfg: SourcesConfig) -> None:
    cache = RawCache(tmp_path)
    cache.save("open_meteo", MONTREAL.weather_key, "best_match", SINGLE)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("offline ingest touched the network")

    with httpx.Client(transport=httpx.MockTransport(refuse)) as client:
        snapshot = ingest(client, cache, MONTREAL, SINGLE.fetched_at + timedelta(minutes=5), cfg, offline=True)
    assert [r.source for r in snapshot.readings] == ["open_meteo"]
    assert snapshot.failed_sources == ("open_meteo_air",)


def test_ingest_skips_disabled_sources(tmp_path: Path, cfg: SourcesConfig) -> None:
    cache = RawCache(tmp_path)
    cache.save("open_meteo", MONTREAL.weather_key, "best_match", SINGLE)
    no_air = cfg.model_copy(update={"open_meteo_air": cfg.open_meteo_air.model_copy(update={"enabled": False})})
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(500))) as client:
        snapshot = ingest(client, cache, MONTREAL, SINGLE.fetched_at + timedelta(minutes=5), no_air, offline=True)
    assert snapshot.failed_sources == ()
