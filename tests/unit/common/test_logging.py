from __future__ import annotations

import logging
from pathlib import Path

import pytest

from golden_blue.common.logging import configure_logging


def test_configure_logging_keeps_traceback_out_of_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log_path = configure_logging("INFO", tmp_path / "logs")
    log = logging.getLogger("golden_blue.test")
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        log.exception("source failed")

    stderr = capsys.readouterr().err
    assert stderr.strip() == "ERROR golden_blue.test: source failed"
    file_text = log_path.read_text()
    assert "source failed" in file_text
    assert "Traceback" in file_text


def test_configure_logging_twice_does_not_duplicate_handlers(tmp_path: Path) -> None:
    configure_logging("INFO", tmp_path / "logs")
    configure_logging("DEBUG", tmp_path / "logs")
    logger = logging.getLogger("golden_blue")
    assert len([h for h in logger.handlers if getattr(h, "_golden_blue_owned", False)]) == 2
    assert logger.level == logging.DEBUG


def test_configure_logging_info_goes_to_file_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log_path = configure_logging("INFO", tmp_path / "logs")
    logging.getLogger("golden_blue.test").info("tick done")
    assert capsys.readouterr().err == ""
    assert "tick done" in log_path.read_text()
