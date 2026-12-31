"""What every Open-Meteo API shares: the cached request and the response format.

Terms: docs/sources/open_meteo.md. Used by `open_meteo` (forecast) and `open_meteo_air` (air quality).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx

from golden_blue.common.errors import SourceThrottledError
from golden_blue.common.raw_cache import RawCache, RawEnvelope

log = logging.getLogger(__name__)

# Terms rule 3: never refetch the same location and variant faster than this, whatever config says.
MIN_REFETCH: Final = timedelta(minutes=15)

Params = dict[str, str | int | float]
Row = dict[str, Any]


def fetch_envelope(
    client: httpx.Client,
    cache: RawCache,
    *,
    source: str,
    url: str,
    key: str,
    variant: str,
    params: Params,
    now: datetime,
    update_interval: timedelta,
    offline: bool,
) -> RawEnvelope:
    """Return the cached response if fresh enough, otherwise fetch, cache and return a new one.

    Open-Meteo's terms are binding on this code (docs/sources/open_meteo.md):
    - Free API for non-commercial use only (rule 1).
    - Under 10 000 calls a day, 5 000 an hour, 600 a minute. Each response's `x-ratelimit-cost` is logged
      at DEBUG (rule 2).
    - Never refetch the same location and variant within `update_interval`, and never within 15 minutes
      (rule 3).
    - 429 raises SourceThrottledError; there is no retry loop (rule 4).
    - Generic User-Agent only, from common.http (rule 6). The data is credited in every alert (rule 5).

    `offline=True` (replay) never touches the network: it uses the newest cached response fetched at or
    before `now`, and raises LookupError if there is none.
    """
    cached = cache.latest(source, key, variant, at=now)
    if cached is not None and (offline or now - cached.fetched_at < max(update_interval, MIN_REFETCH)):
        return cached
    if offline:
        raise LookupError(f"no cached {source}/{variant} response for {key} at or before {now}")
    response = client.get(url, params=params)
    if response.status_code == 429:
        raise SourceThrottledError(source, response.text[:200])
    response.raise_for_status()
    envelope = RawEnvelope.from_response(now, params, response)
    cache.save(source, key, variant, envelope)
    log.debug(
        "fetched %s variant=%s key=%s cost=%s remaining=%s",
        source,
        variant,
        key,
        response.headers.get("x-ratelimit-cost"),
        response.headers.get("x-ratelimit-remaining"),
    )
    return envelope


def parse_items(source: str, body: str) -> list[dict[str, Any]]:
    """The per-location objects of a response: one for one location, a list for a batched request."""
    data: object = json.loads(body)
    items = data if isinstance(data, list) else [data]
    checked: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"unexpected {source} response item: {type(item).__name__}")
        if item.get("error"):
            raise ValueError(f"{source} error: {item.get('reason')}")
        if item.get("utc_offset_seconds") != 0:
            raise ValueError(f"{source} times must be UTC, got offset {item.get('utc_offset_seconds')}")
        checked.append(item)
    return checked


def parse_rows(
    source: str, block: object, units: object, expected_unit: Callable[[str], str | None]
) -> list[tuple[datetime, Row]]:
    """Turn a column block into (UTC time, {variable: value}) rows, checking every unit first.

    `expected_unit(variable)` gives the unit the parser relies on, or None for a variable it ignores.
    A unit that differs raises: converting it as if it hadn't changed would be silently wrong.
    """
    if block is None:
        return []
    if not isinstance(block, dict) or not isinstance(units, dict):
        raise ValueError(f"malformed {source} block")
    times = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in block["time"]]
    columns: dict[str, list[Any]] = {name: values for name, values in block.items() if name != "time"}
    for name, values in columns.items():
        if len(values) != len(times):
            raise ValueError(f"{source} column {name} has {len(values)} values for {len(times)} times")
        _check_unit(source, name, units, expected_unit(name))
    return [(time, {name: values[i] for name, values in columns.items()}) for i, time in enumerate(times)]


def _check_unit(source: str, name: str, units: Mapping[str, object], expected: str | None) -> None:
    if expected is not None and units.get(name) != expected:
        raise ValueError(f"{source} {name} unit changed: expected {expected!r}, got {units.get(name)!r}")
