from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"


@pytest.fixture(autouse=True)
def _isolated_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test writes to the real data/ or logs/, or reads a real .env."""
    monkeypatch.setenv("GOLDEN_BLUE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GOLDEN_BLUE_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("GOLDEN_BLUE_CONFIG_DIR", str(CONFIG_DIR))
    monkeypatch.chdir(tmp_path)
    yield


@pytest.fixture
def config_dir() -> Path:
    """The repo's real config/, which the tests check is valid."""
    return CONFIG_DIR
