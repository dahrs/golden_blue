# golden_blue specification

What each stage must do: its inputs, outputs and invariants. Code cites sections as "spec §n". *How* the
code is written is in `CLAUDE.md`; *what gets built when* is in `docs/ROADMAP.md`.

Every threshold below is a starting value, to be tuned against recorded cases. Thresholds live in
`config/detectors.yaml` (§7). When a value here and the config disagree, the config wins and this file is
updated.

## §0 The tick

### §0.1 What a tick does

Once a minute, the service runs one **tick**. A tick runs the four stages for each tracked location
(§8):

```
for each Location being tracked:
  now ─► ingest ─► WeatherSnapshot ─► sky ─► SkyContext ─► detect ─► list[Opportunity]
                                                                          │
for each Subscription on that location:                                  ▼
                                                   notify(user, subscription) ─► list[Alert]
```

The engine (ingest, sky, detect) runs once per location, whatever the number of users, and knows
nothing about users. Only notify sees users.

- `now` is a timezone-aware UTC `datetime`, read once at the boundary and passed down. No stage reads the
  clock.
- A tick is idempotent: running it twice with the same `now` and the same cached data sends nothing new
  the second time.
- If one location fails, that is logged and the tick carries on with the other locations. One failed
  source does not fail a location (§1.4).
- The engine detects for every detector, whether or not anyone follows it. Filtering by profile happens
  in notify. That keeps the engine's output the same for everyone, and cacheable.

### §0.2 The loop

- `golden-blue run` is one long-running process. It starts a tick at the start of each minute (second 0
  UTC). Ticks never overlap.
- If a tick runs past the next minute, the missed minute is skipped, with a WARNING. There is no
  catch-up burst.
- On SIGTERM or SIGINT, the current tick finishes, then the process exits 0. systemd restarts it on
  failure (`Restart=on-failure`).
- A tick has a time budget (default 45 s). Network calls have timeouts that fit inside it.
- Users, locations and subscriptions are re-read from `state.db` at the start of each tick, so a change
  made through the CLI applies from the next minute without a restart.

## §1 Ingest → `WeatherSnapshot`

### §1.1 Sources

Each source is one module in `ingest/`, exposing `fetch(now, location, cache) -> SourceReading`.
The sources are chosen in ADR 0004. A source must declare:

| attribute          | meaning                                                       |
|--------------------|---------------------------------------------------------------|
| `name`             | stable id, used in cache paths and logs (`open_meteo`, `metar`) |
| `update_interval`  | how often its data can change; the minimum refetch interval   |
| `max_age`          | after this, a cached reading is stale and unusable            |
| `kind`             | `observation`, `forecast`, or both                            |
| `attribution`      | the credit line the alert email must carry, or none           |
| `enabled`          | from config; a source needing a key or contact stays off until it has one |

### §1.2 Fields

All values are in SI-ish units fixed at ingest, with the unit in the field name. Every field is optional:
a source that doesn't provide it leaves it `None`.

| field                 | unit   | notes                                    |
|-----------------------|--------|------------------------------------------|
| `temp_c`              | °C     | 2 m air temperature                       |
| `dew_point_c`         | °C     |                                           |
| `rel_humidity_pct`    | %      |                                           |
| `visibility_m`        | m      | observed or forecast                      |
| `wind_ms`             | m/s    | 10 m mean wind                            |
| `cloud_total_pct`     | %      |                                           |
| `cloud_low_pct`       | %      | below ~2 km                               |
| `cloud_mid_pct`       | %      | ~2–6 km                                   |
| `cloud_high_pct`      | %      | above ~6 km                               |
| `cloud_base_m`        | m      | lowest ceiling, if reported               |
| `precip_mm`           | mm     | in the hour ending at `valid_at`          |
| `pressure_hpa`        | hPa    | mean sea level                            |
| `aerosol_optical_depth` | –    | whole column at 550 nm; air clarity, haze |
| `dust_ug_m3`, `pm2_5_ug_m3` | μg/m³ | near-surface dust and fine particles  |
| `weather_code`        | –      | WMO code, if provided (fog = 45, 48)      |
| `wind_gust_ms`        | m/s    |                                           |
| `cape_j_kg`           | J/kg   | convective energy: storm light            |
| `freezing_level_m`    | m      |                                           |
| `direct_radiation_w_m2`, `diffuse_radiation_w_m2` | W/m² | direct and diffuse sunlight |
| `sunshine_s`          | s      | sunshine within the step                  |
| `levels`              | –      | per pressure level: `hpa`, `cloud_pct`, `rel_humidity_pct` |

`precip_mm` and `sunshine_s` cover the step ending at `valid_at`. Each point has `step_minutes` (60 or 15).

A **`WeatherPoint`** is those fields plus `valid_at` (UTC), `source`, `model` (for multi-model sources),
`is_forecast`, and the grid cell the source answered for (`grid_lat`, `grid_lon`, `grid_elevation_m`).

**Cloud layers are not the same quantity in every source** (spike 01): Open-Meteo puts low below 3 km and
high above 8 km; MET Norway puts low below 2 km and high above 5 km; METAR gives actual cloud bases.
So a source's cloud layers stay in its own points. They are merged into `current` only between sources
that define them the same way. Every other field is merged per field, as below. Units are converted at
ingest, following the source: METAR visibility comes in statute miles as text (`"6+"`), its cloud bases in
feet, and 7Timer gives codes.

### §1.3 Snapshot

Built by `ingest/snapshot.py`: `ingest()` fetches, and the pure `build_snapshot()` merges.
`WeatherSnapshot` (`contracts/snapshot.py`) holds:
- `taken_at`: the tick's `now`.
- `location`.
- `readings`: every source's and model's own `SourceReading`, kept side by side, stale ones included, so
  detectors can use how much they agree as evidence.
- `current`: one merged `WeatherPoint` for `now`, with `current_sources` recording, per field, the
  source, model and `valid_at` it came from.
- `cloud_layer_bounds_m`: the layer scheme of `current`'s cloud layers.
- `history`: merged hourly points for the 24 whole hours ending with the current one, oldest first. Fog
  needs to know about recent rain and how the night cooled.
- `forecast`: merged hourly points for the 24 hours after that.
- `horizon`: forecast points at sample positions toward the sunrise and sunset azimuths (§2.3), keyed by
  distance in km. Empty until horizon sampling is built.
- `stale_sources`: sources whose newest reading is older than their `max_age`. They are kept in
  `readings` but never merged.
- `failed_sources`: the fetches that failed this tick, whether or not a cached reading replaced them.

**Merging.** For a target time, each fresh reading offers its points nearest that time, within half
their step: for `current`, the 15-min point and then the hourly one (their variables differ); for
`history` and `forecast`, the hourly one only. Readings are ranked: observations first, then by most
recent fetch, with ties kept in config order. Each field takes the first non-empty value in that order.
Cloud layers come only from readings that share the layer scheme of the best-ranked reading that has any.

### §1.4 Invariants

- A source is fetched only when its cached reading is older than `update_interval`. Otherwise the cache
  is used.
- Every successful raw response is cached under
  `data/raw/<source>/<weather key>/<variant>/<UTC date>/<UTC time>.json.gz` (§1.5) before it is parsed.
  `variant` separates readings fetched apart, such as Open-Meteo's models (`common/raw_cache.py`). Parsing reads from the cache, so any tick can be replayed (§6).
- A failed fetch raises inside the source. `ingest` catches that source's error, logs a WARNING, and
  goes on with the other sources and any still-fresh cached reading. A failure is never written to the
  cache.
- If every source fails and nothing fresh is cached, `ingest` raises and that location is skipped for
  this tick.
- Each source has a rate limit, and requests in a day never exceed it.

### §1.5 Sharing weather between locations

- Each location has a **weather key**: its coordinates rounded to 0.01° (about 1 km). Locations with the
  same key share the same fetches and cache entries. Weather models are coarser than 1 km anyway.
- `sky` always uses a location's exact coordinates, since sun times change measurably over a few
  kilometres.
- Several weather keys may be batched into one request where a source supports it. The rate limit is
  per source, across all locations. When adding a location would exceed it, adding fails with a
  clear error, rather than the fetch slowing down for everyone.

## §2 Sky → `SkyContext`

Pure computation from `now` and the location. No network. Built on `astral` (ADR 0001): `astral.sun`
for sun elevation, azimuth, rise and set, golden hour and blue hour; `astral.moon` for moonrise, moonset
and phase.

### §2.1 Definitions (by solar elevation `h`)

| period                 | elevation                 |
|------------------------|---------------------------|
| golden hour            | −4° ≤ h ≤ +6°             |
| blue hour              | −6° ≤ h < −4°             |
| civil twilight         | −6° ≤ h < 0°              |
| astronomical night     | h < −18°                  |

These are astral's own fixed angles. Any other angle a detector needs, such as −18° for astronomical
night, uses `astral.sun.time_at_elevation` or `dawn`/`dusk` with a custom depression. Sunrise and sunset
are astral's, with the observer's `elevation_m` passed to `Observer`.

- Astral raises `ValueError` when an event doesn't happen that day (polar day or night). `sky` catches
  exactly that error around each event and sets the field to `None`.
- Moon illumination isn't in astral. It is computed from the phase:
  `illumination = (1 − cos(2π · phase / 29.53)) / 2`.

### §2.2 Content

`SkyContext` holds:
- `sun_elevation_deg` and `sun_azimuth_deg` at `now`.
- For today and tomorrow (local dates): `sunrise`, `sunset`, and the morning and evening golden-hour
  and blue-hour windows, each a `TimeWindow(start, end)`.
- `moon_elevation_deg`, `moon_illumination` (0–1), `moonrise` and `moonset`.
- `next_event`: the next of sunrise or sunset after `now`.

Any of these may be `None` where it doesn't occur (polar day or night).

### §2.3 Horizon sampling

The sunset colour detector needs the sky *toward* the sun, not overhead. `sky` exposes
`horizon_points(location, azimuth_deg, distances_km=(50, 100, 200))`, which gives the points `ingest`
queries for `WeatherSnapshot.horizon`. Since `ingest` runs before `sky`, `ingest` calls this helper,
which lives in `common/geo.py`. The rule that stages never import each other stays intact.

## §3 Detect → `list[Opportunity]`

### §3.1 Contract

Every detector is a module in `detect/` with:

```python
NAME: str
def evaluate(snapshot: WeatherSnapshot, sky: SkyContext, cfg: DetectorConfig) -> Opportunity | None
```

- It is pure: no I/O and no clock.
- It returns `None` when conditions don't apply, or when a field it needs is missing (logged at DEBUG,
  naming the field). Missing data never counts as a bad value or a good one.
- It may look ahead in `snapshot.forecast` to predict an opportunity before it happens.

`Opportunity`:

| field          | type             | meaning                                                    |
|----------------|------------------|------------------------------------------------------------|
| `detector`     | `str`            | `NAME`                                                     |
| `window`       | `TimeWindow`     | when to be shooting                                        |
| `score`        | `float` 0–1      | how good; see §3.2                                         |
| `confidence`   | `Literal["observed", "forecast"]` | happening now, or predicted              |
| `reason`       | `str`            | one human sentence, the main factors with their values     |
| `evidence`     | `list[Evidence]` | each `Evidence(field, value, threshold, passed)`           |

### §3.2 Scoring

- Each detector has **hard gates**. If any gate fails, it returns `None`.
- Past the gates, each **soft factor** maps to 0–1 with a linear ramp between a `poor` and an `ideal`
  value from config. The score is a weighted mean of the soft factors.
- For a forecast opportunity, the score is multiplied by `forecast_discount` (default 0.8) per 6 h of
  lead time.

### §3.3 Initial detectors

**`sunset_color`** (and `sunrise_color`, the same logic for mornings)
- Window: golden hour plus blue hour around the event.
- Gates: the event is within 6 h; low cloud toward the sun (`horizon` at 50–200 km) < 60 %, otherwise the
  sun is blocked; no precipitation at the location during the window.
- Soft factors: mid and high cloud overhead of 20–70 % (canvas for colour; ideal about 40 %); low cloud
  overhead < 30 %; a clearing toward the horizon; a recent passing shower (clean air, broken cloud).
- Rationale: colour needs clouds high enough to be lit from below after the ground is in shadow, and a
  gap on the horizon to let the light through.

**`fog`**
- Window: from the first point where conditions are met until 2 h after sunrise, capped at 8 h.
- Observed gate: `visibility_m` < 1000 or `weather_code` in {45, 48}.
- Forecast gates: dew point depression (`temp_c − dew_point_c`) ≤ 1.0 °C or `rel_humidity_pct` ≥ 97;
  `wind_ms` ≤ 3.
- Soft factors: a clear night beforehand (`cloud_total_pct` < 30 % for ≥ 3 h, which allows radiative
  cooling); rain in the last 24 h; wind ≤ 1.5 m/s; overlap with golden hour (fog lit by low sun scores
  highest).
- Mist (1–5 km visibility) is reported as the same detector with a lower score, not a separate one.

**`clear_distance`** (long views, mountains, skylines)
- Window: the daylight hours that pass the gates.
- Gates: `visibility_m` ≥ 30 000; `rel_humidity_pct` ≤ 60; `cloud_low_pct` ≤ 20.
- Soft factors: visibility up to 50 km or more; humidity down to 35 % or less; low aerosol optical depth;
  rising pressure in the last 12 h (post-frontal air).

**`blue_hour`**
- Window: the blue-hour window.
- Gates: `cloud_total_pct` ≤ 40 or `cloud_low_pct` ≤ 20; no precipitation.
- Soft factors: clear air; low wind (still water reflections); moon above the horizon.

Later candidates (roadmap): `night_sky` (astronomical night, < 10 % cloud, moon down or illumination
< 0.25), `wet_streets` (street photography: reflections after rain, at dusk or night), `storm_light`,
`rainbow` (sun < 42°, rain toward the antisolar point, sun behind), `frost`, `snow`.

### §3.4 Photography profiles

A **profile** describes one kind of photography (street, landscape, astrophotography, wildlife, and so
on) by the detectors it cares about:

```yaml
# config/profiles.yaml
landscape:
  title: Landscape
  detectors:
    sunset_color: {weight: 1.0}
    fog: {weight: 1.0, min_score: 0.5}
    clear_distance: {weight: 0.8}
```

- A profile chooses detectors and may override a detector's `min_score` (and later its thresholds). It
  never adds detection logic: a new condition means a new detector.
- Profiles are data, not code. Each will be specified later (roadmap, Phase 6), including the camera
  setup each one needs. Until then a single `general` profile follows every v1 detector.
- Where several of a user's profiles at one location want the same opportunity, it is sent once,
  naming the profiles.

## §4 Notify → `list[Alert]`

### §4.1 Decision

Notify runs once per subscription (§8): one user and one location. An `Opportunity` becomes an
`Alert` for that user only if all of these hold:
1. One of the subscription's profiles includes the detector.
2. `score ≥ min_score`. The profile's override applies, then the detector's default (0.6).
3. It isn't a duplicate: the **dedupe key** is `(user, location, detector, local date of window.start,
   morning|evening|day|night)`. An alert with this key has already been sent unless the new score is at
   least `upgrade_delta` (default 0.2) higher. An upgrade sends again, marked "update".
4. The detector's cooldown for this user and location has passed (default 6 h). Upgrades are exempt.
5. Quiet hours allow it (§4.5).
6. The user's daily cap has not been reached (default 6 alerts a day).
7. `window.end > now`: never alert for something already over.

### §4.2 Lead time

- Forecast opportunities are sent when the window starts within `lead_time` (default 2 h; for fog,
  whenever the evening before decides it).
- Observed opportunities are sent at once, if they pass §4.1.

### §4.3 Message

- Subject: `[golden_blue] <Location> · <Detector title> <score as stars> <local start time>`, e.g.
  `[golden_blue] Home · Fog ★★★★ 06:10`.
- Body: the `reason`, the window in the location's local time, the profiles that asked for it, the
  evidence table, sunrise and sunset, the sources with their age, and a last line with the
  `attribution` of every source used (ADR 0004).
- Plain text first. HTML is optional.

### §4.4 Channels and state

- A channel implements `send(alert) -> None` and raises on failure. Email (SMTP, credentials from `.env`)
  is the first channel. A `FakeNotifier` collects alerts in tests, and `--dry-run` prints them.
- `data/state.db` (SQLite) stores every sent alert: dedupe key, user, location, detector, score, window,
  sent time, channel, and alerts held back by quiet hours.
- An alert is recorded only after `send` succeeds. A failed send is logged as an ERROR and retried on
  the next tick. Delivery is at least once: a crash between send and record can cause one duplicate,
  and that is accepted.

### §4.5 Quiet hours

A feature each user turns on or off.
- `quiet_hours.enabled` is off by default. When it's off, alerts are sent at any hour.
- When it's on, no alert is sent between `start` and `end` (default 23:00–07:00) in the **location's**
  local time. An alert held back is not dropped: it is sent at `end` if its window hasn't finished by then.
- `quiet_hours.except_detectors` lists the detectors that may still get through, for example `[fog]` for
  someone who wants to be woken for fog.

## §5 Stage boundaries

- The models that cross a stage boundary (`WeatherSnapshot`, `SkyContext`, `Opportunity`, `Alert` and
  what they contain) live in `contracts/`, as pydantic models with real field types.
- A stage imports only `common/` and `contracts/`, never another stage.
- Only `ingest` touches the network for weather. Only `notify` sends messages and writes alert records.
  Only `accounts` reads and writes users, locations and subscriptions.
- The engine (`ingest`, `sky`, `detect`) imports nothing from `accounts`, `notify` or `service`. Given a
  `Location`, a `now` and a cache directory, it runs anywhere Python runs. That is what lets a future
  app run the calculation locally (ADR 0003).

## §6 Testing and replay

- `golden-blue replay <timestamp>` rebuilds a tick from `data/raw/` with `now` set to that timestamp.
  Notify always runs dry during a replay.
- Acceptance tests replay recorded situations from `tests/fixtures/` and check the opportunities and
  alerts. Every detector needs at least one recorded real positive case and one real negative case.
- Fixtures are real cached responses copied from `data/raw/`, never hand-written.
- No test uses the network, SMTP or the real clock.

## §7 Configuration

- `config/detectors.yaml`: the defaults for each detector: `enabled`, `min_score`, `cooldown_h`,
  `lead_time_h`, the gate thresholds and the soft factors (`poor`, `ideal`, `weight`).
- `config/profiles.yaml`: the photography profiles (§3.4).
- `config/sources.yaml`: per source: `enabled`, how often to fetch, the maximum age, which models.
- `config/notify.yaml`: service-wide defaults: daily cap, `upgrade_delta`, the default quiet-hours
  range, the SMTP sender.
- `.env`: secrets only (SMTP host, user and password, API keys). Recipients are users' data (§8), not
  config.
- Users, locations and subscriptions are data in `state.db`, managed through the CLI, never YAML.
- All config is validated into pydantic `Settings` at startup. Invalid config stops the service with a
  clear error. It never falls back to defaults silently.

## §8 Users, locations and subscriptions

Owned by `accounts/` and stored in `data/state.db`. The engine sees only `Location`.

| model          | fields |
|----------------|--------|
| `Location`     | `id`, `name`, `lat`, `lon`, `elevation_m`, `timezone` (IANA) and the derived `weather_key` (§1.5) |
| `User`         | `id`, `name`, `channels` (for v1 one `email`), `quiet_hours` (§4.5), `daily_cap`, `active` |
| `Subscription` | `user_id`, `location_id`, `profiles` (names from `profiles.yaml`), `active` |

- A user can track many locations, and a location can be tracked by many users. The service tracks a
  location while at least one active subscription points to it.
- `lat` must be within [−90, 90], `lon` within [−180, 180], and `timezone` a valid IANA name. Anything
  else is rejected when it's added, never at tick time.
- Removing a location or a user deactivates it: alert history stays, for dedupe and for the report.
- CLI (v1): `golden-blue user add|list|edit|disable`, `golden-blue location add|list|remove`,
  `golden-blue subscribe <user> <location> --profiles landscape,astro`.
- Only the operator of this machine manages users in v1. Self-service sign-up, and the app that would
  provide it, is later work (roadmap, Phase 7).
