# Open-Meteo air quality: terms we must follow

All the rules in `open_meteo.md` apply: the free API is non-commercial, the budget is shared with the
forecast API, there is no refetch within 15 minutes, and 429 stops the source. These are the extra rules
for the air-quality API.

- Docs: https://open-meteo.com/en/docs/air-quality-api, read on 2026-12-31.
- Module: `golden_blue.ingest.open_meteo_air`. Requests are sent by `open_meteo_base.fetch_envelope`.

## Rules

1. **Credit both providers.** The data comes from the Copernicus Atmosphere Monitoring Service (CAMS)
   through Open-Meteo. Every alert that uses it carries the line "Air quality: Copernicus Atmosphere
   Monitoring Service (CAMS) Atmosphere Data Store (ADS), via Open-Meteo.com". The suggested full
   citation is in the docs' "Citation & Acknowledgement" section.
2. **Fetch at most every 3 hours** (`update_interval_min: 180` in `config/sources.yaml`). CAMS runs
   twice a day, so fetching more often spends budget for nothing.

## How we call it

- `GET https://air-quality-api.open-meteo.com/v1/air-quality`, one location per request (about 1 call),
  hourly `aerosol_optical_depth`, `dust`, `pm2_5`, `timezone=GMT`.
- `domains=auto` combines CAMS Europe (0.1°, hourly, 4 days) and CAMS global (0.4°, 3-hourly, 5 days).
  The two are separate models and can disagree. The response doesn't say which one answered, so the
  reading's model is `cams_auto`. Its grid cell is coarser than the forecast's: Kumano's came back at
  33.8, 135.8.
- Units: aerosol optical depth is unitless (at 550 nm, whole column); dust and PM2.5 are in μg/m³, with
  a Greek mu (U+03BC). Any other unit raises.
