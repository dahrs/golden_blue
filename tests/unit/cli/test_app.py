from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from golden_blue.cli.app import app
from golden_blue.common.raw_cache import RawCache, load_envelope

_runner = CliRunner()
_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "open_meteo" / "2026-12-28_montreal_best_match.json.gz"
_MONTREAL = ["--lat", "45.5019", "--lon", "-73.5674", "--timezone", "America/Toronto", "--name", "Montreal"]
_ENVELOPE = load_envelope(_FIXTURE)
_NOW = (_ENVELOPE.fetched_at + timedelta(minutes=10)).isoformat()


@pytest.fixture
def cached_forecast(tmp_path: Path) -> None:
    """The autouse fixture points GOLDEN_BLUE_DATA_DIR at tmp_path/data: put a real response in its cache."""
    RawCache(tmp_path / "data" / "raw").save("open_meteo", "45.50_-73.57", "best_match", _ENVELOPE)


@pytest.mark.usefixtures("cached_forecast")
def test_tick_replay_prints_snapshot_in_local_time() -> None:
    result = _runner.invoke(app, ["tick", *_MONTREAL, "--now", _NOW])
    assert result.exit_code == 0, result.output
    assert "weather_key=45.50_-73.57" in result.output
    assert "2027" not in result.output and "EST" in result.output
    assert "readings: open_meteo/best_match" in result.output
    assert "failed: open_meteo_air" in result.output
    assert "history 24 h · forecast 24 h" in result.output


@pytest.mark.usefixtures("cached_forecast")
def test_tick_logs_milestone_to_file(tmp_path: Path) -> None:
    _runner.invoke(app, ["tick", *_MONTREAL, "--now", _NOW])
    log_text = (tmp_path / "logs" / "golden_blue.log").read_text()
    assert "tick location=Montreal weather_key=45.50_-73.57" in log_text
    assert "readings=1 stale=0 failed=1" in log_text


def test_tick_replay_without_cache_exits_1(tmp_path: Path) -> None:
    result = _runner.invoke(app, ["tick", *_MONTREAL, "--now", _NOW])
    assert result.exit_code == 1
    assert "no fresh weather reading" in (tmp_path / "logs" / "golden_blue.log").read_text()


def test_tick_rejects_naive_now() -> None:
    result = _runner.invoke(app, ["tick", *_MONTREAL, "--now", "2026-12-27T07:00:00"])
    assert result.exit_code != 0
    assert "timezone" in result.output


def test_tick_send_is_refused_until_phase_4() -> None:
    result = _runner.invoke(app, ["tick", *_MONTREAL, "--send"])
    assert result.exit_code != 0


def test_tick_invalid_location_exits_1_and_logs_traceback(tmp_path: Path) -> None:
    result = _runner.invoke(app, ["tick", "--lat", "95", "--lon", "0", "--timezone", "UTC"])
    assert result.exit_code == 1
    assert "Traceback" in (tmp_path / "logs" / "golden_blue.log").read_text()
