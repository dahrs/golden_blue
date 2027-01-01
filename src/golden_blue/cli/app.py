"""The `golden-blue` command. Each command is a boundary: it configures logging and logs any failure."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

import typer

from golden_blue.common.config import Settings, load_app_config
from golden_blue.common.http import make_client
from golden_blue.common.logging import configure_logging
from golden_blue.common.raw_cache import RawCache
from golden_blue.contracts import Location, WeatherSnapshot
from golden_blue.ingest.snapshot import ingest

log = logging.getLogger(__name__)

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False, add_completion=False)


@app.callback()
def _root() -> None:
    """Weather-driven alerts for photography."""


def _run_boundary(command: Callable[[Settings], None]) -> None:
    settings = Settings()
    configure_logging(settings.log_level, settings.logs_dir)
    try:
        command(settings)
    except Exception as exc:
        log.exception("command failed: %s", exc)
        raise typer.Exit(code=1) from None


def _parse_now(value: str | None) -> datetime:
    """The only place the clock is read (CLAUDE.md, "Rules that are easy to break")."""
    if value is None:
        return datetime.now(UTC)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise typer.BadParameter("--now needs a timezone, e.g. 2026-12-27T07:00:00+00:00")
    return parsed.astimezone(UTC)


@app.command()
def tick(
    lat: Annotated[float, typer.Option(help="Latitude, decimal degrees.")],
    lon: Annotated[float, typer.Option(help="Longitude, decimal degrees.")],
    timezone: Annotated[str, typer.Option(help="IANA timezone, e.g. Europe/Paris.")],
    name: Annotated[str, typer.Option(help="Label for the location.")] = "ad hoc",
    elevation_m: Annotated[float, typer.Option(help="Height above sea level, metres.")] = 0.0,
    now: Annotated[
        str | None, typer.Option(help="Replay as if at this ISO time, from the cache only. Default: the clock.")
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run/--send", help="Print alerts instead of sending.")] = True,
) -> None:
    """Run one tick for one location: ingest only so far (the later stages arrive in later phases)."""
    if not dry_run:
        raise typer.BadParameter("sending arrives in Phase 4; use --dry-run", param_hint="--send")
    moment = _parse_now(now)

    def _tick(settings: Settings) -> None:
        location = Location(name=name, lat=lat, lon=lon, elevation_m=elevation_m, timezone=timezone)
        config = load_app_config(settings.config_dir)
        with make_client() as client:
            snapshot = ingest(
                client, RawCache(settings.data_dir / "raw"), location, moment, config.sources, offline=now is not None
            )
        log.info(
            "tick location=%s weather_key=%s now=%s readings=%d stale=%d failed=%d",
            location.name,
            location.weather_key,
            moment.isoformat(),
            len(snapshot.readings),
            len(snapshot.stale_sources),
            len(snapshot.failed_sources),
        )
        typer.echo(_summary(snapshot, dry_run))

    _run_boundary(_tick)


def _fmt(value: float | None, unit: str, digits: int = 0) -> str:
    return "–" if value is None else f"{value:.{digits}f}{unit}"


def _summary(snapshot: WeatherSnapshot, dry_run: bool) -> str:
    location = snapshot.location
    local = snapshot.taken_at.astimezone(location.tzinfo)
    lines = [
        f"{'dry run · ' if dry_run else ''}{location.name} ({location.lat}, {location.lon}) "
        f"weather_key={location.weather_key} · {local:%Y-%m-%d %H:%M %Z}"
    ]
    c = snapshot.current
    if c is None:
        lines.append("  current: no reading near this time")
    else:
        lines.append(
            f"  temp {_fmt(c.temp_c, ' °C', 1)} · dew point {_fmt(c.dew_point_c, ' °C', 1)} · "
            f"RH {_fmt(c.rel_humidity_pct, ' %')} · wind {_fmt(c.wind_ms, ' m/s', 1)}"
        )
        lines.append(
            f"  cloud low/mid/high {_fmt(c.cloud_low_pct, '')}/{_fmt(c.cloud_mid_pct, '')}/"
            f"{_fmt(c.cloud_high_pct, '')} % · visibility {_fmt(c.visibility_m, ' m')} · "
            f"AOD {_fmt(c.aerosol_optical_depth, '', 2)}"
        )
    labels = sorted({f"{r.source}/{r.model}" if r.model else r.source for r in snapshot.readings})
    lines.append(f"  readings: {', '.join(labels) or 'none'}")
    if snapshot.stale_sources:
        lines.append(f"  stale: {', '.join(snapshot.stale_sources)}")
    if snapshot.failed_sources:
        lines.append(f"  failed: {', '.join(snapshot.failed_sources)}")
    lines.append(f"  history {len(snapshot.history)} h · forecast {len(snapshot.forecast)} h · no detectors yet")
    return "\n".join(lines)


def main() -> None:
    app()
