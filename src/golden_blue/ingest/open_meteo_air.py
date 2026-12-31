"""Open-Meteo air-quality API: aerosols, dust and PM2.5 from CAMS, for haze and air clarity (ADR 0004).

Terms: docs/sources/open_meteo.md (shared with the forecast API) and docs/sources/open_meteo_air.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx

from golden_blue.common.config import OpenMeteoAirConfig
from golden_blue.common.raw_cache import RawCache
from golden_blue.contracts import GridCell, Location, SourceReading, WeatherPoint
from golden_blue.ingest.open_meteo_base import Params, fetch_envelope, parse_items, parse_rows

SOURCE: Final = "open_meteo_air"
URL: Final = "https://air-quality-api.open-meteo.com/v1/air-quality"

# Open-Meteo variable -> (WeatherPoint field, unit it must report). Aerosol optical depth has no unit.
# The "μ" in μg/m³ is the Greek letter mu (U+03BC), as Open-Meteo sends it.
_VARIABLES: Final[dict[str, tuple[str, str]]] = {
    "aerosol_optical_depth": ("aerosol_optical_depth", ""),
    "dust": ("dust_ug_m3", "\u03bcg/m\u00b3"),
    "pm2_5": ("pm2_5_ug_m3", "\u03bcg/m\u00b3"),
}


def build_params(location: Location, cfg: OpenMeteoAirConfig) -> Params:
    return {
        "latitude": location.lat,
        "longitude": location.lon,
        "hourly": ",".join(_VARIABLES),
        "domains": cfg.domains,
        "past_days": cfg.past_days,
        "forecast_days": cfg.forecast_days,
        "timezone": "GMT",
    }


def fetch(
    client: httpx.Client,
    cache: RawCache,
    location: Location,
    now: datetime,
    cfg: OpenMeteoAirConfig,
    *,
    offline: bool = False,
) -> SourceReading:
    """Return the air-quality reading for one location, from the cache when it is fresh enough.

    Open-Meteo's terms are binding (docs/sources/open_meteo.md). They are enforced in
    `open_meteo_base.fetch_envelope`, which sends the request: non-commercial use, under 10 000 calls a
    day, no refetch within 15 minutes, 429 stops the source, and a generic User-Agent. Every alert using
    this data credits both Open-Meteo and CAMS (docs/sources/open_meteo_air.md).
    """
    envelope = fetch_envelope(
        client,
        cache,
        source=SOURCE,
        url=URL,
        key=location.weather_key,
        variant=cfg.domains,
        params=build_params(location, cfg),
        now=now,
        update_interval=timedelta(minutes=cfg.update_interval_min),
        offline=offline,
    )
    readings = parse(envelope.body, envelope.fetched_at, cfg.domains)
    if len(readings) != 1:
        raise ValueError(f"expected 1 location in the {SOURCE} response, got {len(readings)}")
    return readings[0]


def parse(body: str, fetched_at: datetime, domains: str) -> list[SourceReading]:
    """Parse a response body: one object for one location, or a list for a batched request."""
    fetched_at = fetched_at.astimezone(UTC)
    return [
        SourceReading(
            source=SOURCE,
            model=f"cams_{domains}" if domains == "auto" else domains,
            fetched_at=fetched_at,
            grid=GridCell(lat=item["latitude"], lon=item["longitude"], elevation_m=item.get("elevation")),
            hourly=tuple(
                _point(valid_at, fetched_at, row)
                for valid_at, row in parse_rows(SOURCE, item.get("hourly"), item.get("hourly_units"), _expected_unit)
            ),
        )
        for item in parse_items(SOURCE, body)
    ]


def _expected_unit(name: str) -> str | None:
    return _VARIABLES[name][1] if name in _VARIABLES else None


def _point(valid_at: datetime, fetched_at: datetime, row: Mapping[str, Any]) -> WeatherPoint:
    fields = {_VARIABLES[name][0]: value for name, value in row.items() if name in _VARIABLES}
    return WeatherPoint(valid_at=valid_at, step_minutes=60, is_forecast=valid_at > fetched_at, **fields)
