# golden_blue

Prediction-based photography preparation: it watches the weather for one location and sends an alert
when conditions look right for a particular kind of photography, such as a colourful sunset, fog, blue
hour or very clear air with long views.

**Status: design only.** The documents are written; no code yet. See `docs/ROADMAP.md` for what comes
next.

## Documentation

| file | what it's for |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | how code is written, tested and organised here |
| [`docs/SPEC.md`](docs/SPEC.md) | what each stage must do: the tick, ingest, sky, detect, notify |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | the build order, candidate data sources, open questions |
| [`docs/adr/`](docs/adr/README.md) | records of decisions that took investigation |

## How it works

Every minute a tick runs four stages: **ingest** the weather (cached, fetched only as often as each
source updates), compute the **sky** (sun and moon, golden and blue hours), run the **detectors**, and
**notify** by email when a detector scores high enough and the alert hasn't been sent already. The
details are in `docs/SPEC.md`.

## Detectors

Planned for v1 (spec §3.3). None is implemented yet.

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

The drive must be mounted for anything to run. Setup and service commands will be added here in
Phase 0 and Phase 5 of the roadmap.

## License

GPL-3.0, see `LICENSE`.
