# golden_blue roadmap

What gets built, in what order, and why. The stage contracts are in `docs/SPEC.md`; working rules are in
`CLAUDE.md`. Tick each item off as it lands. When a decision here is settled, record it in
`docs/adr/` and link the ADR from this file.

## Principle: record first, tune later

Detectors can only be tuned and tested against **real recorded situations** (spec §6). So the first
thing that runs is a recorder that fetches and caches weather data. It should be collecting cases for
weeks while the rest is built. Every phase after that can then replay real days, including the foggy
morning or great sunset you saw out of the window, instead of waiting for one to come around again.

## Phase 0: Skeleton

- [ ] Decide the location (open question Q1) and write `config/location.yaml`.
- [ ] Create the symlinks before anything is installed: `.venv`, `data/` and `logs/` point to
      `/media/dahrs/My_passport/golden_blue-{venv,data,logs}`.
- [ ] `pyproject.toml` (Python 3.13, the `golden_blue` package under `src/`, a `golden-blue` console
      script), `uv.lock`, ruff and mypy config as in `CLAUDE.md`.
- [ ] `.pre-commit-config.yaml` and `.github/workflows/lint-and-test.yml`.
- [ ] `common/`: `Settings` (pydantic-settings, reading `config/*.yaml` and `.env`), logging, the HTTP
      client.
- [ ] `.env.example`.
- [ ] `cli/`: `golden-blue tick --dry-run` that does nothing yet but runs, logs and exits cleanly.

Planned dependencies (estimated total under 60 MB): `pydantic`, `pydantic-settings`, `pyyaml`,
`httpx`, `astral` (or our own solar maths, see Q4), `typer`. Dev: `pytest`, `ruff`, `mypy`,
`pre-commit`, `types-PyYAML`.

## Phase 1: Ingest and the recorder (spec §1)

- [ ] **Spike `spikes/01_sources/`**: compare candidate sources for the chosen location. Measure the
      fields each provides, how fresh it is, its rate limits and whether it can be queried for the
      horizon points. Result: an ADR, `0001-weather-sources.md`.
- [ ] The `contracts/` models: `WeatherPoint`, `WeatherSnapshot`.
- [ ] The first source module, with its raw cache (gzipped JSON) and a parser.
- [ ] The second source module, with per-field merging into `current`.
- [ ] `golden-blue record`, run by a systemd user timer: it fetches and caches only. **Start it as soon
      as the first source works.**
- [ ] `golden-blue replay <timestamp>`, which rebuilds a snapshot from the cache.

Candidate sources (all free; to be confirmed by the spike):

| source | kind | why | caveat |
|---|---|---|---|
| Open-Meteo forecast API | forecast | no key; 15-minute data; low, mid and high cloud layers; visibility; any coordinates, so the horizon points work | model output, not observation; visibility forecasts are weak |
| Open-Meteo air-quality API | forecast | aerosol optical depth, PM2.5 | coarse resolution |
| METAR from the nearest airport (aviationweather.gov) | observation | real visibility, fog codes, cloud base | 30–60 min updates; the airport may be some distance away |
| National weather service for the country | both | denser stations, often better local models | API differs per country; may need a key |

Rate budget: Open-Meteo every 15 min, with the location and 6 horizon points sent in one batched
request, is about 100 requests a day, far under the free limit. METAR every 30 min is 48 a day.

Disk budget: about 3–5 MB a day uncompressed, under 1 GB a year gzipped. It lives on My_passport.

## Phase 2: Sky (spec §2)

- [ ] `SkyContext`: sun elevation and azimuth, sunrise and sunset, golden-hour and blue-hour windows,
      and the moon.
- [ ] Check against a published table (for example timeanddate.com) for the location, on 4 dates across
      the year. Error must be under 1 minute.
- [ ] `common/geo.py` `horizon_points`, so ingest can query toward the sunrise and sunset azimuths.

## Phase 3: Detectors, one at a time (spec §3)

Each detector is done when it has a module, config, its registry entry, a recorded positive test, a
recorded negative test, and a line in the README.

1. [ ] `sunset_color` and `sunrise_color`: the most frequent opportunity, and the one that gives the most
       feedback for tuning.
2. [ ] `fog`: the most valuable, and the hardest to forecast. Needs `history`.
3. [ ] `clear_distance`.
4. [ ] `blue_hour`.

## Phase 4: Notify by email (spec §4)

- [ ] `Alert` model, `state.db` (SQLite), dedupe, cooldown, quiet hours, daily cap.
- [ ] SMTP email channel and `FakeNotifier`. The message format is in spec §4.3.
- [ ] Send a real test email to yourself only, then switch the recipient in `.env`.

## Phase 5: Run as a service

- [ ] `golden-blue tick` on a systemd user timer every minute (Q5). Record and tick can share one
      timer once tick also records.
- [ ] Log rotation is checked; a stale-source WARNING appears if a source fails for longer than its
      `max_age`.
- [ ] A short "Running on the Pi" section in the README: install, enable, logs, how to stop it.

## Phase 6: Tuning and feedback

- [ ] An easy way to mark an alert as good or bad (a reply keyword, or `golden-blue feedback <id> good`),
      stored in `state.db`.
- [ ] `golden-blue report`: per detector, alerts sent, the share rated good, and the opportunities
      that were missed (marked by you).
- [ ] Adjust thresholds in `config/detectors.yaml` against replayed history. The aim is precision
      first: a few alerts you trust, not many you ignore.

## Phase 7: Later

- More detectors: `night_sky`, `rainbow`, `storm_light`, `frost`, `snow`.
- More channels: phone push (ntfy or Telegram) for observed, short-notice alerts such as fog right now.
- Several locations, or "within 30 minutes' drive".
- A small status page: today's windows, current scores, the last alerts.

## Open questions

- **Q1 Location:** where, and is one fixed point enough for v1? This affects which national source is
  worth using.
- **Q2 Email:** which SMTP account sends, and who receives? contxt already sends mail from this Pi, so
  its approach can be copied, though not imported.
- **Q3 Priorities:** which kinds of photography matter most to you? That decides the order in Phase 3.
- **Q4 Sky maths:** `astral` or our own solar position maths? Check that `astral` handles elevation
  correction and arbitrary depression angles before choosing it.
- **Q5 Scheduling:** a systemd timer that starts a fresh process every minute (simpler, and a crash
  can't stick) or a long-running loop (no startup cost)? Leaning towards the timer: `uv run` start-up
  is about 1 s on the Pi, and a timer isolates each tick.
- **Q6 Night alerts:** should fog override quiet hours by default?
