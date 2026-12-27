"""Logging setup, called only by a boundary (CLAUDE.md, "Error handling and logging")."""

from __future__ import annotations

import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "golden_blue.log"
_PACKAGE_LOGGER = "golden_blue"
_FORMAT = "%(asctime)sZ %(levelname)s %(name)s %(message)s"
_MAX_BYTES = 5 * 1024 * 1024
_BACKUP_COUNT = 5
# Marks the handlers this module installed, so calling configure_logging again replaces them
# instead of stacking duplicates.
_OWNED = "_golden_blue_owned"


class _OneLineFormatter(logging.Formatter):
    """For stderr: the message alone. The traceback is kept to the log file."""

    def format(self, record: logging.LogRecord) -> str:
        # The file handler may already have cached the traceback on the record, so hide it only for
        # this formatting call and put it back afterwards.
        saved = (record.exc_info, record.exc_text, record.stack_info)
        record.exc_info, record.exc_text, record.stack_info = None, None, None
        try:
            return super().format(record)
        finally:
            record.exc_info, record.exc_text, record.stack_info = saved


def configure_logging(level: str, logs_dir: Path) -> Path:
    """Send the package's logs to a rotating file, and WARNING and above to stderr as one line each."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / LOG_FILE_NAME

    file_handler = RotatingFileHandler(log_path, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8")
    file_formatter = logging.Formatter(_FORMAT, datefmt="%Y-%m-%dT%H:%M:%S")
    file_formatter.converter = time.gmtime
    file_handler.setFormatter(file_formatter)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(logging.WARNING)
    stderr_handler.setFormatter(_OneLineFormatter("%(levelname)s %(name)s: %(message)s"))

    logger = logging.getLogger(_PACKAGE_LOGGER)
    for handler in [h for h in logger.handlers if getattr(h, _OWNED, False)]:
        logger.removeHandler(handler)
        handler.close()
    for handler in (file_handler, stderr_handler):
        setattr(handler, _OWNED, True)
        logger.addHandler(handler)
    logger.setLevel(level.upper())
    return log_path
