"""Weather values as each source gave them, converted to the project's units at ingest (spec §1.2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class GridCell(BaseModel):
    """The point a source actually answered for, which can be kilometres from the location asked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    elevation_m: float | None = None


class PressureLevel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    hpa: int = Field(gt=0)
    # Open-Meteo derives cloud at a level from RH, so it is an estimate, not a model cloud field.
    cloud_pct: float | None = Field(default=None, ge=0, le=100)
    rel_humidity_pct: float | None = Field(default=None, ge=0, le=100)


class WeatherPoint(BaseModel):
    """One time step from one source. Every value is optional: a source leaves out what it lacks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    valid_at: AwareDatetime
    step_minutes: int = Field(gt=0)
    is_forecast: bool

    temp_c: float | None = None
    dew_point_c: float | None = None
    rel_humidity_pct: float | None = Field(default=None, ge=0, le=100)
    visibility_m: float | None = Field(default=None, ge=0)
    wind_ms: float | None = Field(default=None, ge=0)
    wind_gust_ms: float | None = Field(default=None, ge=0)
    cloud_total_pct: float | None = Field(default=None, ge=0, le=100)
    cloud_low_pct: float | None = Field(default=None, ge=0, le=100)
    cloud_mid_pct: float | None = Field(default=None, ge=0, le=100)
    cloud_high_pct: float | None = Field(default=None, ge=0, le=100)
    cloud_base_m: float | None = Field(default=None, ge=0)
    # Over the step ending at valid_at.
    precip_mm: float | None = Field(default=None, ge=0)
    pressure_hpa: float | None = Field(default=None, gt=0)
    weather_code: int | None = None
    cape_j_kg: float | None = Field(default=None, ge=0)
    freezing_level_m: float | None = None
    direct_radiation_w_m2: float | None = Field(default=None, ge=0)
    diffuse_radiation_w_m2: float | None = Field(default=None, ge=0)
    # Over the step ending at valid_at.
    sunshine_s: float | None = Field(default=None, ge=0)
    # Air clarity (Open-Meteo air quality, from CAMS): whole-column aerosol optical depth at 550 nm, and
    # near-surface concentrations.
    aerosol_optical_depth: float | None = Field(default=None, ge=0)
    dust_ug_m3: float | None = Field(default=None, ge=0)
    pm2_5_ug_m3: float | None = Field(default=None, ge=0)
    levels: tuple[PressureLevel, ...] = ()

    @field_validator("valid_at")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class SourceReading(BaseModel):
    """Everything one source (and model) returned for one location in one fetch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str
    model: str | None = None
    # An observation (METAR) outranks any forecast when building the snapshot (spec §1.3).
    kind: Literal["observation", "forecast"] = "forecast"
    fetched_at: AwareDatetime
    grid: GridCell
    # Upper bounds of the low and mid cloud layers, in metres. They differ between sources, so cloud
    # layers are only comparable between readings with the same bounds (spec §1.2).
    cloud_layer_bounds_m: tuple[float, float] | None = None
    hourly: tuple[WeatherPoint, ...] = ()
    minutely_15: tuple[WeatherPoint, ...] = ()
