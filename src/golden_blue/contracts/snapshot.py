"""The ingest stage's output: everything known about one location's weather at one moment (spec §1.3)."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from golden_blue.contracts.location import Location
from golden_blue.contracts.weather import SourceReading, WeatherPoint


class FieldSource(BaseModel):
    """Where one merged value in `current` came from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str
    model: str | None = None
    valid_at: AwareDatetime


class WeatherSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    taken_at: AwareDatetime
    location: Location
    # Merged per field from the best-ranked reading that has it (spec §1.3). None when no fresh reading
    # has a point near `taken_at`.
    current: WeatherPoint | None
    current_sources: dict[str, FieldSource]
    # The cloud-layer bounds that `current`'s cloud layers use. Layers are never merged across readings
    # with different bounds.
    cloud_layer_bounds_m: tuple[float, float] | None
    # Merged hourly points: the last 24 h, oldest first, and the next 24 h. Per-value provenance is kept
    # for `current` only; every source's own points stay in `readings`.
    history: tuple[WeatherPoint, ...]
    forecast: tuple[WeatherPoint, ...]
    # Forecast points toward the sunrise and sunset azimuths, keyed by distance in km (spec §2.3). Empty
    # until horizon sampling is built.
    horizon: dict[int, tuple[WeatherPoint, ...]] = {}
    readings: tuple[SourceReading, ...]
    # Sources whose newest reading is older than their max_age: not used.
    stale_sources: tuple[str, ...] = ()
    # Sources that failed this tick (whether or not a cached reading replaced them).
    failed_sources: tuple[str, ...] = ()

    @field_validator("taken_at")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)
