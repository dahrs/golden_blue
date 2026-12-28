"""The raw response cache under data/raw/ (spec §1.4): every successful response, before parsing."""

from __future__ import annotations

import gzip
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

log = logging.getLogger(__name__)

_SUFFIX = ".json.gz"


class RawEnvelope(BaseModel):
    """A response as received, with the request that produced it. The same format the spike wrote."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    fetched_at: AwareDatetime
    request: dict[str, str | int | float]
    status: int
    headers: dict[str, str]
    body: str

    @field_validator("fetched_at")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @classmethod
    def from_response(
        cls, fetched_at: datetime, request: dict[str, str | int | float], response: httpx.Response
    ) -> RawEnvelope:
        return cls(
            fetched_at=fetched_at,
            request=request,
            status=response.status_code,
            headers=dict(response.headers),
            body=response.text,
        )


class RawCache:
    """Path layout: <root>/<source>/<weather key>/<variant>/<UTC date>/<UTC time>.json.gz.

    `variant` separates readings of one source that are fetched apart, such as Open-Meteo's models.
    """

    def __init__(self, root: Path) -> None:
        self.root = root

    def _dir(self, source: str, key: str, variant: str) -> Path:
        return self.root / source / key / variant

    def save(self, source: str, key: str, variant: str, envelope: RawEnvelope) -> Path:
        # A failure is never cached: reruns must not mistake it for "no data" (spec §1.4).
        if not 200 <= envelope.status < 300:
            raise ValueError(f"refusing to cache a failed response ({envelope.status}) for {source}/{key}")
        moment = envelope.fetched_at
        path = self._dir(source, key, variant) / f"{moment:%Y-%m-%d}" / f"{moment:%H%M%S}{_SUFFIX}"
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write(envelope.model_dump_json())
        log.debug("cached %s", path)
        return path

    def latest(self, source: str, key: str, variant: str, *, at: datetime) -> RawEnvelope | None:
        """The newest cached response fetched at or before `at`, so a replay never sees the future."""
        directory = self._dir(source, key, variant)
        if not directory.exists():
            return None
        for path in sorted(directory.glob(f"*/*{_SUFFIX}"), reverse=True):
            envelope = load_envelope(path)
            if envelope.fetched_at <= at:
                return envelope
        return None


def load_envelope(path: Path) -> RawEnvelope:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return RawEnvelope.model_validate_json(handle.read())
