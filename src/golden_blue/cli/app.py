"""The `golden-blue` command. Each command is a boundary: it configures logging and logs any failure."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

import typer

from golden_blue.common.config import Settings, load_app_config
from golden_blue.common.logging import configure_logging
from golden_blue.contracts import Location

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
    now: Annotated[str | None, typer.Option(help="Run as if at this ISO time (replay). Default: the clock.")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run/--send", help="Print alerts instead of sending.")] = True,
) -> None:
    """Run one tick for one location. Phase 0: validates input and config; no stage runs yet."""
    if not dry_run:
        raise typer.BadParameter("sending arrives in Phase 4; use --dry-run", param_hint="--send")
    moment = _parse_now(now)

    def _tick(settings: Settings) -> None:
        location = Location(name=name, lat=lat, lon=lon, elevation_m=elevation_m, timezone=timezone)
        config = load_app_config(settings.config_dir)
        log.info(
            "tick location=%s weather_key=%s now=%s detectors=%d profiles=%d stages=0",
            location.name,
            location.weather_key,
            moment.isoformat(),
            len(config.detectors),
            len(config.profiles),
        )
        typer.echo(
            f"dry run · {location.name} ({location.lat}, {location.lon}) weather_key={location.weather_key} "
            f"· {moment.astimezone(location.tzinfo):%Y-%m-%d %H:%M %Z} · no stages implemented yet"
        )

    _run_boundary(_tick)


def main() -> None:
    app()
