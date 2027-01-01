"""Build a location's WeatherSnapshot: fetch every enabled source, then merge (spec §1.3, §1.4).

`build_snapshot` is pure. `ingest` is the stage entry point: it fetches, falls back to the cache when a
source fails, and raises LookupError when no source has a fresh reading.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

import httpx

from golden_blue.common.config import SourcesConfig
from golden_blue.common.errors import SourceThrottledError
from golden_blue.common.raw_cache import RawCache
from golden_blue.contracts import FieldSource, Location, SourceReading, WeatherPoint, WeatherSnapshot
from golden_blue.ingest import open_meteo, open_meteo_air

log = logging.getLogger(__name__)

HISTORY_HOURS: Final = 24
FORECAST_HOURS: Final = 24
# Values that are merged per field. The time and bookkeeping fields are set by the merge itself.
_MERGED_FIELDS: Final = tuple(
    name for name in WeatherPoint.model_fields if name not in ("valid_at", "step_minutes", "is_forecast")
)
# Only merged between readings whose layer bounds match (spec §1.2).
_CLOUD_LAYER_FIELDS: Final = frozenset({"cloud_low_pct", "cloud_mid_pct", "cloud_high_pct"})
_HOUR: Final = timedelta(hours=1)


@dataclass(frozen=True)
class _Job:
    """One fetch: a source, or one model of it. `run(offline)` returns its reading."""

    source: str
    label: str
    max_age: timedelta
    run: Callable[[bool], SourceReading]


def _jobs(client: httpx.Client, cache: RawCache, location: Location, now: datetime, cfg: SourcesConfig) -> list[_Job]:
    jobs: list[_Job] = []
    om = cfg.open_meteo
    if om.enabled:

        def forecast_for(model: str) -> Callable[[bool], SourceReading]:
            return lambda offline: open_meteo.fetch(client, cache, location, model, now, om, offline=offline)

        for model in dict.fromkeys(om.models):
            label = f"{open_meteo.SOURCE}/{model}"
            jobs.append(_Job(open_meteo.SOURCE, label, timedelta(minutes=om.max_age_min), forecast_for(model)))
    air = cfg.open_meteo_air
    if air.enabled:
        jobs.append(
            _Job(
                open_meteo_air.SOURCE,
                open_meteo_air.SOURCE,
                timedelta(minutes=air.max_age_min),
                lambda offline: open_meteo_air.fetch(client, cache, location, now, air, offline=offline),
            )
        )
    return jobs


def ingest(
    client: httpx.Client,
    cache: RawCache,
    location: Location,
    now: datetime,
    cfg: SourcesConfig,
    *,
    offline: bool = False,
) -> WeatherSnapshot:
    """Fetch every enabled source for one location and merge them into a snapshot (spec §1.4).

    A failing source is logged and replaced by its newest cached reading, if any. One source failing never
    fails the location. LookupError if no source has a fresh reading.
    """
    readings: list[SourceReading] = []
    failed: list[str] = []
    max_age: dict[str, timedelta] = {}
    for job in _jobs(client, cache, location, now, cfg):
        max_age[job.source] = job.max_age
        try:
            readings.append(job.run(offline))
            continue
        except LookupError as exc:  # offline with nothing cached: nothing to fall back to either
            log.warning("%s key=%s: %s", job.label, location.weather_key, exc)
        except SourceThrottledError as exc:
            log.error("%s key=%s: %s; using the cache", job.label, location.weather_key, exc)
        except httpx.HTTPError as exc:
            log.warning("%s key=%s failed: %r; using the cache", job.label, location.weather_key, exc)
        except ValueError as exc:  # the response didn't parse: a format change or a bug, so ERROR
            log.error("%s key=%s unparseable: %s; using the cache", job.label, location.weather_key, exc)
        failed.append(job.label)
        if not offline:
            try:
                readings.append(job.run(True))
            except (LookupError, ValueError) as exc:
                log.warning("%s key=%s: no cached fallback: %s", job.label, location.weather_key, exc)
    snapshot = build_snapshot(location, now, readings, max_age, failed_sources=failed)
    if not any(r.source not in snapshot.stale_sources for r in snapshot.readings):
        raise LookupError(f"no fresh weather reading for {location.name} ({location.weather_key}) at {now}")
    return snapshot


def build_snapshot(
    location: Location,
    now: datetime,
    readings: Sequence[SourceReading],
    max_age: Mapping[str, timedelta],
    *,
    failed_sources: Sequence[str] = (),
) -> WeatherSnapshot:
    """Merge readings into a snapshot. Stale readings are kept in `readings` but never merged."""
    fresh = [r for r in readings if now - r.fetched_at <= max_age.get(r.source, timedelta(0))]
    stale = sorted({r.source for r in readings} - {r.source for r in fresh})
    ranked = _rank(fresh)
    current, sources, bounds = _merge_at(ranked, now, allow_15_min=True)
    # History: the 24 whole hours ending with the current one; forecast: the 24 after it.
    hour = now.replace(minute=0, second=0, microsecond=0)
    history = [hour - _HOUR * i for i in range(HISTORY_HOURS - 1, -1, -1)]
    ahead = [hour + _HOUR * i for i in range(1, FORECAST_HOURS + 1)]
    return WeatherSnapshot(
        taken_at=now,
        location=location,
        current=current,
        current_sources=sources,
        cloud_layer_bounds_m=bounds,
        history=_series(ranked, history),
        forecast=_series(ranked, ahead),
        readings=tuple(readings),
        stale_sources=tuple(stale),
        failed_sources=tuple(failed_sources),
    )


def _rank(readings: Sequence[SourceReading]) -> list[SourceReading]:
    """Observations first, then the most recently fetched. Ties keep config order (Python's sort is stable)."""
    return sorted(readings, key=lambda r: (r.kind != "observation", -r.fetched_at.timestamp()))


def _series(ranked: Sequence[SourceReading], times: Sequence[datetime]) -> tuple[WeatherPoint, ...]:
    points = (_merge_at(ranked, at, allow_15_min=False)[0] for at in times)
    return tuple(p for p in points if p is not None)


def _nearest(reading: SourceReading, at: datetime, *, allow_15_min: bool) -> list[WeatherPoint]:
    """The reading's points closest to `at`, within half their step: the 15-min one first, then the hourly.

    Both are returned because the series carry different variables (Open-Meteo's 15-min data has no cloud
    layers), so a field missing from the finer point can still come from the hourly one.
    """
    series = ((reading.minutely_15,) if allow_15_min else ()) + (reading.hourly,)
    found: list[WeatherPoint] = []
    for points in series:
        if not points:
            continue
        best = min(points, key=lambda p: abs(p.valid_at - at))
        if abs(best.valid_at - at) <= timedelta(minutes=best.step_minutes) / 2:
            found.append(best)
    return found


def _merge_at(
    ranked: Sequence[SourceReading], at: datetime, *, allow_15_min: bool
) -> tuple[WeatherPoint | None, dict[str, FieldSource], tuple[float, float] | None]:
    chosen = [(r, p) for r in ranked for p in _nearest(r, at, allow_15_min=allow_15_min)]
    if not chosen:
        return None, {}, None
    # The cloud layers all come from readings sharing the best-ranked layer scheme that has any of them.
    bounds = next(
        (r.cloud_layer_bounds_m for r, p in chosen if any(getattr(p, f) is not None for f in _CLOUD_LAYER_FIELDS)),
        None,
    )
    values: dict[str, Any] = {}
    sources: dict[str, FieldSource] = {}
    used: list[WeatherPoint] = []
    for name in _MERGED_FIELDS:
        for reading, point in chosen:
            if name in _CLOUD_LAYER_FIELDS and reading.cloud_layer_bounds_m != bounds:
                continue
            value = getattr(point, name)
            if value is None or value == ():
                continue
            values[name] = value
            sources[name] = FieldSource(source=reading.source, model=reading.model, valid_at=point.valid_at)
            used.append(point)
            break
    if not values:
        return None, {}, None
    merged = WeatherPoint(
        valid_at=at,
        step_minutes=min(p.step_minutes for p in used),
        is_forecast=any(p.is_forecast for p in used),
        **values,
    )
    return merged, sources, bounds
