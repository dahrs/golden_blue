"""The one place HTTP clients are made, so every source gets the same timeouts and User-Agent."""

from __future__ import annotations

import httpx

from golden_blue import __version__

# Generic on purpose: nothing that identifies the operator or users goes to outside services.
USER_AGENT = f"golden_blue/{__version__}"

# Every network call must fit inside the tick's time budget (spec §0.2).
DEFAULT_TIMEOUT_S = 10.0


def make_client(timeout_s: float = DEFAULT_TIMEOUT_S) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(timeout_s),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
