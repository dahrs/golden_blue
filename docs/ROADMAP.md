# golden_blue roadmap

What gets built, in what order, and why. The stage contracts are in `docs/SPEC.md`; working rules are in
`CLAUDE.md`. Tick each item off as it lands. When a decision here is settled, record it in
`docs/adr/` and link the ADR from this file.

## Principle: record first, tune later

Detectors can only be tuned and tested against **real recorded situations** (spec §6). So the first
thing that runs is a recorder that fetches and caches weather data for every tracked location. It
should be collecting cases for weeks while the rest is built. Every phase after that can then replay
real days, including the foggy morning or great sunset you saw out of the window, instead of waiting for
one to come around again.

## Decisions so far

- [ADR 0001](adr/0001-sky-library-astral.md): astral for sun and moon.
- [ADR 0002](adr/0002-scheduling-long-running-loop.md): a long-running loop that ticks every minute.
- [ADR 0003](adr/0003-multi-user-local-engine.md): many users and locations, and an engine with no users
  in it, so the calculation can later run locally inside an app.
- Quiet hours are a per-user feature, off by default (spec §4.5).

## Phase 0: Skeleton

- [x] Create the symlinks before anything is installed: `.venv`, `data/`, `logs/` and `.cache/` point to
      `/media/dahrs/My_passport/golden_blue-{venv,data,logs,cache}`.
- [x] `pyproject.toml` (Python 3.13, the `golden_blue` package under `src/`, a `golden-blue` console
      script), `uv.lock`, ruff and mypy config as in `CLAUDE.md`.
- [x] `.pre-commit-config.yaml` and `.github/workflows/lint-and-test.yml`.
- [x] `common/`: `Settings` (pydantic-settings, reading `config/*.yaml` and `.env`), logging, the HTTP
      client.
- [x] `contracts/`: `Location`, `TimeWindow`.
- [x] `config/profiles.yaml` with only the `general` profile; `config/detectors.yaml`; `config/notify.yaml`;
      `.env.example`.
- [x] `cli/`: `golden-blue tick --dry-run --lat … --lon …` that does nothing yet but runs, logs and
      exits cleanly.

Dependencies: `pydantic`, `pydantic-settings`, `pyyaml`, `httpx`, `astral`, `typer`. Dev: `pytest`,
`ruff`, `mypy`, `pre-commit`, `types-PyYAML`. The installed `.venv` is 125 MB, mostly mypy and ruff,
on My_passport.

## Phase 1: Ingest and the recorder (spec §1)

- [x] Choose the sources: [ADR 0004](adr/0004-weather-sources.md), all six free ones.
- [ ] **Spike `spikes/01_sources/`**: at 2–3 test locations, measure what each source actually returns,
      how fresh it is, how Open-Meteo counts multi-variable and multi-location requests, and which
      Open-Meteo model is best per region. Update ADR 0004 with the numbers.
- [x] `contracts/`: `WeatherPoint`, `SourceReading`, `GridCell`, `PressureLevel`. `WeatherSnapshot` comes
      with the merging step.
- [x] `common/raw_cache.py`: the raw cache, which never stores a failure and never returns the future in
      a replay.
- [x] `ingest/open_meteo.py`: one request per location and model, cached, refetched at most every
      15 min, units checked, 429 stops the source. Terms: `docs/sources/open_meteo.md`.
- [x] `ingest/open_meteo_air.py`: aerosols, dust, PM2.5 from CAMS, every 3 h; it shares
      `open_meteo_base` (cached request, response checks) with the forecast. Terms:
      `docs/sources/open_meteo_air.md`.
- [ ] The other source modules, in this order, each with its raw cache, a parser, its terms file and
      a recorded fixture: `metar`, `seven_timer`, `met_norway`,
      `sunsethue`.
- [x] `contracts/` `WeatherSnapshot` and `ingest/snapshot.py`: fetch every enabled source, fall back to
      the cache on failure, merge per field (spec §1.3). `tick` now runs ingest; `--now` replays from the
      cache.
- [ ] Remember a throttled source across ticks (back off for an hour), once the minute loop exists.
- [ ] A minimal `accounts` with locations only: `golden-blue location add|list|remove` in `state.db`.
      The recorder needs to know what to record.
- [ ] `golden-blue record`: the loop, fetching and caching only, for every tracked location. **Start it
      as soon as the first source works**, with the locations you shoot most.
- [ ] `golden-blue replay <location> <timestamp>`, which rebuilds a snapshot from the cache.

Sources (ADR 0004): all six free ones, used together.

| source | role | status |
|---|---|---|
| Open-Meteo forecast | backbone: cloud layers, pressure levels, visibility, dew point, 15-min data | ready |
| Open-Meteo air quality | aerosols and haze | ready |
| METAR | observed fog, visibility, cloud base | ready |
| MET Norway | fog fraction, a second model | ready: terms accepted, contact in `.env`, rules in `docs/sources/met_norway.md` |
| 7Timer ASTRO | seeing and transparency, for the astrophotography profile | ready: author informed |
| Sunsethue | a sunrise and sunset quality score, the benchmark for `sunset_color` | ready: key in `.env` |

Rate budget per weather key, estimated in ADR 0004: about 430 Open-Meteo call-equivalents a day (free
tier, under 10 000) and about 40 Sunsethue credits (free tier, 1 000). That makes roughly 20 weather keys,
to be measured.

Disk budget: about 3–5 MB per weather key a day uncompressed, under 1 GB per key a year gzipped. It
lives on My_passport.

## Phase 2: Sky (spec §2)

- [ ] `SkyContext` built on astral: sun elevation and azimuth, sunrise and sunset, golden-hour and
      blue-hour windows, the −18° night limit, and the moon.
- [ ] Confirm that astral 3.2 provides moon elevation and azimuth (ADR 0001, Consequences). If it
      doesn't, add a small formula.
- [ ] Check against a published table (for example timeanddate.com) for two locations far apart in
      latitude, on 4 dates across the year. Error must be under 1 minute. Include a polar case to test
      the `None` path.
- [ ] `common/geo.py` `horizon_points`, so ingest can query toward the sunrise and sunset azimuths.

## Phase 3: Detectors, one at a time (spec §3)

Each detector is done when it has a module, config, its registry entry, a recorded positive test, a
recorded negative test, and a line in the README.

1. [ ] `sunset_color` and `sunrise_color`: the most frequent opportunity, and the one that gives the most
       feedback for tuning.
2. [ ] `fog`: the most valuable, and the hardest to forecast. Needs `history`.
3. [ ] `clear_distance`.
4. [ ] `blue_hour`.

## Phase 4: Accounts and email (spec §4, §8)

- [ ] `accounts/`: the `User` and `Subscription` models, with validation at entry; `golden-blue user …`
      and `golden-blue subscribe …`.
- [ ] Notify: profile filtering, dedupe, cooldown, the daily cap, quiet hours (off by default, the
      range, exceptions, holding alerts until the quiet hours end).
- [ ] SMTP email channel and `FakeNotifier`. The message format is in spec §4.3.
- [ ] Test with your own user only, then add others.

## Phase 5: Run as a service (ADR 0002)

- [ ] `golden-blue run`: the minute loop over every tracked location, with no overlapping ticks,
      missed minutes skipped, a time budget, a clean stop on SIGTERM (spec §0.2). `record` becomes part
      of it.
- [ ] `golden-blue.service` (systemd user unit, `Restart=on-failure`).
- [ ] Log rotation is checked; a stale-source WARNING appears if a source fails for longer than its
      `max_age`.
- [ ] A short "Running on the Pi" section in the README: install, enable, logs, how to stop it.

## Phase 6: Photography profiles and tuning

- [ ] Specify the profiles, each with the detectors it follows and the camera setup it needs. To be
      written with you, kind by kind. A first list to choose from:
      - **landscape and nature**: `sunset_color`, `fog`, `clear_distance`, `frost`, `snow`, `rainbow`
      - **street**: `wet_streets`, `fog` (in town), `blue_hour`, golden hour with low sun between
        buildings
      - **astrophotography**: `night_sky` (darkness, cloud, moon, transparency, seeing), with Milky Way
        season and core position as later refinements
      - **cityscape**: `blue_hour`, `clear_distance`, `fog` seen from above
      - **wildlife and birds**: soft light and low wind; to be discussed
- [ ] Add the detectors those profiles need that v1 lacks (`night_sky`, `wet_streets`, `frost` and
      others), each with recorded tests.
- [ ] An easy way to mark an alert as good or bad (a reply keyword, or `golden-blue feedback <id> good`),
      stored in `state.db`.
- [ ] `golden-blue report`: per detector, alerts sent, the share rated good, and the opportunities
      that were missed (marked by you).
- [ ] Adjust thresholds against replayed history. The aim is precision first: a few alerts you trust,
      not many you ignore.

## Phase 7: App and later

- [ ] Decide how an app runs the engine (Q7). Then build a desktop app, a phone app, or both, where the
      users, locations and email come from the person using the app and the calculation runs on their
      device.
- [ ] Self-service: users add their own locations and choose their profiles and quiet hours.
- [ ] More channels: phone push (ntfy, Telegram, or the app's own notifications) for short-notice
      observed alerts such as fog right now.
- [ ] Moving locations ("near me now", "within 30 minutes' drive").
- [ ] A status page: today's windows, current scores, the last alerts, per location.

## Open questions

- **Q1 First locations:** settled for testing: Montreal (Canada), Berlengas (Portugal), Kumano Hongu
  Taisha (Japan). Any country and location must work.
- **Q2 Email:** which SMTP account sends? contxt already sends mail from this Pi, so its approach can be
  copied, though not imported.
- **Q3 Profiles:** the setup and detectors for each kind of photography. Deferred to Phase 6, as you
  asked.
- **Q7 App engine:** for a phone app, embed the Python engine (BeeWare's Briefcase targets Android and iOS;
  Chaquopy is Android only), or port it to Kotlin or Swift? A desktop app can run the Python package as it is.
  The rule that keeps both open: the engine stays pure and its contracts serialise to JSON (ADR 0003).
- **Q8 Data licences:** every free tier chosen (Open-Meteo, 7Timer, Sunsethue) is non-commercial. A
  public or paid app needs commercial plans or other sources. Check before publishing.
