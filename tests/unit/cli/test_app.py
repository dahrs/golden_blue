from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from golden_blue.cli.app import app

_runner = CliRunner()
_PARIS = ["--lat", "48.8566", "--lon", "2.3522", "--timezone", "Europe/Paris", "--name", "Paris"]


def test_tick_dry_run_prints_summary_in_local_time() -> None:
    result = _runner.invoke(app, ["tick", *_PARIS, "--now", "2026-12-27T07:00:00+00:00"])
    assert result.exit_code == 0, result.output
    assert "weather_key=48.86_2.35" in result.output
    assert "2026-12-27 08:00 CET" in result.output


def test_tick_logs_milestone_to_file(tmp_path: Path) -> None:
    _runner.invoke(app, ["tick", *_PARIS, "--now", "2026-12-27T07:00:00+00:00"])
    log_text = (tmp_path / "logs" / "golden_blue.log").read_text()
    assert "tick location=Paris weather_key=48.86_2.35" in log_text


def test_tick_rejects_naive_now() -> None:
    result = _runner.invoke(app, ["tick", *_PARIS, "--now", "2026-12-27T07:00:00"])
    assert result.exit_code != 0
    assert "timezone" in result.output


def test_tick_send_is_refused_until_phase_4() -> None:
    result = _runner.invoke(app, ["tick", *_PARIS, "--send"])
    assert result.exit_code != 0


def test_tick_invalid_location_exits_1_and_logs_traceback(tmp_path: Path) -> None:
    result = _runner.invoke(app, ["tick", "--lat", "95", "--lon", "0", "--timezone", "UTC"])
    assert result.exit_code == 1
    assert "Traceback" in (tmp_path / "logs" / "golden_blue.log").read_text()
