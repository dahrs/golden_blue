"""Exceptions a caller needs to tell apart from any other failure (CLAUDE.md, "Error handling")."""

from __future__ import annotations


class SourceThrottledError(RuntimeError):
    """A source answered 429 or reported its limit as spent: stop calling it until the back-off ends."""

    def __init__(self, source: str, detail: str) -> None:
        super().__init__(f"{source} throttled us: {detail}")
        self.source = source
