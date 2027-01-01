# golden_blue

Prediction-based photography preparation: it watches the weather at every location its users track,
and alerts each user when conditions look right for the kinds of photography they follow, such as a
colourful sunset, fog, blue hour, clear dark skies or wet streets at dusk. Everything is calculated
locally: today on a Raspberry Pi, and later possibly inside a desktop or phone app.

**Status: Phase 1 in progress.** The skeleton runs (settings, logging, config, a dry-run `tick`). The
first weather sources, the Open-Meteo forecast and air quality, are merged into a snapshot by `tick`. See `docs/ROADMAP.md` for what comes
next.

## Documentation

| file | what it's for |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | how code is written, tested and organised here |
| [`docs/SPEC.md`](docs/SPEC.md) | what each stage must do: the tick, ingest, sky, detect, notify |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | the build order, candidate data sources, open questions |
| [`docs/adr/`](docs/adr/README.md) | records of decisions that took investigation |
| [`docs/sources/`](docs/sources/) | each weather source's terms, which the code must follow |

## How it works

A long-running loop ticks every minute. For each tracked location it **ingests** the weather (cached,
fetched only as often as each source updates, and shared between nearby locations), computes the
**sky** with astral (sun and moon, golden and blue hours) and runs the **detectors**. Then, for each
user tracking that location, **notify** keeps what their photography profiles care about and emails it
if it scores high enough, hasn't been sent already, and isn't held back by quiet hours. Quiet hours are
optional per user. The details are in `docs/SPEC.md`.

- **Detector**: one weather condition worth shooting (fog, sunset colour, …).
- **Profile**: one kind of photography (street, landscape, astrophotography, …), as a selection of
  detectors. Profiles will be specified later; for now a single `general` profile follows every
  detector.
- **User, location, subscription**: who gets alerts, for which places, for which profiles.

## Detectors

Planned for v1 (spec §3.3). None is implemented yet. More will come with the profiles (roadmap, Phase 6).

- `sunset_color` / `sunrise_color`: mid and high clouds to catch the colour, a clear horizon toward the
  sun.
- `fog`: near-saturated air, light wind, a clear night, recent rain.
- `clear_distance`: very long visibility, dry air.
- `blue_hour`: a clear or lightly clouded sky in the blue-hour window.

## Environment on the Raspberry Pi

This runs on a Raspberry Pi 5 whose SD card is nearly full. The virtual environment, the data and the
logs live on the external drive and are symlinked into the project:

```
.venv -> /media/dahrs/My_passport/golden_blue-venv
data  -> /media/dahrs/My_passport/golden_blue-data
logs  -> /media/dahrs/My_passport/golden_blue-logs
```

```
.cache -> /media/dahrs/My_passport/golden_blue-cache   # ruff, mypy, pytest caches
```

The drive must be mounted for anything to run: `uv run` failing outright usually means it isn't.

## Setup

```bash
# once per clone, after creating the four symlinks above
uv sync                       # installs from uv.lock into .venv (about 125 MB)
uv run pre-commit install     # ruff, mypy, pytest and file checks on every commit
cp .env.example .env          # then fill in; .env is never committed
```

## Commands

```bash
uv run golden-blue tick --lat 48.8566 --lon 2.3522 --timezone Europe/Paris --name Paris
```

`tick` runs one dry-run tick for one location. It fetches the weather sources (Open-Meteo forecast and air
quality, cached under `data/raw/`), merges them into a snapshot, prints a summary, and logs to
`logs/golden_blue.log`. The detectors and alerts arrive in later phases.
`--now 2026-12-27T21:40:00+00:00` replays the tick as if at that time, from the cache only, with no
network.

## Checks

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
uv run pre-commit run --all-files   # everything CI runs, plus file checks
```

## Layout

```
src/golden_blue/   common/ (settings, logging, http, raw cache), contracts/ (Location, TimeWindow, weather),
                   ingest/ (open_meteo, open_meteo_air, open_meteo_base), cli/
config/            detectors.yaml, profiles.yaml, notify.yaml, sources.yaml
tests/unit/        mirrors src/golden_blue/
tests/fixtures/    recorded real responses for tests
```

## License

GPL-3.0, see `LICENSE`.
