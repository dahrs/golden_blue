# golden_blue

Watches the weather at every location its users have asked it to track, and alerts each user (email
first) when conditions look right for the kinds of photography they follow, from street photography to
nature photography to astrophotography. Each weather condition worth shooting is a **detector**, such as
a colourful sunset, fog, blue hour or clear dark skies. A **photography profile** groups the detectors
that matter to one kind of photography. Profiles will be specified later.

The calculation is meant to run locally: today as a service on this Pi, later possibly inside a desktop
or phone app, where the users, locations and email would come from whoever uses the app. So the engine
(ingest, sky and detect) knows nothing about users and nothing about where it is running.

This file says *how* to work here. Two more documents go with it, and each has one job:
- `docs/SPEC.md`: *what* each stage must do (its inputs, outputs and invariants), cited as "spec §n".
  If the code and the spec disagree, either the code has a bug or the spec gets a deliberate
  amendment. Neither drifts silently.
- `docs/ROADMAP.md`: *what gets built, in what order*: the data sources chosen, the detectors planned,
  the open questions.

Decisions that took real investigation are recorded in `docs/adr/` (format in its README).

## Pipeline

Every minute, a tick runs four stages for each tracked location. A stage reads only the previous
stage's output model.

1. **ingest**: fetch current observations and short-range forecasts (cloud cover by layer, humidity,
   dew point, visibility, wind, precipitation, pressure) → `WeatherSnapshot`.
2. **sky**: compute the sun and moon position, sunrise and sunset, and the golden-hour and blue-hour
   windows for the location and time. This stage is pure computation with no network → `SkyContext`.
3. **detect**: each detector scores the snapshot and sky context → `Opportunity | None`, holding a
   score from 0 to 1, the time window and a one-line reason ("fog likely: T-Td 0.4 °C, wind 1 m/s,
   clear sky after rain").
4. **notify**: the only stage that knows about users. For each user tracking that location, it keeps
   the opportunities their profiles care about, decides which are worth sending (above the threshold,
   not already sent, outside the cooldown, and outside the user's quiet hours if they have turned them
   on), sends them, and records what was sent.

Rules that are easy to break:
- **Domain code never reads the clock.** Pass `now: datetime` in. That is what makes detectors
  testable against a recorded morning.
- **All datetimes are timezone-aware and stored in UTC.** Convert to local time only for display.
- **Missing data is not a bad value.** If a field a detector needs is missing, the detector returns
  `None` and logs why at DEBUG. It never treats the gap as 0 % humidity or zero visibility.
- **Don't poll faster than the source updates.** "Minute by minute" means the loop runs every minute,
  but each source is fetched only when its data can have changed (METAR about every 30–60 min,
  Open-Meteo every 15 min). Respect each API's rate limits and cache every response under
  `data/raw/`. Never cache a failed fetch as an empty result.
- **Weather is fetched once per place, not once per user.** Users at the same spot share one cached
  fetch (spec §1.5).
- **The engine has no users in it.** `ingest`, `sky` and `detect` never import `accounts/` or `notify/`,
  and never touch the service's database. That keeps them usable inside an app later.
- **No spam.** Each detector has a cooldown per user, and the same window is never sent to a user twice.
  Sent alerts are remembered in `data/state.db`, so a restart doesn't send them again.
- Default thresholds live in `config/detectors.yaml`, not in code, so tuning one needs no code change.
- **Every source's terms are binding.** `docs/sources/<source>.md` lists them. The function that sends
  a source's requests has a docstring that points to that file and repeats its rules. For MET Norway this
  is mandatory: its terms make whoever writes the code, AI included, responsible for compliance
  (`docs/sources/met_norway.md`).

## Running the checks

```bash
uv sync
uv run ruff check --fix . && uv run ruff format .
uv run mypy
uv run pytest -q
uv run pre-commit install           # once per clone
uv run pre-commit run --all-files   # everything CI runs
```

`ruff`, `mypy --strict` and `pytest` run in pre-commit and in CI (`.github/workflows/lint-and-test.yml`).
A change that fails any of them doesn't merge.

## Environment & dependencies

- Python 3.13, managed with `uv`. Every dependency is declared in `pyproject.toml` and pinned in
  `uv.lock`, which is committed. Use `uv add` / `uv remove`, never a bare `pip install`.
- Before adding a dependency, check that it has an aarch64 wheel and how big it is, then ask.
  This project has no need for ML frameworks. Prefer small libraries (`httpx`, `pydantic`, `astral`).
- `.venv`, `data/`, `logs/` and `.cache/` are symlinks to
  `/media/dahrs/My_passport/golden_blue-{venv,data,logs,cache}`. The tool caches are pointed at
  `.cache/` in `pyproject.toml`. Any new path that takes real space gets the same treatment. Since `data/`
  is gitignored, anything tests need lives in `tests/fixtures/`.
- Secrets (SMTP credentials, API keys) go in `.env`, which is never committed. `.env.example` lists
  every variable with a placeholder value.

## Running it

`golden-blue run` is a long-running loop: one tick at the start of every minute (spec §0.2). It will
run as a systemd user service (`golden-blue.service`) from this folder. Like contxt, it runs
whatever code is on disk, so don't leave half-finished changes here while it's enabled. After a change,
restart it and check `logs/golden_blue.log`.

`uv run golden-blue tick --dry-run` runs one tick and prints the alerts instead of sending them. Dry
run is the default everywhere except the service.

## Code

- Type every signature and class attribute. `mypy --strict` enforces this. Start every module with
  `from __future__ import annotations`. Line length is 120.
- Generics are always parametrized. A third-party package without stubs gets exactly one
  `ignore_missing_imports` entry in `pyproject.toml`, never a `# type: ignore` at the call site.
- Use a `pydantic.BaseModel` for settings, for every stage's output (in `contracts/`) and for every
  API response once it's parsed. Fields get real types, not `dict` blobs.
- Units go in field names (`visibility_m`, `temp_c`, `wind_ms`, `cloud_low_pct`). Convert once, at
  ingest.

### Error handling and logging

- Only a boundary catches broad exceptions: the CLI `main()` and the service loop. It logs the full
  traceback (`log.exception`) and carries on to the next tick. A failed tick must never kill the
  service.
- Domain code lets exceptions propagate. A specific exception may be caught only for a documented
  fallback, such as one source being down while another is still used, and that fallback is logged.
  Never write `except Exception: pass`.
- Every module uses `log = logging.getLogger(__name__)`. Only the boundary configures logging, which
  writes to `logs/golden_blue.log` (rotating).
- INFO is for milestones only: one line per tick (`tick locations=3 fetched=1 opportunities=2 sent=1`). Per-field
  and per-detector detail goes at DEBUG. WARNING means a source failed or data is stale. ERROR means
  the tick failed.

### Naming

- Functions are `snake_case` and start with a verb (`fetch_metar`, `compute_blue_hour`). A leading
  underscore means the function is private to its module.
- Classes are `PascalCase` nouns. Constants are `UPPER_SNAKE_CASE`.
- Detectors are named for the photo, not the weather: `sunset_color`, `fog`, `blue_hour`,
  `clear_distance`.

## Tests

- `tests/unit/<package>/test_<module>.py` mirrors `src/golden_blue/` one-to-one. Name each test
  `test_<function>_<scenario>`, e.g. `test_fog_detects_radiation_fog_after_clear_night`.
- `tests/acceptance/`: whole ticks replayed against recorded snapshots, with the expected alerts.
- Every detector has at least one positive case and one negative case, each built from a real recorded
  situation (`tests/fixtures/<source>/<date>_<what>.json`, committed, copied from `data/raw/`). Record a fixture once from the live API;
  never hand-write one.
- No test makes a network call or sends an email. Tests use recorded fixtures, a fake notifier and an
  injected `now`.

## Project layout

```
src/golden_blue/
  common/      config (Settings), logging, http client, raw cache, errors, units
  contracts/   the stage output models: SourceReading and WeatherPoint, then WeatherSnapshot, SkyContext,
               Opportunity, Alert
  ingest/      one module per data source
  sky/         sun and moon positions, golden-hour and blue-hour windows (wraps astral)
  detect/      one module per detector, plus registry.py
  accounts/    users, locations, subscriptions, preferences; stored in state.db
  notify/      email (SMTP) first, other channels later; dedupe, cooldown, quiet hours
  service/     the minute loop: runs a tick for every tracked location
  cli/         run, tick, user / location / subscribe commands, replay
config/        detectors.yaml (default thresholds), profiles.yaml (photography profiles),
               sources.yaml (fetch intervals, models), notify.yaml
tests/unit/, tests/acceptance/
tests/fixtures/ recorded real responses for tests (committed)
data/          raw/ (cached responses), state.db (symlinked, gitignored)
logs/, .cache/ log files; ruff, mypy and pytest caches (symlinked, gitignored)
spikes/        experiments, never imported by src/
```

- A stage imports only `common/` and `contracts/`, never another stage's package. `ingest`, `sky` and
  `detect` never import `accounts/`, `notify/` or `service/`.
- A new detector means: a module in `detect/`, an entry in `registry.py` and in
  `config/detectors.yaml`, positive and negative tests, and a line in the README's list of detectors.
- Changing the structure, the tooling or the setup steps means updating `README.md` in the same change.

## Comments & docs

- Comments explain *why*, especially the meteorology behind a threshold ("T-Td < 1 °C: air near
  saturation, fog can form"). Cite a source for any threshold that isn't obvious.
- A decision that took real investigation, such as choosing a data source or rejecting an approach,
  gets a short ADR in `docs/adr/NNNN-title.md`.
