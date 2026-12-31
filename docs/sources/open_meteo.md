# Open-Meteo: terms we must follow

Binding, like every source's terms (CLAUDE.md, "Rules that are easy to break"). They cover both Open-Meteo
APIs we use: the forecast (`ingest/open_meteo.py`) and air quality (`ingest/open_meteo_air.py`, extra
rules in `open_meteo_air.md`). The function that sends every request to either,
`golden_blue.ingest.open_meteo_base.fetch_envelope`, repeats these rules in its docstring.

- Terms: https://open-meteo.com/en/terms. Pricing: https://open-meteo.com/en/pricing. Docs:
  https://open-meteo.com/en/docs. Read on 2026-12-27. **Re-read when this file is more than 6 months
  old, or whenever the API answers 429.**

## Rules

1. **Non-commercial use only** on the free API (`api.open-meteo.com`). Subscriptions or advertising
   count as commercial. A public or paid app needs a commercial plan, on `customer-api.open-meteo.com`
   with an `apikey` (roadmap Q8).
2. **Stay under 10 000 calls a day, 5 000 an hour and 600 a minute** (300 000 a month), counting both
   APIs together. A request with
   more than 10 variables, or more than 2 weeks for one location, counts as several calls. The real cost
   of each response is in its `x-ratelimit-cost` header: about 3.9 calls per location for our full
   request (spike 01). It is logged at DEBUG.
3. **Never fetch the same location and model more often than every 15 minutes** (`update_interval_min`
   in `config/sources.yaml`, at least 15). No model publishes faster, so faster fetching only spends
   the budget.
4. **429 means stop.** Raise `SourceThrottledError`, which makes ingest stop calling Open-Meteo, and
   never retry in a loop.
5. **Credit the data: CC BY 4.0.** Alert emails carry "Weather data by Open-Meteo.com (CC BY 4.0)",
   with a link to the licence (spec §4.3). Air-quality data also credits CAMS.
6. Requests carry the generic `golden_blue/<version>` User-Agent, and nothing that identifies the
   operator or users.

## How we call it

- `GET https://api.open-meteo.com/v1/forecast` for one location and one model per request. Batching
  locations saves nothing, because the cost is counted per location (spike 01), and one request per
  weather key keeps the cache layout simple (spec §1.4).
- `timezone=GMT`, `wind_speed_unit=ms`. Every unit in `hourly_units` and `minutely_15_units` is checked
  against what the parser expects; any change raises instead of being converted wrongly.
- Cloud layers: low up to 3 km, mid 3–8 km, high above 8 km (`cloud_layer_bounds_m = (3000, 8000)`).
- Cloud cover at pressure levels is derived from humidity, so it is an estimate.
