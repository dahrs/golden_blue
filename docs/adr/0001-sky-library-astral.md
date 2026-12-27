# 0001 Use astral for sun and moon calculations

- Status: accepted
- Date: 2026-12-26

## Context

The `sky` stage (spec §2) needs sun elevation and azimuth, sunrise and sunset, golden-hour and blue-hour
windows, times at arbitrary solar elevations (−18° for astronomical night), and moonrise, moonset and
phase. It runs every minute for every location, on a Raspberry Pi, and may later run inside an app.

## Options

- **astral 3.2** (PyPI, November 2022). It is pure Python (a `py3-none-any` wheel), has no dependencies,
  and uses stdlib `zoneinfo`.
  - `astral.sun`: `elevation`, `azimuth`, `sunrise` and `sunset`; `dawn` and `dusk` with a custom
    `depression`; `time_at_elevation`; `golden_hour` (−4° to +6°) and `blue_hour` (−6° to −4°).
  - `Observer(latitude, longitude, elevation)` takes the observer's height.
  - `astral.moon`: `moonrise`, `moonset` and `phase` (0–27.99 days).
  - Polar day and night raise `ValueError`.
- **skyfield**: precise to arcseconds, but needs numpy and an ephemeris file (≈17 MB for de421). That
  precision is far more than photo planning needs.
- **Our own formulas** (NOAA solar position): nothing to install, but it is code to write and test
  for no gain over astral.

## Decision

astral. It covers everything spec §2 needs. Its golden-hour and blue-hour angles are the ones the spec
already uses, and it adds nothing to install beyond itself.

## Consequences

- Golden-hour and blue-hour angles are fixed in astral. Other windows use `time_at_elevation`.
- Moon illumination is not provided. It is computed from the phase (spec §2.1).
- Moon elevation and azimuth were not confirmed from the docs read for this ADR. Check them in Phase 2.
  If they are missing, compute them from astral's own moon position code or a small formula. Only
  consider skyfield if neither works.
- Revisit if the last release (2022) starts to break on new Python versions.
