# Spike 01: weather sources at three test locations

The first live fetch was at 2026-12-27 21:31 UTC for Montreal, Berlengas and Kumano Hongu Taisha
(`locations.yaml`). Reproduce it with:

```bash
uv run python spikes/01_sources/fetch_all.py      # fetches once and caches under data/raw/
uv run python spikes/01_sources/analyse.py        # summarises the cache, with no network
```

Every source answered. The responses are cached under `data/raw/`. One recording per case is copied to
`tests/fixtures/<source>/` for tests. That makes 33 requests in all, including 3 to MET Norway, one per
location, as its terms allow (`docs/sources/met_norway.md`).

## Per source

### Open-Meteo forecast
- One batched request for all 3 locations, with 30 hourly variables (including cloud cover and RH at 6
  pressure levels) and 9 at 15-minute steps, over 1 past day and 3 forecast days. **Every value was
  non-null at all three locations**: 96 hourly and 384 15-minute points each.
- **The cost is measured, from the `x-ratelimit-cost` header**:
  - The full request cost **11.7 calls**, about 3.9 per location: the cost scales with location × variables × days.
  - A 5-variable, 2-day request cost 1.0 per location.
  - Limit headers: 600 calls a minute.
- It answers for the nearest grid cell, and gives that cell's own elevation:
  - Montreal 45.492, −73.561 at 76 m (ours was 30 m).
  - Berlengas 39.441, −9.512 at 32 m. That cell is about 3 km from the island and may be partly sea.
  - Kumano 33.85, 135.75 at 84 m.
  - So we must store the grid cell's position, and compare elevations.
- Here `best_match` was the regional model: **GFS for Montreal, ICON for Berlengas, JMA for Kumano**. The
  values were identical to `gfs_seamless`, `icon_seamless` and `jma_seamless`.
- **The models disagree a lot.** Mean low cloud over the next 48 h in Montreal ranged from 2 % (JMA)
  to 78 % (UKMO). Mean high cloud at Berlengas ranged from 21 % (ICON) to 71 % (Météo-France). One model
  is not enough to be confident. How well the models agree should be part of each detector's score.
- **Visibility exists only in some models**: `best_match`, GFS and UKMO, plus a shared fallback (below).
  It is null in ECMWF IFS and AIFS, ICON, GEM, JMA and Météo-France.
- `dmi_seamless`, `knmi_seamless` and `metno_seamless` returned identical values at all three locations.
  Outside their European domains they fall back to one shared model, not their own. So regional models
  should only be requested inside their domain.

### Open-Meteo air quality
- Aerosol optical depth, dust and PM2.5: 72 of 72 hourly values at each location.
- The grid is coarser than the forecast: for Kumano it gave 33.8, 135.8, from the global CAMS model.
- Cost: 1.0 per location.

### METAR (aviationweather.gov)
- **Montreal: 8 stations within 50 km, but only 3 report visibility and cloud** (CYUL at 14 km, CYHU,
  CYMX). The nearest, CWTA at 1 km, is an automatic climate station that reports temperature and dew
  point only. **Rule: choose the nearest station that reports visibility**, not simply the nearest one.
- **Berlengas: none** (HTTP 204 with an empty body). This is the expected "missing observation" case.
- **Kumano: RJBD at 42.7 km**, an automatic report with `9999` (10 km or more) and `NCD` (no cloud
  detected). An automatic station's "no cloud" is weak evidence.
- Units in the JSON: visibility in **statute miles as text, with a `+` for "or more"** (`"6+"`, `"15"`,
  `"30"`); cloud base in **feet**. Convert both at ingest. `cache-control: max-age=60`.

### 7Timer ASTRO
- 24 points, every 3 h out to 72 h, from the 12 UTC GFS run. Fields: `cloudcover`, `seeing`,
  `transparency`, `lifted_index`, `rh2m`, `temp2m`, `wind10m{direction,speed}`, `prec_type`.
- The values are **codes, not physical units** (cloud 1–9, seeing and transparency 1–8, RH −4 to 16).
  Decode them at ingest, using the tables in its docs.
- HTTPS works. There are no rate-limit headers.

### MET Norway Locationforecast `/complete`
- 90 time steps: 63 hourly, then 6-hourly. **`fog_area_fraction` is present in 64 of 90 steps** (the
  hourly range) **at all three locations**, not only in the Nordic countries.
- Fields: cloud fraction (total, low, medium, high), dew point, RH, temperature, pressure, wind, UV, plus
  1 h, 6 h and 12 h periods (precipitation, symbol). **No visibility.**
- `Expires` was 30 minutes after the fetch, and `Last-Modified` was given. Our 3 h repeat limit (rule 8)
  is the stricter of the two and applies here. The cache state file holds both.
- **Cloud layers are defined differently from Open-Meteo**: low is below 2 km here, below 3 km
  there; high is above 5 km here, above 8 km there. They must not be merged as if they were the same
  quantity.

### Sunsethue
- **The key goes in an `x-api-key` header**. Without it the answer is 400 `{"code":201,"message":"No API key"}`.
- Response fields: the model run (`run`), `next_expected_update`, the grid cell (0.25°: Montreal snapped
  to 45.5, −73.75, about 14 km away), `quality` (0–1), `quality_text`, `cloud_cover`, the event time and
  `direction` (azimuth), and golden-hour and blue-hour times.
- Its golden and blue hours agree with the spec's definitions. Rate-limit headers: 50 requests per
  window of about a minute, on top of the 1 000 daily credits.
- Only Montreal was fetched, to save credits.

## Findings that change the design

1. **Keep each source's reading as its own, with that source's field definitions.** Merge into
   `current` only fields that mean the same thing. Cloud layers do not (spec §1.2).
2. **Fetch several models per location.** Use `best_match` plus 2–3 models valid for the region, and
   compute agreement as evidence. Fetch regional models only inside their domain.
3. **METAR station choice**: the nearest station that reports visibility, within 50 km; otherwise none.
4. **Units are converted at ingest**, following the source: statute miles and feet for METAR, codes for
   7Timer.
5. **Store the grid cell each source actually answered for**, with its elevation. For coastal and
   island locations, the nearest cell may be sea.

## Measured budget (Open-Meteo, free tier: 10 000 a day)

Per location per day, using the measured cost of about 0.1 call per variable-day:

| part | how often | cost each | per day |
|---|---|---|---|
| surface fields, 27 variables | every 15 min where 15-min data is native, otherwise hourly | about 2.7 | 259 or 65 |
| pressure levels, 12 variables | hourly | about 1.2 | 29 |
| 3 extra models, 5 variables | hourly | 1.0 each | 72 |
| 6 horizon points, 3 variables | hourly | 1.0 each | 144 |
| air quality | every 3 h | 1.0 | 8 |
| **total** | | | **about 510 (native 15-min) or 320 (hourly)** |

That allows about 20–30 locations (weather keys) on the free tier. Sunsethue at 4 updates × 2 events a
day is 8 calls per location. Its credit cost per call still needs measuring.
