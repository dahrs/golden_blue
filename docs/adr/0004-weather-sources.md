# 0004 Use every free weather source that adds detail

- Status: accepted. Measured by spike 01 on 2026-12-27 ([report](../../spikes/01_sources/REPORT.md)).
- Date: 2026-12-27

## Context

Detectors need more than basic weather: separate low, mid and high cloud, cloud and humidity by
altitude, dew point, visibility, fog, aerosols, and for astrophotography seeing and transparency. That
is the level of detail of Clear Outside. The user's rule: use every source that is free, because
several sources are better than a few.

## Options

Researched on 2026-12-27. Facts are from each provider's docs.

| source | what it adds | access | free terms |
|---|---|---|---|
| Open-Meteo forecast | cloud low (< 3 km), mid (3–8 km), high (> 8 km); cloud, RH, dew point, temperature and wind at pressure levels 1000–30 hPa (cloud at levels is derived from RH); visibility; `weather_code` (fog 45, 48); CAPE; freezing level; radiation; 15-min data (native in North America, Central Europe and France); about 17 selectable models (ECMWF IFS and AIFS, ICON, GFS and RRFS, AROME, ICON-CH, MET Nordic, GEM, UKMO, HARMONIE, JMA and more); several coordinates per request; `past_days` up to 92 | REST JSON, no key | non-commercial; < 10 000 calls a day, 5 000 an hour, 600 a minute; a request with more than 10 variables counts as several calls; CC BY 4.0, attribution required |
| Open-Meteo air quality | aerosol optical depth (550 nm), dust, PM2.5; CAMS Europe 0.1° hourly, or global 0.4° 3-hourly | REST JSON, no key | same terms; attribute CAMS and Open-Meteo |
| MET Norway Locationforecast 2.0 (`/complete`) | cloud low (< 2 km), medium (2–5 km), high (> 5 km); **`fog_area_fraction`**; dew point; RH; pressure; gusts; thunder probability; MEPS 2.5 km hourly in the Nordic countries, ECMWF elsewhere | REST JSON, no key | free; the User-Agent must identify the client and give a contact; the same request no more often than every 30 min (Nordic) or 3 h (elsewhere); the terms must be read and accepted by a human |
| 7Timer ASTRO | **seeing** and **transparency** (coded 1–8), cloud, lifted index, RH; GFS, 3-hourly, 3 days | REST JSON, no key | free, non-commercial; developers are asked to tell the operator |
| Sunsethue | a ready-made **sunrise and sunset quality** score, with direction, golden and blue hours; a ray-based model on ICON, updated every 6 h, 3 days | REST JSON, API key | free for personal use, 1 000 credits a day (about 5 credits per event); beta |
| METAR (aviationweather.gov) | **observed** visibility, present weather (fog, mist), cloud base and layers, at airports | REST JSON, no key | free; rate limit to be confirmed |

Rejected:
- **Clear Outside**: no API, its terms don't cover automated use, and its data (Meteosource,
  forecast.io) is no more detailed than Open-Meteo's.
- **Astrospheric and meteoblue astronomy**: their APIs are paid.
- **Raw model files** (ECMWF open data, NOAA GRIB): free, but means gigabytes of downloads and GRIB
  decoding on the Pi, for the same models Open-Meteo already serves.

## Decision

Use all six free sources:

1. **Open-Meteo forecast** is the backbone. Surface fields are fetched every 15 min where 15-min data
   is native (North America, Central Europe, France), and hourly elsewhere. Pressure levels are fetched
   hourly. Horizon points (spec §2.3) get cloud layers only. **Several models per location**: `best_match`
   plus 2–3 models valid for the region, because the spike found them disagreeing by up to 76 points of
   low cloud. Regional models are requested only inside their domain, since outside it they silently
   fall back to a shared model.
2. **Open-Meteo air quality**, every 3 h (CAMS runs twice a day).
3. **METAR** from the nearest station within 50 km **that reports visibility**, every 30 min: the only
   true observations. Most of the stations nearest Montreal are climate stations without visibility.
4. **MET Norway**, every 30 min in the Nordic countries and every 3 h elsewhere, mainly for its fog
   fraction. It is blocked until the operator chooses the contact for the User-Agent and accepts the
   terms.
5. **7Timer**, every 6 h, recorded from the start even though only the future astrophotography
   profile uses it.
6. **Sunsethue**, every 6 h, sunrise and sunset only: an independent score to tune and check
   `sunset_color` against. It is blocked until the operator gets an API key.

Where sources disagree on a field, the snapshot keeps the freshest value as `current` (spec §1.3).
It also keeps every source's own reading, so detectors can use agreement or disagreement as evidence.

## Consequences

- **Rate budget per weather key, measured** with Open-Meteo's `x-ratelimit-cost` header (about 0.1 call
  per variable-day, per location): about 510 calls a day with native 15-min data and 320 without.
  The free tier allows about 20–30 weather keys; that becomes the cap on locations (spec §1.5).
  Sunsethue: 8 calls per location a day, and a limit of 50 requests a minute. Its credit cost per call
  is still to be measured.
- Attribution: every alert email ends with one line crediting Open-Meteo (CC BY 4.0), CAMS, MET Norway,
  7Timer and Sunsethue, as applicable.
- **Every free tier here is non-commercial.** A public or paid app would need commercial plans
  (Open-Meteo, Sunsethue pay-as-you-go) or other sources (roadmap, Q8).
- MET Norway: the operator read and accepted its terms on 2026-12-27 (there is no button; using it
  after reading is the acceptance) and chose the User-Agent contact, which is kept in `.env`. The rules
  every client must follow are in [`docs/sources/met_norway.md`](../sources/met_norway.md).
- 7Timer: the operator told the author of our usage on 2026-12-27, through the project's issue tracker, as
  its docs ask.
- Sunsethue: the operator got a free personal API key on 2026-12-27. It is kept in `.env` and sent in
  an `x-api-key` header.
- A source whose key or contact is missing stays off, in config, without blocking the others.
- Contact details for User-Agent headers come from `.env`, never from code, and only after the operator
  has chosen them (CLAUDE.md, global privacy rule). The default User-Agent stays generic.
