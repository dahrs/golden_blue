from __future__ import annotations

import shutil
from datetime import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from golden_blue.common.config import PROFILES_FILE, Settings, load_app_config


def test_load_app_config_reads_repo_config(config_dir: Path) -> None:
    config = load_app_config(config_dir)
    assert "fog" in config.detectors
    assert set(config.profiles["general"].detectors) == set(config.detectors)
    assert config.notify.default_quiet_hours.start == time(23, 0)
    assert config.sources.open_meteo.update_interval_min >= 15
    assert config.sources.open_meteo_air.domains == "auto"


def test_load_app_config_rejects_profile_with_unknown_detector(tmp_path: Path, config_dir: Path) -> None:
    shutil.copytree(config_dir, tmp_path / "config")
    (tmp_path / "config" / PROFILES_FILE).write_text("odd:\n  title: Odd\n  detectors:\n    rainbow: {}\n")
    with pytest.raises(ValidationError, match="unknown detectors: rainbow"):
        load_app_config(tmp_path / "config")


def test_load_app_config_rejects_empty_file(tmp_path: Path, config_dir: Path) -> None:
    shutil.copytree(config_dir, tmp_path / "config")
    (tmp_path / "config" / PROFILES_FILE).write_text("")
    with pytest.raises(ValueError, match="is empty"):
        load_app_config(tmp_path / "config")


def test_settings_reads_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOLDEN_BLUE_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("GOLDEN_BLUE_SMTP_PASSWORD", "hunter2")
    settings = Settings()
    assert settings.log_level == "DEBUG"
    assert settings.smtp_password is not None
    assert "hunter2" not in repr(settings)
