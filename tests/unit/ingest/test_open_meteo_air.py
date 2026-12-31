from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from golden_blue.common.config import OpenMeteoAirConfig, load_app_config
from golden_blue.common.raw_cache import RawCache, load_envelope
from golden_blue.contracts import Location
from golden_blue.ingest import open_meteo_air

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "open_meteo_air"
SINGLE = load_envelope(FIXTURES / "2026-12-31_berlengas_auto.json.gz")
BATCH = load_envelope(FIXTURES / "2026-12-27_three_locations.json.gz")
BERLENGAS = Location(name="Berlengas", lat=39.4153, lon=-9.5069, elevation_m=50, timezone="Europe/Lisbon")
NOW = SINGLE.fetched_at


@pytest.fixture
def cfg(config_dir: Path) -> OpenMeteoAirConfig:
    return load_app_config(config_dir).sources.open_meteo_air


def _replay(calls: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, text=SINGLE.body)

    return handler


def test_parse_batch_returns_one_reading_per_location() -> None:
    readings = open_meteo_air.parse(BATCH.body, BATCH.fetched_at, "auto")
    assert len(readings) == 3
    assert all(len(r.hourly) == 72 for r in readings)
    assert all(p.aerosol_optical_depth is not None for r in readings for p in r.hourly)


def test_parse_maps_air_fields_only() -> None:
    reading = open_meteo_air.parse(SINGLE.body, SINGLE.fetched_at, "auto")[0]
    point = reading.hourly[24]
    assert reading.source == "open_meteo_air"
    assert reading.model == "cams_auto"
    assert reading.cloud_layer_bounds_m is None
    assert reading.minutely_15 == ()
    assert point.aerosol_optical_depth is not None
    assert point.dust_ug_m3 is not None and point.pm2_5_ug_m3 is not None
    assert point.temp_c is None and point.cloud_low_pct is None


def test_parse_explicit_domain_is_the_model() -> None:
    assert open_meteo_air.parse(SINGLE.body, SINGLE.fetched_at, "cams_europe")[0].model == "cams_europe"


def test_parse_rejects_ascii_micro_unit() -> None:
    data = json.loads(SINGLE.body)
    data["hourly_units"]["pm2_5"] = "ug/m3"
    with pytest.raises(ValueError, match="pm2_5 unit changed"):
        open_meteo_air.parse(json.dumps(data), SINGLE.fetched_at, "auto")


def test_fetch_reuses_cache_for_the_update_interval(tmp_path: Path, cfg: OpenMeteoAirConfig) -> None:
    calls: list[httpx.Request] = []
    cache = RawCache(tmp_path)
    interval = timedelta(minutes=cfg.update_interval_min)
    with httpx.Client(transport=httpx.MockTransport(_replay(calls))) as client:
        open_meteo_air.fetch(client, cache, BERLENGAS, NOW, cfg)
        open_meteo_air.fetch(client, cache, BERLENGAS, NOW + interval - timedelta(minutes=1), cfg)
        assert len(calls) == 1
        open_meteo_air.fetch(client, cache, BERLENGAS, NOW + interval, cfg)
    assert len(calls) == 2
    params = calls[0].url.params
    assert calls[0].url.host == "air-quality-api.open-meteo.com"
    assert params["domains"] == "auto"
    assert params["hourly"].split(",") == ["aerosol_optical_depth", "dust", "pm2_5"]


def test_fetch_offline_without_cache_raises(tmp_path: Path, cfg: OpenMeteoAirConfig) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("offline fetch touched the network")

    with httpx.Client(transport=httpx.MockTransport(refuse)) as client, pytest.raises(LookupError):
        open_meteo_air.fetch(client, RawCache(tmp_path), BERLENGAS, NOW, cfg, offline=True)
