from __future__ import annotations

import pytest
from pydantic import ValidationError

from golden_blue.contracts import Location


def _location(**overrides: object) -> Location:
    fields: dict[str, object] = {"name": "test", "lat": 48.8566, "lon": 2.3522, "timezone": "Europe/Paris"}
    fields.update(overrides)
    return Location.model_validate(fields)


def test_location_weather_key_rounds_to_two_decimals() -> None:
    assert _location().weather_key == "48.86_2.35"


def test_location_weather_key_shared_by_nearby_points() -> None:
    assert _location(lat=48.8566, lon=2.3522).weather_key == _location(lat=48.8601, lon=2.3488).weather_key


def test_location_weather_key_has_no_negative_zero() -> None:
    assert _location(lat=-0.001, lon=-0.004, timezone="UTC").weather_key == "0.00_0.00"


@pytest.mark.parametrize(("field", "value"), [("lat", 90.5), ("lat", -91), ("lon", 180.1), ("lon", -181)])
def test_location_rejects_out_of_range_coordinates(field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        _location(**{field: value})


def test_location_rejects_unknown_timezone() -> None:
    with pytest.raises(ValidationError, match="IANA"):
        _location(timezone="Mars/Olympus_Mons")


def test_location_tzinfo_matches_timezone() -> None:
    assert _location().tzinfo.key == "Europe/Paris"
