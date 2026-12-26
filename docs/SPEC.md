# golden_blue specification

What each stage must do: its inputs, outputs and invariants. Code cites sections as "spec §n". *How* the
code is written is in `CLAUDE.md`; *what gets built when* is in `docs/ROADMAP.md`.

Every threshold below is a starting value, to be tuned against recorded cases. Thresholds live in
`config/detectors.yaml` (§7). When a value here and the config disagree, the config wins and this file is
updated.

## §0 The tick

The service runs one **tick** a minute. A tick is the four stages in order:

```
now ─► ingest ─► WeatherSnapshot ─► sky ─► SkyContext ─► detect ─► list[Opportunity] ─► notify ─► list[Alert]
```

- `now` is a timezone-aware UTC `datetime`, read once at the boundary and passed down. No stage reads the
  clock.
- A tick is idempotent: running it twice with the same `now` and the same cached data sends nothing new
  the second time.
- A tick that fails is logged and skipped. The next tick starts fresh. One failed source does not fail
  the tick (§1.4).
- Location: one fixed point from `config/location.yaml` (`name`, `lat`, `lon`, `elevation_m`,
  `timezone`). Multiple locations are out of scope for v1.

## §1 Ingest → `WeatherSnapshot`

### §1.1 Sources

Each source is one module in `ingest/`, exposing `fetch(now, location, cache) -> SourceReading`.
Source choice is a roadmap decision. A source must declare:

| attribute          | meaning                                                       |
|--------------------|---------------------------------------------------------------|
| `name`             | stable id, used in cache paths and logs (`open_meteo`, `metar`) |
| `update_interval`  | how often its data can change; the minimum refetch interval   |
| `max_age`          | after this, a cached reading is stale and unusable            |
| `kind`             | `observation`, `forecast`, or both                            |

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
| `aerosol_optical_depth` | –    | optional; air clarity                     |
| `weather_code`        | –      | WMO code, if provided (fog = 45, 48)      |

A **`WeatherPoint`** is those fields plus `valid_at` (UTC), `source` and `is_forecast`.

### §1.3 Snapshot

`WeatherSnapshot` holds:
- `taken_at`: the tick's `now`.
- `location`.
- `current`: the best `WeatherPoint` for `now`. A fresh observation is preferred; failing that, the
  forecast point nearest `now`. Fields are merged per field from the freshest source that has them, and
  each field records which source it came from.
- `history`: points for the last 24 h, oldest first. Fog needs to know about recent rain and how the
  night cooled.
- `forecast`: hourly (or finer) points for the next 24 h.
- `horizon`: forecast points at sample positions toward the sunrise and sunset azimuths (§2.3), keyed by
  distance in km. Empty if the source can't do it.
- `stale_sources`: names of sources whose last reading is older than their `max_age`.

### §1.4 Invariants

- A source is fetched only when its cached reading is older than `update_interval`. Otherwise the cache
  is used.
- Every successful raw response is cached under `data/raw/<source>/<UTC date>/<UTC time>.json` before
  it is parsed. Parsing reads from the cache, so any tick can be replayed (§6).
- A failed fetch raises inside the source. `ingest` catches that source's error, logs a WARNING, and
  goes on with the other sources and any still-fresh cached reading. A failure is never written to the
  cache.
- If every source fails and nothing fresh is cached, `ingest` raises and the tick is skipped.
- Each source has a rate limit, and requests in a day never exceed it.

## §2 Sky → `SkyContext`

Pure computation from `now` and the location. No network.

### §2.1 Definitions (by solar elevation `h`)

| period                 | elevation                 |
|------------------------|---------------------------|
| golden hour            | −4° ≤ h ≤ +6°             |
| blue hour              | −6° ≤ h < −4°             |
| civil twilight         | −6° ≤ h < 0°              |
| astronomical night     | h < −18°                  |

Sunrise and sunset use the standard −0.833° (refraction plus the solar radius), corrected for
`elevation_m`.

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
< 0.25), `storm_light`, `rainbow` (sun < 42°, rain toward the antisolar point, sun behind), `frost`,
`snow`.

## §4 Notify → `list[Alert]`

### §4.1 Decision

An `Opportunity` becomes an `Alert` only if all of these hold:
1. `score ≥ cfg.min_score` for its detector (default 0.6).
2. It isn't a duplicate: the **dedupe key** is `(detector, local date of window.start, morning|evening|day|night)`.
   An alert with this key has already been sent unless the new score is at least `upgrade_delta`
   (default 0.2) higher. An upgrade sends again, marked "update".
3. The detector's cooldown since its last alert has passed (default 6 h). Upgrades are exempt.
4. The send time is outside quiet hours (default 23:00–05:00 local). Fog is the exception: it can be
   flagged `wake_me: true` in config.
5. The daily cap has not been reached (default 6 alerts a day across all detectors).
6. `window.end > now`: never alert for something already over.

### §4.2 Lead time

- Forecast opportunities are sent when the window starts within `lead_time` (default 2 h; for fog,
  whenever the evening before decides it).
- Observed opportunities are sent at once, if they pass §4.1.

### §4.3 Message

- Subject: `[golden_blue] <Detector title> <score as stars> <local start time>`, e.g.
  `[golden_blue] Fog ★★★★ 06:10`.
- Body: the `reason`, the window in local time, the evidence table, sunrise and sunset, and the sources
  with their age.
- Plain text first. HTML is optional.

### §4.4 Channels and state

- A channel implements `send(alert) -> None` and raises on failure. Email (SMTP, credentials from `.env`)
  is the first channel. A `FakeNotifier` collects alerts in tests, and `--dry-run` prints them.
- `data/state.db` (SQLite) stores every sent alert: dedupe key, detector, score, window, sent time,
  channel.
- An alert is recorded only after `send` succeeds. A failed send is logged as an ERROR and retried on
  the next tick. Delivery is at least once: a crash between send and record can cause one duplicate,
  and that is accepted.

## §5 Stage boundaries

- The models that cross a stage boundary (`WeatherSnapshot`, `SkyContext`, `Opportunity`, `Alert` and
  what they contain) live in `contracts/`, as pydantic models with real field types.
- A stage imports only `common/` and `contracts/`, never another stage.
- Only `ingest` touches the network for weather, and only `notify` sends messages or writes `state.db`.

## §6 Testing and replay

- `golden-blue replay <timestamp>` rebuilds a tick from `data/raw/` with `now` set to that timestamp.
  Notify always runs dry during a replay.
- Acceptance tests replay recorded situations from `data/fixtures/` and check the opportunities and
  alerts. Every detector needs at least one recorded real positive case and one real negative case.
- Fixtures are real cached responses copied from `data/raw/`, never hand-written.
- No test uses the network, SMTP or the real clock.

## §7 Configuration

- `config/location.yaml`: the location, as in §0.
- `config/detectors.yaml`: for each detector, `enabled`, `min_score`, `cooldown_h`, `lead_time_h`,
  `wake_me`, the gate thresholds and the soft factors (`poor`, `ideal`, `weight`).
- `config/notify.yaml`: quiet hours, daily cap, `upgrade_delta`, channels.
- `.env`: secrets only (SMTP host, user and password, the recipient, API keys).
- All config is validated into pydantic `Settings` at startup. Invalid config stops the service with a
  clear error. It never falls back to defaults silently.
