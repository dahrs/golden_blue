"""Settings from the environment and `.env`, and the YAML config under `config/` (spec §7).

Invalid config raises at load time. Nothing falls back to defaults silently.
"""

from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DETECTORS_FILE = "detectors.yaml"
PROFILES_FILE = "profiles.yaml"
NOTIFY_FILE = "notify.yaml"
SOURCES_FILE = "sources.yaml"


class Settings(BaseSettings):
    """Paths, log level and secrets. Paths are relative to the working directory, the project root."""

    model_config = SettingsConfigDict(env_prefix="GOLDEN_BLUE_", env_file=".env", extra="ignore")

    log_level: str = "INFO"
    config_dir: Path = Path("config")
    data_dir: Path = Path("data")
    logs_dir: Path = Path("logs")

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None

    # Weather sources that need the operator's own key or contact (ADR 0004). Empty keeps the source off.
    met_norway_contact: str | None = None
    sunsethue_api_key: SecretStr | None = None


class DetectorDefaults(BaseModel):
    """Service-wide defaults for one detector. Gates and soft factors are added with each detector (Phase 3)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    enabled: bool = True
    min_score: float = Field(ge=0, le=1)
    cooldown_h: float = Field(gt=0)
    lead_time_h: float = Field(ge=0)


class ProfileDetector(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight: float = Field(default=1.0, gt=0)
    min_score: float | None = Field(default=None, ge=0, le=1)


class Profile(BaseModel):
    """One kind of photography, as a selection of detectors (spec §3.4)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    detectors: dict[str, ProfileDetector] = Field(min_length=1)


class QuietHoursRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: time
    end: time


class NotifyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    daily_cap: int = Field(gt=0)
    upgrade_delta: float = Field(gt=0, le=1)
    default_quiet_hours: QuietHoursRange


class OpenMeteoConfig(BaseModel):
    """docs/sources/open_meteo.md; ADR 0004."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    models: list[str] = Field(min_length=1)
    update_interval_min: int = Field(ge=15)
    max_age_min: int = Field(gt=0)
    past_days: int = Field(ge=0, le=92)
    forecast_days: int = Field(ge=1, le=16)

    @model_validator(mode="after")
    def _check_ages(self) -> Self:
        if self.max_age_min < self.update_interval_min:
            raise ValueError("open_meteo.max_age_min must be at least update_interval_min")
        return self


class OpenMeteoAirConfig(BaseModel):
    """docs/sources/open_meteo_air.md; ADR 0004."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    domains: Literal["auto", "cams_europe", "cams_global"] = "auto"
    update_interval_min: int = Field(ge=15)
    max_age_min: int = Field(gt=0)
    past_days: int = Field(ge=0, le=92)
    forecast_days: int = Field(ge=1, le=7)

    @model_validator(mode="after")
    def _check_ages(self) -> Self:
        if self.max_age_min < self.update_interval_min:
            raise ValueError("open_meteo_air.max_age_min must be at least update_interval_min")
        return self


class SourcesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open_meteo: OpenMeteoConfig
    open_meteo_air: OpenMeteoAirConfig


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detectors: dict[str, DetectorDefaults] = Field(min_length=1)
    profiles: dict[str, Profile] = Field(min_length=1)
    notify: NotifyConfig
    sources: SourcesConfig

    @model_validator(mode="after")
    def _check_profile_detectors_exist(self) -> Self:
        for profile_name, profile in self.profiles.items():
            unknown = sorted(set(profile.detectors) - set(self.detectors))
            if unknown:
                raise ValueError(f"profile {profile_name!r} names unknown detectors: {', '.join(unknown)}")
        return self


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as handle:
        data: object = yaml.safe_load(handle)
    if data is None:
        raise ValueError(f"{path} is empty")
    return data


def load_app_config(config_dir: Path) -> AppConfig:
    return AppConfig.model_validate(
        {
            "detectors": _read_yaml(config_dir / DETECTORS_FILE),
            "profiles": _read_yaml(config_dir / PROFILES_FILE),
            "notify": _read_yaml(config_dir / NOTIFY_FILE),
            "sources": _read_yaml(config_dir / SOURCES_FILE),
        }
    )
