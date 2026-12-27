# 0003 Many users and locations, with an engine that runs locally

- Status: accepted
- Date: 2026-12-26

## Context

The first design tracked one fixed location for one person. The user wants:
- any number of locations, each tracked because a user asked for it;
- per-user email, quiet hours and the kinds of photography they follow;
- possibly a desktop or phone app later, where the user, location and email come from whoever uses the
  app, and the calculation is done locally on that device rather than on a central server.

## Decision

- Split the code into an **engine** (`ingest`, `sky`, `detect`), which takes a `Location`, a `now` and a
  cache directory and knows nothing about users, and an **accounts and delivery** layer (`accounts`,
  `notify`, `service`), which does. The engine imports nothing from the second layer (spec §5).
- Run the engine once per location per tick, and filter its output per subscription in notify (spec §0.1).
- Locations within about 1 km share weather fetches through a weather key (spec §1.5), so users at the
  same spot cost one fetch.
- Detectors stay weather conditions. **Photography profiles** (street, landscape, astrophotography and
  others), each a selection of detectors, are data in `config/profiles.yaml`. Their content is to be
  specified later (spec §3.4).
- In v1, users and locations are managed by the machine's operator through the CLI and stored in
  `state.db`.

## Consequences

- The Pi service is one host for the engine, and an app could be another. How an app would run the
  engine is not decided yet (roadmap, Q7): embedded Python (BeeWare, Chaquopy) or a port of the engine
  to the app's language. Both stay possible as long as the engine stays pure and its contracts are
  plain pydantic models that serialise to JSON.
- Free API rate limits now scale with the number of distinct weather keys. Adding a location can be
  refused (spec §1.5).
- Each user's email address and locations are personal data. They stay in `state.db` (gitignored,
  under `data/`), never in config, logs at INFO or above, or fixtures.
