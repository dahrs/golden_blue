"""Spike 01: summarise the cached raw responses from fetch_all.py. No network."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

RAW_DIR = Path("data/raw")


def latest(source: str, key: str) -> dict[str, Any]:
    files = sorted((RAW_DIR / source / key).glob("*/*.json.gz"))
    with gzip.open(files[-1], "rt", encoding="utf-8") as handle:
        envelope: dict[str, Any] = json.load(handle)
    return envelope


def body(envelope: dict[str, Any]) -> Any:
    return json.loads(envelope["body"]) if envelope["body"] else None


def keys(source: str) -> list[str]:
    return sorted(p.name for p in (RAW_DIR / source).iterdir() if p.is_dir())


def nonnull(values: list[Any]) -> str:
    return f"{sum(v is not None for v in values)}/{len(values)}"


def open_meteo() -> None:
    print("== open_meteo (batched, 3 locations)")
    for loc in body(latest("open_meteo", keys("open_meteo")[0])):
        h, m = loc["hourly"], loc["minutely_15"]
        print(f"-- {loc['latitude']},{loc['longitude']} elev={loc['elevation']} gen={loc['generationtime_ms']:.0f}ms")
        print("   hourly:", ", ".join(f"{k}={nonnull(v)}" for k, v in h.items() if k != "time"))
        print("   15min:", ", ".join(f"{k}={nonnull(v)}" for k, v in m.items() if k != "time"))


def open_meteo_models() -> None:
    print("== open_meteo_models: non-null hours of 48 and mean low/mid/high cloud, next 48 h")
    for model in keys("open_meteo_models"):
        envelope = latest("open_meteo_models", model)
        if envelope["status"] != 200:
            print(f"   {model}: {envelope['status']} {envelope['body'][:100]}")
            continue
        parts = []
        for loc in body(envelope):
            h = loc["hourly"]
            low = [v for v in h["cloud_cover_low"] if v is not None]
            mid = [v for v in h["cloud_cover_mid"] if v is not None]
            high = [v for v in h["cloud_cover_high"] if v is not None]
            vis = nonnull(h["visibility"])
            mean = lambda xs: f"{sum(xs) / len(xs):.0f}" if xs else "-"  # noqa: E731
            parts.append(f"{len(low):>2}h L{mean(low)}/M{mean(mid)}/H{mean(high)} vis={vis}")
        print(f"   {model:22} " + " | ".join(parts))


def air() -> None:
    print("== open_meteo_air")
    for loc in body(latest("open_meteo_air", keys("open_meteo_air")[0])):
        h = loc["hourly"]
        print(
            f"-- {loc['latitude']},{loc['longitude']}: "
            + ", ".join(f"{k}={nonnull(v)}" for k, v in h.items() if k != "time")
        )


def metar() -> None:
    print("== metar (latest report per station within the bbox)")
    for key in keys("metar"):
        envelope = latest("metar", key)
        reports = body(envelope) or []
        print(f"-- {key}: status {envelope['status']}, {len(reports)} reports")
        seen: set[str] = set()
        for r in reports:
            if r["icaoId"] in seen:
                continue
            seen.add(r["icaoId"])
            print(f"   {r['icaoId']} {r.get('reportTime')} visib={r.get('visib')} wx={r.get('wxString')} "
                  f"clouds={r.get('clouds')} t={r.get('temp')} td={r.get('dewp')} | {r.get('rawOb')}")  # fmt: skip


def seven_timer() -> None:
    print("== seven_timer")
    for key in keys("seven_timer"):
        data = body(latest("seven_timer", key))
        series = data["dataseries"]
        print(
            f"-- {key}: init={data['init']} points={len(series)} steps={series[0]['timepoint']}..{series[-1]['timepoint']}h"
        )
        print(f"   fields={sorted(series[0])} first={series[0]}")


def met_norway() -> None:
    print("== met_norway")
    for key in keys("met_norway"):
        envelope = latest("met_norway", key)
        data = body(envelope)
        ts = data["properties"]["timeseries"]
        hdr = envelope["headers"]
        details = ts[0]["data"]["instant"]["details"]
        hourly = sum(1 for a, b in zip(ts, ts[1:], strict=False) if b["time"][11:13] != a["time"][11:13] and
                     int(b["time"][11:13]) - int(a["time"][11:13]) in (1, -23))  # fmt: skip
        fog = nonnull([t["data"]["instant"]["details"].get("fog_area_fraction") for t in ts])
        print(f"-- {key}: updated_at={data['properties']['meta']['updated_at']} steps={len(ts)} hourly_steps={hourly} "
              f"fog_area_fraction={fog} expires={hdr.get('expires')} last_modified={hdr.get('last-modified')}")  # fmt: skip
        print(f"   instant details: {sorted(details)}")
        print(f"   periods in step 0: {sorted(k for k in ts[0]['data'] if k != 'instant')}")


def sunsethue() -> None:
    print("== sunsethue")
    for key in keys("sunsethue"):
        envelope = latest("sunsethue", key)
        print(f"-- {key}: {envelope['status']} {envelope['body']}")


if __name__ == "__main__":
    for section in (open_meteo, open_meteo_models, air, metar, seven_timer, met_norway, sunsethue):
        section()
