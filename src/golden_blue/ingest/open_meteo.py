"""Open-Meteo forecast API: the backbone source (spec §1, ADR 0004). Terms: docs/sources/open_meteo.md."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx

from golden_blue.common.config import OpenMeteoConfig
from golden_blue.common.raw_cache import RawCache
from golden_blue.contracts import GridCell, Location, PressureLevel, SourceReading, WeatherPoint
from golden_blue.ingest.open_meteo_base import Params, fetch_envelope, parse_items, parse_rows

log = logging.getLogger(__name__)

SOURCE: Final = "open_meteo"
URL: Final = "https://api.open-meteo.com/v1/forecast"
CLOUD_LAYER_BOUNDS_M: Final = (3000.0, 8000.0)
PRESSURE_LEVELS_HPA: Final = (1000, 925, 850, 700, 500, 300)

# Open-Meteo variable -> (WeatherPoint field, unit Open-Meteo must report). A changed unit raises.
_SURFACE: Final[dict[str, tuple[str, str]]] = {
    "temperature_2m": ("temp_c", "°C"),
    "dew_point_2m": ("dew_point_c", "°C"),
    "relative_humidity_2m": ("rel_humidity_pct", "%"),
    "visibility": ("visibility_m", "m"),
    "wind_speed_10m": ("wind_ms", "m/s"),
    "wind_gusts_10m": ("wind_gust_ms", "m/s"),
    "cloud_cover": ("cloud_total_pct", "%"),
    "cloud_cover_low": ("cloud_low_pct", "%"),
    "cloud_cover_mid": ("cloud_mid_pct", "%"),
    "cloud_cover_high": ("cloud_high_pct", "%"),
    "precipitation": ("precip_mm", "mm"),
    "pressure_msl": ("pressure_hpa", "hPa"),
    "weather_code": ("weather_code", "wmo code"),
    "cape": ("cape_j_kg", "J/kg"),
    "freezing_level_height": ("freezing_level_m", "m"),
    "direct_radiation": ("direct_radiation_w_m2", "W/m²"),
    "diffuse_radiation": ("diffuse_radiation_w_m2", "W/m²"),
    "sunshine_duration": ("sunshine_s", "s"),
}
_LEVEL_FIELDS: Final = {"cloud_cover": "cloud_pct", "relative_humidity": "rel_humidity_pct"}
_LEVEL_RE: Final = re.compile(r"^(cloud_cover|relative_humidity)_(\d+)hPa$")

HOURLY_VARIABLES: Final = (
    *(name for name in _SURFACE if name != "sunshine_duration"),
    *(f"{var}_{hpa}hPa" for hpa in PRESSURE_LEVELS_HPA for var in _LEVEL_FIELDS),
)
MINUTELY_15_VARIABLES: Final = (
    "temperature_2m", "dew_point_2m", "relative_humidity_2m", "visibility", "wind_speed_10m", "precipitation",
    "weather_code", "cape", "sunshine_duration",
)  # fmt: skip


def build_params(location: Location, model: str, cfg: OpenMeteoConfig) -> Params:
    return {
        "latitude": location.lat,
        "longitude": location.lon,
        "hourly": ",".join(HOURLY_VARIABLES),
        "minutely_15": ",".join(MINUTELY_15_VARIABLES),
        "models": model,
        "past_days": cfg.past_days,
        "forecast_days": cfg.forecast_days,
        "wind_speed_unit": "ms",
        "timezone": "GMT",
    }


def fetch(
    client: httpx.Client,
    cache: RawCache,
    location: Location,
    model: str,
    now: datetime,
    cfg: OpenMeteoConfig,
    *,
    offline: bool = False,
) -> SourceReading:
    """Return Open-Meteo's forecast for one location and model, from the cache when it is fresh enough.

    Open-Meteo's terms are binding (docs/sources/open_meteo.md). They are enforced in
    `open_meteo_base.fetch_envelope`, which sends the request: non-commercial use, under 10 000 calls a
    day, no refetch within 15 minutes, 429 stops the source, and a generic User-Agent.
    """
    envelope = fetch_envelope(
        client,
        cache,
        source=SOURCE,
        url=URL,
        key=location.weather_key,
        variant=model,
        params=build_params(location, model, cfg),
        now=now,
        update_interval=timedelta(minutes=cfg.update_interval_min),
        offline=offline,
    )
    readings = parse(envelope.body, envelope.fetched_at, model)
    if len(readings) != 1:
        raise ValueError(f"expected 1 location in the {SOURCE} response, got {len(readings)}")
    return readings[0]


def parse(body: str, fetched_at: datetime, model: str) -> list[SourceReading]:
    """Parse a response body: one object for one location, or a list for a batched request."""
    fetched_at = fetched_at.astimezone(UTC)
    return [
        SourceReading(
            source=SOURCE,
            model=model,
            fetched_at=fetched_at,
            grid=GridCell(lat=item["latitude"], lon=item["longitude"], elevation_m=item.get("elevation")),
            cloud_layer_bounds_m=CLOUD_LAYER_BOUNDS_M,
            hourly=_points(item.get("hourly"), item.get("hourly_units"), 60, fetched_at),
            minutely_15=_points(item.get("minutely_15"), item.get("minutely_15_units"), 15, fetched_at),
        )
        for item in parse_items(SOURCE, body)
    ]


def _expected_unit(name: str) -> str | None:
    if name in _SURFACE:
        return _SURFACE[name][1]
    if _LEVEL_RE.match(name):
        return "%"
    return None  # a variable we don't use (e.g. is_day)


def _points(block: object, units: object, step_minutes: int, fetched_at: datetime) -> tuple[WeatherPoint, ...]:
    return tuple(
        _point(valid_at, step_minutes, fetched_at, row)
        for valid_at, row in parse_rows(SOURCE, block, units, _expected_unit)
    )


def _point(valid_at: datetime, step_minutes: int, fetched_at: datetime, row: Mapping[str, Any]) -> WeatherPoint:
    fields: dict[str, Any] = {}
    levels: dict[int, dict[str, Any]] = {}
    for name, value in row.items():
        if name in _SURFACE:
            fields[_SURFACE[name][0]] = value
        elif match := _LEVEL_RE.match(name):
            levels.setdefault(int(match.group(2)), {})[_LEVEL_FIELDS[match.group(1)]] = value
    return WeatherPoint(
        valid_at=valid_at,
        step_minutes=step_minutes,
        is_forecast=valid_at > fetched_at,
        levels=tuple(PressureLevel(hpa=hpa, **values) for hpa, values in sorted(levels.items(), reverse=True)),
        **fields,
    )


def readings_for(
    client: httpx.Client,
    cache: RawCache,
    location: Location,
    now: datetime,
    cfg: OpenMeteoConfig,
    *,
    offline: bool = False,
) -> list[SourceReading]:
    """One reading per configured model. A failing model is logged and skipped (spec §1.4)."""
    readings: list[SourceReading] = []
    for model in _unique(cfg.models):
        try:
            readings.append(fetch(client, cache, location, model, now, cfg, offline=offline))
        except (httpx.HTTPError, LookupError, ValueError) as exc:
            log.warning("%s model=%s key=%s failed: %s", SOURCE, model, location.weather_key, exc)
    return readings


def _unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(values))
