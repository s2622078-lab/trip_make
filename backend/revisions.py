"""Lightweight in-memory revision tracker for incremental frontend loading.

Each mutating operation increments only the affected resource key(s), allowing
clients to fetch a tiny revision map and reload strictly what changed.
"""

from __future__ import annotations

import threading
from collections import defaultdict

_LOCK = threading.Lock()
_REVISIONS: dict[str, int] = defaultdict(int)


def bump(resource: str, scope_id: int | str | None = None) -> int:
    """Increment the revision counter for a resource (optionally scoped by ID)."""
    key = f"{resource}:{scope_id}" if scope_id is not None else resource
    with _LOCK:
        _REVISIONS[key] += 1
        return _REVISIONS[key]


def bump_many(*keys: tuple[str, int | str | None]) -> None:
    """Increment multiple revision counters atomically."""
    with _LOCK:
        for resource, scope_id in keys:
            key = f"{resource}:{scope_id}" if scope_id is not None else resource
            _REVISIONS[key] += 1


def snapshot() -> dict[str, int]:
    """Return a shallow copy of all current resource revisions."""
    with _LOCK:
        return dict(_REVISIONS)


def reset() -> None:
    """Reset all revision counters (used in tests)."""
    with _LOCK:
        _REVISIONS.clear()
