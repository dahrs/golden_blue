"""A place whose weather is tracked (spec §8). The only user-facing model the engine sees."""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

# 0.01° is about 1 km: finer than any weather model's grid, so locations closer than this share
# fetches (spec §1.5).
_WEATHER_KEY_DECIMALS = 2


class Location(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    elevation_m: float = 0.0
    timezone: str

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"not an IANA timezone: {value!r}") from exc
        return value

    @computed_field  # type: ignore[prop-decorator]
    @property
    def weather_key(self) -> str:
        """Cache and fetch key shared by locations within about 1 km (spec §1.5)."""
        # Adding 0.0 turns -0.0 into 0.0, so points either side of the equator or meridian share a key.
        lat = round(self.lat, _WEATHER_KEY_DECIMALS) + 0.0
        lon = round(self.lon, _WEATHER_KEY_DECIMALS) + 0.0
        return f"{lat:.{_WEATHER_KEY_DECIMALS}f}_{lon:.{_WEATHER_KEY_DECIMALS}f}"

    @property
    def tzinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)
