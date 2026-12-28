"""Spike 01: fetch every ADR 0004 source once for the test locations and cache the raw responses.

Run from the project root: `uv run python spikes/01_sources/fetch_all.py [--only SOURCE ...]`.
Raw responses go to data/raw/<source>/<weather_key>/<UTC date>/<UTC time>.json.gz (spec §1.4), wrapped
with the request, status and headers, so analyse.py can read them later without fetching again.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

from golden_blue.common.config import Settings
from golden_blue.common.http import USER_AGENT, make_client
from golden_blue.contracts import Location

Params = dict[str, str | int | float]

RAW_DIR = Path("data/raw")
HERE = Path(__file__).parent
SOURCES = ("open_meteo", "open_meteo_models", "open_meteo_air", "metar", "seven_timer", "met_norway", "sunsethue")

PRESSURE_LEVELS_HPA = (1000, 925, 850, 700, 500, 300)
OM_HOURLY = [
    "temperature_2m", "relative_humidity_2m", "dew_point_2m", "precipitation", "weather_code", "pressure_msl",
    "cloud_cover", "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high", "visibility", "wind_speed_10m",
    "wind_gusts_10m", "cape", "freezing_level_height", "is_day", "direct_radiation", "diffuse_radiation",
    *[f"{var}_{p}hPa" for p in PRESSURE_LEVELS_HPA for var in ("cloud_cover", "relative_humidity")],
]  # fmt: skip
OM_MINUTELY_15 = [
    "temperature_2m", "relative_humidity_2m", "dew_point_2m", "precipitation", "weather_code", "visibility",
    "wind_speed_10m", "cape", "sunshine_duration",
]  # fmt: skip
# Candidate model ids: a 400 answer tells us which ones Open-Meteo doesn't know.
OM_MODELS = (
    "best_match", "ecmwf_ifs025", "ecmwf_aifs025_single", "icon_seamless", "gfs_seamless", "gem_seamless",
    "jma_seamless", "meteofrance_seamless", "ukmo_seamless", "metno_seamless", "knmi_seamless", "dmi_seamless",
)  # fmt: skip
OM_MODEL_VARS = ["cloud_cover_low", "cloud_cover_mid", "cloud_cover_high", "visibility", "dew_point_2m"]
METAR_MAX_KM = 50.0
MET_NORWAY_MIN_REPEAT = timedelta(hours=3)  # docs/sources/met_norway.md rule 8; 3 h is safe everywhere


def load_locations() -> list[Location]:
    raw: object = yaml.safe_load((HERE / "locations.yaml").read_text())
    if not isinstance(raw, list):
        raise ValueError("locations.yaml must be a list")
    return [Location.model_validate(item) for item in raw]


def save_raw(source: str, key: str, now: datetime, request: Mapping[str, Any], response: httpx.Response) -> Path:
    path = RAW_DIR / source / key / f"{now:%Y-%m-%d}" / f"{now:%H%M%S}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    envelope = {
        "fetched_at": now.isoformat(),
        "request": dict(request),
        "status": response.status_code,
        "headers": dict(response.headers),
        "elapsed_s": response.elapsed.total_seconds(),
        "body": response.text,
    }
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(envelope, handle)
    print(f"  {source:18} {key:22} {response.status_code} {len(response.content):>8} B  {path}")
    return path


def _csv(values: list[float]) -> str:
    return ",".join(f"{v}" for v in values)


def fetch_open_meteo(client: httpx.Client, locations: list[Location], now: datetime) -> None:
    """One batched request for every location: also tests how multi-location requests behave."""
    params: Params = {
        "latitude": _csv([loc.lat for loc in locations]),
        "longitude": _csv([loc.lon for loc in locations]),
        "hourly": ",".join(OM_HOURLY),
        "minutely_15": ",".join(OM_MINUTELY_15),
        "past_days": 1,
        "forecast_days": 3,
        "wind_speed_unit": "ms",
        "timezone": "GMT",
    }
    response = client.get("https://api.open-meteo.com/v1/forecast", params=params)
    save_raw("open_meteo", "batch_" + "+".join(loc.weather_key for loc in locations), now, params, response)


def fetch_open_meteo_models(client: httpx.Client, locations: list[Location], now: datetime) -> None:
    for model in OM_MODELS:
        params: Params = {
            "latitude": _csv([loc.lat for loc in locations]),
            "longitude": _csv([loc.lon for loc in locations]),
            "hourly": ",".join(OM_MODEL_VARS),
            "models": model,
            "forecast_days": 2,
            "timezone": "GMT",
        }
        response = client.get("https://api.open-meteo.com/v1/forecast", params=params)
        save_raw("open_meteo_models", model, now, params, response)


def fetch_open_meteo_air(client: httpx.Client, locations: list[Location], now: datetime) -> None:
    params: Params = {
        "latitude": _csv([loc.lat for loc in locations]),
        "longitude": _csv([loc.lon for loc in locations]),
        "hourly": "aerosol_optical_depth,dust,pm2_5",
        "forecast_days": 3,
        "timezone": "GMT",
    }
    response = client.get("https://air-quality-api.open-meteo.com/v1/air-quality", params=params)
    save_raw("open_meteo_air", "batch_" + "+".join(loc.weather_key for loc in locations), now, params, response)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def fetch_metar(client: httpx.Client, locations: list[Location], now: datetime) -> None:
    for loc in locations:
        dlat = METAR_MAX_KM / 111.0
        dlon = METAR_MAX_KM / (111.0 * max(math.cos(math.radians(loc.lat)), 0.1))
        bbox = f"{loc.lat - dlat:.3f},{loc.lon - dlon:.3f},{loc.lat + dlat:.3f},{loc.lon + dlon:.3f}"
        params: Params = {"bbox": bbox, "format": "json", "hours": 3}
        response = client.get("https://aviationweather.gov/api/data/metar", params=params)
        save_raw("metar", loc.weather_key, now, params, response)
        if response.status_code == 200 and response.text.strip():
            reports: list[dict[str, Any]] = response.json()
            for report in reports:
                report["_distance_km"] = round(_haversine_km(loc.lat, loc.lon, report["lat"], report["lon"]), 1)
            near = sorted({(r["_distance_km"], r["icaoId"]) for r in reports if r["_distance_km"] <= METAR_MAX_KM})
            print(f"    {loc.name}: stations within {METAR_MAX_KM:.0f} km: {near or 'none'}")


def fetch_seven_timer(client: httpx.Client, locations: list[Location], now: datetime) -> None:
    for loc in locations:
        params: Params = {"lon": loc.lon, "lat": loc.lat, "product": "astro", "output": "json"}
        response = client.get("https://www.7timer.info/bin/api.pl", params=params)
        save_raw("seven_timer", loc.weather_key, now, params, response)


def _truncate_4(value: float) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_DOWN))


def _met_state_path(key: str) -> Path:
    return RAW_DIR / "met_norway" / key / "_http_state.json"


def fetch_met_norway(client: httpx.Client, locations: list[Location], now: datetime, contact: str | None) -> None:
    """Call MET Norway Locationforecast 2.0 `/complete` once per location.

    MET Norway's terms are binding on this code, including code written by AI tools. Every rule in
    docs/sources/met_norway.md applies; the ones this function enforces:
    - User-Agent `golden_blue/<version> <contact>`, the contact from .env. No contact: no request (rules 1–2).
    - Never before the stored `Expires`, and never repeat the same request within 3 h (rules 7–8).
    - `If-Modified-Since` with the stored `Last-Modified`, exactly (rule 9).
    - Coordinates truncated (not rounded) to 4 decimals; `altitude` in whole metres (rules 10–11).
    - HTTPS, GET only, redirects followed, gzip accepted: httpx defaults (rule 12).
    - Requests are sequential, a few per run, far below 20/s (rule 3). No HEAD (rule 4).
    - 203 logs a deprecation warning; 403 and 429 stop all further MET Norway calls in this run (rules 14–16).
    """
    if not contact:
        print("  met_norway: skipped, GOLDEN_BLUE_MET_NORWAY_CONTACT is empty (docs/sources/met_norway.md rule 2)")
        return
    headers = {"User-Agent": f"{USER_AGENT} {contact}"}
    for loc in locations:
        state_path = _met_state_path(loc.weather_key)
        state: dict[str, str] = json.loads(state_path.read_text()) if state_path.exists() else {}
        request_headers = dict(headers)
        if state:
            not_before = max(
                parsedate_to_datetime(state["expires"]) if state.get("expires") else now,
                datetime.fromisoformat(state["fetched_at"]) + MET_NORWAY_MIN_REPEAT,
            )
            if now < not_before:
                print(f"  met_norway: {loc.name} not before {not_before.isoformat()} (rules 7–8), skipped")
                continue
            if state.get("last_modified"):
                request_headers["If-Modified-Since"] = state["last_modified"]
        params = {
            "lat": _truncate_4(loc.lat),
            "lon": _truncate_4(loc.lon),
            "altitude": str(round(loc.elevation_m)),
        }
        response = client.get(
            "https://api.met.no/weatherapi/locationforecast/2.0/complete", params=params, headers=request_headers
        )
        # The contact is stored as "<contact>" only, so cached files carry no address.
        save_raw("met_norway", loc.weather_key, now, {**params, "user_agent": f"{USER_AGENT} <contact>"}, response)
        if response.status_code in (403, 429):
            print(f"  met_norway: {response.status_code}, stopping all MET Norway calls (rules 15–16)")
            return
        if response.status_code == 203:
            print("  met_norway: WARNING 203, product deprecated (rule 14)")
        if response.status_code in (200, 203, 304):
            state_path.write_text(
                json.dumps(
                    {
                        "fetched_at": now.isoformat(),
                        "expires": response.headers.get("Expires", ""),
                        "last_modified": response.headers.get("Last-Modified", state.get("last_modified", "")),
                    }
                )
            )


def fetch_sunsethue(client: httpx.Client, locations: list[Location], now: datetime, key: str | None) -> None:
    """Find how the key is passed (not documented in readable form): try one location, three ways."""
    if not key:
        print("  sunsethue: skipped, GOLDEN_BLUE_SUNSETHUE_API_KEY is empty")
        return
    base = "https://api.sunsethue.com/event"
    loc = locations[0]
    params: dict[str, str] = {"latitude": f"{loc.lat}", "longitude": f"{loc.lon}", "type": "sunset"}
    params["date"] = f"{now.astimezone(loc.tzinfo):%Y-%m-%d}"
    attempts: list[tuple[str, dict[str, str], dict[str, str]]] = [
        ("no_key", {}, {}),
        ("header_x-api-key", {"x-api-key": key}, {}),
        ("query_key", {}, {"key": key}),
    ]
    for label, extra_headers, extra_params in attempts:
        response = client.get(base, params={**params, **extra_params}, headers=extra_headers)
        save_raw("sunsethue", f"{loc.weather_key}_{label}", now, {**params, "auth": label}, response)
        print(f"    {label}: {response.status_code} {response.text[:160]!r}")
        if response.status_code == 200 and label != "no_key":
            break


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", choices=SOURCES, default=list(SOURCES))
    args = parser.parse_args()
    settings = Settings()
    locations = load_locations()
    now = datetime.now(UTC).replace(microsecond=0)
    print(f"spike fetch at {now.isoformat()} for {', '.join(loc.name for loc in locations)}")
    with make_client(timeout_s=30) as client:
        for source in args.only:
            print(source)
            try:
                if source == "open_meteo":
                    fetch_open_meteo(client, locations, now)
                elif source == "open_meteo_models":
                    fetch_open_meteo_models(client, locations, now)
                elif source == "open_meteo_air":
                    fetch_open_meteo_air(client, locations, now)
                elif source == "metar":
                    fetch_metar(client, locations, now)
                elif source == "seven_timer":
                    fetch_seven_timer(client, locations, now)
                elif source == "met_norway":
                    fetch_met_norway(client, locations, now, settings.met_norway_contact)
                elif source == "sunsethue":
                    key = settings.sunsethue_api_key.get_secret_value() if settings.sunsethue_api_key else None
                    fetch_sunsethue(client, locations, now, key)
            except httpx.HTTPError as exc:  # spike boundary: report and go on with the next source
                print(f"  {source}: request failed: {exc!r}")


if __name__ == "__main__":
    main()
