"""Open-Meteo forecast API: the backbone source (spec §1, ADR 0004). Terms: docs/sources/open_meteo.md."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx

from golden_blue.common.config import OpenMeteoConfig
from golden_blue.common.errors import SourceThrottledError
from golden_blue.common.raw_cache import RawCache, RawEnvelope
from golden_blue.contracts import GridCell, Location, PressureLevel, SourceReading, WeatherPoint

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

Params = dict[str, str | int | float]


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
    """Return Open-Meteo's reading for one location and model, from the cache when it is fresh enough.

    Open-Meteo's terms are binding on this code (docs/sources/open_meteo.md):
    - Free API for non-commercial use only (rule 1).
    - Budget: under 10 000 calls a day, 5 000 an hour, 600 a minute; a request of more than 10 variables
      counts as several. The cost of each response (`x-ratelimit-cost`) is logged (rule 2).
    - Never refetch the same location and model within `update_interval_min`, at least 15 min (rule 3).
    - 429 raises SourceThrottledError, never a retry loop (rule 4).
    - Generic User-Agent only (rule 6); the data is credited CC BY 4.0 in every alert (rule 5).

    `offline=True` (replay) never touches the network: the newest cached response fetched at or before
    `now` is used, and LookupError is raised if there is none.
    """
    cached = cache.latest(SOURCE, location.weather_key, model, at=now)
    interval = timedelta(minutes=max(cfg.update_interval_min, 15))
    if cached is not None and (offline or now - cached.fetched_at < interval):
        envelope = cached
    elif offline:
        raise LookupError(f"no cached {SOURCE}/{model} response for {location.weather_key} at or before {now}")
    else:
        params = build_params(location, model, cfg)
        response = client.get(URL, params=params)
        if response.status_code == 429:
            raise SourceThrottledError(SOURCE, response.text[:200])
        response.raise_for_status()
        envelope = RawEnvelope.from_response(now, params, response)
        cache.save(SOURCE, location.weather_key, model, envelope)
        log.debug(
            "fetched %s model=%s key=%s cost=%s remaining=%s",
            SOURCE,
            model,
            location.weather_key,
            response.headers.get("x-ratelimit-cost"),
            response.headers.get("x-ratelimit-remaining"),
        )
    readings = parse(envelope.body, envelope.fetched_at, model)
    if len(readings) != 1:
        raise ValueError(f"expected 1 location in the {SOURCE} response, got {len(readings)}")
    return readings[0]


def parse(body: str, fetched_at: datetime, model: str) -> list[SourceReading]:
    """Parse a response body: one object for one location, or a list for a batched request."""
    data: object = json.loads(body)
    items = data if isinstance(data, list) else [data]
    return [_parse_location(item, fetched_at, model) for item in items]


def _parse_location(item: object, fetched_at: datetime, model: str) -> SourceReading:
    if not isinstance(item, dict):
        raise ValueError(f"unexpected {SOURCE} response item: {type(item).__name__}")
    if item.get("error"):
        raise ValueError(f"{SOURCE} error: {item.get('reason')}")
    if item.get("utc_offset_seconds") != 0:
        raise ValueError(f"{SOURCE} times must be UTC, got offset {item.get('utc_offset_seconds')}")
    fetched_at = fetched_at.astimezone(UTC)
    return SourceReading(
        source=SOURCE,
        model=model,
        fetched_at=fetched_at,
        grid=GridCell(lat=item["latitude"], lon=item["longitude"], elevation_m=item.get("elevation")),
        cloud_layer_bounds_m=CLOUD_LAYER_BOUNDS_M,
        hourly=_parse_block(item.get("hourly"), item.get("hourly_units"), 60, fetched_at),
        minutely_15=_parse_block(item.get("minutely_15"), item.get("minutely_15_units"), 15, fetched_at),
    )


def _parse_block(block: object, units: object, step_minutes: int, fetched_at: datetime) -> tuple[WeatherPoint, ...]:
    if block is None:
        return ()
    if not isinstance(block, dict) or not isinstance(units, dict):
        raise ValueError(f"malformed {SOURCE} block")
    times = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in block["time"]]
    columns: dict[str, list[Any]] = {name: values for name, values in block.items() if name != "time"}
    for name, values in columns.items():
        if len(values) != len(times):
            raise ValueError(f"{SOURCE} column {name} has {len(values)} values for {len(times)} times")
    _check_units(columns, units)
    return tuple(
        _point(times[i], step_minutes, fetched_at, {name: values[i] for name, values in columns.items()})
        for i in range(len(times))
    )


def _check_units(columns: Mapping[str, object], units: Mapping[str, object]) -> None:
    for name in columns:
        if name in _SURFACE:
            expected = _SURFACE[name][1]
        elif _LEVEL_RE.match(name):
            expected = "%"
        else:
            continue  # a variable we don't use (e.g. is_day): ignored, so no unit to check
        if units.get(name) != expected:
            raise ValueError(f"{SOURCE} {name} unit changed: expected {expected!r}, got {units.get(name)!r}")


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
