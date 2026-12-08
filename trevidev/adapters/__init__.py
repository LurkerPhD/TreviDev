"""Snapshot and language adapters."""
from typing import Protocol

from trevidev.contracts.models import ObservationIR


class FactCache(Protocol):
    def cache_get(self, key: str) -> str | None: ...
    def cache_put(self, key: str, value: str) -> None: ...


class LanguageAdapter(Protocol):
    """Project immutable blob inputs into snapshot-bound observations."""
    def __call__(self, snapshot_identity: str, files: dict[str, bytes],
                 cache: FactCache | None = None) -> ObservationIR: ...
